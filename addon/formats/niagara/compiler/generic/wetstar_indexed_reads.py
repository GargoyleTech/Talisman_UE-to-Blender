"""Bind verified WetStar indexed particle-reader shader programs.

These profiles are deliberately limited to the captured SM5 programs, not a
general implementation of Niagara's Particle Attribute Reader interface.
"""

import hashlib
import json

from .lower_float import LoweringError


PROGRAM_HASHES = {
    'dfc19c7292c2c237b5756dbc1498280745d78617ccb3a08ec797053176085a0c': 'single_burst',
    '6e3d752e3eb6f19e34f20755a7a04dd32447abbf12a6a977835144595bafa3d7': 'second_burst',
    'f4ee302c26ec0ba23411faca3c206b265285171d3a26b330ae9f55022db2002c': 'single_burst_001',
    '88fe5d07282a37e96b18e7f166b3413a92781ac44062e819bc3db3e037ad0426': 'second_flash',
    'fb198d458dafee83656faa0ddf34993a5dbd998ce6b926d78484dc86392c0be7': 'single_flash',
    '4d8380f9358d5f51bd1562c0a4e574f95312686fff33ee52a8f52448c438c70d': 'second_smoke_xl',
}


def bind(lifted, program, phase, source):
    """Replace verified guarded reads with bounds-checked particle reads.

    The caller must separately verify the serialized reader/source binding.
    The runtime particle_read operation supplies zero for an invalid index.
    """
    digest = hashlib.sha256(json.dumps(program, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    profile = PROGRAM_HASHES.get(digest)
    if program.get('profile') != 'cs_5_1' or profile is None:
        raise LoweringError('Unrecognized WetStar indexed-reader program')
    if not isinstance(source, str) or not source:
        raise LoweringError('WetStar indexed reader requires a source emitter')
    if phase != 'spawn':
        return
    nodes = {node['id']: node for node in lifted['nodes']}
    if len(nodes) != len(lifted['nodes']):
        raise LoweringError('Duplicate SSA node id')

    def one(op, line):
        found = [n for n in nodes.values() if n.get('op') == op and n.get('line') == line]
        if len(found) != 1:
            raise LoweringError(f'Unexpected WetStar {op} at line {line}')
        return found[0]

    def literal_zero(node):
        if node.get('op') == 'mov' and len(node.get('args', [])) == 1:
            node = nodes[node['args'][0]]
        if node.get('op') != 'literal':
            return False
        try:
            return int(node['text'], 0) == 0
        except ValueError:
            return False

    binding = 't2' if profile in {'single_burst_001', 'single_flash'} else 't3'
    indexed = profile in {'second_burst', 'second_flash', 'second_smoke_xl'}
    if not indexed:
        # Both reads use particle index zero, so a literal is sufficient.
        zero = next((n for n in nodes.values() if literal_zero(n)), None)
        if zero is None:
            raise LoweringError('Missing indexed reader zero constant')
        index = zero['id']
        groups = {
            'single_burst': [(202, 192, {195: 'x', 198: 'y', 199: 'z'}, 'Position'),
                             (216, 206, {209: 'x', 212: 'y', 213: 'z'}, 'Velocity')],
            'single_burst_001': [(142, 131, {134: 'x', 137: 'y', 138: 'z'}, 'Position'),
                                 (156, 146, {149: 'x', 152: 'y', 153: 'z'}, 'Velocity')],
            'single_flash': [(136, 125, {128: 'x', 131: 'y', 132: 'z'}, 'Position'),
                             (150, 140, {143: 'x', 146: 'y', 147: 'z'}, 'Velocity')],
        }[profile]
    elif profile == 'second_burst':
        idx = one('ftoi', 195)
        multiply = nodes[idx['args'][0]]
        operands = [nodes[i] for i in multiply.get('args', [])]
        if (multiply.get('op') != 'mul' or multiply.get('line') != 194
                or not any(n.get('op') == 'utof' and n.get('line') == 193 for n in operands)
                or not any(n.get('op') == 'literal' and n.get('text') == '0x35a80000' for n in operands)):
            raise LoweringError('Unexpected WetStar random index expression')
        index = idx['id']
        groups = [(211, 201, {204: 'x', 207: 'y', 208: 'z'}, 'Position')]
    else:
        read_line, index_line = ((163, 144) if profile == 'second_smoke_xl' else (159, 140))
        read = one('unsupported_instruction', read_line)
        address = nodes[read['args'][0]]
        if read.get('binding') != 't3' or address.get('op') != 'imad':
            raise LoweringError('Unexpected WetStar flash indexed read')
        idx = nodes[address['args'][2]]
        if idx.get('op') != 'ftoi' or idx.get('line') != index_line:
            raise LoweringError('Unexpected WetStar flash random index')
        index = idx['id']
        groups = ([(170, 160, {163: 'x', 166: 'y', 167: 'z'}, 'Position')]
                  if profile == 'second_smoke_xl' else
                  [(166, 156, {159: 'x', 162: 'y', 163: 'z'}, 'Position')])

    replacements = []
    for select_line, guard_line, reads, attribute in groups:
        seen = set()
        for node in nodes.values():
            if node.get('op') != 'select_nonzero' or node.get('line') != select_line:
                continue
            if len(node.get('args', [])) != 3:
                raise LoweringError('Unexpected WetStar reader selection')
            condition, read, fallback = (nodes[i] for i in node['args'])
            axis = reads.get(read.get('line'))
            if axis is None:
                continue
            if (axis in seen or condition.get('op') != 'and' or condition.get('line') != guard_line
                    or read.get('op') != 'unsupported_instruction' or read.get('opcode') != 'ld'
                    or read.get('binding') != binding or not literal_zero(fallback)):
                raise LoweringError('Unexpected WetStar reader guard, load, or fallback')
            guard_args = [nodes[i] for i in condition.get('args', [])]
            if not (any(n.get('op') == 'ilt' for n in guard_args)
                    and any(n.get('op') == 'ine' for n in guard_args)):
                raise LoweringError('Unexpected WetStar reader bounds predicate')
            address = nodes[read['args'][0]]
            if (any(i != read['args'][0] for i in read['args'])
                    or address.get('op') != ('imad' if indexed else 'int_mul_low')
                    or indexed and index not in address.get('args', [])):
                raise LoweringError('Unexpected WetStar reader address expression')
            seen.add(axis)
            replacements.append((node, attribute, axis))
        if seen != {'x', 'y', 'z'}:
            raise LoweringError('Missing WetStar reader vector lanes')

    for node, attribute, axis in replacements:
        node_id = node['id']
        node.clear()
        node.update(id=node_id, op='particle_read', args=[index], source=source,
                    attribute=f'Niagara.{attribute}.{axis}')
