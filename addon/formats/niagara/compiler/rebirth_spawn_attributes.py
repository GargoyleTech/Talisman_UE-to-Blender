"""Recover Rebirth's native per-emitter SpawnAttributes from a frozen system.

The 64-bit FVFXNiagaraEmitterCompiledDataArray in Rebirth puts the emitter
array at +0x30. A 32-byte emitter record starts with a TArray<FName>. The
memory-image trailer's minimal-name patches supply names for its 8-byte slots.
"""


import struct


def spawn_attributes(data, names, lanes, dataset_offsets):
    """Check the frozen array against the compiled dataset and return its order."""
    if len(data) < 16 or data[:8] != b'KHCV' + bytes(4):
        raise ValueError('missing supported VCHK memory-image marker')
    image_size, alignment, padding = struct.unpack_from('<IHH', data, 8)
    base = 16 + padding
    image_end = base + image_size
    system_start, update_start = dataset_offsets
    if (alignment != 8 or padding > 7 or data[16:base] != bytes(padding)
            or image_size < 64 or image_end + 12 > system_start - 4):
        raise ValueError('invalid VCHK memory-image framing')

    def frozen_array(offset, stride, min_target=0):
        if offset < 0 or offset + 16 > image_size:
            raise ValueError('frozen array header exceeds memory image')
        ptr, count, capacity = struct.unpack_from('<qII', data, base + offset)
        target = offset + (ptr >> 1)
        if not count and ptr == capacity == 0:
            return 0, 0
        if (not ptr & 1 or not count or count != capacity or target < min_target
                or target % 4 or target + count * stride > image_size):
            raise ValueError('invalid frozen array pointer, count or extent')
        return target, count

    # The other three arrays describe the system and instance datasets. Cross
    # check counts with the two independently discovered typed variable tables.
    _, system_count = frozen_array(0, 1, 64)
    frozen_array(16, 1, 64)
    _, update_count = frozen_array(32, 1, 64)
    if (system_count != struct.unpack_from('<I', data, system_start - 4)[0]
            or update_count != struct.unpack_from('<I', data, update_start - 4)[0]):
        raise ValueError('frozen dataset counts disagree with typed system datasets')
    emitters, emitter_count = frozen_array(48, 32, 64)
    emitters_end = emitters + 32 * emitter_count
    expected = {row['name'].removesuffix('.SpawnGroup') for row in lanes
                if row['name'].endswith('.SpawnGroup')}
    if not emitter_count:
        raise ValueError('missing frozen emitter records')

    vtables, script_names, minimal_names = struct.unpack_from('<III', data, image_end)
    pos = image_end + 12
    patch_limit = system_start - 4
    if vtables or script_names or not 1 <= minimal_names <= (patch_limit - pos) // 16:
        raise ValueError('unsupported VCHK name-patch table')
    patches = {}
    for _ in range(minimal_names):
        if pos + 12 > patch_limit:
            raise ValueError('truncated VCHK name-patch header')
        index, number, count = struct.unpack_from('<III', data, pos)
        pos += 12
        if (index >= len(names) or number or not 1 <= count <= (patch_limit - pos) // 4):
            raise ValueError('invalid VCHK name-patch record')
        for _ in range(count):
            target, = struct.unpack_from('<I', data, pos)
            pos += 4
            if (target < 64 or target % 4 or target + 8 > image_size or target in patches
                    or data[base + target:base + target + 8] != bytes(8)):
                raise ValueError('invalid VCHK name-patch destination')
            patches[target] = names[index]

    seen = set()
    order = {}
    emitter_slots = []
    for offset in range(emitters, emitters_end, 32):
        target, count = frozen_array(offset, 8, emitters_end)
        if not count:
            emitter_slots.append(None)
            continue
        groups = [patches.get(slot) for slot in range(target, target + count * 8, 8)]
        if (None in groups or len(set(groups)) != count
                or not set(groups) <= expected - seen):
            raise ValueError('frozen SpawnAttributes disagree with typed spawn groups')
        emitter, dot, _ = groups[0].partition('.')
        if not dot or emitter in order or any(not name.startswith(emitter + '.') for name in groups):
            raise ValueError('frozen SpawnAttributes have mixed or duplicate emitter ownership')
        order[emitter] = groups
        emitter_slots.append(emitter)
        seen.update(groups)
    if seen != expected:
        raise ValueError('frozen SpawnAttributes do not cover the typed spawn groups')
    return order, emitter_slots, pos
