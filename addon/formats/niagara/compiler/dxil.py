"""Inspect a DXBC container and identify DXIL program metadata.

A DXBC signature identifies the container format; the DXIL or SHDR/SHEX part
identifies the program format. This reads metadata, not shader semantics.
"""


import struct


KINDS = {0: 'pixel', 1: 'vertex', 2: 'geometry', 3: 'hull', 4: 'domain',
         5: 'compute', 6: 'library', 7: 'raygeneration', 8: 'intersection',
         9: 'anyhit', 10: 'closesthit', 11: 'miss', 12: 'callable',
         13: 'mesh', 14: 'amplification', 15: 'node'}


def inspect(data):
    """Find a complete embedded DXBC container and return validated metadata."""
    start = 0
    while True:
        offset = data.find(b'DXBC', start)
        if offset < 0:
            raise ValueError('no complete DXBC container found')
        start = offset + 1
        try:
            return _container(data, offset)
        except (ValueError, struct.error):
            continue


def _container(data, base):
    if len(data) - base < 32:
        raise ValueError('truncated container header')
    version, size, count = struct.unpack_from('<III', data, base + 20)
    if version != 1 or size < 32 or size > len(data) - base or count > (size - 32) // 4:
        raise ValueError('invalid container header')
    positions = struct.unpack_from(f'<{count}I', data, base + 32)
    result = {'container_offset': base, 'container_size': size, 'parts': []}
    occupied = []
    for position in positions:
        if position < 32 + count * 4 or position + 8 > size:
            raise ValueError('invalid part offset')
        tag = data[base + position:base + position + 4]
        length = struct.unpack_from('<I', data, base + position + 4)[0]
        end = position + 8 + length
        if end > size or any(position < hi and lo < end for lo, hi in occupied):
            raise ValueError('invalid part size or overlap')
        occupied.append((position, end))
        part = {'fourcc': tag.decode('ascii', errors='replace'), 'size': length}
        if tag == b'DXIL':
            if length < 24:
                raise ValueError('truncated DXIL program header')
            program, words, magic, dxil_version, bitcode_offset, bitcode_size = struct.unpack_from(
                '<II4sIII', data, base + position + 8)
            # Bitcode offset is relative to the DXIL magic, eight bytes into the program header.
            bitcode = position + 16 + bitcode_offset
            if (magic != b'DXIL' or words * 4 > length or words * 4 < 24 or
                    bitcode < position + 32 or bitcode + bitcode_size > end or
                    data[base + bitcode:base + bitcode + 4] != b'BC\xc0\xde'):
                raise ValueError('invalid DXIL bitcode bounds')
            kind = program >> 16
            part.update(shader_kind=KINDS.get(kind, f'unknown_{kind}'),
                        shader_model=f'{(program >> 4) & 15}.{program & 15}',
                        dxil_version=f'{(dxil_version >> 8) & 255}.{dxil_version & 255}',
                        bitcode_size=bitcode_size)
        result['parts'].append(part)
    return result
