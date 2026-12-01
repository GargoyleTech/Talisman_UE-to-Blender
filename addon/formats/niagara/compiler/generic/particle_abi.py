"""Discover candidate Niagara SM5 buffer ABI and compaction boundaries.

Results are evidence, not attribute names. Unknown or ambiguous addresses remain
unresolved; callers must reject incomplete records before translating a shader.
Instruction indices refer to dxbc_program.parse_program's zero-based indices.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
from .dxbc_program import parse_program

LANES = 'xyzw'


def _component(op, lane):
    sw = op.get('components') or LANES
    return sw[0] if len(sw) == 1 else (sw[lane] if lane < len(sw) else None)


def _reg(op, lane):
    if op.get('kind') != 'register':
        return None
    c = _component(op, lane)
    return (op['register'].lower() + (op.get('index') or '') + '.' + c) if c and c in LANES else None


def _add(a, b):
    if a is None or b is None:
        return None
    result = dict(a)
    for k, v in b.items():
        result[k] = result.get(k, 0) + v
    return {k: v for k, v in result.items() if v}


def _scale(a, n):
    return None if a is None else {k: v * n for k, v in a.items() if v * n}


def _const(a):
    return a.get('#', 0) if a is not None and set(a) <= {'#'} else None


def _source(op, lane, state):
    if op.get('kind') == 'literal':
        vals = op['values']
        try:
            value = int(vals[0] if len(vals) == 1 else vals[lane], 0)
        except (ValueError, IndexError):
            return None
        out = {'#': value} if value else {}
    else:
        key = _reg(op, lane)
        if not key:
            return None
        out = state.get(key, {key: 1})
    for mod in reversed(op.get('modifiers', [])):
        if mod != 'negate':
            return None
        out = _scale(out, -1)
    return out


def _stride(register):
    # UE4 Niagara's input/output float and int component strides share these
    # scalar constants. Other layouts are deliberately not inferred.
    return 'cb0[0][21].x' if register.startswith('t') else 'cb0[0][21].y'


def _address(expr, stride):
    if expr is None:
        return None, 'unsupported address expression'
    coefficient = expr.get(stride, 0)
    rest = {k: v for k, v in expr.items() if k != stride}
    # A scalar buffer address must contain one particle-index term and no
    # unexpected stride or constant offsets. Output also includes its base.
    other_stride = 'cb0[0][21].y' if stride.endswith('.x') else 'cb0[0][21].x'
    if other_stride in rest or coefficient < 0:
        return None, 'ambiguous stride expression'
    nonconstant = {k: v for k, v in rest.items() if k != '#'}
    if not nonconstant or any(v != 1 for v in nonconstant.values()) or rest.get('#', 0):
        return None, 'address has no unique affine particle/base expression'
    return coefficient, None


def _scan(program, start, end, particle_inputs=None):
    particle_inputs = particle_inputs or {'t0': 'float', 't1': 'int'}
    state, definitions, accesses = {}, {}, []
    for inst in program['instructions'][start:end + 1]:
        op = inst['opcode'].lower().split('(')[0]
        operands = inst['operands']
        if op == 'ld' and len(operands) >= 3 and operands[2].get('register', '').lower() in particle_inputs:
            dest, addr, resource = operands[:3]
            reg = resource['register'].lower()
            for c in dest.get('components') or LANES:
                lane = LANES.index(c)
                expression = _source(addr, lane, state)
                ordinal, error = _address(expression, _stride(reg))
                key = _reg(addr, lane)
                accesses.append({'instruction': inst['index'], 'line': inst['line'], 'kind': 'input',
                    'resource': reg, 'scalar': particle_inputs[reg],
                    'ordinal': ordinal, 'status': 'resolved' if error is None else 'unresolved',
                    'reason': error, 'address_register': key, 'address_instruction': definitions.get(key),
                    'address_expression': expression, 'destination': dest['register'].lower() + '.' + c,
                    'resource_lane': _component(resource, lane)})
        elif op == 'store_uav_typed' and len(operands) >= 3 and operands[0].get('register', '').lower() in ('u0', 'u1'):
            resource, addr, value = operands[:3]
            reg = resource['register'].lower()
            # Typed Niagara buffers use one scalar at an element index. The
            # resource mask is four-wide but does not imply four ordinals.
            expression = _source(addr, 0, state)
            ordinal, error = _address(expression, _stride(reg))
            key = _reg(addr, 0)
            accesses.append({'instruction': inst['index'], 'line': inst['line'], 'kind': 'output',
                'resource': reg, 'scalar': 'float' if reg == 'u1' else 'int',
                'ordinal': ordinal, 'status': 'resolved' if error is None else 'unresolved',
                'reason': error, 'address_register': key, 'address_instruction': definitions.get(key),
                'address_expression': expression, 'source': _reg(value, 0) or value.get('text')})
        writes = [x for x in operands if x.get('role') == 'write' and x.get('kind') == 'register' and re.fullmatch(r'r\d+', x['register'], re.I)]
        pending = {}
        for dest in writes:
            for c in dest.get('components') or LANES:
                lane = LANES.index(c)
                key = dest['register'].lower() + '.' + c
                args = [_source(x, lane, state) for x in operands[1:]]
                result = None
                if len(writes) == 1 and op == 'mov' and len(args) == 1:
                    result = args[0]
                elif len(writes) == 1 and op == 'iadd' and len(args) == 2:
                    result = _add(*args)
                elif len(writes) == 1 and op in ('imul', 'imad', 'ishl'):
                    if op == 'ishl' and len(args) == 2:
                        n = _const(args[1]); result = _scale(args[0], 1 << n) if n is not None and 0 <= n < 32 else None
                    elif len(args) in (2, 3):
                        a, b = args[:2]; ca, cb = _const(a), _const(b)
                        product = _scale(b, ca) if ca is not None else (_scale(a, cb) if cb is not None else None)
                        result = _add(product, args[2]) if len(args) == 3 else product
                # An unknown instruction creates a fresh symbolic particle/base
                # term; it must never preserve an earlier stale value.
                pending[key] = result if result is not None else {f'{key}@{inst["index"]}': 1}
                definitions[key] = inst['index']
        state.update(pending)
    return accesses



def _copies(program, branch, accesses):
    """Find only unchanged load/mov origins repeated at distinct output slots.

    A repeated origin is evidence for a copy, not proof of an attribute name or
    of behavior on the spawn path. Control-flow writes invalidate conservatively.
    """
    by_index = {}
    for access in accesses:
        by_index.setdefault(access['instruction'], []).append(access)
    origins = {}
    first, last = branch['existing_range']
    for inst in program['instructions'][first:last + 1]:
        op, operands = inst['opcode'].lower(), inst['operands']
        pending = {}
        for dest in [x for x in operands if x.get('role') == 'write' and x.get('kind') == 'register' and re.fullmatch(r'r\d+', x['register'], re.I)]:
            for c in dest.get('components') or LANES:
                key = dest['register'].lower() + '.' + c
                origin = None
                if op == 'mov' and len(operands) == 2:
                    origin = origins.get(_reg(operands[1], LANES.index(c)))
                elif op == 'ld':
                    matching = [a for a in by_index.get(inst['index'], []) if a.get('destination') == key and a['status'] == 'resolved']
                    if len(matching) == 1:
                        origin = (matching[0]['resource'], matching[0]['ordinal'], inst['index'])
                pending[key] = origin
        origins.update(pending)
    # Any intervening write on either path kills the evidence, even if that
    # write may not execute. This avoids assuming a control-flow path.
    outputs = [a for a in accesses if a['kind'] == 'output']
    groups = {}
    if not outputs:
        return []
    for inst in program['instructions'][branch['endif_instruction'] + 1:max(a['instruction'] for a in outputs) + 1]:
        for access in by_index.get(inst['index'], []):
            if access['kind'] == 'output' and access['status'] == 'resolved':
                origin = origins.get(access['source'])
                if origin:
                    groups.setdefault(origin, []).append({'resource': access['resource'], 'ordinal': access['ordinal'], 'instruction': access['instruction'], 'source': access['source']})
        for dest in [x for x in inst['operands'] if x.get('role') == 'write' and x.get('kind') == 'register' and re.fullmatch(r'r\d+', x['register'], re.I)]:
            for c in dest.get('components') or LANES:
                origins[dest['register'].lower() + '.' + c] = None
    return [{'input_resource': origin[0], 'input_ordinal': origin[1], 'load_instruction': origin[2],
             'outputs': rows, 'status': 'candidate', 'reason': 'unchanged existing-particle value copied to multiple output ordinals; semantic field names and spawn behavior unverified'}
            for origin, rows in groups.items() if len({(x['resource'], x['ordinal']) for x in rows}) > 1]

def _shared_guard_proof(program, branch):
    """Prove an immediate shared if is implied by each selected path.

    Only an unchanged register used as an AND factor is accepted. This does
    not infer the meaning of the factor or prove any later survival guard.
    """
    ins = program['instructions']
    pos = branch['endif_instruction'] + 1
    if pos >= len(ins) or not ins[pos]['opcode'].lower().startswith('if_'):
        return {'status': 'no_immediate_guard', 'instruction': None}
    guard = ins[pos]
    result = {'status': 'unresolved', 'instruction': pos, 'opcode': guard['opcode'],
              'operand': guard['operands'][0]['text'] if guard['operands'] else None}
    if guard['opcode'].lower() != 'if_nz' or not guard['operands']:
        return result
    target = _reg(guard['operands'][0], 0)
    if not target or guard['operands'][0].get('modifiers'):
        return result

    def writes(inst, key):
        return any(o.get('role') == 'write' and o.get('kind') == 'register'
                   and any(_reg(o, LANES.index(c)) == key for c in (o.get('components') or LANES))
                   for o in inst['operands'])

    # Reject even conditional writes: a path-insensitive proof must never rely
    # on a register retaining its pre-branch value across an untraced write.
    if any(writes(i, target) for i in ins[branch['if_instruction'] + 1:pos]):
        result['reason'] = 'shared predicate register is written within the principal branch'
        return result

    def contains_factor(key, before, skip_existing, seen):
        if key == target:
            return not any(writes(i, target) for i in ins[before:pos])
        if (key, before) in seen:
            return False
        seen.add((key, before))
        for i in reversed(ins[:before]):
            n = i['index']
            if skip_existing and branch['if_instruction'] < n < branch['else_instruction']:
                continue
            if not writes(i, key):
                continue
            if any(s.get('end') is not None and s['start'] < n < s['end'] and
                   s['start'] != branch['if_instruction']
                   for s in program.get('control_spans', [])):
                return False
            ops = i['operands']
            if i['opcode'].lower() != 'and' or len(ops) != 3:
                return False
            lane = LANES.index(key[-1])
            return any(not op.get('modifiers') and (src := _reg(op, lane)) and
                       contains_factor(src, n, skip_existing, seen.copy()) for op in ops[1:])
        return False

    guards = [branch['if_instruction'], branch.get('active_spawn_guard')]
    if all(g is not None and ins[g]['opcode'].lower() == 'if_nz' and ins[g]['operands'] and
           not ins[g]['operands'][0].get('modifiers') and
           (key := _reg(ins[g]['operands'][0], 0)) and
           contains_factor(key, g, g != guards[0], set()) for g in guards):
        result.update(status='implied_by_selected_paths',
                      reason='unchanged shared predicate is an AND factor of both selected path guards',
                      path_guard_instructions=guards)
    return result


def discover(program):
    """Return branch candidates, physical scalar accesses, and copy evidence."""
    instructions = program['instructions']
    spans = program.get('control_spans', [])
    candidates = []
    declared = {}
    for inst in instructions:
        match = re.match(r'^\s*dcl_resource_buffer +\((float|sint),\1,\1,\1\) +(t\d+)\[',
                         inst['text'], re.IGNORECASE)
        if match:
            declared[match.group(2).lower()] = 'float' if match.group(1).lower() == 'float' else 'int'
    for span in spans:
        branches = span.get('branches', [])
        if span.get('kind') != 'if' or span.get('end') is None or len(branches) != 1 or branches[0].get('kind') != 'else':
            continue
        start, mid, end = span['start'], branches[0]['instruction'], span['end']
        probe = [a for a in _scan(program, start + 1, mid - 1, declared) if a['kind'] == 'input']
        possible = {name for name in declared if any(a['resource'] == name and a['status'] == 'resolved' for a in probe)
                    and all(a['status'] == 'resolved' for a in probe if a['resource'] == name)}
        bases = {tuple(sorted((k, v) for k, v in a['address_expression'].items() if k != _stride(a['resource'])))
                 for a in probe if a['resource'] in possible}
        inputs = {name: declared[name] for name in possible}
        if len(bases) != 1 or len(set(inputs.values())) != len(inputs):
            continue
        left = [a for a in probe if a['resource'] in inputs]
        right_nested = [s for s in spans if s.get('kind') == 'if' and mid < s['start'] < end and s.get('end') is not None and s['end'] < end]
        if left and right_nested:
            outer = [s for s in right_nested if not any(t['start'] < s['start'] and t['end'] > s['end'] for t in right_nested)]
            active = outer[0] if len(outer) == 1 else None
            active_else = next((b['instruction'] for b in active.get('branches', []) if b['kind'] == 'else'), active['end']) if active else None
            candidates.append({'if_instruction': start, 'else_instruction': mid, 'endif_instruction': end,
                'existing_range': [start + 1, mid - 1], 'spawn_range': [mid + 1, end - 1],
                'nested_spawn_candidates': [[s['start'], s['end']] for s in right_nested],
                'active_spawn_range': [active['start'] + 1, active_else - 1] if active else None,
                'active_spawn_guard': active['start'] if active else None,
                'input_load_count': len(left), 'particle_inputs': inputs})
    stores = [i['index'] for i in instructions if i['opcode'].lower() == 'store_uav_typed' and i['operands'] and i['operands'][0].get('register', '').lower() in ('u0', 'u1')]
    syncs = [i['index'] for i in instructions if i['opcode'].lower().startswith('sync')]
    for candidate in candidates:
        later_sync = [x for x in syncs if x > candidate['endif_instruction']]
        candidate['shared_body_range'] = [candidate['endif_instruction'] + 1, min(later_sync) - 1] if later_sync else None
        candidate['output_store_range'] = [min(stores), max(stores)] if stores else None
        candidate['shared_guard'] = _shared_guard_proof(program, candidate)
    selected = candidates[0] if len(candidates) == 1 else None
    accesses = []
    if selected:
        accesses += _scan(program, *selected['existing_range'], selected['particle_inputs'])
        # Scan from the enclosing conditional to retain output address definitions.
        output_spans = [s for s in spans if s.get('kind') == 'if' and s.get('end') is not None and stores and s['start'] < min(stores) and s['end'] > max(stores)]
        if output_spans:
            output_span = min(output_spans, key=lambda s: s['end'] - s['start'])
            selected['output_body_range'] = [output_span['start'] + 1, output_span['end'] - 1]
            guard_inst = instructions[output_span['start']]
            selected['output_guard'] = {'instruction': output_span['start'], 'opcode': guard_inst['opcode'],
                'operand': guard_inst['operands'][0]['text'] if guard_inst['operands'] else None,
                'status': 'untraced'}
            accesses += [a for a in _scan(program, *selected['output_body_range']) if a['kind'] == 'output']
    # Addresses within each physical buffer must have the same non-stride
    # particle/base expression. A stray symbolic address is not ordinal zero.
    for kind in ('input', 'output'):
        rows = [a for a in accesses if a['kind'] == kind and a['status'] == 'resolved']
        bases = {}
        for row in rows:
            base = tuple(sorted((k, v) for k, v in row['address_expression'].items() if k != _stride(row['resource'])))
            bases.setdefault(base, []).append(row)
        if len(bases) > 1:
            for row in rows:
                row.update(status='unresolved', ordinal=None, reason='inconsistent particle/base expressions')
    complete = bool(selected and selected.get('active_spawn_range') and selected.get('output_body_range') and stores and accesses and any(a['kind'] == 'input' for a in accesses) and any(a['kind'] == 'output' for a in accesses) and all(a['status'] == 'resolved' for a in accesses))
    reason = None if complete else ('no principal branch candidate' if not candidates else 'multiple principal branch candidates' if len(candidates) > 1 else 'missing or unresolved buffer accesses')
    return {'status': 'resolved' if complete else 'unresolved',
            'reason': reason,
            'branch': selected, 'branch_candidates': candidates, 'accesses': accesses,
            'copy_motifs': _copies(program, selected, accesses) if selected else [], 'unresolved': ['Previous-field names and spawn-path equivalence require semantic evidence.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='Assembly text or parsed program JSON')
    parser.add_argument('-o', '--output', type=Path)
    args = parser.parse_args()
    text = args.input.read_text(encoding='utf-8-sig')
    program = json.loads(text) if args.input.suffix.lower() == '.json' else parse_program(text)
    report = discover(program)
    output = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.write_text(output, encoding='utf-8')
    else:
        print(output, end='')


if __name__ == '__main__':
    main()

