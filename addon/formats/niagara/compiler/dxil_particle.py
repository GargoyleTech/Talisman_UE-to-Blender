"""Recover the Niagara particle IO contract from a textual DXIL kernel.

Treat each typed particle buffer as a scalar structure-of-arrays resource.
Component addresses are checked against the dispatch or packed particle index
plus a constant multiple of the matching read or write stride.
"""


from dataclasses import asdict, dataclass
from functools import cache
import math
import struct
import re
from .dxil_ir import DXILParseError, parse_number, ssa_ref


class ParticleABIError(ValueError):
    pass


@dataclass(frozen=True)
class Access:
    kind: str
    scalar: str
    lane: int
    value: str
    line: int


_RESOURCE = {
    "InputFloat": ("input", "float", "f32"),
    "InputInt": ("input", "int", "i32"),
    "RWOutputFloat": ("output", "float", "f32"),
    "RWOutputInt": ("output", "int", "i32"),
}


_REGISTER_CLASS = {"t": 0, "u": 1, "cb": 2, "s": 3}
PERSISTENT_ID_RESOURCES = {"FreeIDList", "RWIDToIndexTable"}


_BINDING = re.compile(
    r'%dx.types.ResBind \{ i32 (\d+), i32 (\d+), i32 (\d+), i8 (\d+) \}'
)


def token(operand):
    """Read a simple scalar or SSA reference from a typed or untyped argument."""
    return operand.rsplit(None, 1)[-1]


def _dxop(inst):
    return (inst.call_name or "").removeprefix("dx.op.").split(".", 1)[0] if inst else ""


def _phase_paths(function, defs, dispatch, stop, existing_count, spawned_count, static_comparisons,
                 can_speculate, reader_blocks=frozenset()):
    """Select paths for an active point inside the matching dispatch range."""
    def operands(inst):
        return [token(item) for item in inst.operands if not item.startswith("!")]

    comparisons = {
        (inst.operands[0].split()[0], *operands(inst)): "%" + ref
        for ref, inst in defs.items() if inst.opcode == "icmp"
    }
    i, old, new = ("%" + ref for ref in (dispatch, existing_count, spawned_count))
    totals = ["%" + ref for ref, inst in defs.items()
              if inst.opcode == "add" and set(operands(inst)) == {old, new}]
    if len(totals) != 1:
        raise ParticleABIError("Could not identify active dispatch size")
    end = totals[0]
    inside = comparisons.get(("ult", i, end))
    old_test = comparisons.get(("ult", i, old))
    new_test = comparisons.get(("uge", i, old))
    conjunctions = {
        frozenset(operands(inst)): "%" + ref
        for ref, inst in defs.items()
        if inst.opcode == "and" and inst.operands[0].startswith("i1 ")
    }
    existing = conjunctions.get(frozenset((inside, old_test)))
    spawn = conjunctions.get(frozenset((inside, new_test)))
    if not existing or not spawn:
        raise ParticleABIError("Could not prove existing and spawn dispatch gates")

    blocks = {block.label: block for block in function.blocks}
    predecessors = {label: set() for label in blocks}
    for block in function.blocks:
        term = block.instructions[-1]
        if term.opcode == "br":
            for operand in term.operands:
                if operand.startswith("label %"):
                    predecessors[token(operand).removeprefix("%")].add(block.label)
    paths = {}
    for phase in ("existing", "spawn"):
        # Use the count-buffer read path. A host binds the logical existing
        # count directly, including zero for an empty or absent GPU dataset.
        predicates = {**static_comparisons, existing: phase == "existing", spawn: phase == "spawn"}
        label = function.blocks[0].label
        entry = blocks[label].instructions[-1]
        predicates[token(entry.operands[0])] = False
        path = []
        diamonds = {}
        while label not in path:
            path.append(label)
            if label == stop:
                paths[phase] = (path, predicates, diamonds)
                break
            terminator = blocks[label].instructions[-1]
            condition, *targets = operands(terminator)
            if terminator.opcode != "br":
                raise ParticleABIError(f"Unexpected terminator before compaction at {label}")
            if not targets:
                label = condition.removeprefix("%")
            elif condition in predicates:
                label = targets[0 if predicates[condition] else 1].removeprefix("%")
            else:
                # A single straight-line arm and an immediate join form a
                # scalar diamond. Preserve both arms and select each join phi
                # at runtime; do not speculate arbitrary control flow.
                yes, no = (target.removeprefix("%") for target in targets)
                def next_block(arm):
                    end = blocks[arm].instructions[-1]
                    if end.opcode != "br" or len(end.operands) != 1:
                        return None
                    return token(end.operands[0]).removeprefix("%")
                yes_join, no_join = next_block(yes), next_block(no)
                if yes_join == no:
                    arms, join, true_pred, false_pred = (yes,), no, yes, label
                elif no_join == yes:
                    arms, join, true_pred, false_pred = (no,), yes, label, no
                elif yes_join is not None and yes_join == no_join:
                    arms, join, true_pred, false_pred = (yes, no), yes_join, yes, no
                else:
                    # Find a single reconvergence of an acyclic tree of pure
                    # arms. No side entries or shared interior blocks are
                    # permitted, and each join predecessor identifies one leaf.
                    def distances(start):
                        result, queue = {}, [(start, 0)]
                        for node, depth in queue:
                            if node in result or node not in blocks or depth > 64:
                                continue
                            result[node] = depth
                            end = blocks[node].instructions[-1]
                            if end.opcode == 'br':
                                queue.extend((token(x).removeprefix('%'), depth + 1)
                                             for x in end.operands if x.startswith('label %'))
                        return result
                    left, right = distances(yes), distances(no)
                    candidates = sorted(left.keys() & right.keys(),
                                        key=lambda x: (max(left[x], right[x]), left[x] + right[x]))
                    matched = None
                    for candidate in candidates:
                        visited, leaves, ordered = set(), set(), []
                        def tree(node, predecessor):
                            if node == candidate:
                                if predecessor in leaves:
                                    raise ValueError()
                                leaves.add(predecessor)
                                return predecessor
                            if (node in visited or node in path or node not in blocks
                                    or predecessors[node] != {predecessor}):
                                raise ValueError()
                            visited.add(node)
                            ordered.append(node)
                            body = blocks[node].instructions
                            if (node not in reader_blocks and any(not can_speculate(x) for x in body[:-1])):
                                raise ValueError()
                            end = body[-1]
                            if end.opcode != 'br':
                                raise ValueError()
                            values = operands(end)
                            if len(values) == 1:
                                return tree(values[0].removeprefix('%'), node)
                            if len(values) != 3:
                                raise ValueError()
                            return (values[0], tree(values[1].removeprefix('%'), node),
                                    tree(values[2].removeprefix('%'), node))
                        try:
                            choice = (condition, tree(yes, label), tree(no, label))
                            inactive = predecessors[candidate] - leaves
                            # A predecessor on the already-selected phase path
                            # may have an edge to the join that the proven
                            # dispatch predicate excludes in this phase.
                            for predecessor in inactive:
                                if predecessor not in path:
                                    raise ValueError()
                                end = blocks[predecessor].instructions[-1]
                                args = operands(end)
                                if (end.opcode != 'br' or len(args) != 3 or args[0] not in predicates
                                        or args[1 if predicates[args[0]] else 2].removeprefix('%') == candidate):
                                    raise ValueError()
                            if (not leaves <= predecessors[candidate] or candidate in path
                                    or candidate in diamonds):
                                raise ValueError()
                        except (ValueError, RecursionError):
                            continue
                        matched = candidate, ordered, choice, inactive
                        break
                    if matched is None:
                        raise ParticleABIError(f"Unresolved dispatch branch at line {terminator.line}")
                    join, arms, choice, inactive = matched
                    path.extend(arms)
                    diamonds[join] = {'choice': choice, 'inactive': inactive}
                    label = join
                    continue
                if (predecessors[join] != {true_pred, false_pred}
                        or any(predecessors[arm] != {label}
                               or (arm not in reader_blocks and any(
                                   not can_speculate(inst) for inst in blocks[arm].instructions[:-1]))
                               for arm in arms)):
                    raise ParticleABIError(f"Unsafe runtime branch at line {terminator.line}")
                if any(arm in path for arm in arms) or join in path or join in diamonds:
                    raise ParticleABIError(f"Unsupported overlapping branch at line {terminator.line}")
                path.extend(arms)
                diamonds[join] = (condition, true_pred, false_pred)
                label = join
        else:
            raise ParticleABIError("Dispatch path loops before compaction")
    return paths


def _binding_resolvers(defs, reflection):
    resources = {(_REGISTER_CLASS[item["register_class"]], item["register"]): item
                 for item in reflection["resources"] if item["count"] == 1}

    @cache
    def binding(reference):
        inst = defs.get(reference)
        if inst is None:
            return None
        op = _dxop(inst)
        if op == "annotateHandle":
            return binding(ssa_ref(inst.operands[1]))
        if op == "createHandleFromBinding":
            declaration = inst.operands[1]
            match = _BINDING.fullmatch(declaration)
            if declaration == "%dx.types.ResBind zeroinitializer":
                lower, upper, space, resource_class = 0, 0, 0, 0
            elif match:
                lower, upper, space, resource_class = map(int, match.groups())
            else:
                raise ParticleABIError(f"Could not parse DXIL binding at line {inst.line}")
            if space or lower != upper or token(inst.operands[2]) != str(lower):
                raise ParticleABIError(f"Unsupported ranged or dynamic binding at line {inst.line}")
            resource = resources.get((resource_class, lower))
            if resource is None:
                raise ParticleABIError(f"Missing reflected binding at line {inst.line}")
            return resource["name"]
        return None

    @cache
    def uniform(reference):
        inst = defs.get(reference)
        if inst is None or inst.opcode != "extractvalue":
            return None
        load = defs.get(ssa_ref(inst.operands[0]))
        if load is None or _dxop(load) != "cbufferLoadLegacy":
            return None
        register = token(load.operands[2])
        if not register.isdecimal():
            return None
        return binding(ssa_ref(load.operands[1])), int(register) * 16 + int(inst.operands[1]) * 4

    return binding, uniform


def recover_particle_io(function, reflection, *, reader_resources=frozenset()):
    """Return verified addresses, survival value, and compacted output base."""
    instructions = [inst for block in function.blocks for inst in block.instructions]
    defs = {inst.result: inst for inst in instructions if inst.result is not None}
    binding, uniform = _binding_resolvers(defs, reflection)
    globals_fields = {field["name"]: field for buffer in reflection["constant_buffers"]
                      if buffer["name"] == "$Globals" for field in buffer["fields"]}
    stride_fields = {"input": "ComponentBufferSizeRead", "output": "ComponentBufferSizeWrite"}
    if not set(stride_fields.values()) <= globals_fields.keys():
        raise ParticleABIError("Missing reflected particle buffer strides")

    def shape(operand, stride, base):
        """Return (base coefficient, stride coefficient, immediate)."""
        value = token(operand)
        reference = ssa_ref(operand)
        if reference is None:
            return 0, 0, int(value)
        if reference == base:
            return 1, 0, 0
        if uniform(reference) == ("$Globals", stride):
            return 0, 1, 0
        inst = defs[reference]
        if inst.opcode in {"add", "mul", "shl"}:
            left, right = (shape(child, stride, base) for child in inst.operands)
            if inst.opcode == "add":
                return tuple(a + b for a, b in zip(left, right))
            if inst.opcode == "shl":
                if right[:2] == (0, 0) and 0 <= right[2] <= 31:
                    return tuple(item << right[2] for item in left)
            elif left[:2] == (0, 0):
                return tuple(left[2] * item for item in right)
            elif right[:2] == (0, 0):
                return tuple(right[2] * item for item in left)
        raise ParticleABIError(f"Unsupported affine address input {value} at line {inst.line}")

    accesses, bases = [], {}
    id_accesses = {}
    for inst in instructions:
        op = _dxop(inst)
        if op not in {"bufferLoad", "bufferStore"}:
            continue
        resource = binding(ssa_ref(inst.operands[1]))
        if resource in PERSISTENT_ID_RESOURCES:
            if resource in id_accesses:
                raise ParticleABIError(f"Unexpected extra persistent ID access at line {inst.line}")
            id_accesses[resource] = inst
            continue
        if resource in {"StaticInputFloat", "RWInstanceCounts", *reader_resources} and op == "bufferLoad":
            continue  # Static curve LUT and old dispatch count.
        if resource not in _RESOURCE:
            raise ParticleABIError(f"Unexpected particle resource {resource} at line {inst.line}")
        kind, scalar, value_type = _RESOURCE[resource]
        if inst.call_name.rsplit(".", 1)[-1] != value_type:
            raise ParticleABIError(f"Unexpected scalar buffer type at line {inst.line}")
        if (op == "bufferLoad") != (kind == "input"):
            raise ParticleABIError(f"Unexpected access direction at line {inst.line}")
        if token(inst.operands[3]) != "undef":
            raise ParticleABIError(f"Expected scalar typed buffer index at line {inst.line}")
        address = inst.operands[2]
        base = bases.setdefault(kind, ssa_ref(address))
        if base is None:
            raise ParticleABIError(f"Expected an SSA particle index at line {inst.line}")
        stride = globals_fields[stride_fields[kind]]["offset"]
        base_factor, ordinal, immediate = shape(address, stride, base)
        if base_factor != 1 or immediate or ordinal < 0:
            raise ParticleABIError(f"Unsupported particle address at line {inst.line}")
        if kind == "input":
            value = "%" + inst.result
        else:
            values = {token(arg) for arg in inst.operands[4:8]}
            if len(values) != 1 or token(inst.operands[8]) != "15":
                raise ParticleABIError(f"Expected broadcast scalar typed buffer store at line {inst.line}")
            value = values.pop()
        accesses.append(Access(kind, scalar, ordinal, value, inst.line))

    if set(bases) != {"input", "output"}:
        raise ParticleABIError("Expected existing and packed particle address bases")
    outputs = [access for access in accesses if access.kind == "output"]
    output_slots = {(access.scalar, access.lane) for access in outputs}
    if len(output_slots) != len(outputs) or not all(
        (access.scalar, access.lane) in output_slots for access in accesses
    ):
        raise ParticleABIError("Overlapping output lanes or missing outputs for persistent inputs")

    output_lines = {access.line for access in outputs}
    store_blocks = [block for block in function.blocks
                    if any(inst.line in output_lines for inst in block.instructions)]
    if len(store_blocks) != 1:
        raise ParticleABIError("Particle stores do not share a single compacted-write block")
    store_block = store_blocks[0]
    branches = [inst for inst in instructions
                if inst.opcode == "br" and len(inst.operands) >= 3
                and token(inst.operands[1]) == "%" + store_block.label]
    if len(branches) != 1:
        raise ParticleABIError("Expected one conditional entrance into the particle store block")
    survivor = ssa_ref(branches[0].operands[0])
    if survivor is None:
        raise ParticleABIError("Expected an SSA particle survival value")
    free_id, id_lane = None, None
    if id_accesses:
        free_id, id_lane = _recover_persistent_ids(id_accesses, defs, outputs, bases["output"], survivor)
    return {
        "dispatch_index": "%" + bases["input"],
        "packed_index": "%" + bases["output"],
        "survivor": "%" + survivor,
        "accesses": [asdict(access) for access in accesses],
        "free_id": free_id,
        "id_lane": id_lane,
    }


def _recover_persistent_ids(accesses, defs, outputs, packed_index, survivor):
    """Identify the allocator read and write-only lookup table for a saved ID lane."""
    load = accesses.get("FreeIDList")
    store = accesses.get("RWIDToIndexTable")
    if (not load or not store or load.call_name != "dx.op.bufferLoad.i32"
            or store.call_name != "dx.op.bufferStore.i32" or len(load.operands) != 4
            or len(store.operands) != 9 or token(load.operands[3]) != "undef"
            or token(store.operands[3]) != "undef" or token(store.operands[8]) != "15"
            or any(ssa_ref(value) != packed_index for value in store.operands[4:8])):
        raise ParticleABIError("Unsupported persistent ID allocation and lookup table")
    extract = [inst for inst in defs.values()
               if inst.opcode == "extractvalue" and ssa_ref(inst.operands[0]) == load.result]
    if len(extract) != 1 or extract[0].operands[1] != "0":
        raise ParticleABIError("Expected one scalar free ID")
    index = defs.get(ssa_ref(store.operands[2]))
    if (not index or index.opcode != "select" or ssa_ref(index.operands[0]) != survivor
            or token(index.operands[2]) != "-1"):
        raise ParticleABIError("Unsupported persistent ID lookup index")
    lane = [output.lane for output in outputs
            if output.scalar == "int" and output.value == token(index.operands[1])]
    if len(lane) != 1:
        raise ParticleABIError("Expected one saved particle ID lane")
    return "%" + extract[0].result, lane[0]


def _static_comparisons(defs, uniform, uniforms):
    """Prove branch predicates from literal and supplied uniform values.

    Only bounded typed operations used by observed control flow are
    evaluated. Unknown, dynamic, malformed, and cyclic expressions remain
    unspecialized and follow the ordinary fail-closed CFG handling.
    """
    active = set()
    memo = {}

    def value(raw, kind):
        raw = token(raw)
        key = (raw, kind)
        if key in memo:
            return memo[key]
        if key in active or len(active) >= 128:
            return None
        if not raw.startswith('%'):
            if kind == 'i1' and raw in ('true', 'false'):
                return raw == 'true'
            try:
                n = parse_number(raw)
            except DXILParseError:
                return None
            if kind == 'i32' and type(n) is int and -(2**31) <= n < 2**32:
                return n & 0xffffffff
            if kind == 'float' and type(n) in (int, float) and math.isfinite(n):
                try:
                    f = struct.unpack('<f', struct.pack('<f', n))[0]
                except (OverflowError, struct.error):
                    return None
                return f if math.isfinite(f) and f == n else None
            return None
        active.add(key)
        result = None
        try:
            ref = raw[1:]
            slot = uniform(ref)
            if kind == 'i32' and slot is not None:
                n = uniforms.get((*slot, 'i32'))
                if type(n) is int and -(2**31) <= n < 2**32:
                    result = n & 0xffffffff
            if kind == 'float' and slot is not None:
                n = uniforms.get((*slot, 'float'))
                if type(n) in (int, float) and math.isfinite(n):
                    try:
                        f = struct.unpack('<f', struct.pack('<f', n))[0]
                        if math.isfinite(f) and f == n:
                            result = f
                    except (OverflowError, struct.error):
                        pass
            inst = defs.get(ref)
            if result is None and inst is not None:
                a = inst.operands
                if inst.opcode == 'icmp' and kind == 'i1' and len(a) == 2:
                    head = a[0].split()
                    if len(head) == 3 and head[0] in ('eq', 'ne') and head[1] == 'i32':
                        left, right = value(head[2], 'i32'), value(a[1], 'i32')
                        if left is not None and right is not None:
                            result = (left == right) if head[0] == 'eq' else (left != right)
                elif inst.opcode == 'fadd' and kind == 'float' and len(a) == 2:
                    left, right = value(a[0], 'float'), value(a[1], 'float')
                    if left is not None and right is not None:
                        total = left + right
                        try:
                            rounded = struct.unpack('<f', struct.pack('<f', total))[0]
                            # Exact additions avoid fast-math reassociation changing a branch.
                            if (math.isfinite(rounded) and rounded == total and left >= 0 and right >= 0
                                    and left.is_integer() and right.is_integer() and total <= 2**24):
                                result = rounded
                        except (OverflowError, struct.error):
                            pass
                elif inst.opcode == 'fcmp' and kind == 'i1' and len(a) == 2:
                    head = a[0].split()
                    if len(head) >= 3 and head[-2] == 'float' and head[-3] == 'ogt':
                        left, right = value(head[-1], 'float'), value(a[1], 'float')
                        if left is not None and right is not None:
                            result = left > right
                elif inst.opcode == 'select' and kind == 'i32' and len(a) == 3:
                    if a[0].startswith('i1 ') and all(x.startswith('i32 ') for x in a[1:]):
                        cond = value(a[0], 'i1')
                        if cond is not None:
                            result = value(a[1] if cond else a[2], 'i32')
                elif inst.opcode == 'zext' and kind == 'i32' and len(a) == 1:
                    match = re.fullmatch(r'i1 (\S+) to i32', a[0])
                    if match:
                        v = value(match.group(1), 'i1')
                        if v is not None:
                            result = int(v)
                elif inst.opcode in ('or', 'and', 'xor') and kind == 'i32' and len(a) == 2 and a[0].startswith('i32 '):
                    left, right = value(a[0], 'i32'), value(a[1], 'i32')
                    if left is not None and right is not None:
                        result = {'or': lambda: left | right, 'and': lambda: left & right,
                                  'xor': lambda: left ^ right}[inst.opcode]()
        finally:
            active.remove(key)
        memo[key] = result
        return result

    results = {}
    for name, inst in defs.items():
        if inst.opcode in ('icmp', 'fcmp'):
            known = value('%' + name, 'i1')
            if known is not None:
                results['%' + name] = known
    return results


def recover_phase_paths(function, reflection, contract, *, uniforms=None, reader_blocks=frozenset()):
    """Trace live update/spawn paths and identify the selected incoming phi values."""
    blocks = {block.label: block for block in function.blocks}
    defs = {inst.result: inst for block in function.blocks for inst in block.instructions
            if inst.result is not None}
    binding, uniform = _binding_resolvers(defs, reflection)
    globals_fields = {field["name"]: field["offset"] for buffer in reflection["constant_buffers"]
                      if buffer["name"] == "$Globals" for field in buffer["fields"]}
    if not {"SpawnedInstances", "ReadInstanceCountOffset"} <= globals_fields.keys():
        raise ParticleABIError("Missing reflected instance-count fields")
    survivor = contract["survivor"]
    stop_blocks = [block.label for block in function.blocks if any(
        inst.opcode == "zext" and inst.operands == [f"i1 {survivor} to i32"]
        for inst in block.instructions
    )]
    if len(stop_blocks) != 1:
        raise ParticleABIError("Could not find the beginning of group compaction")

    # The first conditional selects an absent (zero) count or a GPU count
    # read. Verify both arms converge on the same old-count phi.
    entry = function.blocks[0].instructions[-1]
    if entry.opcode != "br" or len(entry.operands) < 3:
        raise ParticleABIError("Expected a conditional instance-count read")
    empty, load = (token(operand).removeprefix("%") for operand in entry.operands[1:3])
    count_branch = defs.get(ssa_ref(entry.operands[0]))
    if (count_branch is None or count_branch.opcode != "icmp"
            or not count_branch.operands[0].startswith("eq i32 ")
            or token(count_branch.operands[1]) != "-1"):
        raise ParticleABIError("Expected the invalid instance-count offset guard")
    load_block = blocks[load].instructions
    if load_block[-1].operands != ["label %" + empty]:
        raise ParticleABIError("Instance-count read does not rejoin dispatch")
    old_candidates = [inst for inst in blocks[empty].instructions if inst.opcode == "phi"
                      and ("0", function.blocks[0].label) in inst.phi_pairs]
    if len(old_candidates) != 1:
        raise ParticleABIError("Could not locate the old-particle count")
    old = old_candidates[0]
    read_value = next((value for value, label in old.phi_pairs if label == load), "")
    read = defs.get(ssa_ref(read_value))
    buffer_load = defs.get(ssa_ref(read.operands[0])) if read and read.opcode == "extractvalue" else None
    offset_ref = ssa_ref(count_branch.operands[0])
    if (_dxop(buffer_load) != "bufferLoad"
            or binding(ssa_ref(buffer_load.operands[1])) != "RWInstanceCounts"
            or read.operands[1] != "0" or len(old.phi_pairs) != 2
            or uniform(offset_ref) != ("$Globals", globals_fields["ReadInstanceCountOffset"])
            or offset_ref != ssa_ref(buffer_load.operands[2])):
        raise ParticleABIError("Old count is not loaded from the guarded offset")

    # Locate SpawnedInstances through the reflected byte offset in $Globals.
    spawn_counts = [inst.result for inst in blocks[empty].instructions
                    if uniform(inst.result) == ("$Globals", globals_fields["SpawnedInstances"])]
    if len(spawn_counts) != 1:
        raise ParticleABIError("Could not locate the spawned-particle count")

    buffers = {block["name"]: block["size"] for block in reflection["constant_buffers"]}

    def can_speculate(inst):
        if inst.opcode in {"fadd", "fsub", "fmul", "fdiv", "icmp", "fcmp"}:
            return True
        if inst.opcode in {'and', 'or', 'xor'} and inst.operands[0].startswith('i1 '):
            return True
        if _dxop(inst) == 'unary' and len(inst.operands) == 2:
            return token(inst.operands[0]) in {'6', '7', '24', '25'}
        if inst.opcode == "extractvalue":
            return uniform(inst.result) is not None
        if _dxop(inst) != "cbufferLoadLegacy":
            return False
        buffer = binding(ssa_ref(inst.operands[1]))
        register = token(inst.operands[2])
        return register.isdecimal() and int(register) * 16 < buffers.get(buffer, 0)

    from .dxil_spawn import guarded_spawn_group_count
    guarded_count = guarded_spawn_group_count(function, reflection, contract)
    if guarded_count:
        reader_blocks = set(reader_blocks) | {guarded_count['arm']}
    static_comparisons = _static_comparisons(defs, uniform, uniforms) if uniforms else {}
    paths = _phase_paths(function, defs, contract["dispatch_index"].removeprefix("%"),
                         stop_blocks[0], old.result, spawn_counts.pop(), static_comparisons,
                         can_speculate, reader_blocks)
    phases = {}
    for phase, (path, predicates, diamonds) in paths.items():
        incoming = {}
        for predecessor, label in zip(path, path[1:]):
            for inst in blocks[label].instructions:
                if inst.opcode != "phi":
                    break
                if label in diamonds:
                    arms = {source: value for value, source in inst.phi_pairs}
                    def select_tree(choice):
                        if isinstance(choice, tuple):
                            condition, yes, no = choice
                            return (condition, select_tree(yes), select_tree(no))
                        if choice not in arms:
                            raise ParticleABIError(f"Unexpected diamond phi at line {inst.line}")
                        return arms[choice]
                    def leaves(choice):
                        return leaves(choice[1]) | leaves(choice[2]) if isinstance(choice, tuple) else {choice}
                    diamond = diamonds[label]
                    choice = diamond['choice'] if isinstance(diamond, dict) else diamond
                    inactive = diamond['inactive'] if isinstance(diamond, dict) else set()
                    if set(arms) != leaves(choice) | inactive:
                        raise ParticleABIError(f"Unexpected diamond phi at line {inst.line}")
                    incoming["%" + inst.result] = select_tree(choice)
                    continue
                selected = [value for value, source in inst.phi_pairs if source == predecessor]
                if len(selected) != 1:
                    raise ParticleABIError(f"Missing incoming value for phi at line {inst.line}")
                incoming["%" + inst.result] = selected[0]
        phases[phase] = {
            "blocks": path, "phi_values": incoming, "predicates": predicates,
            "existing_count": "%" + old.result,
        }
    return phases
