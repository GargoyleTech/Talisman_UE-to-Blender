"""Bind a Niagara DXIL packed spawn-info selection to the host schedule."""


from collections import Counter
from .dxil_ir import ssa_ref
from .dxil_particle import ParticleABIError, _binding_resolvers, _dxop, token


def guarded_spawn_group_count(function, reflection, contract):
    """Recognize the guarded next-record boundary calculation, or return None.

    The only accepted arm is an add, a readonly $Globals cbuffer load, a
    lane-three extract and a float-to-i32 bitcast. Its joined subtraction is
    exactly the current group's particle count. No value from the guarded load
    is speculatively evaluated: the host supplies that count directly.
    """
    defs = {i.result: i for b in function.blocks for i in b.instructions if i.result is not None}
    binding, uniform = _binding_resolvers(defs, reflection)
    fields = {f['name']: f for b in reflection['constant_buffers'] if b['name'] == '$Globals' for f in b['fields']}
    params = fields.get('EmitterSpawnInfoParams', {})
    if params.get('type') != 'float4' or params.get('array_count') != 8 or params.get('offset', -1) % 16:
        return None
    base = params['offset'] // 16
    blocks = {b.label: b for b in function.blocks}
    matches = []
    for block in function.blocks:
        term = block.instructions[-1]
        if term.opcode != 'br' or len(term.operands) != 3:
            continue
        cond = defs.get(ssa_ref(term.operands[0]))
        if not cond or cond.opcode != 'icmp' or len(cond.operands) != 2 or not cond.operands[0].startswith('eq i32 ') or token(cond.operands[1]) != '7':
            continue
        group = ssa_ref(cond.operands[0])
        join = token(term.operands[1]).removeprefix('%')
        arm = token(term.operands[2]).removeprefix('%')
        if join not in blocks or arm not in blocks:
            continue
        ops = blocks[arm].instructions
        if len(ops) != 5 or ops[-1].opcode != 'br' or ops[-1].operands != ['label %' + join]:
            continue
        add, load, extract, cast = ops[:4]
        if (add.opcode != 'add' or {token(x) for x in add.operands} != {'%' + group, str(base + 1)}
                or _dxop(load) != 'cbufferLoadLegacy' or binding(ssa_ref(load.operands[1])) != '$Globals'
                or ssa_ref(load.operands[2]) != add.result or extract.opcode != 'extractvalue'
                or ssa_ref(extract.operands[0]) != load.result or token(extract.operands[1]) != '3'
                or cast.opcode != 'bitcast' or cast.operands != ['float %' + extract.result + ' to i32']):
            continue
        for phi in blocks[join].instructions:
            if phi.opcode != 'phi':
                break
            pairs = dict((pred, value) for value, pred in phi.phi_pairs)
            if set(pairs) != {block.label, arm} or pairs[arm] != '%' + cast.result:
                continue
            fallback = uniform(ssa_ref(pairs[block.label]))
            if fallback != ('$Globals', fields.get('SpawnedInstances', {}).get('offset')):
                continue
            for inst in blocks[join].instructions:
                if inst.opcode != 'sub' or token(inst.operands[0]) != '%' + phi.result:
                    continue
                current = defs.get(ssa_ref(inst.operands[1]))
                if not current or current.opcode != 'bitcast' or not current.operands[0].endswith(' to i32'):
                    continue
                cur_extract = defs.get(ssa_ref(current.operands[0].split(' to ', 1)[0]))
                cur_load = defs.get(ssa_ref(cur_extract.operands[0])) if cur_extract and cur_extract.opcode == 'extractvalue' else None
                cur_add = defs.get(ssa_ref(cur_load.operands[2])) if _dxop(cur_load) == 'cbufferLoadLegacy' else None
                if (not cur_extract or token(cur_extract.operands[1]) != '3' or not cur_add or cur_add.opcode != 'add'
                        or binding(ssa_ref(cur_load.operands[1])) != '$Globals'
                        or {token(x) for x in cur_add.operands} != {'%' + group, str(base)}):
                    continue
                matches.append({'arm': arm, 'next_load': load.result, 'current_load': cur_load.result,
                                'count': inst.result})
    if len(matches) > 1:
        raise ParticleABIError('Ambiguous guarded spawn group count')
    return matches[0] if matches else None


def recover_spawn_inputs(function, reflection, contract, spawn_path):
    """Prove that a dynamic cbuffer load selects the scheduled spawn group.

    The simulation host has already assigned each new particle to a record.
    This replaces the GPU search over eight integer group boundaries with
    the corresponding host inputs. LLVM bitcasts of packed integer fields
    take the integer values, preserving their bits without a float round trip.
    """
    defs = {inst.result: inst for block in function.blocks if block.label in spawn_path["blocks"]
            for inst in block.instructions if inst.result is not None}
    binding, uniform = _binding_resolvers(defs, reflection)
    fields = {field["name"]: field for buffer in reflection["constant_buffers"]
              if buffer["name"] == "$Globals" for field in buffer["fields"]}
    offsets = fields.get("EmitterSpawnInfoOffsets", {})
    params = fields.get("EmitterSpawnInfoParams", {})
    if (offsets.get("type"), offsets.get("array_count"), params.get("type"),
            params.get("array_count")) != ("int4", 2, "float4", 8):
        raise ParticleABIError("Expected eight reflected Niagara spawn records")
    if offsets["offset"] % 16 or params["offset"] % 16:
        raise ParticleABIError("Misaligned Niagara spawn records")
    base_register = params["offset"] // 16

    def terms(operand):
        inst = defs.get(ssa_ref(operand))
        if inst is None:
            return int(token(operand)), []
        args = inst.operands
        if inst.opcode == "add":
            left, right = map(terms, args)
            return left[0] + right[0], left[1] + right[1]
        if inst.opcode == "zext" and args[0].endswith(" to i32"):
            return 0, [ssa_ref(args[0].removesuffix(" to i32"))]
        if inst.opcode == "select":
            yes, no = (int(token(arg)) for arg in args[1:])
            if yes == no + 1:
                return no, [ssa_ref(args[0])]
        raise ParticleABIError(f"Unknown spawn record selection at line {inst.line}")

    guard = guarded_spawn_group_count(function, reflection, contract)
    record_loads = set()
    for ref, inst in defs.items():
        if (_dxop(inst) != "cbufferLoadLegacy" or ssa_ref(inst.operands[2]) is None
                or binding(ssa_ref(inst.operands[1])) != "$Globals"):
            continue
        if guard and ref == guard['next_load']:
            continue
        base, increments = terms(inst.operands[2])
        if base != base_register or len(increments) != 8:
            raise ParticleABIError(f"Unexpected spawn record count at line {inst.line}")
        indices, used_offsets = set(), Counter()
        for condition in increments:
            compare = defs[condition]
            if compare.opcode != "icmp" or not compare.operands[0].startswith("sge i32 "):
                raise ParticleABIError(f"Unexpected spawn offset test at line {compare.line}")
            indices.add(ssa_ref(compare.operands[0]))
            buffer_name, offset = uniform(ssa_ref(compare.operands[1])) or (None, None)
            if buffer_name != "$Globals":
                raise ParticleABIError(f"Unknown spawn offset at line {compare.line}")
            used_offsets[offset] += 1
        if used_offsets != Counter(range(offsets["offset"], offsets["offset"] + 32, 4)):
            raise ParticleABIError("Spawn search does not compare each reflected boundary once")
        if len(indices) != 1:
            raise ParticleABIError("Spawn search compares different particle indices")
        index = defs[indices.pop()]
        if (index.opcode != "sub" or token(index.operands[0]) != contract["dispatch_index"]
                or token(index.operands[1]) != spawn_path["existing_count"]):
            raise ParticleABIError("Spawn search does not use the particle index relative to old count")
        record_loads.add(ref)
    if not record_loads:
        raise ParticleABIError("No dynamic Niagara spawn record loads recognized")

    extracts = {ref: int(inst.operands[1]) for ref, inst in defs.items()
                if inst.opcode == "extractvalue" and ssa_ref(inst.operands[0]) in record_loads}
    result = {}
    names = ["spawn_interval", "spawn_start_dt", "spawn_group", "spawn_group_offset"]
    for ref, lane in extracts.items():
        if lane < 2:
            result[ref] = ("float", names[lane])
    for ref, inst in defs.items():
        if inst.opcode == "bitcast" and inst.operands[0].startswith("float "):
            source, _, destination = inst.operands[0].partition(" to ")
            lane = extracts.get(ssa_ref(source))
            if destination == "i32" and lane in {2, 3}:
                result[ref] = ("i32", names[lane])
    if guard:
        if guard['current_load'] not in record_loads:
            raise ParticleABIError('Guarded count is not tied to verified spawn search')
        result[guard['count']] = ('i32', 'spawn_group_count')
    return result
