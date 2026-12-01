"""Decode one observed Rebirth system compiled dataset from a bounded capture.

The caller supplies the byte offset of its first variable FName. This is an
observed Rebirth serialization profile, not a general unversioned UE parser.
Type widths are inferred from repeated names and validated by stored totals.
"""


import hashlib
import struct


_TYPES = {
    'aa067f8f': ('float', ('',)),
    '52c6a861': ('float', ('.X', '.Y', '.Z', '.W')),
    '21408846': ('float', ('.X', '.Y', '.Z', '.W')),
    '0c51a7e2': ('float', ('.X', '.Y', '.Z', '.W')),
    '3541b28b': ('float', ('.X', '.Y', '.Z')),
    'ac5e1105': ('float', ('.X', '.Y')),
    '1cd205e2': ('int', ('',)),
    # Niagara bool is stored in an integer component (e.g. CedarLeaf TriggeredOnce).
    'b2b33c41': ('int', ('',)),
    # Captured Fog dataset ID is UE NiagaraID's integer index/acquire tag pair.
    'b914faa6': ('int', ('.Index', '.AcquireTag')),
}


def decode_dataset(data, metadata, start):
    if hashlib.sha256(data).hexdigest().lower() != metadata.get('sha256', '').lower():
        raise ValueError('capture and metadata SHA-256 differ')
    if metadata.get('classPath') != '/Script/Niagara.NiagaraSystem':
        raise ValueError('expected a NiagaraSystem capture')
    names = metadata['names']
    def take(offset, count):
        if offset < 0 or count < 0 or offset + count > len(data):
            raise ValueError('dataset exceeds capture bounds')
        return data[offset:offset + count]
    def u32(offset):
        return struct.unpack('<I', take(offset, 4))[0]
    def name(offset):
        index, number = struct.unpack('<II', take(offset, 8))
        if index >= len(names) or number:
            raise ValueError('unsupported FName at offset ' + str(offset))
        return names[index]
    count = u32(start - 4)
    if count < 1 or count > 4096:
        raise ValueError('invalid dataset variable count')
    offset, rows, lanes = start, [], []
    totals = {'float': 0, 'int': 0}
    for _ in range(count):
        attr = name(offset)
        if take(offset + 8, 6) != bytes.fromhex('00 01 31 58 46 56') or take(offset + 18, 8) != bytes.fromhex('01 00 02 00 00 00 00 00'):
            raise ValueError('unexpected variable record at offset ' + str(offset))
        type_hash = take(offset + 14, 4).hex()
        if type_hash not in _TYPES:
            raise ValueError('unknown type discriminator ' + type_hash)
        scalar, suffixes = _TYPES[type_hash]
        value_size = u32(offset + 26)
        if value_size not in (0, len(suffixes) * 4):
            raise ValueError('unexpected variable value size at offset ' + str(offset))
        value = take(offset + 30, value_size)
        components = []
        for suffix in suffixes:
            lane = {'attribute_lane': attr + suffix, 'scalar': scalar,
                    'component': totals[scalar]}
            totals[scalar] += 1
            components.append(lane)
            lanes.append(lane)
        rows.append({'name': attr, 'name_offset': offset, 'type_discriminator': type_hash,
                     'default_bytes': value.hex(), 'components': components})
        offset += 30 + value_size
    if take(offset, 3) != bytes.fromhex('80 05 02'):
        raise ValueError('missing dataset trailer at offset ' + str(offset))
    dataset_id = name(offset + 3)
    actual = {'float': u32(offset + 11), 'int': u32(offset + 15)}
    if totals != actual:
        raise ValueError(f'inferred component counts {totals} differ from stored totals {actual}')
    return {'capture_sha256': metadata['sha256'], 'start': start, 'end': offset + 19,
            'dataset_id': dataset_id, 'counts': actual, 'variables': rows, 'lanes': lanes,
            'interpretation': 'Sequential per-type components inferred from observed type widths; totals verified against serialized counts.'}


def _emitter_binding(data, metadata, emitter):
    if not isinstance(emitter, str) or not emitter:
        raise ValueError('invalid emitter name')
    if hashlib.sha256(data).hexdigest().lower() != metadata.get('sha256', '').lower():
        raise ValueError('capture and metadata SHA-256 differ')
    if metadata.get('classPath') != '/Script/Niagara.NiagaraSystem':
        raise ValueError('expected a NiagaraSystem capture')
    names = metadata['names']
    binding_names = [emitter + '.' + suffix for suffix in (
        'SpawnInterval', 'InterpSpawnStartDt', 'SpawnGroup', 'Age', 'RandomSeed')]
    binding_names += ['Engine.' + emitter + '.' + suffix for suffix in (
        'InstanceSeed', 'TotalSpawnedParticles', 'VfxMaterialIndependentParameterInstanceSeed')]
    types = ('aa067f8f', 'aa067f8f', '1cd205e2', 'aa067f8f',
             '1cd205e2', '1cd205e2', '1cd205e2', '1cd205e2')
    binding = bytearray()
    for variable, type_hash in zip(binding_names, types):
        indices = [i for i, name in enumerate(names) if name == variable]
        if len(indices) != 1:
            raise ValueError('missing or ambiguous emitter binding name: ' + variable)
        binding += struct.pack('<II', indices[0], 0)
        binding += bytes.fromhex('00 01 31 58 46 56')
        binding += bytes.fromhex(type_hash)
        binding += bytes.fromhex('01 00 02 00 00 00 00 00 00 00 00 00')
    return binding


def discover_emitter_dataset(data, metadata, emitter):
    """Find a dataset through its complete eight-record emitter binding.

    Both observed binding trailer flags (0x22 and 0xa2) are supported. A
    candidate must also decode completely and match its stored lane counts;
    ambiguous bindings fail rather than choosing a capture-dependent offset.
    """
    binding = _emitter_binding(data, metadata, emitter)
    matches = []
    position = data.find(binding)
    while position != -1:
        trailer = position + len(binding)
        if data[trailer:trailer + 3] in (bytes.fromhex('80 11 22'), bytes.fromhex('80 11 a2')):
            try:
                result = decode_dataset(data, metadata, trailer + 7)
            except ValueError:
                pass
            else:
                result['emitter_binding'] = emitter
                result['binding_offset'] = position
                matches.append(result)
        position = data.find(binding, position + 1)
    if len(matches) != 1:
        raise ValueError('missing or ambiguous emitter dataset binding')
    return matches[0]
