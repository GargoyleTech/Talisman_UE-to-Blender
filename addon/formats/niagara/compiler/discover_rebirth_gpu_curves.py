"""Discover serialized GPU curve records in cooked Niagara script exports.

The caller must authenticate the capture and choose the emitter and expected
suffixes. This decoder checks structure, not asset identity or shader bindings.
"""


import math
import struct


_EMITTER_NAME_TRANSLATION = str.maketrans({'.': '_', ' ': '', '-': 'ASC45'})


def _emitter_symbol(suffix):
    return 'Emitter_' + suffix.translate(_EMITTER_NAME_TRANSLATION)


def discover_named_curves(data, meta, requested, *, system_aliases=None):
    """Recover explicit cooked FNames mapped to (channels, shader symbol).

    This also supports system DI curves serialized on the owning SystemSpawn
    script. A GPU script can carry a separate default for the same DI name.
    Callers must choose the owning capture based on independent binding evidence.
    A system_aliases entry maps a local DI FName to the public FName serialized
    after the type header.
    """
    if not isinstance(requested, dict) or any(
            not isinstance(name, str) or not name
            or not isinstance(spec, tuple) or len(spec) != 2
            or type(spec[0]) is not int or spec[0] not in (1, 2, 3, 4)
            or not isinstance(spec[1], str) or not spec[1]
            for name, spec in requested.items()):
        raise ValueError('expected cooked curve names and shader bindings')
    if system_aliases is None:
        system_aliases = {}
    if (not isinstance(system_aliases, dict) or not system_aliases.keys() <= requested.keys()
            or any(not isinstance(alias, str) or not alias for alias in system_aliases.values())):
        raise ValueError('expected system curve aliases for requested cooked names')
    names = meta['names']
    expected = set(requested)
    result = {}
    found = set()
    pos = 0
    while True:
        marker = data.find(b'0XFV', pos)
        if marker < 0:
            break
        pos = marker + 4
        if marker < 30 or marker + 8 > len(data):
            continue
        # Find either FName + header + marker, or the system binding layout
        # FName + header + public FName + marker.
        for alias_size in (0, 8):
            name_at = marker - 30 - alias_size
            if name_at < 0:
                continue
            index, number = struct.unpack_from('<II', data, name_at)
            if number or index >= len(names):
                continue
            name = names[index]
            if name not in expected or (name in system_aliases) != bool(alias_size):
                continue
            if alias_size:
                public_index, public_number = struct.unpack_from('<II', data, marker - alias_size)
                if public_number or public_index >= len(names) or names[public_index] != system_aliases[name]:
                    raise ValueError('unexpected public name for system curve: ' + name)
            channel_count, key = requested[name]
            type_id = {1: '55 7f 87 80', 2: '65 38 9b cb', 3: 'd1 32 c1 a7', 4: '99 ab 34 a6'}[channel_count]
            header = bytes.fromhex('ff ff ff ff 00 01 31 58 46 56 ' + type_id + ' 01 00 01 00 00 00 00 00')
            if data[name_at + 8:marker - alias_size] != header:
                raise ValueError('unexpected curve record type: ' + name)
            break
        else:
            continue
        if name in found:
            raise ValueError('duplicate curve record: ' + name)
        size = struct.unpack_from('<I', data, marker + 4)[0]
        if size < 68 or marker + size > len(data):
            raise ValueError('invalid curve record length: ' + name)
        candidates = []
        # The type metadata between the marker and LUT has variable length.
        for at in range(marker + 8, min(marker + size, len(data) - 32) + 1):
            count, count2, lo, hi, inv, last, lut_offset, channels = struct.unpack_from('<IIffffII', data, at)
            if (not 1 <= count <= (size - 32) // 4 or count != count2 or
                    count % channel_count or last != float(count // channel_count - 1) or
                    channels != 1 or not all(math.isfinite(x) for x in (lo, hi, inv)) or
                    hi < lo or inv < 0):
                continue
            end = at + 32 + 4 * count
            if end > len(data) or end > marker + size + 32 or size - count * 4 > 128:
                continue
            samples = list(struct.unpack_from(f'<{count}f', data, at + 32))
            if all(math.isfinite(x) for x in samples):
                candidates.append((samples, count, lo, hi, inv))
        if len(candidates) != 1:
            raise ValueError('ambiguous or malformed curve: ' + name)
        samples, count, lo, hi, inv = candidates[0]
        if key in result:
            raise ValueError('curve key collision: ' + key)
        result[key] = {'samples': samples, 'min_time': lo, 'max_time': hi, 'inv_time_range': inv,
                       'num_samples_minus_one': count // channel_count - 1, 'channels': channel_count}
        found.add(name)
    if found != expected:
        raise ValueError('missing curve records: ' + ', '.join(sorted(expected - found)))
    return result


def discover_reflected_emitter_curves(data, meta, emitter, samples):
    """Bind verified shader curve samples to uniquely named cooked emitter DIs."""
    widths = {}
    for sample in samples.values():
        symbol = sample["curve"]
        if not symbol.startswith("Emitter_"):
            continue
        channels = sample["channels"]
        if widths.setdefault(symbol, channels) != channels:
            raise ValueError(f"Inconsistent shader curve width for {symbol}")

    names_by_symbol = {}
    prefix = emitter + "."
    for name in meta["names"]:
        if not name.startswith(prefix):
            continue
        symbol = _emitter_symbol(name[len(prefix):])
        if symbol in widths:
            names_by_symbol.setdefault(symbol, set()).add(name)
    bindings = {}
    for symbol, width in widths.items():
        candidates = names_by_symbol.get(symbol, ())
        if len(candidates) != 1:
            raise ValueError(f"Expected a unique cooked curve name for {symbol}")
        name, = candidates
        bindings[name] = width, symbol
    return discover_named_curves(data, meta, bindings)
