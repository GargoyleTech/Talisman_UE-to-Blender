"""Read numeric user parameters from Rebirth systems and placed components.

The installed mappings place UserParameterRedirects first, followed by the
inherited parameter store fields. Locate it by walking the compiled dataset
bindings from the independently validated system and update datasets.
"""


import math
import struct


_TYPES = {
    'aa067f8f': ('f', ('',)),
    '1cd205e2': ('i', ('',)),
    'b2b33c41': ('i', ('',)),
    'ac5e1105': ('f', ('.X', '.Y')),
    '3541b28b': ('f', ('.X', '.Y', '.Z')),
    '21408846': ('f', ('.X', '.Y', '.Z', '.W')),
    '0c51a7e2': ('f', ('.R', '.G', '.B', '.A')),
}


_TYPE_START = bytes.fromhex('000131584656')


_TYPE_TAIL = bytes.fromhex('0100020000000000')


def _properties(data, pos, field_limit, *, zero_fields=None):
    """Read the nonzero field indices and optionally collect serialized zero fields."""
    fragments = []
    index = masked = 0
    while True:
        if pos + 2 > len(data) or len(fragments) > field_limit:
            raise ValueError('truncated or oversized unversioned property header')
        flags, = struct.unpack_from('<H', data, pos)
        pos += 2
        index += flags & 127
        count = flags >> 9
        has_mask = bool(flags & 128)
        if index + count > field_limit:
            raise ValueError('unversioned property exceeds the supported schema')
        fragments.append((index, count, has_mask))
        masked += count if has_mask else 0
        index += count
        if flags & 256:
            break
    size = 0 if not masked else 1 if masked <= 8 else 2 if masked <= 16 else 4 * ((masked + 31) // 32)
    if pos + size > len(data):
        raise ValueError('truncated unversioned zero mask')
    mask = int.from_bytes(data[pos:pos + size], 'little')
    fields = []
    for index, count, has_mask in fragments:
        for field in range(index, index + count):
            if not has_mask or not mask & 1:
                fields.append(field)
            elif zero_fields is not None:
                zero_fields.add(field)
            if has_mask:
                mask >>= 1
    return pos + size, fields


def _count(data, pos, max_count=4096):
    if pos + 4 > len(data):
        raise ValueError('truncated Niagara array count')
    count, = struct.unpack_from('<I', data, pos)
    if count > max_count:
        raise ValueError('Niagara array count exceeds supported extent')
    return pos + 4, count


def _skip(data, pos, size):
    if pos + size > len(data):
        raise ValueError('truncated Niagara property')
    return pos + size


def _binding_collection(data, pos):
    pos, arrays = _properties(data, pos, 2)
    for _ in arrays:
        pos, count = _count(data, pos)
        for _ in range(count):
            pos, fields = _properties(data, pos, 2)
            pos = _skip(data, pos, 4 * len(fields))
    return pos


def _variable(data, pos, names):
    end = _skip(data, pos, 30)
    index, number = struct.unpack_from('<II', data, pos)
    kind = data[pos + 14:pos + 18].hex()
    if number or index >= len(names) or data[pos + 8:pos + 14] != _TYPE_START or data[pos + 18:pos + 26] != _TYPE_TAIL:
        raise ValueError('invalid Niagara parameter descriptor')
    offset, = struct.unpack_from('<I', data, pos + 26)
    return end, names[index], kind, offset


def _store_data(data, pos, names, redirects):
    pos, count = _count(data, pos)
    if count != len(redirects):
        raise ValueError('exposed parameter entries disagree with the redirect map')
    records = []
    for _ in range(count):
        pos, name, kind, offset = _variable(data, pos, names)
        if redirects.pop(name, None) != kind:
            raise ValueError(f'exposed parameter descriptor disagrees with its redirect for {name}')
        if kind not in _TYPES:
            raise ValueError(f'unsupported exposed parameter type {kind} for {name}')
        records.append((offset, name, kind))
    pos, size = _count(data, pos, 65536)
    end = _skip(data, pos, size)
    values = {}
    offset_end = 0
    for offset, name, kind in sorted(records):
        fmt, suffixes = _TYPES[kind]
        if offset != offset_end or offset + 4 * len(suffixes) > size:
            raise ValueError(f'invalid exposed parameter storage for {name}')
        for suffix in suffixes:
            value, = struct.unpack_from('<' + fmt, data, pos + offset_end)
            if not math.isfinite(value) or (kind == 'b2b33c41' and value not in (0, -1)):
                raise ValueError(f'invalid value for Niagara user parameter {name + suffix}')
            values[name + suffix] = value
            offset_end += 4
    if offset_end != size:
        raise ValueError('exposed parameter data have an unexpected extent')
    return end, values


def exposed_defaults(data, names, layout, handles):
    """Resolve the observed reflected store and validate each typed default."""
    reflected = layout.get('system_properties_offset')
    if reflected is None or not handles:
        raise ValueError('cannot establish exposed-parameter ownership without the reflected header and handles')
    _, fields = _properties(data, reflected, 64)
    if 26 not in fields or 31 not in fields:
        raise ValueError('missing reflected emitter handles or system compiled data')
    if 32 not in fields:
        return {}
    pos = handles[-1]['record_offset'] + 42
    if 27 in fields:  # ParameterCollectionOverrides (local/imported object refs)
        pos, count = _count(data, pos)
        pos = _skip(data, pos, 4 * count)
    pos = _skip(data, pos, 4 * sum(field in fields for field in (28, 29)))
    if 30 in fields:  # Native data-interface map (uint32 hash -> object ref)
        pos, removed = _count(data, pos)
        pos, count = _count(data, pos)
        if removed:
            raise ValueError('unsupported removal records in native data-interface map')
        pos = _skip(data, pos, 8 * count)
    pos, compiled_fields = _properties(data, pos, 12)
    if not {1, 2, 3} <= set(compiled_fields):
        raise ValueError('missing reflected compiled datasets')
    if 0 in compiled_fields:
        pos, instance_fields = _properties(data, pos, 7)
        if instance_fields != [1, 2]:
            raise ValueError('unsupported reflected instance parameter store layout')
        pos, count = _count(data, pos)
        for _ in range(count):
            pos, _, _, _ = _variable(data, pos, names)
        pos, size = _count(data, pos, 65536)
        pos = _skip(data, pos, size)
    system_start = layout['dataset_offsets'][0]
    if pos != system_start - 8 or data[pos:pos + 4] != bytes.fromhex('00020205'):
        raise ValueError('reflected system dataset differs from the typed layout')
    pos = layout['update_dataset_end'] + 8
    for field in compiled_fields:
        if field in (7, 11):
            pos, count = _count(data, pos)
            if count != len(handles):
                raise ValueError('compiled emitter binding count differs from the cooked handles')
        elif field >= 4:
            count = 1
        else:
            continue
        for _ in range(count):
            pos = _binding_collection(data, pos)

    return _redirected_store(data, pos, names)


def component_overrides(data, names):
    """Read a placed component's uncompressed OverrideParameters store."""
    return _redirected_store(data, 0, names)


def _redirected_store(data, pos, names):
    pos, store_fields = _properties(data, pos, 8)
    if store_fields not in ([0, 5], [0, 2, 3, 5]):
        raise ValueError('unsupported reflected Niagara user parameter store layout')
    pos, removed = _count(data, pos)
    pos, count = _count(data, pos)
    if removed or (count != 0) != (2 in store_fields):
        raise ValueError('invalid exposed parameter redirect map extent')
    redirects = {}
    for _ in range(count):
        pos, key, key_kind, key_tail = _variable(data, pos, names)
        pos, name, kind, value_tail = _variable(data, pos, names)
        if key_tail or value_tail or kind != key_kind or name != 'User.' + key or name in redirects:
            raise ValueError(f'invalid exposed parameter redirect for {name}')
        redirects[name] = kind
    values = {}
    if count:
        pos, values = _store_data(data, pos, names, redirects)
    if data[pos:pos + 4] != bytes.fromhex('ffffffff'):
        raise ValueError('unsupported exposed parameter compression field')
    return values
