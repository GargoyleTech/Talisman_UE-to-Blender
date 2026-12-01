"""Resolve cooked Niagara curve LUTs through frozen shader parameter bindings."""
import hashlib
import re
import struct

from .cooked_properties import value_of
from .curve_binding import recover_curve_bindings
from .curve_data import decode_curve
from .dxbc_program import parse_sm5_program
from .particle_reader_bindings import resolve_particle_readers

_SCALAR = 'Class /Script/Niagara.NiagaraDataInterfaceCurve'


# Subset of UE 4.27 Config/BaseNiagara.ini HLSLKeywordReplacements (matched
# case-insensitively per namespace segment in GetSanitizedSymbolName).
_HLSL_KEYWORDS = {
    'bool': 'BOOL_VAR', 'bool1': 'BOOL1_VAR', 'bool2': 'BOOL2_VAR', 'bool3': 'BOOL3_VAR', 'bool4': 'BOOL4_VAR',
    'buffer': 'BUFFER_VAR', 'class': 'CLASS_VAR', 'const': 'CONST_VAR', 'default': 'DEFAULT_VAR',
    'double': 'DOUBLE_VAR', 'double1': 'DOUBLE1_VAR', 'double2': 'DOUBLE2_VAR', 'double3': 'DOUBLE3_VAR', 'double4': 'DOUBLE4_VAR',
    'dword': 'DWORD_VAR', 'enum': 'ENUM_VAR', 'false': 'FALSE_VAR', 'filter': 'FILTER_VAR', 'flat': 'FLAT_VAR',
    'float': 'FLOAT_VAR', 'float1': 'FLOAT1_VAR', 'float2': 'FLOAT2_VAR', 'float3': 'FLOAT3_VAR', 'float4': 'FLOAT4_VAR',
    'half': 'HALF_VAR', 'half1': 'HALF1_VAR', 'half2': 'HALF2_VAR', 'half3': 'HALF3_VAR', 'half4': 'HALF4_VAR',
    'in': 'IN_VAR', 'inline': 'INLINE_VAR', 'inout': 'INOUT_VAR', 'input': 'INPUT_VAR',
    'int': 'INT_VAR', 'int1': 'INT1_VAR', 'int2': 'INT2_VAR', 'int3': 'INT3_VAR', 'int4': 'INT4_VAR',
    'interface': 'INTERFACE_VAR', 'layout': 'LAYOUT_VAR', 'line': 'LINE_VAR', 'linear': 'LINEAR_VAR',
    'matrix': 'MATRIX_VAR', 'namespace': 'NAMESPACE_VAR', 'null': 'NULL_VAR', 'out': 'OUT_VAR', 'output': 'OUTPUT_VAR',
    'point': 'POINT_VAR', 'precise': 'PRECISE_VAR', 'public': 'PUBLIC_VAR', 'register': 'REGISTER_VAR',
    'return': 'RETURN_VAR', 'sample': 'SAMPLE_VAR', 'sampler': 'SAMPLER_VAR', 'shared': 'SHARED_VAR',
    'short': 'SHORT_VAR', 'smooth': 'SMOOTH_VAR', 'static': 'STATIC_VAR', 'string': 'STRING_VAR',
    'struct': 'STRUCT_VAR', 'switch': 'SWITCH_VAR', 'template': 'TEMPLATE_VAR', 'texture': 'TEXTURE_VAR',
    'this': 'THIS_VAR', 'triangle': 'TRIANGLE_VAR', 'true': 'TRUE_VAR', 'typedef': 'TYPEDEF_VAR',
    'uint': 'UINT_VAR', 'uint1': 'UINT1_VAR', 'uint2': 'UINT2_VAR', 'uint3': 'UINT3_VAR', 'uint4': 'UINT4_VAR',
    'uniform': 'UNIFORM_VAR', 'union': 'UNION_VAR', 'unsigned': 'UNSIGNED_VAR', 'using': 'USING_VAR',
    'vector': 'VECTOR_VAR', 'void': 'VOID_VAR', 'volatile': 'VOLATILE_VAR', 'while': 'WHILE_VAR',
}


def _curve_symbol(name, *, replace_keywords=False):
    # Matches UE 4.27 FHlslNiagaraTranslator::GetSanitizedSymbolName: optional
    # leading-digit prefix and case-insensitive HLSL keyword replacement per
    # dot-separated segment, whitespace removal, ASCII encoding, and collapsing.
    parts = name.split('.')
    out = []
    for part in parts:
        if replace_keywords:
            if part and '0' <= part[0] <= '9':
                part = 'INTEGER_' + part
            part = _HLSL_KEYWORDS.get(part.lower(), part)
        part = re.sub(r'[^A-Za-z0-9_]', lambda m: 'ASC' + str(ord(m[0])),
                      part.replace(' ', '').replace('\t', ''))
        out.append(part)
    return '_'.join(out).replace('__', 'ASC95ASC95')


def resolve_single_curve(shader, lifted, capture_curve):
    """Return {resource: decoded LUT} with strict single-interface provenance.

    ``shader`` is the result of cooked_gpu.read_compute, and ``lifted`` is a
    lifted region from its program containing both adjacent LUT loads. Captures
    are made by zero-based package export index. No inference is made for
    multiple interfaces, even if only one appears in the supplied region.
    """
    resource, props, source, payload = (shader[k] for k in ('resource', 'properties', 'source', 'payload'))
    if (resource['export_sha256'] != props['source_sha256'] or
            resource['resource_hash'] != source['shader_map_hash'] or
            hashlib.sha256(payload).hexdigest() != source['shader_sha256'] or
            source['asset'] != props['package'] or source['export_index'] != props['export_index']):
        raise ValueError('Shader and cooked script provenance mismatch')
    if resource['data_interface_classes'] != [_SCALAR]:
        raise ValueError('Expected only the scalar curve interface class')
    interfaces = props['data_interfaces']
    arrays = [interfaces.get(k) for k in ('vm_info', 'gpu_param_info', 'default_interfaces')]
    if any(not isinstance(a, dict) or a.get('count') != 1 or
           not isinstance(a.get('values'), list) or len(a['values']) != 1 for a in arrays):
        raise ValueError('Expected exactly one cooked interface in every interface array')
    vm, gpu, default = (a['values'][0] for a in arrays)
    if not isinstance(gpu, dict) or gpu.get('className') != 'NiagaraDataInterfaceCurve':
        raise ValueError('Expected a scalar GPU curve parameter')
    name, default_name = value_of(vm, 'Name'), value_of(default, 'Name')
    if not isinstance(name, str) or not isinstance(default_name, str):
        raise ValueError('Missing interface name')
    # The instance name substitutes its emitter name for the compile-time
    # Emitter namespace. Require the rest to match exactly.
    if name.startswith('Emitter.'):
        if '.' not in default_name or default_name.split('.', 1)[1] != name.split('.', 1)[1]:
            raise ValueError('Curve default and compiled interface names differ')
    elif default_name != name:
        raise ValueError('Curve default and compiled interface names differ')
    symbol = gpu.get('symbol')
    expected_symbol = _curve_symbol(name)
    hlsl_symbol = _curve_symbol(name, replace_keywords=True)
    if symbol not in {expected_symbol, hlsl_symbol}:
        raise ValueError('Curve GPU symbol does not match compiled interface')
    functions = gpu.get('functions')
    valid_instances = {'SampleCurve_' + expected_symbol, 'SampleCurve_' + hlsl_symbol}
    if not isinstance(functions, list) or not functions or any(
            f.get('definition') != 'SampleCurve' or
            f.get('instance') not in valid_instances for f in functions):
        raise ValueError('Unsupported GPU curve function')
    ref = value_of(default, 'DataInterface')
    if type(ref) is not int or ref <= 0:
        raise ValueError('Curve default is not a local export')

    # Verify the supplied instruction stream is the one in the hashed payload.
    program = parse_sm5_program(payload)
    if program != shader['program']:
        raise ValueError('Program does not match shader payload')
    bindings = recover_curve_bindings(lifted)
    if len(bindings) != 1:
        raise ValueError('Expected one recognized curve buffer in lifted shader')
    binding = next(iter(bindings))
    if not re.fullmatch(r't\d+', binding):
        raise ValueError('Invalid curve buffer slot')
    inv = program['resource_inventory']
    if not any(i['register'].lower() == binding and i['opcode'].lower().startswith('dcl_resource') for i in inv):
        raise ValueError('Curve buffer slot is not declared in shader')
    for node in lifted['nodes']:
        if node.get('op') == 'resource_load':
            if node.get('binding') != binding or not any(
                    i['register'].lower() == binding and i['line'] == node.get('line') and
                    i['opcode'].lower().startswith('ld') for i in inv):
                raise ValueError('Lifted curve load does not match shader instruction')
    data, metadata = capture_curve(ref - 1)
    if metadata.get('path') != source['asset'] or metadata.get('index') != ref - 1:
        raise ValueError('Curve capture does not match script package and export')
    return {binding: decode_curve(data, metadata)}


def resolve_asset_curve(shader, capture_curve, *, non_curve_buffers=()):
    """Resolve curves used by the supported spawn/existing paths.

    Both paths are lifted from the shader particle ABI. Frozen parameter
    records connect each GPU interface to its actual resource and domain.
    """
    from .compile_shader import (_ALIVE, _slots,
                                _stage_instructions, discover)
    from .dxbc_lanes import lift_instructions

    program = shader['program']
    if program['profile'] != 'cs_5_1':
        raise ValueError('Expected Direct3D shader model 5.1 compute')
    abi = discover(program)
    if abi.get('status') != 'resolved':
        raise ValueError('Particle ABI is unresolved')
    _, _, captures, _ = _slots(shader['layout'], abi['accesses'])
    # Niagara curve LUTs are float buffers. Scene textures and integer buffers
    # can also be read with ld and are not curve addressing expressions.
    declared = {i['register'].lower() for i in program['resource_inventory']
                if i['opcode'].lower() == 'dcl_resource_buffer' and
                i['text'].lower().startswith('(float,float,float,float)') and
                re.fullmatch(r't\d+', i['register'].lower())}
    particle_buffers = abi['branch']['particle_inputs']
    generic = {slot: 'candidate curve resource' for slot in declared - particle_buffers.keys() - set(non_curve_buffers)}
    particle_read_class = 'Class /Script/Niagara.NiagaraDataInterfaceParticleRead'
    if particle_read_class in shader['resource']['data_interface_classes']:
        for reader in resolve_particle_readers(shader):
            if reader['bound']:
                for slot in (reader['float_buffer'], reader['int_buffer']):
                    generic.pop(slot, None)
    matches = []
    for phase in ('spawn', 'existing'):
        steps, survivor, register, _, _ = _stage_instructions(program, abi, phase)
        from .magic_painting_occlusion import is_program, compact
        if is_program(program):
            steps = compact(program, steps)
        lifted = lift_instructions(steps, [], resources=particle_buffers,
                                   generic_resources=generic,
                                   captures={**captures, survivor: {_ALIVE: register}})
        bindings = recover_curve_bindings(lifted)
        if bindings:
            matches.append((bindings, lifted))
    if not matches:
        # Cooked interface metadata can retain curves optimized out of both
        # particle phases. The reachable lifted loads were checked above, so
        # no curve tables are needed when neither phase reads a candidate.
        return {}
    bindings = {}
    for fields, _ in matches:
        for binding, domain in fields.items():
            if binding in bindings and bindings[binding] != domain:
                raise ValueError('Particle phases disagree on curve buffer or domain fields')
            bindings[binding] = domain
    interface_arrays = shader['properties']['data_interfaces']
    single_interface = all(
        isinstance(interface_arrays.get(key), dict) and
        interface_arrays[key].get('count') == 1 and
        isinstance(interface_arrays[key].get('values'), list) and
        len(interface_arrays[key]['values']) == 1
        for key in ('vm_info', 'gpu_param_info', 'default_interfaces'))
    if (len(bindings) == 1 and shader['resource']['data_interface_classes'] == [_SCALAR]
            and single_interface):
        return resolve_single_curve(shader, matches[0][1], capture_curve)

    resource, props, source, payload = (shader[k] for k in ('resource', 'properties', 'source', 'payload'))
    if (resource['export_sha256'] != props['source_sha256'] or
            resource['resource_hash'] != source['shader_map_hash'] or
            hashlib.sha256(payload).hexdigest() != source['shader_sha256'] or
            source['asset'] != props['package'] or source['export_index'] != props['export_index']):
        raise ValueError('Shader and cooked script provenance mismatch')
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
    # Data interfaces can be implemented by game plugins as well as Niagara.
    # The cooked GPU records store only the class name, not its module path.
    class_names = [x.rsplit('.', 1)[-1] for x in classes]
    if len(set(class_names)) != len(class_names):
        raise ValueError('Ambiguous interface class names in shader pointer table')
    if any(x.get('className') not in class_names for x in gpu):
        raise ValueError('GPU interface class absent from shader pointer table')

    def u64(offset):
        if offset < 0 or offset + 8 > len(frozen):
            raise ValueError('Invalid frozen pointer')
        return struct.unpack_from('<Q', frozen, offset)[0]

    def target(offset):
        ptr = u64(offset)
        if not ptr & 1:
            raise ValueError('Invalid frozen relative pointer')
        result = offset + (ptr >> 1)
        if result >= len(frozen):
            raise ValueError('Frozen pointer outside image')
        return result

    # Locate the unique TMemoryImageArray<FNiagaraDataInterfaceParamRef> matching cooked GPU classes.
    candidates = []
    for offset in range(0, len(frozen) - 16, 8):
        if struct.unpack_from('<II', frozen, offset + 8) != (len(gpu), len(gpu)):
            continue
        try:
            arr = target(offset)
            if arr + 16 * len(gpu) > len(frozen):
                continue
            if all(u64(arr + i * 16) == 1 + 2 * class_names.index(info['className'])
                   and (u64(arr + i * 16 + 8) == 0 or
                        target(arr + i * 16 + 8) + 8 <= len(frozen))
                   for i, info in enumerate(gpu)):
                candidates.append(arr)
        except (ValueError, struct.error):
            continue
    if len(candidates) != 1:
        raise ValueError('Cannot uniquely locate frozen interface parameter array')
    arr = candidates[0]
    supported = {'NiagaraDataInterfaceCurve': (1, 'SampleCurve'),
                 'NiagaraDataInterfaceVector2DCurve': (2, 'SampleVector2DCurve'),
                 'NiagaraDataInterfaceVectorCurve': (3, 'SampleVectorCurve'),
                 'NiagaraDataInterfaceColorCurve': (4, 'SampleColorCurve')}
    result = {}
    curve_slots = set()
    for i, info in enumerate(gpu):
        cls = info['className']
        if cls not in supported:
            continue
        channels, function = supported[cls]
        name, default_name = value_of(vm[i], 'Name'), value_of(defaults[i], 'Name')
        if not isinstance(name, str) or not isinstance(default_name, str):
            raise ValueError('Missing interface name')
        if ((name.startswith('Emitter.') and
             ('.' not in default_name or default_name.split('.', 1)[1] != name.split('.', 1)[1])) or
            (not name.startswith('Emitter.') and default_name != name)):
            raise ValueError('Curve default and compiled interface names differ')
        ref = value_of(defaults[i], 'DataInterface')
        if type(ref) is not int or ref <= 0:
            raise ValueError('Curve default is not a local export')
        param = target(arr + i * 16 + 8)
        if param + 36 > len(frozen):
            raise ValueError('Truncated frozen curve parameters')
        if u64(param) != u64(arr + i * 16):
            raise ValueError('Frozen curve class mismatch')
        fields = [struct.unpack_from('<HHH', frozen, param + 8 + j * 6) for j in range(4)]
        slot, count = struct.unpack_from('<HH', frozen, param + 32)
        binding = 't' + str(slot)
        # A zero-sized shader resource parameter is unbound after the
        # compiler removes an unused interface.
        if count == 0:
            continue
        if count != 1 or binding not in declared or binding in curve_slots:
            raise ValueError(f'Invalid or duplicate frozen curve resource {binding}, count {count}')
        curve_slots.add(binding)
        # The compiled interface array can retain a curve that neither
        # particle phase reads, including entries with an empty function list.
        # Validate functions and resolve LUTs only for reachable resources.
        if binding not in bindings:
            continue
        symbol = _curve_symbol(name)
        hlsl_symbol = _curve_symbol(name, replace_keywords=True)
        valid_symbols = {symbol, hlsl_symbol}
        valid_instances = {function + '_' + symbol, function + '_' + hlsl_symbol}
        if info.get('symbol') not in valid_symbols or not info.get('functions') or any(
                f.get('definition') != function or f.get('instance') not in valid_instances
                for f in info['functions']):
            raise ValueError(f'Unsupported curve GPU symbol or function: {name!r}, '
                             f"expected {symbol!r}/{function!r}, got {info.get('symbol')!r}/{info.get('functions')!r}")
        found = bindings[binding]
        if found.get('channels', 1) != channels:
            raise ValueError('Curve channel count disagrees with frozen interface')
        for key, field in zip(('min_time', 'inv_time_range', 'num_samples_minus_one'),
                              (fields[0], fields[2], fields[3])):
            buf, byte, size = field
            expected = f'cb{buf}[0][{byte // 16}].{"xyzw"[(byte % 16) // 4]}'
            if size != 4 or byte % 4 or found[key] != expected:
                raise ValueError('Curve domain disagrees with frozen parameter')
        data, metadata = capture_curve(ref - 1, cls)
        if metadata.get('path') != source['asset'] or metadata.get('index') != ref - 1:
            raise ValueError('Curve capture does not match script package and export')
        result[binding] = decode_curve(data, metadata)
    if set(result) != set(bindings):
        raise ValueError('Not all used curve resources were resolved')
    return result
