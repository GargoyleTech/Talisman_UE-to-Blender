"""Generic Unreal map actor conversion and Blender placement."""

from ...language import strings

import bpy
import os
import math
import re
import importlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING
from mathutils import Vector, Euler, Matrix, Quaternion

from . import arrows, assemblies, billboards, cameras, collision, decals, height_fog, landscapes, lights, particles, scene_captures, skylights, spline_meshes, splines, text_render, worlds, post_process
from .instance_geometry import foliage_transform_arrays
import numpy as np

if TYPE_CHECKING:
    from ..unreal_package.mesh_import import SharedSkinWeights

TextureIndexCache = dict[tuple[str, str], dict[str, str]]
_SETPOS_MARKER = "_setpos_"
_FOLIAGE_ROTATION_ATTRIBUTE = "ue_foliage_rotation"
_FOLIAGE_SCALE_ATTRIBUTE = "ue_foliage_scale"
_SKELETAL_COMPONENT_TYPES = {
    "EndSkeletalMeshComponent",
    "SkeletalMeshComponent",
    # Kingdom Hearts event-pawn Blueprints use the same Unreal component
    # payload through this custom subclass.
    "TresSkeletalMeshComponent",
}
_SPLINE_COMPONENT_TYPES = {"SplineComponent", "SplineMeshComponent", "SQEX_SplineComponent", "EndSplineBrushComponent"}
_INSTANCED_COMPONENT_TYPES = {
    "FoliageInstancedStaticMeshComponent", "InstancedStaticMeshComponent",
    "HierarchicalInstancedStaticMeshComponent",
}

# Blender spot lights emit along local -Z, while UE components use +X forward.
_LIGHT_FWD_FIX = (
    Matrix.Rotation(math.radians(90.0), 4, "X") @
    Matrix.Rotation(math.radians(-90.0), 4, "Y")
)
# Blender text lies in XY with +Z facing the reader. UE TextRender faces +X.
_TEXT_FWD_FIX = Matrix(((0, 0, 1), (1, 0, 0), (0, 1, 0)))
_EXTERNAL_EMISSIVE_CONTEXT_PROP = "ExternalEmissiveContext"
_package_skeletal_mesh_binder = None
_external_emissive_initializer = None


def configure_package_adapters(
    *,
    bind_skeletal_mesh_object,
    initialize_external_emissive_context,
) -> None:
    """Inject title-specific package/material behavior into generic map placement."""
    global _package_skeletal_mesh_binder, _external_emissive_initializer
    _package_skeletal_mesh_binder = bind_skeletal_mesh_object
    _external_emissive_initializer = initialize_external_emissive_context


def _bind_package_skeletal_mesh_object(*args, **kwargs):
    if _package_skeletal_mesh_binder is None:
        raise RuntimeError(strings.MESSAGE_NO_GAME_ADAPTER_CONFIGURED_PACKAGE_SKELETALMESH_BINDING)
    return _package_skeletal_mesh_binder(*args, **kwargs)


def _initialize_external_emissive_context(obj: bpy.types.Object) -> None:
    if _external_emissive_initializer is not None:
        _external_emissive_initializer(obj)


@dataclass(frozen=True)
class SkeletalMeshDatablocks:
    """Shared data needed to place one package SkeletalMesh actor.

    Each map placement gets ordinary mesh and armature objects, while their
    Mesh and Armature datablocks are shared.
    """
    mesh: bpy.types.Mesh
    armature: bpy.types.Armature | None
    skeletal_mesh: dict
    virtual_path: str
    shared_weights: "SharedSkinWeights | None" = None

def extract_static_mesh_name(object_name_str: str) -> str | None:
    if not object_name_str:
        return None
    if "'" in object_name_str:
        parts = object_name_str.split("'")
        if len(parts) >= 2:
            return parts[1]
    return object_name_str


def extract_static_mesh_game_path(static_mesh: dict) -> str | None:
    """Return the full UE object path emitted by the package gargoyle, when present."""
    if not isinstance(static_mesh, dict):
        return None
    object_path = static_mesh.get("ObjectPath")
    return extract_static_mesh_name(object_path) if isinstance(object_path, str) else None


def ensure_parent_collection_for_source(source_name: str) -> bpy.types.Collection:
    base_name = os.path.splitext(os.path.basename(source_name))[0]
    col = bpy.data.collections.get(base_name)
    if col is None:
        col = bpy.data.collections.new(base_name)

    scene = bpy.context.scene
    if col.name not in scene.collection.children:
        scene.collection.children.link(col)

    return col


def ensure_map_import_root(
    parent_collection: bpy.types.Collection,
    source_name: str,
    *,
    display_size: float = 1.0,
) -> bpy.types.Object:
    """Return this map's shared, initially hidden hierarchy Empty.

    MEC terrain and package-decoded actors use the same source collection, so
    this deliberately lives in the general map-import module rather than in
    either individual importer.
    """
    base_name = os.path.splitext(os.path.basename(source_name))[0]
    root_name = f"{base_name}_Origin"
    root = parent_collection.objects.get(root_name)
    if root is None:
        root = bpy.data.objects.new(root_name, None)
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = display_size
        root["ue_map_import_root"] = root["sqex_map_import_root"] = True
        parent_collection.objects.link(root)
        # Keep the organizing control out of the viewport by default without
        # changing any child object's own visibility.
        root.hide_set(True)
    return root


def parent_map_objects_to_root(
    root: bpy.types.Object,
    objects: list[bpy.types.Object],
) -> None:
    """Parent map objects that have no actor parent, preserving their pose.

    MEC imports move ``root`` immediately before calling this helper.  Blender
    does not necessarily refresh ``matrix_world`` until the next dependency
    graph update, particularly while a multi-file file-browser import is still
    running.  Refresh it here so every map in a batch receives the transform
    of *its own* origin Empty rather than the previous identity matrix.
    """
    view_layer = getattr(bpy.context, "view_layer", None)
    if view_layer is not None:
        view_layer.update()

    root_inverse = root.matrix_world.inverted()
    for obj in objects:
        if obj.parent is None:
            # Direct RNA parenting keeps the object's local transform.  Save
            # and restore the world transform so parent assignment is stable
            # even if Blender defers another dependency-graph evaluation.
            world_matrix = obj.matrix_world.copy()
            obj.parent = root
            obj.matrix_parent_inverse = root_inverse
            if obj.get("ue_spline_source"):
                # The inverse cancels the map root's current pose. Keep the
                # source's signed scale/own rotation channels: decomposing a
                # mirrored matrix can turn Y=-1 into three negative scales
                # and a 180-degree rotation, which the deformer also reads.
                obj.location = world_matrix.translation
            else:
                obj.matrix_world = world_matrix


def ensure_child_collection(
    parent_collection: bpy.types.Collection,
    child_name: str,
) -> bpy.types.Collection:
    col = bpy.data.collections.get(child_name)
    if col is None:
        col = bpy.data.collections.new(child_name)

    if parent_collection.children.get(col.name) is None:
        parent_collection.children.link(col)

    return col


def ensure_typed_import_collection(
    root_collection: bpy.types.Collection,
    suffix: str,
) -> bpy.types.Collection:
    return ensure_child_collection(root_collection, f"{root_collection.name}{suffix}")


def collection_is_child(
    parent_collection: bpy.types.Collection,
    child_collection: bpy.types.Collection,
) -> bool:
    return any(child == child_collection for child in parent_collection.children)


def scene_collection_parents(collection: bpy.types.Collection) -> list[bpy.types.Collection]:
    if collection is None:
        return []

    scene_root = bpy.context.scene.collection
    parents: list[bpy.types.Collection] = []
    visited: set[int] = set()

    def visit(parent: bpy.types.Collection) -> None:
        pointer = parent.as_pointer()
        if pointer in visited:
            return
        visited.add(pointer)

        for child in list(parent.children):
            if child == collection:
                parents.append(parent)
            else:
                visit(child)

    visit(scene_root)
    return parents


def unlink_collection_from_scene(collection: bpy.types.Collection) -> int:
    parents = scene_collection_parents(collection)

    unlinked_count = 0
    for parent in parents:
        try:
            parent.children.unlink(collection)
            unlinked_count += 1
        except RuntimeError as exc:
            print(
                f"[Unreal Map Import]   Could not unlink collection "
                f"'{collection.name}' from '{parent.name}': {exc}"
            )

    return unlinked_count


def collapse_outliner_collections() -> None:
    screen = getattr(bpy.context, "screen", None)
    if screen is None:
        return

    for area in screen.areas:
        if area.type != "OUTLINER":
            continue

        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        space = next((s for s in area.spaces if s.type == "OUTLINER"), None)
        if region is None or space is None:
            continue

        try:
            with bpy.context.temp_override(area=area, region=region, space_data=space):
                for _ in range(8):
                    result = bpy.ops.outliner.show_one_level(open=False)
                    if result == {"CANCELLED"}:
                        break
        except Exception as exc:
            print(f"[Unreal Map Import]   Could not collapse Outliner collections: {exc}")


def rotation_from_relative(rot_dict: dict) -> Euler:
    """UE RelativeRotation (Pitch/Yaw/Roll degrees) -> Blender XYZ Euler. Mapping: X=Roll, Y=-Pitch, Z=-Yaw."""
    pitch_deg = float(rot_dict.get("Pitch", 0.0))
    yaw_deg = float(rot_dict.get("Yaw", 0.0))
    roll_deg = float(rot_dict.get("Roll", 0.0))

    pitch = math.radians(pitch_deg)
    yaw = math.radians(yaw_deg)
    roll = math.radians(roll_deg)

    return Euler((roll, -pitch, -yaw), "XYZ")


def light_rotation_from_relative(rot_dict: dict) -> Euler:
    """rotation_from_relative plus the Blender spot -Z -> UE +X forward correction."""
    if not _has_rotation_values(rot_dict):
        return Euler((0.0, 0.0, 0.0), "XYZ")
    mesh_rot = rotation_from_relative(rot_dict)
    return (mesh_rot.to_matrix().to_4x4() @ _LIGHT_FWD_FIX).to_euler("XYZ")


def component_rotation_from_relative(rot_dict: dict, obj: bpy.types.Object) -> Euler:
    """Retain the component frame while correcting each visual's local axes."""
    rotation = rotation_from_relative(rot_dict)
    if obj.type == "FONT":
        return (rotation.to_matrix() @ _TEXT_FWD_FIX).to_euler("XYZ")
    kind = getattr(getattr(obj, "data", None), "type", None)
    if kind in {"AREA", "SUN"} or obj.type == "CAMERA":
        # Missing rotation is the identity UE frame, which still needs the
        # +X -> Blender -Z emitter correction. Width is local X, height Y.
        return (rotation.to_matrix().to_4x4() @ _LIGHT_FWD_FIX).to_euler("XYZ")
    if kind == "SPOT":
        return light_rotation_from_relative(rot_dict)
    return rotation


def component_scale_from_entry(props: dict, obj: bpy.types.Object) -> Vector:
    scale = scale_from_entry(props)
    if obj.type in {"FONT", "CAMERA"} or getattr(getattr(obj, "data", None), "type", None) in {"AREA", "SUN"}:
        # The visual's X/Y plane spans UE component Y/Z after axis correction.
        scale = Vector((scale.y, scale.z, scale.x))
    if obj.type == "FONT":
        scale.x *= lights.float_or_default(props.get("XScale"), 1.0)
        scale.y *= lights.float_or_default(props.get("YScale"), 1.0)
    return scale


def _has_rotation_values(rot_dict: dict) -> bool:
    """Return True when the export supplied at least one UE rotation channel."""
    if not isinstance(rot_dict, dict):
        return False
    return any(axis in rot_dict for axis in ("Pitch", "Yaw", "Roll"))


def location_from_relative(loc_dict: dict, scale_factor: float = 0.01) -> Vector:
    if not isinstance(loc_dict, dict):
        loc_dict = {}
    x = _float_or_default(loc_dict.get("X", 0.0)) * scale_factor
    y = -_float_or_default(loc_dict.get("Y", 0.0)) * scale_factor
    z = _float_or_default(loc_dict.get("Z", 0.0)) * scale_factor
    return Vector((x, y, z))


def scale_from_relative(scale_dict: dict) -> Vector:
    if not isinstance(scale_dict, dict):
        scale_dict = {}
    return Vector((
        _float_or_default(scale_dict.get("X", 1.0), 1.0),
        _float_or_default(scale_dict.get("Y", 1.0), 1.0),
        _float_or_default(scale_dict.get("Z", 1.0), 1.0),
    ))


def scale_from_entry(props: dict, entry: dict | None = None) -> Vector:
    if not isinstance(props, dict):
        props = {}
    entry_scale = entry.get("RelativeScale3D", {}) if isinstance(entry, dict) else {}
    return scale_from_relative(props.get("RelativeScale3D", entry_scale))


def rotation_from_quaternion(rot_dict: dict) -> Euler:
    if not isinstance(rot_dict, dict):
        rot_dict = {}
    quat = Quaternion((
        _float_or_default(rot_dict.get("W", 1.0), 1.0),
        _float_or_default(rot_dict.get("X", 0.0)),
        -_float_or_default(rot_dict.get("Y", 0.0)),
        -_float_or_default(rot_dict.get("Z", 0.0)),
    ))
    quat.normalize()
    return quat.to_euler("XYZ")


def transform_location_rotation_scale(transform: dict, scale_factor: float = 0.01) -> tuple[Vector, Euler, Vector]:
    if not isinstance(transform, dict):
        transform = {}
    loc = location_from_relative(transform.get("Translation", {}), scale_factor=scale_factor)
    rot = rotation_from_quaternion(transform.get("Rotation", {}))
    scale = scale_from_relative(transform.get("Scale3D", {}))
    return loc, rot, scale


def _multiply_vectors(lhs, rhs) -> Vector:
    return Vector((
        _float_or_default(lhs[0], 1.0) * _float_or_default(rhs[0], 1.0),
        _float_or_default(lhs[1], 1.0) * _float_or_default(rhs[1], 1.0),
        _float_or_default(lhs[2], 1.0) * _float_or_default(rhs[2], 1.0),
    ))


def _float_or_default(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _set_custom_property(
    obj: bpy.types.ID,
    name: str,
    value,
    *,
    subtype: str | None = None,
) -> None:
    obj[name] = value
    if subtype is None:
        return
    try:
        obj.id_properties_ui(name).update(subtype=subtype)
    except Exception:
        pass


def _bool_or_default(value, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
    return bool(value)


def _get_light_temperature(props: dict) -> float | None:
    if "Temperature" in props:
        return _float_or_default(props.get("Temperature"), 6500.0)
    if "ColorTemperature" in props:
        return _float_or_default(props.get("ColorTemperature"), 6500.0)
    return None


def _resolve_light_name(entry: dict, default_name: str) -> str:
    """Use the owning actor name for light objects when the JSON provides it."""
    outer_name = _resolve_outer_name(entry)
    entry_name = entry.get("Name", default_name)
    entry_name = entry_name if isinstance(entry_name, str) and entry_name else default_name
    if outer_name:
        return f"{outer_name}.{entry_name}"
    return entry_name


def create_point_light_from_entry(
    entry: dict,
    parent_collection: bpy.types.Collection,
    location_scale: float,
    exposure_mult: float,
    attenuation_radius_mult: float,
    always_cast_shadows: bool = False,
    attach_parent_obj: bpy.types.Object | None = None,
):
    props = entry.get("Properties", {})
    light_name = _resolve_light_name(entry, "PointLight")
    light_data = lights.create_static_light_data(
        light_name, "POINT", {**entry, **props},
        location_scale=location_scale,
        exposure_mult=exposure_mult,
        attenuation_radius_mult=attenuation_radius_mult,
        always_cast_shadows=always_cast_shadows,
    )
    loc_dict = props.get("RelativeLocation", entry.get("RelativeLocation", {}))
    rot_dict = props.get("RelativeRotation", entry.get("RelativeRotation", {}))
    loc = location_from_relative(loc_dict, scale_factor=location_scale)
    rot = rotation_from_relative(rot_dict)
    scale = scale_from_entry(props, entry)
    light_obj = bpy.data.objects.new(light_name, light_data)
    if attach_parent_obj is not None:
        light_obj.parent = attach_parent_obj
    light_obj.location = loc
    light_obj.rotation_euler = rot
    light_obj.scale = scale
    parent_collection.objects.link(light_obj)
    lights.apply_ue_light_object_properties(light_obj)
    lights.apply_component_visibility(light_obj, props)
    return light_obj


def create_spot_light_from_entry(
    entry: dict,
    parent_collection: bpy.types.Collection,
    location_scale: float,
    exposure_mult: float,
    attenuation_radius_mult: float,
    always_cast_shadows: bool = False,
    attach_parent_obj: bpy.types.Object | None = None,
):
    props = entry.get("Properties", {})
    light_name = _resolve_light_name(entry, "SpotLight")
    light_data = lights.create_static_light_data(
        light_name, "SPOT", {**entry, **props},
        location_scale=location_scale,
        exposure_mult=exposure_mult,
        attenuation_radius_mult=attenuation_radius_mult,
        always_cast_shadows=always_cast_shadows,
    )
    loc_dict = props.get("RelativeLocation", entry.get("RelativeLocation", {}))
    rot_dict = props.get("RelativeRotation", entry.get("RelativeRotation", {}))
    loc = location_from_relative(loc_dict, scale_factor=location_scale)
    rot = light_rotation_from_relative(rot_dict)
    scale = scale_from_entry(props, entry)
    light_obj = bpy.data.objects.new(light_name, light_data)
    if attach_parent_obj is not None:
        light_obj.parent = attach_parent_obj
    light_obj.location = loc
    light_obj.rotation_euler = rot
    light_obj.scale = scale
    parent_collection.objects.link(light_obj)
    lights.apply_ue_light_object_properties(light_obj)
    lights.apply_component_visibility(light_obj, props)
    return light_obj


def create_rect_light_from_entry(
    entry, parent_collection, location_scale, exposure_mult,
    attenuation_radius_mult, always_cast_shadows=False, attach_parent_obj=None,
):
    props = entry.get("Properties") or {}
    name = _resolve_light_name(entry, "RectLight")
    data = lights.create_static_light_data(
        name, "AREA", {**entry, **props}, location_scale=location_scale,
        exposure_mult=exposure_mult, attenuation_radius_mult=attenuation_radius_mult,
        always_cast_shadows=always_cast_shadows,
    )
    obj = bpy.data.objects.new(name, data)
    parent_collection.objects.link(obj)
    if attach_parent_obj is not None:
        obj.parent = attach_parent_obj
    obj.location = location_from_relative(props.get("RelativeLocation", entry.get("RelativeLocation", {})), location_scale)
    obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", entry.get("RelativeRotation", {})), obj)
    obj.scale = component_scale_from_entry(props, obj)
    lights.apply_ue_light_object_properties(obj)
    lights.apply_component_visibility(obj, props)
    return obj


def create_directional_light_from_entry(
    entry, parent_collection, location_scale, exposure_mult,
    attenuation_radius_mult=1.0, always_cast_shadows=False, attach_parent_obj=None,
):
    props = entry.get("Properties") or {}
    name = _resolve_light_name(entry, "DirectionalLight")
    data = lights.create_static_light_data(name, "SUN", props, location_scale=location_scale,
        exposure_mult=exposure_mult, always_cast_shadows=always_cast_shadows)
    obj = bpy.data.objects.new(name, data)
    parent_collection.objects.link(obj)
    obj.parent = attach_parent_obj
    obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
    obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
    obj.scale = component_scale_from_entry(props, obj)
    obj["source_type"] = "DirectionalLightComponent"
    lights.apply_component_visibility(obj, props)
    return obj


def extract_skeletal_mesh_name(entry: dict) -> tuple[str | None, str | None]:
    """Return (asset_name, object_path) from a SkeletalMeshComponent entry.

    Package UMAP imports expose the resolved SkeletalMesh reference in the
    component properties. Legacy exported JSON instead stores a compatible
    object path on the component template, so retain that fallback.
    """
    props = entry.get("Properties", {})
    if isinstance(props, dict):
        for property_name in ("SkeletalMesh", "SkinnedAsset"):
            mesh_ref = props.get(property_name)
            if not isinstance(mesh_ref, dict):
                continue
            obj_path = mesh_ref.get("ObjectPath", "")
            if not isinstance(obj_path, str) or not obj_path:
                continue
            object_path = extract_static_mesh_name(obj_path)
            if object_path.casefold() == "none":
                continue
            last_segment = object_path.rstrip("/").rsplit("/", 1)[-1]
            asset_name = last_segment.split(".")[0] or None
            if asset_name:
                return asset_name, object_path

    template = entry.get("Template", {})
    if not isinstance(template, dict):
        return None, None

    obj_path = template.get("ObjectPath", "")
    if not obj_path or (isinstance(obj_path, str) and obj_path.casefold() == "none"):
        return None, None

    last_segment = obj_path.rstrip("/").rsplit("/", 1)[-1]
    asset_name = last_segment.split(".")[0] or None

    return asset_name or None, obj_path


def _resolve_outer_name(entry: dict) -> str:
    outer_raw = entry.get("Outer", "")
    if isinstance(outer_raw, dict):
        obj_name = outer_raw.get("ObjectName", "")
        name = obj_name.rsplit(".", 1)[-1].rstrip("'").strip()
        return name
    return outer_raw.strip()


def extract_setpos_lookup_name(name: str) -> str | None:
    """Return the suffix after _setpos_ from a UE actor/component name."""
    if not isinstance(name, str) or not name:
        return None

    marker_index = name.casefold().find(_SETPOS_MARKER)
    if marker_index < 0:
        return None

    lookup_name = name[marker_index + len(_SETPOS_MARKER):].strip()
    return lookup_name or None


def extract_setpos_lookup_name_from_entry(entry: dict) -> str | None:
    """Extract a setpos lookup token, preferring the owning actor name."""
    outer_lookup_name = extract_setpos_lookup_name(_resolve_outer_name(entry))
    if outer_lookup_name:
        return outer_lookup_name

    entry_name = entry.get("Name", "")
    return extract_setpos_lookup_name(entry_name)


def iter_layout_object_pack_objects(entry: dict):
    props = entry.get("Properties", {})
    if not isinstance(props, dict):
        return

    objects = props.get("Objects", [])
    if not isinstance(objects, list):
        return

    for obj_entry in objects:
        if not isinstance(obj_entry, dict):
            continue
        key = obj_entry.get("Key", "")
        value = obj_entry.get("Value", {})
        if not isinstance(key, str) or not key or not isinstance(value, dict):
            continue
        yield key, value


def _object_reference_keys(ref: dict) -> set[str]:
    keys: set[str] = set()
    if not isinstance(ref, dict):
        return keys

    obj_name = ref.get("ObjectName", "")
    if isinstance(obj_name, str) and obj_name:
        cleaned = obj_name.strip()
        _add_reference_key_with_aliases(keys, cleaned)
        if "PersistentLevel." in cleaned:
            after = cleaned.split("PersistentLevel.", 1)[1].rstrip("'")
            _add_reference_key_with_aliases(keys, after)

    obj_path = ref.get("ObjectPath", "")
    if isinstance(obj_path, str) and obj_path:
        _add_reference_key_with_aliases(keys, obj_path.strip())

    return {key for key in keys if key}


def _object_reference_lookup_keys(ref: dict) -> list[str]:
    """Return AttachParent lookup keys with exact UE refs first, XENGINE__ aliases as fallback."""
    exact_keys: list[str] = []
    alias_keys: list[str] = []

    def _append_unique(target: list[str], key: str):
        if key and key not in exact_keys and key not in alias_keys:
            target.append(key)

    def _add_exact(key: str):
        if not key:
            return
        _append_unique(exact_keys, key)
        for alias in _xengine_reference_aliases(key):
            _append_unique(alias_keys, alias)

    if not isinstance(ref, dict):
        return []

    obj_name = ref.get("ObjectName", "")
    if isinstance(obj_name, str) and obj_name:
        cleaned = obj_name.strip()
        _add_exact(cleaned)
        if "PersistentLevel." in cleaned:
            _add_exact(cleaned.split("PersistentLevel.", 1)[1].rstrip("'"))

    obj_path = ref.get("ObjectPath", "")
    if isinstance(obj_path, str) and obj_path:
        cleaned = obj_path.strip()
        _add_exact(cleaned)
        if "PersistentLevel." in cleaned:
            _add_exact(cleaned.split("PersistentLevel.", 1)[1].rstrip("'"))

    return exact_keys + alias_keys


def _xengine_reference_aliases(key: str) -> set[str]:
    """Return lookup aliases with the XENGINE__ actor prefix stripped."""
    aliases: set[str] = set()
    if not isinstance(key, str) or "XENGINE__" not in key:
        return aliases

    def _strip_actor_prefix(path: str) -> str | None:
        actor, sep, rest = path.partition(".")
        if not actor.startswith("XENGINE__"):
            return None
        actor = actor[len("XENGINE__"):]
        return f"{actor}{sep}{rest}" if sep else actor

    if "PersistentLevel." in key:
        prefix, rest = key.split("PersistentLevel.", 1)
        normalized = _strip_actor_prefix(rest.rstrip("'"))
        if normalized:
            suffix = "'" if key.endswith("'") else ""
            aliases.add(f"{prefix}PersistentLevel.{normalized}{suffix}")
            aliases.add(normalized)
    else:
        normalized = _strip_actor_prefix(key.rstrip("'"))
        if normalized:
            suffix = "'" if key.endswith("'") else ""
            aliases.add(f"{normalized}{suffix}")

    return aliases


def _add_reference_key_with_aliases(keys: set[str], key: str):
    if not key:
        return
    keys.add(key)
    keys.update(_xengine_reference_aliases(key))


def _entry_component_reference_keys(entry: dict) -> set[str]:
    keys: set[str] = set()
    component_name = entry.get("Name")
    outer = entry.get("Outer", {})

    if not isinstance(component_name, str) or not component_name:
        return keys

    outer_obj_name = outer.get("ObjectName", "") if isinstance(outer, dict) else ""
    if isinstance(outer_obj_name, str) and outer_obj_name:
        if "'" in outer_obj_name:
            outer_path = outer_obj_name.split("'", 1)[1].rstrip("'")
            full_component_path = f"{outer_path}.{component_name}"
            _add_reference_key_with_aliases(keys, f"{entry.get('Type')}'{full_component_path}'")
            if "PersistentLevel." in full_component_path:
                _add_reference_key_with_aliases(
                    keys,
                    full_component_path.split("PersistentLevel.", 1)[1],
                )

    if isinstance(outer, str) and outer:
        _add_reference_key_with_aliases(keys, f"{outer}.{component_name}")

    return keys


def register_component_object(
    component_objects: dict[str, bpy.types.Object],
    entry: dict,
    obj: bpy.types.Object,
):
    """Register *obj* under the Unreal component-reference keys for *entry*."""
    if obj is None:
        return
    props = entry.get("Properties") or {}
    obj["ue_receives_decals"] = lights.bool_or_default(props.get("bReceivesDecals"), True)
    outer = entry.get("Outer")
    name = entry.get("Name")
    if isinstance(outer, dict) and isinstance(name, str):
        path = outer.get("ObjectPath")
        if isinstance(path, str) and path.startswith("/"):
            obj["ue_component_object_path"] = f"{path}.{name}"
    for key in _entry_component_reference_keys(entry):
        component_objects[key] = obj


def _register_actor_object(
    actor_objects: dict[str, bpy.types.Object],
    actor_name: str,
    obj: bpy.types.Object,
):
    """Register an object by actor/Outer name plus XENGINE__ aliases."""
    if not actor_name or obj is None:
        return
    actor_objects[actor_name] = obj
    for alias in _xengine_reference_aliases(actor_name):
        actor_objects.setdefault(alias, obj)


def intact_physics_asset_name_from_part_name(part_name: str) -> str | None:
    """Map break-part names like Sofa_Multi_01A_1_Physics to Sofa_Multi_01A_0_Physics."""
    if not isinstance(part_name, str):
        return None
    match = re.match(r"^(.+)_(\d+)_Physics$", part_name)
    if not match:
        return None
    return f"{match.group(1)}_0_Physics"


def collect_physics_root_fallback_asset_names(data: list) -> dict[str, str]:
    """Map physics root component reference keys to their intact _0_Physics asset name."""
    fallback_asset_names: dict[str, str] = {}

    for entry in data:
        if not isinstance(entry, dict) or entry.get("Type") != "EndStaticMeshPhysicsPartsComponent":
            continue

        asset_name = intact_physics_asset_name_from_part_name(entry.get("Name", ""))
        if not asset_name:
            continue

        props = entry.get("Properties", {})
        if not isinstance(props, dict):
            continue

        for key in _object_reference_lookup_keys(props.get("AttachParent", {})):
            fallback_asset_names.setdefault(key, asset_name)

    return fallback_asset_names


def physics_root_fallback_asset_name_for_entry(
    entry: dict,
    physics_root_fallback_asset_names: dict[str, str],
) -> str | None:
    if not physics_root_fallback_asset_names:
        return None
    for key in _entry_component_reference_keys(entry):
        asset_name = physics_root_fallback_asset_names.get(key)
        if asset_name:
            return asset_name
    return None


def _reference_export_index(ref: dict) -> int | None:
    """Return the numeric export index at the end of an ObjectPath, if present."""
    if not isinstance(ref, dict):
        return None
    obj_path = ref.get("ObjectPath", "")
    if not isinstance(obj_path, str) or "." not in obj_path:
        return None
    suffix = obj_path.rsplit(".", 1)[-1]
    try:
        return int(suffix)
    except ValueError:
        return None


def register_override_material_targets(
    material_targets: dict[int, bpy.types.Object],
    props: dict,
    obj: bpy.types.Object,
):
    """Map MaterialInstanceDynamic export indices from OverrideMaterials to *obj*."""
    for ref in props.get("OverrideMaterials", []) or []:
        export_index = _reference_export_index(ref)
        if export_index is not None:
            material_targets[export_index] = obj


def _color_prop_values(color: dict) -> tuple[list[float] | None, str | None]:
    if not isinstance(color, dict):
        return None, None
    channels = []
    for channel in ("R", "G", "B", "A"):
        if channel in color:
            channels.append(_float_or_default(color.get(channel)))
    hex_value = color.get("Hex")
    return (channels or None), hex_value if isinstance(hex_value, str) else None


def _apply_material_parameter_light_props(
    obj: bpy.types.Object,
    props: dict,
    exposure_mult: float = 1.0,
):
    mpl = props.get("MaterialParameterLight", {})
    if obj is None or not isinstance(mpl, dict):
        return
    if "Intensity" in mpl:
        intensity = _float_or_default(mpl.get("Intensity"))
        obj["material_parameter_light_intensity"] = intensity
        light_data = getattr(obj, "data", None)
        if light_data is not None and hasattr(light_data, "energy"):
            if lights.UE_INTENSITY_PROP in obj:
                obj[lights.UE_INTENSITY_PROP] = intensity
                units = light_data.get('ue_authored_intensity_units', 'UNITLESS')
                obj[lights.UE_UNIT_CODE_PROP] = lights.photometry.UNIT_CODES.get(lights.photometry.unit_name(units), 0)
                obj[lights.UE_EXPOSURE_PROP] = exposure_mult
                light_data['ue_intensity_units'] = units
                light_data['ue_intensity_source'] = 'MaterialParameterLight'
            else:
                lights.set_light_energy(light_data, intensity * lights.apply_light_exposure(light_data, exposure_mult))
    if "ColorTemperature" in mpl:
        temperature = _float_or_default(mpl.get("ColorTemperature"))
        obj["material_parameter_light_color_temperature"] = temperature
        light_data = getattr(obj, "data", None)
        if light_data is not None:
            if lights.UE_TEMPERATURE_PROP in obj:
                obj[lights.UE_TEMPERATURE_PROP] = temperature
                obj[lights.UE_USE_TEMPERATURE_PROP] = True
            if hasattr(light_data, "use_temperature"):
                light_data.use_temperature = True
            if hasattr(light_data, "temperature"):
                light_data.temperature = temperature
    color_value, hex_value = _color_prop_values(mpl.get("Color", {}))
    if color_value is not None:
        obj["material_parameter_light_color"] = color_value
        light_data = getattr(obj, "data", None)
        if light_data is not None and hasattr(light_data, "color") and len(color_value) >= 3:
            lights.set_light_color(
                light_data,
                lights.photometry.light_color({'LightColor': mpl['Color']}),
            )
            # MaterialParameterLight's FColor is the authored light colour.
            # Do not let Blender apply ColorTemperature a second time to it.
            if hasattr(light_data, "use_temperature"):
                light_data.use_temperature = False
            if lights.UE_USE_TEMPERATURE_PROP in obj:
                obj[lights.UE_USE_TEMPERATURE_PROP] = False
    if hex_value is not None:
        obj["material_parameter_light_color_hex"] = hex_value
    obj.update_tag()


def _apply_vector_parameter_props(obj: bpy.types.Object, props: dict):
    if obj is None:
        return
    for param in props.get("VectorParameterValues", []) or []:
        if not isinstance(param, dict):
            continue
        info = param.get("ParameterInfo", {})
        name = info.get("Name", "VectorParameter")
        value = param.get("ParameterValue", {})
        if not isinstance(name, str) or not isinstance(value, dict):
            continue
        color_value, hex_value = _color_prop_values(value)
        prop_prefix = (
            _EXTERNAL_EMISSIVE_CONTEXT_PROP
            if name == _EXTERNAL_EMISSIVE_CONTEXT_PROP
            else f"material_vector_{name}"
        )
        if color_value is not None:
            subtype = "COLOR" if name == _EXTERNAL_EMISSIVE_CONTEXT_PROP else None
            _set_custom_property(obj, prop_prefix, color_value, subtype=subtype)
        if hex_value is not None:
            obj[f"{prop_prefix}_hex"] = hex_value


def resolve_attach_parent_object(
    props: dict,
    component_objects: dict[str, bpy.types.Object],
    child_name: str = "object",
    report_missing: bool = True,
    allow_scene_lookup: bool = True,
) -> bpy.types.Object | None:
    """Resolve Properties.AttachParent to a previously imported Blender object."""
    attach_parent = props.get("AttachParent", {})
    if not attach_parent:
        return None

    lookup_keys = _object_reference_lookup_keys(attach_parent)
    for key in lookup_keys:
        obj = component_objects.get(key)
        if obj is not None:
            return obj

    actor_name = _resolve_attach_parent_name(props)
    if actor_name and allow_scene_lookup:
        obj = bpy.data.objects.get(actor_name)
        if obj is not None and obj.name != child_name:
            return obj

    if report_missing:
        object_name = attach_parent.get("ObjectName", "<missing ObjectName>")
        print(
            f"[Unreal Map Import]   AttachParent for '{child_name}' could not be resolved: "
            f"{object_name!r} (tried {len(lookup_keys)} key(s))."
        )
    return None


def apply_deferred_light_parent(
    light_obj: bpy.types.Object,
    props: dict,
    parent_obj: bpy.types.Object,
    location_scale: float,
):
    """Parent a previously-created light while keeping JSON local transform semantics."""
    light_obj.parent = parent_obj
    loc_dict = props.get("RelativeLocation", {})
    rot_dict = props.get("RelativeRotation", {})
    light_obj.location = location_from_relative(loc_dict, scale_factor=location_scale)
    light_obj.rotation_euler = component_rotation_from_relative(rot_dict, light_obj)
    light_obj.scale = component_scale_from_entry(props, light_obj)


def apply_deferred_object_parent(
    child_obj: bpy.types.Object,
    props: dict,
    parent_obj: bpy.types.Object,
    location_scale: float,
):
    """Parent a mesh/helper object while keeping JSON local transform semantics."""
    child_obj.parent = parent_obj
    loc_dict = props.get("RelativeLocation", {})
    rot_dict = props.get("RelativeRotation", {})
    child_obj.location = location_from_relative(loc_dict, scale_factor=location_scale)
    child_obj.rotation_euler = component_rotation_from_relative(rot_dict, child_obj)
    child_obj.scale = component_scale_from_entry(props, child_obj)


def outer_to_instance_name(outer_name: str, asset_name: str) -> str:
    """Convert UE duplicate-suffix ``_N`` to Blender dot-suffix ``.N`` (e.g. ``Mesh_2`` -> ``Mesh.2``)."""
    if asset_name and outer_name.startswith(asset_name):
        remainder = outer_name[len(asset_name):]
        m = re.match(r"^_(\d+)$", remainder)
        if m:
            return f"{asset_name}.{m.group(1)}"
    return outer_name


def create_mesh_empty(
    name: str,
    loc: "Vector",
    rot: "Euler",
    parent_collection: "bpy.types.Collection",
    scale: Vector | None = None,
):
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = "PLAIN_AXES"
    obj.empty_display_size = 1.0
    obj.location = loc
    obj.rotation_euler = rot
    if scale is not None:
        obj.scale = scale
    parent_collection.objects.link(obj)
    return obj


def resolve_game_asset_file_path(asset_path_name: str, game_root: str, extension: str) -> str | None:
    """Map a /Game/... asset path to a local file path under game_root."""
    if not game_root or not asset_path_name:
        return None

    prefix = "/Game/"
    if asset_path_name.startswith(prefix):
        rel = asset_path_name[len(prefix):]
    else:
        rel = asset_path_name.lstrip("/")

    rel_no_suffix = rel.split(".", 1)[0]
    rel_path = rel_no_suffix + extension
    rel_path_parts = rel_path.split("/")
    return os.path.join(game_root, *rel_path_parts)


def collect_level_streaming_asset_paths(data: list) -> list[str]:
    """Return authored sublevel references, including legacy Kismet streams."""
    asset_paths: list[str] = []
    seen: set[str] = set()

    for entry in data:
        if not isinstance(entry, dict):
            continue
        if entry.get("Type") not in {"LevelStreamingAlwaysLoaded", "LevelStreamingDynamic", "LevelStreamingKismet"}:
            continue

        props = entry.get("Properties", {})
        if not isinstance(props, dict):
            continue
        world_asset = props.get("WorldAsset")
        # KH's older soft references serialize as a string; newer games use
        # FSoftObjectPath's AssetPathName/SubPathString struct.
        asset_path_name = world_asset.get("AssetPathName") if isinstance(world_asset, dict) else world_asset
        if not asset_path_name or asset_path_name == "None":
            asset_path_name = props.get("PackageNameToLoad")
        if not isinstance(asset_path_name, str) or not asset_path_name.strip() or asset_path_name == "None":
            continue
        if asset_path_name.casefold() in seen:
            continue
        seen.add(asset_path_name.casefold())
        asset_paths.append(asset_path_name)

    return asset_paths


def collect_volume_streaming_asset_paths(data: list) -> list[str]:
    asset_paths: list[str] = []
    seen: set[str] = set()

    for entry in data:
        if not isinstance(entry, dict) or entry.get("Type") != "EndStreamingVolume":
            continue

        props = entry.get("Properties", {})
        if not isinstance(props, dict):
            continue
        levels = props.get("StreamingLevels", [])
        if not isinstance(levels, list):
            continue

        for lvl in levels:
            if not isinstance(lvl, dict):
                continue
            asset_path_name = lvl.get("AssetPathName")
            if not asset_path_name or asset_path_name in seen:
                continue
            seen.add(asset_path_name)
            asset_paths.append(asset_path_name)

    return asset_paths


def resolve_massive_environment_umap_path(entry: dict, game_root: str) -> str | None:
    """Resolve a MassiveEnvironmentComponent StreamingProxy ObjectPath to a local .umap path."""
    props = entry.get("Properties", {})
    if not isinstance(props, dict):
        return None

    streaming_proxy = props.get("StreamingProxy")
    if not isinstance(streaming_proxy, dict):
        return None

    asset_path_name = streaming_proxy.get("ObjectPath")
    return resolve_game_asset_file_path(asset_path_name, game_root, ".umap")


def get_umap_import_function():
    try:
        importer_module = importlib.import_module(f"{__package__.rsplit('.', 1)[0]}.mec.importer")
    except Exception as exc:
        print(f"[UE4 Map Import]   Bundled UMAP importer is not available: {exc}")
        return None
    return getattr(importer_module, "import_umap_paths", None)


def is_umap_addon_available() -> bool:
    """Return True when the bundled Massive Environment .umap importer can be called."""
    try:
        importer_module = importlib.import_module(f"{__package__.rsplit('.', 1)[0]}.mec.importer")
    except Exception:
        return False
    return callable(getattr(importer_module, "import_umap_paths", None))


def import_massive_environment_umap(
    entry: dict,
    game_root: str,
    imported_umap_paths: set[str],
    texture_index_cache: TextureIndexCache | None = None,
    offset_opposite_faces: bool = False,
    scale_factor: float = 0.01,
) -> tuple[int, int, set[str]]:
    if not game_root:
        print("[Unreal Map Import]   MassiveEnvironmentComponent found but Game Root is not set - skipping .umap import.")
        return 0, 1, set()

    umap_path = resolve_massive_environment_umap_path(entry, game_root)
    if not umap_path:
        print("[Unreal Map Import]   MassiveEnvironmentComponent path could not be resolved - skipping .umap import.")
        return 0, 1, set()

    umap_path = os.path.realpath(umap_path)
    if umap_path in imported_umap_paths:
        print(f"[Unreal Map Import]   MassiveEnvironment .umap already imported: {umap_path}")
        return 0, 0, set()

    if not os.path.exists(umap_path):
        print(f"[Unreal Map Import]   MassiveEnvironment .umap not found: {umap_path}")
        imported_umap_paths.add(umap_path)
        return 0, 1, set()

    import_umap_paths = get_umap_import_function()
    if import_umap_paths is None:
        imported_umap_paths.add(umap_path)
        return 0, 1, set()

    print(f"[Unreal Map Import]   Importing MassiveEnvironment .umap: {umap_path}")
    imported_umap_paths.add(umap_path)
    try:
        processed, skipped, _unresolved_count = import_umap_paths(
            bpy.context,
            [umap_path],
            lod_mode="LEVEL",
            lod_level=0,
            scale_factor=scale_factor,
            texture_index_cache=texture_index_cache,
            offset_opposite_faces=offset_opposite_faces,
        )
        return processed, skipped, set()
    except Exception as exc:
        print(f"[Unreal Map Import]   MassiveEnvironment .umap import failed for {umap_path}: {exc}")
        return 0, 1, set()


def find_bone_by_socket_name(armature_obj: bpy.types.Object, socket_name: str):
    if armature_obj is None or armature_obj.type != "ARMATURE":
        return None
    return socket_name if armature_obj.data.bones.get(socket_name) is not None else None


def _resolve_attach_parent_name(props: dict) -> str | None:
    attach_parent = props.get("AttachParent", {})
    if not isinstance(attach_parent, dict):
        return None
    obj_name = attach_parent.get("ObjectName", "")
    if not obj_name:
        return None
    if "PersistentLevel." in obj_name:
        after = obj_name.split("PersistentLevel.", 1)[1]
        return after.split(".")[0].rstrip("'") or None
    return obj_name.rsplit(".", 1)[-1].strip("'") or None


def parent_to_bone(
    child_obj: bpy.types.Object,
    armature_obj: bpy.types.Object,
    bone_name: str,
    props: dict,
    location_scale: float,
):
    """Bone-parent an attachment using its UE socket-local transform.

    Blender's bone-parent frame is at a bone's tail.  Rebase the UE component
    transform from the socket bone's head onto that frame so the package
    socket-local transform is preserved.
    """
    bone = armature_obj.data.bones.get(bone_name)
    if bone is None:
        return
    loc = location_from_relative(
        props.get("RelativeLocation", {}), scale_factor=location_scale
    )
    rot = component_rotation_from_relative(props.get("RelativeRotation", {}), child_obj)
    relative_matrix = Matrix.LocRotScale(loc, rot, component_scale_from_entry(props, child_obj))
    socket_head_matrix = bone.matrix_local @ relative_matrix
    bone_parent_frame = bone.matrix_local @ Matrix.Translation((0.0, bone.length, 0.0))
    child_obj.parent = armature_obj
    child_obj.parent_type = "BONE"
    child_obj.parent_bone = bone_name
    child_obj.matrix_parent_inverse = Matrix.Identity(4)
    child_obj.matrix_basis = bone_parent_frame.inverted() @ socket_head_matrix


def _apply_deferred_parent_transform(
    child_obj: bpy.types.Object,
    props: dict,
    parent_obj: bpy.types.Object,
    location_scale: float,
) -> None:
    if getattr(child_obj.data, "type", None) in {"POINT", "SPOT", "AREA"}:
        apply_deferred_light_parent(child_obj, props, parent_obj, location_scale)
    else:
        apply_deferred_object_parent(child_obj, props, parent_obj, location_scale)


def process_deferred_attach(
    child_obj: bpy.types.Object,
    props: dict,
    attach_socket: str,
    location_scale: float,
    component_objects: dict[str, bpy.types.Object],
    allow_scene_lookup: bool = True,
):
    target_instance = resolve_attach_parent_object(
        props, component_objects, child_obj.name, report_missing=False, allow_scene_lookup=allow_scene_lookup,
    )
    if target_instance is None and allow_scene_lookup:
        attach_actor_name = _resolve_attach_parent_name(props)
        target_instance = bpy.data.objects.get(attach_actor_name) if attach_actor_name else None
    if target_instance is None:
        print(f"[Unreal Map Import]   AttachSocketName '{attach_socket}': parent not found for '{child_obj.name}'.")
        return

    armature_obj = None
    if target_instance.type == "ARMATURE":
        armature_obj = target_instance
    else:
        for child in target_instance.children_recursive:
            if child.type == "ARMATURE":
                armature_obj = child
                break

    if armature_obj is None:
        _apply_deferred_parent_transform(child_obj, props, target_instance, location_scale)
        return

    bone_name = find_bone_by_socket_name(armature_obj, attach_socket)
    if bone_name:
        parent_to_bone(child_obj, armature_obj, bone_name, props, location_scale)
    else:
        _apply_deferred_parent_transform(child_obj, props, target_instance, location_scale)


def _resolve_niagara_map_parents(scene, component_objects):
    """Attach pending Niagara anchors to components now present in this scene."""
    if not scene.get("ue_pending_niagara_parents"):
        return
    paths = {path.casefold(): obj for obj in scene.objects
             if (path := obj.get("ue_component_object_path"))}
    unresolved = False
    for anchor in scene.objects:
        if not (serialized := anchor.get("ue_niagara_pending_attachment")):
            continue
        try:
            props, scale = json.loads(serialized)
        except (TypeError, ValueError):
            del anchor["ue_niagara_pending_attachment"]
            continue
        reference = props["AttachParent"]
        path = reference.get("ObjectPath") or ""
        full_path = path.startswith("/") and not path.rsplit(".", 1)[-1].isdigit()
        parent = paths.get(path.casefold()) if full_path else resolve_attach_parent_object(
            props, component_objects, anchor.name, report_missing=False, allow_scene_lookup=False)
        if parent is None or parent == anchor or parent in anchor.children_recursive:
            unresolved = True
            continue
        anchor.matrix_parent_inverse = Matrix.Identity(4)
        socket = props.get("AttachSocketName")
        if socket not in (None, "", "None"):
            targets = dict.fromkeys(_object_reference_lookup_keys(reference), parent)
            process_deferred_attach(anchor, props, socket, scale, targets, allow_scene_lookup=False)
        else:
            apply_deferred_object_parent(anchor, props, parent, scale)
        del anchor["ue_niagara_pending_attachment"]
    scene["ue_pending_niagara_parents"] = unresolved


def create_static_mesh_instance_from_datablock(
    mesh: bpy.types.Mesh,
    name: str,
    loc: Vector,
    rot: Euler,
    static_collection: bpy.types.Collection,
    rel_scale: Vector,
    game_features: bool = True,
) -> bpy.types.Object:
    """Instance an already-imported package mesh without duplicating its data."""
    obj = bpy.data.objects.new(mesh.get("ue_virtual_path", mesh.name).rsplit("/", 1)[-1].split(".", 1)[0], mesh)
    obj.location = loc
    obj.rotation_euler = rot
    obj.scale = rel_scale
    if mesh.get("ue_virtual_path"):
        obj["ue_virtual_path"] = mesh["ue_virtual_path"]
    static_collection.objects.link(obj)
    if game_features:
        _initialize_external_emissive_context(obj)
    return obj


def _ensure_foliage_source_object(
    mesh: bpy.types.Mesh,
    source_collection: bpy.types.Collection,
    source_cache: dict[int, bpy.types.Object],
) -> bpy.types.Object:
    """Create one hidden geometry source for Geometry Nodes foliage instances."""
    mesh_key = mesh.as_pointer()
    source = source_cache.get(mesh_key)
    if source is not None and source.name in bpy.data.objects:
        return source

    source_name = f"__UE_FoliageSource_{mesh.name}"
    source = bpy.data.objects.new(source_name, mesh)
    source.hide_render = True
    source["ue_foliage_source"] = source["sqex_foliage_source"] = True
    source_collection.objects.link(source)
    source.hide_set(True)
    source_cache[mesh_key] = source
    return source


def _ensure_foliage_node_group(
    source: bpy.types.Object,
    node_group_cache: dict[int, bpy.types.NodeTree],
) -> bpy.types.NodeTree:
    """Return the reusable point-to-instance node group for one source mesh."""
    source_key = source.as_pointer()
    cached = node_group_cache.get(source_key)
    if cached is not None and cached.name in bpy.data.node_groups:
        return cached

    group = bpy.data.node_groups.new(
        f"Talisman Foliage Instances | {source.data.name}", "GeometryNodeTree"
    )
    group.interface.new_socket(
        name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"
    )
    group.interface.new_socket(
        name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"
    )
    nodes = group.nodes
    links = group.links
    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-580.0, 0.0)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (360.0, 0.0)
    object_info = nodes.new("GeometryNodeObjectInfo")
    object_info.location = (-380.0, -180.0)
    object_info.transform_space = "ORIGINAL"
    object_info.inputs["Object"].default_value = source
    object_info.inputs["As Instance"].default_value = True
    rotation = nodes.new("GeometryNodeInputNamedAttribute")
    rotation.data_type = "FLOAT_VECTOR"
    rotation.location = (-360.0, 100.0)
    rotation.inputs["Name"].default_value = _FOLIAGE_ROTATION_ATTRIBUTE
    scale = nodes.new("GeometryNodeInputNamedAttribute")
    scale.data_type = "FLOAT_VECTOR"
    scale.location = (-360.0, 240.0)
    scale.inputs["Name"].default_value = _FOLIAGE_SCALE_ATTRIBUTE
    instance = nodes.new("GeometryNodeInstanceOnPoints")
    instance.location = (80.0, 0.0)

    links.new(group_input.outputs["Geometry"], instance.inputs["Points"])
    links.new(object_info.outputs["Geometry"], instance.inputs["Instance"])
    links.new(rotation.outputs["Attribute"], instance.inputs["Rotation"])
    links.new(scale.outputs["Attribute"], instance.inputs["Scale"])
    links.new(instance.outputs["Instances"], group_output.inputs["Geometry"])

    node_group_cache[source_key] = group
    return group


def create_foliage_instances_from_entry(
    entry: dict,
    mesh: bpy.types.Mesh,
    foliage_collection: bpy.types.Collection,
    foliage_source_collection: bpy.types.Collection,
    source_cache: dict[int, bpy.types.Object],
    node_group_cache: dict[int, bpy.types.NodeTree],
    location_scale: float,
) -> bpy.types.Object | None:
    """Represent an Unreal foliage component as one editable, instanced object.

    The gargoyle emits the cooked FMatrix placements as regular transforms.  A
    point mesh carries their positions/rotation/scale and Geometry Nodes keeps
    every visible tree, grass clump, or prop as an instance of the imported
    StaticMesh data-block instead of materializing thousands of objects.
    """
    props = entry.get("Properties", {})
    if not isinstance(props, dict):
        return None
    instance_transforms = props.get("PerInstanceSMData")
    if not isinstance(instance_transforms, (list, np.ndarray)) or not len(instance_transforms):
        return None

    component_loc = location_from_relative(
        props.get("RelativeLocation", {}), scale_factor=location_scale
    )
    component_rot = rotation_from_relative(props.get("RelativeRotation", {}))
    component_scale = scale_from_entry(props, entry)
    # Instance transforms are local to their component. Keep the component
    # transform on the object so attachments, later edits and nonuniform scale
    # compose once, without baking it into each point and applying it again.
    locations, rotations, scales = foliage_transform_arrays(instance_transforms, Matrix.Identity(4), location_scale)
    if not len(locations):
        return None

    component_name = entry.get("Name", "FoliageInstancedStaticMeshComponent")
    component_name = (
        component_name
        if isinstance(component_name, str) and component_name
        else "FoliageInstancedStaticMeshComponent"
    )
    # The component export name only identifies the implementation class.  Put
    # the referenced mesh in Blender's visible name so large foliage maps stay
    # navigable without selecting every generic component to inspect it.
    mesh_path = extract_static_mesh_game_path(props.get("StaticMesh", {}))
    mesh_label = mesh_path.rsplit("/", 1)[-1].split(".", 1)[0] if mesh_path else mesh.name
    component_suffix = component_name.rsplit("_", 1)[-1]
    foliage_name = (
        f"Foliage | {mesh_label} | {component_suffix}"
        if component_suffix.isdecimal()
        else f"Foliage | {mesh_label}"
    )
    points = bpy.data.meshes.new(f"{foliage_name}_Points")
    points.vertices.add(len(locations))
    points.vertices.foreach_set("co", locations.ravel())
    points.update()
    rotation_attribute = points.attributes.new(
        _FOLIAGE_ROTATION_ATTRIBUTE, "FLOAT_VECTOR", "POINT"
    )
    rotation_attribute.data.foreach_set(
        "vector", rotations.ravel()
    )
    scale_attribute = points.attributes.new(
        _FOLIAGE_SCALE_ATTRIBUTE, "FLOAT_VECTOR", "POINT"
    )
    scale_attribute.data.foreach_set(
        "vector", scales.ravel()
    )

    # Keep legacy attributes available to existing scripts and node setups.
    for name, values in (("sqex_foliage_rotation", rotations), ("sqex_foliage_scale", scales)):
        legacy_attribute = points.attributes.new(name, "FLOAT_VECTOR", "POINT")
        legacy_attribute.data.foreach_set("vector", values.ravel())

    foliage = bpy.data.objects.new(foliage_name, points)
    foliage.location = component_loc
    foliage.rotation_euler = component_rot
    foliage.scale = component_scale
    foliage["source_type"] = entry.get("SourceType") or entry.get("Type", "FoliageInstancedStaticMeshComponent")
    foliage["ue_component_name"] = foliage["sqex_component_name"] = component_name
    foliage["ue_foliage_instance_count"] = foliage["sqex_foliage_instance_count"] = len(locations)
    foliage["ue_foliage_instance_source"] = foliage["sqex_foliage_instance_source"] = props.get("FoliageInstanceSource", "bridge")
    if mesh.get("ue_virtual_path"):
        foliage["ue_virtual_path"] = mesh["ue_virtual_path"]
    foliage_collection.objects.link(foliage)
    modifier = foliage.modifiers.new("UE Foliage Instances", "NODES")
    modifier.node_group = _ensure_foliage_node_group(
        _ensure_foliage_source_object(mesh, foliage_source_collection, source_cache),
        node_group_cache,
    )
    return foliage


def create_package_skeletal_mesh_instance(
    asset: SkeletalMeshDatablocks,
    name: str,
    loc: Vector,
    rot: Euler,
    skeletal_collection: bpy.types.Collection,
    rel_scale: Vector,
    game_features: bool = True,
) -> bpy.types.Object:
    """Place a package SkeletalMesh using shared Mesh/Armature datablocks.

    The armature is the component root when available.  Its child mesh reuses
    the source's skin weights and group layout with its own Armature modifier.
    Both objects reuse the cached game asset's datablocks, mirroring static-mesh
    placement without a helper empty or collection-instance source.
    """
    armature_obj = None
    mesh_obj = None
    try:
        if asset.armature is not None:
            from ...core.blender.skeletons import FACE_FORWARD_PROPERTY, FACE_FORWARD_UNREAL

            armature_obj = bpy.data.objects.new(name, asset.armature)
            armature_obj[FACE_FORWARD_PROPERTY] = asset.armature.get(FACE_FORWARD_PROPERTY, FACE_FORWARD_UNREAL)
            armature_obj.location = loc
            armature_obj.rotation_mode = "XYZ"
            armature_obj.rotation_euler = rot
            armature_obj.scale = rel_scale
            skeletal_collection.objects.link(armature_obj)
            mesh_obj = bpy.data.objects.new(asset.virtual_path.rsplit("/", 1)[-1].split(".", 1)[0], asset.mesh)
            skeletal_collection.objects.link(mesh_obj)
            _bind_package_skeletal_mesh_object(
                mesh_obj,
                asset.skeletal_mesh,
                armature_obj,
                preserve_world_transform=False,
                shared_weights=asset.shared_weights,
                **({"game_features": False} if not game_features else {}),
            )
            root_obj = armature_obj
        else:
            mesh_obj = bpy.data.objects.new(asset.virtual_path.rsplit("/", 1)[-1].split(".", 1)[0], asset.mesh)
            mesh_obj.location = loc
            mesh_obj.rotation_mode = "XYZ"
            mesh_obj.rotation_euler = rot
            mesh_obj.scale = rel_scale
            skeletal_collection.objects.link(mesh_obj)
            # Preserve the skin groups even if the asset has no usable skeleton.
            _bind_package_skeletal_mesh_object(
                mesh_obj, asset.skeletal_mesh,
                shared_weights=asset.shared_weights,
                **({"game_features": False} if not game_features else {}),
            )
            root_obj = mesh_obj

        for obj in (root_obj, mesh_obj):
            obj["source_name"] = name
            obj["template_object_path"] = asset.virtual_path
        if armature_obj is not None:
            armature_obj["ue_skeleton_asset_path"] = armature_obj["sqex_skeleton_asset_path"] = (
                # Kingdom Hearts commonly stores the full reference skeleton
                # inline in a SkeletalMesh rather than in a linked USkeleton.
                # The mesh package is still a stable animation-source identity.
                asset.skeletal_mesh.get("skeletonPath") or asset.virtual_path
            )
            armature_obj["ue_skeletal_mesh_asset_path"] = armature_obj["sqex_skeletal_mesh_asset_path"] = asset.virtual_path
        mesh_obj["ue_skeletal_mesh_lod"] = mesh_obj["sqex_skeletal_mesh_lod"] = int(asset.skeletal_mesh.get("lodIndex", 0))
        mesh_obj["ue_normal_format"] = mesh_obj["sqex_normal_format"] = asset.skeletal_mesh.get("normalFormat") or ""
        mesh_obj["ue_linked_skeleton_path"] = mesh_obj["sqex_linked_skeleton_path"] = asset.skeletal_mesh.get("skeletonPath") or ""
        if game_features:
            _initialize_external_emissive_context(mesh_obj)
        return root_obj
    except Exception:
        if mesh_obj is not None:
            bpy.data.objects.remove(mesh_obj, do_unlink=True)
        if armature_obj is not None:
            bpy.data.objects.remove(armature_obj, do_unlink=True)
        raise


def collect_asset_names_for_import(data: list) -> tuple[set[str], set[str]]:
    static_asset_names: set[str] = set()
    skeletal_asset_names: set[str] = set()

    static_asset_names.update(collect_physics_root_fallback_asset_names(data).values())

    for entry in data:
        if not isinstance(entry, dict):
            continue

        t = entry.get("Type")
        if t in {
            "EndEnvironmentStaticMeshComponent", "StaticMeshComponent", "TresStaticMeshComponent", "EndStaticMeshComponent",
            "FoliageInstancedStaticMeshComponent",
            "InstancedStaticMeshComponent", "HierarchicalInstancedStaticMeshComponent",
        }:
            props = entry.get("Properties", {})
            static_mesh = props.get("StaticMesh", {})
            if isinstance(static_mesh, dict):
                asset_name = extract_static_mesh_name(static_mesh.get("ObjectName"))
                if asset_name:
                    static_asset_names.add(asset_name)
        elif t in _SKELETAL_COMPONENT_TYPES:
            asset_name, _template_object_path = extract_skeletal_mesh_name(entry)
            if asset_name:
                skeletal_asset_names.add(asset_name)

    return static_asset_names, skeletal_asset_names


def collect_package_static_mesh_paths_for_import(data: list, *, include_spline_meshes=False) -> set[str]:
    """Collect full StaticMesh object paths supplied by a package UMAP payload."""
    paths: set[str] = set()
    for entry in data:
        if not isinstance(entry, dict) or entry.get("Type") not in {
            "EndEnvironmentStaticMeshComponent", "StaticMeshComponent", "TresStaticMeshComponent", "EndStaticMeshComponent",
            "FoliageInstancedStaticMeshComponent",
            "InstancedStaticMeshComponent", "HierarchicalInstancedStaticMeshComponent",
        } | ({"SplineMeshComponent"} if include_spline_meshes else set()):
            continue
        props = entry.get("Properties", {})
        static_mesh = props.get("StaticMesh", {}) if isinstance(props, dict) else {}
        game_path = extract_static_mesh_game_path(static_mesh)
        if game_path:
            paths.add(game_path)
    return paths


def collect_package_skeletal_mesh_paths_for_import(data: list) -> set[str]:
    """Collect full SkeletalMesh object paths supplied by a package UMAP payload."""
    paths: set[str] = set()
    for entry in data:
        if not isinstance(entry, dict) or entry.get("Type") not in _SKELETAL_COMPONENT_TYPES:
            continue
        _asset_name, template_object_path = extract_skeletal_mesh_name(entry)
        if template_object_path:
            paths.add(template_object_path)
    return paths


def create_setpos_object_from_entry(
    entry: dict,
    lookup_name: str,
    parent_collection: bpy.types.Collection,
    location_scale: float,
) -> bpy.types.Object:
    props = entry.get("Properties", {})
    if not isinstance(props, dict):
        props = {}

    loc_dict = props.get("RelativeLocation", entry.get("RelativeLocation", {}))
    rot_dict = props.get("RelativeRotation", entry.get("RelativeRotation", {}))
    loc = location_from_relative(loc_dict, scale_factor=location_scale)
    rot = rotation_from_relative(rot_dict)
    rel_scale = scale_from_entry(props, entry)

    instance_name = _resolve_outer_name(entry)
    if not instance_name:
        component_name = entry.get("Name", "SceneComponent")
        instance_name = component_name if isinstance(component_name, str) and component_name else "SceneComponent"

    obj = create_mesh_empty(instance_name, loc, rot, parent_collection, scale=rel_scale)

    obj["source_name"] = instance_name
    obj["source_type"] = entry.get("Type", "")
    obj["setpos_lookup_name"] = lookup_name
    return obj


def create_layout_object_pack_object(
    key: str,
    value: dict,
    parent_collection: bpy.types.Collection,
    location_scale: float,
) -> bpy.types.Object:
    transform = value.get("Transform", {}) if isinstance(value, dict) else {}
    loc, rot, rel_scale = transform_location_rotation_scale(transform, scale_factor=location_scale)

    lookup_name = extract_setpos_lookup_name(key)
    obj = create_mesh_empty(key, loc, rot, parent_collection, scale=rel_scale)

    obj["source_name"] = key
    obj["source_type"] = "EndLayoutObjectPack"
    if isinstance(value, dict):
        if "TypeHash" in value:
            obj["layout_object_type_hash"] = value["TypeHash"]
        if "IndexToAppendParam" in value:
            obj["layout_object_index_to_append_param"] = value["IndexToAppendParam"]
    if lookup_name:
        obj["setpos_lookup_name"] = lookup_name
    return obj


def import_map_entries(
    data: list[dict],
    source_name: str,
    exposure_mult: float,
    attenuation_radius_mult: float,
    import_finite_fog: bool = False,
    location_scale: float = 0.01,
    always_cast_shadows: bool = False,
    static_mesh_resolver=None,
    skeletal_mesh_resolver=None,
    import_models: bool = True,
    import_lights: bool = True,
    import_reflection_probes: bool | None = None,
    target_collection: bpy.types.Collection | None = None,
    game_features: bool = True,
    component_initializer=None,
    parent_to_root: bool = True,
    import_point_lights: bool = True,
    import_spot_lights: bool = True,
    import_rect_lights: bool = True,
    import_directional_lights: bool = True,
    import_skylights: bool = True,
    import_height_fog: bool = True,
    color_lut_loader=None,
    light_texture_loader=None,
    light_profile=None,
    bake_light_parameters: bool = False,
    import_splines: bool | None = None,
    import_landscapes: bool = True,
    landscape_lod: int = 1,
    max_landscape_vertices: int = 2_000_000,
    landscape_layer_preview: bool = False,
    import_static_meshes: bool = True,
    import_foliage: bool = True,
    import_skeletal_meshes: bool = True,
    import_decals: bool = True,
    import_cameras: bool | None = None,
    import_helpers: bool | None = None,
    include_hidden_objects: bool = True,
    import_collision: bool = False,
    collision_mesh_resolver=None,
    decal_batch=None,
    niagara_importer=None,
) -> tuple[int, set[str]]:
    """Create requested Blender models and lights from package-decoded UMAP entries."""
    location_scale = _float_or_default(location_scale, 0.01)
    if import_cameras is None:
        import_cameras = import_models
    if import_helpers is None:
        import_helpers = import_models
    if import_splines is None:
        import_splines = import_models
    import_lights = import_lights and (import_point_lights or import_spot_lights or import_rect_lights or import_directional_lights or import_skylights)
    import_landscapes = import_models and import_landscapes
    if not isinstance(data, list):
        raise ValueError(strings.MESSAGE_PACKAGE_MAP_ENTRIES_MUST_BE_A_LIST_OF_OBJECTS)
    if import_models:
        data = assemblies.expand_prefabs(data)
    terrain_lod = landscape_lod
    if import_landscapes:
        terrain_lod, terrain_vertices = landscapes.plan_lod(data, landscape_lod, max_landscape_vertices)
        if terrain_lod != landscape_lod:
            print(f"[Landscape] {source_name}: using LOD {terrain_lod} instead of {landscape_lod} to fit {terrain_vertices:,} terrain vertices within the map budget.")

    def resolve_parent(props, component_objects, child_name="object", report_missing=True):
        return resolve_attach_parent_object(
            props, component_objects, child_name, report_missing, allow_scene_lookup=game_features,
        )

    # A spline-only import must keep all of its transform ancestors, including
    # mesh components whose geometry was disabled. Avoid importing unrelated
    # SceneComponents (and their unresolved mesh attachments) in that mode.
    spline_ancestor_ids = set()
    if import_splines:
        entries_by_key = {key: entry for entry in data if isinstance(entry, dict)
                          for key in _entry_component_reference_keys(entry)}
        for entry in data:
            if not isinstance(entry, dict) or (entry.get("Type") not in _SPLINE_COMPONENT_TYPES | {"SQEX_SplineRootComponent"}
                    and entry.get("SourceType") != "SQEX_SplineRootComponent"):
                continue
            current, visited = entry, {id(entry)}
            while current is not None:
                reference = (current.get("Properties") or {}).get("AttachParent")
                current = next((entries_by_key[key] for key in _object_reference_lookup_keys(reference)
                                if key in entries_by_key), None)
                if current is None or id(current) in visited:
                    break
                visited.add(id(current))
                spline_ancestor_ids.add(id(current))

    # Recognizing a helper class must not remove its transform from light-only
    # imports. Preserve required helper/capture frames without their visuals.
    light_helper_ancestor_ids = set()
    if (import_lights or import_height_fog) and not import_models:
        enabled_light_types = {kind for kind, enabled in (
            ("PointLightComponent", import_point_lights), ("SpotLightComponent", import_spot_lights),
            ("RectLightComponent", import_rect_lights), ("DirectionalLightComponent", import_directional_lights),
            ("SkyLightComponent", import_skylights)) if enabled}
        if import_height_fog:
            enabled_light_types.add("ExponentialHeightFogComponent")
        entries_by_key = {key: item for item in data if isinstance(item, dict)
                          for key in _entry_component_reference_keys(item)}
        for item in data:
            if not isinstance(item, dict) or item.get("Type") not in enabled_light_types:
                continue
            current, visited = item, {id(item)}
            while current is not None:
                reference = (current.get("Properties") or {}).get("AttachParent")
                current = next((entries_by_key[key] for key in _object_reference_lookup_keys(reference)
                                if key in entries_by_key), None)
                if current is None or id(current) in visited:
                    break
                visited.add(id(current))
                if current.get("Type") in {"ArrowComponent", "BillboardComponent"} | scene_captures.COMPONENT_TYPES:
                    light_helper_ancestor_ids.add(id(current))

    print(f"[Unreal Map Import] Decoded {len(data)} top-level entries from {source_name}.")

    physics_root_fallback_asset_names = (
        collect_physics_root_fallback_asset_names(data) if import_models else set()
    )

    mesh_entries = [entry for entry in data if isinstance(entry, dict)
                    and (include_hidden_objects or not isinstance(entry.get("Properties"), dict)
                         or (entry["Properties"].get("bVisible") is not False and entry["Properties"].get("bHiddenInGame") is not True))
                    and ((entry.get("Type") in _INSTANCED_COMPONENT_TYPES and import_foliage)
                         or (entry.get("Type") == "SplineMeshComponent" and import_splines)
                         or (entry.get("Type") not in _INSTANCED_COMPONENT_TYPES and entry.get("Type") != "SplineMeshComponent" and import_static_meshes))]
    static_asset_names = (collect_package_static_mesh_paths_for_import(mesh_entries, include_spline_meshes=import_splines)
                          if import_models or import_splines else set())
    static_asset_cache = {}
    if static_mesh_resolver is not None:
        for asset_name in sorted(static_asset_names, key=str.casefold):
            try:
                static_asset_cache[asset_name] = static_mesh_resolver(asset_name)
            except Exception as exc:
                static_asset_cache[asset_name] = None
                print(
                    f"[Unreal Map Import] ERROR: Game StaticMesh '{asset_name}' "
                    f"could not be imported: {exc}"
                )
    # Skeletal packages are substantially heavier than static component assets.
    # Build them on first placement below rather than all at once: maps such as
    # 2350-GOLDS_Gimmick reference dozens of unique rigs, and eager construction
    # delays all lights until the entire skeletal batch has completed.
    skeletal_asset_cache = {}
    non_renderable_skeletal_assets = set()

    parent_collection = None

    def ensure_root_collection() -> bpy.types.Collection:
        nonlocal parent_collection
        if parent_collection is None:
            parent_collection = target_collection or ensure_parent_collection_for_source(source_name)
        return parent_collection

    def ensure_static_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_Static")

    def ensure_foliage_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_Foliage")

    def ensure_foliage_source_collection() -> bpy.types.Collection:
        return ensure_child_collection(ensure_foliage_collection(), "__Sources")

    def ensure_skeletal_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_Skeletal")

    def ensure_splines_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_Splines")

    def ensure_collision_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_Collision")

    def ensure_lights_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_Lights")

    def ensure_setpos_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_SetPos")

    def ensure_layout_objects_collection() -> bpy.types.Collection:
        return ensure_typed_import_collection(ensure_root_collection(), "_LayoutObjects")

    created_count = 0
    missing_assets: set[str] = set()
    pending_parent_attaches: list[tuple[bpy.types.Object, dict, str]] = []
    pending_attaches: list[tuple[bpy.types.Object, dict, str]] = []
    pending_light_attaches: list[tuple[bpy.types.Object, dict, str]] = []
    pending_niagara = []
    component_objects: dict[str, bpy.types.Object] = {}
    actor_objects: dict[str, bpy.types.Object] = {}
    light_objects_by_outer: dict[str, list[bpy.types.Object]] = {}
    material_targets: dict[int, bpy.types.Object] = {}
    pending_material_parameter_lights: list[dict] = []
    pending_vector_parameters: list[tuple[int, dict]] = []
    map_mesh_objects: list[bpy.types.Object] = []
    imported_light_objects: list[bpy.types.Object] = []
    spline_records: list[tuple[dict, bpy.types.Object]] = []
    foliage_source_cache: dict[int, bpy.types.Object] = {}
    foliage_node_group_cache: dict[int, bpy.types.NodeTree] = {}
    if game_features and (import_models or import_helpers):
        if import_helpers:
            created_count += particles.create_niagara_empties_from_effect_json(
                data,
                source_name,
                location_scale=location_scale,
            )
        if import_models and worlds.create_world_from_level_data(data, source_name):
            created_count += 1
        if import_models and import_finite_fog:
            created_count += worlds.create_finite_fog_volume_from_level_data(
                data,
                source_name,
                location_scale=location_scale,
            )
    if import_reflection_probes is None:
        import_reflection_probes = import_models
    if import_reflection_probes:
        created_count += worlds.create_reflection_capture_probes(
            data,
            source_name,
            location_scale=location_scale,
            include_box_reflection_captures=True,
        )

    if import_cameras:
        created_count += post_process.import_camera_regions(
            data, source_name, location_scale, rotation_from_relative, color_lut_loader)

    # Create non-skeletal components first.  Deferred attachment resolution below
    # preserves parent/socket relationships even when a light targets a rig that
    # is materialized in the following skeletal pass.
    ordered_entries = [
        (index, entry) for index, entry in enumerate(data)
        if not isinstance(entry, dict) or entry.get("Type") not in _SKELETAL_COMPONENT_TYPES
    ] + [
        (index, entry) for index, entry in enumerate(data)
        if isinstance(entry, dict) and entry.get("Type") in _SKELETAL_COMPONENT_TYPES
    ]
    for entry_index, entry in ordered_entries:
        if not isinstance(entry, dict):
            continue

        props_for_visibility = entry.get("Properties") or {}
        if (not include_hidden_objects and isinstance(props_for_visibility, dict)
                and (props_for_visibility.get("bVisible") is False or props_for_visibility.get("bHiddenInGame") is True)):
            continue
        t = entry.get("Type")
        alias = {"HbkPointLightComponent": "PointLightComponent", "HbkSpotLightComponent": "SpotLightComponent",
                 "HbkRectLightComponent": "RectLightComponent", "HbkDecalComponent": "DecalComponent"}.get(t)
        if alias:
            entry = {**entry, "Type": alias, "SourceType": entry.get("SourceType", t)}
            t = alias

        if niagara_importer is not None and t == "NiagaraComponent":
            props = props_for_visibility
            if not isinstance(props, dict) or not props.get("Asset"):
                continue
            name = _resolve_outer_name(entry) or entry.get("Name") or "Niagara"
            if error := entry.get("NiagaraPlacementError"):
                print(f"[Niagara Map] {name}: {error}")
                continue
            collection = ensure_typed_import_collection(ensure_root_collection(), "_Niagara")
            anchor = create_mesh_empty(
                name, location_from_relative(props.get("RelativeLocation", {}), location_scale),
                rotation_from_relative(props.get("RelativeRotation", {})), collection,
                scale=scale_from_entry(props, entry),
            )
            anchor["source_name"] = name
            anchor["source_type"] = entry.get("SourceType") or t
            register_component_object(component_objects, entry, anchor)
            if isinstance(props.get("AttachParent"), dict) and props["AttachParent"]:
                attachment_props = {key: props[key] for key in (
                    "AttachParent", "AttachSocketName", "RelativeLocation", "RelativeRotation", "RelativeScale3D",
                ) if key in props}
                anchor["ue_niagara_pending_attachment"] = json.dumps((attachment_props, location_scale))
                bpy.context.scene["ue_pending_niagara_parents"] = True
            pending_niagara.append((entry, collection, anchor))

        elif import_models and import_collision and t in {"CollisionAssetComponent", "BodySetup"}:
            metadata = entry.get("BodySetup")
            props = entry.get("Properties") or {}
            name = _resolve_outer_name(entry) or entry.get("Name") or "Collision"
            preview = None
            native = entry.get("CollisionGeometry") or {}
            mesh = (collision_mesh_resolver(native["ObjectPath"])
                    if collision_mesh_resolver is not None and native.get("ObjectPath") else None)
            if mesh is None and not isinstance(metadata, dict):
                if entry.get("BodySetupError"):
                    print(f"[Collision] {entry.get('Name')}: {entry['BodySetupError']}")
                continue
            collection = ensure_collision_collection()
            if mesh is not None:
                preview = collision.create_collision_mesh(mesh, name, collection, entry)
            else:
                preview = collision.create_body_setup_empty(metadata, name, collection, location_scale)
            # Keep placement separate from the bounds offset/size, so authored
            # nonuniform scales and deferred attachment transforms stay intact.
            placement = create_mesh_empty(
                name, location_from_relative(props.get("RelativeLocation", {}), location_scale),
                rotation_from_relative(props.get("RelativeRotation", {})), collection,
                scale=scale_from_entry(props, entry),
            )
            placement["source_type"] = entry.get("SourceType") or t
            preview.parent = placement
            asset = props.get("CollisionAsset") or {}
            if isinstance(asset, dict):
                preview["ue_collision_asset_path"] = asset.get("ObjectPath") or ""
            register_component_object(component_objects, entry, placement)
            if component_initializer is not None:
                component_initializer(placement, entry)
            if props.get("AttachParent"):
                pending_parent_attaches.append((placement, props, name))
            map_mesh_objects.append(placement)
            created_count += 2

        elif import_models and import_foliage and t in _INSTANCED_COMPONENT_TYPES:
            props = entry.get("Properties", {})
            props = props if isinstance(props, dict) else {}
            static_mesh = props.get("StaticMesh", {})
            asset_key = extract_static_mesh_game_path(static_mesh)
            asset = static_asset_cache.get(asset_key) if asset_key else None
            component_name = entry.get("Name", "FoliageInstancedStaticMeshComponent")
            component_name = (
                component_name
                if isinstance(component_name, str) and component_name
                else "FoliageInstancedStaticMeshComponent"
            )
            if asset is None:
                if asset_key:
                    missing_assets.add(asset_key)
                print(
                    f"[Unreal Map Import]   Foliage component '{component_name}' "
                    "has no importable StaticMesh; skipping its instances."
                )
                continue

            foliage = create_foliage_instances_from_entry(
                entry,
                asset,
                ensure_foliage_collection(),
                ensure_foliage_source_collection(),
                foliage_source_cache,
                foliage_node_group_cache,
                location_scale,
            )
            if foliage is None:
                print(
                    f"[Unreal Map Import]   Foliage component '{component_name}' "
                    "has no decoded instance transforms; skipping it."
                )
                continue

            register_component_object(component_objects, entry, foliage)
            if component_initializer is not None:
                component_initializer(foliage, entry)
            _register_actor_object(actor_objects, _resolve_outer_name(entry) or component_name, foliage)
            register_override_material_targets(material_targets, props, foliage)
            map_mesh_objects.append(foliage)
            if props.get("AttachSocketName"):
                pending_attaches.append((foliage, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((foliage, props, component_name))
            created_count += int(foliage.get("sqex_foliage_instance_count", 0))

        elif import_models and import_static_meshes and t in {"EndEnvironmentStaticMeshComponent", "StaticMeshComponent", "TresStaticMeshComponent", "EndStaticMeshComponent"}:
            props = entry.get("Properties", {})
            if not isinstance(props, dict):
                props = {}
            static_mesh = props.get("StaticMesh", {})
            object_name_str = static_mesh.get("ObjectName") if isinstance(static_mesh, dict) else None

            asset_name = extract_static_mesh_name(object_name_str)
            game_asset_path = extract_static_mesh_game_path(static_mesh)
            asset_key = game_asset_path
            rel_loc = props.get("RelativeLocation", {})
            rel_rot = props.get("RelativeRotation", {})
            rel_scale = scale_from_entry(props, entry)
            loc = location_from_relative(rel_loc, scale_factor=location_scale)
            rot = rotation_from_relative(rel_rot)

            is_primitive = (game_asset_path or "").lower().startswith("/engine/basicshapes/")
            static_collection = (ensure_typed_import_collection(ensure_root_collection(), "_Primitives")
                                 if is_primitive else ensure_static_collection())

            attach_socket = props.get("AttachSocketName")
            has_attach_socket = bool(attach_socket)
            component_name = entry.get("Name", "StaticMeshComponent")
            component_name = (
                component_name
                if isinstance(component_name, str) and component_name
                else "StaticMeshComponent"
            )
            attach_name = _resolve_outer_name(entry) or asset_name or component_name
            asset = static_asset_cache.get(asset_key) if asset_key else None
            if not asset_name:
                fallback_asset_name = physics_root_fallback_asset_name_for_entry(
                    entry,
                    physics_root_fallback_asset_names,
                )
                if not fallback_asset_name:
                    print(
                        f"[Unreal Map Import]   Warning: StaticMesh entry has no parseable ObjectName "
                        f"for '{attach_name}' and no physics fallback - "
                        "using transform empty."
                    )
                    new_obj = create_mesh_empty(attach_name, loc, rot, static_collection, scale=rel_scale)
                    new_obj["source_name"] = attach_name
                    new_obj["source_type"] = t
                    new_obj["component_empty_reason"] = "no_static_mesh_attach_parent"
                else:
                    asset = static_asset_cache.get(fallback_asset_name)
                    if static_mesh_resolver is not None and asset is None:
                        try:
                            asset = static_mesh_resolver(fallback_asset_name)
                            static_asset_cache[fallback_asset_name] = asset
                        except Exception as exc:
                            static_asset_cache[fallback_asset_name] = None
                            print(
                                f"[Unreal Map Import] ERROR: Game StaticMesh "
                                f"'{fallback_asset_name}' could not be imported: {exc}"
                            )
                    if asset is not None:
                        new_obj = create_static_mesh_instance_from_datablock(
                            mesh=asset, name=attach_name, loc=loc, rot=rot,
                            static_collection=static_collection, rel_scale=rel_scale,
                            game_features=game_features,
                        )
                        new_obj["source_name"] = attach_name
                        new_obj["source_type"] = t
                        new_obj["physics_root_fallback_asset_name"] = fallback_asset_name
                        print(
                            f"[Unreal Map Import]   Warning: StaticMesh entry has no parseable ObjectName "
                            f"for '{attach_name}' - using physics fallback asset "
                            f"'{fallback_asset_name}' | "
                            f"loc=({loc.x:.3f},{loc.y:.3f},{loc.z:.3f})"
                        )
                    else:
                        missing_assets.add(fallback_asset_name)
                        new_obj = create_mesh_empty(attach_name, loc, rot, ensure_typed_import_collection(ensure_root_collection(), "_MissingAssets"), scale=rel_scale)
                        new_obj["source_name"] = attach_name
                        new_obj["source_type"] = t
                        new_obj["component_empty_reason"] = "missing_physics_root_fallback_asset"
                        new_obj["physics_root_fallback_asset_name"] = fallback_asset_name
                        print(
                            f"[Unreal Map Import]   Warning: StaticMesh entry has no parseable ObjectName "
                            f"and physics fallback asset is missing "
                            f"for '{attach_name}': '{fallback_asset_name}' - using transform empty."
                        )
            elif asset is not None:
                new_obj = create_static_mesh_instance_from_datablock(
                    mesh=asset, name=attach_name, loc=loc, rot=rot,
                    static_collection=static_collection, rel_scale=rel_scale,
                    game_features=game_features,
                )
            else:
                missing_assets.add(asset_key or asset_name)
                placeholder_name = attach_name
                new_obj = create_mesh_empty(placeholder_name, loc, rot, ensure_typed_import_collection(ensure_root_collection(), "_MissingAssets"), scale=rel_scale)
                print(
                    f"[Unreal Map Import]   StaticMesh fallback empty '{placeholder_name}' | "
                    f"loc=({loc.x:.3f},{loc.y:.3f},{loc.z:.3f})"
                )

            if attach_socket:
                pending_attaches.append((new_obj, props, attach_socket))
                attach_socket = None

            new_obj["source_type"] = entry.get("SourceType") or t
            if props.get("DestructionPreview"):
                new_obj["ue_destruction_preview"] = props["DestructionPreview"]
                if props.get("RestTransforms"):
                    new_obj["ue_rest_transforms"] = json.dumps(props["RestTransforms"], separators=(",", ":"))
            if new_obj["source_type"] == "EndStaticMeshComponent":
                # Most authored Rebirth minigame meshes are hidden until game
                # logic enables them. Keep their geometry editable without
                # making those template defaults visible in a static scene.
                hidden = props.get("bVisible") is False or props.get("bHiddenInGame") is True
                new_obj.hide_render = hidden
                new_obj.hide_set(hidden)
            register_component_object(component_objects, entry, new_obj)
            if component_initializer is not None:
                component_initializer(new_obj, entry)
            _register_actor_object(actor_objects, attach_name, new_obj)
            register_override_material_targets(material_targets, props, new_obj)
            map_mesh_objects.append(new_obj)

            if props.get("AttachParent") and not has_attach_socket:
                parent_obj = resolve_parent(
                    props,
                    component_objects,
                    attach_name,
                    report_missing=False,
                )
                if parent_obj is not None:
                    apply_deferred_object_parent(
                        new_obj,
                        props,
                        parent_obj,
                        location_scale,
                    )
                else:
                    pending_parent_attaches.append((new_obj, props, attach_name))

            # AttachSocketName resolves after all components exist (package rigs expose sockets as bones).
            created_count += 1

        elif import_models and import_skeletal_meshes and t in _SKELETAL_COMPONENT_TYPES:
            skeletal_collection = ensure_skeletal_collection()

            props = entry.get("Properties", {})
            loc_dict = props.get("RelativeLocation", entry.get("RelativeLocation", {}))
            rot_dict = props.get("RelativeRotation", entry.get("RelativeRotation", {}))
            rel_scale = scale_from_entry(props, entry)
            loc = location_from_relative(loc_dict, scale_factor=location_scale)
            rot = rotation_from_relative(rot_dict)

            asset_name, template_object_path = extract_skeletal_mesh_name(entry)

            outer_name = _resolve_outer_name(entry)
            if not outer_name:
                comp_name = entry.get("Name", "SkeletalMeshComponent")
                outer_name = comp_name if isinstance(comp_name, str) else "SkeletalMeshComponent"
            instance_name = outer_name

            asset_key = template_object_path
            asset = skeletal_asset_cache.get(asset_key) if asset_key else None
            if asset_key and asset_key not in skeletal_asset_cache and skeletal_mesh_resolver is not None:
                try:
                    asset = skeletal_mesh_resolver(asset_key)
                    skeletal_asset_cache[asset_key] = asset
                except Exception as exc:
                    skeletal_asset_cache[asset_key] = None
                    bridge_message = getattr(exc, "bridge_message", str(exc)).casefold()
                    if "has no importable" in bridge_message and "lod" in bridge_message:
                        non_renderable_skeletal_assets.add(asset_key)
                        print(
                            f"[Unreal Map Import] Skipping renderless SkeletalMesh "
                            f"'{asset_key}' (the package has no renderable LOD)."
                        )
                    else:
                        print(
                            f"[Unreal Map Import] ERROR: Game SkeletalMesh '{asset_key}' "
                            f"could not be imported: {exc}"
                        )

            if isinstance(asset, SkeletalMeshDatablocks):
                obj = create_package_skeletal_mesh_instance(
                    asset=asset,
                    name=instance_name,
                    loc=loc,
                    rot=rot,
                    skeletal_collection=skeletal_collection,
                    rel_scale=rel_scale,
                    game_features=game_features,
                )
                print(
                    f"[Unreal Map Import]   SkeletalMesh '{instance_name}' "
                    f"(asset lookup: '{asset_name}', "
                    f"template: '{template_object_path}') | "
                    f"loc=({loc.x:.3f},{loc.y:.3f},{loc.z:.3f})"
                )
            else:
                if asset_key and asset_key not in non_renderable_skeletal_assets:
                    missing_assets.add(asset_key)
                obj = create_mesh_empty(instance_name, loc, rot, ensure_typed_import_collection(ensure_root_collection(), "_MissingAssets") if asset_key and asset_key not in non_renderable_skeletal_assets else skeletal_collection, scale=rel_scale)
                obj["source_name"] = instance_name
                if template_object_path:
                    obj["template_object_path"] = template_object_path
                print(
                    f"[Unreal Map Import]   SkeletalMesh empty '{instance_name}' | "
                    f"loc=({loc.x:.3f},{loc.y:.3f},{loc.z:.3f})  "
                    f"rot=({math.degrees(rot.x):.2f},{math.degrees(rot.y):.2f},{math.degrees(rot.z):.2f}) deg"
                )

            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            _register_actor_object(actor_objects, instance_name, obj)
            map_mesh_objects.append(obj)

            attach_socket = props.get("AttachSocketName")
            if attach_socket:
                pending_attaches.append((obj, props, attach_socket))
            elif props.get("AttachParent"):
                parent_obj = resolve_parent(
                    props,
                    component_objects,
                    instance_name,
                    report_missing=False,
                )
                if parent_obj is not None:
                    apply_deferred_object_parent(
                        obj,
                        props,
                        parent_obj,
                        location_scale,
                    )
                else:
                    pending_parent_attaches.append((obj, props, instance_name))

            created_count += 1

        elif import_splines and t in _SPLINE_COMPONENT_TYPES:
            props = entry.get("Properties") or {}
            actor_name = _resolve_outer_name(entry)
            component_name = entry.get("Name") or "Spline"
            instance_name = f"{actor_name} | {component_name}" if actor_name else component_name
            try:
                obj = splines.create_spline(entry, instance_name, ensure_splines_collection(), location_scale)
            except (TypeError, ValueError, KeyError) as exc:
                print(f"[Unreal Map Import] Spline '{instance_name}' could not be imported: {exc}")
                obj = None
            if obj is None:
                # A path with no authored curve can still carry the transform
                # of attached mesh spans or other component children.
                print(f"[Unreal Map Import] Spline '{instance_name}' has no usable points; retaining its transform.")
                obj = create_mesh_empty(instance_name, Vector((0, 0, 0)), Euler((0, 0, 0)), ensure_splines_collection())
            obj.location = location_from_relative(props.get("RelativeLocation", {}), scale_factor=location_scale)
            obj.rotation_euler = rotation_from_relative(props.get("RelativeRotation", {}))
            obj.scale = scale_from_entry(props, entry)
            obj["source_name"] = instance_name
            obj["source_type"] = entry.get("SourceType") or t
            splines.tag_brush_outline(obj, entry)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            _register_actor_object(actor_objects, actor_name or component_name, obj)
            map_mesh_objects.append(obj)
            spline_records.append((entry, obj))
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, instance_name))
            created_count += 1

        elif ((import_models and t == "TresRootComponent") or id(entry) in spline_ancestor_ids or
              id(entry) in light_helper_ancestor_ids or
              ((import_models or import_lights or import_splines) and
               (entry.get("SourceType") or t) == "SQEX_SplineRootComponent") or
              ((import_models or import_lights or import_cameras or import_helpers or niagara_importer is not None)
               and t == "SceneComponent" and entry.get("AttachmentParentOnly")) or
              ((import_models or import_lights) and t in _SPLINE_COMPONENT_TYPES) or
              (not game_features and (
                  (import_models or import_lights or import_cameras or import_helpers) and t == "SceneComponent"))):
            # KH event-pawn Blueprints put actor transforms on TresRootComponent; keep it as attach parent.
            props = entry.get("Properties", {})
            if not isinstance(props, dict):
                props = {}
            root_name = _resolve_outer_name(entry)
            if not root_name:
                component_name = entry.get("Name", "TresRoot")
                root_name = component_name if isinstance(component_name, str) else "TresRoot"
            loc = location_from_relative(
                props.get("RelativeLocation", entry.get("RelativeLocation", {})),
                scale_factor=location_scale,
            )
            rot = rotation_from_relative(
                props.get("RelativeRotation", entry.get("RelativeRotation", {}))
            )
            source_type = entry.get("SourceType") or t
            sqex_spline = source_type in {"SQEX_SplineComponent", "SQEX_SplineRootComponent"}
            # Ordinary SceneComponents also carry spline/brush transforms.
            # Keep these helpers beside their splines rather than treating
            # them as skeletal roots because they share this creation branch.
            spline_helper = sqex_spline or id(entry) in spline_ancestor_ids
            root_obj = create_mesh_empty(
                root_name,
                loc,
                rot,
                ensure_splines_collection() if spline_helper else ensure_skeletal_collection(),
                scale=scale_from_entry(props, entry),
            )
            root_obj["source_name"] = root_name
            root_obj["source_type"] = source_type
            if entry.get("Assembly"):
                root_obj["ue_prefab"] = assemblies.metadata(entry["Assembly"])
                if entry["Assembly"].get("Warning"):
                    print(f"[Prefab] {root_name}: {entry['Assembly']['Warning']}")
            if sqex_spline:
                root_obj["ue_sqex_spline_properties"] = json.dumps(props, ensure_ascii=False)
            register_component_object(component_objects, entry, root_obj)
            if component_initializer is not None:
                component_initializer(root_obj, entry)
            _register_actor_object(actor_objects, root_name, root_obj)
            if not game_features or entry.get("AttachmentParentOnly") or sqex_spline or id(entry) in spline_ancestor_ids or id(entry) in light_helper_ancestor_ids:
                map_mesh_objects.append(root_obj)
                if props.get("AttachParent"):
                    pending_parent_attaches.append((root_obj, props, root_name))
            created_count += 1

        elif import_helpers and t == "SceneComponent" and extract_setpos_lookup_name_from_entry(entry):
            lookup_name = extract_setpos_lookup_name_from_entry(entry)
            setpos_collection = ensure_setpos_collection()
            obj = create_setpos_object_from_entry(
                entry=entry,
                lookup_name=lookup_name or "",
                parent_collection=setpos_collection,
                location_scale=location_scale,
            )

            register_component_object(component_objects, entry, obj)
            _register_actor_object(actor_objects, _resolve_outer_name(entry) or obj.name, obj)

            props = entry.get("Properties", {})
            if not isinstance(props, dict):
                props = {}
            if props.get("AttachParent"):
                parent_obj = resolve_parent(
                    props,
                    component_objects,
                    obj.name,
                    report_missing=False,
                )
                if parent_obj is not None:
                    apply_deferred_object_parent(
                        obj,
                        props,
                        parent_obj,
                        location_scale,
                    )
                else:
                    pending_parent_attaches.append((obj, props, obj.name))

            created_count += 1

        elif import_helpers and t == "EndLayoutObjectPack":
            layout_collection = ensure_layout_objects_collection()
            pack_created_count = 0
            for key, value in iter_layout_object_pack_objects(entry):
                lookup_name = extract_setpos_lookup_name(key)
                obj = create_layout_object_pack_object(
                    key=key,
                    value=value,
                    parent_collection=layout_collection,
                    location_scale=location_scale,
                )
                _register_actor_object(actor_objects, key, obj)
                pack_created_count += 1

            created_count += pack_created_count

        elif import_landscapes and t == "LandscapeComponent":
            props = entry.get("Properties") or {}
            info = entry.get("Landscape") or {}
            name = entry.get("Name") or "Landscape"
            try:
                if light_texture_loader is None or not hasattr(light_texture_loader, "landscape_mesh"):
                    raise ValueError(strings.MESSAGE_TERRAIN_NEEDS_A_MOUNTED_PACKAGE_SESSION_LOOSE_JSON_ALONE_HAS_N)
                payload = light_texture_loader.landscape_mesh(info, terrain_lod)
                terrain_collection = ensure_typed_import_collection(ensure_root_collection(), "_Terrain")
                terrain_collection["ue_landscape_requested_lod"] = landscape_lod
                terrain_collection["ue_landscape_planned_lod"] = terrain_lod
                terrain_collection["ue_landscape_vertex_budget"] = max_landscape_vertices
                obj = landscapes.create_terrain(name, payload, terrain_collection, location_scale, landscape_layer_preview)
            except Exception as exc:
                missing_assets.add(info.get("objectPath") or name)
                print(f"[Landscape ERROR] {info.get('objectPath') or name}: {exc}")
                continue
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            obj["source_type"] = "LandscapeComponent"
            if props.get("bVisible") is False or props.get("bHiddenInGame") is True:
                obj.hide_render = True; obj.hide_set(True)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif import_helpers and t == "ArrowComponent":
            props = entry.get("Properties") or {}
            name = _resolve_light_name(entry, "Arrow")
            collection = ensure_typed_import_collection(ensure_root_collection(), "_Arrows")
            obj, display = arrows.create_arrow(name, props, collection, location_scale)
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            obj["source_type"] = entry.get("SourceType", t)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
                component_initializer(display, entry)
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif import_helpers and t == "BillboardComponent":
            props = entry.get("Properties") or {}
            name = _resolve_light_name(entry, "Billboard")
            collection = ensure_typed_import_collection(ensure_root_collection(), "_Billboards")
            obj, sprite = billboards.create_billboard(name, props, collection, location_scale, light_texture_loader)
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            obj["source_type"] = entry.get("SourceType", t)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
                if sprite is not None:
                    component_initializer(sprite, entry)
                    sprite["ue_receives_decals"] = False
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif ((import_models and import_decals and t == "DecalComponent") or
                                (import_cameras and t in ({"CameraComponent", "CineCameraComponent"} | scene_captures.COMPONENT_TYPES))):
            props = entry.get("Properties") or {}
            name = _resolve_light_name(entry, t.removesuffix("Component"))
            collection = ensure_typed_import_collection(ensure_root_collection(), "_Decals" if t == "DecalComponent" else "_SceneCaptures" if t in scene_captures.COMPONENT_TYPES else "_Cameras")
            if t == "DecalComponent":
                obj = decals.create_decal_object(name, props, collection, location_scale, light_texture_loader)
                if decal_batch is not None:
                    decal_batch.append(obj)
            elif t in scene_captures.COMPONENT_TYPES:
                outer = entry.get("Outer") or {}
                outer_path = decals.reference_path(outer)
                if not outer_path and isinstance(outer, dict):
                    outer_path = decals.reference_path(outer.get("ObjectName"))
                obj = scene_captures.create_capture_camera(name, props, collection, location_scale,
                    source_id=str(getattr(light_texture_loader, "cache_namespace", "")),
                    component_path=outer_path + "." + str(entry.get("Name", "")) if outer_path else "",
                    map_path=source_name)
            else:
                obj = cameras.create_camera_object(name, props, collection, location_scale, cine=t == "CineCameraComponent")
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            obj["source_type"] = entry.get("SourceType", t)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif import_helpers and t in {"TextRenderComponent", "EndTextRenderComponent"}:
            props = entry.get("Properties") or {}
            name = _resolve_light_name(entry, "TextRender")
            obj = text_render.create_text_object(name, props, ensure_typed_import_collection(ensure_root_collection(), "_Text"), location_scale)
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif import_height_fog and t == "ExponentialHeightFogComponent":
            props = entry.get("Properties") or {}
            # Rebirth's ContextA dialect is handled by its existing finite fog
            # importer. Do not create a second stock-UE volume for that entry.
            if game_features and props.get("ContextA"):
                continue
            name = _resolve_light_name(entry, "HeightFog")
            obj = height_fog.create_height_fog(name, props,
                ensure_typed_import_collection(ensure_root_collection(), "_HeightFog"), location_scale)
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            obj["source_type"] = entry.get("SourceType", t)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif import_lights and import_skylights and t == "SkyLightComponent":
            props = entry.get("Properties") or {}
            name = _resolve_light_name(entry, "SkyLight")
            obj = skylights.create_skylight(name, props, ensure_child_collection(ensure_lights_collection(), f"{ensure_root_collection().name}_Skylights"), light_texture_loader, exposure_mult)
            obj.location = location_from_relative(props.get("RelativeLocation", {}), location_scale)
            obj.rotation_euler = component_rotation_from_relative(props.get("RelativeRotation", {}), obj)
            obj.scale = component_scale_from_entry(props, obj)
            obj["source_type"] = entry.get("SourceType", t)
            register_component_object(component_objects, entry, obj)
            if component_initializer is not None:
                component_initializer(obj, entry)
            map_mesh_objects.append(obj)
            if props.get("AttachSocketName"):
                pending_attaches.append((obj, props, props["AttachSocketName"]))
            elif props.get("AttachParent"):
                pending_parent_attaches.append((obj, props, name))
            created_count += 1

        elif import_lights and (
            (import_point_lights and t == "PointLightComponent") or
            (import_spot_lights and t == "SpotLightComponent") or
            (import_rect_lights and t == "RectLightComponent") or
            (import_directional_lights and t == "DirectionalLightComponent")
        ):
            light_suffix = {"PointLightComponent": "_PointLights", "SpotLightComponent": "_SpotLights",
                            "RectLightComponent": "_AreaLights", "DirectionalLightComponent": "_SunLights"}[t]
            lights_collection = ensure_child_collection(ensure_lights_collection(), f"{ensure_root_collection().name}{light_suffix}")

            props = entry.get("Properties", {})
            creator = {"PointLightComponent": create_point_light_from_entry,
                       "SpotLightComponent": create_spot_light_from_entry,
                       "RectLightComponent": create_rect_light_from_entry,
                       "DirectionalLightComponent": create_directional_light_from_entry}[t]
            light_name = _resolve_light_name(entry, t.removesuffix("Component"))
            attach_socket = props.get("AttachSocketName")
            attach_parent_obj = None if attach_socket else resolve_parent(
                props, component_objects, light_name, report_missing=False,
            )
            light_obj = creator(
                entry={**entry, '_ue_light_profile': light_profile or ('FF7' if game_features else 'UE4')},
                parent_collection=lights_collection,
                location_scale=location_scale,
                exposure_mult=exposure_mult,
                attenuation_radius_mult=attenuation_radius_mult,
                always_cast_shadows=always_cast_shadows,
                attach_parent_obj=attach_parent_obj,
            )
            lights.apply_source_texture(light_obj, light_texture_loader)
            light_obj["source_type"] = entry.get("SourceType") or t
            imported_light_objects.append(light_obj)
            register_component_object(component_objects, entry, light_obj)
            if component_initializer is not None:
                component_initializer(light_obj, entry)
            outer_name = _resolve_outer_name(entry)
            if outer_name:
                light_objects_by_outer.setdefault(outer_name, []).append(light_obj)
            if attach_socket:
                pending_attaches.append((light_obj, props, attach_socket))
            elif attach_parent_obj is None and props.get("AttachParent"):
                pending_light_attaches.append((light_obj, props, light_name))
            created_count += 1

        elif import_lights and t == "MaterialParameterLightPlacedComponent":
            pending_material_parameter_lights.append(entry)

        elif import_models and t == "MaterialInstanceDynamic":
            pending_vector_parameters.append((entry_index, entry))

        elif t in {"EndStreamingVolume", "MassiveEnvironmentComponent"}:
            # Handled by the package importer, which has direct access to mounted assets.
            continue

    if pending_parent_attaches:
        for child_obj, props, child_name in pending_parent_attaches:
            parent_obj = resolve_parent(
                props,
                component_objects,
                child_name,
                report_missing=True,
            )
            if parent_obj is not None:
                apply_deferred_object_parent(
                    child_obj,
                    props,
                    parent_obj,
                    location_scale,
                )

    if pending_attaches:
        print(
            f"[Unreal Map Import] Processing {len(pending_attaches)} deferred attach request(s) "
            f"for '{os.path.basename(source_name)}'."
        )
        for child_obj, props, attach_socket in pending_attaches:
            process_deferred_attach(
                child_obj, props, attach_socket, location_scale, component_objects,
                allow_scene_lookup=game_features,
            )

    if pending_light_attaches:
        for light_obj, props, light_name in pending_light_attaches:
            parent_obj = resolve_parent(
                props,
                component_objects,
                light_name,
                report_missing=True,
            )
            if parent_obj is not None:
                apply_deferred_light_parent(
                    light_obj,
                    props,
                    parent_obj,
                    location_scale,
                )

    # SQEX's legacy SplineInfo is authored in world coordinates even though
    # the spline is attached to a transformed root. Convert once, after the
    # full attachment chain exists, to avoid applying that root twice.
    splines.finalize_world_space_paths(map_mesh_objects)

    for entry in pending_material_parameter_lights:
        props = entry.get("Properties", {})
        outer_name = _resolve_outer_name(entry)
        targets: list[bpy.types.Object] = []
        actor_obj = actor_objects.get(outer_name)
        if actor_obj is not None:
            targets.append(actor_obj)
        targets.extend(light_objects_by_outer.get(outer_name, []))
        for target in targets:
            _apply_material_parameter_light_props(target, props, exposure_mult=exposure_mult)

    for export_index, entry in pending_vector_parameters:
        # Gargoyle actor lists are filtered, so their list offsets are not UE
        # export indices. Resolve the MID's owning component first.
        owner_keys = _object_reference_lookup_keys(entry.get("Outer", {}))
        target = next((component_objects[key] for key in owner_keys
                       if key in component_objects), None)
        if target is None:
            target = material_targets.get(export_index)
        if target is not None:
            _apply_vector_parameter_props(target, entry.get("Properties", {}))

    if import_splines:
        created_count += spline_meshes.group_mesh_spans(
            spline_records, map_mesh_objects, static_asset_cache, missing_assets,
            import_models=import_models, component_initializer=component_initializer,
        )

    _resolve_niagara_map_parents(bpy.context.scene, component_objects)
    if pending_niagara:
        bpy.context.view_layer.update()
        for entry, collection, anchor in pending_niagara:
            name = anchor.name
            if niagara_importer(entry, collection, anchor):
                created_count += 1
            if bpy.data.objects.get(name) is not None:
                map_mesh_objects.append(anchor)
        for collection in {row[1] for row in pending_niagara}:
            if not collection.objects and not collection.children:
                bpy.data.collections.remove(collection)

    if map_mesh_objects and parent_to_root:
        root = ensure_map_import_root(
            ensure_root_collection(), source_name, display_size=location_scale * 100.0,
        )
        parent_map_objects_to_root(root, map_mesh_objects)
    container_records = [entry for entry in data if isinstance(entry, dict) and entry.get("Type") == "SceneAssembly"]
    if container_records and (map_mesh_objects or target_collection is not None):
        root = ensure_map_import_root(ensure_root_collection(), source_name, display_size=location_scale * 100.0)
        root["ue_scene_assemblies"] = json.dumps(container_records, ensure_ascii=False, separators=(",", ":"))

    if bake_light_parameters and imported_light_objects:
        # Final transforms, inherited properties and MaterialParameterLight
        # overrides must be evaluated before freezing native light settings.
        from .light_rig import bake_static_light_parameters
        baked = bake_static_light_parameters(imported_light_objects)
        print(f"[Unreal Map Import] Baked parameters on {baked} static light(s).")

    if import_models and decal_batch is None:
        projected = decals.project_decals(map_mesh_objects)
        if projected:
            print(f"[Talisman Decal] Projected {projected} decal(s) onto receiver surfaces.")

    print(
        f"[Unreal Map Import] Finished '{os.path.basename(source_name)}' - "
        f"{created_count} item(s) created, {len(missing_assets)} missing asset(s)."
    )
    return created_count, missing_assets
