"""Reusable Geometry Nodes triangle samples for CPU skeletal-mesh consumers.

Blender 4.5+. Supply an already evaluated, triangulated mesh in the coordinate
space required by the caller. Triangle indices are Blender face indices, not
necessarily Unreal render-buffer indices. Barycentric weights map to the
face's three corners and must sum to one. UV is read from the named corner
attribute. Normals and supplied corner tangents are interpolated and normalized. Binormal
is cross(normal, tangent) multiplied by the interpolated corner handedness.
Tangent and handedness must be named corner-domain vector and float attributes;
Tangent Valid reports whether both exist on the supplied mesh and the face is
a triangle. It does not validate attribute domains, values or orthogonality.

This component does not select random triangles, reproduce Unreal sampling
regions/LOD or skin a mesh. It samples only the supplied current geometry; it
cannot reconstruct Unreal's previous skinned position or velocity. Callers must
supply matched topology and previous geometry explicitly when needed.
"""

from .node_groups import arrange_group, get_or_create_shared_group


def _populate_triangle_sample_group(tree):
    interface = tree.interface
    for socket, direction, kind in (
        ('Mesh', 'INPUT', 'NodeSocketGeometry'),
        ('Triangle Index', 'INPUT', 'NodeSocketInt'),
        ('Barycentric', 'INPUT', 'NodeSocketVector'),
        ('UV Map', 'INPUT', 'NodeSocketString'),
        ('Tangent Attribute', 'INPUT', 'NodeSocketString'),
        ('Handedness Attribute', 'INPUT', 'NodeSocketString'),
        ('Position', 'OUTPUT', 'NodeSocketVector'),
        ('UV', 'OUTPUT', 'NodeSocketVector'),
        ('Normal', 'OUTPUT', 'NodeSocketVector'),
        ('Tangent', 'OUTPUT', 'NodeSocketVector'),
        ('Binormal', 'OUTPUT', 'NodeSocketVector'),
        ('Tangent Valid', 'OUTPUT', 'NodeSocketBool'),
        ('Valid', 'OUTPUT', 'NodeSocketBool'),
    ):
        s = interface.new_socket(name=socket, in_out=direction, socket_type=kind)
        if socket == 'Barycentric':
            s.default_value = (1.0, 0.0, 0.0)
        elif socket == 'UV Map':
            s.default_value = 'UVMap'
        elif socket == 'Tangent Attribute':
            s.default_value = 'tangent'
        elif socket == 'Handedness Attribute':
            s.default_value = 'tangent_sign'

    nodes, links = tree.nodes, tree.links
    inp = nodes.new('NodeGroupInput')
    out = nodes.new('NodeGroupOutput')
    sep = nodes.new('ShaderNodeSeparateXYZ')
    links.new(inp.outputs['Barycentric'], sep.inputs[0])
    face_index = nodes.new('GeometryNodeInputIndex')
    position = nodes.new('GeometryNodeInputPosition')
    normal = nodes.new('GeometryNodeInputNormal')
    uv = nodes.new('GeometryNodeInputNamedAttribute')
    uv.data_type = 'FLOAT_VECTOR'
    links.new(inp.outputs['UV Map'], uv.inputs['Name'])
    tangent = nodes.new('GeometryNodeInputNamedAttribute')
    tangent.data_type = 'FLOAT_VECTOR'
    links.new(inp.outputs['Tangent Attribute'], tangent.inputs['Name'])
    handedness = nodes.new('GeometryNodeInputNamedAttribute')
    handedness.data_type = 'FLOAT'
    links.new(inp.outputs['Handedness Attribute'], handedness.inputs['Name'])

    def sample(domain, data_type, value, index):
        node = nodes.new('GeometryNodeSampleIndex')
        node.domain, node.data_type = domain, data_type
        node.clamp = False
        links.new(inp.outputs['Mesh'], node.inputs['Geometry'])
        links.new(value, node.inputs['Value'])
        links.new(index, node.inputs['Index'])
        return node.outputs['Value']

    results = {'Position': [], 'UV': [], 'Normal': [], 'Tangent': []}
    signs = []
    for i, axis in enumerate('XYZ'):
        corners = nodes.new('GeometryNodeCornersOfFace')
        links.new(face_index.outputs['Index'], corners.inputs['Face Index'])
        corners.inputs['Sort Index'].default_value = i
        corner = sample('FACE', 'INT', corners.outputs['Corner Index'], inp.outputs['Triangle Index'])
        vertex = nodes.new('GeometryNodeVertexOfCorner')
        links.new(corner, vertex.inputs['Corner Index'])
        # Vertex of Corner needs mesh field context, so evaluate it on the mesh.
        vertex_index = sample('CORNER', 'INT', vertex.outputs['Vertex Index'], corner)
        for label, domain, value, index in (
            ('Position', 'POINT', position.outputs['Position'], vertex_index),
            ('UV', 'CORNER', uv.outputs['Attribute'], corner),
            ('Normal', 'CORNER', normal.outputs['Normal'], corner),
            ('Tangent', 'CORNER', tangent.outputs['Attribute'], corner),
        ):
            value_sample = sample(domain, 'FLOAT_VECTOR', value, index)
            scale = nodes.new('ShaderNodeVectorMath')
            scale.operation = 'SCALE'
            links.new(value_sample, scale.inputs[0])
            links.new(sep.outputs[axis], scale.inputs['Scale'])
            results[label].append(scale.outputs['Vector'])
        sign = sample('CORNER', 'FLOAT', handedness.outputs['Attribute'], corner)
        weight = nodes.new('ShaderNodeMath')
        weight.operation = 'MULTIPLY'
        links.new(sign, weight.inputs[0])
        links.new(sep.outputs[axis], weight.inputs[1])
        signs.append(weight.outputs[0])
    interpolated = {}
    for label, values in results.items():
        while len(values) > 1:
            add = nodes.new('ShaderNodeVectorMath')
            add.operation = 'ADD'
            links.new(values.pop(0), add.inputs[0])
            links.new(values.pop(0), add.inputs[1])
            values.append(add.outputs['Vector'])
        result = values[0]
        if label in ('Normal', 'Tangent'):
            normalize = nodes.new('ShaderNodeVectorMath')
            normalize.operation = 'NORMALIZE'
            links.new(result, normalize.inputs[0])
            result = normalize.outputs['Vector']
        interpolated[label] = result
        links.new(result, out.inputs[label])
    sign_sum = nodes.new('ShaderNodeMath')
    sign_sum.operation = 'ADD'
    links.new(signs[0], sign_sum.inputs[0])
    links.new(signs[1], sign_sum.inputs[1])
    sign_total = nodes.new('ShaderNodeMath')
    sign_total.operation = 'ADD'
    links.new(sign_sum.outputs[0], sign_total.inputs[0])
    links.new(signs[2], sign_total.inputs[1])
    cross = nodes.new('ShaderNodeVectorMath')
    cross.operation = 'CROSS_PRODUCT'
    links.new(interpolated['Normal'], cross.inputs[0])
    links.new(interpolated['Tangent'], cross.inputs[1])
    binormal = nodes.new('ShaderNodeVectorMath')
    binormal.operation = 'SCALE'
    links.new(cross.outputs['Vector'], binormal.inputs[0])
    links.new(sign_total.outputs[0], binormal.inputs['Scale'])
    links.new(binormal.outputs['Vector'], out.inputs['Binormal'])
    size = nodes.new('GeometryNodeAttributeDomainSize')
    size.component = 'MESH'
    links.new(inp.outputs['Mesh'], size.inputs['Geometry'])
    valid_lower = nodes.new('FunctionNodeCompare')
    valid_lower.data_type, valid_lower.operation = 'INT', 'GREATER_EQUAL'
    links.new(inp.outputs['Triangle Index'], valid_lower.inputs[2 if len(valid_lower.inputs) > 2 else 0])
    valid_upper = nodes.new('FunctionNodeCompare')
    valid_upper.data_type, valid_upper.operation = 'INT', 'LESS_THAN'
    links.new(inp.outputs['Triangle Index'], valid_upper.inputs[2 if len(valid_upper.inputs) > 2 else 0])
    links.new(size.outputs['Face Count'], valid_upper.inputs[3 if len(valid_upper.inputs) > 3 else 1])
    corner_count = nodes.new('GeometryNodeCornersOfFace')
    links.new(face_index.outputs['Index'], corner_count.inputs['Face Index'])
    count = sample('FACE', 'INT', corner_count.outputs['Total'], inp.outputs['Triangle Index'])
    triangle = nodes.new('FunctionNodeCompare')
    triangle.data_type, triangle.operation = 'INT', 'EQUAL'
    links.new(count, triangle.inputs[2 if len(triangle.inputs) > 2 else 0])
    triangle.inputs[3 if len(triangle.inputs) > 3 else 1].default_value = 3
    both = nodes.new('FunctionNodeBooleanMath')
    both.operation = 'AND'
    links.new(valid_lower.outputs['Result'], both.inputs[0])
    links.new(valid_upper.outputs['Result'], both.inputs[1])
    valid = nodes.new('FunctionNodeBooleanMath')
    valid.operation = 'AND'
    links.new(both.outputs[0], valid.inputs[0])
    links.new(triangle.outputs['Result'], valid.inputs[1])
    links.new(valid.outputs[0], out.inputs['Valid'])
    tangent_exists = sample('FACE', 'BOOLEAN', tangent.outputs['Exists'], inp.outputs['Triangle Index'])
    sign_exists = sample('FACE', 'BOOLEAN', handedness.outputs['Exists'], inp.outputs['Triangle Index'])
    attrs_exist = nodes.new('FunctionNodeBooleanMath')
    attrs_exist.operation = 'AND'
    links.new(tangent_exists, attrs_exist.inputs[0])
    links.new(sign_exists, attrs_exist.inputs[1])
    tangent_valid = nodes.new('FunctionNodeBooleanMath')
    tangent_valid.operation = 'AND'
    links.new(valid.outputs[0], tangent_valid.inputs[0])
    links.new(attrs_exist.outputs[0], tangent_valid.inputs[1])
    links.new(tangent_valid.outputs[0], out.inputs['Tangent Valid'])
    arrange_group(tree)
    return tree


def build_triangle_sample_group(name=None):
    """Return the shared versioned triangle sample group, or create a named copy.

    Valid does not check the UV name, barycentric weights or mesh correspondence.
    """
    if name is None:
        return get_or_create_shared_group('Niagara Skeletal Triangle Sample', _populate_triangle_sample_group, version=1)
    import bpy

    tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    _populate_triangle_sample_group(tree)
    return tree


def _populate_triangle_velocity_group(tree):
    for socket, direction, kind in (
        ('Current Mesh', 'INPUT', 'NodeSocketGeometry'),
        ('Previous Mesh', 'INPUT', 'NodeSocketGeometry'),
        ('Triangle Index', 'INPUT', 'NodeSocketInt'),
        ('Barycentric', 'INPUT', 'NodeSocketVector'),
        ('Delta Time', 'INPUT', 'NodeSocketFloat'),
        ('Velocity', 'OUTPUT', 'NodeSocketVector'),
        ('Valid', 'OUTPUT', 'NodeSocketBool'),
    ):
        s = tree.interface.new_socket(name=socket, in_out=direction, socket_type=kind)
        if socket == 'Barycentric':
            s.default_value = (1.0, 0.0, 0.0)
        elif socket == 'Delta Time':
            s.default_value = 1.0 / 24.0

    nodes, links = tree.nodes, tree.links
    inp = nodes.new('NodeGroupInput')
    out = nodes.new('NodeGroupOutput')
    sample_group = build_triangle_sample_group()
    samples = []
    for mesh in ('Current Mesh', 'Previous Mesh'):
        sample = nodes.new('GeometryNodeGroup')
        sample.node_tree = sample_group
        links.new(inp.outputs[mesh], sample.inputs['Mesh'])
        links.new(inp.outputs['Triangle Index'], sample.inputs['Triangle Index'])
        links.new(inp.outputs['Barycentric'], sample.inputs['Barycentric'])
        samples.append(sample)
    valid_meshes = nodes.new('FunctionNodeBooleanMath')
    valid_meshes.operation = 'AND'
    for index, sample in enumerate(samples):
        links.new(sample.outputs['Valid'], valid_meshes.inputs[index])
    positive_delta = nodes.new('FunctionNodeCompare')
    positive_delta.data_type, positive_delta.operation = 'FLOAT', 'GREATER_THAN'
    links.new(inp.outputs['Delta Time'], positive_delta.inputs[0])
    positive_delta.inputs[1].default_value = 0.0
    valid = nodes.new('FunctionNodeBooleanMath')
    valid.operation = 'AND'
    links.new(valid_meshes.outputs[0], valid.inputs[0])
    links.new(positive_delta.outputs['Result'], valid.inputs[1])
    links.new(valid.outputs[0], out.inputs['Valid'])
    difference = nodes.new('ShaderNodeVectorMath')
    difference.operation = 'SUBTRACT'
    links.new(samples[0].outputs['Position'], difference.inputs[0])
    links.new(samples[1].outputs['Position'], difference.inputs[1])
    reciprocal = nodes.new('ShaderNodeMath')
    reciprocal.operation = 'DIVIDE'
    reciprocal.inputs[0].default_value = 1.0
    links.new(inp.outputs['Delta Time'], reciprocal.inputs[1])
    velocity = nodes.new('ShaderNodeVectorMath')
    velocity.operation = 'SCALE'
    links.new(difference.outputs['Vector'], velocity.inputs[0])
    links.new(reciprocal.outputs[0], velocity.inputs['Scale'])
    switch = nodes.new('GeometryNodeSwitch')
    switch.input_type = 'VECTOR'
    links.new(valid.outputs[0], switch.inputs['Switch'])
    links.new(velocity.outputs['Vector'], switch.inputs['True'])
    links.new(switch.outputs['Output'], out.inputs['Velocity'])
    arrange_group(tree)
    return tree


def build_triangle_velocity_group(name=None):
    """Return the shared versioned triangle velocity group, or create a named copy."""
    if name is None:
        return get_or_create_shared_group('Niagara Skeletal Triangle Velocity', _populate_triangle_velocity_group, version=1)
    import bpy

    tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    _populate_triangle_velocity_group(tree)
    return tree
