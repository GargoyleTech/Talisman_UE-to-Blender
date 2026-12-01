"""Bind generic cooked Niagara uniforms, schedules, and renderers for Talisman."""

import hashlib
import math

from .cooked_gpu import bind_dispatch
from .uniform_bindings import buffer_names, inspect as inspect_uniforms


_MATERIAL_BINDING_LANES = {
    "/Script/Niagara.NiagaraFloat": ("",),
    "/Script/CoreUObject.Vector2D": ("x", "y"),
    "/Script/CoreUObject.Vector2f": ("x", "y"),
    "/Script/CoreUObject.Vector": ("x", "y", "z"),
    "/Script/CoreUObject.Vector3f": ("x", "y", "z"),
    "/Script/Niagara.NiagaraPosition": ("x", "y", "z"),
    "/Script/CoreUObject.Vector4": ("x", "y", "z", "w"),
    "/Script/CoreUObject.Vector4f": ("x", "y", "z", "w"),
    "/Script/CoreUObject.LinearColor": ("r", "g", "b", "a"),
}


def bind_gpu_uniforms(
    shader,
    defaults,
    *,
    owner_motion=False,
    instance_seed=None,
    random_seed=None,
    camera_parameters=None,
    shader_outputs=None,
):
    names, _ = buffer_names(shader["payload"])
    fields = {}
    if any(name.endswith("FNiagaraExternalParameters") for name in names):
        info = inspect_uniforms(
            shader["payload"], shader["properties"], metadata=shader.get("metadata")
        )
        for field in info["variables"]:
            name = field["name"]
            constant = name.removeprefix("PREV_")
            if not field["slots"]:
                continue
            if constant in (shader_outputs or {}):
                fields[name] = shader_outputs[constant][
                    "previous" if name.startswith("PREV_") else "current"
                ]
            elif constant in defaults:
                fields[name] = defaults[constant]
            elif camera_parameters and name in camera_parameters:
                fields[name] = camera_parameters[name]
            elif constant == "NPC.NPC_EnvironmentalGlobals.CameraPosition":
                fields[name] = [{"input": f"camera_position_{axis}"} for axis in "xyz"]
            elif field["vector_components"]:
                lanes = [
                    f"{constant}.{component}" for component in field["vector_components"]
                ]
                timing = "previous" if name.startswith("PREV_") else "current"
                if all(
                    lane in (shader_outputs or {}) or lane in defaults for lane in lanes
                ):
                    fields[name] = [
                        shader_outputs[lane][timing]
                        if lane in (shader_outputs or {})
                        else defaults[lane]
                        for lane in lanes
                    ]
    bindings = bind_dispatch(
        shader,
        fields,
        owner_motion=owner_motion,
        instance_seed=instance_seed,
        random_seed=random_seed,
    )
    global_slot = (
        names.index("FNiagaraGlobalParameters")
        if "FNiagaraGlobalParameters" in names
        else None
    )
    return bindings, global_slot


def _dataset_binding(decoded, key, *, dataset=None):
    binding = decoded["bindings"][key]
    if binding["exists_on_source"] is False:
        return None
    name = binding["attribute"]
    if not name.startswith(("Particles.", "Initial.")):
        if (
            dataset is not None
            and key in {"Position", "SpriteFacing", "SpriteAlignment"}
            and binding.get("serialized_variables", {}).get("DataSetVariable") == name
            and all(f"{name}.{axis}" in dataset for axis in "xyz")
        ):
            return name
        raise ValueError(f"{key} uses an unsupported namespace: {name}")
    return name.removeprefix("Particles.")


def _has_attribute(names, name):
    return name and (name in names or name + ".x" in names)


def asset_ref(reference):
    return reference.get("path") if isinstance(reference, dict) else None


def resource_name(resources, bundled, group, asset):
    name = resources.get(group, {}).get(asset)
    if bundled is not None:
        if name is None:
            stem = asset.rsplit("/", 1)[-1].split(".", 1)[0]
            short = stem.encode("utf-8")[:48].decode("utf-8", errors="ignore")
            name = short + "." + hashlib.sha256(asset.encode()).hexdigest()[:8]
        bindings = bundled[group]
        if any(path != asset and other == name for path, other in bindings.items()):
            raise ValueError(f"Multiple UE resources map to the Blender name {name!r}")
        bindings[asset] = name
    return name


def _material_parameter_outputs(decoded, emitter_aliases):
    outputs = {}
    for binding in decoded["material_bindings"]:
        source, resolved = binding["variable"], binding["resolved_variable"]
        parameter = binding["parameter"]
        if source["name"] == "None" and resolved["name"] == "None":
            continue
        lanes = _MATERIAL_BINDING_LANES.get(source["type"])
        if (
            lanes is None
            or source["type"] != resolved["type"]
            or binding["child_variable"]["name"] != "None"
            or parameter in outputs
        ):
            raise ValueError(
                f"Unsupported {decoded['kind']} material binding {parameter}"
            )
        src_name, res_name = source["name"], resolved["name"]
        if src_name.startswith("Emitter."):
            suffix = src_name.removeprefix("Emitter.")
            if res_name not in {f"{alias}.{suffix}" for alias in emitter_aliases}:
                raise ValueError(
                    f"Unsupported {decoded['kind']} material binding {parameter}"
                )
        elif src_name.startswith(("System.", "User.", "NPC.")):
            if res_name != src_name:
                raise ValueError(
                    f"Unsupported {decoded['kind']} material binding {parameter}"
                )
        else:
            raise ValueError(
                f"Unsupported {decoded['kind']} material binding {parameter}"
            )
        outputs[parameter] = [
            f"{res_name}.{lane}" if lane else res_name for lane in lanes
        ]
    return outputs


def _resolve_material_uniforms(material_outputs, shader_outputs, defaults, kind):
    inputs = {}
    for parameter, keys in material_outputs.items():
        values = []
        base = keys[0].rsplit(".", 1)[0] if len(keys) > 1 else keys[0]
        base_default = (defaults or {}).get(base)
        for index, key in enumerate(keys):
            if key in (shader_outputs or {}):
                values.append(shader_outputs[key]["current"])
            elif key in (defaults or {}):
                val = defaults[key]
                if type(val) not in (int, float) or not math.isfinite(val):
                    raise ValueError(
                        f"Invalid default for {kind} material parameter {parameter}"
                    )
                values.append(float(val))
            elif (
                len(keys) > 1
                and isinstance(base_default, (list, tuple))
                and index < len(base_default)
                and type(base_default[index]) in (int, float)
                and math.isfinite(base_default[index])
            ):
                values.append(float(base_default[index]))
            else:
                raise ValueError(
                    f"Missing cooked VM output for {kind} material parameter {parameter}"
                )
        inputs["niagara_material_" + parameter] = values
    return inputs


def _renderer(
    decoded,
    names,
    resources,
    bundled=None,
    *,
    shader_outputs=None,
    defaults=None,
    emitter_aliases=(),
):
    kind = decoded["kind"]
    material_outputs = (
        _material_parameter_outputs(decoded, emitter_aliases)
        if kind in {"sprite", "mesh"}
        else {}
    )
    unsupported = [
        item
        for item in decoded["unsupported"]
        if not (material_outputs and item == "material parameter bindings")
    ]
    if unsupported:
        raise ValueError(
            "Renderer properties require further decoding: " + ", ".join(unsupported)
        )
    original = {}
    omissions = []
    settings = decoded["settings"]
    result = {"kind": kind}
    source = _dataset_binding(decoded, "Position", dataset=names)
    if not _has_attribute(names, source):
        pos_binding = decoded["bindings"]["Position"]
        if (
            pos_binding.get("source") == "stock_default"
            and pos_binding.get("attribute") == "Particles.Position"
            and pos_binding.get("exists_on_source") is not True
        ):
            result["default_position"] = [0.0, 0.0, 0.0]
        else:
            raise ValueError(
                "The renderer position binding is absent from the cooked dataset"
            )
    else:
        result["position"] = source
    if "RendererVisibilityTag" in decoded["bindings"]:
        tag = _dataset_binding(decoded, "RendererVisibilityTag")
        if tag in names:
            result["visibility"] = {
                "attribute": tag,
                "value": settings["RendererVisibility"],
            }
    if settings["SortMode"].split("::")[-1] != "None":
        omissions.append("Unreal renderer depth sorting")
    if settings["SortOrderHint"]:
        original["sort_order_hint"] = settings["SortOrderHint"]
        omissions.append("Unreal renderer sort order hint")
    material_parameters = {}
    for slot, key in enumerate(
        ("DynamicMaterial", "DynamicMaterial1", "DynamicMaterial2", "DynamicMaterial3")
    ):
        binding = _dataset_binding(decoded, key)
        if _has_attribute(names, binding):
            material_parameters[slot] = binding
    if material_parameters:
        result["material_parameters"] = material_parameters

    if kind == "sprite":
        color = decoded["bindings"]["Color"]
        if color["source"] == "serialized" and color["exists_on_source"] is not False:
            if color["attribute"].startswith(("Particles.", "Initial.")):
                color_name = _dataset_binding(decoded, "Color")
            else:
                color_name = color["attribute"]
            if color_name != "Color":
                if all(f"{color_name}.{axis}" in names for axis in "rgba"):
                    result["color"] = color_name
                    original["color_binding"] = color_name
                else:
                    omissions.append(
                        f"Sprite color binding {color_name} has no complete cooked RGBA lanes"
                    )
        alignment = settings["Alignment"].split("::")[-1]
        if alignment not in {"Unaligned", "VelocityAligned", "CustomAlignment"}:
            raise ValueError(f"Unsupported sprite alignment {alignment}")
        facing = settings["FacingMode"].split("::")[-1]
        face_modes = {
            "FaceCamera": "camera_plane",
            "FaceCameraPlane": "camera_plane",
            "FaceCameraPosition": "camera_position",
            "CustomFacingVector": "custom",
        }
        if facing not in face_modes:
            raise ValueError(f"Unsupported sprite facing mode {facing}")
        result.update(facing=face_modes[facing], pivot_uv=settings["PivotInUVSpace"])
        if facing == "CustomFacingVector":
            direction = _dataset_binding(decoded, "SpriteFacing", dataset=names)
            if not direction or not all(
                f"{direction}.{axis}" in names for axis in "xyz"
            ):
                raise ValueError("The custom-facing sprite has no cooked facing vector")
            result["facing_vector"] = direction
        source = _dataset_binding(decoded, "SpriteSize")
        if not _has_attribute(names, source):
            size_binding = decoded["bindings"]["SpriteSize"]
            if (
                size_binding.get("source") == "stock_default"
                and size_binding.get("attribute") == "Particles.SpriteSize"
                and size_binding.get("exists_on_source") is not True
            ):
                result["default_sprite_size_cm"] = [50.0, 50.0]
                omissions.append("Sprite size uses Unreal's stock 50 cm fallback")
            else:
                raise ValueError(
                    "The sprite size binding is absent from the cooked dataset"
                )
        else:
            result.update(size=source, signed_size_flip_xy=True)
        if alignment == "VelocityAligned":
            velocity = _dataset_binding(decoded, "Velocity")
            if not _has_attribute(names, velocity):
                raise ValueError(
                    "The velocity-aligned sprite has no cooked velocity binding"
                )
            if facing != "CustomFacingVector":
                result["facing"] = "camera_position"
            else:
                result["facing_velocity_fallback"] = True
            result["alignment_velocity"] = velocity
        else:
            if alignment == "CustomAlignment":
                direction = _dataset_binding(decoded, "SpriteAlignment", dataset=names)
                if not direction or not all(
                    f"{direction}.{axis}" in names for axis in "xyz"
                ):
                    raise ValueError(
                        "The custom-aligned sprite has no cooked alignment binding"
                    )
                if facing != "CustomFacingVector":
                    result["facing"] = "camera_position"
                result["alignment_velocity"] = direction
            rotation = _dataset_binding(decoded, "SpriteRotation")
            if _has_attribute(names, rotation):
                result["rotation"] = rotation
        atlas = settings["SubImageSize"]
        if atlas != [1.0, 1.0] or settings["bSubImageBlend"]:
            source = _dataset_binding(decoded, "SubImageIndex")
            if not _has_attribute(names, source):
                binding = decoded["bindings"]["SubImageIndex"]
                if (
                    binding.get("source") != "stock_default"
                    or binding.get("attribute") != "Particles.SubImageIndex"
                    or binding.get("particle_value") is False
                    or "binding_source_mode" in binding
                    or binding.get("exists_on_source") is True
                ):
                    raise ValueError(
                        "Sprite atlas index is absent from the cooked dataset"
                    )
                source = None
            if (
                not isinstance(atlas, list)
                or len(atlas) != 2
                or any(
                    type(dim) not in {int, float}
                    or not 1 <= dim <= 4096
                    or dim != int(dim)
                    for dim in atlas
                )
            ):
                raise ValueError("Unsupported sprite atlas dimensions")
            result.update(
                subimage_size=[int(dim) for dim in atlas],
                subimage_blend=settings["bSubImageBlend"],
            )
            if source is None:
                result["subimage_default"] = 0.0
            else:
                result["subimage"] = source
            if settings["bSubImageBlend"]:
                omissions.append(
                    "Sprite atlas cross-fade requires a material using the second UV and blend attributes"
                )
        offset = _dataset_binding(decoded, "CameraOffset")
        if _has_attribute(names, offset):
            result["camera_offset"] = offset
        uv_scale = _dataset_binding(decoded, "UVScale")
        if _has_attribute(names, uv_scale):
            result["uv_scale"] = uv_scale
        if _has_attribute(names, _dataset_binding(decoded, "PivotOffset")):
            omissions.append("Sprite PivotOffset rendering")
        material = asset_ref(decoded["references"].get("Material"))
        if material_outputs:
            result["material_uniforms"] = _resolve_material_uniforms(
                material_outputs, shader_outputs, defaults, "sprite"
            )
            result["realize_instances"] = True
            original["material_parameter_bindings"] = decoded["material_bindings"]
            omissions.append(
                "Sprite material parameters are exposed as named attributes for preview materials"
            )
        if material:
            original["material"] = material
            name = resource_name(resources, bundled, "materials", material)
            if name:
                result["material"] = name
            else:
                omissions.append(f"Unreal material {material}")
    else:
        if material_outputs:
            result["material_uniforms"] = _resolve_material_uniforms(
                material_outputs, shader_outputs, defaults, "mesh"
            )
            original["material_parameter_bindings"] = decoded["material_bindings"]
            omissions.append(
                "Mesh material parameters are exposed as named attributes for preview materials"
            )
        facing = settings["FacingMode"].split("::")[-1]
        if facing not in {"Default", "Velocity", "CameraPosition", "CameraPlane"}:
            raise ValueError("Unsupported mesh facing mode")
        if facing == "Velocity":
            velocity = _dataset_binding(decoded, "Velocity")
            if not _has_attribute(names, velocity):
                raise ValueError(
                    "The velocity-facing mesh has no cooked velocity binding"
                )
            result.update(facing="velocity", alignment_velocity=velocity)
        elif facing == "CameraPosition":
            result["facing"] = "camera_position"
        elif facing == "CameraPlane":
            result["facing"] = "camera_plane"
        if settings.get("bLockedAxisEnable") and facing != "Default":
            axis = settings.get("LockedAxis", [0.0, 0.0, 1.0])
            if (
                not isinstance(axis, list)
                or len(axis) != 3
                or any(
                    type(v) not in (int, float) or not math.isfinite(v) for v in axis
                )
            ):
                raise ValueError("Invalid mesh locked axis")
            bx, by, bz = float(axis[0]), -float(axis[1]), float(axis[2])
            length = math.sqrt(bx * bx + by * by + bz * bz)
            if length == 0.0:
                bx, by, bz = 0.0, 0.0, 1.0
            else:
                bx, by, bz = bx / length, by / length, bz / length
            space = settings.get(
                "LockedAxisSpace", "ENiagaraMeshLockedAxisSpace::Simulation"
            ).split("::")[-1]
            if space not in {"Simulation", "World", "Local"}:
                raise ValueError(f"Unsupported mesh locked axis space {space}")
            result["locked_axis"] = [bx, by, bz]
            result["locked_axis_space"] = space.lower()
            original["locked_axis_ue"] = axis
            original["locked_axis_space"] = space
        if settings["bOverrideMaterials"]:
            overrides = decoded["references"].get("OverrideMaterials", [])
            mapped = {}
            for slot, override in enumerate(overrides):
                if set(override) - {"ExplicitMat", "UserParamBinding"}:
                    raise ValueError("Unsupported mesh material override fields")
                binding = override.get("UserParamBinding", [])
                if not isinstance(binding, list) or any(
                    field.get("name") != "Parameter"
                    or not isinstance(field.get("value"), dict)
                    or field["value"].get("name") != "None"
                    for field in binding
                ):
                    raise ValueError(
                        "Mesh material user parameter binding is unsupported"
                    )
                material = asset_ref(override.get("ExplicitMat"))
                if material:
                    original.setdefault("material_overrides", {})[str(slot)] = material
                    name = resource_name(resources, bundled, "materials", material)
                    if name:
                        mapped[str(slot)] = name
                    else:
                        omissions.append(
                            f"Unreal mesh material override {slot}: {material}"
                        )
            if mapped:
                result["material_overrides"] = mapped
        entries = decoded["references"].get("Meshes")
        if entries is not None and len(entries) != 1:
            raise ValueError(
                "Multiple mesh choices require per-particle asset selection"
            )
        entry = entries[0] if entries else {}
        mesh = asset_ref(
            entry.get("Mesh") or decoded["references"].get("ParticleMesh")
        )
        if not mesh:
            raise ValueError("The renderer mesh asset could not be resolved")
        if any(entry.get("Rotation") or []):
            raise ValueError("Mesh asset rotation requires further renderer decoding")
        pivot = entry.get("PivotOffset", [0.0, 0.0, 0.0])
        if (
            not isinstance(pivot, list)
            or len(pivot) != 3
            or any(
                type(value) not in (int, float) or not math.isfinite(value)
                for value in pivot
            )
        ):
            raise ValueError("Invalid mesh pivot offset")
        if any(pivot):
            if (
                entry.get("PivotOffsetSpace", "ENiagaraMeshPivotOffsetSpace::Mesh").split(
                    "::"
                )[-1]
                != "Mesh"
            ):
                raise ValueError("Unsupported non-mesh-space pivot offset")
            result["mesh_pivot"] = [
                value * factor
                for value, factor in zip(pivot, (0.01, -0.01, 0.01), strict=True)
            ]
            original["pivot_offset_cm"] = pivot
        obj = resource_name(resources, bundled, "meshes", mesh)
        if not obj:
            raise ValueError(f"Mesh asset could not be mapped: {mesh}")
        original["mesh"] = mesh
        result["object"] = obj
        if "Scale" in entry:
            result["mesh_scale"] = entry["Scale"]
        for binding, option in (("Scale", "scale"), ("MeshOrientation", "rotation")):
            source = _dataset_binding(decoded, binding)
            if _has_attribute(names, source):
                result[option] = source
    return result, original, omissions


def renderer_variants(decoded, names, resources, bundled, **bindings):
    entries = decoded["references"].get("Meshes") if decoded["kind"] == "mesh" else None
    if not entries or len(entries) == 1:
        return [_renderer(decoded, names, resources, bundled, **bindings)]
    selector = _dataset_binding(decoded, "MeshIndex")
    if selector not in names:
        raise ValueError("Multiple mesh choices require a cooked MeshIndex binding")
    choices = []
    for index, entry in enumerate(entries):
        single = {**decoded, "references": {**decoded["references"], "Meshes": [entry]}}
        renderer, original, omissions = _renderer(
            single, names, resources, bundled, **bindings
        )
        renderer["mesh_index"] = {"attribute": selector, "value": index}
        original["mesh_index"] = index
        choices.append((renderer, original, omissions))
    return choices


def schedule_inputs(schedule):
    if schedule["kind"] == "continuous_rate":
        window = schedule.get("window") or {}
        return {
            "spawn_rate": schedule["rate_per_second"],
            "spawn_rate_start": window.get("start_seconds", 0.0),
            "spawn_rate_stop": window.get("end_seconds"),
        }
    if schedule["kind"] == "distance_spawn":
        return {"distance_spawn": schedule["distance_spawn"]}
    if schedule["kind"] == "stateful_spawn":
        return {
            "stateful_spawn": schedule["stateful_spawn"],
            "owner_motion": schedule.get("owner_motion", False),
        }
    if schedule["kind"] in {"initial_burst", "timed_burst"}:
        return {"burst_count": schedule["count"], "burst_time": schedule["time"]}
    raise ValueError(f"Unsupported schedule: {schedule['kind']}")
