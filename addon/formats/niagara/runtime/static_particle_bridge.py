"""Preview cooked static-mesh triangle samples against an imported mesh."""

import json

from .skeletal_particle_bridge import _barycentric_weight


def expression(g, expr):
    if (set(expr) != {'op', 'binding', 'component', 'args'} or
            expr['binding'] not in g.skeletal_meshes or not isinstance(expr['args'], list)):
        raise ValueError('Invalid static mesh sampling expression')
    binding = g.skeletal_meshes[expr['binding']]
    if expr['op'] == 'static_random_tri':
        if len(expr['args']) != 4 or expr['component'] not in (0, 1, 2, 3):
            raise ValueError('Invalid random static triangle expression')
        args = [g.expr(value) for value in expr['args']]
        if any(kind not in {'FLOAT', 'INT'} for _, kind in args):
            raise ValueError('Random static triangle inputs must be scalar')
        if expr['component']:
            return _barycentric_weight(g, expr, args[2][0], args[3][0])
        sections = binding.get('sections')
        if (not isinstance(sections, list) or not sections or any(
                not isinstance(section, list) or len(section) != 2 or
                any(type(value) is not int or value < 0 for value in section) or section[1] == 0
                for section in sections)):
            raise ValueError('Static mesh has no verified triangle sections')
        section_index = g.math('FLOOR', g.math('MULTIPLY',
            g.math('MINIMUM', g.math('MAXIMUM', args[0][0], 0.0), 0.99999994), len(sections)))
        selected = []
        for column in (0, 1):
            switch = g.node('GeometryNodeIndexSwitch', 'Static mesh section')
            switch.data_type = 'INT'
            switch.index_switch_items.clear()
            for _ in sections:
                switch.index_switch_items.new()
            g.put(switch.inputs['Index'], section_index)
            for index, section in enumerate(sections):
                g.put(switch.inputs[str(index)], section[column])
            selected.append(switch.outputs[0])
        tri_index = g.math('FLOOR', g.math('MULTIPLY',
            g.math('MINIMUM', g.math('MAXIMUM', args[1][0], 0.0), 0.99999994), selected[1]))
        return g.integer_math('ADD', selected[0], tri_index), 'INT'

    if len(expr['args']) != 4 or expr['component'] not in (0, 1, 2, 3):
        raise ValueError('Invalid static mesh color expression')
    cache_key = ('static_mesh_color', expr['binding'], json.dumps(expr['args'], sort_keys=True))
    if cache_key not in g.expression_nodes:
        args = [g.expr(value) for value in expr['args']]
        if args[0][1] != 'INT' or any(kind not in {'FLOAT', 'INT'} for _, kind in args[1:]):
            raise ValueError('Static mesh color needs a triangle and barycentric weights')
        mesh = g.object_geometry(binding['current'], 'Static mesh colors', 'ORIGINAL')
        color = g.node('GeometryNodeInputNamedAttribute', 'Static mesh vertex colors')
        color.data_type = 'FLOAT_COLOR'
        color.inputs['Name'].default_value = 'Color'
        separate = g.node('FunctionNodeSeparateColor')
        g.put(separate.inputs['Color'], color.outputs['Attribute'])
        face = g.node('GeometryNodeInputIndex')

        def sample(domain, kind, field, index):
            node = g.node('GeometryNodeSampleIndex', 'Static mesh color sample')
            node.domain = domain
            node.data_type = kind
            g.put(node.inputs['Geometry'], mesh)
            g.put(node.inputs['Value'], field)
            g.put(node.inputs['Index'], index)
            return node.outputs['Value']

        values = [[] for _ in range(4)]
        exists = None
        for corner_index, weight in enumerate(args[1:]):
            corners = g.node('GeometryNodeCornersOfFace')
            g.put(corners.inputs['Face Index'], face.outputs['Index'])
            corners.inputs['Sort Index'].default_value = corner_index
            corner = sample('FACE', 'INT', corners.outputs['Corner Index'], args[0][0])
            vertex = g.node('GeometryNodeVertexOfCorner')
            g.put(vertex.inputs['Corner Index'], corner)
            vertex_index = sample('CORNER', 'INT', vertex.outputs['Vertex Index'], corner)
            if exists is None:
                exists = sample('POINT', 'BOOLEAN', color.outputs['Exists'], vertex_index)
            for component, name in enumerate(('Red', 'Green', 'Blue', 'Alpha')):
                component_value = sample('POINT', 'FLOAT', separate.outputs[name], vertex_index)
                values[component].append(g.math('MULTIPLY', component_value, weight[0]))
        result = []
        for components in values:
            total = g.math('ADD', g.math('ADD', components[0], components[1]), components[2])
            result.append((g.switch('FLOAT', exists, total, 1.0), 'FLOAT'))
        g.expression_nodes[cache_key] = result
    return g.expression_nodes[cache_key][expr['component']]
