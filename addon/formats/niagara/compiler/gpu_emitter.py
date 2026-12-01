"""Qualify directly linked Rebirth GPU sprites without an asset profile."""


from collections import Counter
from .reflected_emitter import (
    lower_reflected_emitter, find_vector_field_suffixes, reflected_system_lanes, vector_field_parameter,
)
from .dxil_ir import parse_text
from .dxil_particle import PERSISTENT_ID_RESOURCES, _binding_resolvers
from .dxil_reflection import parse_reflection
from .rebirth_dxil_bindings import preview_owner_motion_uniforms
from .rebirth_gpu_parameter_bank import bind_inherited_constants, decode_bank
from .rebirth_parent_gpu_script import parent_gpu_script
from .rebirth_renderer_geometry import material_reference, renderer_texture_references, sprite_geometry
from .rebirth_schedule import matrix_output_names
from .vector_field import discover_rebirth_script_vector_field_key


_CURVE_INTERFACES = {
    "/Script/Niagara.NiagaraDataInterfaceCurve",
    "/Script/Niagara.NiagaraDataInterfaceColorCurve",
    "/Script/Niagara.NiagaraDataInterfaceVectorCurve",
    "/Script/Niagara.NiagaraDataInterfaceVector2DCurve",
}


_RESOURCES = {"InputFloat", "InputInt", "RWOutputFloat", "RWOutputInt", "RWInstanceCounts", "StaticInputFloat"}


SCENE_COLLISION_RESOURCES = ("SceneTexturesStruct_SceneDepthTexture", "SceneTexturesStruct_GBufferATexture")


_OWNER_MATRICES = ("SystemLocalToWorld", "SystemWorldToLocal", "SystemLocalToWorldTransposed",
                   "SystemWorldToLocalTransposed", "SystemLocalToWorldNoScale", "SystemWorldToLocalNoScale")


_OWNER_VECTORS = ("Rotation", "Position", "Velocity", "SystemXAxis", "SystemYAxis", "SystemZAxis", "Scale", "LWCTile")


def gpu_emitter_requirements(name, assembly, script, system_outputs, reader=None, *, external_resources=()):
    """Qualify resources and recover fields and inputs consumed by this shader."""
    reflection = parse_reflection(assembly)
    resources = reflection["resources"]
    if len({(r["register_class"], r["register"]) for r in resources}) != len(resources):
        raise ValueError("ambiguous DXIL resource registers")
    names = {r["name"] for r in resources}
    field_suffixes = find_vector_field_suffixes(names)
    if len(field_suffixes) > 1:
        raise ValueError("multiple DXIL vector fields require a separate binding profile")
    field_names = {prefix + suffix for prefix in ("VectorFieldTexture", "VectorFieldSampler") for suffix in field_suffixes}
    if reader is not None:
        field_names.add(reader["resource"])
    field_names.update(external_resources)
    if PERSISTENT_ID_RESOURCES <= names:
        field_names.update(PERSISTENT_ID_RESOURCES)
    if field_names - names:
        raise ValueError("Missing reflected shader resource")
    unsupported = [r["name"] for r in resources
                   if r["type"] != "cbuffer" and r["name"] not in _RESOURCES | field_names]
    if unsupported:
        raise ValueError("no structural bindings for " + ", ".join(unsupported))
    for buffer in reflection["constant_buffers"]:
        if buffer["name"] not in ("FNiagaraOwnerParameters", "PREV_FNiagaraOwnerParameters"):
            continue
        prefix = "PREV_" if buffer["name"].startswith("PREV_") else ""
        prefix += "Engine_Owner_"
        fields = [
            {"name": prefix + name, "type": "float4x4", "offset": index * 64, "matrix_major": "row_major"}
            for index, name in enumerate(_OWNER_MATRICES)
        ] + [
            {"name": prefix + name, "type": "float4", "offset": 384 + index * 16}
            for index, name in enumerate(_OWNER_VECTORS)
        ]
        if (buffer.get("offset"), buffer.get("size"), buffer["fields"]) != (0, 512, fields):
            raise ValueError("unsupported reflected owner parameter layout")
    field_key = None
    if field_suffixes:
        suffix, = field_suffixes
        field_key = discover_rebirth_script_vector_field_key(*script, name + vector_field_parameter(suffix))

    function = parse_text(assembly, reflection["entry"])
    definitions = {inst.result: inst for block in function.blocks for inst in block.instructions if inst.result}
    _, uniform = _binding_resolvers(definitions, reflection)
    used = {uniform(result) for result, inst in definitions.items() if inst.opcode == "extractvalue"}
    outputs, preview_uniforms = {}, {}
    for buffer in reflection["constant_buffers"]:
        buffer_name = buffer["name"]
        for field in buffer["fields"]:
            slot = buffer_name, field["offset"]
            symbol = field["name"].removeprefix("PREV_")
            if buffer_name in ("FNiagaraExternalParameters", "PREV_FNiagaraExternalParameters"):
                float_outputs = (key for key, kind in system_outputs.items() if kind == "float")
                lanes = reflected_system_lanes(symbol, field["type"], float_outputs)
                if any((buffer_name, field["offset"] + index * 4) in used for index in range(len(lanes))):
                    outputs.update(dict.fromkeys(lane for lane in lanes if lane is not None))
            if (buffer_name in ("FNiagaraExternalParameters", "PREV_FNiagaraExternalParameters")
                    and field["name"].removeprefix("PREV_") == "Emitter_Vfx_ComponentWorldMatrix"
                    and field["type"] == "float4x4"):
                lanes = tuple(lane for row in matrix_output_names(name + ".Vfx.Component World Matrix") for lane in row)
                if all(system_outputs.get(lane) == "float" for lane in lanes):
                    for lane in lanes:
                        outputs[lane] = None
                continue
            if slot not in used:
                continue
            if (buffer_name == "FNiagaraSystemParameters" and field["name"] == "Engine_System_TickCount"
                    and field["type"] == "int" and field["offset"] == 20):
                preview_uniforms[(*slot, "i32")] = {"input": "dispatch_tick"}
            if buffer_name in ("FNiagaraExternalParameters", "PREV_FNiagaraExternalParameters"):
                if symbol.startswith("Emitter_") and field["type"] == "float":
                    output = name + "." + symbol.removeprefix("Emitter_")
                    if system_outputs.get(output) == "float":
                        outputs[output] = None
    return field_key, tuple(outputs), preview_uniforms


def verify_particle_layout(name, handle, layout):
    lanes = layout["lanes"]
    counts = layout["counts"]
    counts_actual = Counter(row["scalar"] for row in lanes)
    if (layout["emitter_binding"] != name or layout["dataset_id"] != handle["id"]
            or counts.keys() - {"float", "int"} or counts_actual != Counter(counts)
            or len({row["attribute_lane"].casefold() for row in lanes}) != len(lanes)
            or {(row["scalar"], row["component"]) for row in lanes}
            != {(kind, index) for kind, count in counts.items() for index in range(count)}):
        raise ValueError("unsupported or ambiguous cooked particle dataset")


def _renderer(capture):
    data, meta = capture
    settings = sprite_geometry(data)
    for key, supported in (
        ("SourceMode", {"Particles"}),
        ("Alignment", {"Unaligned", "VelocityAligned", "CustomAlignment"}),
        ("FacingMode", {"FaceCamera", "FaceCameraPlane", "FaceCameraPosition",
                        "CustomFacingVector", "FaceCameraDistanceBlend"}),
    ):
        if key in settings and settings[key] not in supported:
            raise ValueError(f"unsupported sprite {key}: {settings[key]}")
    result = {"asset": meta["path"], "export_index": meta["index"], "source_sha256": meta["sha256"],
              "geometry": settings}
    if dimensions := settings.get("SubImageSize"):
        if not all(value.is_integer() for value in dimensions):
            raise ValueError("sprite atlas dimensions must be integral")
        if dimensions != [1, 1]:
            result["subimage_size"] = [int(value) for value in dimensions]
    return result


def apply_sprite_geometry_binding(binding, cooked, lanes):
    """Apply decoded FacingMode, Alignment, and PivotInUVSpace to a sprite renderer binding."""
    geometry = cooked["geometry"]
    alignment = geometry.get("Alignment")
    if alignment == "VelocityAligned" and "velocity.x" in lanes:
        binding["alignment_velocity"] = "velocity"
    elif alignment == "CustomAlignment" and "spritealignment.x" in lanes:
        binding["alignment_velocity"] = "spritealignment"
    facing = geometry.get("FacingMode")
    if facing == "CustomFacingVector" and "spritefacing.x" in lanes:
        binding["facing"] = "custom"
        binding["facing_vector"] = "spritefacing"
    elif facing == "FaceCameraPlane" and "alignment_velocity" not in binding:
        binding["facing"] = "camera_plane"
    else:
        binding["facing"] = "camera_position"
    pivot = geometry.get("PivotInUVSpace")
    if pivot is not None and pivot != [0.5, 0.5]:
        binding["pivot_uv"] = pivot


def _renderer_material_resources(capture):
    return {"material": material_reference(*capture), "textures": renderer_texture_references(*capture)}


def compile_gpu_emitter(name, assembly, info, entry, script, renderer, schedule, *,
                          label, seed, material, vector_field, moving_owner, reader=None, preview_uniforms=None,
                          additional_bindings=(), parent=None, oodle=None, scene_geometry=None, user_defaults=None,
                          system_curves=None, user_overrides=None):
    """Compile locally owned or structurally verified resident GPU captures."""
    layout = entry["layout"]
    verify_particle_layout(name, entry["handle"], layout)
    allowed_interfaces = _CURVE_INTERFACES
    if vector_field is not None:
        allowed_interfaces = allowed_interfaces | {"/Script/Niagara.NiagaraDataInterfaceVectorField"}
    if reader is not None:
        allowed_interfaces = allowed_interfaces | {"/Script/Niagara.NiagaraDataInterfaceParticleRead"}
    if scene_geometry is not None:
        allowed_interfaces = allowed_interfaces | {"/Script/Niagara.NiagaraDataInterfaceCollisionQuery"}
    unsupported = {row["classPath"] for row in entry["data_interfaces"]} - allowed_interfaces
    if unsupported:
        raise ValueError("unsupported emitter data interfaces: " + ", ".join(sorted(unsupported)))
    cooked = None
    material_error = None
    if renderer is not None:
        cooked = _renderer(renderer)
        try:
            cooked.update(_renderer_material_resources(renderer))
        except ValueError as exc:
            material_error = str(exc)
            material = None
    uniforms = dict(preview_uniforms or {})
    reference = None
    bound_constants = None
    if parent is not None:
        if oodle is None:
            raise ValueError("Resident GPU compilation requires Oodle")
        reference = parent_gpu_script(*script)
        if (parent[1].get("outer", "") + ":" + parent[1].get("name", "") != reference["path"]
                or info.get("export_sha256") != parent[1].get("sha256")):
            raise ValueError(f"{name}: resident GPU parent capture mismatch")
        local, resident = decode_bank(*script, oodle), decode_bank(*parent, oodle)
        inherited = {}
        bound_constants = bind_inherited_constants(inherited, parse_reflection(assembly), local, resident)
        if uniforms.keys() & inherited.keys():
            raise ValueError(f"{name}: inherited constants overlap preview uniforms")
        uniforms.update(inherited)
    external_reads = None
    if scene_geometry is not None:
        from .view_uniforms import scene_view_uniforms
        from .rebirth_dxil_scene_load import scene_load_bindings

        view = scene_view_uniforms(parse_reflection(assembly))
        if uniforms.keys() & view.keys():
            raise ValueError(f"{name}: scene collision view uniforms overlap preview uniforms")
        uniforms.update(view)
        external_reads = scene_load_bindings(assembly)
    emitter = lower_reflected_emitter(
        name, assembly, script, layout, schedule, cooked, label=label, seed=seed, material=material,
        vector_field=vector_field, owner_uniforms=preview_owner_motion_uniforms() if moving_owner else None,
        particle_reader=reader, extra_uniforms=uniforms or None, external_reads=external_reads,
        additional_bindings=additional_bindings, user_defaults=user_defaults, user_overrides=user_overrides,
        extra_curves=system_curves)
    if scene_geometry is not None:
        emitter["scene_view"] = {"geometry": scene_geometry, "stencil": None}
    source = {
        "kind": "resident_dxil_with_cooked_child" if parent is not None else "cooked_dxil",
        "asset": script[1]["path"] if parent is not None else info["asset"],
        "emitter": name, "shader_map_hash": info["shader_map_hash"],
        "shader_sha256": info["container_sha256"],
        "script_export_sha256": script[1]["sha256"] if parent is not None else info["export_sha256"],
        "archive_shader_index": info["archive_record"]["index"], "system_export_sha256": layout["capture_sha256"],
        "dataset_id": layout["dataset_id"], "particle_lanes": layout["counts"],
        "spawn_groups": schedule["output_groups"],
        "preview": {
            "owner": "live translation and velocity; identity rotation and scale" if moving_owner else "stationary identity",
            "renderer": "conventional particle lane names, camera-facing preview, approximate material",
        },
    }
    if parent is not None:
        source["child_script"] = reference
        source["parent_export_sha256"] = parent[1]["sha256"]
        source["bound_reflected_constants"] = bound_constants
        source["preview"]["kernel"] = "resident candidate; runtime selection unverified"
    if scene_geometry is not None:
        source["preview"]["scene_collision"] = "camera raycast depth and normal approximation"
    if cooked is None:
        source["preview"]["renderer"] = ("mesh slot geometry and provisional stock bindings" if additional_bindings else
                                         "simulation only; cooked emitter has no renderer")
    else:
        source["cooked_sprite_renderer"] = cooked
    if preview_uniforms:
        source["preview"]["system_tick"] = "preview emitter dispatch tick approximates system tick"
    if schedule.get("shader_output_bindings"):
        source["system_shader_outputs"] = list(schedule["shader_output_bindings"])
    if vector_field is not None:
        source["preview"]["vector_field_sampler"] = "clamp approximation"
    if material_error is not None:
        source["preview"]["material_unavailable"] = material_error
    return emitter, source, cooked
