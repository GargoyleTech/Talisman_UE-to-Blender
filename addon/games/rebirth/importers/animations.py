"""Search and apply Rebirth animation sequences to a selected package armature."""

from __future__ import annotations

from ....language import strings

import math
from typing import Iterable

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from ....core.blender.animation import (
    _selected_armature_skeleton_path, _vector, _action_curves, _insert_keys,
    _key_times, _vector_sampler, _ue_quaternion_sampler,
)
from . import packages as game_packages
from ....core.blender import skeletons as skeleton_importer
from ... import package_browser
from ...conventional_animation import make_animation_importer
from ..profile import PROFILE


_ANIMATION_BROWSER = package_browser.make_state(
    strings.LABEL_COMPATIBLE_ANIMSEQUENCE_ASSETS,
    initial_directory="End/Content",
    file_icon="ARMATURE_DATA",
)


def _search_matching_animations(_self, _context, edit_text):
    return game_packages._search_virtual_animations(_self, _context, edit_text)


def _ue_location(value: Iterable[float]) -> Vector:
    """Centimetres in UE's left-handed frame to metres in Blender's."""
    location = _vector(value, (0.0, 0.0, 0.0)) * 0.01
    location.y = -location.y
    return location


def _quaternion(value: Iterable[float]) -> Quaternion:
    parts = tuple(float(part) for part in value)
    if len(parts) < 4:
        return Quaternion((1.0, 0.0, 0.0, 0.0))
    # CUE4Parse serializes FQuat as UE X/Y/Z/W.  This is the same mirror
    # conversion used for the imported Skeleton's bind transforms.
    result = Quaternion((parts[3], -parts[0], parts[1], -parts[2]))
    result.normalize()
    return result


# Constant change-of-basis matching skeleton/importer.py's bone framing (90 deg roll).
DISPLAY_CORRECTION = Matrix((
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, -1.0, 0.0),
    (-1.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
))
DISPLAY_CORRECTION_INVERSE = DISPLAY_CORRECTION.inverted()

# Pre-fix "UNREAL" rigs skipped the extra roll but still remapped X to Y.
# Keep their correction for saved scenes; new preserved rigs use source axes.
LEGACY_PRESERVED_AXIS_CORRECTION = Matrix((
    (0.0, 1.0, 0.0, 0.0),
    (-1.0, 0.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
))
PRESERVED_AXIS_CORRECTION = Matrix.Identity(4)
PRESERVED_AXIS_CORRECTION_INVERSE = PRESERVED_AXIS_CORRECTION.inverted()

# Root track ("Trans") carries world placement without the bone display roll, and its
# neutral rest rotation is 120 deg about UE (-1, 1, -1)/sqrt(3). Undo the roll (-90 deg Y)
# then cancel the rest rotation (+90 deg X) so static root tracks have identity pose basis.
ROOT_TRACK_CORRECTION = (
    Matrix.Rotation(math.radians(-90.0), 4, "Y")
    @ Matrix.Rotation(math.radians(90.0), 4, "X")
)
ROOT_DISPLAY_CORRECTION = DISPLAY_CORRECTION @ ROOT_TRACK_CORRECTION
# Carry the same physical root-track adjustment into the unmodified source
# frame, so switching bone axes does not rotate the animated character.
PRESERVED_ROOT_DISPLAY_CORRECTION = (
    ROOT_DISPLAY_CORRECTION @ DISPLAY_CORRECTION_INVERSE
)

# Largest per-element difference tolerated between a bone's rest matrix and the
# bind pose the clip was authored against.  Connected bones nudge a parent's tail
# onto the child head, so an exact match is not expected.
REST_CONVENTION_TOLERANCE = 0.01


def _rest_local_matrix(bone: bpy.types.Bone) -> Matrix:
    if bone.parent is None:
        return bone.matrix_local.copy()
    return bone.parent.matrix_local.inverted_safe() @ bone.matrix_local


def _quat_mul_left_np(a: Quaternion, q: np.ndarray) -> np.ndarray:
    """Multiply scalar quaternion a (w,x,y,z) on the left of (N, 4) array q."""
    aw, ax, ay, az = float(a.w), float(a.x), float(a.y), float(a.z)
    qw, qx, qy, qz = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    out = np.empty_like(q)
    out[:, 0] = aw * qw - ax * qx - ay * qy - az * qz
    out[:, 1] = aw * qx + ax * qw + ay * qz - az * qy
    out[:, 2] = aw * qy - ax * qz + ay * qw + az * qx
    out[:, 3] = aw * qz + ax * qy - ay * qx + az * qw
    return out


def _quat_mul_right_np(q: np.ndarray, b: Quaternion) -> np.ndarray:
    """Multiply (N, 4) array q by scalar quaternion b (w,x,y,z) on the right."""
    bw, bx, by, bz = float(b.w), float(b.x), float(b.y), float(b.z)
    qw, qx, qy, qz = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    out = np.empty_like(q)
    out[:, 0] = qw * bw - qx * bx - qy * by - qz * bz
    out[:, 1] = qw * bx + qx * bw + qy * bz - qz * by
    out[:, 2] = qw * by - qx * bz + qy * bw + qz * bx
    out[:, 3] = qw * bz + qx * by - qy * bx + qz * bw
    return out


def _blender_basis_values_rigid_np(
        t_ue: np.ndarray,
        r_ue: np.ndarray,
        basis_prefix: Matrix,
        display_target: Matrix,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized equivalent of _blender_basis_values for unit-scale rigid tracks."""
    n = t_ue.shape[0]
    t_bl = np.empty((n, 3), dtype=np.float64)
    t_bl[:, 0] = t_ue[:, 0] * 0.01
    t_bl[:, 1] = t_ue[:, 1] * -0.01
    t_bl[:, 2] = t_ue[:, 2] * 0.01
    r_p = np.array(basis_prefix.to_3x3(), dtype=np.float64)
    p_p = np.array(basis_prefix.translation, dtype=np.float64)
    translations = t_bl @ r_p.T + p_p

    q_bl = np.empty((n, 4), dtype=np.float64)
    q_bl[:, 0] = r_ue[:, 3]
    q_bl[:, 1] = -r_ue[:, 0]
    q_bl[:, 2] = r_ue[:, 1]
    q_bl[:, 3] = -r_ue[:, 2]
    norms = np.linalg.norm(q_bl, axis=1, keepdims=True)
    zero_mask = (norms[:, 0] <= 1e-12)
    if np.any(zero_mask):
        q_bl[zero_mask] = (1.0, 0.0, 0.0, 0.0)
        norms[zero_mask] = 1.0
    q_bl /= norms

    q_p = basis_prefix.to_quaternion()
    q_d = display_target.to_quaternion()
    rotations = _quat_mul_right_np(_quat_mul_left_np(q_p, q_bl), q_d)
    r_norms = np.linalg.norm(rotations, axis=1, keepdims=True)
    r_norms = np.where(r_norms > 1e-12, r_norms, 1.0)
    rotations /= r_norms

    scales = np.ones((n, 3), dtype=np.float64)
    return translations, rotations, scales


def _blender_basis_values(
        translation: Iterable[float],
        rotation: Iterable[float],
        scale: Iterable[float],
        basis_prefix: Matrix,
        display_target: Matrix,
) -> tuple[Vector, Quaternion, Vector]:
    """Convert a UE local track transform into this add-on's bone display basis.

    Write ``L`` for a parent-relative UE transform carried into Blender axes and
    ``D`` for :data:`DISPLAY_CORRECTION`.  A package bone's rest matrix is
    ``B_bind @ D`` and its posed matrix must be ``B_anim @ D``, so the
    parent-relative rest is ``D^-1 @ L_bind @ D``, the parent-relative pose is
    ``D^-1 @ L_anim @ D``, and

        matrix_basis = (D^-1 @ L_bind @ D)^-1 @ (D^-1 @ L_anim @ D)
                     = D^-1 @ L_bind^-1 @ L_anim @ D

    which is what this returns.  The same expression covers root bones, where
    both rest and pose instead pick up the importer's -Y-forward rotation and it
    cancels between them.

    Without conjugating by ``D``, the UE delta gets applied in the display frame
    rather than being carried into it, leaving poses that look plausible in
    scale but are rotated by ~100 degrees.
    """
    source_matrix = Matrix.LocRotScale(
        _ue_location(translation),
        _quaternion(rotation),
        _vector(scale, (1.0, 1.0, 1.0)),
    )
    basis = basis_prefix @ source_matrix @ display_target
    return basis.decompose()


def _display_corrections_for_armature(
        armature: bpy.types.Object,
) -> tuple[Matrix, Matrix, Matrix]:
    """Return the bone-frame corrections recorded on a package armature.

    Armatures created before axis ordering was recorded use the established
    Blender-oriented display roll.  That is also the safe fallback for rigs
    made elsewhere, whose bone frame cannot be inferred reliably.
    """
    if skeleton_importer.preserves_source_bone_axes(armature):
        return (
            PRESERVED_AXIS_CORRECTION,
            PRESERVED_AXIS_CORRECTION_INVERSE,
            PRESERVED_ROOT_DISPLAY_CORRECTION,
        )
    if armature.get(skeleton_importer.AXIS_ORDER_PROPERTY) == skeleton_importer.AXIS_ORDER_UNREAL:
        legacy = LEGACY_PRESERVED_AXIS_CORRECTION
        return legacy, legacy.inverted(), legacy @ ROOT_TRACK_CORRECTION
    return (
        DISPLAY_CORRECTION,
        DISPLAY_CORRECTION_INVERSE,
        ROOT_DISPLAY_CORRECTION,
    )


def _rest_convention_error(
        bone: bpy.types.Bone,
        bind_matrix: Matrix,
        forward_rotation: Matrix,
        display_correction: Matrix = DISPLAY_CORRECTION,
) -> float:
    """How far this bone's rest pose is from the UE bind pose the clip assumes.

    Large values mean the armature was not built by this add-on's package
    importer, so the keys will land somewhere other than the animation intends.

    A root bone's rest is measured against the armature origin rather than a
    parent, so it also carries the importer's forward-axis rotation -- hence
    ``forward_rotation``.  Checking roots matters: the root is the one bone whose
    rest and animated frames are not related by ``DISPLAY_CORRECTION`` alone.
    """
    display_correction_inverse = display_correction.inverted_safe()
    rest = _rest_local_matrix(bone)
    if bone.parent is None:
        expected = forward_rotation @ bind_matrix @ display_correction
    else:
        expected = (
            display_correction_inverse @ bind_matrix @ display_correction
        )
    return max(abs(a - b) for row_a, row_b in zip(expected, rest) for a, b in zip(row_a, row_b))


def import_animation_asset(
        armature: bpy.types.Object,
        virtual_path: str,
        animation: dict,
        *,
        start_frame: float = 1.0,
        replace_current_action: bool = False,
        use_fake_user: bool = False,
        scene=None,
) -> tuple[bpy.types.Action, int, int, int, float]:
    """Create a tagged Action from one decoded package AnimSequence.

    This is deliberately independent of an operator so package cutscenes can
    load their own missing clips while the manual animation button retains the
    same conversion path.
    """
    if armature.type != 'ARMATURE':
        raise ValueError(strings.MESSAGE_ANIMATION_TARGETS_MUST_BE_ARMATURE_OBJECTS)
    skeleton_path = _selected_armature_skeleton_path(armature)
    if not skeleton_path:
        raise ValueError(strings.MESSAGE_HAS_NO_REBIRTH_SKELETON_SOURCE.format(name=(armature.name)))
    scene = scene or bpy.context.scene
    source_fps = float(animation.get("framesPerSecond") or 0.0)
    if source_fps <= 0.0:
        source_fps = 30.0
    scene_fps = scene.render.fps / scene.render.fps_base
    frame_scale = scene_fps / source_fps
    action_name = f"{armature.name} | {animation.get('name') or virtual_path.rsplit('/', 1)[-1]}"
    action = bpy.data.actions.new(action_name)
    action.use_fake_user = use_fake_user
    new_curve, action_slot = _action_curves(action, armature)
    action["sqex_animation_virtual_path"] = virtual_path
    action["sqex_skeleton_asset_path"] = skeleton_path
    action["sqex_axis_order"] = armature.get(
        skeleton_importer.AXIS_ORDER_PROPERTY,
        skeleton_importer.AXIS_ORDER_BLENDER,
    )
    action["ff7r_source_fps"] = source_fps
    action["ff7r_source_duration"] = float(animation.get("duration") or 0.0)

    keyed_bones = 0
    skipped_bones = 0
    key_count = 0
    worst_rest_error = 0.0
    forward_rotation = (
        skeleton_importer.Y_FORWARD_ROTATION
        if skeleton_importer.armature_face_forward(armature) == skeleton_importer.FACE_FORWARD_BLENDER
        else Matrix.Identity(4)
    )
    display_correction, display_correction_inverse, root_display_correction = (
        _display_corrections_for_armature(armature)
    )
    num_frames = int(animation.get("numFrames") or 1)
    for track in animation.get("tracks") or []:
        bone_name = track.get("boneName")
        bone = armature.data.bones.get(bone_name) if bone_name else None
        if bone is None:
            skipped_bones += 1
            continue
        raw_t = track.get("translations")
        raw_r = track.get("rotations")
        raw_s = track.get("scales")
        bind_t_raw = track.get("bindTranslation")
        bind_r_raw = track.get("bindRotation")
        bind_s_raw = track.get("bindScale")
        bind_translation = (
            Vector((float(bind_t_raw[0]), float(bind_t_raw[1]), float(bind_t_raw[2])))
            if bind_t_raw is not None and len(bind_t_raw) >= 3
            else Vector((0.0, 0.0, 0.0))
        )
        bind_rotation = (
            (float(bind_r_raw[0]), float(bind_r_raw[1]), float(bind_r_raw[2]), float(bind_r_raw[3]))
            if bind_r_raw is not None and len(bind_r_raw) >= 4
            else (0.0, 0.0, 0.0, 1.0)
        )
        bind_scale = (
            Vector((float(bind_s_raw[0]), float(bind_s_raw[1]), float(bind_s_raw[2])))
            if bind_s_raw is not None and len(bind_s_raw) >= 3
            else Vector((1.0, 1.0, 1.0))
        )
        bind_matrix = Matrix.LocRotScale(
            _ue_location(bind_translation), _quaternion(bind_rotation), bind_scale
        )
        basis_prefix = display_correction_inverse @ bind_matrix.inverted_safe()
        display_target = (
            root_display_correction if bone.parent is None else display_correction
        )

        # Fast vectorized path when T/R/S share uniform sample frames (all Rebirth ACL clips).
        uniform = bool(track.get("_uniformFrames"))
        t_arr = r_arr = s_arr = source_frames = None
        if uniform and raw_t is not None and raw_r is not None and raw_s is not None and len(raw_t) > 0:
            t_arr = np.asarray(raw_t, dtype=np.float64)
            r_arr = np.asarray(raw_r, dtype=np.float64)
            s_arr = np.asarray(raw_s, dtype=np.float64)
            source_frames = track.get("translationFrames")
            if source_frames is None or len(source_frames) != len(t_arr):
                source_frames = np.arange(len(t_arr), dtype=np.float64)
        else:
            source_translations = list(raw_t) if raw_t is not None and len(raw_t) > 0 else []
            source_rotations = list(raw_r) if raw_r is not None and len(raw_r) > 0 else []
            source_scales = list(raw_s) if raw_s is not None and len(raw_s) > 0 else []
            raw_tf = track.get("translationFrames")
            raw_rf = track.get("rotationFrames")
            raw_sf = track.get("scaleFrames")
            translation_frames = _key_times(
                source_translations, list(raw_tf) if raw_tf is not None and len(raw_tf) > 0 else [], num_frames
            )
            rotation_frames = _key_times(
                source_rotations, list(raw_rf) if raw_rf is not None and len(raw_rf) > 0 else [], num_frames
            )
            scale_frames = _key_times(
                source_scales, list(raw_sf) if raw_sf is not None and len(raw_sf) > 0 else [], num_frames
            )
            if (source_translations and len(source_translations) == len(source_rotations) == len(source_scales)
                    and translation_frames == rotation_frames == scale_frames):
                uniform = True
                t_arr = np.asarray(source_translations, dtype=np.float64)
                r_arr = np.asarray(source_rotations, dtype=np.float64)
                s_arr = np.asarray(source_scales, dtype=np.float64)
                source_frames = translation_frames
            else:
                source_frames = sorted(set(translation_frames + rotation_frames + scale_frames))
                if not source_frames:
                    continue

        worst_rest_error = max(worst_rest_error, _rest_convention_error(
            bone,
            bind_matrix,
            forward_rotation,
            display_correction,
        ))
        unit_bind_scale = (
            abs(bind_scale.x - 1.0) <= 1e-6
            and abs(bind_scale.y - 1.0) <= 1e-6
            and abs(bind_scale.z - 1.0) <= 1e-6
        )
        if (uniform and unit_bind_scale
                and t_arr.ndim == 2 and t_arr.shape[1] == 3
                and r_arr.ndim == 2 and r_arr.shape[1] == 4
                and s_arr.ndim == 2 and s_arr.shape[1] == 3
                and bool(np.all(np.abs(s_arr - 1.0) <= 1e-6))):
            translations, rotations, scales = _blender_basis_values_rigid_np(
                t_arr, r_arr, basis_prefix, display_target
            )
        elif uniform:
            bases = [
                _blender_basis_values(t_row, r_row, s_row, basis_prefix, display_target)
                for t_row, r_row, s_row in zip(t_arr.tolist(), r_arr.tolist(), s_arr.tolist())
            ]
            translations = [tuple(basis[0]) for basis in bases]
            rotations = [tuple(basis[1]) for basis in bases]
            scales = [tuple(basis[2]) for basis in bases]
        else:
            sample_translation = _vector_sampler(
                source_translations, translation_frames, bind_translation
            )
            sample_rotation = _ue_quaternion_sampler(
                source_rotations, rotation_frames, bind_rotation
            )
            sample_scale = _vector_sampler(source_scales, scale_frames, bind_scale)
            bases = [
                _blender_basis_values(
                    sample_translation(frame),
                    sample_rotation(frame),
                    sample_scale(frame),
                    basis_prefix,
                    display_target,
                )
                for frame in source_frames
            ]
            translations = [tuple(basis[0]) for basis in bases]
            rotations = [tuple(basis[1]) for basis in bases]
            scales = [tuple(basis[2]) for basis in bases]
        path = f'pose.bones["{bone.name}"]'
        key_count += _insert_keys(new_curve, bone.name, path + ".location", translations,
                                  source_frames, frame_scale, start_frame)
        key_count += _insert_keys(new_curve, bone.name, path + ".rotation_quaternion", rotations,
                                  source_frames, frame_scale, start_frame)
        key_count += _insert_keys(new_curve, bone.name, path + ".scale", scales,
                                  source_frames, frame_scale, start_frame)
        keyed_bones += 1

    if not key_count:
        bpy.data.actions.remove(action)
        raise ValueError(strings.MESSAGE_NO_ANIMATION_TRACKS_MATCHED_BONES_ON_THE_SELECTED_ARMATURE)
    action.frame_start = start_frame
    action.frame_end = start_frame + max(0.0, float(animation.get("duration") or 0.0) * scene_fps)
    if replace_current_action:
        animation_data = armature.animation_data_create()
        animation_data.action = action
        if action_slot is not None:
            animation_data.action_slot = action_slot
    return action, keyed_bones, key_count, skipped_bones, worst_rest_error


def _configured_paths(context):
    preferences = game_packages._preferences(context)
    if preferences is None:
        raise RuntimeError(strings.MESSAGE_THE_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
    return PROFILE.paths_from_preferences(preferences, bpy.path.abspath)


def _compatible_paths(context, armature):
    skeleton_path = _selected_armature_skeleton_path(armature)
    if not skeleton_path:
        raise ValueError(strings.MESSAGE_THE_SELECTED_ARMATURE_HAS_NO_PACKAGE_SKELETON_SOURCE_IMPORT_A)
    paths = _configured_paths(context)
    return game_packages.refresh_animation_index(
        paths.install_root, paths.oodle_dll, paths.usmap_path, skeleton_path,
        profile=PROFILE, aes_key=paths.aes_key,
    )


FF7R_REBIRTH_OT_apply_animation_game_packages = make_animation_importer(
    class_name="FF7R_REBIRTH_OT_apply_animation_game_packages", module_name=__name__,
    bl_idname="object.ff7r_rebirth_apply_animation_game_packages", game_name=strings.LABEL_REBIRTH,
    profile=PROFILE, configured_paths=_configured_paths, compatible_paths=_compatible_paths,
    import_animation=import_animation_asset, browser=_ANIMATION_BROWSER,
    rest_tolerance=REST_CONVENTION_TOLERANCE,
)


CLASSES = (FF7R_REBIRTH_OT_apply_animation_game_packages,)
