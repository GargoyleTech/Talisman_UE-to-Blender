"""Build Cycles point-light instances driven by Niagara particle attributes."""

import math

import bpy

from .node_groups import arrange_group, get_or_create_shared_group


def validate(renderer, attributes):
    for key, expected in (("color_attribute", "FLOAT_COLOR"), ("radius_attribute", "FLOAT")):
        if attributes.get(renderer.get(key)) != expected:
            raise ValueError(f"Light {key} must name an attribute of type {expected}")
    if "intensity_attribute" in renderer and attributes.get(renderer["intensity_attribute"]) != "FLOAT":
        raise ValueError("Light intensity_attribute must name an attribute of type FLOAT")
    source_radius = renderer.get("source_radius", 0.0)
    if type(source_radius) not in (int, float) or not math.isfinite(source_radius) or source_radius < 0:
        raise ValueError("Light source_radius must be finite and nonnegative")
    inverse_squared = renderer.get("inverse_squared", False)
    exponent = renderer.get("falloff_exponent", 4.0)
    if type(inverse_squared) is not bool:
        raise ValueError("Light inverse_squared must be boolean")
    if type(exponent) not in (float, int) or not math.isfinite(exponent) or exponent <= 0:
        raise ValueError("Light falloff_exponent must be finite and positive")


def _falloff_shader_group(inverse_squared):
    base_name = "Niagara Light Falloff InvSq" if inverse_squared else "Niagara Light Falloff Exp"

    def _build(tree):
        tree.interface.new_socket(name="Distance", in_out="INPUT", socket_type="NodeSocketFloat")
        radius_sock = tree.interface.new_socket(name="Radius", in_out="INPUT", socket_type="NodeSocketFloat")
        radius_sock.default_value = 1.0
        if not inverse_squared:
            exp_sock = tree.interface.new_socket(name="Exponent", in_out="INPUT", socket_type="NodeSocketFloat")
            exp_sock.default_value = 4.0
        int_sock = tree.interface.new_socket(name="Intensity", in_out="INPUT", socket_type="NodeSocketFloat")
        int_sock.default_value = 1.0
        tree.interface.new_socket(name="Strength", in_out="OUTPUT", socket_type="NodeSocketFloat")

        source = tree.nodes.new("NodeGroupInput")
        sink = tree.nodes.new("NodeGroupOutput")

        def scalar(operation, left, right, label):
            node = tree.nodes.new("ShaderNodeMath")
            node.operation = operation
            node.label = label
            for value, socket in zip((left, right), node.inputs):
                if isinstance(value, bpy.types.NodeSocket):
                    tree.links.new(value, socket)
                else:
                    socket.default_value = value
            return node.outputs[0]

        distance = source.outputs["Distance"]
        ratio = scalar("DIVIDE", distance, source.outputs["Radius"], "Distance / Niagara radius")
        squared = scalar("MULTIPLY", ratio, ratio, "Squared normalized distance")
        cutoff_input = scalar("MULTIPLY", squared, squared, "Fourth power cutoff") if inverse_squared else squared
        cutoff = scalar("SUBTRACT", 1.0, cutoff_input, "Radial cutoff")
        cutoff.node.use_clamp = True
        exponent = 2.0 if inverse_squared else source.outputs["Exponent"]
        strength = scalar("POWER", cutoff, exponent, "Niagara radial falloff")
        if not inverse_squared:
            distance_squared = scalar("MULTIPLY", distance, distance, "Squared distance")
            strength = scalar("MULTIPLY", strength, distance_squared, "Cancel Cycles inverse-square falloff")
        strength = scalar("MULTIPLY", strength, source.outputs["Intensity"], "Niagara intensity")
        tree.links.new(strength, sink.inputs["Strength"])
        arrange_group(tree)

    return get_or_create_shared_group(base_name, _build, tree_type="ShaderNodeTree", version=1)


def _light_shader(data, renderer):
    tree = data.node_tree
    output = next(node for node in tree.nodes if node.type == "OUTPUT_LIGHT")
    emission = next(node for node in tree.nodes if node.type == "EMISSION")

    def attribute(key):
        node = tree.nodes.new("ShaderNodeAttribute")
        node.attribute_type = "INSTANCER"
        node.attribute_name = renderer[key]
        return node

    path = tree.nodes.new("ShaderNodeLightPath")
    path.location = (-800, -180)
    radius = attribute("radius_attribute")
    radius.location = (-800, 25)
    color = attribute("color_attribute")
    color.location = (-800, 245)

    inverse_squared = renderer.get("inverse_squared", False)
    falloff = tree.nodes.new("ShaderNodeGroup")
    falloff.label = "Niagara radial falloff"
    falloff.node_tree = _falloff_shader_group(inverse_squared)
    falloff.location = (-450, -60)
    tree.links.new(path.outputs["Ray Length"], falloff.inputs["Distance"])
    tree.links.new(radius.outputs["Fac"], falloff.inputs["Radius"])
    if not inverse_squared:
        falloff.inputs["Exponent"].default_value = renderer.get("falloff_exponent", 4.0)
    if "intensity_attribute" in renderer:
        intensity = attribute("intensity_attribute")
        intensity.location = (-800, 465)
        tree.links.new(intensity.outputs["Fac"], falloff.inputs["Intensity"])

    tree.links.new(color.outputs["Color"], emission.inputs["Color"])
    tree.links.new(falloff.outputs["Strength"], emission.inputs["Strength"])
    emission.location = (-100, 120)
    output.location = (120, 120)


def create_template(name, renderer):
    data = bpy.data.lights.new(name + " Light", "POINT")
    try:
        data.energy = 1.0
        data.shadow_soft_size = renderer.get("source_radius", 0.0)
        _light_shader(data, renderer)
        return bpy.data.objects.new(data.name, data)
    except Exception:
        bpy.data.lights.remove(data)
        raise


def remove_unused(templates):
    for source in templates:
        if source.users == 0:
            data = source.data
            bpy.data.objects.remove(source)
            if data.users == 0:
                bpy.data.lights.remove(data)


def instance(graph, points, source, renderer):
    def _build(tree):
        tree.interface.new_socket(name="Points", in_out="INPUT", socket_type="NodeSocketGeometry")
        tree.interface.new_socket(name="Light", in_out="INPUT", socket_type="NodeSocketGeometry")
        tree.interface.new_socket(name="Radius", in_out="INPUT", socket_type="NodeSocketFloat")
        tree.interface.new_socket(name="Instances", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        inner = type(graph)(tree, {}, None)
        src = inner.node("NodeGroupInput").outputs
        sink = inner.node("NodeGroupOutput")
        visible = inner.float_compare("GREATER_THAN", src["Radius"], 0.0)
        node = inner.node("GeometryNodeInstanceOnPoints", "Instance Niagara lights")
        inner.put(node.inputs["Points"], src["Points"])
        inner.put(node.inputs["Selection"], visible)
        inner.put(node.inputs["Instance"], src["Light"])
        inner.put(sink.inputs["Instances"], node.outputs["Instances"])
        arrange_group(tree)

    info = graph.node("GeometryNodeObjectInfo", "Niagara point light")
    info.inputs["Object"].default_value = source
    info.inputs["As Instance"].default_value = True
    radius, _ = graph.attribute(renderer["radius_attribute"])
    group = get_or_create_shared_group("Niagara Point Light Instance", _build, version=1)
    node = graph.node("GeometryNodeGroup", "Instance Niagara lights")
    node.node_tree = group
    graph.put(node.inputs["Points"], points)
    graph.put(node.inputs["Light"], info.outputs["Geometry"])
    graph.put(node.inputs["Radius"], radius)
    return node.outputs["Instances"]
