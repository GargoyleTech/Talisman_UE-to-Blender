"""Verify cooked ParticleRead bindings for supported Rebirth shader captures.

The ordered serialized attributes describe the source. The caller verifies
their binding against the guarded loads of the linked shader.
"""


import hashlib
import struct
from .rebirth_dataset import discover_emitter_dataset


def discover_particle_reader(consumer, meta, shader, readers, system, system_meta):
    """Identify the two-reader Position/Velocity shape; reject ambiguity."""
    def capture(data, item, kind):
        if (item.get('sha256') != hashlib.sha256(data).hexdigest()
                or item.get('bytes') != len(data)
                or item.get('classPath') != '/Script/Niagara.' + kind
                or not isinstance(item.get('index'), int)):
            raise ValueError('Invalid structural ParticleRead capture')
    capture(consumer, meta, 'NiagaraScript')
    capture(system, system_meta, 'NiagaraSystem')
    path = meta.get('path')
    owner = meta.get('outer')
    name = meta.get('name')
    system_name = system_meta.get('name')
    system_object = system_meta.get('outer')
    if (not isinstance(path, str) or path != system_meta.get('path')
            or not isinstance(owner, str) or not isinstance(name, str)
            or not name.startswith('GPUComputeScript')
            or not isinstance(system_name, str) or system_object is not None
            or not owner.endswith('.' + system_name + ':' + owner.rsplit(':', 1)[-1])
            or ':' not in owner):
        raise ValueError('Unexpected structural ParticleRead ownership')
    if len(readers) != 2 or readers[0][0] != readers[1][0]:
        raise ValueError('Expected two identical cooked reader interfaces')
    reader_data = readers[0][0]
    if len(reader_data) < 12 or reader_data[:2] != b'\x00\x03':
        raise ValueError('Unexpected cooked ParticleRead source')
    size, = struct.unpack_from('<I', reader_data, 2)
    if size < 2 or len(reader_data) != size + 10 or reader_data[-4:] != bytes(4):
        raise ValueError('Unexpected cooked ParticleRead source size')
    raw = reader_data[6:6 + size]
    if raw[-1:] != b'\x00' or b'\x00' in raw[:-1]:
        raise ValueError('Unexpected cooked ParticleRead source name')
    try:
        source = raw[:-1].decode('ascii')
    except UnicodeDecodeError as exc:
        raise ValueError('Unexpected cooked ParticleRead source name') from exc
    if not source or source == owner.rsplit(':', 1)[-1]:
        raise ValueError('Unexpected cooked ParticleRead source name')
    indices = []
    for data, item in readers:
        capture(data, item, 'NiagaraDataInterfaceParticleRead')
        if item.get('path') != path or item.get('outer') != owner + '.' + name:
            raise ValueError('Unexpected ParticleRead source or owner')
        indices.append(item['index'])
    if len(set(indices)) != 2:
        raise ValueError('Duplicate ParticleRead interface')
    names = meta.get('names', [])
    records = []
    for at in range(max(0, len(consumer) - 35)):
        if struct.unpack_from('<I', consumer, at)[0] != 2:
            continue
        fields = struct.unpack_from('<IIIIIIII', consumer, at + 4)
        a, an, af, am, b, bn, bf, bm = fields
        if (a < len(names) and b < len(names) and names[a] == 'Position'
                and names[b] == 'Velocity' and (an, af, bn, bf) == (0, 1, 0, 1)):
            records.append((at, (am, bm)))
    if len(records) != 1 or records[0][1][1] - records[0][1][0] != 8 or records[0][1][0] % 8:
        raise ValueError('Missing, ambiguous or unsupported ParticleRead attribute record')
    dataset = discover_emitter_dataset(system, system_meta, source)
    return {'asset': path, 'consumer_index': meta['index'], 'consumer_name': name,
            'consumer_outer': owner, 'reader_outer': owner + '.' + name,
            'shader': hashlib.sha256(shader).hexdigest(), 'system_index': system_meta['index'],
            'system': system_meta['sha256'], 'record': records[0][0], 'markers': records[0][1],
            'dataset_start': dataset['start'], 'source': source,
            'reader_hash': hashlib.sha256(reader_data).hexdigest(), 'reader_indices': tuple(indices)}
