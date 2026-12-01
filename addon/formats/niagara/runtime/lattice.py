"""Address cooked row-major texels and voxels with integer Geometry Nodes."""

from .node_groups import arrange_group, get_or_create_shared_group


def axis_neighbors_group(graph_cls):
    """Return the shared versioned lattice axis addressing node group."""
    def _build(tree):
        tree.interface.new_socket(name='Coordinate', in_out='INPUT', socket_type='NodeSocketFloat')
        size_sock = tree.interface.new_socket(name='Size', in_out='INPUT', socket_type='NodeSocketInt')
        size_sock.default_value = 1
        size_sock.min_value = 1
        tree.interface.new_socket(name='Wrap', in_out='INPUT', socket_type='NodeSocketBool')
        linear_sock = tree.interface.new_socket(name='Linear', in_out='INPUT', socket_type='NodeSocketBool')
        linear_sock.default_value = True
        tree.interface.new_socket(name='Low', in_out='OUTPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='High', in_out='OUTPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Fraction', in_out='OUTPUT', socket_type='NodeSocketFloat')

        g = graph_cls(tree, {}, None)
        src = g.node('NodeGroupInput').outputs
        sink = g.node('NodeGroupOutput')

        safe_size = g.integer_math('MAXIMUM', src['Size'], 1)
        cmp_multi = g.node('FunctionNodeCompare')
        cmp_multi.data_type = 'INT'
        cmp_multi.operation = 'GREATER_THAN'
        a, b = [s for s in cmp_multi.inputs if s.enabled]
        g.put(a, src['Size'])
        g.put(b, 1)
        multi = cmp_multi.outputs['Result']

        scaled = g.math('MULTIPLY', src['Coordinate'], safe_size)
        position = g.switch('FLOAT', src['Linear'], g.math('SUBTRACT', scaled, 0.5), scaled)
        low = g.math('FLOOR', position)

        def bound(index):
            wrapped = g.integer_math('FLOORED_MODULO', index, safe_size)
            max_idx = g.integer_math('SUBTRACT', safe_size, 1)
            clamped = g.integer_math('MINIMUM', g.integer_math('MAXIMUM', index, 0), max_idx)
            return g.switch('INT', src['Wrap'], wrapped, clamped)

        low_idx = bound(low)
        high_idx = bound(g.integer_math('ADD', low, 1))
        frac = g.math('SUBTRACT', position, low)

        g.put(sink.inputs['Low'], g.switch('INT', multi, low_idx, 0))
        g.put(sink.inputs['High'], g.switch('INT', multi, g.switch('INT', src['Linear'], high_idx, 0), 0))
        g.put(sink.inputs['Fraction'], g.switch('FLOAT', multi, g.switch('FLOAT', src['Linear'], frac, 0.0), 0.0))
        arrange_group(tree)

    return get_or_create_shared_group('Niagara Lattice Axis Neighbors', _build, version=1)


def axis_neighbors(graph, coordinate, size, wrapping, *, linear):
    if isinstance(size, int) and size == 1:
        return 0, 0, 0.0
    node = graph.node('GeometryNodeGroup', 'Lattice axis neighbors')
    node.node_tree = axis_neighbors_group(type(graph))
    graph.put(node.inputs['Coordinate'], coordinate)
    graph.put(node.inputs['Size'], size)
    graph.put(node.inputs['Wrap'], wrapping)
    graph.put(node.inputs['Linear'], linear)
    return node.outputs['Low'], node.outputs['High'], node.outputs['Fraction']


def texel_index(graph, dims, x, y, z):
    row = y if type(z) is int and z == 0 else graph.integer_math('MULTIPLY_ADD', z, dims[1], y)
    return x if type(row) is int and row == 0 else graph.integer_math('MULTIPLY_ADD', row, dims[0], x)
