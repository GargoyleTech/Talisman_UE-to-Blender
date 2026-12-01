"""Recognize the ordered, scalar three-component length in cooked shaders."""

import json

from .node_groups import get_or_create_shared_group


LABEL = 'Niagara vector length'
COMPONENTS = ('First', 'Second', 'Third')


def operands(value, expressions, op, count):
    limit = len(expressions)
    while isinstance(value, dict) and set(value) == {'ref'}:
        index = value['ref']
        if type(index) is not int or not 0 <= index < limit:
            raise ValueError
        limit = index
        value = expressions[index]
    if (not isinstance(value, dict) or set(value) != {'op', 'args'}
            or value['op'] != op or not isinstance(value['args'], list)
            or len(value['args']) != count):
        raise ValueError
    return value['args']


def same(first, second):
    # Keep signed zero and int/float literals distinct in nested expressions.
    return first is second or json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def match_squared(expr, expressions):
    """Return the ordered operands of ((x*x)+(y*y))+(z*z)."""
    try:
        xy, z = operands(expr, expressions, 'add', 2)
        x, y = operands(xy, expressions, 'add', 2)
        products = [operands(product, expressions, 'mul', 2) for product in (x, y, z)]
        if all(same(left, right) for left, right in products):
            return tuple(left for left, _ in products)
    except (ValueError, RecursionError):
        pass
    return None


def match(expr, expressions):
    """Return the ordered operands of sqrt((x*x + y*y) + z*z)."""
    try:
        squared, = operands(expr, expressions, 'sqrt', 1)
    except (ValueError, RecursionError):
        return None
    return match_squared(squared, expressions)


def squared_length(graph, sockets):
    squares = []
    for index, socket in enumerate(sockets):
        square = graph.math('MULTIPLY', socket, socket)
        square.node.location = (-700, 230 - index * 240)
        squares.append(square)
    x, y, z = squares
    xy = graph.math('ADD', x, y)
    xy.node.location = (-490, 230)
    squared = graph.math('ADD', xy, z)
    squared.node.location = (-280, 230)
    return squared


def length(graph, sockets):
    result = graph.math('SQRT', squared_length(graph, sockets))
    result.node.location = (-70, 230)
    return result


def sample_length(graph, x, y, z):
    return _sample(graph, (x, y, z), squared=False)


def sample_squared(graph, x, y, z):
    return _sample(graph, (x, y, z), squared=True)


def _sample(graph, sockets, *, squared):
    output = 'Value' if squared else 'Length'
    name = 'Niagara Vector Length Squared' if squared else 'Niagara Vector Length'
    group = graph.vector_length_groups.get(squared)
    if group is None:
        def _build(tree):
            for component in COMPONENTS:
                tree.interface.new_socket(name=component, in_out='INPUT', socket_type='NodeSocketFloat')
            tree.interface.new_socket(name=output, in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput')
            sink = inner.node('NodeGroupOutput')
            source.location = (-940, 0)
            sink.location = (-70 if squared else 140, 230)
            operation = squared_length if squared else length
            inner.put(sink.inputs[output], operation(inner, [source.outputs[c] for c in COMPONENTS]))

        group = get_or_create_shared_group(name, _build, version=1)
        graph.vector_length_groups[squared] = group

    node = graph.node('GeometryNodeGroup', 'Niagara vector length squared' if squared else LABEL)
    node.node_tree = group
    for component, socket in zip(COMPONENTS, sockets, strict=True):
        graph.put(node.inputs[component], socket)
    return node.outputs[output]


def sample(graph, sockets):
    return sample_length(graph, *sockets)
