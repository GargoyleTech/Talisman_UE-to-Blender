"""Action channels, sampling and timing shared by all animation importers."""

from __future__ import annotations

import math
from bisect import bisect_left
from typing import Iterable

import bpy
import numpy as np
from mathutils import Quaternion, Vector

SKELETON_ASSET_PATH_PROPERTY = "sqex_skeleton_asset_path"
_INTERP_ENUM_CACHE: dict[str, int] | None = None


def _interp_enum_value(identifier: str) -> int | None:
    global _INTERP_ENUM_CACHE
    if _INTERP_ENUM_CACHE is None:
        try:
            items = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items
            _INTERP_ENUM_CACHE = {item.identifier: item.value for item in items}
        except Exception:
            _INTERP_ENUM_CACHE = {}
    return _INTERP_ENUM_CACHE.get(identifier)


def scene_fps(scene) -> float:
    """Effective frame rate, respecting a fractional fps_base."""
    return float(scene.render.fps) / float(scene.render.fps_base or 1.0)


def _selected_armature_skeleton_path(armature: bpy.types.Object) -> str | None:
    """Get the source Skeleton path recorded on a package armature."""
    direct_path = armature.get(SKELETON_ASSET_PATH_PROPERTY)
    if isinstance(direct_path, str) and direct_path.strip():
        return direct_path

    return None


def _vector(value: Iterable[float], fallback: tuple[float, float, float]) -> Vector:
    parts = tuple(float(part) for part in value)
    return Vector(parts[:3] if len(parts) >= 3 else fallback)


def _action_curves(action: bpy.types.Action, target: bpy.types.Object):
    """Return a curve factory for the action, plus the slot that owns the curves.

    Blender 4.4 moved an Action's curves into a slot/layer/strip channelbag and
    5.0 dropped the old ``Action.fcurves`` shortcut, so build the channelbag when
    the shortcut is gone.  The two collections name their group argument
    differently and both refuse positional arguments, hence the factory.
    """
    legacy = getattr(action, "fcurves", None)
    if legacy is not None:

        def new_curve(data_path, axis, group):
            return legacy.new(data_path, index=axis, action_group=group)

        return new_curve, None

    slot = action.slots.new(id_type=target.id_type, name=target.name)
    strip = action.layers.new("Layer").strips.new(type="KEYFRAME")
    curves = strip.channelbag(slot, ensure=True).fcurves

    def new_curve(data_path, axis, group):
        return curves.new(data_path, index=axis, group_name=group)

    return new_curve, slot


def _insert_keys(
    new_curve,
    bone_name: str,
    data_path: str,
    values,
    source_frames,
    frame_scale: float,
    start_frame: float,
) -> int:
    if values is None or len(values) == 0:
        return 0
    val_arr = np.asarray(values, dtype=np.float64)
    if val_arr.ndim != 2 or val_arr.shape[0] == 0:
        return 0
    dimensions = val_arr.shape[1]
    if source_frames is None or len(source_frames) == 0:
        frame_arr = np.zeros(val_arr.shape[0], dtype=np.float64)
    else:
        frame_arr = np.asarray(source_frames, dtype=np.float64)
    count = min(val_arr.shape[0], frame_arr.shape[0])
    if count <= 0:
        return 0
    val_arr = val_arr[:count]
    scaled_frames = (start_frame + frame_arr[:count] * frame_scale).astype(np.float32, copy=False)
    const_interp = _interp_enum_value("CONSTANT")
    linear_interp = _interp_enum_value("LINEAR")
    linear_buf = (
        np.full(count, linear_interp, dtype=np.int32)
        if linear_interp is not None and count > 1
        else None
    )
    co_buf = np.empty((count, 2), dtype=np.float32) if count > 1 else None
    if co_buf is not None:
        co_buf[:, 0] = scaled_frames
    first_frame = float(scaled_frames[0])
    total_keys = 0
    for axis in range(dimensions):
        # ACL clips are uniformly sampled, but a channel can still be constant
        # for its whole duration.  Retaining its per-sample copies adds work to
        # Blender without changing evaluation.
        col = val_arr[:, axis]
        first_value = float(col[0])
        if count == 1:
            is_constant = True
        else:
            tol = 1e-6 + 1e-7 * np.maximum(np.abs(col), abs(first_value))
            is_constant = bool(np.all(np.abs(col - first_value) <= tol))
        curve = new_curve(data_path, axis, bone_name)
        points = curve.keyframe_points
        if is_constant:
            points.add(1)
            points.foreach_set("co", (first_frame, first_value))
            if const_interp is not None:
                points.foreach_set("interpolation", (const_interp,))
            else:
                points[0].interpolation = "CONSTANT"
            total_keys += 1
        else:
            points.add(count)
            co_buf[:, 1] = col
            points.foreach_set("co", co_buf.ravel())
            if linear_buf is not None:
                points.foreach_set("interpolation", linear_buf)
            else:
                for point in points:
                    point.interpolation = "LINEAR"
            total_keys += count
        curve.update()
    return total_keys


def _key_times(values: list, frames: list[float], num_frames: int) -> list[float]:
    if not values:
        return []
    if len(frames) == len(values):
        return [float(frame) for frame in frames]
    if len(values) == 1:
        return [0.0]
    last_frame = max(1, num_frames - 1)
    return [index * last_frame / (len(values) - 1) for index in range(len(values))]


def _vector_sampler(values: list, frames: list[float], default: Vector):
    """Convert channel values once and sample them with a binary lookup."""
    if not values:
        return lambda _frame: default.copy()
    keys = [_vector(value, tuple(default)) for value in values]

    def sample(frame: float) -> Vector:
        index = bisect_left(frames, frame)
        if index <= 0:
            return keys[0]
        if index >= len(keys):
            return keys[-1]
        span = frames[index] - frames[index - 1]
        fraction = 0.0 if span <= 0 else (frame - frames[index - 1]) / span
        return keys[index - 1].lerp(keys[index], fraction)

    return sample


def _ue_quaternion_sampler(
    values: list,
    frames: list[float],
    default: tuple[float, float, float, float],
):
    """Convert quaternion keys once and sample them with a binary lookup."""

    def as_ue_quaternion(value) -> Quaternion:
        parts = tuple(float(part) for part in value)
        if len(parts) < 4:
            parts = default
        return Quaternion((parts[3], parts[0], parts[1], parts[2]))

    if not values:
        return lambda _frame: default
    keys = [as_ue_quaternion(value) for value in values]

    def sample(frame: float) -> tuple[float, float, float, float]:
        index = bisect_left(frames, frame)
        if index <= 0:
            result = keys[0]
        elif index >= len(keys):
            result = keys[-1]
        else:
            span = frames[index] - frames[index - 1]
            fraction = 0.0 if span <= 0 else (frame - frames[index - 1]) / span
            result = keys[index - 1].slerp(keys[index], fraction)
        return (result.x, result.y, result.z, result.w)

    return sample
