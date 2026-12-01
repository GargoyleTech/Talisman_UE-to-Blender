"""Geometry Nodes decoder for float4 vertex-animation-buffer positions.

The source mesh must retain shader vertex order. Buffer geometry contains one
point per 16-byte record, with its point position holding the decoded XYZ. The
caller determines frame count, subimage timing, and coordinate/unit conversion.
Optional custom-normal rotation uses source corner normals. Animated tangents
can be exposed as a corner attribute for preview materials.
"""
import math
import bpy
from . import mesh_displacement
from .node_graph import _Graph
from .node_groups import arrange_group, get_or_create_shared_group

AUTHORED_NORMAL = ".talisman_vab_authored_normal"

GROUP_NAME = 'Talisman VAB Position Displacement'
ROTATION_GROUP_NAME = 'Talisman VAB Quaternion Rotate'


def create_buffer(name, records, collection, scale=(1.0, 1.0, 1.0), quaternions=None,
                  quaternion_axis_sign=(1.0, 1.0, 1.0), *, hide=True):
    """Create scene-stored point geometry from ordered decoded record XYZ values.

    ``records`` is an iterable of XYZ or XYZW sequences, in frame-major order.
    Scale optionally converts the displacement's coordinate axes and units.
    Optional XYZW quaternions must match record count; axis signs perform the
    quaternion basis conversion, independently of displacement units.
    """
    if len(scale) != 3 or not all(math.isfinite(float(x)) for x in scale):
        raise ValueError('VAB scale must have three finite components')
    coords = []
    for row in records:
        if len(row) < 3 or not all(math.isfinite(float(x)) for x in row[:3]):
            raise ValueError('VAB records must contain finite XYZ values')
        coords.extend(float(row[i]) * scale[i] for i in range(3))
    if not coords:
        raise ValueError('VAB buffer cannot be empty')
    # The coordinate conversion for a quaternion is a basis change, not a
    # position/unit scale. For Y reflection, use (-1, 1, -1).
    if quaternions is not None:
        qs = [tuple(float(x) for x in q) for q in quaternions]
        if (len(qs) != len(coords) // 3 or len(quaternion_axis_sign) != 3
                or any(x not in (-1, 1) for x in quaternion_axis_sign)
                or any(len(q) != 4 or not all(math.isfinite(x) for x in q) for q in qs)):
            raise ValueError('VAB quaternions must be finite XYZW records matching positions')
    mesh = bpy.data.meshes.new(name)
    try:
        mesh.vertices.add(len(coords) // 3)
        mesh.vertices.foreach_set('co', coords)
        if quaternions is not None:
            xyz = mesh.attributes.new('.talisman_vab_quaternion_xyz', 'FLOAT_VECTOR', 'POINT')
            xyz.data.foreach_set('vector', [q[i] * quaternion_axis_sign[i] for q in qs for i in range(3)])
            w = mesh.attributes.new('.talisman_vab_quaternion_w', 'FLOAT', 'POINT')
            w.data.foreach_set('value', [q[3] for q in qs])
        return link_buffer(name, mesh, collection, hide=hide)
    except Exception:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise


def link_buffer(name, mesh, collection, *, hide=False):
    obj = bpy.data.objects.new(name, mesh)
    try:
        collection.objects.link(obj)
        obj.hide_render = True
        if hide and obj.name in bpy.context.view_layer.objects:
            obj.hide_set(True)
        return obj
    except Exception:
        bpy.data.objects.remove(obj, do_unlink=True)
        raise


def _frame_samples(graph, inputs):
    """Keep the shader's float frame addressing and truncation before interpolation."""
    t = graph.math('ADD', inputs['Subimage'], 0.5)
    current = graph.math('TRUNC', t)
    alpha = graph.math('SUBTRACT', t, current)
    count = graph.math('MAXIMUM', inputs['Frame Count'], 1)
    base = graph.math('ADD', current, count)
    frames = (graph.math('MODULO', graph.math('SUBTRACT', base, 1), count),
              graph.math('MODULO', base, count))
    indices = [graph.math('ADD', graph.math('MULTIPLY', frame, inputs['Vertex Count']), inputs['Vertex ID'])
               for frame in frames]
    return indices, alpha


def _interpolated_sample(graph, buffer, field, kind, indices, alpha):
    values = []
    for index in indices:
        sample = graph.node('GeometryNodeSampleIndex')
        sample.data_type = kind
        sample.domain = 'POINT'
        sample.clamp = False
        graph.put(sample.inputs['Geometry'], buffer)
        graph.put(sample.inputs['Value'], field)
        graph.put(sample.inputs['Index'], index)
        values.append(sample.outputs['Value'])
    first, second = values
    if kind == 'FLOAT_VECTOR':
        delta = graph.vector_math('SUBTRACT', second, first)
        return graph.vector_math('ADD', first, graph.vector_math('SCALE', delta, alpha))
    delta = graph.math('SUBTRACT', second, first)
    return graph.math('ADD', first, graph.math('MULTIPLY', delta, alpha))


def _populate_position_group(group):
    for in_out, socket_type, label in (
        ('INPUT', 'NodeSocketGeometry', 'Geometry'),
        ('INPUT', 'NodeSocketGeometry', 'Buffer'),
        ('INPUT', 'NodeSocketInt', 'Vertex ID'),
        ('INPUT', 'NodeSocketInt', 'Vertex Count'),
        ('INPUT', 'NodeSocketInt', 'Frame Count'),
        ('INPUT', 'NodeSocketFloat', 'Subimage'),
        ('OUTPUT', 'NodeSocketGeometry', 'Geometry'),
        ('OUTPUT', 'NodeSocketVector', 'Displacement'),
    ):
        socket = group.interface.new_socket(name=label, in_out=in_out, socket_type=socket_type)
        if label in ('Vertex Count', 'Frame Count'):
            socket.default_value = 1
            socket.min_value = 1
    graph = _Graph(group, {}, None)
    inputs = graph.node('NodeGroupInput').outputs
    outputs = graph.node('NodeGroupOutput').inputs
    indices, alpha = _frame_samples(graph, inputs)
    position = graph.node('GeometryNodeInputPosition').outputs['Position']
    displacement = _interpolated_sample(graph, inputs['Buffer'], position, 'FLOAT_VECTOR', indices, alpha)
    move = graph.node('GeometryNodeSetPosition')
    graph.put(move.inputs['Geometry'], inputs['Geometry'])
    graph.put(move.inputs['Offset'], displacement)
    graph.put(outputs['Geometry'], move.outputs['Geometry'])
    graph.put(outputs['Displacement'], displacement)
    arrange_group(group)


def create_group(name=None):
    """Return the shared versioned VAB position displacement group, or create a named copy."""
    if name is None:
        return get_or_create_shared_group(GROUP_NAME, _populate_position_group, version=1)
    group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    _populate_position_group(group)
    return group


def validate(source, attributes, renderer, settings):
    """Validate the VAB buffer and per-particle subimage binding."""
    if (not isinstance(settings, dict) or not {'buffer', 'vertex_count', 'frame_count', 'subimage_attribute'} <= set(settings)
            or set(settings) - {'buffer', 'vertex_count', 'frame_count', 'subimage_attribute',
                                'rotate_normals', 'rotate_tangents'}):
        raise ValueError('VAB requires buffer, vertex_count, frame_count and subimage_attribute')
    buffer = bpy.data.objects.get(settings['buffer']) if isinstance(settings['buffer'], str) else None
    vertex_count, frame_count = settings['vertex_count'], settings['frame_count']
    if (source.type != 'MESH' or type(vertex_count) is not int or vertex_count < 1
            or len(source.data.vertices) != vertex_count or type(frame_count) is not int or frame_count < 1
            or buffer is None or buffer.type != 'MESH'
            or len(buffer.data.vertices) < vertex_count * frame_count):
        raise ValueError('VAB buffer and source vertex counts do not match')
    if 'rotate_normals' in settings and type(settings['rotate_normals']) is not bool:
        raise ValueError('VAB rotate_normals must be boolean')
    if 'rotate_tangents' in settings and type(settings['rotate_tangents']) is not bool:
        raise ValueError('VAB rotate_tangents must be boolean')
    if settings.get('rotate_tangents'):
        tangent = source.data.attributes.get('ff7r_tangent')
        if (not settings.get('rotate_normals') or tangent is None
                or tangent.domain != 'POINT' or tangent.data_type != 'FLOAT_VECTOR'):
            raise ValueError('VAB tangent rotation needs source tangents and animated normals')
    if settings.get('rotate_normals'):
        for name, kind in (('.talisman_vab_quaternion_xyz', 'FLOAT_VECTOR'), ('.talisman_vab_quaternion_w', 'FLOAT')):
            attr = buffer.data.attributes.get(name)
            if attr is None or attr.domain != 'POINT' or attr.data_type != kind:
                raise ValueError('VAB normal rotation requires quaternion buffer attributes')
    if attributes.get(settings['subimage_attribute']) != 'FLOAT':
        raise ValueError('VAB subimage_attribute must name a FLOAT particle attribute')
    if renderer.get('facing', 'default') != 'default' or any(k in renderer for k in ('bee_wing_flap', 'soft_vat')):
        raise ValueError('VAB currently supports default facing without other deformation')


def store_vertex_id(graph, mesh_geometry, rotate_normals=False):
    store = graph.node('GeometryNodeStoreNamedAttribute', 'VAB source vertex ID')
    store.data_type = 'INT'
    store.domain = 'POINT'
    store.inputs['Name'].default_value = '.talisman_vab_vertex_id'
    graph.put(store.inputs['Geometry'], mesh_geometry)
    graph.put(store.inputs['Value'], graph.node('GeometryNodeInputIndex').outputs['Index'])
    geometry = store.outputs['Geometry']
    if rotate_normals:
        normal = graph.node('GeometryNodeInputNormal', 'VAB source corner normal')
        authored = graph.node('GeometryNodeInputNamedAttribute', 'Authored VAB vertex normal')
        authored.data_type = 'FLOAT_VECTOR'
        authored.inputs['Name'].default_value = AUTHORED_NORMAL
        normal_value = graph.switch('VECTOR', authored.outputs['Exists'], authored.outputs['Attribute'],
                                    normal.outputs['Normal'])
        capture = graph.node('GeometryNodeStoreNamedAttribute', 'Preserve VAB source normals')
        capture.data_type = 'FLOAT_VECTOR'; capture.domain = 'CORNER'
        capture.inputs['Name'].default_value = '.talisman_vab_source_normal'
        graph.put(capture.inputs['Geometry'], geometry)
        graph.put(capture.inputs['Value'], normal_value)
        geometry = capture.outputs['Geometry']
    return geometry


def deform(graph, instances, renderer, settings, orientation):
    """Decode the particle subimage on realized vertices in the instance frame."""
    realize = graph.node('GeometryNodeRealizeInstances', 'VAB vertices')
    graph.put(realize.inputs['Geometry'], instances)
    buffer = graph.object_geometry(bpy.data.objects[settings['buffer']], 'VAB displacement buffer')
    vertex = graph.named_attribute('.talisman_vab_vertex_id', 'INT')
    decode = graph.node('GeometryNodeGroup', 'VAB position decoder')
    if graph.vab_position_group is None:
        graph.vab_position_group = create_group()
    decode.node_tree = graph.vab_position_group
    graph.put(decode.inputs['Geometry'], realize.outputs['Geometry'])
    vab_inputs = {
        'Buffer': buffer, 'Vertex ID': vertex,
        'Vertex Count': settings['vertex_count'], 'Frame Count': settings['frame_count'],
        'Subimage': graph.attribute(settings['subimage_attribute'])[0],
    }
    for socket, value in vab_inputs.items():
        graph.put(decode.inputs[socket], value)
    geometry = mesh_displacement.apply(graph, realize.outputs['Geometry'], decode.outputs['Displacement'],
                                       renderer, 'VAB', orientation=orientation)
    if settings.get('rotate_normals'):
        if graph.vab_rotation_group is None:
            graph.vab_rotation_group = create_rotation_group()
        math_node = graph.vector_math

        def rotate_source(name, attribute):
            source = graph.named_attribute(attribute, 'FLOAT_VECTOR')
            rotation = graph.node('GeometryNodeGroup', 'VAB ' + name + ' rotation')
            rotation.node_tree = graph.vab_rotation_group
            for socket, value in vab_inputs.items():
                graph.put(rotation.inputs[socket], value)
            graph.put(rotation.inputs['Vector'], source)
            direction = rotation.outputs['Vector']
            if scale := renderer.get('scale_attribute'):
                direction = math_node('DIVIDE', direction, graph.attribute(scale)[0])
            if orientation is not None:
                rotate = graph.node('ShaderNodeVectorRotate', 'Rotate VAB ' + name + ' with instance')
                rotate.rotation_type = 'EULER_XYZ'
                graph.put(rotate.inputs['Vector'], direction)
                graph.put(rotate.inputs['Rotation'], orientation)
                direction = rotate.outputs['Vector']
            return direction

        normal = math_node('NORMALIZE', rotate_source('normal', '.talisman_vab_source_normal'))
        if settings.get('rotate_tangents'):
            tangent = rotate_source('tangent', 'ff7r_tangent')
            along_normal = math_node('SCALE', normal, math_node('DOT_PRODUCT', tangent, normal))
            tangent = math_node('NORMALIZE', math_node('SUBTRACT', tangent, along_normal))
            for name, vector in (('normal', normal), ('tangent', tangent)):
                store = graph.node('GeometryNodeStoreNamedAttribute', 'VAB animated ' + name)
                store.data_type = 'FLOAT_VECTOR'
                store.domain = 'CORNER'
                store.inputs['Name'].default_value = 'niagara_vab_' + name
                graph.put(store.inputs['Geometry'], geometry)
                graph.put(store.inputs['Value'], vector)
                geometry = store.outputs['Geometry']
        set_normal = graph.node('GeometryNodeSetMeshNormal', 'Apply VAB animated normals')
        set_normal.mode = 'FREE'; set_normal.domain = 'CORNER'
        graph.put(set_normal.inputs['Mesh'], geometry)
        graph.put(set_normal.inputs['Custom Normal'], normal)
        geometry = set_normal.outputs['Mesh']
    return geometry


def _populate_rotation_group(g):
    for direction, kind, label in (
        ('INPUT', 'NodeSocketGeometry', 'Buffer'), ('INPUT', 'NodeSocketInt', 'Vertex ID'),
        ('INPUT', 'NodeSocketInt', 'Vertex Count'), ('INPUT', 'NodeSocketInt', 'Frame Count'),
        ('INPUT', 'NodeSocketFloat', 'Subimage'), ('INPUT', 'NodeSocketVector', 'Vector'),
        ('OUTPUT', 'NodeSocketVector', 'Vector')):
        socket = g.interface.new_socket(name=label, in_out=direction, socket_type=kind)
        if label in ('Vertex Count', 'Frame Count'):
            socket.default_value, socket.min_value = 1, 1
    graph = _Graph(g, {}, None)
    inputs = graph.node('NodeGroupInput').outputs
    output = graph.node('NodeGroupOutput')
    indices, alpha = _frame_samples(graph, inputs)

    def component(name, kind):
        field = graph.named_attribute('.talisman_vab_quaternion_' + name, kind)
        return _interpolated_sample(graph, inputs['Buffer'], field, kind, indices, alpha)

    xyz = component('xyz', 'FLOAT_VECTOR')
    w = component('w', 'FLOAT')
    vec = graph.vector_math
    squared = graph.math('ADD', vec('DOT_PRODUCT', xyz, xyz), graph.math('MULTIPLY', w, w))
    inverse = graph.math('DIVIDE', 1.0, graph.math('SQRT', squared))
    xyz, w = vec('SCALE', xyz, inverse), graph.math('MULTIPLY', w, inverse)
    v = inputs['Vector']
    # v + 2 * cross(q.xyz, cross(q.xyz, v) + q.w * v)
    cross = vec('ADD', vec('CROSS_PRODUCT', xyz, v), vec('SCALE', v, w))
    rotated = vec('ADD', v, vec('SCALE', vec('CROSS_PRODUCT', xyz, cross), 2.0))
    graph.put(output.inputs['Vector'], rotated)
    arrange_group(g)


def create_rotation_group(name=None):
    """Return the shared versioned VAB quaternion rotation group, or create a named copy."""
    if name is None:
        return get_or_create_shared_group(ROTATION_GROUP_NAME, _populate_rotation_group, version=1)
    g = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    _populate_rotation_group(g)
    return g
