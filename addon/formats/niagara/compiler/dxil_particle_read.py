"""Recover guarded indexed float-vector ParticleRead operations from DXIL.

Caller supplies independently verified attribute names and reflected index slots.
Unknown control flow, bindings or address forms fail closed.
"""


import math
from .dxil_particle import _binding_resolvers, _dxop, token
from .dxil_ir import parse_number, ssa_ref
from .dxil_scalar import ScalarLoweringError


def recover_indexed_vectors(function, reflection, attributes, resource, suffix):
    if (not isinstance(attributes, dict) or not attributes
            or any(type(slot) is not int or slot < 0 or not isinstance(name, str) or not name
                   for slot, name in attributes.items()) or len(set(attributes.values())) != len(attributes)):
        raise ScalarLoweringError('Expected independently verified ParticleRead attribute slots')
    defs = {i.result: i for b in function.blocks for i in b.instructions if i.result}
    blocks = {b.label: b for b in function.blocks}
    binding, uniform = _binding_resolvers(defs, reflection)
    fields = {f['name']: f['offset'] for b in reflection['constant_buffers'] if b['name'] == '$Globals' for f in b['fields']}
    try:
        count_offset = fields['InstanceCountOffset_' + suffix]
        stride_offset = fields['ParticleStrideFloat_' + suffix]
        indices_offset = fields['AttributeIndices_' + suffix]
    except KeyError as error:
        raise ScalarLoweringError('Missing ParticleRead reflected fields') from error
    def inst(ref): return defs.get(ref.removeprefix('%')) if ref.startswith('%') else None
    def args(i): return [token(x) for x in i.operands]
    def read_scale(value):
        operands = args(value)
        if len(operands) != 2:
            return None
        try:
            scale = parse_number(operands[1])
        except ValueError:
            # Unrelated phi arms may multiply two dynamic values. They are
            # not a supported scaled reader load, so keep looking.
            return None
        # Positive finite factors preserve the guarded read's +0 fallback.
        return scale if type(scale) is float and math.isfinite(scale) and scale > 0.0 else None
    def is_uniform(ref, offset): return uniform(ref.removeprefix('%')) == ('$Globals', offset)
    def is_count(ref):
        phi = inst(ref)
        if not phi or phi.opcode != 'phi' or len(phi.phi_pairs) != 2: return False
        nonzero = [v for v, _ in phi.phi_pairs if v != '0']
        if len(nonzero) != 1: return False
        extract = inst(nonzero[0]); load = inst(token(extract.operands[0])) if extract and extract.opcode == 'extractvalue' else None
        if not (extract and extract.operands[1] == '0' and _dxop(load) == 'bufferLoad'
                and binding(ssa_ref(load.operands[1])) == 'RWInstanceCounts'
                and is_uniform(token(load.operands[2]), count_offset)): return False
        load_label = next(label for value, label in phi.phi_pairs if value == nonzero[0])
        zero_label = next(label for value, label in phi.phi_pairs if value == '0')
        load_block = blocks.get(load_label); guard = blocks.get(zero_label)
        if not load_block or not guard or load not in load_block.instructions or len(load_block.predecessors) != 1 or load_block.predecessors[0] != zero_label:
            return False
        branch = guard.instructions[-1]; compare = inst(token(branch.operands[0])) if branch.opcode == 'br' and len(branch.operands) == 3 else None
        join = next((b.label for b in function.blocks if phi in b.instructions), None)
        return bool(compare and compare.opcode == 'icmp' and compare.operands[0].startswith('eq i32 ')
                    and args(compare) == [token(load.operands[2]), '-1']
                    and token(branch.operands[1]) == '%'+join and token(branch.operands[2]) == '%'+load_label
                    and load_block.instructions[-1].operands == ['label %'+join])
    results, scales, arms, indices = {}, {}, set(), set()
    for block in function.blocks:
        for phi in block.instructions:
            if phi.opcode != 'phi' or not phi.operands[0].startswith('float '): continue
            pairs = phi.phi_pairs
            if len(pairs) != 2: continue
            loaded = [(v, label) for v, label in pairs if v.startswith('%')]
            if len(loaded) != 1 or not any(v == '0.000000e+00' for v, _ in pairs): continue
            value, arm = loaded[0]; extract = inst(value)
            scaled = None
            scale = None
            if extract and extract.opcode == 'fmul':
                scale = read_scale(extract)
                if scale is None:
                    continue
                scaled, extract = extract, inst(args(extract)[0])
            load = inst(token(extract.operands[0])) if extract and extract.opcode == 'extractvalue' else None
            if not (extract and extract.opcode == 'extractvalue' and extract.operands[1] == '0'
                    and _dxop(load) == 'bufferLoad'
                    and binding(ssa_ref(load.operands[1])) == resource): continue
            address = inst(token(load.operands[2]))
            if not address or address.opcode != 'add': raise ScalarLoweringError('Unexpected ParticleRead address')
            candidates = [(inst(a), b) for a,b in (args(address), args(address)[::-1])]
            candidates = [(mul, ix) for mul,ix in candidates if mul and mul.opcode == 'mul']
            if len(candidates) != 1: raise ScalarLoweringError('Unexpected ParticleRead stride')
            mul, index = candidates[0]
            stride_args = args(mul)
            stride = [x for x in stride_args if is_uniform(x, stride_offset)]
            if len(stride) != 1: raise ScalarLoweringError('Unexpected ParticleRead float stride')
            lane_ref = next(x for x in stride_args if x != stride[0])
            lane_inst = inst(lane_ref); component = 0
            if lane_inst and lane_inst.opcode == 'add':
                lane_args = args(lane_inst)
                if lane_args[1] not in ('1','2'): raise ScalarLoweringError('Unexpected vector lane')
                lane_ref, component = lane_args[0], int(lane_args[1])
            matching = [name for slot,name in attributes.items() if is_uniform(lane_ref, indices_offset + 4*slot)]
            if len(matching) != 1: raise ScalarLoweringError('Unbound ParticleRead attribute')
            # Prove that this arm is reached only for a valid attribute and an
            # index in [0,count), and that the other phi arm yields zero.
            arm_block = blocks[arm]
            if (extract not in arm_block.instructions or load not in arm_block.instructions
                    or (scaled and scaled not in arm_block.instructions)):
                raise ScalarLoweringError('ParticleRead load escapes guarded arm')
            if any(i.opcode not in {'extractvalue', 'mul', 'fmul', 'add', 'call', 'br'}
                   or (i.opcode == 'call' and _dxop(i) not in {'annotateHandle', 'bufferLoad'})
                   for i in arm_block.instructions):
                raise ScalarLoweringError('Unexpected ParticleRead arm operation')
            for operation in (i for i in arm_block.instructions if i.opcode == 'fmul'):
                operands = args(operation)
                source = inst(operands[0]) if len(operands) == 2 else None
                if (read_scale(operation) is None
                        or not source or source.opcode != 'extractvalue'
                        or source not in arm_block.instructions):
                    raise ScalarLoweringError('Unexpected ParticleRead arm scale')
            if len([i for i in arm_block.instructions if _dxop(i) == 'bufferLoad']) != 3:
                raise ScalarLoweringError('Unexpected ParticleRead arm loads')
            if len(arm_block.predecessors) != 1: raise ScalarLoweringError('Unexpected ParticleRead predecessor')
            guard = blocks[arm_block.predecessors[0]]
            if (not any(v == '0.000000e+00' and source == guard.label for v, source in pairs)
                    or set(block.predecessors) != {guard.label, arm}):
                raise ScalarLoweringError('Unexpected ParticleRead fallback predecessor')
            end = guard.instructions[-1]
            if end.opcode != 'br' or len(end.operands) != 3 or token(end.operands[1]) != '%'+arm or token(end.operands[2]) != '%'+block.label:
                raise ScalarLoweringError('Unexpected ParticleRead guard branch')
            def terms(ref):
                n=inst(ref)
                if n and n.opcode == 'and':
                    return terms(args(n)[0]) + terms(args(n)[1])
                return [n]
            conditions = terms(token(end.operands[0]))
            tests = {(i.operands[0].split()[0], *args(i)) for i in conditions if i and i.opcode == 'icmp'}
            if len(conditions) != 3 or ('ne', lane_ref, '-1') not in tests or ('sgt', index, '-1') not in tests:
                raise ScalarLoweringError('Unexpected ParticleRead validity tests')
            bounds = [t for t in tests if t[:2] == ('slt', index) and is_count(t[2])]
            if len(bounds) != 1: raise ScalarLoweringError('Unexpected ParticleRead count bound')
            if arm_block.instructions[-1].operands != ['label %'+block.label]: raise ScalarLoweringError('Unexpected ParticleRead join')
            result = (matching[0], component, index)
            if result in results.values(): raise ScalarLoweringError('Duplicate ParticleRead lane')
            results['%'+phi.result] = result
            if scaled:
                scales['%'+phi.result] = scale
            arms.add(arm); indices.add(index)
    lanes = {(name, component) for name, component, _ in results.values()}
    sampled = {name for name, _ in lanes}
    if not sampled or len(indices) != 1 or lanes != {(name, axis) for name in sampled for axis in range(3)}:
        raise ScalarLoweringError('Incomplete ParticleRead vector lanes')
    index = indices.pop(); remainder = inst(index)
    if not remainder or remainder.opcode != 'srem' or not is_count(args(remainder)[1]):
        raise ScalarLoweringError('Unexpected ParticleRead index expression')
    return {'outputs': results, 'output_scales': scales, 'blocks': arms, 'index': index,
            'numerator': args(remainder)[0]}
