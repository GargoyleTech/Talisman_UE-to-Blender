"""Recover frozen Niagara vector-field texture and uniform bindings."""
import hashlib
import re
import struct

from .cooked_properties import value_of
from .dxbc_program import parse_sm5_program
from .vector_field import decode_vector_field, decode_vector_field_interface


def vector_field_package_path(object_path):
    package, separator, object_name = object_path.rpartition('.')
    if not separator or not object_name or any(c in object_name for c in '/\\:'):
        raise ValueError('Expected a vector-field asset object path')
    mounts = {'/Niagara/': 'Engine/Plugins/FX/Niagara/Content/', '/Game/': 'Phoenix/Content/'}
    for mount, prefix in mounts.items():
        if package.startswith(mount):
            suffix = package[len(mount):]
            if any(part in {'', '.', '..'} for part in suffix.split('/')) or any(c in suffix for c in '\\:'):
                break
            return prefix + suffix + '.uasset', object_name
    raise ValueError('Unsupported vector-field content mount or path')


def _vector_field_path_matches(actual_path, object_path):
    """Verify captured VectorFieldStatic path matches UE object_path across any game mount."""
    package, separator, object_name = object_path.rpartition('.')
    if not separator or not object_name or any(c in object_name for c in '/\\:'):
        raise ValueError('Expected a vector-field asset object path')
    low = actual_path.replace('\\', '/').casefold()
    if package.startswith('/Game/'):
        suffix = package[6:]
        return low.endswith('/content/' + suffix.casefold() + '.uasset'), object_name
    if package.startswith('/Niagara/'):
        suffix = package[9:]
        return low.endswith('niagara/content/' + suffix.casefold() + '.uasset'), object_name
    if package.startswith('/Engine/'):
        suffix = package[8:]
        return low.endswith('/' + suffix.casefold() + '.uasset'), object_name
    # CUE4Parse may supply the already-mounted package path rather than a
    # /Game or /Niagara object path (for example Engine/Plugins/.../Field).
    # Require an exact mounted-path match and reject traversal or drive paths.
    if not package.startswith('/') and '\\' not in package and ':' not in package:
        parts = package.split('/')
        if len(parts) >= 2 and all(part not in {'', '.', '..'} for part in parts):
            return low == (package + '.uasset').casefold(), object_name
    expected, _ = vector_field_package_path(object_path)
    return low == expected.casefold(), object_name


def resolve_vector_fields(shader, capture_interface, capture_field):
    """Return texture bindings and uniform lanes with verified cooked provenance.

    capture_interface(index, class_name) captures a local package export;
    capture_field(object_path) captures its referenced VectorFieldStatic export.
    Each returns (bytes, ArchiveProbe metadata). Results are local source data;
    callers decide how to store or transform the RGBA16F bytes.
    """
    resource, props, source, payload = (shader[k] for k in ('resource', 'properties', 'source', 'payload'))
    if (resource['export_sha256'] != props['source_sha256'] or
        resource['resource_hash'] != source['shader_map_hash'] or
        hashlib.sha256(payload).hexdigest() != source['shader_sha256'] or
        source['asset'] != props['package'] or source['export_index'] != props['export_index']):
        raise ValueError('Shader and cooked script provenance mismatch')
    program = shader['program']
    if parse_sm5_program(payload) != program:
        raise ValueError('Program does not match shader payload')
    frozen = shader.get('frozen')
    if (not isinstance(frozen, bytes) or len(frozen) != resource['frozen_bytes'] or
        hashlib.sha256(frozen).hexdigest() != resource['frozen_sha256']):
        raise ValueError('Missing or mismatched frozen shader image')
    interfaces = props['data_interfaces']
    arrays = [interfaces.get(k) for k in ('vm_info', 'gpu_param_info', 'default_interfaces')]
    if any(not isinstance(a, dict) or not isinstance(a.get('values'), list) or
           a.get('count') != len(a['values']) for a in arrays):
        raise ValueError('Invalid cooked interface arrays')
    vm, gpu, defaults = [a['values'] for a in arrays]
    if not vm or len(vm) != len(gpu) or len(vm) != len(defaults):
        raise ValueError('Mismatched cooked interface arrays')
    classes = resource['data_interface_classes']
    class_indices = []
    for info in gpu:
        matches = [i for i, name in enumerate(classes) if name.endswith('.' + info['className'])]
        if len(matches) != 1:
            raise ValueError('Cannot uniquely identify frozen interface class')
        class_indices.append(matches[0])

    def u64(offset):
        if offset < 0 or offset + 8 > len(frozen):
            raise ValueError('Invalid frozen pointer')
        return struct.unpack_from('<Q', frozen, offset)[0]
    def target(offset):
        ptr = u64(offset)
        if not ptr & 1 or offset + (ptr >> 1) >= len(frozen):
            raise ValueError('Invalid frozen relative pointer')
        return offset + (ptr >> 1)
    candidates = []
    for offset in range(0, len(frozen) - 16, 8):
        if struct.unpack_from('<II', frozen, offset + 8) != (len(gpu), len(gpu)):
            continue
        try:
            arr = target(offset)
            if arr + 16 * len(gpu) <= len(frozen) and all(
                u64(arr + i * 16) == 1 + 2 * class_indices[i] and
                (u64(arr + i * 16 + 8) == 0 or target(arr + i * 16 + 8) + 8 <= len(frozen))
                for i, info in enumerate(gpu)):
                candidates.append(arr)
        except (ValueError, struct.error):
            continue
    if len(candidates) != 1:
        raise ValueError('Cannot uniquely locate frozen interface parameter array')
    arr = candidates[0]
    result, uniforms = {}, {}
    for i, info in enumerate(gpu):
        if info['className'] != 'NiagaraDataInterfaceVectorField' or not info.get('functions'):
            continue
        name, default_name = value_of(vm[i], 'Name'), value_of(defaults[i], 'Name')
        if not isinstance(name, str) or not isinstance(default_name, str):
            raise ValueError('Missing vector-field interface name')
        if ((name.startswith('Emitter.') and ('.' not in default_name or
             default_name.split('.', 1)[1] != name.split('.', 1)[1])) or
            (not name.startswith('Emitter.') and default_name != name)):
            raise ValueError('Vector-field interface names differ')
        symbol = re.sub(r'[^A-Za-z0-9_]', '', name.replace('.', '_'))
        if info.get('symbol') != symbol or any(
            f.get('definition') != 'SampleField' or f.get('instance') != 'SampleField_' + symbol
            for f in info['functions']):
            raise ValueError('Unsupported vector-field shader function')
        ref = value_of(defaults[i], 'DataInterface')
        if type(ref) is not int or ref <= 0:
            raise ValueError('Vector-field default is not a local export')
        param = target(arr + i * 16 + 8)
        if param + 40 > len(frozen) or u64(param) != u64(arr + i * 16):
            raise ValueError('Invalid frozen vector-field parameters')
        sampler, sampler_count, texture, texture_count = struct.unpack_from('<4H', frozen, param + 8)
        if sampler_count != 1 or texture_count != 1:
            raise ValueError('Vector-field texture or sampler is unbound')
        texture, sampler = f't{texture}', f's{sampler}'
        inventory = program['resource_inventory']
        if not any(x['register'].lower() == texture and x['opcode'].lower() == 'dcl_resource_texture3d' for x in inventory):
            raise ValueError('Vector-field texture is not a declared 3D resource')
        if not any(x['register'].lower() == sampler and x['opcode'].lower() == 'dcl_sampler' for x in inventory):
            raise ValueError('Vector-field sampler is not declared')
        samples = [inst for inst in program['instructions'] if inst['opcode'].lower() == 'sample_l' and
                   len(inst['operands']) == 5 and inst['operands'][2].get('register', '').lower() == texture and
                   inst['operands'][3].get('register', '').lower() == sampler]
        if not samples or texture in result:
            raise ValueError('Missing or duplicate vector-field shader sampling')
        di_data, di_meta = capture_interface(ref - 1, 'NiagaraDataInterfaceVectorField')
        if di_meta.get('path') != source['asset'] or di_meta.get('index') != ref - 1:
            raise ValueError('Vector-field interface capture mismatch')
        interface = decode_vector_field_interface(di_data, di_meta)
        field_data, field_meta = capture_field(interface['field'])
        matched_path, object_name = _vector_field_path_matches(field_meta.get('path', ''), interface['field'])
        if (not matched_path or
            field_meta.get('classPath') != '/Script/Engine.VectorFieldStatic' or
            field_meta.get('name') != object_name):
            raise ValueError('Vector-field asset capture mismatch')
        field, rgba16f = decode_vector_field(field_data, field_meta)
        values = (list(map(float, interface['tile'])), list(map(float, field['dimensions'])),
                  field['bounds_min'], field['bounds_max'])
        descriptors = {}
        for j, (key, vector) in enumerate(zip(('tiling', 'dimensions', 'min_bounds', 'max_bounds'), values)):
            buf, byte, size = struct.unpack_from('<3H', frozen, param + 16 + 6*j)
            if size == 0:
                if buf or byte:
                    raise ValueError('Invalid unbound vector-field parameter')
                descriptors[key] = []
                continue
            if size != 12 or byte % 4:
                raise ValueError('Unsupported vector-field uniform format')
            lanes = [f'cb{buf}[{buf}][{(byte + k*4)//16}].{"xyzw"[((byte+k*4)%16)//4]}' for k in range(3)]
            for lane, value in zip(lanes, vector):
                if lane in uniforms and uniforms[lane] != value:
                    raise ValueError('Conflicting vector-field uniform')
                uniforms[lane] = value
            descriptors[key] = lanes
        result[texture] = {'sampler': sampler, 'interface': interface, 'field': field,
                           'rgba16f': rgba16f, 'uniform_lanes': descriptors,
                           'sample_lines': [sample['line'] for sample in samples]}
    return result, uniforms
