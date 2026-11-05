"""Unreal directional helpers, preserving the component's attachment frame."""

from ...language import strings

import json
import math

import bpy
from mathutils import Matrix

from .lights import apply_component_visibility, bool_or_default, float_or_default


def create_arrow(name, props, collection, location_scale=0.01):
    props = {"ArrowColor": {"R": 255, "G": 0, "B": 0, "A": 255},
             "ArrowSize": 1., "ArrowLength": 80., "bHiddenInGame": True,
             "bIsScreenSizeScaled": False, "ScreenSize": .0025,
             "bTreatAsASprite": False, "bUseInEditorScaling": True,
             "bLightAttachment": False, **props}
    root = bpy.data.objects.new(name, None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = abs(location_scale) * 2
    collection.objects.link(root)
    root["ue_arrow"] = True
    # Preserve the audit's construction/network/native metadata as well as
    # settings that have no equivalent in Blender's Empty drawing system.
    root["ue_arrow_properties"] = json.dumps(props, ensure_ascii=False)
    for key, default in (("ArrowSize", 1.), ("ArrowLength", 80.), ("ScreenSize", .0025)):
        root["ue_" + key] = float_or_default(props.get(key), default)
    for key in ("bIsScreenSizeScaled", "bTreatAsASprite", "bUseInEditorScaling", "bLightAttachment"):
        root["ue_" + key] = bool_or_default(props.get(key))
    color = props.get("ArrowColor") or {}
    rgba = tuple(max(0., min(1., float_or_default(color.get(k), default) / 255.))
                 for k, default in zip("RGBA", (255., 0., 0., 255.)))
    root["ue_ArrowColor"] = list(rgba)
    root.color = rgba
    display = bpy.data.objects.new(name + " Arrow", None)
    collection.objects.link(display)
    display.empty_display_type = "SINGLE_ARROW"
    size = float_or_default(props.get("ArrowSize"), 1.)
    length = float_or_default(props.get("ArrowLength"), 80.)
    extent = size * length * location_scale
    # Empty display size has a positive RNA minimum. Zero extent must disappear
    # instead of being silently enlarged; signed lengths retain their direction.
    display.empty_display_size = max(abs(extent), .0001)
    display.rotation_euler.y = math.pi / 2 if extent >= 0 else -math.pi / 2
    display.color = rgba
    display["ue_arrow_display"] = True
    root["ue_arrow_display"] = display
    display["ue_arrow_component"] = root
    if root["ue_bLightAttachment"]:
        # UE ignores component scale for light-attached editor arrows only.
        # Keep that exception on the display, leaving attached children intact.
        parent = display.constraints.new("CHILD_OF")
        parent.name = "Arrow component transform without scale"
        parent.target = root
        parent.use_scale_x = parent.use_scale_y = parent.use_scale_z = False
        parent.inverse_matrix = Matrix.Identity(4)
        parent.set_inverse_pending = False
    else:
        display.parent = root
    apply_component_visibility(root, props)
    apply_component_visibility(display, props)
    if extent == 0:
        display.hide_viewport = True
    # Empties are viewport helpers even if UE allowed the arrow in gameplay.
    root.hide_render = display.hide_render = True
    root["ue_arrow_display_status"] = strings.MESSAGE_ASSET_ARROW_STATUS
    return root, display
