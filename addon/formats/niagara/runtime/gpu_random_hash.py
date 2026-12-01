"""Group observed Niagara GPU integer random hashes and float scaling."""

import math

from .node_groups import arrange_group, get_or_create_shared_group


LABEL = 'Niagara random hash'
INT_LABEL = 'Niagara random hash (int)'


def _resolve(value, expressions):
    while isinstance(value, dict) and set(value) == {'ref'}:
        index = value['ref']
        if type(index) is not int or not 0 <= index < len(expressions):
            raise ValueError
        value = expressions[index]
        if isinstance(value, dict) and set(value) == {'ref'}:
            child = value['ref']
            if type(child) is not int or child >= index:
                raise ValueError
    return value


def _args(value, expressions, op, count):
    value = _resolve(value, expressions)
    if (not isinstance(value, dict) or set(value) != {'op', 'args'}
            or value['op'] != op or not isinstance(value['args'], list)
            or len(value['args']) != count):
        raise ValueError
    return value['args']


def _same_ref(a, b):
    return type(a) is type(b) and a == b


def _match_3round_word(word, expressions):
    """Match r1=seed*coeff+offset; r2=r1*seed+coeff; r3=r2*r1+seed."""
    product, seed = _args(word, expressions, 'int_add', 2)
    second, first = _args(product, expressions, 'int_mul', 2)
    mixing, coefficient = _args(second, expressions, 'int_add', 2)
    first_again, seed_again = _args(mixing, expressions, 'int_mul', 2)
    scaled_seed, offset = _args(first, expressions, 'int_add', 2)
    seed_initial, coefficient_initial = _args(scaled_seed, expressions, 'int_mul', 2)
    pairs = ((first_again, first), (seed_again, seed), (seed_initial, seed),
             (coefficient_initial, coefficient))
    integers = tuple(_resolve(value, expressions) for value in (coefficient, offset))
    if (any(not _same_ref(a, b) for a, b in pairs)
            or any(type(value) is not int or not -(2**31) <= value < 2**31 for value in integers)):
        return None
    return seed, coefficient, offset, first, second


def match(expr, expressions):
    """Return seed, coefficients and scale for the ordered random hash DAG."""
    try:
        as_float, scale = _args(expr, expressions, 'mul', 2)
        factor = _resolve(scale, expressions)
        if type(factor) is not float or not math.isfinite(factor):
            return None
        high, = _args(as_float, expressions, 'to_float', 1)
        word, = _args(high, expressions, 'uint24_from_high', 1)
        matched = _match_3round_word(word, expressions)
        if matched is None:
            return None
        seed, coefficient, offset, _, _ = matched
        return seed, coefficient, offset, scale
    except ValueError:
        return None


def match_int(expr, expressions):
    """Return (seed, coefficient, offset, rounds) for 3-round or 5-round high-24 hash."""
    try:
        word, = _args(expr, expressions, 'uint24_from_high', 1)
        matched = _match_3round_word(word, expressions)
        if matched is not None:
            seed, coefficient, offset, _, _ = matched
            return seed, coefficient, offset, 3
        # Check 5-round continuation: r4 = r3*r2 + r1; r5 = r4*r3 + r2.
        prod5, r2_tail = _args(word, expressions, 'int_add', 2)
        r4, r3_a = _args(prod5, expressions, 'int_mul', 2)
        prod4, r1_tail = _args(r4, expressions, 'int_add', 2)
        r3_b, r2_mid = _args(prod4, expressions, 'int_mul', 2)
        if not _same_ref(r3_a, r3_b) or not _same_ref(r2_tail, r2_mid):
            return None
        matched3 = _match_3round_word(r3_a, expressions)
        if matched3 is None:
            return None
        seed, coefficient, offset, r1, r2 = matched3
        if not _same_ref(r1_tail, r1) or not _same_ref(r2_tail, r2):
            return None
        return seed, coefficient, offset, 5
    except ValueError:
        return None


def sample(graph, seed, coefficient, offset, scale):
    """Use the same integer and float nodes as the ungrouped expression."""
    names = ('Seed', 'Coefficient', 'Offset', 'Scale')
    if graph.random_hash_group is None:
        def _build(tree):
            for name in names[:3]:
                tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketInt')
            tree.interface.new_socket(name='Scale', in_out='INPUT', socket_type='NodeSocketFloat')
            tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput').outputs
            sink = inner.node('NodeGroupOutput')
            integer = inner.integer_math
            first = integer('MULTIPLY_ADD', source['Seed'], source['Coefficient'], source['Offset'])
            second = integer('MULTIPLY_ADD', first, source['Seed'], source['Coefficient'])
            word = integer('MULTIPLY_ADD', second, first, source['Seed'])
            # The extracted word fits exactly in the float input of MULTIPLY.
            inner.put(sink.inputs['Value'], inner.math('MULTIPLY', inner.unsigned_high_24(word), source['Scale']))
            arrange_group(tree)

        graph.random_hash_group = get_or_create_shared_group('Niagara Random Hash', _build, version=1)
    node = graph.node('GeometryNodeGroup', LABEL)
    node.node_tree = graph.random_hash_group
    for name, value in zip(names, (seed, coefficient, offset, scale)):
        graph.put(node.inputs[name], value)
    return node.outputs['Value']


def sample_int(graph, seed, coefficient, offset, rounds):
    """Build a shared 3-round or 5-round high-24 integer random hash group."""
    if rounds not in (3, 5):
        raise ValueError('Unsupported integer random hash rounds: ' + repr(rounds))
    names = ('Seed', 'Coefficient', 'Offset')
    base_name = 'Niagara Random Hash Int' if rounds == 3 else 'Niagara Random Hash Int 5R'

    def _build(tree):
        for name in names:
            tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='High 24 Bits', in_out='OUTPUT', socket_type='NodeSocketInt')
        inner = type(graph)(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')
        integer = inner.integer_math
        r1 = integer('MULTIPLY_ADD', source['Seed'], source['Coefficient'], source['Offset'])
        r2 = integer('MULTIPLY_ADD', r1, source['Seed'], source['Coefficient'])
        r3 = integer('MULTIPLY_ADD', r2, r1, source['Seed'])
        word = r3
        if rounds == 5:
            r4 = integer('MULTIPLY_ADD', r3, r2, r1)
            word = integer('MULTIPLY_ADD', r4, r3, r2)
        inner.put(sink.inputs['High 24 Bits'], inner.unsigned_high_24(word))
        arrange_group(tree)

    group = get_or_create_shared_group(base_name, _build, version=1)
    node = graph.node('GeometryNodeGroup', INT_LABEL)
    node.node_tree = group
    for name, value in zip(names, (seed, coefficient, offset)):
        graph.put(node.inputs[name], value)
    return node.outputs['High 24 Bits']
