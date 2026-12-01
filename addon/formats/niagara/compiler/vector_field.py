"""Read captured UE4 cooked VectorFieldStatic exports without bundling assets.

Payload bytes are little-endian FFloat16Color in x-fastest volume order. Only
inline, uncompressed bulk data is accepted; unsupported layouts fail closed.
"""


import hashlib
import math
import re
import struct


_REBIRTH_FIELD_REF_HEADER = bytes.fromhex('800503')


_REBIRTH_FIELD_REF_FOLLOWERS = (
    bytes.fromhex('010601020102010700020205'),
    bytes.fromhex('00080102010201070105'),
    bytes.fromhex('01060106010700020205'),
)


_REBIRTH_FIELD_OBJECT = re.compile(
    r'/Game/(?P<package>[A-Za-z0-9_/-]+)\.[A-Za-z0-9_-]+')


def rebirth_system_vector_fields(data, metadata):
    """Read resident vector-field references and their serialized keys."""
    digest = hashlib.sha256(data).hexdigest()
    if (metadata.get('classPath') != '/Script/Niagara.NiagaraSystem'
            or metadata.get('sha256') != digest or metadata.get('bytes') != len(data)):
        raise ValueError('Rebirth vector-field binding needs a verified system export')
    imports = {}
    for row in metadata['imports']:
        index, object_path = row.get('packageIndex'), row.get('path')
        if type(index) is not int or index >= 0 or not object_path or row.get('error'):
            continue
        match = _REBIRTH_FIELD_OBJECT.fullmatch(object_path)
        if match:
            if index in imports:
                raise ValueError('Ambiguous Rebirth vector-field import index')
            imports[index] = (object_path, match['package'])

    candidates = []
    search = 0
    name_count = len(metadata['names'])
    while (header := data.find(_REBIRTH_FIELD_REF_HEADER, search)) >= 0:
        search = header + len(_REBIRTH_FIELD_REF_HEADER)
        start = search + 16
        if start > len(data):
            break
        first, second, reserved, count = struct.unpack_from('<4I', data, search)
        end = start + 8 * count
        if (not (first < name_count and second == first + 1 and second < name_count)
                or reserved != 0 or count == 0 or end > len(data)
                or not data.startswith(_REBIRTH_FIELD_REF_FOLLOWERS, end)):
            continue
        entries = list(struct.iter_unpack('<Ii', data[start:end]))
        if any(index not in imports for _, index in entries) or len({key for key, _ in entries}) != count:
            continue
        for row, (key, index) in enumerate(entries):
            object_path, package = imports[index]
            candidates.append({'package': f'End/Content/{package}.uasset',
                               'object_path': object_path, 'package_index': index,
                               'reference_offset': start + row * 8 + 4,
                               'reference_key': f'{key:08x}', 'system_export_sha256': digest})
    return candidates


def rebirth_system_vector_field(data, metadata, *, key=None):
    """Select one serialized reference, optionally by its verified key."""
    candidates = rebirth_system_vector_fields(data, metadata)
    if key is not None:
        candidates = [reference for reference in candidates if reference['reference_key'] == key]
    if len(candidates) != 1:
        suffix = '' if key is None else f' for key {key}'
        raise ValueError(f'Expected one serialized Rebirth vector-field reference{suffix}, found {len(candidates)}')
    return candidates[0]


def rebirth_script_vector_field_key(data, metadata, parameter, name_offset, key_offset):
    """Read the object-array key at an authenticated script parameter layout."""
    prefix = bytes.fromhex('ffffffff000131584656622982a90100010000000000')
    marker = name_offset + 8 + len(prefix)
    if not (0 <= name_offset < marker < key_offset <= len(data) - 8):
        raise ValueError('Invalid Rebirth vector-field parameter offsets')
    name_index, instance = struct.unpack_from('<II', data, name_offset)
    names = metadata['names']
    if (instance != 0 or name_index >= len(names) or names[name_index] != parameter
            or data[name_offset + 8:marker] != prefix
            or data[marker:marker + 8] != b'0XFV' + struct.pack('<I', 40)
            or data[key_offset + 4:key_offset + 8] != b'\x01\x01\x01\x00'):
        raise ValueError('Unexpected Rebirth vector-field parameter record')
    return f'{struct.unpack_from("<I", data, key_offset)[0]:08x}'


def discover_rebirth_script_vector_field_key(data, metadata, parameter):
    """Locate the typed field parameter and its serialized object-array key."""
    names = metadata["names"]
    if names.count(parameter) != 1:
        raise ValueError(f"Expected one vector field parameter name {parameter}")
    fname = struct.pack("<II", names.index(parameter), 0)
    candidates = []
    offset = data.find(fname)
    while offset != -1:
        if offset + 42 <= len(data) and data[offset + 30:offset + 38] == b"0XFV\x28\x00\x00\x00":
            flag, padding = struct.unpack_from("<HH", data, offset + 38)
            key_offset = offset + 74 + padding
            if (flag == 8 and padding <= 15 and key_offset + 8 <= len(data)
                    and data[offset + 42:offset + 42 + padding] == bytes(padding)):
                candidates.append(rebirth_script_vector_field_key(data, metadata, parameter, offset, key_offset))
        offset = data.find(fname, offset + 1)
    if len(candidates) != 1:
        raise ValueError(f"Expected one typed vector field record for {parameter}, found {len(candidates)}")
    return candidates[0]


def decode_rebirth_vector_field(data, meta):
    """Decode a verified unversioned Rebirth static vector field."""
    digest = hashlib.sha256(data).hexdigest()
    if (meta.get('classPath') != '/Script/Engine.VectorFieldStatic'
            or not isinstance(meta.get('path'), str) or not isinstance(meta.get('index'), int)
            or meta.get('bytes') != len(data) or meta.get('sha256', '').lower() != digest):
        raise ValueError('unrecognized Rebirth vector field capture')
    if len(data) < 64 or data[:2] != b'\x00\x0b' or data[14] != 1:
        raise ValueError('unsupported unversioned field header')
    dims = struct.unpack_from('<3I', data, 2)
    bounds = struct.unpack_from('<6fB', data, 15)
    guid, flags, count, disk_size, bulk_offset = struct.unpack_from('<4Iq', data, 40)
    if (any(size == 0 for size in dims) or bounds[6] != 1
            or not all(math.isfinite(value) for value in bounds[:6])
            or any(low >= high for low, high in zip(bounds[:3], bounds[3:6], strict=True))
            or guid != 0 or flags != 0x48 or count != math.prod(dims) * 8
            or disk_size != count or len(data) != 64 + count):
        raise ValueError('invalid unversioned field or inline bulk header')
    payload = data[64:]
    if not all(all(math.isfinite(v) for v in voxel) for voxel in struct.iter_unpack('<4e', payload)):
        raise ValueError('non-finite vector sample')
    return ({'package': meta['path'], 'export_index': meta['index'], 'export_sha256': digest,
             'dimensions': list(dims), 'bounds_min': list(bounds[:3]),
             'bounds_max': list(bounds[3:6]), 'format': 'little-endian IEEE 754 binary16 RGBA',
             'index_order': 'x + size_x * (y + size_y * z)',
             'payload_sha256': hashlib.sha256(payload).hexdigest(),
             'payload_bytes': len(payload), 'bulk_flags': flags,
             'bulk_package_offset': bulk_offset}, payload)
