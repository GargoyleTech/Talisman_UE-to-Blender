"""Static Unreal skylights as selectable Blender world environments."""

from ...language import strings

import json
import math
import os
import tempfile

import bpy

from .decals import reference_path
from .lights import apply_component_visibility, bool_or_default, float_or_default
from .light_photometry import light_color
from ...core.blender.colors import ue_linear_to_working


def _cube_image(path, session):
    if not path or session is None or not getattr(session, "import_textures", True):
        return None
    profile = getattr(session, "profile", None)
    if profile is None or profile.gargoyle_profile.startswith("generic:"):
        image = session(path)
    else:
        # Title texture actions accept Texture2D only. The generic action uses
        # the same mounted provider and can decode TextureCube's six faces.
        from ...core.blender.material_nodes import load_packed_image
        from ..unreal_package.paths import _game_asset_path_to_virtual_uasset
        cache = getattr(session, "_skylight_images", None)
        if cache is None:
            cache = session._skylight_images = {}
        if path.casefold() in cache:
            return cache[path.casefold()]
        with tempfile.TemporaryDirectory(prefix="talisman_skylight_") as directory:
            asset_path = _game_asset_path_to_virtual_uasset(path, profile=profile) or path
            info = session.request({"action": "generic_texture", "assetPath": asset_path,
                "objectPath": path, "ddsOutput": os.path.join(directory, "sky.png"),
                **session.texture_request_options}).get("dds") or {}
            if info.get("textureLayout") != "CUBE_ATLAS":
                raise ValueError(strings.MESSAGE_SKYLIGHT_REFERENCE_DID_NOT_DECODE_AS_A_SIX_FACE_CUBEMAP)
            image = load_packed_image(info["output"], path.rsplit("/", 1)[-1], metadata={
                "ue_texture_layout": "CUBE_ATLAS", "ue_virtual_path": path,
                "ue_image_format": info.get("fileExtension", ""),
                "ue_texture_namespace": session.texture_namespace,
            }, color_space="sRGB" if info.get("srgb") else "Non-Color")
        cache[path.casefold()] = image
    if image is not None and image.get("ue_texture_layout") != "CUBE_ATLAS":
        raise ValueError(strings.MESSAGE_SKYLIGHT_REFERENCE_IS_NOT_A_DECODED_SIX_FACE_CUBEMAP)
    return image


def _math(nodes, links, operation, a, b=None):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for index, value in enumerate((a, b)):
        if value is None:
            continue
        if isinstance(value, (float, int)):
            node.inputs[index].default_value = value
        else:
            links.new(value, node.inputs[index])
    return node.outputs[0]


def _cube_color(nodes, links, direction, image, angle):
    # UE world space is left handed. SourceCubemapAngle rotates the lookup
    # vector around world Z; component/attachment rotation does not rotate it.
    flip = nodes.new("ShaderNodeVectorMath")
    flip.operation = "MULTIPLY"
    flip.inputs[1].default_value = (1, -1, 1)
    links.new(direction, flip.inputs[0])
    rotate = nodes.new("ShaderNodeVectorRotate")
    rotate.rotation_type = "AXIS_ANGLE"
    rotate.inputs["Axis"].default_value = (0, 0, 1)
    rotate.inputs["Angle"].default_value = math.radians(angle)
    links.new(flip.outputs["Vector"], rotate.inputs["Vector"])
    separate = nodes.new("ShaderNodeSeparateXYZ")
    links.new(rotate.outputs["Vector"], separate.inputs[0])
    xyz = list(separate.outputs)
    absolute = [_math(nodes, links, "ABSOLUTE", axis) for axis in xyz]
    maximum = _math(nodes, links, "MAXIMUM", _math(nodes, links, "MAXIMUM", absolute[0], absolute[1]), absolute[2])
    denominator = _math(nodes, links, "MAXIMUM", maximum, 1e-8)
    # DirectX face order, with image V flipped for Blender and atlas faces
    # stacked top-to-bottom: +X, -X, +Y, -Y, +Z, -Z.
    faces = ((0, 1, 2, -1, 1, 1), (0, -1, 2, 1, 1, 1),
             (1, 1, 0, 1, 2, -1), (1, -1, 0, 1, 2, 1),
             (2, 1, 0, 1, 1, 1), (2, -1, 0, -1, 1, 1))
    color = None
    for index, (axis, sign, u_axis, u_sign, v_axis, v_sign) in enumerate(faces):
        uv = nodes.new("ShaderNodeCombineXYZ")
        def coordinate(component, multiplier):
            value = _math(nodes, links, "DIVIDE", xyz[component], denominator)
            return _math(nodes, links, "ADD", _math(nodes, links, "MULTIPLY", value, multiplier * .5), .5)
        links.new(coordinate(u_axis, u_sign), uv.inputs["X"])
        v = _math(nodes, links, "ADD", coordinate(v_axis, v_sign), 5 - index)
        links.new(_math(nodes, links, "DIVIDE", v, 6.), uv.inputs["Y"])
        texture = nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.extension = "EXTEND"
        texture.label = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")[index]
        links.new(uv.outputs[0], texture.inputs["Vector"])
        major = _math(nodes, links, "COMPARE", absolute[axis], maximum)
        # Math COMPARE has an explicit epsilon; default .5 blends cube faces.
        major.node.inputs[2].default_value = 1e-6
        positive = _math(nodes, links, "MULTIPLY", xyz[axis], sign)
        mask = _math(nodes, links, "MULTIPLY", major, _math(nodes, links, "GREATER_THAN", positive, 0.))
        mix = nodes.new("ShaderNodeMixRGB")
        mix.blend_type = "MIX"
        links.new(mask, mix.inputs[0])
        if color is None:
            mix.inputs[1].default_value = (0, 0, 0, 1)
        else:
            links.new(color, mix.inputs[1])
        links.new(texture.outputs["Color"], mix.inputs[2])
        color = mix.outputs[0]
    return color


def create_skylight(name, props, collection, session=None, exposure_mult=1.):
    obj = bpy.data.objects.new(name, None)
    collection.objects.link(obj)
    obj.empty_display_type = "SPHERE"
    obj.empty_display_size = .3
    apply_component_visibility(obj, props)
    world = bpy.data.worlds.new(name + "_Sky")
    world.use_fake_user = True
    world.use_nodes = True
    world["ue_skylight"] = True
    obj["ue_skylight_world"] = world.name
    settings = {key: props[key] for key in (
        "SourceType", "Cubemap", "SourceCubemapAngle", "Intensity", "LightColor", "LinearLightColor",
        "bLowerHemisphereIsBlack", "LowerHemisphereColor", "bRealTimeCapture", "SkyDistanceThreshold",
        "IndirectLightingIntensity", "OcclusionMaxDistance", "OcclusionExponent", "MinOcclusion") if key in props}
    world["ue_skylight_settings"] = json.dumps(settings)
    world["ue_skylight_intensity"] = max(0., float_or_default(props.get("Intensity"), 1.))
    world["ue_skylight_exposure_multiplier"] = max(0., exposure_mult)
    nodes, links = world.node_tree.nodes, world.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputWorld")
    background = nodes.new("ShaderNodeBackground")
    background.label = "UE skylight intensity × import exposure"
    background.inputs["Strength"].default_value = world["ue_skylight_intensity"] * max(0., exposure_mult)
    links.new(background.outputs[0], output.inputs["Surface"])
    coordinates = nodes.new("ShaderNodeTexCoord")
    # In a World shader Normal points toward the viewer. Unreal samples the
    # outward environment direction instead.
    outward = nodes.new("ShaderNodeVectorMath")
    outward.operation = "SCALE"
    outward.inputs["Scale"].default_value = -1.
    links.new(coordinates.outputs["Normal"], outward.inputs[0])
    direction = outward.outputs["Vector"]
    source_type = str(props.get("SourceType", "SLS_CapturedScene")).rsplit("::", 1)[-1]
    specified = source_type in {"SLS_SpecifiedCubemap", "1"} and not bool_or_default(props.get("bRealTimeCapture"))
    path = reference_path(props.get("Cubemap"))
    image = None
    status = strings.MESSAGE_ASSET_SKY_CAPTURE_MISSING
    if specified:
        try:
            image = _cube_image(path, session)
            status = strings.MESSAGE_ASSET_SKY_CUBEMAP if image else strings.MESSAGE_ASSET_SKY_CUBEMAP_MISSING
        except Exception as exc:
            status = strings.MESSAGE_ASSET_SKY_ERROR.format(error=exc)
            print(f"[Talisman Sky] {name}: {exc}")
    color = _cube_color(nodes, links, direction, image, float_or_default(props.get("SourceCubemapAngle"))) if image else None
    if bool_or_default(props.get("bLowerHemisphereIsBlack"), True):
        separate = nodes.new("ShaderNodeSeparateXYZ")
        links.new(direction, separate.inputs[0])
        mask = _math(nodes, links, "LESS_THAN", separate.outputs["Z"], 0.)
        mix = nodes.new("ShaderNodeMixRGB")
        mix.inputs[1].default_value = (1, 1, 1, 1)
        if color is not None:
            links.new(color, mix.inputs[1])
        lower = props.get("LowerHemisphereColor") or {}
        mix.inputs[2].default_value = (*ue_linear_to_working(tuple(float_or_default(lower.get(channel)) for channel in "RGB")), 1)
        links.new(mask, mix.inputs[0])
        color = mix.outputs[0]
    tint = nodes.new("ShaderNodeMixRGB")
    tint.blend_type = "MULTIPLY"
    tint.inputs[0].default_value = 1.
    tint.inputs[1].default_value = (1, 1, 1, 1)
    if color is not None:
        links.new(color, tint.inputs[1])
    tint.inputs[2].default_value = (*ue_linear_to_working(light_color(props)), 1)
    links.new(tint.outputs[0], background.inputs["Color"])
    world["ue_skylight_status"] = obj["ue_skylight_status"] = status
    # One world can illuminate a Blender scene. Keep alternate map skies as
    # independent datablocks rather than summing mutually exclusive skies.
    current = bpy.context.scene.world
    active = not obj.hide_render and not (current and (current.get("ue_skylight") or (current.get("ue_source_json") or current.get("sqex_source_json"))))
    if active:
        bpy.context.scene.world = world
    obj["ue_skylight_active_on_import"] = active
    return obj
