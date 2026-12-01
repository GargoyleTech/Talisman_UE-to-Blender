"""Build the recovered VFX spawn-cancellation operation for Geometry Nodes.

The native function draws once per whole candidate and leaves the fractional
remainder in place. Blender's seeded generator supplies the same 15-bit draw
range, but does not reproduce the game's global PRNG sequence.
"""

from .node_groups import arrange_group, get_or_create_shared_group


def build(g, amount, probability, tick, seed):
    """Return the remaining FLOAT amount; tick and seed are integer values.

    ``g`` is a geometry._Graph, and each argument may be a literal or a node
    socket. The seed is mixed with the tick; the repeat iteration is the random
    ID, so every candidate receives a separate deterministic draw.
    """
    def _build(tree):
        for name, kind in (
            ('Amount', 'NodeSocketFloat'),
            ('Probability', 'NodeSocketFloat'),
            ('Tick', 'NodeSocketInt'),
            ('Seed', 'NodeSocketInt'),
        ):
            tree.interface.new_socket(name=name, in_out='INPUT', socket_type=kind)
        tree.interface.new_socket(name='Remaining', in_out='OUTPUT', socket_type='NodeSocketFloat')
        inner = type(g)(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')

        whole = inner.node('FunctionNodeFloatToInt', 'Whole spawn candidates')
        whole.rounding_mode = 'TRUNCATE'
        inner.put(whole.inputs['Float'], source['Amount'])
        iterations = inner.integer_math('MAXIMUM', whole.outputs['Integer'], 0)
        enabled = inner.math('GREATER_THAN', source['Probability'], 0.0)
        select = inner.node('GeometryNodeSwitch', 'Skip inactive cancellation')
        select.input_type = 'INT'
        inner.put(select.inputs['Switch'], enabled)
        inner.put(select.inputs['False'], 0)
        inner.put(select.inputs['True'], iterations)

        repeat_in = inner.node('GeometryNodeRepeatInput', 'Spawn cancellation draws')
        repeat_out = inner.node('GeometryNodeRepeatOutput', 'Spawn cancellation count')
        repeat_in.pair_with_output(repeat_out)
        repeat_out.repeat_items.clear()
        repeat_out.repeat_items.new('INT', 'Cancelled')
        inner.put(repeat_in.inputs['Iterations'], select.outputs['Output'])
        inner.put(repeat_in.inputs['Cancelled'], 0)

        random = inner.node('FunctionNodeRandomValue', '15-bit cancellation draw')
        random.data_type = 'INT'
        inputs = {socket.name: socket for socket in random.inputs if socket.enabled}
        inner.put(inputs['Min'], 0)
        inner.put(inputs['Max'], 32767)
        inner.put(inputs['ID'], repeat_in.outputs['Iteration'])
        mixed_seed = inner.integer_math('ADD', source['Seed'], inner.integer_math('MULTIPLY', source['Tick'], 1664525))
        inner.put(inputs['Seed'], mixed_seed)
        draw = next(socket for socket in random.outputs if socket.enabled)
        scaled_draw = inner.math('MULTIPLY', draw, 1.0 / 32767.0)
        compare = inner.node('FunctionNodeCompare', 'Cancel if draw <= probability')
        compare.data_type = 'FLOAT'
        compare.operation = 'LESS_EQUAL'
        enabled_inputs = [socket for socket in compare.inputs if socket.enabled]
        inner.put(enabled_inputs[0], scaled_draw)
        inner.put(enabled_inputs[1], source['Probability'])
        count = inner.integer_math('ADD', repeat_in.outputs['Cancelled'], compare.outputs['Result'])
        inner.put(repeat_out.inputs['Cancelled'], count)
        inner.put(sink.inputs['Remaining'], inner.math('SUBTRACT', source['Amount'], repeat_out.outputs['Cancelled']))
        arrange_group(tree)

    group = get_or_create_shared_group('Niagara Spawn Cancel Rate', _build, version=1)
    node = g.node('GeometryNodeGroup', 'Niagara spawn cancel rate')
    node.node_tree = group
    g.put(node.inputs['Amount'], amount)
    g.put(node.inputs['Probability'], probability)
    g.put(node.inputs['Tick'], tick)
    g.put(node.inputs['Seed'], seed)
    return node.outputs['Remaining']
