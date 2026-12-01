"""Group the guarded scalar outputs of a cooked vector normalization."""

from . import vector_length
from .node_groups import get_or_create_shared_group


LABEL = 'Niagara guarded normalize'
_COMPONENTS = vector_length.COMPONENTS
_PARAMETERS = (*_COMPONENTS, 'Minimum Length', 'Fallback')


def match(expr, expressions):
    """Match the left-associated sum of squares and a guarded component divide."""
    def args(value, op, count):
        return vector_length.operands(value, expressions, op, count)

    try:
        guard, fallback, normalized = args(expr, 'select', 3)
        length, threshold = args(guard, 'lt', 2)
        numerator, denominator = args(normalized, 'div', 2)
        if not vector_length.same(length, denominator):
            return None
        components = vector_length.match(length, expressions)
        if components is not None:
            for index, component in enumerate(components):
                if vector_length.same(component, numerator):
                    return (*components, threshold, fallback), index
    except (ValueError, RecursionError):
        pass
    return None


def sample(graph, sockets, component, key):
    """Keep the exact scalar order and share equal group calls across axes."""
    cached = graph.expression_nodes.get(key)
    if cached is not None:
        return cached.outputs[_COMPONENTS[component]]

    group = graph.guarded_normalize_group
    if group is None:
        def _build(tree):
            for name in _PARAMETERS:
                tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
            for name in _COMPONENTS:
                tree.interface.new_socket(name=name, in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput')
            sink = inner.node('NodeGroupOutput')
            source.location = (-940, 0)
            sink.location = (680, 0)
            length = vector_length.length(inner, [source.outputs[name] for name in _COMPONENTS])
            below = inner.float_compare('LESS_THAN', length, source.outputs['Minimum Length'])
            below.node.location = (140, 440)
            for index, name in enumerate(_COMPONENTS):
                height = 140 - index * 260
                scaled = inner.math('DIVIDE', source.outputs[name], length)
                scaled.node.location = (140, height)
                guarded = inner.switch('FLOAT', below, source.outputs['Fallback'], scaled)
                guarded.node.location = (370, height)
                inner.put(sink.inputs[name], guarded)

        group = get_or_create_shared_group('Niagara Guarded Normalize', _build, version=1)
        graph.guarded_normalize_group = group

    node = graph.node('GeometryNodeGroup', LABEL)
    node.node_tree = group
    for name, value in zip(_PARAMETERS, sockets, strict=True):
        graph.put(node.inputs[name], value)
    graph.expression_nodes[key] = node
    return node.outputs[_COMPONENTS[component]]
