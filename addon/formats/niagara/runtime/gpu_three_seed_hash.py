"""Group a shared Niagara three-input integer hash mixing sequence."""

from .expression_reader import ExpressionReader
from .node_groups import arrange_group, get_or_create_shared_group

LABEL = 'Niagara three-input hash'


def match(expr, expressions):
    """Return (x, y, z, multiply_orders) for a verified high-24 hash DAG.

    A=x*z+y; B=A*z+x; C=A*B+y; D=A*C+z. Each multiply may
    commute independently; additions and the unsigned high-24 extraction keep
    their original order. The three inputs remain editable signed 32-bit words.
    """
    reader = ExpressionReader(expressions)

    def same(a, b):
        return type(reader.resolve(a)) is type(reader.resolve(b)) and reader.resolve(a) == reader.resolve(b)

    try:
        high = reader.operands(expr, 'uint24_from_high', 1)
        d = reader.operands(high[0], 'int_add') if high else None
        dm = reader.operands(d[0], 'int_mul') if d else None
        if dm is None:
            return None
        z = d[1]
        matches = []
        for d_order in (0, 1):
            a = dm[d_order]
            c = reader.operands(dm[1 - d_order], 'int_add')
            cm = reader.operands(c[0], 'int_mul') if c else None
            if cm is None:
                continue
            y = c[1]
            for c_order in (0, 1):
                if not same(cm[c_order], a):
                    continue
                b = reader.operands(cm[1 - c_order], 'int_add')
                bm = reader.operands(b[0], 'int_mul') if b else None
                if bm is None:
                    continue
                x = b[1]
                for b_order in (0, 1):
                    if not (same(bm[b_order], a) and same(bm[1 - b_order], z)):
                        continue
                    an = reader.operands(a, 'int_add')
                    am = reader.operands(an[0], 'int_mul') if an else None
                    if am is None or not same(an[1], y):
                        continue
                    for a_order in (0, 1):
                        if same(am[a_order], x) and same(am[1 - a_order], z):
                            matches.append((x, y, z, (a_order == 0, b_order == 0,
                                                       c_order == 0, d_order == 0)))
        if len(matches) == 1:
            reader.validate(expr)
            return matches[0]
        return None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None


def sample(graph, x, y, z, multiply_orders):
    """Preserve the signed i32 operations and unsigned extraction order."""
    if (not isinstance(multiply_orders, tuple) or len(multiply_orders) != 4
            or any(type(order) is not bool for order in multiply_orders)):
        raise ValueError('Expected four hash multiply-order flags')
    groups = graph.three_seed_hash_groups
    group = groups.get(multiply_orders)
    names = ('X', 'Y', 'Z')
    if group is None:
        tag = ''.join('F' if forward else 'R' for forward in multiply_orders)

        def _build(tree):
            for name in names:
                tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketInt')
            tree.interface.new_socket(name='High 24 Bits', in_out='OUTPUT', socket_type='NodeSocketInt')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput').outputs
            sink = inner.node('NodeGroupOutput')

            def multiply_add(left, right, offset, forward):
                first, second = (left, right) if forward else (right, left)
                return inner.integer_math('MULTIPLY_ADD', first, second, offset)

            a = multiply_add(source['X'], source['Z'], source['Y'], multiply_orders[0])
            b = multiply_add(a, source['Z'], source['X'], multiply_orders[1])
            c = multiply_add(a, b, source['Y'], multiply_orders[2])
            d = multiply_add(a, c, source['Z'], multiply_orders[3])
            inner.put(sink.inputs['High 24 Bits'], inner.unsigned_high_24(d))
            arrange_group(tree)

        group = get_or_create_shared_group(f'Niagara Three-Input Hash ({tag})', _build, version=1)
        groups[multiply_orders] = group
    node = graph.node('GeometryNodeGroup', LABEL)
    node.node_tree = group
    for name, value in zip(names, (x, y, z), strict=True):
        graph.put(node.inputs[name], value)
    return node.outputs['High 24 Bits']
