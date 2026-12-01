"""Read the Rebirth compressed particle VM layout with curve or empty data-interface tables."""


import hashlib
import re
import struct
from .discover_rebirth_gpu_curves import discover_named_curves
from .parameter_types import TYPES as _STORE_TYPES
from .oodle import decompress
from .system_vm import decode_bytecode, opcode_profile


FIXED_PARAMETER_BYTES = 624


_STORE_HEADER = bytes.fromhex('00040307')


_NO_DI_STORE_HEADER = bytes.fromhex('00040305')


_DI_STORE_HEADER = bytes.fromhex('05020103')


_TYPE_HEADER = bytes.fromhex('000131584656')


_CURVE_TYPES = {'557f8780': ('SampleCurve', 1), '65389bcb': ('SampleVector2DCurve', 2),
                'd132c1a7': ('SampleVectorCurve', 3), '99ab34a6': ('SampleColorCurve', 4)}


_END_LIBRARY = 'ee550fcf'


_TRAIL = '2f854a29'


_VECTOR_FIELD = '622982a9'


_CAMERA_QUERY = '2a975351'


_TYPES = {**_STORE_TYPES, 'b2b33c41': ('int32', 4), 'ac5e1105': ('float32x2', 8), '65389bcb': ('data_interface', 0),
          'd132c1a7': ('data_interface', 0), '99ab34a6': ('data_interface', 0), '0c51a7e2': ('float32x4', 16),
          'badab4cd': ('float32x4x4', 64), _END_LIBRARY: ('data_interface', 0), _TRAIL: ('data_interface', 0),
          _VECTOR_FIELD: ('data_interface', 0), _CAMERA_QUERY: ('data_interface', 0)}


_CODE_MARKER = bytes.fromhex('d5b3cad7224630900def41b050211e2e')


def _fname(data, offset, names):
    index, number = struct.unpack_from('<II', data, offset)
    if number or index >= len(names) or not isinstance(names[index], str) or not names[index]:
        raise ValueError('invalid particle VM FName')
    return names[index]


def decode_particle_vm(data, metadata, oodle):
    """Universal structural fallback for cooked Rebirth CPU particle VMs."""
    from .rebirth_system_generic_envelope import _ENCODING_TAGS, _parse_external_functions

    digest = hashlib.sha256(data).hexdigest()
    name = metadata.get('name', '')
    spawn = bool(re.fullmatch(r'SpawnScript(?:_\d+)?', name))
    update = bool(re.fullmatch(r'UpdateScript(?:_\d+)?', name))
    if (not (spawn or update) or metadata.get('classPath') != '/Script/Niagara.NiagaraScript'
            or metadata.get('bytes') != len(data) or metadata.get('sha256') != digest):
        raise ValueError('generic CPU particle VM capture metadata mismatch')
    names = metadata['names']
    marker_pos = data.find(_CODE_MARKER)
    if marker_pos < 0 or marker_pos + 24 > len(data):
        raise ValueError('unrecognized Rebirth particle VM compression envelope')
    usage = data[marker_pos + 16]
    # usage 3 = ordinary spawn, 4 = interpolated spawn, 5 = update
    if (spawn and usage not in (3, 4)) or (update and usage != 5):
        raise ValueError('unexpected Rebirth particle VM usage byte')
    # Scan past usage + short header to the 20-byte compile hash (preceded by 00 03 14 00 00 00)
    hash_marker = bytes.fromhex('000314000000')
    hm_pos = data.find(hash_marker, marker_pos + 17, marker_pos + 32)
    if hm_pos < 0:
        raise ValueError('unrecognized Rebirth particle VM hash marker')
    tag_start = hm_pos + len(hash_marker) + 20
    encoding = None
    extra_prefix = False
    tag_len = 0
    for tag, (enc, has_prefix) in _ENCODING_TAGS.items():
        if data.startswith(tag, tag_start):
            encoding, extra_prefix, tag_len = enc, has_prefix, len(tag)
            break
    if encoding is None:
        raise ValueError('unrecognized Rebirth particle VM compression envelope')
    start = tag_start + tag_len + 4
    if start > len(data):
        raise ValueError('truncated Rebirth particle VM bytecode header')
    packed_size, = struct.unpack_from('<I', data, start - 4)
    end = start + packed_size
    trailer_size = (12 if encoding == 'oodle' else 8) + (4 if extra_prefix else 0)
    literal_start = end + trailer_size
    if not packed_size or literal_start > len(data):
        raise ValueError('invalid Rebirth particle VM body extent')
    if encoding == 'oodle':
        if data[start:start + 2] != b'\x8c\x06':
            raise ValueError('unrecognized Rebirth particle VM compression envelope')
        unpacked, registers = struct.unpack_from('<II', data, end)
        literal_size, = struct.unpack_from('<I', data, literal_start - 4)
        code = decompress(data[start:end], unpacked, oodle)
    else:
        unpacked = packed_size
        registers, literal_size = struct.unpack_from('<II', data, end)
        code = data[start:end]
    literal_end = literal_start + literal_size
    if not 0 < unpacked <= 16 * 1024**2 or registers > 0xFFFF or literal_size % 4 or literal_end > len(data):
        raise ValueError('invalid Rebirth particle VM register or literal extent')
    literals = data[literal_start:literal_end]
    tail = data[literal_end:]

    # Parse execution store before marker_pos
    external = padded = 0
    bank_start = None
    bank = b''
    rows = []
    curve_owners = {}
    store_pos = -1
    for st in (_STORE_HEADER, _NO_DI_STORE_HEADER):
        p = data.find(st, 0, marker_pos)
        if p >= 0:
            store_pos = p
            break
    if store_pos >= 0 and store_pos + 16 <= marker_pos:
        external, padded, count = struct.unpack_from('<III', data, store_pos + 4)
        t_start = store_pos + 16
        t_end = t_start + count * 30
        if 0 <= external <= 32768 and external % 4 == 0 and 1 <= count <= 512 and t_end + 4 <= marker_pos:
            bank_size, = struct.unpack_from('<I', data, t_end)
            bank_start = t_end + 4
            if bank_start + bank_size <= marker_pos:
                bank = data[bank_start:bank_start + bank_size]
                for at in range(t_start, t_end, 30):
                    if data[at + 8:at + 14] != _TYPE_HEADER or data[at + 18:at + 20] != b'\x01\x00':
                        continue
                    vname = _fname(data, at, names)
                    fp = data[at + 14:at + 18].hex()
                    offset, = struct.unpack_from('<I', data, at + 26)
                    if data[at + 20:at + 22] == b'\x01\x00':
                        kind, width = 'data_interface', 0
                        if fp in _CURVE_TYPES:
                            pub = vname.removeprefix('__INTERNAL__.')
                            curve_owners[pub] = _CURVE_TYPES[fp][1]
                    elif fp in _TYPES:
                        kind, width = _TYPES[fp]
                    else:
                        kind, width = 'int32', 4
                    rows.append({'name': vname, 'type': kind, 'type_fingerprint': fp, 'offset': offset,
                                 'offset_kind': 'parameter_data_byte_offset' if width else 'data_interface_index',
                                 'record_offset': at})
    else:
        di_pos = data.find(_DI_STORE_HEADER, 0, marker_pos)
        if di_pos >= 0 and di_pos + 8 <= marker_pos:
            count, = struct.unpack_from('<I', data, di_pos + 4)
            t_start = di_pos + 8
            t_end = t_start + count * 30
            if 1 <= count <= 512 and t_end <= marker_pos:
                for at in range(t_start, t_end, 30):
                    if data[at + 8:at + 14] != _TYPE_HEADER or data[at + 18:at + 22] != b'\x01\x00\x01\x00':
                        continue
                    vname = _fname(data, at, names)
                    fp = data[at + 14:at + 18].hex()
                    offset, = struct.unpack_from('<I', data, at + 26)
                    if fp in _CURVE_TYPES:
                        pub = vname.removeprefix('__INTERNAL__.')
                        curve_owners[pub] = _CURVE_TYPES[fp][1]
                    rows.append({'name': vname, 'type': 'data_interface', 'type_fingerprint': fp, 'offset': offset,
                                 'offset_kind': 'data_interface_index', 'record_offset': at})

    literal_base = FIXED_PARAMETER_BYTES * (2 if usage == 4 else 1) + len(bank)
    store = {'external_size': external, 'padded_size': padded, 'variable_table_offset': store_pos + 16 if store_pos >= 0 else None,
             'parameter_data_offset': bank_start, 'initial_parameter_data_hex': bank.hex(),
             'variables': rows, 'literal_base': literal_base}

    raw_fns = _parse_external_functions(tail, names)
    functions = [{'Name': fn['name'], 'OwnerName': fn['owner'],
                  'InputParamLocations': fn['input_param_locations'], 'NumOutputs': fn['num_outputs']}
                 for fn in raw_fns]
    signatures = [[{'name': k, 'value': v} for k, v in row.items()] for row in functions]
    instructions = decode_bytecode(code, signatures, registers, *opcode_profile())

    curves = {}
    called_owners = {fn['OwnerName'] for fn in functions}
    for pub, ch in curve_owners.items():
        # Match OwnerName in CalledVMExternalFunctions (usually Emitter.<suffix> or <pub>)
        _, _, suffix = pub.partition('.')
        emitter_alias = 'Emitter.' + suffix if suffix else pub
        target_key = emitter_alias if emitter_alias in called_owners else pub
        try:
            found = discover_named_curves(data, metadata, {pub: (ch, target_key)})
            curves.update(found)
        except ValueError:
            continue

    capture = {'export_index': metadata['index'], 'capture_sha256': digest}
    return {**capture, 'bytecode_sha256': hashlib.sha256(code).hexdigest(), 'registers': registers,
            'literal_bytes_hex': literals.hex(), 'external_functions': functions,
            'instructions': instructions, 'curves': curves,
            'collection_references': [], 'local_interface_references': [],
            'compressed_offset': start, 'envelope': 'rebirth_generic_particle_vm',
            'store': {**capture, **store, 'asset': metadata.get('path', '')}}
