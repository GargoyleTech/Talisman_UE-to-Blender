"""Apply a decoded local mesh displacement to realized particle instances."""

from .node_groups import arrange_group, get_or_create_shared_group


def _displacement_group(graph_cls):
    def _build(tree):
        tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Offset', in_out='INPUT', socket_type='NodeSocketVector')
        scale = tree.interface.new_socket(name='Scale', in_out='INPUT', socket_type='NodeSocketVector')
        scale.default_value = (1.0, 1.0, 1.0)
        tree.interface.new_socket(name='Apply Scale', in_out='INPUT', socket_type='NodeSocketBool')
        tree.interface.new_socket(name='Rotation', in_out='INPUT', socket_type='NodeSocketVector')
        tree.interface.new_socket(name='Apply Rotation', in_out='INPUT', socket_type='NodeSocketBool')
        tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')

        g = graph_cls(tree, {}, None)
        src = g.node('NodeGroupInput').outputs
        sink = g.node('NodeGroupOutput')
        scaled = g.vector_math('MULTIPLY', src['Offset'], src['Scale'])
        value = g.switch('VECTOR', src['Apply Scale'], scaled, src['Offset'])
        rotate = g.node('ShaderNodeVectorRotate', 'Rotate displacement')
        rotate.rotation_type = 'EULER_XYZ'
        g.put(rotate.inputs['Vector'], value)
        g.put(rotate.inputs['Rotation'], src['Rotation'])
        value = g.switch('VECTOR', src['Apply Rotation'], rotate.outputs['Vector'], value)
        move = g.node('GeometryNodeSetPosition', 'Apply mesh displacement')
        g.put(move.inputs['Geometry'], src['Geometry'])
        g.put(move.inputs['Offset'], value)
        g.put(sink.inputs['Geometry'], move.outputs['Geometry'])
        arrange_group(tree)

    return get_or_create_shared_group('Niagara Mesh Displacement', _build, version=1)


def apply(graph, geometry, value, renderer, label, *, orientation=None, rotation_attribute=None):
    node = graph.node('GeometryNodeGroup', label + ' displacement')
    node.node_tree = _displacement_group(type(graph))
    graph.put(node.inputs['Geometry'], geometry)
    graph.put(node.inputs['Offset'], value)
    if scale := renderer.get('scale_attribute'):
        graph.put(node.inputs['Scale'], graph.attribute(scale)[0])
        graph.put(node.inputs['Apply Scale'], True)
    if orientation is not None or rotation_attribute:
        graph.put(node.inputs['Rotation'],
                  graph.attribute(rotation_attribute)[0] if rotation_attribute else orientation)
        graph.put(node.inputs['Apply Rotation'], True)
    return node.outputs['Geometry']
