"""Read the Niagara placements authored in Rebirth character and effect packages."""

from __future__ import annotations

from base64 import b64decode
from binascii import Error as Base64Error
from dataclasses import dataclass
import math
from pathlib import PurePosixPath

import bpy
from mathutils import Matrix

from ....core.blender.skeletons import (
    FACE_FORWARD_BLENDER,
    FACE_FORWARD_PROPERTY,
    Y_FORWARD_ROTATION,
    _bones_from_gargoyle,
    _socket_local_matrix,
    ue_bone_transform_to_blender,
)
from ....formats.ue_map import cutscene_import, map_import
from ....formats.unreal_package.paths import _game_asset_path_to_virtual_uasset
from ....formats.unreal_package.session import BridgeRequestError
from ..profile import PROFILE
from .niagara import import_niagara_system


def _asset_path(reference):
    if isinstance(reference, dict):
        reference = reference.get("AssetPathName") or reference.get("ObjectPath") or reference.get("ObjectName")
    return _game_asset_path_to_virtual_uasset(reference, profile=PROFILE)


def _player_blueprint_path(mesh_path):
    """Rebirth's player Blueprint filename matches the character model's family directory."""
    path = PurePosixPath(mesh_path)
    content_root = PurePosixPath(PROFILE.mounted_content_root)
    try:
        parts = path.relative_to(content_root).parts
    except ValueError:
        return None
    if len(parts) < 5 or tuple(part.casefold() for part in parts[:2]) != ("character", "player"):
        return None
    family = parts[2]
    return content_root / "BluePrint" / "Character" / "Player" / (family + ".uasset")


@dataclass(frozen=True)
class _BoneRotationModifier:
    """Static rotation replacement authored on an AnimBP ModifyBone node."""

    bone_name: str
    rotation: dict[str, float]
    space: str  # "BCS_WorldSpace" or "BCS_ComponentSpace"
    alpha: float = 1.0


class _ResidentEffects(list):
    """Resident Niagara effect specs paired with static AnimBP bone rotation overrides."""

    def __init__(self, items=(), bone_modifiers=()):
        super().__init__(items)
        self.bone_modifiers = tuple(bone_modifiers)


def _anim_bone_rotation_modifiers(session, anim_class_ref):
    """Read static BMM_Replace rotation overrides from an AnimBlueprint's ModifyBone nodes."""
    if not isinstance(anim_class_ref, dict):
        return ()
    object_path = anim_class_ref.get("ObjectPath")
    if not isinstance(object_path, str) or "." not in object_path:
        return ()
    asset_path = _asset_path(anim_class_ref)
    if not asset_path:
        return ()
    package_path, class_name = object_path.rsplit(".", 1)
    cdo_path = f"{package_path}.Default__{class_name}"
    try:
        reply = session.request({
            "action": "generic_actor_template", "assetPath": asset_path, "objectPath": cdo_path,
        }, report_errors=False)
    except BridgeRequestError:
        return ()
    properties = ((reply.get("template") or {}).get("actor") or {}).get("Properties") or {}
    candidates = []
    for prop_name, node in properties.items():
        if not isinstance(node, dict) or "RotationMode" not in node:
            continue
        bone_ref = node.get("BoneToModify")
        bone_name = bone_ref.get("BoneName") if isinstance(bone_ref, dict) else None
        if not isinstance(bone_name, str) or not bone_name or bone_name == "None":
            continue
        if str(node.get("RotationMode") or "").split("::")[-1] != "BMM_Replace":
            continue
        space = str(node.get("RotationSpace") or "").split("::")[-1]
        if space not in {"BCS_WorldSpace", "BCS_ComponentSpace"}:
            continue
        alpha_type = str(node.get("AlphaInputType") or "Float").split("::")[-1]
        if alpha_type == "Float":
            raw_alpha = node.get("Alpha", 1.0)
            if not isinstance(raw_alpha, (int, float)) or not math.isfinite(raw_alpha):
                continue
            scale_bias = node.get("AlphaScaleBias") if isinstance(node.get("AlphaScaleBias"), dict) else {}
            alpha = float(raw_alpha) * float(scale_bias.get("Scale", 1.0)) + float(scale_bias.get("Bias", 0.0))
            alpha = max(0.0, min(1.0, alpha))
        elif alpha_type == "Bool":
            alpha = 1.0 if node.get("bAlphaBoolEnabled", False) else 0.0
        else:
            continue
        if alpha <= 1e-4:
            continue
        raw_rot = node.get("Rotation")
        if not isinstance(raw_rot, dict):
            raw_rot = {}
        try:
            rotation = {axis: float(raw_rot.get(axis, 0.0)) for axis in ("Pitch", "Yaw", "Roll")}
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(value) for value in rotation.values()):
            continue
        candidates.append((prop_name, _BoneRotationModifier(bone_name, rotation, space, alpha)))
    if not candidates:
        return ()
    exposed_nodes = set()
    try:
        cls_reply = session.request({
            "action": "generic_actor_template", "assetPath": asset_path, "objectPath": object_path,
        }, report_errors=False)
    except BridgeRequestError:
        cls_reply = {}
    cls_props = ((cls_reply.get("template") or {}).get("actor") or {}).get("Properties") or {}
    for entry in cls_props.get("EvaluateGraphExposedInputs") or ():
        if not isinstance(entry, dict):
            continue
        handler = entry.get("ValueHandlerNodeProperty")
        if isinstance(handler, dict):
            for name in handler.get("Path") or ():
                if isinstance(name, str):
                    exposed_nodes.add(name)
        for copy_record in entry.get("CopyRecords") or ():
            if isinstance(copy_record, dict) and isinstance(copy_record.get("DestPropertyName"), str):
                exposed_nodes.add(copy_record["DestPropertyName"])
    return tuple(modifier for prop_name, modifier in candidates if prop_name not in exposed_nodes)


def resident_effects(session, mesh_path):
    blueprint = _player_blueprint_path(mesh_path)
    if blueprint is None:
        return ()
    game_path = blueprint.relative_to(PROFILE.mounted_content_root).with_suffix("").as_posix()
    default_object = f"/Game/{game_path}.Default__{blueprint.stem}_C"
    try:
        reply = session.request({
            "action": "generic_actor_template", "assetPath": blueprint.as_posix(), "objectPath": default_object,
        }, report_errors=False)
    except BridgeRequestError:
        return ()
    template = reply.get("template") or {}
    properties = (template.get("actor") or {}).get("Properties") or {}
    anim_class = None
    mesh_component_path = (properties.get("Mesh") or {}).get("ObjectPath")
    if mesh_component_path:
        mesh_component = next(
            (component for component in template.get("components") or () if component.get("ObjectPath") == mesh_component_path),
            {},
        )
        mesh_props = mesh_component.get("Properties") or {}
        body_mesh = _asset_path(mesh_props.get("SkeletalMesh"))
        if body_mesh is None or body_mesh.casefold() != mesh_path.casefold():
            return ()
        anim_class = mesh_props.get("AnimClass")
    effects = []
    for record in properties.get("ResidentEffects") or ():
        if not isinstance(record, dict):
            continue
        params = record.get("m_NiagaraCreateParams") or {}
        if not params.get("m_bEnable"):
            continue
        asset_path = _asset_path((params.get("m_NiagaraParameterInfo") or {}).get("m_Template"))
        if asset_path:
            effects.append((asset_path, params))
    if not effects:
        return ()
    bone_modifiers = _anim_bone_rotation_modifiers(session, anim_class)
    return _ResidentEffects(effects, bone_modifiers)


def _bone_ue_bind_matrix(bones, bone_name, scale_factor, face_y_forward):
    """Compose one bone's raw Unreal rest frame before Blender's display bone roll."""
    index = next((index for index, bone in enumerate(bones) if bone["name"] == bone_name), -1)
    if index < 0:
        return None
    matrix = Matrix.Identity(4)
    while index >= 0:
        bone = bones[index]
        matrix = ue_bone_transform_to_blender(bone["translation"], bone["rotation"], scale_factor) @ matrix
        index = bone["parent_index"] if bone["parent_index"] is not None else -1
    return Y_FORWARD_ROTATION @ matrix if face_y_forward else matrix


def _bone_chain_names(bones, bone_name):
    """Return bone_name and all of its ancestor bone names up to the skeleton root."""
    index = next((index for index, bone in enumerate(bones) if bone["name"] == bone_name), -1)
    names = set()
    while index >= 0:
        bone = bones[index]
        names.add(bone["name"])
        index = bone["parent_index"] if bone["parent_index"] is not None else -1
    return names


def _socket_bind_matrix(skeleton, socket_name, scale_factor, face_y_forward):
    """Compose the socket's raw Unreal rest frame before Blender's display bone roll."""
    socket = next((item for item in skeleton.get("sockets", ()) if item.get("name") == socket_name), None)
    if socket is None:
        return None, None
    bones = _bones_from_gargoyle(skeleton)
    bone_name = socket.get("boneName")
    bone_matrix = _bone_ue_bind_matrix(bones, bone_name, scale_factor, face_y_forward)
    if bone_matrix is None:
        return None, None
    return bone_name, bone_matrix @ _socket_local_matrix(socket, scale_factor)


_EULER_MIDDLE_AXIS = {"XYZ": 1, "ZXY": 0, "YZX": 2}


def _apply_bone_rotation_modifier(owner, bones, modifier, scale_factor, face_y_forward):
    """Constrain a pose bone to its AnimBP ModifyBone BMM_Replace orientation."""
    if owner.type != "ARMATURE" or owner.pose is None:
        return False
    rest_bone = owner.data.bones.get(modifier.bone_name)
    pose_bone = owner.pose.bones.get(modifier.bone_name)
    if rest_bone is None or pose_bone is None:
        return False
    ue_bind = _bone_ue_bind_matrix(bones, modifier.bone_name, scale_factor, face_y_forward)
    if ue_bind is None:
        return False
    display_rot = ue_bind.to_3x3().inverted_safe() @ rest_bone.matrix_local.to_3x3()
    target_ue_rot = map_import.rotation_from_relative(modifier.rotation).to_matrix()
    if face_y_forward:
        target_ue_rot = Y_FORWARD_ROTATION.to_3x3() @ target_ue_rot
    target_bone_rot = target_ue_rot @ display_rot
    euler_order, target_euler = min(
        ((order, target_bone_rot.to_euler(order)) for order in ("XYZ", "ZXY", "YZX")),
        key=lambda item: abs(item[1][_EULER_MIDDLE_AXIS[item[0]]]),
    )
    constraint_name = f"UE ModifyBone ({modifier.bone_name})"
    constraint = pose_bone.constraints.get(constraint_name)
    if constraint is None or constraint.type != "LIMIT_ROTATION":
        constraint = pose_bone.constraints.new("LIMIT_ROTATION")
        constraint.name = constraint_name
    constraint.owner_space = "WORLD" if modifier.space == "BCS_WorldSpace" else "POSE"
    constraint.euler_order = euler_order
    constraint.use_limit_x = constraint.use_limit_y = constraint.use_limit_z = True
    constraint.min_x = constraint.max_x = target_euler.x
    constraint.min_y = constraint.max_y = target_euler.y
    constraint.min_z = constraint.max_z = target_euler.z
    constraint.influence = modifier.alpha
    return True


def _place_socket_anchor(anchor, owner, skeleton, socket_name, scale_factor, face_y_forward):
    bone_name, socket_matrix = _socket_bind_matrix(skeleton, socket_name, scale_factor, face_y_forward)
    if socket_matrix is None:
        return None
    bone = owner.data.bones.get(bone_name) if owner.type == "ARMATURE" else None
    if bone is not None:
        anchor.parent_type = "BONE"
        anchor.parent_bone = bone.name
        rest_tail = bone.matrix_local @ Matrix.Translation((0, bone.length, 0))
        socket_matrix = rest_tail.inverted_safe() @ socket_matrix
    anchor.matrix_basis = socket_matrix
    return bone_name


def _new_anchor(collection, name):
    anchor = bpy.data.objects.new(name, None)
    anchor.empty_display_type = "PLAIN_AXES"
    anchor.empty_display_size = 0.1
    collection.objects.link(anchor)
    return anchor


def _remove_anchor(anchor):
    action = anchor.animation_data.action if anchor.animation_data else None
    bpy.data.objects.remove(anchor, do_unlink=True)
    if action is not None and action.users == 0:
        bpy.data.actions.remove(action)


def _apply_effect(context, asset_path, session, collection, anchor, scale_factor, *,
                  fallback_assets=None, user_overrides=None, **timing):
    key = asset_path.casefold()
    failed_variants = fallback_assets.get(key, ()) if fallback_assets is not None else ()
    variant = tuple(sorted((user_overrides or {}).items()))
    if variant in failed_variants:
        _remove_anchor(anchor)
        return False
    try:
        result = import_niagara_system(
            context, asset_path, session, collection=collection, parent=anchor, scale_factor=scale_factor,
            user_overrides=user_overrides, mesh_fallback=not failed_variants, **timing,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"[Rebirth Niagara] Could not import '{asset_path}': {exc}")
        _remove_anchor(anchor)
        return False
    if result.used_fallback or not result.objects:
        _remove_anchor(anchor)
    if result.used_fallback and fallback_assets is not None:
        # Map fallback meshes have no per-placement transforms.
        fallback_assets.setdefault(key, set()).add(variant)
    for warning in result.warnings:
        print(f"[Rebirth Niagara] {asset_path}: {warning}")
    return bool(result.objects)


def import_resident_effects(context, asset_session, niagara_session, placements, scale_factor):
    """Place enabled Blueprint-resident effects on their authored attachment sockets."""
    skeletons = {}
    collected = 0
    for mesh_obj, rig, skeleton_path, effects in placements:
        owner = rig or mesh_obj
        collection = owner.users_collection[0] if owner.users_collection else context.collection
        bone_modifiers = getattr(effects, "bone_modifiers", ())
        applied_modifiers = set()
        for asset_path, params in effects:
            socket_name = params.get("m_SocketName")
            anchor = _new_anchor(collection, f"{owner.name}_{PurePosixPath(asset_path).stem}_Attachment")
            anchor.parent = owner
            if params.get("m_Attached") and socket_name and skeleton_path:
                if skeleton_path not in skeletons:
                    try:
                        skeletons[skeleton_path] = asset_session.skeleton_asset(skeleton_path)
                    except BridgeRequestError:
                        skeletons[skeleton_path] = {}
                skeleton = skeletons[skeleton_path]
                face_y_forward = owner.get(FACE_FORWARD_PROPERTY) == FACE_FORWARD_BLENDER
                attached_bone = _place_socket_anchor(anchor, owner, skeleton, socket_name, scale_factor, face_y_forward)
                if attached_bone and bone_modifiers and owner.type == "ARMATURE":
                    bones = _bones_from_gargoyle(skeleton)
                    chain = _bone_chain_names(bones, attached_bone)
                    updated = False
                    for modifier in bone_modifiers:
                        if modifier.bone_name in chain and modifier.bone_name not in applied_modifiers:
                            if _apply_bone_rotation_modifier(owner, bones, modifier, scale_factor, face_y_forward):
                                applied_modifiers.add(modifier.bone_name)
                                updated = True
                    if updated:
                        context.view_layer.update()
            offset = Matrix.LocRotScale(
                map_import.location_from_relative(params.get("m_LocationOffset") or {}, scale_factor),
                map_import.rotation_from_relative(params.get("m_RotationOffset") or {}),
                map_import.scale_from_relative(params.get("m_Scale") or {}),
            )
            anchor.matrix_basis = anchor.matrix_basis @ offset
            collected += _apply_effect(context, asset_path, niagara_session, collection, anchor, scale_factor)
    return collected


def import_map_effect(context, mounted_session, entry, collection, anchor, scale_factor,
                      fallback_assets, parameter_names):
    """Import one placed component using its resolved map attachment."""
    asset_path = _asset_path((entry.get("Properties") or {}).get("Asset"))
    if not asset_path:
        _remove_anchor(anchor)
        return False
    try:
        session = mounted_session()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"[Rebirth Niagara] Could not open the effects session: {exc}")
        _remove_anchor(anchor)
        return False
    overrides = None
    if store := entry.get("NiagaraOverrideStore"):
        from ....formats.niagara.compiler.rebirth_exposed_parameters import component_overrides

        try:
            overrides = component_overrides(b64decode(store, validate=True), parameter_names)
        except (Base64Error, TypeError, ValueError) as exc:
            print(f"[Rebirth Niagara] {anchor.name}: Could not read OverrideParameters: {exc}")
    return _apply_effect(context, asset_path, session, collection, anchor, scale_factor,
                         fallback_assets=fallback_assets, user_overrides=overrides)


def read_cutscene_effects(session, path):
    """Use the allowlisted cutscene effects sequence export (falls back to generic_sequence)."""
    try:
        reply = session.request({"action": "cutscene_effects", "assetPath": path}, report_errors=False)
    except BridgeRequestError as exc:
        if "unknown action" not in (exc.bridge_message or "").lower():
            return []
        try:
            reply = session.request({"action": "generic_sequence", "assetPath": path}, report_errors=False)
        except BridgeRequestError:
            return []
        except (OSError, RuntimeError, ValueError) as fallback_exc:
            print(f"[Rebirth Niagara] Could not read effect sequence '{path}': {fallback_exc}")
            return []
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"[Rebirth Niagara] Could not read effect sequence '{path}': {exc}")
        return []
    return reply.get("sequence", {}).get("exports") or []


def _sequence_item(data, reference):
    if not isinstance(reference, dict):
        return {}
    path = reference.get("ObjectPath")
    if not isinstance(path, str):
        return {}
    return cutscene_import.item_at_path(data, path) or {}


def _sections(data, track_paths, track_type, *section_keys):
    for path in track_paths:
        track = cutscene_import.item_at_path(data, path) or {}
        if track.get("Type") != track_type:
            continue
        properties = track.get("Properties") or {}
        references = next((properties[key] for key in section_keys if properties.get(key)), ())
        for reference in references:
            section = _sequence_item(data, reference).get("Properties") or {}
            if section.get("bIsActive", True):
                yield section


def _bounded_section(section, lower, upper):
    section_range = cutscene_import._unwrapped_value(section.get("SectionRange")) or {}
    start, end = cutscene_import._section_time_bounds(section)
    if isinstance(section_range, dict):
        if (section_range.get("LowerBound") or {}).get("Type") == "Open":
            start = None
        if (section_range.get("UpperBound") or {}).get("Type") == "Open":
            end = None
    return max(lower, start if start is not None else lower), min(upper, end if end is not None else upper)


def _channel_keys(channel):
    return {
        cutscene_import._unwrapped_value(time, 0): cutscene_import._unwrapped_value(value)
        for time, value in zip(channel.get("Times") or (), channel.get("Values") or ())
    }


def _effect_timing(data, track_paths, timing, auto_activate):
    """Combine the actor spawn gate and its component's Niagara activation keys."""
    # Values of Unreal's EParticleKey in the cooked particle channel.
    activate, deactivate, trigger = 0, 1, 2
    lower = timing.start_frame * timing.tick_num / timing.scene_fps
    upper = timing.end_frame * timing.tick_num / timing.scene_fps
    spawn_sections = list(_sections(data, track_paths, "MovieSceneSpawnTrack", "Sections"))
    particle_sections = list(_sections(data, track_paths, "MovieSceneParticleTrack", "ParticleSections", "Sections"))
    spawn_channels = []
    for section in spawn_sections:
        start, end = _bounded_section(section, lower, upper)
        channel = section.get("BoolCurve") or {}
        spawn_channels.append((start, end, bool(channel.get("DefaultValue", True)), _channel_keys(channel)))
    if not spawn_sections:
        spawn_channels.append((lower, upper, True, {}))

    particle_channels = []
    for section in particle_sections:
        start, end = _bounded_section(section, lower, upper)
        channel = section.get("ParticleKeys") or {}
        default = activate if auto_activate else deactivate
        particle_channels.append((start, end, channel.get("DefaultValue", default), _channel_keys(channel)))
    timeline = sorted({lower, upper, *(
        time for start, end, _, keys in (*spawn_channels, *particle_channels)
        for time in (start, end, *keys) if lower <= time <= upper
    )})

    def channel_value(channels, tick, absent):
        for start, end, default, keys in reversed(channels):
            if start <= tick < end:
                latest = max((key for key in keys if key <= tick), default=None)
                return keys[latest] if latest is not None else default
        return absent

    starts, stops = [], []
    was_active = False
    for tick in timeline:
        spawned = channel_value(spawn_channels, tick, False)
        particle = channel_value(particle_channels, tick, activate if auto_activate else deactivate)
        active = spawned and particle in (activate, trigger)
        triggered = active and any(
            start <= tick < end and keys.get(tick) == trigger for start, end, _, keys in particle_channels
        )
        frame = math.ceil(cutscene_import.ue_tick_to_frame(tick, timing.tick_num, timing.scene_fps) - 1e-6)
        if active and (not was_active or triggered):
            starts.append(frame)
        if was_active and not active:
            stops.append(frame)
        was_active = active
    return tuple(dict.fromkeys(starts)), tuple(dict.fromkeys(stops))


def _transform_from_spawnable(spawnable, scale_factor):
    transform = spawnable.get("SpawnTransform") or {}
    translation = transform.get("Translation") or {}
    rotation = transform.get("Rotation") or {}
    scale = transform.get("Scale3D") or {}
    return ue_bone_transform_to_blender(
        tuple(translation.get(axis, 0) for axis in "XYZ"),
        tuple(rotation.get(axis, 0) for axis in "XYZ") + (rotation.get("W", 1),),
        scale_factor,
        tuple(scale.get(axis, 1) for axis in "XYZ"),
    )


def _attachment_target(parent, socket_name):
    if not socket_name or socket_name == "None":
        return parent, "", Matrix.Identity(4)

    # Map imports and cutscene character imports can represent the same Unreal
    # socket as a bone or a bone-parented Empty.
    from .packages import _armature_from_object
    armature = _armature_from_object(parent)
    bone = map_import.find_bone_by_socket_name(armature, socket_name)
    if bone:
        from .animations import _display_corrections_for_armature
        return armature, bone, _display_corrections_for_armature(armature)[1]
    if armature is not None:
        for child in armature.children:
            if child.type != "EMPTY" or not child.get("sqex_socket_bone"):
                continue
            name, _, suffix = child.name.rpartition(".")
            name = name if suffix.isdigit() else child.name
            if name == socket_name or name.endswith("_" + socket_name):
                return child, "", Matrix.Identity(4)
    return parent, "", Matrix.Identity(4)


def _apply_attachment_sections(scene, scene_name, data, track_paths, timing, anchor):
    lower = timing.start_frame * timing.tick_num / timing.scene_fps
    upper = timing.end_frame * timing.tick_num / timing.scene_fps
    for section in _sections(data, track_paths, "EndCinemaAttachTrack", "ConstraintSections"):
        authored_name = section.get("AttachActorName")
        if not authored_name:
            continue
        actor_id = cutscene_import._actor_name_to_cid(authored_name, scene_name)
        parent = scene.objects.get(actor_id) or scene.objects.get(authored_name)
        if parent is None:
            parent = next((obj for obj in scene.objects if obj.get("source_name") == actor_id), None)
        if parent is None:
            continue
        start, end = _bounded_section(section, lower, upper)
        if start >= end:
            continue
        target, bone, inverse = _attachment_target(parent, section.get("AttachSocketName"))
        constraint = anchor.constraints.new("CHILD_OF")
        constraint.name = authored_name
        constraint.target = target
        constraint.subtarget = bone
        constraint.inverse_matrix = inverse
        if hasattr(constraint, "set_inverse_pending"):
            constraint.set_inverse_pending = False
        path = constraint.path_from_id("influence")
        for tick, value in ((lower - 1, 0.0), (start, 1.0), (end, 0.0)):
            constraint.influence = value
            anchor.keyframe_insert(data_path=path, frame=cutscene_import.ue_tick_to_frame(tick, timing.tick_num, timing.scene_fps))
        cutscene_import._set_constant_interp(anchor, path)


def import_cutscene_effects(context, session, data, scene_name, collection, scale_factor):
    """Import each bound Niagara spawnable at its Sequencer transform and activation frames."""
    scene = context.scene
    movie_scene = next((item.get("Properties") or {} for item in data if item.get("Type") == "MovieScene"), {})
    if not movie_scene:
        return 0
    timing = cutscene_import._extract_timing(data, cutscene_import._scene_fps(scene))
    bindings = cutscene_import._parse_obj_bindings(data)
    child_bindings = {}
    for possessable in movie_scene.get("Possessables") or ():
        child_bindings.setdefault(possessable.get("ParentGuid"), []).extend(bindings.get(possessable.get("Guid"), ()))
    fallback_assets = {}
    collected = 0
    for spawnable in movie_scene.get("Spawnables") or ():
        if not isinstance(spawnable, dict):
            continue
        anchor = None
        try:
            template = _sequence_item(data, spawnable.get("ObjectTemplate"))
            if template.get("Type") not in {"EndSequencerNiagaraActor", "EndNiagaraActor", "NiagaraActor"}:
                continue
            props = template.get("Properties") or {}
            component = _sequence_item(data, props.get("NiagaraComponent") or props.get("RootComponent"))
            component_props = component.get("Properties") or {}
            asset_path = _asset_path(props.get("ResourcePath")) or _asset_path(component_props.get("Asset"))
            if not asset_path:
                continue
            if () in fallback_assets.get(asset_path.casefold(), ()):
                continue
            guid = spawnable.get("Guid")
            tracks = bindings.get(guid, ())
            component_tracks = child_bindings.get(guid, ())
            starts, stops = _effect_timing(
                data, (*tracks, *component_tracks), timing, component_props.get("bAutoActivate", True),
            )
            if not starts:
                continue
            name = spawnable.get("Name") or PurePosixPath(asset_path).stem
            anchor = _new_anchor(collection, name)
            anchor.matrix_basis = _transform_from_spawnable(spawnable, scale_factor)
            if any(cutscene_import.get_transform_section(data, path) for path in tracks):
                _, slot, strip = cutscene_import._setup_action(anchor, "OBJECT", f"{name} Transform")
                cutscene_import._import_character_transform(
                    data, tracks, timing, anchor, strip, slot, scale_factor=scale_factor,
                )
            _apply_attachment_sections(scene, scene_name, data, tracks, timing, anchor)
        except Exception as exc:
            if anchor is not None:
                _remove_anchor(anchor)
            print(f"[Rebirth Niagara] Could not place spawnable '{spawnable.get('Name', '')}': {exc}")
            continue
        collected += _apply_effect(
            context, asset_path, session, collection, anchor, scale_factor,
            fallback_assets=fallback_assets, activation_frames=starts, deactivation_frames=stops,
        )
    return collected
