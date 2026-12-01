"""Compile a bound SM5 Niagara particle shader to a Blender emitter.

The shader supplies particle arithmetic and control flow. A binding document
supplies the independently recovered CPU schedule, runtime values, and renderer.
"""

import argparse
import hashlib
import math
import json
import re
from pathlib import Path

from .curve_binding import recover_curve_bindings
from .dxbc import disassemble, parse_ue_sm5_payload
from .dxbc_lanes import lift_instructions
from .dxbc_program import parse_operand, parse_program
from .gpu_recipe import assign, attribute
from .lower_float import LoweringError, lower_outputs, operation
from .particle_abi import discover
from .persistent_id_patterns import has_equivalent_id_load_dependency, is_id_index_map_store, is_spawn_free_list_load
from . import ravens_particle_read

_ALIVE = "niagara__alive"


def _op(instruction):
    return instruction["opcode"].lower().split("(", 1)[0]


def _register(operand):
    return operand.get("register", "").casefold()


def _scalar_register(operand):
    registers = operand.get("components")
    if operand.get("kind") != "register" or not registers or len(set(registers)) != 1:
        raise LoweringError(f"Expected one register lane in {operand['text']}")
    return f"{_register(operand)}.{registers[0]}"


def _section(instructions, span):
    first, last = span
    return instructions[first:last + 1]


def _literal_zero(operand):
    return operand.get("kind") == "literal" and all(int(word, 0) == 0 for word in operand["values"])


def _bind_instance_count(prologue):
    result = []
    matched = 0
    for inst in prologue:
        if _op(inst) != "ld_uav_typed":
            result.append(inst)
            continue
        output, address, buffer = inst["operands"]
        lane = output.get("components")
        components = buffer.get("components") or "xyzw"
        if (not lane or len(lane) != 1 or lane not in "xyzw"
                or _register(address) != "cb0" or address["index"] != "[0][22]"
                or address["components"] not in {"z", "zzzz"}
                or _register(buffer) != "u2" or buffer["index"] != "[2]"
                or len(components) != 4 or components["xyzw".index(lane)] != "x"):
            raise LoweringError(f"Unsupported GPU dispatch count load at line {inst['line']}")
        source = {**parse_operand("vNiagaraExistingCount.x"), "role": "read"}
        result.append({**inst, "opcode": "mov", "operands": [output, source]})
        matched += 1
    if matched != 1:
        raise LoweringError("Expected a single Niagara old-particle count read")
    return result


def _bind_spawn_group_count(steps):
    """Use the selected dispatch group's count for the native ExecutionCount calculation."""
    for position, instruction in enumerate(steps[:-5]):
        compare = re.fullmatch(r"ieq (r\d+\.[xyzw]), (r\d+\.[xyzw]), l\((?:7|0x00000007)\)",
                               instruction["text"].strip().lower())
        if not compare:
            continue
        count, index = compare.groups()
        if count == index:
            continue
        start = f"-cb0[0][{index} + 12].w"
        block = steps[position + 1:position + 6]
        if [item["text"].strip().lower() for item in block] != [
            f"if_nz {count}",
            f"iadd {count}, cb0[0][20].x, {start}",
            "else",
            f"iadd {count}, {start}, cb0[0][{index} + 13].w",
            "endif",
        ]:
            continue
        source = "vNiagaraGroupCount.x"
        replacement = {**block[-1], "opcode": "mov", "text": f"mov {count}, {source}",
                       "operands": [{**parse_operand(count), "role": "write"},
                                    {**parse_operand(source), "role": "read"}]}
        return steps[:position] + [replacement] + steps[position + 6:]
    return steps


def _stage_instructions(program, abi, phase):
    """Specialize only the recognized engine dispatch guards for an active point."""
    instructions = program["instructions"]
    branch = abi["branch"]
    if not branch["active_spawn_range"] or not branch["shared_body_range"] or not branch["output_body_range"]:
        raise LoweringError("Shader dispatch does not have the supported spawn and output framing")
    spawn_wrapper = next(s for s in program["control_spans"]
                         if s["start"] == branch["active_spawn_guard"])
    if phase == "spawn":
        guard = instructions[branch["active_spawn_guard"]]
        setup = instructions[branch["else_instruction"] + 1:guard["index"]]
        if ([_op(item) for item in setup] != ["uge", "and"] or _op(guard) != "if_nz"
                or _scalar_register(setup[-1]["operands"][0]) != _scalar_register(guard["operands"][0])):
            raise LoweringError("Spawn arm does not use the supported active-particle guard")
        # The native guard can also supply the initial survivor flag. Every
        # point in the preview spawn arm passed the two unsigned bounds tests.
        destination = setup[-1]["operands"][0]
        active = {**setup[-1], "opcode": "mov", "text": f"mov {destination['text']}, l(0xffffffff)",
                  "operands": [destination, {**parse_operand("l(0xffffffff)"), "role": "read"}]}
        steps = (_bind_instance_count(instructions[:branch["if_instruction"]])
                 + [active]
                 + _bind_spawn_group_count(_section(instructions, branch["active_spawn_range"]))
                 + instructions[spawn_wrapper["end"] + 1:branch["endif_instruction"]])
    else:
        # Existing-particle code can also consume thread registers computed
        # before the spawn/existing branch (for example, its random seed).
        steps = (_bind_instance_count(instructions[:branch["if_instruction"]])
                 + _section(instructions, branch["existing_range"]))

    shared_start, shared_end = branch["shared_body_range"]
    shared = _section(instructions, [shared_start, shared_end])
    alive_store = shared[-1]
    args = alive_store["operands"]
    if (_op(alive_store) != "store_structured" or len(args) != 4
            or _register(args[0]) != "g0" or _register(args[1]) != "vthreadidingroup"
            or not _literal_zero(args[2])):
        raise LoweringError("No supported pre-compaction survivor flag")
    alive = _scalar_register(args[3])

    proof = branch["shared_guard"]
    if proof["status"] == "implied_by_selected_paths":
        selected = next(span for span in program["control_spans"] if span["start"] == proof["instruction"])
        if selected["start"] != shared_start or not shared_start < selected["end"] < shared_end:
            raise LoweringError("Shared update gate crosses the compaction boundary")
        stop = selected["branches"][0]["instruction"] if selected["branches"] else selected["end"]
        shared = instructions[shared_start + 1:stop] + instructions[selected["end"] + 1:shared_end + 1]
    steps += shared

    output_start, output_end = branch["output_body_range"]
    steps += instructions[shared_end + 1:output_start - 1]
    steps += instructions[output_start:output_end + 1]
    return steps, alive_store["index"], alive, shared_end, output_start - 1


def _slots(layout, accesses):
    if layout.get("status") != "inferred":
        raise LoweringError("Cooked particle attribute layout is unresolved")
    by_slot = {}
    by_name = {}
    for lane in layout["lanes"]:
        scalar, ordinal = lane["scalar"], lane["physical_ordinal_hypothesis"]
        if scalar not in {"float", "int"} or ordinal is None:
            raise LoweringError("Attribute layout contains a scalar type the compiler cannot bind")
        key = (scalar, ordinal)
        if key in by_slot or lane["attribute_lane"] in by_name:
            raise LoweringError("Duplicate attribute lane in the cooked layout")
        by_slot[key] = "Niagara." + lane["attribute_lane"]
        by_name[lane["attribute_lane"]] = by_slot[key]

    read_values, captures, output_types = {}, {}, {}
    for access in accesses:
        if access["status"] != "resolved":
            raise LoweringError(f"Unknown buffer address at line {access['line']}")
        key = (access["scalar"], access["ordinal"])
        if key not in by_slot:
            raise LoweringError(f"Shader access to {key} exceeds the cooked particle layout")
        slot = by_slot[key]
        index = access["instruction"]
        if access["kind"] == "input":
            if access["resource_lane"] != "x":
                raise LoweringError(f"Non-scalar particle buffer load at line {access['line']}")
            read_values[(index, access["destination"][-1])] = attribute(slot)
        else:
            if slot in output_types:
                raise LoweringError(f"Multiple stores to {slot}")
            captures.setdefault(index, {})[slot] = access["source"]
            output_types[slot] = access["scalar"]
    if set(output_types) != set(by_name.values()):
        raise LoweringError("Shader stores do not cover the complete cooked particle layout")
    return by_name, read_values, captures, output_types


def _validate_compaction(lifted, shared_end, output_guard, program, preview_ids=False):
    by_line = {inst["line"]: inst for inst in program["instructions"]}
    allowed = {
        "store_structured": {"g0", "g1", "g2"},
        "store_raw": {"g3"},
        "imm_atomic_iadd": {"u2"},
    }
    nodes = {node["id"]: node for node in lifted["nodes"]}
    for effect in lifted["effects"]:
        node = nodes[effect]
        inst = by_line[node["line"]]
        op = _op(inst)
        if not shared_end < inst["index"] < output_guard:
            raise LoweringError(f"Unsupported particle side effect at line {inst['line']}: {op}")
        if op in {"sync_g_t", "sync_g"}:
            continue
        writes = {_register(o) for o in inst["operands"] if o["role"] in {"memory_write", "memory_read_write"}}
        if preview_ids and is_id_index_map_store(node, lifted, program):
            continue
        if preview_ids and (inst["index"], inst["text"].strip().lower()) in {
            (547, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
            (658, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
            (386, 'store_uav_typed u3[3].xyzw, r3.wwww, r1.xxxx'),
            (764, 'store_uav_typed u3[3].xyzw, r12.yyyy, r0.wwww'),
            (418, 'store_uav_typed u3[3].xyzw, r1.xxxx, r0.zzzz'),
            (394, 'store_uav_typed u3[3].xyzw, r1.xxxx, r0.zzzz'),
            (301, 'store_uav_typed u3[3].xyzw, r1.xxxx, r0.zzzz'),
            (311, 'store_uav_typed u3[3].xyzw, r1.xxxx, r0.zzzz'),
            # Ambient QuickFill ID-to-index map; the preview does not recycle IDs.
            (364, 'store_uav_typed u3[3].xyzw, r1.yyyy, r0.wwww'),
            # Butterfly Mix, Red and White/Yellow ID-to-index maps.
            (606, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
            (592, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
            (567, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
            (512, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
            (302, 'store_uav_typed u3[3].xyzw, r1.yyyy, r1.xxxx'),
            (627, 'store_uav_typed u3[3].xyzw, r0.yyyy, r0.xxxx'),
        }:
            continue
        if len(writes) != 1 or not writes <= allowed.get(op, set()):
            raise LoweringError(f"Unrecognized compaction operation at line {inst['line']}: {op}")


def _check_curve_outputs(lifted, expected):
    if not expected:
        return
    nodes = {node["id"]: node for node in lifted["nodes"]}
    used = {node["binding"] for node in nodes.values() if node["op"] == "resource_load"}

    def dependencies(index):
        stack, visited = [index], set()
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            node = nodes[current]
            if node["op"] == "resource_load":
                yield node["binding"]
            stack.extend(node.get("args", []))

    for binding in used:
        output = expected.get(binding)
        if output not in lifted["outputs"] or binding not in set(dependencies(lifted["outputs"][output])):
            raise LoweringError(f"Curve {binding} does not reach its verified attribute {output}")


def _bind_particle_reader(lifted, program, phase, source):
    """Bind the verified LavRat source-position read, including its zero fallback."""
    if source is None or phase != "spawn":
        return
    if not isinstance(source, str) or not source:
        raise LoweringError("Particle reader source must be a nonempty emitter name")
    digest = hashlib.sha256(json.dumps(program, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if digest not in {"7c08fd10f3fad713b2e7530c0ad20d2d3071693c9ee40570495b8ea7b10859a1",
                      "354580fe232263979005bfc67b829d7ef88cd95fbba629cec95efc5ec24b4831"}:
        raise LoweringError("Particle reader is supported only for the verified LavRat shader")
    nodes = {node["id"]: node for node in lifted["nodes"]}
    index = [node for node in nodes.values() if node.get("op") == "ftoi" and node.get("line") == 120]
    if len(index) != 1:
        raise LoweringError("Verified particle reader index was not found")
    found = set()
    for node in nodes.values():
        if node.get("op") != "select_nonzero" or node.get("line") != 137:
            continue
        condition, read, fallback = (nodes[arg] for arg in node["args"])
        axis = {129: "x", 132: "y", 133: "z"}.get(read.get("line"))
        if axis is None:
            continue
        zero = nodes[fallback["args"][0]] if fallback.get("op") == "mov" else fallback
        if (condition.get("line") != 126 or read.get("binding") != "t2"
                or zero.get("op") != "literal" or int(zero["text"], 0) != 0 or axis in found):
            raise LoweringError("Unexpected particle reader control flow")
        found.add(axis)
        next_id = node["id"]
        node.clear()
        node.update(id=next_id, op="particle_read", args=[index[0]["id"]], source=source,
                    attribute="Niagara.Position." + axis)
    if found != {"x", "y", "z"}:
        raise LoweringError("Verified particle reader position lanes were not found")


def _phase(program, abi, phase, bindings, read_values, captures, output_types, tables, curve_outputs,
           samplers, scene_textures, wind_descriptors, preview_ids=False, particle_reader=None, *,
           float_arrays=None, indexed_buffers=None, attachment_slots=()):
    from . import wetstar_source_trail
    from . import wetstar_single_burst_trail
    from . import wetstar_second_burst_trail
    from . import wetstar_second_burst_smoke
    from . import wetstar_single_burst_smoke
    from . import wetstar_indexed_reads
    from . import fireflies_particle_read
    steps, survivor, register, shared_end, output_guard = _stage_instructions(program, abi, phase)
    from .magic_painting_occlusion import is_program, compact
    if is_program(program):
        steps = compact(program, steps)
    capture_map = {**captures, survivor: {_ALIVE: register}}
    trail_profiles = (
        (wetstar_source_trail, "t4", "t5"),
        (wetstar_single_burst_trail, "t2", "t3"),
        (wetstar_second_burst_trail, "t4", "t5"),
        (wetstar_second_burst_smoke, "t2", "t3"),
        (wetstar_single_burst_smoke, "t2", "t3"),
    )
    trail = None
    ravens = particle_reader is not None and ravens_particle_read.is_program(program)
    generic = {**tables, **{slot: {"storage": "float_array", "samples": values}
                            for slot, values in (float_arrays or {}).items()}}
    generic.update({slot: {"storage": "indexed_buffer", "lanes": lanes, "live": slot in attachment_slots}
                    for slot, lanes in (indexed_buffers or {}).items()})
    fireflies = particle_reader is not None and fireflies_particle_read.is_program(program)
    if fireflies:
        fireflies_profile = fireflies_particle_read.profile_for_program(program)
        generic[fireflies_profile['buffer']] = 'particle reader float'
    if ravens:
        generic.update({slot: 'particle reader float' for slot in ravens_particle_read.BUFFERS})
    elif particle_reader is not None:
        for reader, float_slot, int_slot in trail_profiles:
            if reader.is_program(program):
                trail = reader
                generic.update({float_slot: "particle reader float", int_slot: "particle reader int"})
                break
    lifted = lift_instructions(steps, [], resources=abi["branch"]["particle_inputs"], captures=capture_map,
                               generic_resources=generic, vector_fields=samplers, scene_textures=scene_textures,
                               wind_textures=wind_descriptors)
    if fireflies:
        fireflies_particle_read.bind(lifted, phase, particle_reader, program)
        bindings = {**bindings, fireflies_profile['count']: 0,
                    fireflies_profile['attribute_register']: 0}
    elif ravens:
        ravens_particle_read.bind(lifted, phase, particle_reader)
        # Both proven source buffers exist throughout dispatch. The native
        # nonnegative offsets are only validity flags once their reads are
        # bound to the source geometry.
        bindings = {**bindings, **dict.fromkeys(ravens_particle_read.COUNT, 0),
                    **{attribute: 0 for _, attribute, _ in ravens_particle_read.BUFFERS.values()}}
    elif trail is not None:
        trail.bind(lifted, program, phase, particle_reader)
    elif particle_reader is not None:
        digest = hashlib.sha256(json.dumps(program, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        reader = (wetstar_indexed_reads.bind if digest in wetstar_indexed_reads.PROGRAM_HASHES
                  else _bind_particle_reader)
        reader(lifted, program, phase, particle_reader)
    if preview_ids:
        nodes = {n['id']: n for n in lifted['nodes']}
        captured = lifted['captures']
        ids = ('Niagara.ID.Index', 'Niagara.ID.AcquireTag')
        if any(name not in captured for name in ids):
            raise LoweringError('Persistent ID fields not found')
        def reaches(root, target):
            todo, seen = [root], set()
            while todo:
                i = todo.pop()
                if i == target: return True
                if i not in seen:
                    seen.add(i)
                    todo.extend(nodes[i].get('args', []))
            return False
        for name in ids:
            target = captured[name]
            if any(reaches(root, target) for other, root in captured.items() if other != name):
                raise LoweringError('Persistent ID influences another particle output')
        if phase == 'spawn':
            if has_equivalent_id_load_dependency(lifted):
                raise LoweringError('Persistent ID influences another particle output')
            node = nodes[captured[ids[0]]]
            if (node.get('op') != 'unsupported_instruction' or node.get('opcode') != 'ld'
                    or ((node.get('binding'), node.get('line')) not in
                    {('t2', 123), ('t2', 135), ('t2', 137), ('t2', 149), ('t2', 150), ('t2', 154), ('t2', 155),
                     ('t2', 131), ('t4', 154), ('t2', 160), ('t2', 159), ('t2', 113), ('t2', 117)}
                        and not is_spawn_free_list_load(lifted, program))):
                raise LoweringError('Unrecognized persistent ID allocation')
            node.clear()
            node.update(id=captured[ids[0]], op='register', register='preview.particle_id')
            bindings = {**bindings, 'preview.particle_id': operation('int_add',
                        {'input': 'total_spawned'}, {'input': 'spawn_index'})}
    _validate_compaction(lifted, shared_end, output_guard, program, preview_ids)
    lifted["outputs"] = lifted["captures"]
    _check_curve_outputs(lifted, curve_outputs)
    phase_bindings = dict(bindings)
    if phase == "existing":
        # Existing threads cover the old dataset starting at zero. Spawn
        # threads instead start after the existing particle count.
        phase_bindings["vthreadid.x"] = {"input": "existing_index"}
    else:
        phase_bindings["vniagaragroupcount.x"] = {"input": "spawn_group_count"}
    # Curve definitions from cooked exports supply domain constants. Recover
    # their physical destinations from the paired shader load expressions.
    if any(isinstance(table, dict) for table in tables.values()):
        used = recover_curve_bindings(lifted)
        for resource, fields in used.items():
            table = tables[resource]
            if not isinstance(table, dict):
                continue
            if fields.get("channels", 1) != table.get("channels", 1):
                raise LoweringError(f"Curve {resource} channel layout differs from cooked table")
            for field in ("min_time", "inv_time_range", "num_samples_minus_one"):
                register = fields.get(field)
                if register is None:
                    continue
                value = table[field]
                if register in phase_bindings and phase_bindings[register] != value:
                    raise LoweringError(f"Conflicting curve-domain values for {register}")
                phase_bindings[register] = value
    values = {key: table["samples"] if isinstance(table, dict) else table for key, table in tables.items()}
    # The geometry stage selects a group for each flat spawn index. The
    # shader subtracts the group start to obtain the group-local ExecIndex.
    group_values = {
        "x": {"input": "spawn_interval"},
        "y": {"input": "spawn_start_dt"},
        "z": phase_bindings.get("vniagaraspawngroup.x", 0),
        "w": phase_bindings.get("vniagaragroupoffset.x", 0),
    }
    # An index register reused between loads could refer to the next record
    # (used to calculate Engine.ExecutionCount), rather than this group.
    # Refuse that shader until its index dataflow can be proven.
    uses = {}
    for position, step in enumerate(steps):
        for operand in step.get("operands", []):
            for index in re.findall(r"\[(r\d+\.[xyzw]) \+ 12\]",
                                    operand.get("text", "").lower()):
                uses.setdefault(index, []).append(position)
    for index, positions in uses.items():
        base, component = index.split(".")
        for step in steps[positions[0] + 1:positions[-1]]:
            if any(operand.get("role") == "write"
                   and operand.get("register", "").lower() == base
                   and component in (operand.get("components") or "xyzw")
                   for operand in step.get("operands", [])):
                raise LoweringError("Spawn parameter index is rewritten between accesses")
    group_registers = {m.group(1) for node in lifted["nodes"]
                       if (m := re.fullmatch(r"cb0\[0\]\[(r\d+\.[xyzw]) \+ 12\]\.[xyzw]",
                                             node.get("register", "")))}
    if len(group_registers) > 1:
        raise LoweringError("Multiple indexed spawn parameter records are unsupported")
    for node in lifted["nodes"]:
        name = node.get("register", "")
        group = re.fullmatch(r"cb0\[0\]\[r\d+\.[xyzw] \+ 12\]\.([xyzw])", name)
        if group:
            phase_bindings[name] = group_values[group[1]]
    particle_inputs = read_values if phase == "existing" else {}
    result = lower_outputs(lifted, phase_bindings, kinds={**output_types, _ALIVE: "bool"},
                           particle_inputs=particle_inputs, tables=values)
    gate = program["instructions"][output_guard]
    if _op(gate) != "if_nz":
        raise LoweringError("Unrecognized output-store guard")
    gate_register = _scalar_register(gate["operands"][0])
    gate_inputs = [step for step in steps if step["index"] < output_guard]
    predicate = lift_instructions(gate_inputs, [gate_register], resources=abi["branch"]["particle_inputs"],
                                  captures={survivor: {_ALIVE: register}}, generic_resources=generic,
                                  vector_fields=samplers, scene_textures=scene_textures,
                                  wind_textures=wind_descriptors)
    if trail is not None:
        trail.bind(predicate, program, phase, particle_reader, strict=False)
    lowered = lower_outputs(predicate, phase_bindings, kind="bool", particle_inputs=particle_inputs, tables=values)
    survivor_value = result[_ALIVE]
    # A DXBC comparison produces all bits set for true. Masking that value
    # to bit zero can lower as select(predicate, true, false), while the
    # output branch lowers as predicate itself; these are the same boolean.
    if (isinstance(survivor_value, dict) and survivor_value.get("op") == "select"
            and len(survivor_value.get("args", [])) == 3
            and survivor_value["args"][1] is True and survivor_value["args"][2] is False):
        survivor_value = survivor_value["args"][0]
    compared = set()
    def equivalent(left, right):
        if left is right:
            return True
        if type(left) is not type(right):
            return False
        if isinstance(left, (dict, list)):
            pair = (id(left), id(right))
            if pair in compared:
                return True
            compared.add(pair)
            if isinstance(left, dict):
                return left.keys() == right.keys() and all(equivalent(left[k], right[k]) for k in left)
            return len(left) == len(right) and all(equivalent(a, b) for a, b in zip(left, right))
        return left == right
    if not equivalent(lowered[gate_register], survivor_value):
        raise LoweringError("Output-store guard and compaction survivor predicate differ")
    return result


def _renderer_fields(renderers, lane_names, *, sprite_rotation_degrees=False):
    attrs, expressions, normalized = {}, [], []

    def lanes(name, axes):
        result = [lane_names.get(name + "." + axis) for axis in axes]
        if any(value is None for value in result):
            raise LoweringError(f"Missing renderer components for {name}")
        return [attribute(value) for value in result]

    def write(name, kind, value):
        if name != "position":
            attrs[name] = kind
        expressions.append(assign(name, value))

    for index, bindings in enumerate(renderers):
        renderer = dict(bindings)
        prefix = "niagara_" if len(renderers) == 1 else f"niagara_renderer_{index}_"
        source = renderer.pop("position", None)
        default_pos = renderer.pop("default_position", None)
        if source is None and default_pos is None:
            raise LoweringError("Specify the renderer's cooked Position binding")
        target = "position" if len(renderers) == 1 else prefix + "position"
        if source is not None:
            values = [operation("mul", value, factor)
                      for value, factor in zip(lanes(source, "xyz"), (0.01, -0.01, 0.01))]
        else:
            values = [float(v) for v in default_pos]
        write(target, "FLOAT_VECTOR", operation("combine", *values))
        if target != "position":
            renderer["position_attribute"] = target

        for selector in ("visibility", "mesh_index"):
            selection = renderer.pop(selector, None)
            if selection is not None:
                tag = lane_names.get(selection["attribute"])
                if tag is None or type(selection["value"]) is not int:
                    raise LoweringError(f"Renderer {selector} needs a cooked integer tag and comparison value")
                renderer.update({selector + "_attribute": tag, selector + "_value": selection["value"]})

        source = renderer.pop("color", None)
        if source is not None:
            target = prefix + "bound_color"
            write(target, "FLOAT_COLOR", operation("combine_color", *lanes(source, "rgba")))
            renderer["color_attribute"] = target

        source = renderer.pop("size", None)
        default_size = renderer.pop("default_sprite_size_cm", None)
        if source is not None or default_size is not None:
            target = prefix + "sprite_size"
            values = (lanes(source, "xy") if source is not None else default_size)
            values = [operation("mul", value, 0.01) for value in values]
            write(target, "FLOAT_VECTOR", operation("combine", *values, 1.0))
            renderer["size_attribute"] = target

        for name, values in renderer.pop("material_uniforms", {}).items():
            if not name.startswith("niagara_material_"):
                raise LoweringError("Invalid renderer material attribute name")
            if name in attrs:
                raise LoweringError(f"Duplicate renderer material attribute {name}")
            if len(values) == 4:
                write(name, "FLOAT_COLOR", operation("combine_color", *values))
            elif len(values) == 3:
                write(name, "FLOAT_VECTOR", operation("combine", *values))
            elif len(values) == 2:
                write(name, "FLOAT_VECTOR", operation("combine", values[0], values[1], 0.0))
            elif len(values) == 1:
                write(name, "FLOAT", values[0])
            else:
                raise LoweringError("Unsupported renderer material parameter width")

        for role in ("alignment_velocity", "facing_vector"):
            source = renderer.pop(role, None)
            if source is None:
                continue
            target = prefix + role
            values = [operation("mul", value, factor)
                      for value, factor in zip(lanes(source, "xyz"), (1.0, -1.0, 1.0))]
            write(target, "FLOAT_VECTOR", operation("combine", *values))
            renderer[role + "_attribute"] = target

        source = renderer.pop("uv_scale", None)
        if source is not None:
            target = prefix + "uv_scale"
            write(target, "FLOAT_VECTOR", operation("combine", *lanes(source, "xy"), 1.0))
            renderer["uv_scale_attribute"] = target

        for slot, source in renderer.pop("material_parameters", {}).items():
            for axis, value in zip("xyzw", lanes(source, "xyzw"), strict=True):
                write(f"{prefix}material_parameter_{slot}_{axis}", "FLOAT", value)

        default_subimage = renderer.pop("subimage_default", None)
        if default_subimage is not None:
            if default_subimage != 0.0 or "subimage" in renderer:
                raise LoweringError("Unsupported default sprite subimage")
            target = prefix + "subimage"
            write(target, "FLOAT", 0.0)
            renderer["subimage_attribute"] = target

        for role, factor in (("subimage", 1.0), ("camera_offset", 0.01)):
            source = renderer.pop(role, None)
            if source is None:
                continue
            if source not in lane_names:
                raise LoweringError(f"Missing renderer {role} data for {source}")
            target = prefix + role
            write(target, "FLOAT", operation("mul", attribute(lane_names[source]), factor))
            renderer[role + "_attribute"] = target

        source = renderer.pop("rotation", None)
        static_rotation = renderer.pop("mesh_rotation", None)
        if source or static_rotation:
            target = prefix + "rotation"
            if renderer["kind"] == "sprite":
                if source not in lane_names:
                    raise LoweringError(f"Missing sprite rotation {source}")
                # Unreal's sprite vertex factory converts cooked degrees to radians.
                # Y reflection and the downward V tangent reverse the spin.
                from_degrees = sprite_rotation_degrees or renderer.get("facing") == "custom"
                scale = -math.pi / 180.0 if from_degrees else -1.0
                write(target, "FLOAT", operation("mul", attribute(lane_names[source]), scale))
            else:
                if static_rotation is not None:
                    if not isinstance(static_rotation, list) or len(static_rotation) != 3:
                        raise LoweringError("Mesh renderer rotation must have three components")
                    # UE4 FRotator(Pitch, Yaw, Roll) -> FQuat (exact FRotator::Quaternion formula)
                    hp, hy, hr = (math.radians(float(a)) * 0.5 for a in static_rotation)
                    sp, cp = math.sin(hp), math.cos(hp)
                    sy, cy = math.sin(hy), math.cos(hy)
                    sr, cr = math.sin(hr), math.cos(hr)
                    qx = cr * sp * sy - sr * cp * cy
                    qy = -cr * sp * cy - sr * cp * sy
                    qz = cr * cp * sy - sr * sp * cy
                    qw = cr * cp * cy + sr * sp * sy
                if source:
                    px, py, pz, pw = lanes(source, "xyzw")
                    if static_rotation is not None:
                        def _add4(a, b, c, d):
                            return operation("add", operation("add", a, b), operation("add", c, d))
                        x = _add4(operation("mul", pw, qx), operation("mul", px, qw),
                                  operation("mul", py, qz), operation("mul", pz, -qy))
                        y = _add4(operation("mul", pw, qy), operation("mul", px, -qz),
                                  operation("mul", py, qw), operation("mul", pz, qx))
                        z = _add4(operation("mul", pw, qz), operation("mul", px, qy),
                                  operation("mul", py, -qx), operation("mul", pz, qw))
                        w = _add4(operation("mul", pw, qw), operation("mul", px, -qx),
                                  operation("mul", py, -qy), operation("mul", pz, -qz))
                    else:
                        x, y, z, w = px, py, pz, pw
                    write(target, "FLOAT_VECTOR", operation("quat_euler", operation("mul", x, -1.0),
                                                            y, operation("mul", z, -1.0), w))
                else:
                    write(target, "FLOAT_VECTOR", operation("quat_euler", -qx, qy, -qz, qw))
            renderer["rotation_attribute"] = target

        source = renderer.pop("scale", None)
        static_scale = renderer.pop("mesh_scale", None)
        pivot = renderer.pop("mesh_pivot", None)
        if pivot is not None:
            if not isinstance(pivot, list) or len(pivot) != 3:
                raise LoweringError("Mesh pivot must have three components")
            particle_scale = lanes(source, "xyz") if source else [1.0, 1.0, 1.0]
            target = prefix + "mesh_pivot"
            write(target, "FLOAT_VECTOR", operation("combine", *(
                operation("mul", value, factor) for value, factor in zip(particle_scale, pivot, strict=True))))
            renderer["mesh_pivot_attribute"] = target
        if source or static_scale:
            static_scale = static_scale or [1.0, 1.0, 1.0]
            if not isinstance(static_scale, list) or len(static_scale) != 3:
                raise LoweringError("Mesh renderer scale must have three components")
            target = prefix + "scale"
            if source:
                static_scale = [operation("mul", value, factor)
                                for value, factor in zip(lanes(source, "xyz"), static_scale)]
            write(target, "FLOAT_VECTOR", operation("combine", *static_scale))
            renderer["scale_attribute"] = target
        normalized.append(renderer)

    for source, target in (("MaterialRandom", "niagara_material_random"), ("NormalizedAge", "niagara_normalized_age"),
                           ("Age", "age"), ("Lifetime", "lifetime"), ("Color.a", "niagara_alpha")):
        if source in lane_names:
            write(target, "FLOAT", attribute(lane_names[source]))
    if all("Color." + axis in lane_names for axis in "rgb"):
        write("niagara_color", "FLOAT_VECTOR", operation("combine", *lanes("Color", "rgb")))
    if any(renderer.get("realize_instances") for renderer in normalized):
        # The material reads these from the sprite vertices. Stock Niagara
        # supplies opaque white when the particle has no color binding.
        if "niagara_color" not in attrs:
            write("niagara_color", "FLOAT_VECTOR", [1.0, 1.0, 1.0])
        if "niagara_alpha" not in attrs:
            write("niagara_alpha", "FLOAT", 1.0)
    return normalized, attrs, expressions


def compile_emitter(program, layout, emitter):
    if program["profile"] != "cs_5_1":
        raise LoweringError("Expected Direct3D shader model 5.1 compute")
    abi = discover(program)
    if abi.get("status") != "resolved":
        raise LoweringError(f"Particle ABI unresolved: {abi.get('reason') or 'ambiguous buffer addressing'}")
    lanes, reads, captures, output_types = _slots(layout, abi["accesses"])
    count = emitter.get("burst_count", 0)
    rate = emitter.get("spawn_rate", 0.0)
    distance = emitter.get("distance_spawn")
    stateful = emitter.get("stateful_spawn")
    interpolated = emitter.get("interpolated_spawning", True)
    if type(interpolated) is not bool:
        raise LoweringError("interpolated_spawning must be boolean")
    tick = emitter.get("preview_emitter_tick", 0)
    burst_time = emitter.get("burst_time", 0.0)
    if type(burst_time) not in {int, float} or not math.isfinite(burst_time) or burst_time < 0:
        raise LoweringError("Burst time must be a finite, nonnegative number")
    if (type(count) is not int or not 0 <= count < 2**31
            or type(rate) not in {int, float} or not math.isfinite(rate) or rate < 0
            or sum((count > 0, rate > 0, distance is not None, stateful is not None)) != 1 or rate and burst_time
            or distance is not None and (not isinstance(distance, dict) or burst_time)
            or stateful is not None and (not isinstance(stateful, dict) or burst_time
                or not {"state", "groups"} <= set(stateful) or set(stateful) - {"state", "groups", "shader_inputs"}
                or not isinstance(stateful.get("shader_inputs", {}), dict) or not isinstance(stateful["state"], dict)
                or not isinstance(stateful["groups"], list) or not stateful["groups"])):
        raise LoweringError("Select one positive spawn rate, burst, or distance schedule")
    if type(tick) is not int or not -2**31 <= tick < 2**31:
        raise LoweringError("The emitter tick must fit signed i32")
    global_slot = emitter.get("global_uniform_slot", 1)
    if global_slot is not None and (type(global_slot) is not int or not 1 <= global_slot < 2**31):
        raise LoweringError("Global uniform slot must be a positive integer or None")
    host = {
        "vthreadid.x": operation("int_add", {"input": "existing_count"}, {"input": "spawn_index"}),
        "vthreadid.y": 0,
        "vniagaraexistingcount.x": {"input": "existing_count"},
        "cb0[0][9].z": 64,
        "cb0[0][9].w": operation("int_add", tick, {"input": "dispatch_tick"}) if rate or distance is not None or stateful is not None else tick,
        "cb0[0][20].x": {"input": "spawned_count"},
        "cb0[0][20].y": 0,
        "cb0[0][22].z": 0,
    }
    if global_slot is not None:
        host[f"cb{global_slot}[{global_slot}][0].x"] = {"input": "delta_time"}
        host[f"cb{global_slot}[{global_slot}][0].y"] = operation("div", 1.0, {"input": "delta_time"})
        time_origin = emitter.get("preview_engine_time_origin")
        if time_origin is not None:
            if type(time_origin) not in {int, float} or not math.isfinite(time_origin):
                raise LoweringError("Engine time origin must be finite")
            host[f"cb{global_slot}[{global_slot}][0].z"] = operation(
                "add", time_origin, operation("add", {"input": "elapsed"}, {"input": "delta_time"})
            )
    if distance is not None or stateful is not None:
        host["vniagaraspawngroup.x"] = {"input": "spawn_group"}
    if stateful is not None:
        host["vniagaragroupoffset.x"] = {"input": "spawn_group_offset"}
    defaults = emitter.get("uniforms", {})
    if host.keys() & defaults.keys():
        raise LoweringError("Runtime uniform names collide with the dispatch model")
    tables = emitter.get("tables", {})
    float_arrays = emitter.get("float_arrays", {})
    indexed_buffers = emitter.get("indexed_buffers", {})
    attachment_buffers = emitter.get("attachment_buffers", {})
    attachment_slots = tuple(attachment_buffers.values())
    float_buffers = tables.keys() | float_arrays.keys()
    if (tables.keys() & float_arrays.keys() or float_buffers & abi["branch"]["particle_inputs"].keys()):
        raise LoweringError("Curve or array resources collide with other shader buffers")
    if not isinstance(indexed_buffers, dict) or indexed_buffers.keys() & (float_buffers | abi["branch"]["particle_inputs"].keys()):
        raise LoweringError("Indexed buffers conflict with other shader buffers")
    buffer_slots = {item["register"].lower() for item in program["resource_inventory"]
                    if item["opcode"].lower() == "dcl_resource_buffer"}
    for slot, buffer_lanes in indexed_buffers.items():
        if (slot not in buffer_slots or not re.fullmatch(r"t\d+", slot) or not isinstance(buffer_lanes, dict) or not buffer_lanes
                or any(lane not in ("x", "y", "z", "w") or not isinstance(data, dict)
                       or set(data) != {"type", "values"} or data["type"] not in ("FLOAT", "INT")
                       or not isinstance(data["values"], list) or not data["values"]
                       for lane, data in buffer_lanes.items())):
            raise LoweringError(f"Invalid indexed shader buffer {slot}")
    curve_outputs = emitter.get("curve_outputs", {})
    fields = emitter.get("vector_fields", {})
    samplers = emitter.get("vector_field_samplers", {})
    scene_textures = emitter.get("scene_textures", {})
    scene_view = emitter.get("scene_view")
    wind_textures = emitter.get("wind_textures", {})
    wind_descriptors = emitter.get("wind_descriptors", {})
    if wind_textures.keys() != wind_descriptors.keys():
        raise LoweringError("Wind textures and their shader descriptors must match")
    if bool(scene_textures) != (scene_view is not None):
        raise LoweringError("Scene textures require an explicit scene view")
    if (not isinstance(fields, dict) or not isinstance(samplers, dict) or fields.keys() != samplers.keys()
            or fields.keys() & (float_buffers | indexed_buffers.keys() | abi["branch"]["particle_inputs"].keys())):
        raise LoweringError("Vector field resources conflict with other bindings or lack samplers")
    if fields:
        declarations = {re.sub(r"\s+", "", inst["text"].lower()) for inst in program["instructions"]
                        if _op(inst).startswith("dcl_")}
        for slot, sampler in samplers.items():
            if (not re.fullmatch(r"t\d+", slot) or not re.fullmatch(r"s\d+", sampler)
                    or f"dcl_resource_texture3d(float,float,float,float){slot}[{slot[1:]}:{slot[1:]}],space=0" not in declarations
                    or f"dcl_sampler{sampler}[{sampler[1:]}:{sampler[1:]}],mode_default,space=0" not in declarations):
                raise LoweringError(f"Missing float texture3D or standard sampler declaration for {slot}")
    for binding in float_buffers:
        if not re.fullmatch(r"t(?:0|[1-9][0-9]*)", binding):
            raise LoweringError(f"Invalid scalar lookup table descriptor {binding}")
        declaration = r"^\s*dcl_resource_buffer +\(float,float,float,float\) +" + binding + r"\["
        if not any(re.match(declaration, inst["text"], re.IGNORECASE)
                   for inst in program["instructions"] if _op(inst) == "dcl_resource_buffer"):
            raise LoweringError(f"No matching float buffer declaration for {binding}")
    for binding, samples in float_arrays.items():
        if (not isinstance(samples, list) or not 0 < len(samples) <= 1024
                or any(type(value) not in {int, float} or not math.isfinite(value) for value in samples)):
            raise LoweringError(f"Invalid float array values for {binding}")
    for binding, table in tables.items():
        samples = table["samples"] if isinstance(table, dict) else table
        channels = table.get("channels", 1) if isinstance(table, dict) else 1
        if (type(channels) is not int or not 1 <= channels <= 4
                or not isinstance(samples, list) or not 0 < len(samples) <= channels * 1024
                or len(samples) % channels
                or any(type(value) not in {int, float} or not math.isfinite(value) for value in samples)):
            raise LoweringError(f"Invalid lookup table values for {binding}")
        if isinstance(table, dict) and (
            table.get("num_samples_minus_one") != len(samples) // channels - 1
            or not all(type(table.get(field)) in {int, float} and math.isfinite(table[field])
                       for field in ("min_time", "inv_time_range"))
            or table["inv_time_range"] < 0
        ):
            raise LoweringError(f"Invalid scalar lookup curve domain for {binding}")
    preview_ids = emitter.get('preview_particle_ids', False)
    if type(preview_ids) is not bool:
        raise LoweringError('preview_particle_ids must be boolean')
    spawn = _phase(program, abi, "spawn", {**host, **defaults}, reads, captures, output_types,
                   tables, curve_outputs, samplers, scene_textures, wind_descriptors, preview_ids,
                   emitter.get("particle_reader"), float_arrays=float_arrays, indexed_buffers=indexed_buffers,
                   attachment_slots=attachment_slots)
    existing = _phase(program, abi, "existing", {**host, **defaults}, reads, captures, output_types,
                      tables, curve_outputs, samplers, scene_textures, wind_descriptors, preview_ids,
                      emitter.get("particle_reader"), float_arrays=float_arrays, indexed_buffers=indexed_buffers,
                      attachment_slots=attachment_slots)
    attrs = {slot: "INT" if scalar == "int" else "FLOAT" for slot, scalar in output_types.items()}
    attrs[_ALIVE] = "BOOLEAN"
    if "renderer" in emitter and "renderers" in emitter:
        raise LoweringError("Use renderer or renderers for an emitter")
    renderer_bindings = emitter.get("renderers") or [emitter["renderer"]]
    renderers, renderer_attrs, derived = _renderer_fields(renderer_bindings, lanes, sprite_rotation_degrees=True)
    renderer_fields = {"renderer": renderers[0]} if len(renderers) == 1 else {"renderers": renderers}
    attrs.update(renderer_attrs)

    create = [assign(slot, value) for slot, value in spawn.items()]
    # All returns of one dispatch read the prior dataset. Stage writes into
    # separate fields before committing, independent of physical store order.
    changed = [(slot, value) for slot, value in existing.items() if value != attribute(slot)]
    pending = {slot: "niagara_pending." + slot for slot, _ in changed}
    attrs.update({pending[slot]: attrs[slot] for slot, _ in changed})
    update = [assign(pending[slot], value) for slot, value in changed]
    update.extend(assign(slot, attribute(pending[slot])) for slot, _ in changed)
    return {
        "name": emitter["name"], "burst_count": count, "burst_time": burst_time, "spawn_rate": rate,
        "spawn_rate_start": emitter.get("spawn_rate_start", 0.0),
        "spawn_rate_stop": emitter.get("spawn_rate_stop"),
        "attributes": attrs, "spawn": create + derived, "update": update + derived,
        "alive_attribute": _ALIVE, "update_existing_only": True, "dispatch_inputs": True,
        "interpolated_burst_spawn": interpolated and bool(count), "interpolated_rate_spawn": interpolated and bool(rate),
        "advance_emitter_tick": bool(rate or distance is not None or stateful is not None
                                     or {"input": "dispatch_tick"} in defaults.values()),
        **({"stateful_spawn": stateful} if stateful is not None else {}),
        **({"owner_motion": True} if emitter.get("owner_motion") is True else {}),
        **({"distance_spawn": distance} if distance is not None else {}),
        **({"vector_fields": fields} if fields else {}),
        **({"indexed_buffers": indexed_buffers} if indexed_buffers else {}),
        **({"attachment_buffers": attachment_buffers} if attachment_buffers else {}),
        **({"scene_view": scene_view} if scene_view is not None else {}),
        **({"wind_textures": wind_textures} if wind_textures else {}),
        **renderer_fields,
    }


def _load_emitter(base, emitter):
    inspection = json.loads((base / emitter["inspection"]).read_text(encoding="utf-8-sig"))
    records = inspection["shaders"]
    interfaces = inspection["shader_map"]["data_interface_classes"]
    if len(records) != 1 or any(not name.endswith(".NiagaraDataInterfaceCurve") for name in interfaces):
        raise LoweringError("Only one shader and explicitly bound scalar curve interfaces are supported")
    if interfaces and not emitter.get("tables"):
        raise LoweringError("The shader uses curves; supply the cooked lookup tables")
    reference = records[0]
    payload = (base / emitter["shader"]).read_bytes()
    if hashlib.sha256(payload).hexdigest() != reference["sha256"]:
        raise LoweringError("Shader payload SHA-256 does not match the resolved cooked shader map")
    layout = json.loads((base / emitter["layout"]).read_text(encoding="utf-8-sig"))
    provenance = layout.get("provenance", {})
    if (provenance.get("package") != inspection["asset"]
            or provenance.get("export_name") != inspection["script"]
            or provenance.get("export_sha256") != inspection["shader_map"]["export_sha256"]):
        raise LoweringError("Cooked attribute layout does not match the shader's asset and script")
    shader, _ = parse_ue_sm5_payload(payload, extra_prefix_u32=True)
    program = parse_program(disassemble(shader, hex_literals=True))
    spec = compile_emitter(program, layout, emitter)
    return spec, {
        "asset": inspection["asset"], "script": inspection["script"],
        "shader_map_hash": inspection["shader_map"]["resource_hash"],
        "shader_sha256": reference["sha256"],
    }


def pack_system(name, results, omissions):
    if not results:
        raise LoweringError("The binding document contains no emitters")
    identities = [identity for _, identity in results]
    if len({identity["asset"] for identity in identities}) != 1:
        raise LoweringError("Emitters in a binding document must belong to one game system")
    return {
        "schema": "talisman-niagara-program-1",
        "name": name, "emitters": [item[0] for item in results],
        "source": {
            **identities[0], "kind": "cooked_dxbc",
            "translation": "particle ABI and symbolic DXBC stages",
            "shaders": identities,
            "omissions": omissions,
        },
    }


def compile_system(path):
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    results = [_load_emitter(path.parent, entry) for entry in document["emitters"]]
    return pack_system(document["name"], results, document.get("omissions", []))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bindings", type=Path, help="Recovered schedule, renderer, and runtime values")
    parser.add_argument("output", type=Path, help="New .niagara.json Blender program")
    args = parser.parse_args()
    try:
        compiled = compile_system(args.bindings)
        encoded = json.dumps(compiled, indent=2, allow_nan=False)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(args.output)


if __name__ == "__main__":
    main()
