"""Shared, keyframeable owner execution state for cooked system VM."""

import math


ACTIVE = "Niagara Active"
ACTIVE_PATH = '["Niagara Active"]'


def deactivation_time(source):
    if "owner_activation_control" not in source:
        return None
    time = source["owner_activation_control"]
    if type(time) not in (int, float) or not math.isfinite(time) or time < 0:
        raise ValueError("Owner activation control requires a finite nonnegative deactivation time")
    return time


def animate(owner, scene, start, release=None):
    owner[ACTIVE] = 0
    owner.id_properties_ui(ACTIVE).update(min=0, max=1, soft_min=0, soft_max=1,
                                         description="Run the Niagara owner while this property is 1.")
    if start > scene.frame_start:
        owner.keyframe_insert(ACTIVE_PATH, frame=scene.frame_start)
    owner[ACTIVE] = 1
    owner.keyframe_insert(ACTIVE_PATH, frame=start)
    if release is not None:
        owner[ACTIVE] = 0
        owner.keyframe_insert(ACTIVE_PATH, frame=release)
    animation = owner.animation_data
    action = animation.action
    if hasattr(animation, "action_slot"):
        curves = [curve for layer in action.layers for strip in layer.strips
                  if (bag := strip.channelbag(animation.action_slot)) is not None for curve in bag.fcurves]
    else:
        curves = action.fcurves
    for curve in curves:
        if curve.data_path == ACTIVE_PATH:
            for key in curve.keyframe_points:
                key.interpolation = "CONSTANT"
    current = scene.frame_current_final
    owner[ACTIVE] = int(current >= start and (release is None or current < release))
