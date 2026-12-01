"""Turn ordered Niagara particles into camera-facing ribbon strips."""

import math

from .node_groups import arrange_group, get_or_create_shared_group


def validate(renderer, attributes):
    shape = renderer.get("shape", "plane")
    if shape not in {"plane", "tube"}:
        raise ValueError("Unsupported ribbon shape")
    width_segments = renderer.get("width_segments", 1)
    if type(width_segments) is not int or not 1 <= width_segments <= 16:
        raise ValueError("Ribbon width_segments must be an integer from 1 to 16")
    subdivisions = renderer.get("tube_subdivisions", 3)
    if type(subdivisions) is not int or not 3 <= subdivisions <= 16:
        raise ValueError("Ribbon tube_subdivisions must be an integer from 3 to 16")
    if attributes.get(renderer.get("width_attribute")) != "FLOAT":
        raise ValueError("Ribbon width_attribute must name a FLOAT attribute")
    if attributes.get(renderer.get("sort_attribute")) not in {"FLOAT", "INT"}:
        raise ValueError("Ribbon sort_attribute must name a FLOAT or INT attribute")
    color = renderer.get("color_attribute")
    if color is not None and attributes.get(color) != "FLOAT_COLOR":
        raise ValueError("Ribbon color_attribute must name a FLOAT_COLOR attribute")
    group = renderer.get("group_attribute")
    if group is not None and attributes.get(group) != "INT":
        raise ValueError("Ribbon group_attribute must name an INT attribute")
    acquire_tag = renderer.get("group_acquire_tag_attribute")
    if acquire_tag is not None and (group is None or attributes.get(acquire_tag) != "INT"):
        raise ValueError("Ribbon group_acquire_tag_attribute needs an INT tag and group_attribute")
    twist = renderer.get("twist_attribute")
    if twist is not None and attributes.get(twist) != "FLOAT":
        raise ValueError("Ribbon twist_attribute must name a FLOAT attribute")
    uv_mode = renderer.get("uv_mode", "segments")
    if uv_mode not in {"segments", "length", "tiled"}:
        raise ValueError("Unsupported ribbon UV distribution")
    tiling = renderer.get("uv_tiling_distance")
    if uv_mode == "tiled":
        if type(tiling) not in (int, float) or not math.isfinite(tiling) or tiling <= 0:
            raise ValueError("Tiled ribbons need a positive uv_tiling_distance in metres")
    elif tiling is not None:
        raise ValueError("Ribbon uv_tiling_distance requires tiled UVs")


def _pair_index(graph, points, index, acquire_tag):
    # Split two signed int32 values across three exactly representable float
    # coordinates. A difference of one unit separates any two ID pairs.
    index_high = graph.integer_math("DIVIDE_FLOOR", index, 2**22)
    index_low = graph.integer_math("FLOORED_MODULO", index, 2**22)
    tag_high = graph.integer_math("DIVIDE_FLOOR", acquire_tag, 2**12)
    tag_low = graph.integer_math("FLOORED_MODULO", acquire_tag, 2**12)
    middle = graph.integer_math("MULTIPLY_ADD", index_high, 2**12, tag_low)
    encoded = graph.node("ShaderNodeCombineXYZ", "Pack ribbon ID pair")
    for socket, coordinate in zip(encoded.inputs, (index_low, middle, tag_high), strict=True):
        graph.put(socket, coordinate)
    position = encoded.outputs["Vector"]
    encode = graph.node("GeometryNodeSetPosition", "Position ID lookup points")
    graph.put(encode.inputs["Geometry"], points)
    graph.put(encode.inputs["Position"], position)
    # Every member of an ID pair makes the same query against the same
    # geometry. The returned index can be any member, as long as it is the
    # same for equal queries. Avoid welding, which averages packed positions.
    lookup = graph.node("GeometryNodeSampleNearest", "Find ribbon ID group")
    lookup.domain = "POINT"
    graph.put(lookup.inputs["Geometry"], encode.outputs["Geometry"])
    graph.put(lookup.inputs["Sample Position"], position)
    return lookup.outputs["Index"]


def _pair_group(graph, points, index, acquire_tag):
    group = graph.ribbon_id_group
    if group is None:
        def _build(tree):
            tree.interface.new_socket(name="Points", in_out="INPUT", socket_type="NodeSocketGeometry")
            tree.interface.new_socket(name="Index", in_out="INPUT", socket_type="NodeSocketInt")
            tree.interface.new_socket(name="Acquire Tag", in_out="INPUT", socket_type="NodeSocketInt")
            tree.interface.new_socket(name="Group ID", in_out="OUTPUT", socket_type="NodeSocketInt")
            inner = type(graph)(tree, {}, None)
            source = inner.node("NodeGroupInput")
            sink = inner.node("NodeGroupOutput")
            inner.begin_stage("Group full Niagara RibbonIDs", 0)
            result = _pair_index(inner, source.outputs["Points"], source.outputs["Index"], source.outputs["Acquire Tag"])
            source.location = (-260, 0)
            sink.location = (1500, 0)
            inner.put(sink.inputs["Group ID"], result)

        group = get_or_create_shared_group("Niagara Ribbon ID", _build, version=1)
        graph.ribbon_id_group = group
    node = graph.node("GeometryNodeGroup", "Group Niagara ribbon ID pair")
    node.node_tree = group
    graph.put(node.inputs["Points"], points)
    graph.put(node.inputs["Index"], index)
    graph.put(node.inputs["Acquire Tag"], acquire_tag)
    return node.outputs["Group ID"]


def _ribbon_mesh_group(graph_cls):
    def _build(tree):
        for name, kind, default in (
            ("Curves", "NodeSocketGeometry", None),
            ("Camera Location", "NodeSocketVector", (0.0, 0.0, 0.0)),
            ("Width", "NodeSocketFloat", 1.0),
            ("Twist", "NodeSocketFloat", 0.0),
            ("Apply Twist", "NodeSocketBool", False),
            ("Width Segments", "NodeSocketInt", 1),
            ("Tube", "NodeSocketBool", False),
            ("UV Mode", "NodeSocketInt", 0),
            ("UV Tiling Distance", "NodeSocketFloat", 1.0),
        ):
            sock = tree.interface.new_socket(name=name, in_out="INPUT", socket_type=kind)
            if default is not None:
                sock.default_value = default
        tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

        g = graph_cls(tree, {}, None)
        src = g.node("NodeGroupInput").outputs
        sink = g.node("NodeGroupOutput")

        def store(geometry, name, value, *, data_type="FLOAT", domain="POINT"):
            node = g.node("GeometryNodeStoreNamedAttribute", name)
            node.data_type = data_type
            node.domain = domain
            node.inputs["Name"].default_value = name
            g.put(node.inputs["Value"], value)
            g.put(node.inputs["Geometry"], geometry)
            return node.outputs["Geometry"]

        def coordinate(name):
            node = g.node("GeometryNodeInputNamedAttribute")
            node.data_type = "FLOAT"
            node.inputs["Name"].default_value = name
            return node.outputs["Attribute"]

        position = g.node("GeometryNodeInputPosition")
        tangent = g.node("GeometryNodeInputTangent")
        view = g.vector_math("SUBTRACT", src["Camera Location"], position.outputs["Position"])
        side = g.vector_math("NORMALIZE", g.vector_math("CROSS_PRODUCT", view, tangent.outputs["Tangent"]))
        rotation = g.node("ShaderNodeVectorRotate", "Ribbon twist")
        rotation.rotation_type = "AXIS_ANGLE"
        g.put(rotation.inputs["Vector"], side)
        g.put(rotation.inputs["Axis"], tangent.outputs["Tangent"])
        g.put(rotation.inputs["Angle"], src["Twist"])
        side = g.switch("VECTOR", src["Apply Twist"], rotation.outputs["Vector"], side)

        normals = g.node("GeometryNodeSetCurveNormal", "Camera-facing ribbon")
        if "Mode" in normals.inputs:
            normals.inputs["Mode"].default_value = "Free"
        else:
            normals.mode = "FREE"
        g.put(normals.inputs["Curve"], src["Curves"])
        g.put(normals.inputs["Normal"], side)

        parameter = g.node("GeometryNodeSplineParameter")
        point_count = g.node("GeometryNodeSplineLength").outputs["Point Count"]
        segments = g.math("MAXIMUM", g.math("SUBTRACT", point_count, 1), 1)
        uv_segments = g.math("DIVIDE", parameter.outputs["Index"], segments)
        uv_length = parameter.outputs["Factor"]
        uv_tiled = g.math("DIVIDE", parameter.outputs["Length"], src["UV Tiling Distance"])
        uv_switch = g.node("GeometryNodeIndexSwitch", "Ribbon UV mode")
        uv_switch.data_type = "FLOAT"
        uv_switch.index_switch_items.clear()
        for _ in range(3):
            uv_switch.index_switch_items.new()
        g.put(uv_switch.inputs["Index"], src["UV Mode"])
        g.put(uv_switch.inputs["0"], uv_segments)
        g.put(uv_switch.inputs["1"], uv_length)
        g.put(uv_switch.inputs["2"], uv_tiled)

        curve = store(normals.outputs["Curve"], ".niagara_ribbon_u", uv_switch.outputs[0])
        profile = g.node("GeometryNodeCurvePrimitiveLine", "Unit-width ribbon")
        profile.inputs["Start"].default_value = (-0.5, 0, 0)
        profile.inputs["End"].default_value = (0.5, 0, 0)
        resample = g.node("GeometryNodeResampleCurve", "Ribbon width segments")
        g.put(resample.inputs["Curve"], profile.outputs["Curve"])
        g.put(resample.inputs["Count"], g.integer_math("ADD", src["Width Segments"], 1))
        width_uv = g.node("GeometryNodeSplineParameter").outputs["Factor"]
        angle = g.math("MULTIPLY", width_uv, -2.0 * math.pi)
        circle = g.node("ShaderNodeCombineXYZ", "Tube profile")
        g.put(circle.inputs["X"], g.math("MULTIPLY", g.math("COSINE", angle), -0.5))
        g.put(circle.inputs["Y"], g.math("MULTIPLY", g.math("SINE", angle), -0.5))
        shape = g.node("GeometryNodeSetPosition", "Ribbon profile shape")
        g.put(shape.inputs["Geometry"], resample.outputs["Curve"])
        g.put(shape.inputs["Position"], g.switch("VECTOR", src["Tube"], circle.outputs["Vector"],
                                                g.node("GeometryNodeInputPosition").outputs["Position"]))
        strip = store(shape.outputs["Geometry"], ".niagara_ribbon_v", width_uv)
        surface = g.node("GeometryNodeCurveToMesh", "Ribbon strip")
        g.put(surface.inputs["Curve"], curve)
        g.put(surface.inputs["Profile Curve"], strip)
        g.put(surface.inputs["Scale"], g.math("MAXIMUM", src["Width"], 0))
        if "Miter Scale" in surface.inputs:
            surface.inputs["Miter Scale"].default_value = False
        uv = g.node("ShaderNodeCombineXYZ")
        g.put(uv.inputs["X"], coordinate(".niagara_ribbon_u"))
        g.put(uv.inputs["Y"], coordinate(".niagara_ribbon_v"))
        geometry = store(surface.outputs["Mesh"], "UVMap", uv.outputs["Vector"], data_type="FLOAT2", domain="CORNER")
        g.put(sink.inputs["Geometry"], geometry)
        arrange_group(tree)

    return get_or_create_shared_group("Niagara Ribbon Mesh", _build, version=3)


def build(graph, points, renderer, camera, material):
    ordered = graph.node("GeometryNodePointsToCurves", "Order Niagara ribbon points")
    graph.put(ordered.inputs["Points"], points)
    weight, _ = graph.attribute(renderer["sort_attribute"])
    graph.put(ordered.inputs["Weight"], weight)
    if renderer.get("group_attribute"):
        group, _ = graph.attribute(renderer["group_attribute"])
        if renderer.get("group_acquire_tag_attribute"):
            acquire_tag, _ = graph.attribute(renderer["group_acquire_tag_attribute"])
            group = _pair_group(graph, points, group, acquire_tag)
        graph.put(ordered.inputs["Curve Group ID"], group)

    eye = graph.node("GeometryNodeObjectInfo", "Ribbon camera")
    eye.transform_space = "RELATIVE"
    eye.inputs["Object"].default_value = camera

    node = graph.node("GeometryNodeGroup", "Build Niagara ribbon mesh")
    node.node_tree = _ribbon_mesh_group(type(graph))
    graph.put(node.inputs["Curves"], ordered.outputs["Curves"])
    graph.put(node.inputs["Camera Location"], eye.outputs["Location"])
    width, _ = graph.attribute(renderer["width_attribute"])
    graph.put(node.inputs["Width"], width)
    tube = renderer.get("shape", "plane") == "tube"
    graph.put(node.inputs["Tube"], tube)
    graph.put(node.inputs["Width Segments"], renderer.get("tube_subdivisions", 3) if tube
              else renderer.get("width_segments", 1))
    if renderer.get("twist_attribute"):
        twist, _ = graph.attribute(renderer["twist_attribute"])
        graph.put(node.inputs["Twist"], twist)
        graph.put(node.inputs["Apply Twist"], True)
    uv_mode = renderer.get("uv_mode", "segments")
    graph.put(node.inputs["UV Mode"], {"segments": 0, "length": 1, "tiled": 2}[uv_mode])
    if uv_mode == "tiled":
        graph.put(node.inputs["UV Tiling Distance"], float(renderer["uv_tiling_distance"]))
    geometry = node.outputs["Geometry"]
    if material is not None:
        assign = graph.node("GeometryNodeSetMaterial", "Ribbon material")
        graph.put(assign.inputs["Geometry"], geometry)
        assign.inputs["Material"].default_value = material
        geometry = assign.outputs["Geometry"]
    return geometry
