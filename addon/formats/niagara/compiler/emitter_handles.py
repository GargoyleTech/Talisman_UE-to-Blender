"""Read observed Rebirth cooked emitter handle records.

Rebirth stores each handle in a 42-byte record. Package references are
one-based export indices.
"""


import hashlib
import struct


def discover_handles(data, metadata, inventory):
    """Find one strictly validated cooked handle array in a captured system.

    This recognizes the observed 42-byte Rebirth record framing, not arbitrary
    Niagara serialization. The GUID name, local emitter reference, complete
    array count and unique names/IDs must all agree. Ambiguity fails closed.
    """
    system = inventory['system']
    if (metadata.get('path') != inventory['asset'] or metadata.get('index') != system['index']
            or metadata.get('classPath') != system['classPath']
            or metadata.get('bytes') != len(data)
            or metadata.get('sha256') != hashlib.sha256(data).hexdigest()):
        raise ValueError('captured system does not match inspected export')
    names = metadata.get('names')
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError('invalid system capture name table')
    emitters = {e['export']['index']: e['export'] for e in inventory['emitters']}
    candidates = []
    for start in range(4, len(data) - 41):
        if data[start:start+2] != b'\x00\x0d':
            continue
        count = struct.unpack_from('<I', data, start - 4)[0]
        if not 1 <= count <= len(emitters) or start + count * 42 > len(data):
            continue
        result = []
        for i in range(count):
            off = start + i * 42
            if data[off:off+2] != b'\x00\x0d' or data[off+39:off+42] != b'\x80\x05\x03':
                break
            guid = ''.join(f'{word:08X}' for word in struct.unpack_from('<4I', data, off+2))
            id_index, id_number = struct.unpack_from('<II', data, off+18)
            enabled = data[off+26]
            name_index, name_number, ref = struct.unpack_from('<IIi', data, off+27)
            if (id_number or name_number or id_index >= len(names) or name_index >= len(names)
                    or names[id_index] != guid or not names[name_index] or enabled not in (0, 1)
                    or ref <= 0 or ref - 1 not in emitters):
                break
            emitter = emitters[ref - 1]
            result.append({'name': names[name_index], 'enabled': bool(enabled), 'id': guid,
                           'package_index': ref, 'export_index': ref - 1,
                           'export_name': emitter['name'], 'record_offset': off,
                           'enabled_offset': off + 26})
        if (len(result) == count and len({x['id'] for x in result}) == count
                and len({x['name'] for x in result}) == count
                and len({x['export_index'] for x in result}) == count):
            candidates.append(result)
    if len(candidates) != 1:
        raise ValueError(f'expected one supported emitter handle array; found {len(candidates)}')
    return candidates[0]
