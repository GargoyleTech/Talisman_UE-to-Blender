"""Read captured UE4 cooked VectorFieldStatic exports without bundling assets.

Payload bytes are little-endian FFloat16Color in x-fastest volume order. Only
inline, uncompressed bulk data is accepted; unsupported layouts fail closed.
"""
import hashlib
import math
import re
import struct

from .cooked_properties import Reader


_REBIRTH_FIELD_REF_HEADER = bytes.fromhex('800503')
_REBIRTH_FIELD_REF_FOLLOWERS = (
    bytes.fromhex('010601020102010700020205'),
    bytes.fromhex('00080102010201070105'),
    bytes.fromhex('01060106010700020205'),
)
_REBIRTH_FIELD_OBJECT = re.compile(
    r'/Game/Effect/Resident/VectorField/(?P<name>[A-Za-z0-9_]+)\.(?P=name)')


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
            imports[index] = (object_path, match['name'])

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
            object_path, name = imports[index]
            candidates.append({'package': f'End/Content/Effect/Resident/VectorField/{name}.uasset',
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


def rebirth_field_sample_callback(field, slot):
    """Lower VectorVM SampleField coordinates from Unreal units to normalized UVW."""
    from .field_particle_vm_lower import VectorVMLoweringError

    minimum, maximum = field['bounds_min'], field['bounds_max']
    if len(minimum) != 3 or len(maximum) != 3 or any(b <= a for a, b in zip(minimum, maximum)):
        raise VectorVMLoweringError('invalid vector field bounds')

    def sample(args, component):
        if len(args) != 3 or component not in range(3):
            raise VectorVMLoweringError('invalid vector field signature')
        coords = [{'op': 'div', 'args': [{'op': 'sub', 'args': [x, a]}, b - a]}
                  for x, a, b in zip(args, minimum, maximum, strict=True)]
        return {'op': 'xyz'[component], 'args': [{'op': 'sample_vector_field', 'field': slot, 'args': coords}]}

    return sample


def decode_rebirth_vector_field(data, meta):
    """Decode a verified unversioned Rebirth static vector field."""
    name = meta.get('name')
    path = f'End/Content/Effect/Resident/VectorField/{name}.uasset'
    digest = hashlib.sha256(data).hexdigest()
    if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_]+', name)
            or meta.get('path', '').casefold() != path.casefold()
            or meta.get('index') != 0 or meta.get('classPath') != '/Script/Engine.VectorFieldStatic'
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
    return ({'package': meta['path'], 'export_index': 0, 'export_sha256': digest,
             'dimensions': list(dims), 'bounds_min': list(bounds[:3]),
             'bounds_max': list(bounds[3:6]), 'format': 'little-endian IEEE 754 binary16 RGBA',
             'index_order': 'x + size_x * (y + size_y * z)',
             'payload_sha256': hashlib.sha256(payload).hexdigest(),
             'payload_bytes': len(payload), 'bulk_flags': flags,
             'bulk_package_offset': bulk_offset}, payload)


def decode_vector_field(data, meta):
    if meta.get('classPath') != '/Script/Engine.VectorFieldStatic':
        raise ValueError('expected a VectorFieldStatic export')
    digest = hashlib.sha256(data).hexdigest()
    if digest != meta.get('sha256', '').lower():
        raise ValueError('export SHA-256 does not match metadata')
    reader = Reader(data, meta['names'])
    tags = reader.tags()
    by_name = {tag['name']: tag for tag in tags}
    def integer(name):
        tag = by_name[name]
        if tag['type'] != 'IntProperty' or tag.get('decodeError') or tag['size'] != 4:
            raise ValueError('invalid dimension ' + name)
        return tag['value']
    dims = [integer('Size' + axis) for axis in 'XYZ']
    if any(n <= 0 or n > 2048 for n in dims):
        raise ValueError('invalid vector field dimensions')
    box = by_name['Bounds']
    if box['type'] != 'StructProperty' or box['info']['StructType'] != 'Box' or box['size'] != 25:
        raise ValueError('unsupported bounds encoding')
    bounds = struct.unpack_from('<6fB', data, box['payloadStart'])
    if bounds[6] != 1 or not all(math.isfinite(v) for v in bounds[:6]):
        raise ValueError('invalid bounds')
    # UObject object-GUID flag, then FByteBulkData header: flags, element
    # count, on-disk size, absolute package offset. Offset is informational
    # for inline payloads and is not relative to this captured export.
    object_guid, flags, count, disk_size, bulk_offset = struct.unpack('<IIIIq', reader.take(24))
    expected = math.prod(dims) * 8
    if object_guid != 0 or flags != 0x48 or count != expected or disk_size != expected:
        raise ValueError('unsupported or inconsistent inline bulk header')
    payload = reader.take(expected)
    if reader.pos != len(data):
        raise ValueError('unexpected trailing export data')
    values = struct.iter_unpack('<4e', payload)
    if not all(all(math.isfinite(v) for v in voxel) for voxel in values):
        raise ValueError('non-finite vector sample')
    report = {'package': meta.get('path'), 'export_index': meta.get('index'),
              'export_sha256': digest, 'dimensions': dims,
              'bounds_min': list(bounds[:3]), 'bounds_max': list(bounds[3:6]),
              'format': 'little-endian IEEE 754 binary16 RGBA',
              'index_order': 'x + size_x * (y + size_y * z)',
              'payload_sha256': hashlib.sha256(payload).hexdigest(),
              'payload_bytes': len(payload), 'bulk_flags': flags,
              'bulk_package_offset': bulk_offset}
    return report, payload


def decode_vector_field_interface(data, meta):
    """Resolve the field import and tiling flags in a captured Niagara DI."""
    if meta.get('classPath') != '/Script/Niagara.NiagaraDataInterfaceVectorField':
        raise ValueError('expected a NiagaraDataInterfaceVectorField export')
    if hashlib.sha256(data).hexdigest() != meta.get('sha256', '').lower():
        raise ValueError('export SHA-256 does not match metadata')
    reader = Reader(data, meta['names'])
    tags = {tag['name']: tag for tag in reader.tags()}
    if reader.take(4) != bytes(4) or reader.pos != len(data):
        raise ValueError('unsupported data interface trailer')
    field = tags.get('Field')
    index = field['value'] if field and field['type'] == 'ObjectProperty' else 0
    if index >= 0:
        raise ValueError('field must refer to an imported vector field')
    imports = [item for item in meta['imports'] if item['packageIndex'] == index]
    if len(imports) != 1 or not imports[0].get('path'):
        raise ValueError('unresolved vector field import')
    tile = []
    for axis in 'XYZ':
        tag = tags.get('bTile' + axis)
        if tag and (tag['type'] != 'BoolProperty' or 'decodeError' in tag):
            raise ValueError('invalid tiling flag')
        tile.append(tag['value'] if tag else False)  # UE4 constructor default
    return {'field': imports[0]['path'], 'tile': tile,
            'export_sha256': meta['sha256'], 'export_index': meta['index']}

def main():
    import argparse
    import json
    from pathlib import Path
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('export', type=Path)
    p.add_argument('metadata', type=Path)
    p.add_argument('output', type=Path, help='new local binary16 RGBA payload file')
    args = p.parse_args()
    report, payload = decode_vector_field(args.export.read_bytes(),
        json.loads(args.metadata.read_text(encoding='utf-8-sig')))
    with args.output.open('xb') as f:
        f.write(payload)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
