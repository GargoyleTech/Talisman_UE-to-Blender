"""Lower reflected Niagara GPU sprite shaders with cooked curves and bindings."""


import base64
import re
from .compact_program import compact_emitter
from .emitter import build_emitter
from .renderer_fields import _renderer_fields
from .discover_rebirth_gpu_curves import discover_reflected_emitter_curves
from .dxil_curves import find_curve_samples
from .dxil_ir import parse_text
from .dxil_lower import lower_bound_kernel
from .dxil_particle import ParticleABIError
from .dxil_reflection import parse_reflection
from .rebirth_dxil_bindings import (
    bind_identity_owner, bind_vector_field, engine_uniforms,
    reflected_float4x4_uniforms, reflected_schedule_matrix_uniforms,
)
from .rebirth_schedule import matrix_output_names


VECTOR_FIELD_PARAMETERS = {
    '_Emitter_SampleVectorField_VectorField': '.SampleVectorField.VectorField',
    '_Emitter_VectorField': '.VectorField',
}


_SAMPLE_VF_RE = re.compile(r'^_Emitter_(SampleVectorField\d*)_VectorField$')


def vector_field_parameter(suffix):
    """Map a reflected VectorFieldTexture suffix to its cooked emitter parameter suffix."""
    if suffix in VECTOR_FIELD_PARAMETERS:
        return VECTOR_FIELD_PARAMETERS[suffix]
    match = _SAMPLE_VF_RE.fullmatch(suffix)
    if match:
        return f'.{match.group(1)}.VectorField'
    raise ValueError(f'Unsupported reflected vector-field suffix {suffix}')


def find_vector_field_suffixes(resources):
    """Return sorted reflected vector-field suffixes present in resource names."""
    suffixes = []
    for resource in sorted(resources):
        if not resource.startswith('VectorFieldTexture'):
            continue
        suffix = resource.removeprefix('VectorFieldTexture')
        if suffix in VECTOR_FIELD_PARAMETERS or _SAMPLE_VF_RE.fullmatch(suffix):
            suffixes.append(suffix)
    return suffixes


def _user_parameter_symbol(name):
    # HLSL reflection flattens namespaces, removes whitespace and escapes some punctuation.
    return re.sub(r"[^a-z0-9]", "", name.replace("/", "ASC47").casefold())


def _parameters_by_symbol(values, namespace):
    symbols = {}
    prefix = namespace.casefold() + "."
    for key, value in (values or {}).items():
        if key.casefold().startswith(prefix):
            symbols[_user_parameter_symbol(key)] = value
            if key.casefold().startswith(prefix + "_"):
                symbols[_user_parameter_symbol(namespace + "ASC95ASC95" + key[len(prefix) + 1:])] = value
    return symbols


def _user_entries_by_symbol(values):
    symbols = {}
    prefix = "user."
    for key, value in (values or {}).items():
        if key.casefold().startswith(prefix):
            symbols[_user_parameter_symbol(key)] = (key, value)
            if key.casefold().startswith(prefix + "_"):
                symbols[_user_parameter_symbol("UserASC95ASC95" + key[len(prefix) + 1:])] = (key, value)
    return symbols


def _bind_user_default(uniforms, buffer_name, field, symbol, entries, *, live_params=None, baked_uniforms=None):
    key = _user_parameter_symbol(symbol)
    get = entries.get
    field_type = field["type"]
    scalar = "i32" if field_type in {"int", "uint", "bool"} else "float"
    kind = "INT" if scalar == "i32" else "FLOAT"
    values = None
    canonical_names = None
    if field_type in {"float2", "float3", "float4"}:
        width = int(field_type[-1])
        for axes in ("rgba", "xyzw"):
            matched = [get(key + axis) for axis in axes[:width]]
            if all(item is not None and isinstance(item[1], (int, float)) for item in matched):
                canonical_names = [item[0] for item in matched]
                values = [item[1] for item in matched]
                break
            if width == 4 and axes == "xyzw" and matched[-1] is None and all(
                    item is not None and isinstance(item[1], (int, float)) for item in matched[:3]):
                canonical_names = [item[0] for item in matched[:3]] + [None]
                values = [item[1] for item in matched[:3]] + [0.0]
                break
    elif field_type == "float" and (item := get(key)) is not None and isinstance(item[1], (float, int)):
        canonical_names = [item[0]]
        values = [item[1]]
    elif scalar == "i32" and (item := get(key)) is not None and isinstance(item[1], int):
        canonical_names = [item[0]]
        values = [item[1]]
    if values is not None:
        convert = int if scalar == "i32" else float
        for index, (canon, value) in enumerate(zip(canonical_names, values, strict=True)):
            converted = convert(value)
            slot = (buffer_name, field["offset"] + 4 * index, scalar)
            if baked_uniforms is not None:
                baked_uniforms[slot] = converted
            if live_params is not None and canon is not None:
                uniforms[slot] = {"input": "user_param:" + canon}
                live_params.setdefault(canon, {"type": kind, "default": converted})
            else:
                uniforms[slot] = converted
    return values is not None


def reflected_system_lanes(symbol, field_type, outputs):
    """Match reflected System external fields to typed cooked output lanes."""
    if not symbol.startswith(("System_", "SystemASC95")):
        return ()
    names = _parameters_by_symbol({name: name for name in outputs}, "System")
    key = _user_parameter_symbol(symbol)
    if field_type == "float":
        return (name,) if (name := names.get(key)) else ()
    if field_type in ("float2", "float3", "float4"):
        width = int(field_type[-1])
        for axes in ("rgba", "xyzw"):
            lanes = tuple(names.get(key + axis) for axis in axes[:width])
            if all(lanes) or (width == 4 and axes == "xyzw" and all(lanes[:3]) and lanes[3] is None):
                return lanes
    return ()


def lower_reflected_emitter(name, assembly, shader_capture, layout, schedule, cooked_renderer,
                   *, label, seed, material=None, vector_field=None, field_slot='vector_field', particle_reader=None,
                   extra_uniforms=None, preview_id_attribute=None, owner_uniforms=None, extra_curves=None,
                   external_reads=None, additional_bindings=(), user_defaults=None, user_overrides=None):
    if (layout['emitter_binding'] != name or schedule['status'] != 'resolved'
            or schedule['kind'] != 'stateful_spawn'):
        raise ValueError(f'{name}: missing cooked dataset or schedule')

    reflection = parse_reflection(assembly)
    function = parse_text(assembly, reflection['entry'])
    curves = discover_reflected_emitter_curves(
        *shader_capture, name, find_curve_samples(function, reflection))
    if extra_curves is not None:
        if not isinstance(extra_curves, dict) or curves.keys() & extra_curves.keys():
            raise ValueError(f'{name}: extra curves overlap emitter curve bindings')
        curves.update(extra_curves)
    uniforms = engine_uniforms(reflection, seed, seed, emitter_seed=seed)
    owner = {}
    bind_identity_owner(owner)
    if owner_uniforms:
        if owner_uniforms.keys() - owner.keys():
            raise ValueError(f'{name}: live owner inputs do not match the preview ABI')
        owner.update(owner_uniforms)
    uniforms.update(owner)
    if extra_uniforms:
        if uniforms.keys() & extra_uniforms.keys():
            raise ValueError(f'{name}: extra uniforms overlap engine bindings')
        uniforms.update(extra_uniforms)
    user_by_symbol = _user_entries_by_symbol(user_defaults)
    override_by_symbol = _user_entries_by_symbol(user_overrides)
    live_user_params = {}
    baked_user_uniforms = {}
    system_outputs = schedule.get('shader_output_bindings', {})
    uses_camera = False
    for buffer in reflection['constant_buffers']:
        buffer_name = buffer['name']
        if buffer_name not in ('FNiagaraExternalParameters', 'PREV_FNiagaraExternalParameters'):
            continue
        phase = 'previous' if buffer_name.startswith('PREV_') else 'current'
        for field in buffer['fields']:
            symbol = field['name'].removeprefix('PREV_')
            if symbol == 'NPC_FX_R_PC_Resident_GameCameraLocation' and field['type'] == 'float4':
                for index, axis in enumerate('xyz'):
                    uniforms[(buffer_name, field['offset'] + index * 4, 'float')] = {'input': 'camera_position_' + axis}
                uses_camera = True
                continue
            if lanes := reflected_system_lanes(symbol, field["type"], system_outputs):
                for index, output in enumerate(lanes):
                    uniforms[(buffer_name, field["offset"] + index * 4, "float")] = (
                        system_outputs[output][phase] if output is not None else 0.0)
                continue
            if symbol.startswith(("User_", "UserASC95")):
                slot = buffer_name, field["offset"]
                if override_by_symbol and _bind_user_default(
                        uniforms, buffer_name, field, symbol, override_by_symbol,
                        live_params=live_user_params, baked_uniforms=baked_user_uniforms):
                    continue
                if (*slot, "float") not in uniforms and (*slot, "i32") not in uniforms:
                    _bind_user_default(
                        uniforms, buffer_name, field, symbol, user_by_symbol,
                        live_params=live_user_params, baked_uniforms=baked_user_uniforms)
                continue
            if not symbol.startswith('Emitter_'):
                continue
            output = name + '.' + symbol.removeprefix('Emitter_')
            if output in system_outputs:
                if field['type'] != 'float':
                    raise ValueError(f'{name}: unexpected system output type for {output}')
                uniforms[(buffer_name, field['offset'], 'float')] = system_outputs[output][phase]
            elif (symbol == 'Emitter_SpawnRate' and field['type'] == 'float'
                  and (buffer_name, field['offset'], 'float') not in uniforms):
                uniforms[(buffer_name, field['offset'], 'float')] = 0.0
            elif (symbol == 'Emitter_Vfx_ComponentWorldMatrix' and field['type'] == 'float4x4'
                  and (buffer_name, field['offset'], 'float') not in uniforms):
                prefix = name + '.Vfx.Component World Matrix'
                lanes_needed = tuple(lane for row in matrix_output_names(prefix) for lane in row)
                if all(lane in system_outputs for lane in lanes_needed):
                    if not buffer_name.startswith('PREV_'):
                        uniforms.update(reflected_schedule_matrix_uniforms(reflection, schedule, symbol, prefix))
                else:
                    identity = tuple(tuple(float(r == c) for c in range(4)) for r in range(4))
                    uniforms.update(reflected_float4x4_uniforms(reflection, buffer_name, field['name'], identity))

    field_bindings = None
    resources = {entry['name'] for entry in reflection['resources']}
    suffixes = find_vector_field_suffixes(resources)
    if len(suffixes) != int(vector_field is not None):
        raise ValueError(f'{name}: cooked vector field and shader reflection disagree')
    if suffixes:
        suffix, = suffixes
        sampler = 'VectorFieldSampler' + suffix
        if sampler not in resources:
            raise ValueError(f'{name}: missing reflected vector field sampler')
        field, payload = vector_field
        bind_vector_field(uniforms, reflection, field, suffix=suffix)
        field_bindings = {'VectorFieldTexture' + suffix: {
            'sampler': sampler, 'field': field_slot, 'tile': [False] * 3}}

    if particle_reader is not None:
        count_field, = [field for buffer in reflection['constant_buffers'] if buffer['name'] == '$Globals'
                        for field in buffer['fields']
                        if field['name'] == 'InstanceCountOffset_' + particle_reader['suffix']
                        and field['type'] == 'uint']
        # Use the live source branch with its count supplied by Blender.
        uniforms[('$Globals', count_field['offset'], 'i32')] = 0

    slots = {(row['scalar'], row['component']): 'Niagara.' + row['attribute_lane']
             for row in layout['lanes']}
    attrs = {attribute: 'FLOAT' if scalar == 'float' else 'INT'
             for (scalar, _), attribute in slots.items()}
    attrs['niagara__alive'] = 'BOOLEAN'
    baked_user_params = ()
    try:
        program = lower_bound_kernel(function, reflection, slots, uniforms, curves,
                                     vector_fields=field_bindings, particle_reader=particle_reader,
                                     external_reads=external_reads)
    except ParticleABIError:
        if not baked_user_uniforms:
            raise
        fallback_uniforms = {**uniforms, **baked_user_uniforms}
        program = lower_bound_kernel(function, reflection, slots, fallback_uniforms, curves,
                                     vector_fields=field_bindings, particle_reader=particle_reader,
                                     external_reads=external_reads)
        baked_user_params = tuple(sorted(live_user_params))
        live_user_params = {}
    if preview_id_attribute is not None:
        if preview_id_attribute not in program['spawn'] or preview_id_attribute not in program['existing']:
            raise ValueError(f'{name}: missing persistent ID lane')
        program['spawn'][preview_id_attribute] = {'op': 'int_add', 'args': [
            {'input': 'total_spawned'}, {'input': 'spawn_index'}]}
    lanes = {value.removeprefix('Niagara.').lower(): value for value in slots.values()}
    if 'color.x' in lanes:
        lanes.update({f'color.{c}': lanes[f'color.{axis}'] for c, axis in zip('rgba', 'xyzw', strict=True)})
    if cooked_renderer is None:
        bindings = additional_bindings or [{'kind': 'none', 'position': 'position'}]
    else:
        params = 'fx_gen_sprite_0_setparticlematerialparameter.independentparameter'
        binding = {'kind': 'sprite', 'size': 'spritesize', 'uv_scale': 'uvscale',
                   'facing': 'camera_position',
                   'material_parameters': {str(slot): params + str(slot) for slot in range(6)
                                           if params + str(slot) + '.x' in lanes}}
        if 'position.x' in lanes:
            binding['position'] = 'position'
        else:
            binding['default_position'] = [0.0, 0.0, 0.0]
        for option, attribute in (('rotation', 'spriterotation'), ('camera_offset', 'cameraoffset')):
            if attribute in lanes:
                binding[option] = attribute
        if 'subimage_size' in cooked_renderer and 'subimageindex' in lanes:
            binding.update(subimage='subimageindex', subimage_size=cooked_renderer['subimage_size'])
        if 'color.x' in lanes:
            binding['color'] = 'color'
        from .gpu_emitter import apply_sprite_geometry_binding
        apply_sprite_geometry_binding(binding, cooked_renderer, lanes)
        if material:
            binding['material'] = material
        bindings = [binding, *additional_bindings]
    renderers, extra, derived = _renderer_fields(bindings, lanes, sprite_rotation_degrees=True)
    attrs.update(extra)
    emitter = build_emitter(label + ' ' + name, attrs, program, renderers, derived, schedule)
    if field_bindings is not None:
        emitter['vector_fields'] = {field_slot: {
            'dimensions': field['dimensions'], 'tile': [False] * 3,
            'values': base64.b64encode(payload).decode('ascii'), 'payload_sha256': field['payload_sha256'],
        }}
    if owner_uniforms:
        emitter['owner_motion'] = True
    if uses_camera:
        emitter['camera_view'] = True
    if particle_reader is not None:
        emitter['reads_particles_from'] = [particle_reader['source']]
    compacted = compact_emitter(emitter)
    if live_user_params:
        from ..runtime.user_parameters import referenced_inputs
        used = referenced_inputs(compacted)
        active = {k: v for k, v in live_user_params.items() if k in used}
        if active:
            compacted['user_parameters'] = active
    if baked_user_params:
        compacted['_baked_user_params'] = list(baked_user_params)
    return compacted
