"""Verify and bind the captured Fireflies cross-emitter particle reader.

The caller establishes producer ordering and compatible owner transforms.
"""
import hashlib
import json

from .particle_reader_bindings import resolve_particle_readers

SHADER = '5e2c2d262b032d15db01470022bd9ac446a329c2a861a6ff07ff5d29cde1dfc1'
PROGRAM = '6d30190a7b497b997d93a4b8724a188a96db45a964f4ed4b918338d2f1229b19'
SOURCE_ALIAS = 'Attractor'
SOURCE_EMITTER = 'Attractor_2'
FLIES_SHADER = '648f79c7c6832791ef361bc7d503373023a777fc76a57ef4729edf38b4a277be'
FLIES_PROGRAM = '1962203c6bcfd8f1c4535c684eb28e18cb007a319bef66ea6e363c667b0e5c32'
FLIES_SOURCE_EMITTER = 'Attractor_0'
FLIES_LARGE_SHADER = '62bde6a0d4197a42ff096dc67b23f0229be3dc07b769bf9cd79171ca70cc4a5c'
FLIES_LARGE_PROGRAM = '067d61d2da577684ab97b4ca78e7a9947da818986420a0d0423d20c156cbee33'

_PROFILES = {
    SHADER: {'program': PROGRAM, 'source': SOURCE_EMITTER, 'export': 21,
             'buffer': 't2', 'count': 'cb0[0][24].w', 'stride': 'cb0[0][25].x',
             'attribute': 'cb0[0][26].x', 'count_lines': (207, 225),
             'position_lines': (234, 237, 238), 'index_line': 224},
    FLIES_SHADER: {'program': FLIES_PROGRAM, 'source': FLIES_SOURCE_EMITTER, 'export': 12,
                   'buffer': 't7', 'count': 'cb0[0][28].z', 'stride': 'cb0[0][28].w',
                   'attribute': 'cb0[0][30].x', 'count_lines': (266, 284),
                   'position_lines': (293, 296, 297), 'index_line': 283},
    FLIES_LARGE_SHADER: {'program': FLIES_LARGE_PROGRAM, 'source': FLIES_SOURCE_EMITTER, 'export': 16,
                         'buffer': 't8', 'count': 'cb0[0][29].z', 'stride': 'cb0[0][29].w',
                         'attribute': 'cb0[0][31].x', 'count_lines': (270, 288),
                         'position_lines': (297, 300, 301), 'index_line': 287},
}



def describe(shader, source_properties):
    """Verify cooked interface, shader and source target; return read sites.

    The two count reads feed both random index selection and bounds checking.
    The original index expression and its zero fallback must remain intact.
    """
    packed = json.dumps(shader['program'], sort_keys=True, separators=(',', ':')).encode()
    profile = _PROFILES.get(shader['source']['shader_sha256'])
    if profile is None or hashlib.sha256(packed).hexdigest() != profile['program']:
        raise ValueError('Not a verified attractor reader shader')
    readers = resolve_particle_readers(shader)
    if len(readers) != 1:
        raise ValueError('Expected one Fireflies particle reader')
    reader = readers[0]
    functions = reader['functions']
    if (reader.get('symbol') != 'Emitter_NewParticleAttributeReader'
            or reader.get('default_export_index') != profile['export'] or not reader.get('bound')
            or reader.get('float_buffer') != profile['buffer'] or reader.get('int_buffer') is not None
            or (reader.get('instance_count') or {}).get('register') != profile['count']
            or (reader.get('float_stride') or {}).get('register') != profile['stride']
            or (reader.get('attribute_indices') or {}).get('register') != profile['attribute']
            or functions != [
                {'definition': 'Get Num Particles', 'mode': 'count', 'type': 'int'},
                {'definition': 'Get Vector By Index', 'attribute': 'Position', 'mode': 'index', 'type': 'vec3'},
            ]):
        raise ValueError('Unexpected Fireflies particle reader descriptor')
    if (source_properties.get('package') != shader['properties']['package']
            or source_properties.get('export_index') != reader['default_export_index']
            or [p.get('value') for p in source_properties.get('properties', [])
                if p.get('name') == 'EmitterName'] != [SOURCE_ALIAS]):
        raise ValueError('Fireflies reader targets another emitter')
    attribute = profile['attribute'].replace('.x', '.y')
    return {'source_alias': SOURCE_ALIAS, 'source_emitter': profile['source'],
            'count_register': profile['count'], 'count_lines': list(profile['count_lines']),
            'buffer': profile['buffer'], 'stride_register': profile['stride'],
            'attribute_register': attribute, 'position_lines': list(profile['position_lines']),
            'requires_producer_before_consumer': True}




def is_program(program):
    digest = hashlib.sha256(json.dumps(program, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return any(profile['program'] == digest for profile in _PROFILES.values())


def profile_for_program(program):
    """Return the verified reader slots for an exact compiled program."""
    digest = hashlib.sha256(json.dumps(program, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    matches = [profile for profile in _PROFILES.values() if profile['program'] == digest]
    if len(matches) != 1:
        raise ValueError('Unverified attractor reader program')
    profile = matches[0]
    return {**profile, 'attribute_register': profile['attribute'].replace('.x', '.y')}


def bind(lifted, phase, source, program=None):
    """Replace captured loads while preserving native index and guard SSA."""
    from .lower_float import LoweringError
    nodes = {node['id']: node for node in lifted['nodes']}
    digest = (PROGRAM if program is None else
              hashlib.sha256(json.dumps(program, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
    matches = [profile for profile in _PROFILES.values() if profile['program'] == digest]
    if len(matches) != 1:
        raise LoweringError('Unverified attractor reader program')
    profile = matches[0]
    positions = dict(zip(profile['position_lines'], 'xyz'))
    counts = set(profile['count_lines'])
    for node in nodes.values():
        line = node.get('line')
        if node.get('op') == 'resource_load' and node.get('binding') == profile['buffer']:
            axis = positions.pop(line, None)
            address = nodes[node['args'][0]]
            if (axis is None or node.get('component') != 'x' or address.get('op') != 'imad'
                    or len(address.get('args', [])) != 3
                    or nodes[address['args'][1]].get('register') != profile['stride']):
                raise LoweringError(f'Unexpected Fireflies position load at line {line}')
            index = address['args'][2]
            if nodes[index].get('op') != 'ftoi' or nodes[index].get('line') != profile['index_line']:
                raise LoweringError('Unexpected Fireflies particle index')
            node_id = node['id']
            node.clear()
            node.update(id=node_id, op='particle_read', args=[index], source=source,
                        attribute=f'Niagara.Position.{axis}')
        elif node.get('opcode') == 'ld_uav_typed' and line in counts:
            if profile['count'] not in node['text'].lower():
                raise LoweringError(f'Unexpected Fireflies count load at line {line}')
            counts.remove(line)
            node_id = node['id']
            node.clear()
            node.update(id=node_id, op='particle_count', source=source, args=[])
    if positions or counts:
        raise LoweringError(f'Missing Fireflies reader loads in {phase}: {positions}, {counts}')
