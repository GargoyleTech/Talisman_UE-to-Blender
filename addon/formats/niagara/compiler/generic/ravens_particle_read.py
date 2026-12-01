"""Bind the two proven Fountain001 reads in the cooked Ravens SM5 shader."""

import hashlib
import json

from .lower_float import LoweringError

SHADER = '76c9534eda2c1d928600bf349496a1af1e8ccaa4f9404f9ba79aae5e8f29b2f5'
PROGRAM = 'a950dd6aa477c945bd935003a9a1d8b5e7486760761552adec6174854acc2440'
COUNT = {'cb0[0][24].w': (207, 215), 'cb0[0][30].z': (329,)}
BUFFERS = {
    't3': ('cb0[0][25].x', 'cb0[0][26].y', (224, 227, 228)),
    't6': ('cb0[0][30].w', 'cb0[0][32].x', (338, 341, 342)),
}


def is_program(program):
    packed = json.dumps(program, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(packed).hexdigest() == PROGRAM


def bind(lifted, phase, source):
    """Keep the bounds tests and replace reads from the engine dispatch buffers."""
    nodes = {node['id']: node for node in lifted['nodes']}
    positions = {}
    for buffer, (stride, _, lines) in BUFFERS.items():
        if phase == 'spawn' or buffer == 't6':
            positions.update({line: (buffer, stride, axis) for line, axis in zip(lines, 'xyz', strict=True)})
    counts = {line: register for register, lines in COUNT.items() for line in lines
              if phase == 'spawn' or line == 329}
    for node in nodes.values():
        line = node.get('line')
        if node['op'] == 'resource_load' and node['binding'] in BUFFERS:
            buffer, stride, axis = positions.pop(line, (None, None, None))
            address = nodes[node['args'][0]]
            if (node['binding'] != buffer or node['component'] != 'x'
                    or address['op'] != 'imad' or len(address['args']) != 3
                    or nodes[address['args'][1]].get('register') != stride):
                raise LoweringError(f'Unexpected Ravens source position load at line {line}')
            index = address['args'][2]
            node_id = node['id']
            node.clear()
            node.update(id=node_id, op='particle_read', args=[index],
                        source=source, attribute=f'Niagara.Position.{axis}')
        elif node.get('opcode') == 'ld_uav_typed' and line in counts:
            register = counts.pop(line)
            if register not in node['text'].lower():
                raise LoweringError(f'Unexpected Ravens source count load at line {line}')
            node_id = node['id']
            node.clear()
            node.update(id=node_id, op='particle_count', source=source, args=[])
    if positions or counts:
        raise LoweringError('Expected Ravens source particle reads are missing')


def validate_descriptors(readers):
    """Check the frozen resource registers against the bytecode's read sites."""
    if len(readers) != 2:
        raise ValueError('Expected two Ravens particle readers')
    for descriptor, (buffer, (stride, attribute, _)), count in zip(
        readers, BUFFERS.items(), COUNT, strict=True
    ):
        names = ('Get Vector By Index',) if buffer == 't6' else ('Get Num Particles', 'Get Vector By Index')
        functions = descriptor['functions']
        index_base = descriptor.get('attribute_indices') or {}
        offset = index_base.get('byte_offset', -32) + 4 * (len(names) - 1)
        register = f'cb0[0][{offset // 16}].{"xyzw"[(offset % 16) // 4]}'
        if (not descriptor['bound'] or descriptor['float_buffer'] != buffer
                or (descriptor.get('instance_count') or {}).get('register') != count
                or (descriptor.get('float_stride') or {}).get('register') != stride
                or index_base.get('buffer') != 0 or register != attribute
                or tuple(item['definition'] for item in functions) != names
                or functions[-1]['attribute'] != 'Position'):
            raise ValueError('Unexpected Ravens particle-reader descriptor')
