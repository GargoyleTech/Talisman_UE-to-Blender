"""Conservative per-lane symbolic inspection of one straight-line DXBC region.

This produces an expression DAG, not executable code. Region boundaries and the
control-flow path are chosen by the caller; no branch predicates are evaluated.
Unsupported operations remain explicit opaque nodes. Shader precision, integer
wrap, NaNs, resource ordering and GPU concurrency are not modeled.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
from .dxbc_program import parse_program, parse_operand

LANES = 'xyzw'
ARITY = {'sin': 1, 'int_mul_low': 2, 'mov': 1, 'add': 2, 'mul': 2, 'mad': 3, 'div': 2,
         'magic_occlusion': 4,
         'min': 2, 'max': 2, 'sqrt': 1, 'rsq': 1, 'rcp': 1, 'frc': 1,
         'round_ni': 1, 'round_ne': 1, 'round_pi': 1, 'round_z': 1,
         'iadd': 2, 'imad': 3, 'imax': 2, 'imin': 2, 'ineg': 1, 'bfi': 4, 'ishl': 2, 'ishr': 2, 'ushr': 2,
         'and': 2, 'or': 2, 'xor': 2, 'not': 1, 'ieq': 2, 'ine': 2,
         'ige': 2, 'ilt': 2, 'uge': 2, 'ult': 2, 'umin': 2, 'umax': 2, 'eq': 2, 'ne': 2,
         'ge': 2, 'lt': 2, 'movc': 3, 'utof': 1, 'itof': 1,
         'ftou': 1, 'ftoi': 1, 'exp': 1, 'log': 1}


def lift_region(program: dict, start_line: int, end_line: int, outputs: list[str]) -> dict:
    """Lift inclusive source-line interval; reject control flow and side effects."""
    if start_line > end_line:
        raise ValueError('start line must not exceed end line')
    nodes, state = [], {}
    def node(op, **kw):
        nodes.append({'id': len(nodes), 'op': op, **kw})
        return len(nodes) - 1
    def source(operand, lane):
        kind = operand['kind']
        if kind == 'literal':
            values = operand['values']
            if len(values) == 1: value = values[0]
            elif lane < len(values): value = values[lane]
            else: return node('unsupported_operand', text=operand['text'], lane=lane)
            n = node('literal', text=value)
        elif kind == 'register':
            swizzle = operand['components'] or LANES
            component = swizzle[0] if len(swizzle) == 1 else (swizzle[lane] if lane < len(swizzle) else None)
            if component not in LANES:
                return node('unsupported_operand', text=operand['text'], lane=lane)
            reg = operand['register']
            if operand['index'] and not re.fullmatch(r'(?:\[\d+\])+', operand['index']):
                return node('unsupported_operand', text=operand['text'], lane=lane, reason='dynamic register index')
            key = reg.lower() + (operand['index'] or '') + '.' + component
            if re.fullmatch(r'r\d+', reg, re.I) and not operand['index']:
                n = state.get(key)
                if n is None: n = node('region_input', register=key)
            else:
                n = node('register', register=key)
        else:
            return node('unsupported_operand', text=operand['text'], lane=lane)
        for modifier in reversed(operand['modifiers']):
            n = node(modifier, args=[n])
        return n
    used = []
    for inst in program['instructions']:
        if not start_line <= inst['line'] <= end_line: continue
        op = inst['opcode'].lower().split('(')[0]
        operands = inst['operands']
        if op.startswith('dcl_'): continue
        # IMUL returns high then low halves. Only the discarded-high form is
        # modeled; other two-destination forms remain rejected.
        low_imul = op == 'imul' and len(operands) == 4 and operands[0]['kind'] == 'null' and operands[1]['role'] == 'write'
        if low_imul:
            operands = [operands[1], *operands[2:]]
            op = 'int_mul_low'
        sine_only = op == 'sincos' and len(operands) == 3 and operands[0]['role'] == 'write' and operands[1]['kind'] == 'null'
        if sine_only:
            operands = [operands[0], operands[2]]
            op = 'sin'
        if not operands or operands[0]['role'] != 'write' or operands[0]['kind'] != 'register' or not re.fullmatch(r'r\d+', operands[0]['register'], re.I):
            raise ValueError(f"line {inst['line']}: control flow, side effect, or unknown destination: {inst['text'].strip()}")
        if any(o['role'] in ('write', 'memory_write', 'memory_read_write', 'unknown') for o in operands[1:]):
            raise ValueError(f"line {inst['line']}: multiple destinations or unknown operand roles")
        dest = operands[0]
        mask = dest['components'] or LANES
        if any(c not in LANES for c in mask):
            raise ValueError(f"line {inst['line']}: unsupported destination mask")
        # Snapshot sources before committing simultaneous vector writes.
        pending = {}
        base = op[:-4] if op.endswith('_sat') else op
        for c in mask:
            lane = LANES.index(c)
            args = [source(o, lane) for o in operands[1:]]
            if base in ('dp2', 'dp3', 'dp4') and len(operands) == 3:
                width = int(base[-1])
                args = [source(o, k) for o in operands[1:] for k in range(width)]
                result = node(base, args=args, line=inst['line'])
            elif base in ARITY and len(args) == ARITY[base]:
                result = node(base, args=args, line=inst['line'])
                if op.endswith('_sat'): result = node('saturate', args=[result], line=inst['line'])
            else:
                result = node('unsupported_instruction', opcode=inst['opcode'], args=args,
                              line=inst['line'], destination_lane=c, text=inst['text'].strip())
            pending[dest['register'].lower() + '.' + c] = result
        state.update(pending)
        used.append(inst['line'])
    roots = {}
    for text in outputs:
        operand = parse_operand(text)
        if operand['kind'] != 'register' or not operand['components'] or len(operand['components']) != 1:
            raise ValueError(f'output must be a single register lane: {text}')
        roots[text] = source(operand, LANES.index(operand['components']))
    # Prune unused computations without changing IDs, making dependencies inspectable.
    reachable = set()
    def visit(n):
        if n in reachable: return
        reachable.add(n)
        for dep in nodes[n].get('args', []): visit(dep)
    for n in roots.values(): visit(n)
    return {'start_line': start_line, 'end_line': end_line, 'path': 'caller-selected straight-line region',
            'literal_precision': 'D3DDisassemble text may round floating literals; use bytecode words for exact values',
            'outputs': roots, 'nodes': [n for n in nodes if n['id'] in reachable],
            'unsupported_reachable': [n['id'] for n in nodes if n['id'] in reachable and n['op'].startswith('unsupported_')],
            'instruction_count': len(used)}


def lift_instructions(instructions: list[dict], outputs: list[str], *, resources=None, generic_resources=None, vector_fields=None, scene_textures=None, wind_textures=None, captures=None) -> dict:
    """Lift a caller-selected kernel path, including structured conditionals.

    ``resources`` maps binding names (such as ``t0``) to JSON-serializable
    descriptions of particle input buffers. Loads from these bindings produce
    ``particle_input`` nodes. ``generic_resources`` similarly maps bindings to
    descriptions, but emits ``resource_load`` nodes with the coordinate DAG,
    binding, instruction index and selected component for caller interpretation.
    ``vector_fields`` maps verified 3D float resource slots to sampler slots;
    callers must verify the declarations against the shader payload.
    ``scene_textures`` maps verified 2D view resource slots to channel and,
    for filtered samples, sampler descriptors. The caller verifies resource
    formats and sampler behavior before providing these bindings.
    ``wind_textures`` maps verified 2D/3D float slots to sampler and dimensions.
    All other loads remain explicit unsupported nodes.
    `captures` maps store instruction indices to alias/lane mappings; those
    stores are skipped and their values recorded before subsequent writes.
    Conditional store captures are rejected. Unsupported effects are retained
    separately, with their branch predicates.
    Loops and other unstructured control flow are rejected rather than guessed.
    """
    resources = {k.lower(): v for k, v in (resources or {}).items()}
    generic_resources = {k.lower(): v for k, v in (generic_resources or {}).items()}
    if resources.keys() & generic_resources.keys():
        raise ValueError('a resource binding cannot be both particle and generic')
    vector_fields = {k.lower(): v.lower() for k, v in (vector_fields or {}).items()}
    if vector_fields.keys() & (resources.keys() | generic_resources.keys()):
        raise ValueError('a vector field binding cannot be another resource type')
    scene_textures = {k.lower(): v for k, v in (scene_textures or {}).items()}
    if scene_textures.keys() & (resources.keys() | generic_resources.keys() | vector_fields.keys()):
        raise ValueError('a scene texture binding cannot be another resource type')
    wind_textures = {k.lower(): v for k, v in (wind_textures or {}).items()}
    if wind_textures.keys() & (resources.keys() | generic_resources.keys() | vector_fields.keys() | scene_textures.keys()):
        raise ValueError('a wind texture binding cannot be another resource type')
    for binding, descriptor in wind_textures.items():
        if not re.fullmatch(r't\d+', binding) or not isinstance(descriptor, dict) or descriptor.get('dimensions') not in (2, 3) or not isinstance(descriptor.get('sampler'), str) or not re.fullmatch(r's\d+', descriptor['sampler'], re.I):
            raise ValueError(f'invalid wind texture descriptor for {binding}')
    captures = captures or {}
    captured = {}
    nodes, state, inputs, effects, stack, predicates = [], {}, {}, [], [], []

    def node(op, **kw):
        nodes.append({'id': len(nodes), 'op': op, **kw})
        return len(nodes) - 1

    def initial(key):
        if key not in inputs:
            inputs[key] = node('region_input', register=key)
        return inputs[key]

    def is_zero(index):
        value = nodes[index]
        while value['op'] == 'mov':
            value = nodes[value['args'][0]]
        return value['op'] == 'literal' and value['text'].lower() in ('0', '0.0', '0x00000000')

    def source(operand, lane):
        kind = operand['kind']
        if kind == 'literal':
            values = operand['values']
            if len(values) == 1:
                value = values[0]
            elif lane < len(values):
                value = values[lane]
            else:
                return node('unsupported_operand', text=operand['text'], lane=lane)
            n = node('literal', text=value)
        elif kind == 'register':
            swizzle = operand['components'] or LANES
            component = swizzle[0] if len(swizzle) == 1 else (swizzle[lane] if lane < len(swizzle) else None)
            if component not in LANES:
                return node('unsupported_operand', text=operand['text'], lane=lane)
            reg = operand['register'].lower()
            index = operand['index'] or ''
            key = reg + index + '.' + component
            if index and not re.fullmatch(r'(?:\[\d+\])+', index):
                n = node('unsupported_operand', text=operand['text'], lane=lane,
                         register=key, reason='dynamic register index')
            else:
                n = state.get(key, initial(key)) if re.fullmatch(r'r\d+', reg) and not index else node('register', register=key)
        else:
            return node('unsupported_operand', text=operand['text'], lane=lane)
        for modifier in reversed(operand['modifiers']):
            n = node(modifier, args=[n])
        return n

    for inst in instructions:
        op = inst['opcode'].lower().split('(')[0]
        operands = inst['operands']
        line = inst['line']
        if inst['index'] in captures:
            if not op.startswith('store_'):
                raise ValueError(f'line {line}: captures require a store instruction')
            if predicates:
                raise ValueError(f'line {line}: cannot capture a conditional store')
            for alias, text in captures[inst['index']].items():
                if alias in captured:
                    raise ValueError(f'duplicate capture alias: {alias}')
                operand = parse_operand(text)
                if operand['kind'] != 'register' or not operand['components'] or len(operand['components']) != 1:
                    raise ValueError(f'capture must be a single register lane: {text}')
                captured[alias] = source(operand, LANES.index(operand['components']))
            continue
        if op.startswith('dcl_') or op == 'nop':
            continue
        if op in ('if_nz', 'if_z'):
            if len(operands) != 1:
                raise ValueError(f'line {line}: malformed {op}')
            cond = source(operands[0], 0)
            stack.append({'before': state.copy(), 'condition': cond, 'zero': op == 'if_z', 'then': None})
            predicates.append({'condition': cond, 'nonzero': op == 'if_nz'})
            continue
        if op == 'else':
            if not stack or stack[-1]['then'] is not None:
                raise ValueError(f'line {line}: unmatched or duplicate else')
            stack[-1]['then'] = state.copy()
            state = stack[-1]['before'].copy()
            predicates[-1] = {'condition': stack[-1]['condition'], 'nonzero': stack[-1]['zero']}
            continue
        if op == 'endif':
            if not stack:
                raise ValueError(f'line {line}: unmatched endif')
            frame = stack.pop()
            then = frame['then'] if frame['then'] is not None else state
            otherwise = state if frame['then'] is not None else frame['before']
            merged = {}
            for key in then.keys() | otherwise.keys():
                old = frame['before'].get(key)
                if old is None:
                    old = initial(key)
                a, b = then.get(key, old), otherwise.get(key, old)
                if a == b:
                    merged[key] = a
                else:
                    nonzero, zero = (b, a) if frame['zero'] else (a, b)
                    merged[key] = node('select_nonzero', args=[frame['condition'], nonzero, zero], line=line)
            state = merged
            predicates.pop()
            continue
        if op in {'loop', 'endloop', 'switch', 'endswitch', 'case', 'default', 'break', 'continue', 'ret', 'label', 'call'} or op.startswith(('breakc_', 'continuec_', 'retc_', 'callc_')):
            raise ValueError(f"line {line}: unsupported control flow: {inst['text'].strip()}")

        # All writes are computed against the pre-instruction state.
        writes = [o for o in operands if o['role'] == 'write' and o['kind'] == 'register']
        other_writes = [o for o in operands if o['role'] in ('memory_write', 'memory_read_write', 'unknown')]
        if other_writes or (not writes and op not in ('else', 'endif')):
            args = [source(o, 0) for o in operands if o['role'] == 'read']
            args += [p['condition'] for p in predicates]
            effects.append(node('unsupported_effect', opcode=inst['opcode'], args=args, line=line,
                                text=inst['text'].strip(), predicates=[dict(p) for p in predicates]))
            if not writes:
                continue
        read_ops = [o for o in operands if o['role'] == 'read']
        pending = {}
        for dest_index, dest in enumerate(o for o in operands if o['role'] == 'write'):
            if dest['kind'] == 'null':
                continue
            if dest['kind'] != 'register' or not re.fullmatch(r'r\d+', dest['register'], re.I) or dest['index']:
                raise ValueError(f"line {line}: unsupported destination: {dest['text']}")
            mask = dest['components'] or LANES
            if any(c not in LANES for c in mask):
                raise ValueError(f'line {line}: unsupported destination mask')
            for c in mask:
                lane = LANES.index(c)
                args = [source(o, lane) for o in read_ops]
                base = op[:-4] if op.endswith('_sat') else op
                if base in ('dp2', 'dp3', 'dp4') and len(read_ops) == 2:
                    args = [source(o, k) for o in read_ops for k in range(int(base[-1]))]
                    result = node(base, args=args, line=line)
                elif base == 'sincos' and len(read_ops) == 1:
                    result = node(('sin', 'cos')[dest_index], args=args, line=line)
                elif base in ('imul', 'umul') and len(read_ops) == 2:
                    result = node(('int_mul_high' if base == 'imul' else 'uint_mul_high') if dest_index == 0 else 'int_mul_low', args=args, line=line)
                elif base == 'udiv' and len(read_ops) == 2:
                    result = node(('udiv_quotient', 'udiv_remainder')[dest_index], args=args, line=line)
                elif base in ('sample_l', 'sample_l_indexable') and len(read_ops) == 4:
                    coord, resource, sampler, lod = read_ops
                    binding = resource.get('register', '').lower()
                    sampler_name = sampler.get('register', '').lower()
                    swizzle = resource.get('components') or LANES
                    component = swizzle[0] if len(swizzle) == 1 else (swizzle[lane] if lane < len(swizzle) else None)
                    literal_zero = lod.get('kind') == 'literal' and len(lod.get('values', [])) == 1 and lod['values'][0].lower() in ('0', '0.0', '0x00000000')
                    fixed_resource = resource.get('index') in (None, '[' + binding[1:] + ']')
                    fixed_sampler = sampler.get('index') in (None, '[' + sampler_name[1:] + ']')
                    indexed_3d = base == 'sample_l' or bool(re.match(r'(?i)^\s*sample_l_indexable\s*\(\s*texture3d\s*\)\s*\(\s*float\s*,\s*float\s*,\s*float\s*,\s*float\s*\)', inst['text']))
                    indexed_2d = base == 'sample_l' or bool(re.match(r'(?i)^\s*sample_l_indexable\s*\(\s*texture2d\s*\)\s*\(\s*float\s*,\s*float\s*,\s*float\s*,\s*float\s*\)', inst['text']))
                    coords = [source(coord, k) for k in range(3)]
                    if (resource.get('kind') == sampler.get('kind') == 'register' and
                            binding in vector_fields and vector_fields[binding] == sampler_name and
                            fixed_resource and fixed_sampler and literal_zero and indexed_3d and component is not None and component in 'xyz'):
                        result = node('vector_field_sample', args=coords, binding=binding,
                                      component=component, sampler=sampler_name, line=line)
                    elif (resource.get('kind') == sampler.get('kind') == 'register' and
                          binding in wind_textures and fixed_resource and fixed_sampler and literal_zero and
                          wind_textures[binding]['sampler'].lower() == sampler_name and component is not None and component in LANES and
                          (indexed_2d if wind_textures[binding]['dimensions'] == 2 else indexed_3d)):
                        result = node('wind_texture_sample', args=coords[:wind_textures[binding]['dimensions']],
                                      binding=binding, component=component, sampler=sampler_name, line=line)
                    elif (resource.get('kind') == sampler.get('kind') == 'register' and
                          binding in scene_textures and fixed_resource and fixed_sampler and literal_zero and indexed_2d and
                          scene_textures[binding].get('sampler', '').lower() == sampler_name and
                          ((scene_textures[binding].get('channel'), component) in {('normal_z', 'z'), ('depth', 'x')}
                           or scene_textures[binding].get('channel') == 'normal' and component in 'xyz')):
                        channel = scene_textures[binding]['channel']
                        if channel == 'normal':
                            channel = 'normal_' + component
                        result = node('scene_sample', args=coords[:2], channel=channel,
                                      binding=binding, sampler=sampler_name, line=line)
                    else:
                        result = node('unsupported_instruction', opcode=inst['opcode'], args=coords,
                                      line=line, destination_lane=c, text=inst['text'].strip())
                elif base == 'ld' and len(read_ops) == 2 and read_ops[1]['kind'] == 'register':
                    resource = read_ops[1]
                    binding = resource['register'].lower()
                    swizzle = resource['components'] or LANES
                    component = swizzle[0] if len(swizzle) == 1 else (swizzle[lane] if lane < len(swizzle) else None)
                    coords = [source(read_ops[0], k) for k in range(4)]
                    descriptor = resource['index'] or ''
                    fixed_descriptor = not descriptor or descriptor == '[' + binding[1:] + ']'
                    if binding in resources and fixed_descriptor and component in LANES:
                        result = node('particle_input', args=coords, binding=binding, resource=resources[binding], component=component, descriptor_index=descriptor or None, line=line, instruction=inst['index'], destination_lane=c)
                    elif binding in generic_resources and fixed_descriptor and component in LANES:
                        resource = generic_resources[binding]
                        operation = {'float_array': 'float_array_load', 'indexed_buffer': 'indexed_buffer_load'}.get(
                            resource.get('storage') if isinstance(resource, dict) else None, 'resource_load')
                        result = node(operation, args=coords, binding=binding, resource=resource, component=component, descriptor_index=descriptor or None, line=line, instruction=inst['index'], destination_lane=c)
                    elif (binding in scene_textures and fixed_descriptor and component == 'y' and
                          scene_textures[binding].get('channel') == 'stencil' and
                          is_zero(coords[2])):
                        result = node('scene_sample', args=coords[:2], channel='stencil', binding=binding, line=line)
                    else:
                        # Preserve the resource operand separately from the result
                        # lane: a resource swizzle can select a different channel.
                        # These fields describe the operand, not permission to
                        # evaluate the otherwise unsupported load.
                        result = node('unsupported_instruction', opcode=inst['opcode'], args=coords, binding=binding,
                                      component=component, descriptor_index=descriptor or None,
                                      resource_modifiers=list(resource.get('modifiers', [])),
                                      line=line, destination_lane=c, text=inst['text'].strip())
                elif base in ARITY and len(args) == ARITY[base] and len(writes) == 1:
                    result = node(base, args=args, line=line)
                else:
                    result = node('unsupported_instruction', opcode=inst['opcode'], args=args, line=line, destination_lane=c, destination_index=dest_index, text=inst['text'].strip())
                if op.endswith('_sat'):
                    result = node('saturate', args=[result], line=line)
                pending[dest['register'].lower() + '.' + c] = result
        state.update(pending)
    if stack:
        raise ValueError('unclosed if block')
    roots = {}
    for text in outputs:
        operand = parse_operand(text)
        if operand['kind'] != 'register' or not operand['components'] or len(operand['components']) != 1:
            raise ValueError(f'output must be a single register lane: {text}')
        roots[text] = source(operand, LANES.index(operand['components']))
    reachable = set()
    def visit(n):
        if n in reachable:
            return
        reachable.add(n)
        for dep in nodes[n].get('args', []):
            visit(dep)
    missing = set(captures) - {i['index'] for i in instructions}
    if missing:
        raise ValueError(f'capture instruction indices not found: {sorted(missing)}')
    for n in [*roots.values(), *captured.values(), *effects]:
        visit(n)
    return {'path': 'caller-selected instructions with structured conditionals',
            'literal_precision': 'D3DDisassemble text may round floating literals; use bytecode words for exact values',
            'outputs': roots, 'captures': captured, 'effects': effects, 'nodes': [n for n in nodes if n['id'] in reachable],
            'unsupported_reachable': [n['id'] for n in nodes if n['id'] in reachable and n['op'].startswith('unsupported_')],
            'instruction_count': len(instructions)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('assembly', type=Path)
    p.add_argument('--start-line', type=int, required=True)
    p.add_argument('--end-line', type=int, required=True)
    p.add_argument('--output-lane', action='append', required=True)
    p.add_argument('-o', '--output', type=Path)
    a = p.parse_args()
    result = lift_region(parse_program(a.assembly.read_text(encoding='utf-8-sig')), a.start_line, a.end_line, a.output_lane)
    text = json.dumps(result, indent=2) + '\n'
    if a.output: a.output.write_text(text, encoding='utf-8')
    else: print(text, end='')


if __name__ == '__main__': main()
