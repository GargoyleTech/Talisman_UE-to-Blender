"""Inspect UE D3D shader buffer names and cooked Niagara external offsets.

Input shader is a complete UE SM5 payload; properties is cooked_properties.py
output for the matching GPU script. Offsets describe uploaded data locations,
not runtime values. Unknown layouts are rejected rather than guessed.
"""
import argparse
import json
from pathlib import Path
import struct

from .dxbc import parse_ue_sm5_payload


def u32(data, pos):
    if pos < 0 or pos + 4 > len(data):
        raise ValueError('truncated u32')
    return struct.unpack_from('<I', data, pos)[0]


def _buffer_names_once(data, extra_prefix):
    _, info = parse_ue_sm5_payload(data, extra_prefix)
    pos, end = info['optional_offset'], len(data) - 4
    found = []
    while pos < end:
        key, size = data[pos:pos+1], u32(data, pos+1)
        pos += 5
        payload = data[pos:pos+size]
        pos += size
        if key != b'u':
            continue
        if found:
            raise ValueError('duplicate uniform buffer name record')
        found.append(payload)
    if not found:
        raise ValueError('uniform buffer name record missing')
    data = found[0]
    count, pos = u32(data, 0), 4
    if count > (len(data)-4)//4:
        raise ValueError('invalid uniform buffer count')
    names = []
    for _ in range(count):
        if pos+4 > len(data):
            raise ValueError('truncated FString')
        size = struct.unpack_from('<i', data, pos)[0]
        pos += 4
        length = abs(size) * (2 if size < 0 else 1)
        if pos + length > len(data):
            raise ValueError('FString exceeds record')
        raw = data[pos:pos+length]
        pos += length
        if not size:
            names.append('')
        elif size > 0 and raw.endswith(b'\0'):
            names.append(raw[:-1].decode('utf-8'))
        elif size < 0 and raw.endswith(b'\0\0'):
            names.append(raw[:-2].decode('utf-16le'))
        else:
            raise ValueError('unterminated FString')
    if pos != len(data):
        raise ValueError('trailing data in uniform buffer record')
    return names, info


def buffer_names(data, extra_prefix=None):
    if extra_prefix is not None:
        return _buffer_names_once(data, extra_prefix)
    last_error = None
    for flag in (True, False):
        try:
            return _buffer_names_once(data, flag)
        except ValueError as err:
            last_error = err
    raise last_error


def tags(items):
    result = {}
    for item in items:
        if item.get('decodeError') or item.get('unconsumedBytes'):
            raise ValueError('incomplete property '+item['name'])
        if item['name'] in result:
            raise ValueError('duplicate property '+item['name'])
        result[item['name']] = item.get('value')
    return result


def inspect(shader, report, extra_prefix=None, metadata=None):
    names, envelope = buffer_names(shader, extra_prefix)
    store = tags(report['script_execution_param_store'])
    parameter_size = store.get('ParameterSize', 0)
    padded_size = store.get('PaddedParameterSize', 0)
    if not isinstance(parameter_size, int) or not isinstance(padded_size, int) or parameter_size < 0 or padded_size < 0:
        raise ValueError('invalid parameter sizes')
    padding = [tags(v) for v in store.get('PaddingInfo', {}).get('values', [])]
    variables = store.get('SortedParameterOffsets', {}).get('values', [])
    result = []
    imports = {entry['packageIndex']: entry.get('path') for entry in (metadata or {}).get('imports', [])}
    for var in variables:
        name, src = var['name'], var['offset']
        definition = tags(var['typeDefinition'])
        underlying = definition.get('UnderlyingType')
        path = imports.get(definition.get('ClassStructOrEnum'))
        if underlying == 1:
            # Class-valued parameter offsets index the data-interface array,
            # not ParameterData; they must never claim uniform bytes.
            path = imports.get(definition.get('ClassStructOrEnum'))
            if not path or '.NiagaraDataInterface' not in path:
                raise ValueError(f'{name}: unrecognized class parameter type {path or definition.get("ClassStructOrEnum")}')
            continue
        if underlying == 3:
            # Niagara execution states are uint32 enums in UE4.  Only accept
            # known scalar enum types; arbitrary enum layouts are not inferred.
            path = imports.get(definition.get('ClassStructOrEnum'))
            if path not in ('/Script/Niagara.ENiagaraExecutionState', '/Script/Niagara.ENiagaraExecutionStateSource'):
                raise ValueError(f'{name}: unsupported enum parameter type {path or definition.get("ClassStructOrEnum")}')
        elif underlying != 2:
            raise ValueError(f'{name}: unsupported parameter type kind {underlying}')
        prev = name.startswith('PREV_')
        buf = ('PREV_' if prev else '') + 'FNiagaraExternalParameters'
        matches = [p for p in padding if p['SrcOffset'] <= src < p['SrcOffset'] + p['SrcSize']]
        if len(matches) != 1:
            raise ValueError(f'{name}: source offset has {len(matches)} matching copy ranges')
        p = matches[0]
        if underlying == 3 and (src % 4 or src + 4 > p['SrcOffset'] + p['SrcSize']):
            raise ValueError(f'{name}: execution state does not fit a 4-byte copy range')
        dest = p['DestOffset'] + src - p['SrcOffset']
        if dest >= padded_size:
            raise ValueError(f'{name}: destination outside padded store')
        vector_lanes = {
            '/Script/CoreUObject.Vector2D': ('x', 'y'),
            '/Script/CoreUObject.Vector': ('x', 'y', 'z'),
            '/Script/CoreUObject.Vector4': ('x', 'y', 'z', 'w'),
            '/Script/CoreUObject.Quat': ('x', 'y', 'z', 'w'),
            '/Script/CoreUObject.LinearColor': ('r', 'g', 'b', 'a'),
        }.get(path, ())
        vector_components = ()
        if vector_lanes:
            byte_len = 4 * len(vector_lanes)
            if (src % 4 or dest % 4 or src + byte_len > p['SrcOffset'] + p['SrcSize']
                    or dest + byte_len > padded_size or not prev and src + byte_len > parameter_size):
                raise ValueError(f'{name}: vector does not fit its cooked copy range')
            vector_components = vector_lanes
        # Current and previous constants are separately bound at a 16-byte boundary.
        # The previous range starts at the destination corresponding to ParameterSize.
        previous = [q['DestOffset'] + parameter_size - q['SrcOffset'] for q in padding
                    if q['SrcOffset'] <= parameter_size < q['SrcOffset'] + q['SrcSize']]
        if prev:
            if len(previous) != 1 or dest < previous[0]:
                raise ValueError(f'{name}: cannot locate previous buffer start')
            dest -= previous[0]
        elif src >= parameter_size:
            raise ValueError(f'{name}: unexpected source offset in previous range')
        slots = [i for i, v in enumerate(names) if v == buf]
        result.append({'name': name, 'source_offset': src, 'padded_offset': p['DestOffset'] + src - p['SrcOffset'],
                       'buffer': buf, 'slots': slots, 'buffer_byte_offset': dest,
                       'scalar_type': {'/Script/Niagara.NiagaraFloat': 'float',
                                       '/Script/Niagara.NiagaraInt32': 'int32',
                                       '/Script/Niagara.NiagaraBool': 'int32',
                                       '/Script/Niagara.ENiagaraExecutionState': 'int32',
                                       '/Script/Niagara.ENiagaraExecutionStateSource': 'int32'}.get(path),
                       'vector_components': vector_components,
                       'register': dest // 16, 'component': 'xyzw'[(dest % 16)//4] if dest % 4 == 0 else None})
    return {'note': 'Offsets are inferred HLSL member layout; actual previous-buffer upload must be verified for the engine fork.',
            'buffer_names': names, 'envelope': envelope, 'parameter_size': parameter_size,
            'padded_parameter_size': padded_size, 'copy_ranges': padding, 'variables': result}


def referenced_system_outputs(shader, output_types, defaults, camera_parameters, emitter_aliases):
    """Match scalar CB reads to typed outputs of the system VM."""
    if not output_types:
        return []
    names, _ = buffer_names(shader['payload'])
    slots = {i for i, name in enumerate(names) if name.endswith('FNiagaraExternalParameters')}
    if not slots:
        return []
    reads = set()
    for inst in shader['program']['instructions']:
        for operand in inst['operands']:
            register = operand.get('register', '').casefold()
            index = operand.get('index') or ''
            if operand.get('role') != 'read' or not register.startswith('cb') or not register[2:].isdigit():
                continue
            slot = int(register[2:])
            if slot not in slots or not index.startswith(f'[{slot}][') or not index.endswith(']'):
                continue
            element = index[len(f'[{slot}]['):-1]
            if element.isdigit():
                reads.update((slot, int(element), lane) for lane in (operand.get('components') or 'xyzw').lower())
    if not reads:
        return []
    fields = inspect(shader['payload'], shader['properties'], metadata=shader['metadata'])['variables']
    selected = set()
    prefixes = ('System.', *(alias + '.' for alias in emitter_aliases))
    for field in fields:
        name = field['name'].removeprefix('PREV_')
        if (not name.startswith(prefixes) or name in defaults
                or name in camera_parameters or field['name'] in camera_parameters
                or len(field['slots']) != 1 or field['component'] is None):
            continue
        components = field['vector_components']
        lane_names = [f'{name}.{component}' for component in components] if components else [name]
        kind = 'float' if components else field['scalar_type']
        if kind is None or any(output_types.get(lane) != kind and lane not in defaults for lane in lane_names):
            continue
        start = field['buffer_byte_offset'] // 4
        slot = field['slots'][0]
        if any((slot, offset // 4, 'xyzw'[offset % 4]) in reads
               for offset in range(start, start + len(lane_names))):
            selected.update(lane for lane in lane_names if lane not in defaults)
    return sorted(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('shader', type=Path)
    parser.add_argument('properties', type=Path)
    parser.add_argument('--no-extra-prefix-u32', action='store_true')
    parser.add_argument('--metadata', type=Path, help='ArchiveProbe export metadata for resolving class types')
    args = parser.parse_args()
    try:
        result = inspect(args.shader.read_bytes(), json.loads(args.properties.read_text(encoding='utf-8-sig')),
                         not args.no_extra_prefix_u32, metadata=json.loads(args.metadata.read_text(encoding='utf-8-sig')) if args.metadata else None)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError, UnicodeError, struct.error) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
