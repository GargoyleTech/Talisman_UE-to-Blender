"""Editable finite approximation of stock UE exponential height fog.

The spatial extinction profile follows UE4 SceneCore.cpp and
HeightFogCommon.ush, including the second exponential layer. A black
Principled volume with density-proportional emission approximates analytic
inscattering without requiring scene lights. Directional/cubemap inscattering,
FogMaxOpacity's pathwise cap and FogCutoffDistance remain source metadata.
"""

from __future__ import annotations

import json
import math

import bpy

from ...core.blender.colors import ue_linear_to_working
from .lights import apply_component_visibility, bool_or_default


LN2 = math.log(2.0)
DEFAULT_EXTENT_CM = (500_000.0, 500_000.0, 100_000.0)
LIMITATIONS = (
    "Finite analytic height-fog approximation. Directional/cubemap inscattering, "
    "the pathwise FogMaxOpacity cap and receiver FogCutoffDistance are retained "
    "as metadata. StartDistance uses a camera-distance exclusion sphere. "
    "Overlapping fog components add their extinction rather than reproducing "
    "Unreal's active-fog selection."
)


def _number(value, default=0.0):
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def _color(value, default=(0.447, 0.638, 1.0, 1.0)):
    if isinstance(value, dict):
        rgba = tuple(_number(value.get(channel), default[index])
                     for index, channel in enumerate(("R", "G", "B", "A")))
    elif isinstance(value, (list, tuple)) and len(value) >= 3:
        rgba = tuple(_number(v, default[i]) for i, v in enumerate(value[:4]))
        if len(rgba) == 3:
            rgba += (1.0,)
    else:
        rgba = default
    return ue_linear_to_working(rgba)


def layers_from_properties(props):
    """Return density, falloff and relative height in UE centimeters."""
    second = props.get("SecondFogData") or {}
    if not isinstance(second, dict):
        second = {}
    return (
        (max(0.0, _number(props.get("FogDensity"), 0.02)),
         max(0.0, _number(props.get("FogHeightFalloff"), 0.2)), 0.0),
        (max(0.0, _number(second.get("FogDensity"), 0.0)),
         max(0.0, _number(second.get("FogHeightFalloff"), 0.2)),
         _number(second.get("FogHeightOffset"))),
    )


def extinction_at_height(props, scale, z, base_z=0.0):
    """Reference extinction per Blender unit, before finite/camera clipping.

    UE divides the authored coefficients by 1000. Its line-integral limit
    contributes ln(2), then exp2 transmission contributes another ln(2).
    The height profile itself uses exp2, not a clamp below the base height.
    """
    scale = max(1e-9, abs(_number(scale, 0.01)))
    if _number(props.get("FogMaxOpacity"), 1.0) <= 0:
        return 0.0
    result = 0.0
    for density, falloff, offset in layers_from_properties(props):
        power = -falloff * (z - base_z - offset * scale) / (1000.0 * scale)
        result += density * LN2 * LN2 / (1000.0 * scale) * 2.0 ** max(-125.0, min(126.0, power))
    return result


def _property(obj, name, value, description, *, minimum=None, maximum=None):
    obj[name] = value
    values = {"description": description}
    if minimum is not None:
        values["min"] = values["soft_min"] = minimum
    if maximum is not None:
        values["max"] = values["soft_max"] = maximum
    obj.id_properties_ui(name).update(**values)


def _value(nodes, owner, property_name, label, expression="v"):
    node = nodes.new("ShaderNodeValue")
    node.name = node.label = label
    driver = node.outputs[0].driver_add("default_value").driver
    variable = driver.variables.new()
    variable.name = "v"
    variable.type = "SINGLE_PROP"
    variable.targets[0].id = owner
    variable.targets[0].data_path = f'["{property_name}"]'
    driver.expression = expression
    return node.outputs[0]


def _math(nodes, links, operation, a, b=None, label=None):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    if label:
        node.name = node.label = label
    for index, value in enumerate((a, b)):
        if value is None:
            continue
        if isinstance(value, (float, int)):
            node.inputs[index].default_value = value
        else:
            links.new(value, node.inputs[index])
    return node.outputs[0]


def _build_material(owner, color):
    material = bpy.data.materials.new(owner.name + " Height Fog")
    if bpy.app.version < (5, 0, 0):
        material.use_nodes = True
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()
    geometry = nodes.new("ShaderNodeNewGeometry")
    position = nodes.new("ShaderNodeSeparateXYZ")
    links.new(geometry.outputs["Position"], position.inputs[0])
    object_info = nodes.new("ShaderNodeObjectInfo")
    # ObjectInfo.Location is the shaded volume's origin, including its parent
    # transform. It avoids frozen world-height constants when a map is moved.
    origin = nodes.new("ShaderNodeSeparateXYZ")
    links.new(object_info.outputs["Location"], origin.inputs[0])
    height = _math(nodes, links, "SUBTRACT", position.outputs["Z"], origin.outputs["Z"], "Height above fog origin")
    layer_densities = []
    scale = owner["ue_fog_import_scale"]
    for layer in (0, 1):
        offset = _value(nodes, owner, f"ue_fog_height_offset_{layer}", f"Layer {layer + 1} height offset", f"v*{scale!r}")
        relative_height = _math(nodes, links, "SUBTRACT", height, offset)
        falloff = _value(nodes, owner, f"ue_fog_height_falloff_{layer}", f"Layer {layer + 1} falloff", f"-max(v,0)/{1000.0 * scale!r}")
        power = _math(nodes, links, "MULTIPLY", relative_height, falloff)
        power = _math(nodes, links, "MAXIMUM", power, -125.0)
        power = _math(nodes, links, "MINIMUM", power, 126.0)
        profile = _math(nodes, links, "POWER", 2.0, power)
        density = _value(nodes, owner, f"ue_fog_density_{layer}", f"Layer {layer + 1} density", f"max(v,0)*{LN2 * LN2 / (1000.0 * scale)!r}")
        layer_densities.append(_math(nodes, links, "MULTIPLY", profile, density))
    density = _math(nodes, links, "ADD", *layer_densities, label="Combined height extinction")
    enabled = _value(nodes, owner, "ue_fog_max_opacity", "Fog enabled by opacity", "1 if v>0 else 0")
    density = _math(nodes, links, "MULTIPLY", density, enabled)
    camera = nodes.new("ShaderNodeCameraData")
    start = _value(nodes, owner, "ue_fog_start_distance", "Fog start distance", f"max(v,0)*{scale!r}")
    mask = _math(nodes, links, "GREATER_THAN", camera.outputs["View Distance"], start)
    density = _math(nodes, links, "MULTIPLY", density, mask, label="Finite fog extinction")
    volume = nodes.new("ShaderNodeVolumePrincipled")
    volume.name = volume.label = "UE analytic height fog approximation"
    # Black means pure extinction; density-proportional emission reconstructs
    # the constant inscattering source term independently of scene lighting.
    volume.inputs["Color"].default_value = (0, 0, 0, 1)
    volume.inputs["Emission Color"].default_value = color
    links.new(density, volume.inputs["Density"])
    links.new(density, volume.inputs["Emission Strength"])
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(volume.outputs["Volume"], output.inputs["Volume"])
    material["ue_height_fog_approximation"] = LIMITATIONS
    # Read left-to-right without hiding the individual editable parameters.
    for index, node in enumerate(nodes):
        node.location = ((index % 8) * 220 - 1600, -(index // 8) * 230)
    return material


def create_height_fog(name, props, collection, scale=0.01):
    """Return a component Empty with a finite, editable volume child."""
    scale = max(1e-9, abs(_number(scale, 0.01)))
    owner = bpy.data.objects.new(name, None)
    owner.empty_display_type = "PLAIN_AXES"
    owner.empty_display_size = 100.0 * scale
    collection.objects.link(owner)
    owner["ue_height_fog"] = True
    owner["ue_fog_source_properties"] = json.dumps(props, ensure_ascii=False, default=str)
    owner["ue_fog_import_scale"] = scale
    owner["ue_height_fog_approximation"] = LIMITATIONS
    for layer, (density, falloff, offset) in enumerate(layers_from_properties(props)):
        _property(owner, f"ue_fog_density_{layer}", density, "Authored UE fog density; scaled by 1/1000 for rendering", minimum=0.0)
        _property(owner, f"ue_fog_height_falloff_{layer}", falloff, "Authored UE exponential height falloff", minimum=0.0)
        _property(owner, f"ue_fog_height_offset_{layer}", offset, "Height above the component origin in UE centimeters")
    _property(owner, "ue_fog_start_distance", max(0.0, _number(props.get("StartDistance"))), "Primary-ray exclusion distance in UE centimeters", minimum=0.0)
    _property(owner, "ue_fog_max_opacity", max(0.0, min(1.0, _number(props.get("FogMaxOpacity"), 1.0))), "Source maximum opacity; zero disables fog. Intermediate pathwise caps are not reproduced", minimum=0.0, maximum=1.0)
    extent = tuple(value * scale for value in DEFAULT_EXTENT_CM)
    _property(owner, "ue_fog_volume_half_extent", extent, "Finite approximation half extents in Blender units; increase to cover the scene", minimum=0.001)
    mesh = bpy.data.meshes.new(name + " Volume Bounds")
    vertices = [(x, y, z) for z in (-1, 1) for y in (-1, 1) for x in (-1, 1)]
    mesh.from_pydata(vertices, [], [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)])
    mesh.update()
    volume = bpy.data.objects.new(name + " Volume", mesh)
    volume.parent = owner
    volume.display_type = "WIRE"
    volume["ue_height_fog_volume"] = True
    collection.objects.link(volume)
    for index in range(3):
        driver = volume.driver_add("scale", index).driver
        variable = driver.variables.new()
        variable.name = "extent"
        variable.type = "SINGLE_PROP"
        variable.targets[0].id = owner
        variable.targets[0].data_path = f'["ue_fog_volume_half_extent"][{index}]'
        driver.expression = "max(extent,0.001)"
    color = _color(props.get("FogInscatteringLuminance", props.get("FogInscatteringColor")))
    mesh.materials.append(_build_material(owner, color))
    apply_component_visibility(owner, props)
    # Empty visibility alone does not reliably hide its children in a render.
    apply_component_visibility(volume, props)
    owner["ue_fog_volume_name"] = volume.name
    if bool_or_default(props.get("InscatteringColorCubemap")):
        owner["ue_fog_cubemap_unresolved"] = True
    return owner
