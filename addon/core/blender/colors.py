"""Convert known UE Rec.709 colors to the current Blender working space.

Only call these for actual colors, not arbitrary FLinearColor vectors or
packed texture channels. Blender's OCIO conversion preserves HDR and uses the
active file configuration, including its white-point adaptation.
"""

from mathutils import Color


def ue_linear_to_working(value):
    rgb = tuple(Color(value[:3]).from_rec709_linear_to_scene_linear())
    return rgb + tuple(value[3:])


def ue_srgb_to_working(value):
    rgb = tuple(Color(value[:3]).from_srgb_to_scene_linear())
    return rgb + tuple(value[3:])
