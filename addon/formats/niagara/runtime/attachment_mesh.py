"""Sample editable attachment geometry through verified shader buffer lanes."""

import math

import bpy

from .node_groups import arrange_group, get_or_create_shared_group


def create(spec, collection, name):
    if not isinstance(spec, dict) or set(spec) != {'vertices', 'triangles'}:
        raise ValueError('Invalid Niagara attachment mesh')
    vertices, triangles = spec['vertices'], spec['triangles']
    if (not isinstance(vertices, list) or not vertices or not isinstance(triangles, list) or not triangles
            or any(not isinstance(v, list) or len(v) != 3
                   or any(type(x) not in (int, float) or not math.isfinite(x) for x in v) for v in vertices)
            or any(not isinstance(t, list) or len(t) != 3
                   or any(type(i) is not int or not 0 <= i < len(vertices) for i in t) for t in triangles)):
        raise ValueError('Attachment mesh needs valid vertices and triangles')
    mesh = bpy.data.meshes.new(name + ' Attachment')
    obj = None
    try:
        mesh.from_pydata(vertices, [], triangles)
        for face in mesh.polygons:
            face.use_smooth = True
        mesh.update()
        obj = bpy.data.objects.new(mesh.name, mesh)
        collection.objects.link(obj)
        obj.display_type = 'WIRE'
        obj.hide_render = True
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        raise


def _position_group(graph_cls):
    def _build(tree):
        tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Index', in_out='INPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
        g = graph_cls(tree, {}, None)
        src = g.node('NodeGroupInput').outputs
        sink = g.node('NodeGroupOutput')
        vertex = g.integer_math('DIVIDE_FLOOR', src['Index'], 3)
        component = g.integer_math('FLOORED_MODULO', src['Index'], 3)
        pos = g.node('GeometryNodeInputPosition').outputs['Position']
        lookup = g.node('GeometryNodeSampleIndex', 'Attachment vertex')
        lookup.data_type = 'FLOAT_VECTOR'
        lookup.domain = 'POINT'
        lookup.clamp = False
        g.put(lookup.inputs['Geometry'], src['Geometry'])
        g.put(lookup.inputs['Value'], pos)
        g.put(lookup.inputs['Index'], vertex)
        split = g.node('ShaderNodeSeparateXYZ')
        g.put(split.inputs[0], lookup.outputs['Value'])
        axes = g.node('GeometryNodeIndexSwitch', 'Unreal coordinate component')
        axes.data_type = 'FLOAT'
        axes.index_switch_items.clear()
        for _ in 'xyz':
            axes.index_switch_items.new()
        g.put(axes.inputs['Index'], component)
        for i, (axis, scale) in enumerate(zip('XYZ', (100.0, -100.0, 100.0), strict=True)):
            g.put(axes.inputs[str(i)], g.math('MULTIPLY', split.outputs[axis], scale))
        g.put(sink.inputs['Value'], axes.outputs[0])
        arrange_group(tree)

    return get_or_create_shared_group('Niagara Attachment Position', _build, version=1)


def _normal_group(graph_cls):
    def _build(tree):
        tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Index', in_out='INPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Lane', in_out='INPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
        g = graph_cls(tree, {}, None)
        src = g.node('NodeGroupInput').outputs
        sink = g.node('NodeGroupOutput')
        vertex = g.integer_math('DIVIDE_FLOOR', src['Index'], 2)
        component = g.integer_math('FLOORED_MODULO', src['Index'], 2)
        normal = g.node('GeometryNodeInputNormal').outputs['Normal']
        lookup = g.node('GeometryNodeSampleIndex', 'Attachment vertex')
        lookup.data_type = 'FLOAT_VECTOR'
        lookup.domain = 'POINT'
        lookup.clamp = False
        g.put(lookup.inputs['Geometry'], src['Geometry'])
        g.put(lookup.inputs['Value'], normal)
        g.put(lookup.inputs['Index'], vertex)
        split = g.node('ShaderNodeSeparateXYZ')
        g.put(split.inputs[0], lookup.outputs['Value'])
        lanes = g.node('GeometryNodeIndexSwitch', 'Normal lane')
        lanes.data_type = 'FLOAT'
        lanes.index_switch_items.clear()
        for _ in 'xyz':
            lanes.index_switch_items.new()
        g.put(lanes.inputs['Index'], src['Lane'])
        g.put(lanes.inputs['0'], split.outputs['X'])
        g.put(lanes.inputs['1'], g.math('MULTIPLY', split.outputs['Y'], -1.0))
        g.put(lanes.inputs['2'], split.outputs['Z'])
        odd = g.node('FunctionNodeCompare', 'Tangent Z entry')
        odd.data_type = 'INT'
        odd.operation = 'EQUAL'
        inputs = [socket for socket in odd.inputs if socket.enabled]
        g.put(inputs[0], component)
        g.put(inputs[1], 1)
        choice = g.node('GeometryNodeSwitch')
        choice.input_type = 'FLOAT'
        g.put(choice.inputs['Switch'], odd.outputs['Result'])
        g.put(choice.inputs['True'], lanes.outputs[0])
        g.put(sink.inputs['Value'], choice.outputs[0])
        arrange_group(tree)

    return get_or_create_shared_group('Niagara Attachment Normal', _build, version=1)


def sample(graph, kind, lane, index):
    if graph.attachment_geometry is None:
        info = graph.node('GeometryNodeObjectInfo', 'Editable Niagara attachment')
        info.transform_space = 'RELATIVE'
        info.inputs['Object'].default_value = graph.attachment
        graph.attachment_geometry = info.outputs['Geometry']
    if kind == 'position':
        node = graph.node('GeometryNodeGroup', 'Attachment position sample')
        node.node_tree = _position_group(type(graph))
        graph.put(node.inputs['Geometry'], graph.attachment_geometry)
        graph.put(node.inputs['Index'], index)
        return node.outputs['Value'], 'FLOAT'
    node = graph.node('GeometryNodeGroup', 'Attachment normal sample')
    node.node_tree = _normal_group(type(graph))
    graph.put(node.inputs['Geometry'], graph.attachment_geometry)
    graph.put(node.inputs['Index'], index)
    graph.put(node.inputs['Lane'], 'xyz'.index(lane))
    return node.outputs['Value'], 'FLOAT'
