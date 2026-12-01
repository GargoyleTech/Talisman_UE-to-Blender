"""Recover verified ParticleRead resource bindings from a frozen SM5 shader.

The offsets correspond to UE4.27's FNiagaraDataInterfaceParametersCS_ParticleRead.
They are accepted only when the frozen interface array, class pointers, typed
buffer declarations, constant fields, and generated-function type table agree.
This describes bindings; it does not lower arbitrary ParticleRead shader code.
"""
import hashlib
import re
import struct

from .cooked_properties import value_of
from .dxbc import disassemble, parse_ue_sm5_payload
from .dxbc_program import parse_program

_TYPES = {'Int': (1, 'int'), 'Float': (2, 'float'), 'Vector 2D': (3, 'vec2'),
          'Vector': (4, 'vec3'), 'Vector 4': (5, 'vec4'), 'Bool': (6, 'bool'),
          'Color': (7, 'color'), 'Quaternion': (8, 'quat'), 'ID': (9, 'id')}


def resolve_particle_readers(shader):
    """Return verified bound reader descriptors, one per cooked GPU interface.

    Unbound interfaces are reported with ``bound: False``. Unsupported GPU
    function definitions or inconsistent frozen bytes fail closed.
    """
    resource, props, source, payload = (shader[k] for k in ('resource', 'properties', 'source', 'payload'))
    if (resource['export_sha256'] != props['source_sha256'] or
            resource['resource_hash'] != source['shader_map_hash'] or
            hashlib.sha256(payload).hexdigest() != source['shader_sha256'] or
            source['asset'] != props['package'] or source['export_index'] != props['export_index']):
        raise ValueError('Shader and cooked script provenance mismatch')
    native, _ = parse_ue_sm5_payload(payload, extra_prefix_u32=True)
    program = shader['program']
    if program.get('profile') != 'cs_5_1' or parse_program(disassemble(native, hex_literals=True)) != program:
        raise ValueError('Program does not match SM5 shader payload')
    frozen = shader.get('frozen')
    if (not isinstance(frozen, bytes) or len(frozen) != resource['frozen_bytes'] or
            hashlib.sha256(frozen).hexdigest() != resource['frozen_sha256']):
        raise ValueError('Missing or mismatched frozen shader image')
    arrays = [props['data_interfaces'].get(k) for k in ('vm_info', 'gpu_param_info', 'default_interfaces')]
    if any(not isinstance(a, dict) or not isinstance(a.get('values'), list) or a.get('count') != len(a['values']) for a in arrays):
        raise ValueError('Invalid cooked interface arrays')
    vm, gpu, defaults = [a['values'] for a in arrays]
    if not gpu or len(vm) != len(gpu) or len(defaults) != len(gpu):
        raise ValueError('Mismatched cooked interface arrays')
    classes = [x.rsplit('.', 1)[-1] for x in resource['data_interface_classes']]
    if len(set(classes)) != len(classes) or any(x.get('className') not in classes for x in gpu):
        raise ValueError('Ambiguous frozen interface classes')

    def u64(off):
        if off < 0 or off + 8 > len(frozen): raise ValueError('Frozen pointer outside image')
        return struct.unpack_from('<Q', frozen, off)[0]

    def target(off):
        # UE4.27 stores the relative displacement in a signed int64.
        ptr = struct.unpack_from('<q', frozen, off)[0]
        if not ptr & 1: raise ValueError('Invalid frozen relative pointer')
        result = off + (ptr >> 1)
        if not 0 <= result < len(frozen): raise ValueError('Frozen pointer outside image')
        return result

    candidates = []
    for off in range(0, len(frozen) - 16, 8):
        if struct.unpack_from('<II', frozen, off + 8) != (len(gpu), len(gpu)): continue
        try:
            arr = target(off)
            if arr + 16 * len(gpu) > len(frozen): continue
            if all(u64(arr + i * 16) == 1 + 2 * classes.index(info['className']) and
                   (u64(arr + i * 16 + 8) == 0 or target(arr + i * 16 + 8) + 8 <= len(frozen))
                   for i, info in enumerate(gpu)):
                candidates.append(arr)
        except (ValueError, struct.error):
            continue
    if len(candidates) != 1: raise ValueError('Cannot uniquely locate frozen interface array')
    array = candidates[0]
    declarations = {}
    for item in program['resource_inventory']:
        if item['opcode'].lower() != 'dcl_resource_buffer': continue
        reg = item['register'].lower()
        if re.fullmatch(r't\d+', reg): declarations[reg] = item['text'].lower().split(' ',1)[0]

    def parameter(off, *, length=None):
        cb, byte, size = struct.unpack_from('<HHH', frozen, off)
        if size == 0: return None
        if (byte % 4 or size % 4 or (length is not None and size != length) or
                not any(x['opcode'].lower() == 'dcl_constantbuffer' and x['register'].lower() == f'cb{cb}'
                        for x in program['resource_inventory'])):
            raise ValueError('Invalid frozen ParticleRead constant field')
        return {'buffer': cb, 'byte_offset': byte, 'byte_size': size,
                'register': f'cb{cb}[{cb}][{byte//16}].{"xyzw"[(byte%16)//4]}'}

    def resource_parameter(off, expected):
        slot, count = struct.unpack_from('<HH', frozen, off)
        if count == 0: return None
        binding = f't{slot}'
        if count != 1 or declarations.get(binding) != f'({expected},{expected},{expected},{expected})':
            raise ValueError('Frozen ParticleRead buffer type does not match declaration')
        return binding

    result = []
    for i, info in enumerate(gpu):
        if info['className'] != 'NiagaraDataInterfaceParticleRead': continue
        name, default_name = value_of(vm[i], 'Name'), value_of(defaults[i], 'Name')
        ref = value_of(defaults[i], 'DataInterface')
        if (not isinstance(name,str) or not isinstance(default_name,str) or not name.startswith('Emitter.') or
                '.' not in default_name or default_name.split('.',1)[1] != name.split('.',1)[1] or
                type(ref) is not int or ref <= 0):
            raise ValueError('Unexpected ParticleRead interface/default binding')
        descriptor = {'name':name, 'symbol':info.get('symbol'), 'default_export_index':ref-1, 'functions':[]}
        ptr = u64(array + i*16 + 8)
        if not ptr:
            descriptor['bound'] = False
            result.append(descriptor)
            continue
        p = target(array + i*16 + 8)
        if p + 120 > len(frozen) or u64(p) != u64(array + i*16):
            raise ValueError('Truncated or mismatched frozen ParticleRead parameters')
        functions = info.get('functions')
        if not isinstance(functions,list): raise ValueError('Invalid ParticleRead function array')
        expected = []
        for f in functions:
            definition = f.get('definition','')
            specs = f.get('specifiers')
            if definition == 'Get Num Particles' and specs == []:
                # UE leaves the attribute name empty and stores Invalid as
                # the type for a generated function without an attribute.
                descriptor['functions'].append({'definition': definition, 'mode': 'count', 'type': 'int'})
                expected.append(0)
                continue
            match = re.fullmatch(r'Get (Int|Float|Vector 2D|Vector|Vector 4|Bool|Color|Quaternion|ID) By (Index|ID)', definition)
            if not match:
                raise ValueError(f'Unsupported ParticleRead function {definition}')
            typ, mode = match.groups()
            if mode != 'Index':
                raise ValueError('ParticleRead ID lookup is not supported by this decoder')
            if (not isinstance(specs, list) or len(specs) != 1 or not isinstance(specs[0], (list, tuple)) or
                    len(specs[0]) != 2 or specs[0][0] != 'Attribute' or not isinstance(specs[0][1], str)):
                raise ValueError('Unexpected ParticleRead attribute specifier')
            descriptor['functions'].append({'definition':definition, 'attribute':specs[0][1],
                                             'mode':mode.lower(), 'type':_TYPES[typ][1]})
            expected.append(_TYPES[typ][0])
        for off, stride in ((88,8),(104,1)):
            count, capacity = struct.unpack_from('<II',frozen,p+off+8)
            if count != len(functions) or capacity != count:
                raise ValueError('Frozen ParticleRead function array length mismatch')
            if count and target(p+off) + count * stride > len(frozen):
                raise ValueError('Frozen ParticleRead function array outside image')
        if functions:
            start = target(p+104)
            if list(frozen[start:start+len(functions)]) != expected:
                raise ValueError('Frozen ParticleRead function types differ from compiled metadata')
        # Half-compressed data and ID lookup have different address paths.
        # Do not present a float/int-only descriptor for either case.
        _, half_count = struct.unpack_from('<HH', frozen, p+42)
        if half_count or parameter(p+52, length=4) is not None or parameter(p+70) is not None:
            raise ValueError('Compressed ParticleRead buffers are not supported')
        descriptor.update(bound=True, instance_count=parameter(p+20,length=4),
                          float_buffer=resource_parameter(p+34,'float'),
                          int_buffer=resource_parameter(p+38,'sint'),
                          float_stride=parameter(p+46,length=4),
                          int_stride=parameter(p+58,length=4),
                          attribute_indices=parameter(p+64))
        if descriptor['attribute_indices'] is not None and descriptor['attribute_indices']['byte_size'] < len(functions)*4:
            raise ValueError('Frozen ParticleRead attribute index array is too small')
        result.append(descriptor)
    return result
