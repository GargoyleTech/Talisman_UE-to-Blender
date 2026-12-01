"""Connect supplied particle triangle coordinates to evaluated mesh fields.

This is a Geometry Nodes building block, not a Niagara RNG, mesh binding, or
CPU VM compiler. The caller owns the selection of triangle coordinates, the
current/previous evaluated geometry, and their shared coordinate space and
face/corner correspondence. Blender face indices are not UE render indices.
"""

import json

from .node_groups import arrange_group, get_or_create_shared_group, remove_new_node_groups
from .skeletal_triangle_sample import build_triangle_sample_group, build_triangle_velocity_group


def _populate_particle_mesh_sample_group(tree):
    """Populate a field group for caller-supplied triangle index and barycentrics."""
    sockets = (
        ('Current Mesh', 'INPUT', 'NodeSocketGeometry'),
        ('Previous Mesh', 'INPUT', 'NodeSocketGeometry'),
        ('Triangle Index', 'INPUT', 'NodeSocketInt'),
        ('Barycentric', 'INPUT', 'NodeSocketVector'),
        ('Delta Time', 'INPUT', 'NodeSocketFloat'),
        ('UV Map', 'INPUT', 'NodeSocketString'),
        ('Tangent Attribute', 'INPUT', 'NodeSocketString'),
        ('Handedness Attribute', 'INPUT', 'NodeSocketString'),
        ('Position', 'OUTPUT', 'NodeSocketVector'),
        ('Velocity', 'OUTPUT', 'NodeSocketVector'),
        ('Normal', 'OUTPUT', 'NodeSocketVector'),
        ('Binormal', 'OUTPUT', 'NodeSocketVector'),
        ('Tangent', 'OUTPUT', 'NodeSocketVector'),
        ('UV', 'OUTPUT', 'NodeSocketVector'),
        ('Valid', 'OUTPUT', 'NodeSocketBool'),
        ('Velocity Valid', 'OUTPUT', 'NodeSocketBool'),
        ('Tangent Valid', 'OUTPUT', 'NodeSocketBool'),
    )
    for socket, direction, kind in sockets:
        entry = tree.interface.new_socket(name=socket, in_out=direction, socket_type=kind)
        defaults = {'Barycentric': (1.0, 0.0, 0.0), 'Delta Time': 1.0 / 24.0,
                    'UV Map': 'UVMap', 'Tangent Attribute': 'tangent',
                    'Handedness Attribute': 'tangent_sign'}
        if direction == 'INPUT' and socket in defaults:
            entry.default_value = defaults[socket]

    nodes, links = tree.nodes, tree.links
    source, target = nodes.new('NodeGroupInput'), nodes.new('NodeGroupOutput')
    sample = nodes.new('GeometryNodeGroup')
    sample.node_tree = build_triangle_sample_group()
    velocity = nodes.new('GeometryNodeGroup')
    velocity.node_tree = build_triangle_velocity_group()
    for input_name, sample_name in (('Current Mesh', 'Mesh'), ('Triangle Index', 'Triangle Index'),
                                    ('Barycentric', 'Barycentric'), ('UV Map', 'UV Map'),
                                    ('Tangent Attribute', 'Tangent Attribute'),
                                    ('Handedness Attribute', 'Handedness Attribute')):
        links.new(source.outputs[input_name], sample.inputs[sample_name])
    for input_name in ('Current Mesh', 'Previous Mesh', 'Triangle Index', 'Barycentric', 'Delta Time'):
        links.new(source.outputs[input_name], velocity.inputs[input_name])
    for output_name in ('Position', 'Normal', 'Binormal', 'Tangent', 'UV', 'Valid', 'Tangent Valid'):
        links.new(sample.outputs[output_name], target.inputs[output_name])
    links.new(velocity.outputs['Velocity'], target.inputs['Velocity'])
    links.new(velocity.outputs['Valid'], target.inputs['Velocity Valid'])
    arrange_group(tree)
    return tree


def build_particle_mesh_sample_group(name=None):
    if name is None:
        return get_or_create_shared_group(
            'Niagara Particle Skeletal Sample', _populate_particle_mesh_sample_group, version=1)
    import bpy

    before = set(bpy.data.node_groups)
    try:
        tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
        return _populate_particle_mesh_sample_group(tree)
    except Exception:
        remove_new_node_groups(before)
        raise


def expression(graph, expr):
    """Compile a ``skeletal_sample`` scalar expression against explicit objects.

    Args are triangle index, three barycentric weights and delta time. The
    binding chooses evaluated Blender mesh objects; both must already be in
    corresponding topology and the intended particle coordinate space.
    """
    fields = {'position': 'Position', 'velocity': 'Velocity', 'normal': 'Normal',
              'binormal': 'Binormal', 'tangent': 'Tangent', 'uv': 'UV',
              'valid': 'Valid', 'velocity_valid': 'Velocity Valid',
              'tangent_valid': 'Tangent Valid'}
    if (set(expr) != {'op', 'binding', 'field', 'component', 'args'}
            or expr['binding'] not in graph.skeletal_meshes or expr['field'] not in fields
            or not isinstance(expr['args'], list) or len(expr['args']) != 5):
        raise ValueError('Invalid skeletal mesh sample expression')
    field, component = expr['field'], expr['component']
    if field.endswith('valid') or field == 'valid':
        if component is not None:
            raise ValueError('Validity sample must have a null component')
    elif component not in (('x', 'y') if field == 'uv' else ('x', 'y', 'z')):
        raise ValueError('Invalid skeletal sample component')
    args = [graph.expr(value) for value in expr['args']]
    if args[0][1] != 'INT' or any(kind not in {'FLOAT', 'INT'} for _, kind in args[1:]):
        raise ValueError('Skeletal sample requires an integer face and scalar weights/delta')
    sample_key = ('skeletal_sample', expr['binding'], json.dumps(expr['args'], sort_keys=True))
    node = graph.expression_nodes.get(sample_key)
    if node is None:
        binding = graph.skeletal_meshes[expr['binding']]
        if graph.skeletal_sample_group is None:
            graph.skeletal_sample_group = build_particle_mesh_sample_group()
        node = graph.node('GeometryNodeGroup', 'Supplied skeletal mesh sample')
        node.node_tree = graph.skeletal_sample_group
        for key, socket in (('current', 'Current Mesh'), ('previous', 'Previous Mesh')):
            geometry = graph.object_geometry(binding[key], 'Supplied ' + key + ' mesh', binding.get('space', 'RELATIVE'))
            graph.put(node.inputs[socket], geometry)
        for key, socket in (('uv_map', 'UV Map'), ('tangent', 'Tangent Attribute'),
                            ('handedness', 'Handedness Attribute')):
            node.inputs[socket].default_value = binding[key]
        graph.put(node.inputs['Triangle Index'], args[0][0])
        combine = graph.node('ShaderNodeCombineXYZ')
        for i, axis in enumerate('XYZ'):
            graph.put(combine.inputs[axis], args[i + 1][0])
        graph.put(node.inputs['Barycentric'], combine.outputs['Vector'])
        graph.put(node.inputs['Delta Time'], args[4][0])
        graph.expression_nodes[sample_key] = node
    result = node.outputs[fields[field]]
    if component is None:
        return result, 'BOOLEAN'
    return graph.separate_xyz(result)[component.upper()], 'FLOAT'


def random_triangle_expression(graph, expr):
    """Preview a uniform single-region triangle and UE barycentric weights.

    The current mesh must contain precisely the region's triangles, in the
    same face order used by the skeletal sampler. Random inputs are caller
    supplied fractions in [0, 1), not UE's reconstructed random streams.
    """
    if (set(expr) != {'op', 'binding', 'component', 'args'}
            or expr['binding'] not in graph.skeletal_meshes
            or expr['component'] not in (0, 1, 2, 3)
            or not isinstance(expr['args'], list) or len(expr['args']) != 3):
        raise ValueError('Invalid random skeletal triangle expression')
    args = [graph.expr(value) for value in expr['args']]
    if any(kind not in {'FLOAT', 'INT'} for _, kind in args):
        raise ValueError('Random triangle fractions must be scalar')
    r, u, v = (value for value, _ in args)
    if expr['component'] == 0:
        def _build_random_tri(tree):
            tree.interface.new_socket(name='Mesh', in_out='INPUT', socket_type='NodeSocketGeometry')
            tree.interface.new_socket(name='Fraction', in_out='INPUT', socket_type='NodeSocketFloat')
            tree.interface.new_socket(name='Triangle Index', in_out='OUTPUT', socket_type='NodeSocketInt')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput').outputs
            sink = inner.node('NodeGroupOutput')
            size = inner.node('GeometryNodeAttributeDomainSize', 'Region triangle count')
            size.component = 'MESH'
            inner.put(size.inputs['Geometry'], source['Mesh'])
            count = size.outputs['Face Count']
            selected = inner.math('FLOOR', inner.math('MULTIPLY', inner.math('MAXIMUM', 0.0, inner.math('MINIMUM', source['Fraction'], 0.99999994)), count))
            switch = inner.node('GeometryNodeSwitch', 'Invalid empty region')
            switch.input_type = 'INT'
            inner.put(switch.inputs['Switch'], inner.math('GREATER_THAN', count, 0))
            inner.put(switch.inputs['False'], -1)
            inner.put(switch.inputs['True'], selected)
            inner.put(sink.inputs['Triangle Index'], switch.outputs['Output'])
            arrange_group(tree)

        geometry = graph.object_geometry(graph.skeletal_meshes[expr['binding']]['current'],
                                         'Random triangle region mesh', 'RELATIVE')
        group = get_or_create_shared_group('Niagara Random Triangle Index', _build_random_tri, version=1)
        node = graph.node('GeometryNodeGroup', 'Random triangle index')
        node.node_tree = group
        graph.put(node.inputs['Mesh'], geometry)
        graph.put(node.inputs['Fraction'], r)
        return node.outputs['Triangle Index'], 'INT'
    return _barycentric_weight(graph, expr, u, v)


def _barycentric_weight(graph, expr, u, v):
    key = ('barycentric_weights', json.dumps(expr['args'][-2:], sort_keys=True))
    if key not in graph.expression_nodes:
        def _build_barycentric(tree):
            tree.interface.new_socket(name='U', in_out='INPUT', socket_type='NodeSocketFloat')
            tree.interface.new_socket(name='V', in_out='INPUT', socket_type='NodeSocketFloat')
            for name in ('W0', 'W1', 'W2'):
                tree.interface.new_socket(name=name, in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput').outputs
            sink = inner.node('NodeGroupOutput')
            sqrt_u = inner.math('SQRT', inner.clamp(source['U']))
            vc = inner.clamp(source['V'])
            inner.put(sink.inputs['W0'], inner.math('SUBTRACT', 1.0, sqrt_u))
            inner.put(sink.inputs['W1'], inner.math('MULTIPLY', sqrt_u, inner.math('SUBTRACT', 1.0, vc)))
            inner.put(sink.inputs['W2'], inner.math('MULTIPLY', sqrt_u, vc))
            arrange_group(tree)

        group = get_or_create_shared_group('Niagara Triangle Barycentric', _build_barycentric, version=1)
        node = graph.node('GeometryNodeGroup', 'Triangle barycentric weights')
        node.node_tree = group
        graph.put(node.inputs['U'], u)
        graph.put(node.inputs['V'], v)
        graph.expression_nodes[key] = (node.outputs['W0'], node.outputs['W1'], node.outputs['W2'])
    return graph.expression_nodes[key][expr['component'] - 1], 'FLOAT'


def area_random_triangle_expression(graph, expr):
    """Preview a single region using areas baked from the current base mesh.

    Args are independent alias bucket/coin fractions and barycentric u/v.
    The unmodified base mesh must be the triangulated region in sampler order;
    modifiers changing topology or area invalidate that correspondence. Rebuild
    the emitter after reference mesh edits. This is not UE render data or RNG.
    """
    if (set(expr) != {'op', 'binding', 'component', 'args'}
            or expr['binding'] not in graph.skeletal_meshes
            or expr['component'] not in (0, 1, 2, 3)
            or not isinstance(expr['args'], list) or len(expr['args']) != 4):
        raise ValueError('Invalid area-weighted skeletal triangle expression')
    args = [graph.expr(value) for value in expr['args']]
    if any(kind not in {'FLOAT', 'INT'} for _, kind in args):
        raise ValueError('Random triangle fractions must be scalar')
    if expr['component'] != 0:
        return _barycentric_weight(graph, expr, args[2][0], args[3][0])
    from .skeletal_area_sampling import build_region_area_sampler
    mesh = graph.skeletal_meshes[expr['binding']]['current'].data
    vertices = [tuple(vertex.co) for vertex in mesh.vertices]
    triangles = [tuple(poly.vertices) for poly in mesh.polygons]
    node = graph.node('GeometryNodeGroup', 'Reference region area sampler')
    node.node_tree = build_region_area_sampler(vertices, triangles)
    graph.put(node.inputs['Bucket'], args[0][0])
    graph.put(node.inputs['Coin'], args[1][0])
    return node.outputs['Triangle Index'], 'INT'
