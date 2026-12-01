"""Conservative structural discovery of Rebirth compiled system datasets.

This discovers serialized variable arrays, not emitter ownership or runtime
bindings. Unknown types, malformed records, and ambiguous pairs are rejected.
"""


import hashlib
import struct
from .rebirth_spawn_attributes import spawn_attributes
from .system_lane_types import TYPES


_TYPES = {**TYPES, '21408846': [('float', '.' + axis) for axis in 'XYZW'],
          '0c51a7e2': [('float', '.' + channel) for channel in 'RGBA'],
          '52c6a861': [('float', f'.F{i}') for i in range(4)],
          'badab4cd': [('float', f'.M{r}{c}') for r in range(4) for c in range(4)]}


_MARKER = bytes.fromhex('000131584656')


def discover(data, metadata):
    digest = hashlib.sha256(data).hexdigest()
    if (metadata.get('sha256', '').lower() != digest or metadata.get('bytes') != len(data)
            or metadata.get('classPath') != '/Script/Niagara.NiagaraSystem'):
        raise ValueError('system capture and metadata do not match')
    names = metadata.get('names')
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError('invalid package name table')
    candidates = []
    pos = 0
    while True:
        marker = data.find(_MARKER, pos)
        if marker < 0:
            break
        pos = marker + 1
        start = marker - 8
        if start < 4:
            continue
        count = struct.unpack_from('<I', data, start - 4)[0]
        if not 1 <= count <= 4096:
            continue
        offset = start
        totals = {'float': 0, 'int': 0}
        lanes = []
        for _ in range(count):
            if offset + 30 > len(data):
                break
            idx, number = struct.unpack_from('<II', data, offset)
            kind = data[offset + 14:offset + 18].hex()
            if (number or idx >= len(names) or data[offset + 8:offset + 14] != _MARKER
                    or kind not in _TYPES or data[offset + 18:offset + 26] not in
                    (bytes.fromhex('0100020000000000'), bytes.fromhex('0100030000000000'))):
                break
            size = struct.unpack_from('<I', data, offset + 26)[0]
            if size not in (0, 4 * len(_TYPES[kind])) or offset + 30 + size > len(data):
                break
            for scalar, suffix in _TYPES[kind]:
                lanes.append({'name': names[idx] + suffix, 'scalar': scalar, 'component': totals[scalar]})
                totals[scalar] += 1
            offset += 30 + size
        else:
            if offset + 8 <= len(data) and struct.unpack_from('<II', data, offset) == (totals['float'], totals['int']):
                candidates.append({'start': start, 'end': offset, 'count': count, 'counts': totals, 'lanes': lanes})
    return candidates


def system_datasets(data, metadata):
    """Return the unique adjacent system and update instance parameter arrays.

    The observed layout either has a fixed-size intervening spawn-parameter
    dataset or three consecutive typed datasets. In the latter case require
    both serialized dataset boundaries and Engine-only spawn parameters. Require
    a spawn-info lane in the system array to exclude unrelated variable arrays.
    """
    candidates = discover(data, metadata)
    def is_system_ds(c):
        return any(x['name'].endswith(('.SpawnGroup', '.CurrentLoopDuration')) for x in c['lanes'])

    pairs = {(a['start'], b['start']): (a, None, b) for a in candidates for b in candidates
             if 148 <= b['start'] - a['end'] <= 512
             and is_system_ds(a)
             and any(x['name'].startswith('Engine.') for x in b['lanes'])}
    def adjacent(a, b):
        return (b['start'] - a['end'] == 16
                and data[a['end'] + 8:a['end'] + 12] == bytes.fromhex('00020205'))

    for a in candidates:
        if not is_system_ds(a):
            continue
        for middle in candidates:
            if not adjacent(a, middle) or not all(x['name'].startswith(('Engine.', 'User.')) for x in middle['lanes']):
                continue
            for b in candidates:
                if adjacent(middle, b):
                    pairs[a['start'], b['start']] = a, middle, b
    if len(pairs) != 1:
        raise ValueError(f'expected one supported system dataset pair, found {len(pairs)}')
    a, middle, b = next(iter(pairs.values()))
    layout = {'capture_sha256': metadata['sha256'].lower(), 'lanes': a['lanes'],
              'spawn_instance_parameter_lanes': middle['lanes'] if middle else [],
              'update_instance_parameter_lanes': b['lanes'],
              'dataset_offsets': [a['start'], b['start']], 'update_dataset_end': b['end']}
    try:
        order, slots, reflected = spawn_attributes(data, metadata['names'], a['lanes'], layout['dataset_offsets'])
        layout.update(spawn_attribute_order=order, spawn_attribute_emitters=slots,
                      system_properties_offset=reflected)
    except ValueError as exc:
        layout['spawn_attribute_order_unavailable'] = str(exc)
    return layout
