"""Lower live Niagara DXIL particle expressions after dispatch specialization."""


from functools import cache
import math
from .component_patterns import match_positive_constant_power
from .curve_ir import gpu_curve_expression
from .dxil_curves import find_curve_samples
from .dxil_ir import parse_number, ssa_ref
from .dxil_particle import _binding_resolvers, _dxop, recover_particle_io, recover_phase_paths, token
from .dxil_scalar import ScalarLoweringError, lower_scalar
from .dxil_spawn import recover_spawn_inputs
from .lower_float import operation


def _unit_mantissa(inst, defs):
    # OR the upper 23 bits into the mantissa of binary32 1.0.
    # Each resulting float is exactly representable as 1 + mantissa / 2**23.
    if inst.opcode != "bitcast" or len(inst.operands) != 1:
        return None
    parts = inst.operands[0].split()
    if len(parts) != 4 or parts[0] != "i32" or parts[2:] != ["to", "float"]:
        return None
    combine = defs.get(parts[1])
    if not combine or combine.opcode != "or":
        return None
    terms = [token(arg) for arg in combine.operands]
    if len(terms) != 2 or "1065353216" not in terms:
        return None
    mantissa = next(term for term in terms if term != "1065353216")
    shift = defs.get(mantissa)
    if not shift or shift.opcode != "lshr" or [token(arg) for arg in shift.operands][1:] != ["9"]:
        return None
    return mantissa


def phase_expression(function, path, bind):
    """Return a resolver for scalar output values on one dispatch path.

    `bind(instruction, scalar_type, resolve)` supplies typed particle inputs, runtime
    state and resources. Return None to use normal scalar lowering. Binding
    decisions stay with the caller, so an unknown shader read cannot silently
    become a constant. The output stores provide the roots for this resolver.
    """
    active = set(path["blocks"])
    defs = {"%" + inst.result: inst for block in function.blocks if block.label in active
            for inst in block.instructions if inst.result is not None}
    predicates = path["predicates"]
    incoming = path["phi_values"]

    @cache
    def resolve(value, kind):
        if not value.startswith("%"):
            number = parse_number(value)
            if kind == "float" and type(number) in {int, float} and math.isfinite(number):
                return float(number)
            if kind == "i1" and type(number) == bool:
                return number
            if kind == "i32" and type(number) == int and -(2**31) <= number < 2**32:
                return (number + 2**31) % 2**32 - 2**31
            raise ScalarLoweringError(f"Invalid {kind} literal {value!r}")
        inst = defs.get(value)
        if inst is None:
            raise ScalarLoweringError(f"Inactive or undefined value {value}")
        mantissa = _unit_mantissa(inst, defs) if kind == "float" else None
        if mantissa is not None:
            return operation("add", 1.0, operation("mul", operation("to_float", resolve(mantissa, "i32")), 2**-23))
        power_match = match_positive_constant_power(inst, defs) if kind == "float" else None
        if power_match is not None:
            base, exponent = power_match
            return operation("pow", resolve(base, "float"), exponent)
        if value in predicates:
            if kind != "i1":
                raise ScalarLoweringError(f"Predicate used as {kind} on line {inst.line}")
            return predicates[value]
        binding = bind(inst, kind, resolve)
        if binding is not None:
            return binding
        if value in incoming:
            selected = incoming[value]
            if isinstance(selected, tuple):
                def choose(branch):
                    if not isinstance(branch, tuple):
                        return resolve(branch, kind)
                    condition, yes, no = branch
                    return operation('select', resolve(condition, 'i1'), choose(yes), choose(no))
                return choose(selected)
            return resolve(selected, kind)
        op = inst.opcode
        operands = [token(item) for item in inst.operands if not item.startswith("!")]
        predicate = dx_opcode = None
        source_kind = kind
        if op in {"fcmp", "icmp"}:
            source_kind = inst.operands[0].split()[-2]
            flags = inst.operands[0].split()
            predicate = flags[-3]
        elif op in {"zext", "sext", "sitofp", "uitofp", "fptoui", "fptosi"}:
            source, destination = inst.operands[0].split(" to ", 1)
            source_kind, value_token = source.split()
            if destination != kind or op == "sext" and (source_kind, destination) != ("i1", "i32"):
                raise ScalarLoweringError(f"Unexpected destination type on line {inst.line}")
            operands = [value_token]
        elif op == "call":
            name = inst.call_name.split(".")
            if name[:2] != ["dx", "op"] or name[2] not in {"unary", "binary", "tertiary", "dot3", "dot4"}:
                raise ScalarLoweringError(f"Unbound call {inst.call_name} on line {inst.line}")
            dx_opcode, *operands = operands
            dx_opcode = int(dx_opcode)
        try:
            return lower_scalar(op, source_kind, operands, resolve,
                                predicate=predicate, dx_opcode=dx_opcode)
        except ScalarLoweringError as error:
            raise ScalarLoweringError(f"{error} (line {inst.line}, {value})") from error

    return resolve


def lower_particle_outputs(function, contract, path, bind):
    """Return expressions by physical output slot and the survivor predicate."""
    resolve = phase_expression(function, path, bind)
    outputs = {
        (access["scalar"], access["lane"]): resolve(
            access["value"], "float" if access["scalar"] == "float" else "i32"
        )
        for access in contract["accesses"] if access["kind"] == "output"
    }
    return outputs, resolve(contract["survivor"], "i1")


def _curve_expression(curve, age):
    values = curve["samples"]
    minimum, inverse = curve["min_time"], curve["inv_time_range"]
    if (curve.get("channels", 1) != 1 or not values or len(values) >= 2**23
            or curve["num_samples_minus_one"] != len(values) - 1 or inverse < 0
            or any(type(value) not in {int, float} or not math.isfinite(value)
                   for value in (minimum, inverse, *values))):
        raise ScalarLoweringError("Expected a finite scalar curve with a matching LUT size")
    return gpu_curve_expression(age, minimum, inverse, values)


def lower_bound_kernel(function, reflection, attributes, uniforms, curves, *, vector_fields=None, particle_reader=None,
                       external_reads=None):
    """Lower both active particle paths using separately recovered host bindings.

    `attributes` maps physical (scalar, lane) slots to names. `uniforms` maps
    (reflected constant-buffer name, byte offset, LLVM scalar type) to values.
    `curves` maps reflected static curve names to cooked scalar LUTs.
    `external_reads` describes separately authenticated resource reads and
    provides a typed expression replacement for the recognized result values.
    """
    reader = None
    if particle_reader:
        from .dxil_particle_read import recover_indexed_vectors
        if (not isinstance(particle_reader, dict)
                or set(particle_reader) != {"source", "attributes", "resource", "suffix"}
                or not isinstance(particle_reader["source"], str) or not particle_reader["source"]):
            raise ScalarLoweringError("ParticleRead requires a verified source and attribute descriptor")
        reader = recover_indexed_vectors(function, reflection, particle_reader["attributes"],
                                         particle_reader["resource"], particle_reader["suffix"])
    reader_resources = {particle_reader["resource"]} if reader else frozenset()
    reader_blocks = reader["blocks"] if reader else frozenset()
    if external_reads is not None:
        reader_resources = reader_resources | external_reads["resources"]
        reader_blocks = reader_blocks | external_reads["blocks"]
    contract = recover_particle_io(function, reflection, reader_resources=reader_resources)
    paths = recover_phase_paths(function, reflection, contract, uniforms=uniforms, reader_blocks=reader_blocks)
    defs = {inst.result: inst for block in function.blocks for inst in block.instructions
            if inst.result is not None}
    binding, uniform = _binding_resolvers(defs, reflection)
    vector_fields = vector_fields or {}
    resources = {item["name"]: item for item in reflection["resources"]}
    for texture, spec in vector_fields.items():
        texture_info = resources.get(texture, {})
        sampler_info = resources.get(spec.get("sampler"), {}) if isinstance(spec, dict) else {}
        if (not isinstance(spec, dict) or set(spec) != {"sampler", "field", "tile"}
                or not isinstance(spec["field"], str) or not spec["field"]
                or not isinstance(spec["tile"], (list, tuple)) or len(spec["tile"]) != 3
                or any(type(value) is not bool for value in spec["tile"])
                or (texture_info.get("type"), texture_info.get("format"),
                    texture_info.get("dimension"), texture_info.get("count")) != ("texture", "f32", "3d", 1)
                or (sampler_info.get("type"), sampler_info.get("count")) != ("sampler", 1)):
            raise ScalarLoweringError(f"Invalid vector-field binding {texture}")
    reads, writes = {}, set()
    for access in contract["accesses"]:
        slot = (access["scalar"], access["lane"])
        if access["kind"] == "input":
            reads[access["value"]] = slot
        else:
            writes.add(slot)
    if writes != attributes.keys() or len(set(attributes.values())) != len(writes):
        raise ScalarLoweringError("Expected one particle attribute name per written lane")
    if contract["free_id"] and attributes.get(("int", contract["id_lane"]), "").casefold() != "niagara.id.index":
        raise ScalarLoweringError("Saved particle ID does not match the cooked ID index")

    spawn_inputs = recover_spawn_inputs(function, reflection, contract, paths["spawn"])
    curve_samples = find_curve_samples(function, reflection)
    results = {}
    for phase, path in paths.items():
        particle_index = {"input": "existing_index"}
        if phase == "spawn":
            particle_index = {"op": "int_add",
                              "args": [{"input": "existing_count"}, {"input": "spawn_index"}]}

        def bind(inst, kind, resolve):
            ref = "%" + inst.result
            if ref == contract["free_id"]:
                if phase != "spawn" or kind != "i32":
                    raise ScalarLoweringError("Expected an integer ID allocated during spawn")
                # Blender retains the saved lane and needs no GPU lookup table.
                return {"op": "int_add", "args": [{"input": "total_spawned"}, {"input": "spawn_index"}]}
            if external_reads is not None:
                value = external_reads["bind"](phase, ref, kind, resolve)
                if value is not None:
                    return value
            if reader and phase == "spawn" and ref in reader["outputs"]:
                if kind != "float" or inst.opcode != "phi":
                    raise ScalarLoweringError("Unexpected particle reader output")
                name, component, _ = reader["outputs"][ref]
                count = {"op": "particle_count", "source": particle_reader["source"], "args": []}
                index = {"op": "int_srem", "args": [resolve(reader["numerator"], "i32"),
                         {"op": "int_max", "args": [count, 1]}]}
                sample = {"op": "particle_read", "source": particle_reader["source"],
                          "attribute": "Niagara." + name + "." + "XYZ"[component], "args": [index]}
                scale = reader["output_scales"].get(ref)
                return operation("mul", sample, scale) if scale is not None else sample
            if ref == contract["dispatch_index"]:
                return particle_index
            if ref == path["existing_count"]:
                return {"input": "existing_count"}
            if phase == "spawn" and inst.result in spawn_inputs:
                expected, name = spawn_inputs[inst.result]
                if expected != kind:
                    raise ScalarLoweringError(f"Invalid type for spawn input {name}")
                return {"input": name}
            if inst.opcode == "extractvalue" and inst.operands[1] == "0":
                value = "%" + (ssa_ref(inst.operands[0]) or "")
                if value in reads:
                    slot = reads[value]
                    if kind != ("float" if slot[0] == "float" else "i32"):
                        raise ScalarLoweringError(f"Invalid type for particle read {slot}")
                    return {"attribute": attributes[slot]}
            if inst.opcode == "extractvalue" and kind == "float":
                sample = defs.get(ssa_ref(inst.operands[0]))
                if _dxop(sample) == "sampleLevel":
                    args = sample.operands
                    texture = binding(ssa_ref(args[1]))
                    sampler = binding(ssa_ref(args[2]))
                    spec = vector_fields.get(texture)
                    lane = inst.operands[1]
                    if (spec is None or sampler != spec["sampler"] or lane not in {"0", "1", "2"}
                            or len(args) != 11 or token(args[6]) != "undef"
                            or any(token(arg) != "0" for arg in args[7:10])
                            or parse_number(token(args[10])) != 0.0):
                        raise ScalarLoweringError(f"Unbound or unsupported vector-field sample on line {sample.line}")
                    field = {"op": "sample_vector_field", "field": spec["field"],
                             "args": [resolve(token(arg), "float") for arg in args[3:6]]}
                    return operation("xyz"[int(lane)], field)
            field = uniform(inst.result)
            if field is not None and (*field, kind) in uniforms:
                return uniforms[(*field, kind)]
            if ref in curve_samples:
                spec = curve_samples[ref]
                name = spec["curve"]
                if kind != "float" or name not in curves:
                    raise ScalarLoweringError(f"Missing scalar LUT binding for {name}")
                curve = curves[name]
                channels = spec.get("channels", 1)
                if channels != curve.get("channels", 1):
                    raise ScalarLoweringError(f"Curve channel count differs for {name}")
                if channels != 1:
                    curve = dict(curve, samples=curve["samples"][spec["channel"]::channels], channels=1)
                sample = _curve_expression(curve, resolve(spec["age"], "float"))
                return operation("add", sample, resolve(spec["addend"], "float")) if "addend" in spec else sample
            return None

        outputs, survive = lower_particle_outputs(function, contract, path, bind)
        results[phase] = {attributes[slot]: value for slot, value in outputs.items()}
        results[phase]["niagara__alive"] = survive
    return results
