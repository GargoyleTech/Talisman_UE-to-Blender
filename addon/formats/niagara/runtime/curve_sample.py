"""Recognize the exact scalar CPU/GPU/DXBC Niagara LUT sampling expressions."""

from .expression_reader import ExpressionReader
from .node_groups import arrange_group, get_or_create_shared_group


class _CurveReader(ExpressionReader):
    def same(self, a, b, depth=0):
        if a == b:
            return True
        if depth > 20:
            return False
        a, b = self.resolve(a), self.resolve(b)
        if isinstance(a, dict) and isinstance(b, dict) and a.keys() == b.keys():
            return all(self.same(a[k], b[k], depth + 1) for k in a)
        if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            return all(self.same(x, y, depth + 1) for x, y in zip(a, b))
        return type(a) is type(b) and a == b

    def lut(self, x):
        x = self.resolve(x)
        if not isinstance(x, dict) or set(x) != {'op', 'args', 'values'} or x['op'] != 'lut_lookup' or not isinstance(x['args'], list) or len(x['args']) != 1:
            raise ValueError
        return x['args'][0], x['values']


def match(expr, expressions):
    """Return (time, minimum, inverse range, samples) for the known VM pattern.

    References are followed only while inspecting the fixed sampler shape. Other
    expressions, including similar but differently ordered arithmetic, are left
    untouched.
    """
    reader = _CurveReader(expressions)
    try:
        a, product = reader.require(expr, 'add', 2)
        difference, fraction = reader.require(product, 'mul', 2)
        b, a2 = reader.require(difference, 'sub', 2)
        coord, lo_float = reader.require(fraction, 'sub', 2)
        lo = reader.require(lo_float, 'to_float', 1)[0]
        index_a, values = reader.lut(a)
        index_b, values_b = reader.lut(b)
        if not reader.same(a, a2) or not reader.same(lo, index_a) or values != values_b:
            return None
        count = float(len(values) - 1)
        if not values or count < 0:
            return None
        coord2 = reader.require(lo, 'to_int_trunc', 1)[0]
        hi_min = reader.require(index_b, 'to_int_trunc', 1)[0]
        hi_add, hi_count = reader.require(hi_min, 'min', 2)
        hi_lo, one = reader.require(hi_add, 'add', 2)
        if not reader.same(coord, coord2) or not reader.same(hi_lo, lo_float) or one != 1.0 or hi_count != count:
            return None
        lower, upper = reader.require(coord, 'min', 2)
        scaled, zero = reader.require(lower, 'max', 2)
        normal, scale = reader.require(scaled, 'mul', 2)
        shifted, inverse = reader.require(normal, 'mul', 2)
        time, minimum = reader.require(shifted, 'sub', 2)
        if upper != count or scale != count or zero != 0.0:
            return None
        if any(type(x) not in (int, float) for x in (minimum, inverse)):
            return None
        return time, minimum, inverse, values
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def match_gpu(expr, expressions):
    """Recognize the GPU sampler without changing its arithmetic order."""
    reader = _CurveReader(expressions)
    try:
        a, product = reader.require(expr, 'add', 2)
        difference, fraction = reader.require(product, 'mul', 2)
        b, a2 = reader.require(difference, 'sub', 2)
        position, floor = reader.require(fraction, 'sub', 2)
        index_a, values = reader.lut(a)
        index_b, values_b = reader.lut(b)
        if not isinstance(values, list) or not values or values != values_b or not reader.same(a, a2):
            return None
        count = float(len(values) - 1)
        low_floor = reader.require(index_a, 'to_int_trunc', 1)[0]
        high_min = reader.require(index_b, 'to_int_trunc', 1)[0]
        high_add, high_count = reader.require(high_min, 'min', 2)
        high_floor, one = reader.require(high_add, 'add', 2)
        floor_position = reader.require(floor, 'floor', 1)[0]
        scale, saturated = reader.require(position, 'mul', 2)
        normalized = reader.require(saturated, 'saturate', 1)[0]
        shifted, inverse = reader.require(normalized, 'mul', 2)
        time, minimum = reader.require(shifted, 'sub', 2)
        if (not reader.same(floor, low_floor) or not reader.same(floor, high_floor)
                or not reader.same(position, floor_position) or one != 1.0
                or high_count != count or scale != count
                or any(type(x) not in (int, float) for x in (minimum, inverse))):
            return None
        return time, minimum, inverse, values
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def match_dxbc(expr, expressions):
    """Recognize the complete FMA curve sampler in compiled GPU code.

    The saturated coordinate is left outside the group. The matched expression
    itself becomes its body, retaining the original FMA and selection order.
    """
    def args(x, op, count):
        if not isinstance(x, dict) or set(x) != {'op', 'args'} or x['op'] != op or not isinstance(x['args'], list) or len(x['args']) != count:
            raise ValueError
        return x['args']

    def lut(x):
        if not isinstance(x, dict) or set(x) != {'op', 'args', 'values'} or x['op'] != 'lut_lookup' or not isinstance(x['args'], list) or len(x['args']) != 1:
            raise ValueError
        return x['args'][0], x['values']

    try:
        fraction, difference, low = args(expr, 'fma', 3)
        saturated, count, negative_floor = args(fraction, 'fma', 3)
        args(saturated, 'saturate', 1)
        zero, floor = args(negative_floor, 'sub', 2)
        position = args(floor, 'floor', 1)[0]
        sat2, scale = args(position, 'mul', 2)
        negative_low, high = args(difference, 'add', 2)
        zero2, low2 = args(negative_low, 'sub', 2)
        low_index, values = lut(low)
        high_index, values2 = lut(high)
        low_floor = args(low_index, 'to_int_trunc', 1)[0]
        select = args(high_index, 'to_int_trunc', 1)[0]
        condition, upper, fallback = args(select, 'select', 3)
        compared_floor, bound = args(condition, 'lt', 2)
        upper_floor, one = args(upper, 'add', 2)
        if (not isinstance(values, list) or not values or values != values2
                or type(count) is not float or count != float(len(values) - 1)
                or zero != 0.0 or zero2 != 0.0 or one != 1.0
                or scale != count or bound != count or sat2 != saturated
                or low2 != low or any(x != floor for x in
                                       (low_floor, compared_floor, upper_floor, fallback))):
            return None
        return saturated, values
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def _address_group(graph_cls, mode):
    """Build or reuse the shared versioned curve index & fraction addressing group."""
    if mode == 'dxbc':
        base_name = 'Niagara Curve Address DXBC'
        inputs = ('Coordinate', 'Max Index')
    elif mode == 'gpu':
        base_name = 'Niagara Curve Address GPU'
        inputs = ('Time', 'Min Time', 'Inverse Range', 'Max Index')
    else:
        base_name = 'Niagara Curve Address CPU'
        inputs = ('Time', 'Min Time', 'Inverse Range', 'Max Index')

    def _build(tree):
        for name in inputs:
            tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
        tree.interface.new_socket(name='Low Index', in_out='OUTPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='High Index', in_out='OUTPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Fraction', in_out='OUTPUT', socket_type='NodeSocketFloat')
        inner = graph_cls(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')

        def trunc(value):
            node = inner.node('FunctionNodeFloatToInt')
            node.rounding_mode = 'TRUNCATE'
            inner.put(node.inputs['Float'], value)
            return node.outputs['Integer']

        count = source['Max Index']
        if mode == 'dxbc':
            sat = source['Coordinate']
            floor = inner.math('FLOOR', inner.math('MULTIPLY', sat, count))
            lo = trunc(floor)
            below = inner.float_compare('LESS_THAN', floor, count)
            hi = trunc(inner.switch('FLOAT', below, inner.math('ADD', floor, 1.0), floor))
            frac = inner.math('MULTIPLY_ADD', sat, count, inner.math('SUBTRACT', 0.0, floor))
        elif mode == 'gpu':
            shifted = inner.math('SUBTRACT', source['Time'], source['Min Time'])
            saturated = inner.clamp(inner.math('MULTIPLY', shifted, source['Inverse Range']))
            coord = inner.math('MULTIPLY', count, saturated)
            floor = inner.math('FLOOR', coord)
            lo = trunc(floor)
            hi = trunc(inner.math('MINIMUM', inner.math('ADD', floor, 1.0), count))
            frac = inner.math('SUBTRACT', coord, floor)
        else:
            shifted = inner.math('SUBTRACT', source['Time'], source['Min Time'])
            scaled = inner.math('MULTIPLY', inner.math('MULTIPLY', shifted, source['Inverse Range']), count)
            coord = inner.math('MINIMUM', inner.math('MAXIMUM', scaled, 0.0), count)
            lo = trunc(coord)
            lo_float = inner.math('ADD', lo, 0.0)
            hi = trunc(inner.math('MINIMUM', inner.math('ADD', lo_float, 1.0), count))
            frac = inner.math('SUBTRACT', coord, lo_float)

        inner.put(sink.inputs['Low Index'], lo)
        inner.put(sink.inputs['High Index'], hi)
        inner.put(sink.inputs['Fraction'], frac)
        arrange_group(tree)

    return get_or_create_shared_group(base_name, _build, version=1)


def sample_dxbc(graph, coordinate, _saturated, values):
    """Group the verified DXBC curve expression using shared addressing and shared LUT."""
    import hashlib
    import json

    key = json.dumps(['dxbc', values], sort_keys=True, separators=(',', ':'), allow_nan=False)
    group = graph.curve_groups.get(key)
    if group is None:
        digest = hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]

        def _build(tree):
            tree.interface.new_socket(name='Coordinate', in_out='INPUT', socket_type='NodeSocketFloat')
            tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            inner.lut_groups = graph.lut_groups
            inner.scalar_groups = graph.scalar_groups
            inner.recognize_curves = False
            source = inner.node('NodeGroupInput')
            sink = inner.node('NodeGroupOutput')
            address = inner.node('GeometryNodeGroup', 'Curve address (DXBC)')
            address.node_tree = _address_group(type(graph), 'dxbc')
            inner.put(address.inputs['Coordinate'], source.outputs['Coordinate'])
            inner.put(address.inputs['Max Index'], float(len(values) - 1))
            low = inner.lut_lookup(values, address.outputs['Low Index'])
            high = inner.lut_lookup(values, address.outputs['High Index'])
            diff = inner.math('ADD', inner.math('SUBTRACT', 0.0, low), high)
            result = inner.math('MULTIPLY_ADD', address.outputs['Fraction'], diff, low)
            inner.put(sink.inputs['Value'], result)
            arrange_group(tree)

        group = get_or_create_shared_group(f'Niagara Curve Sample {digest}', _build, version=1)
        graph.curve_groups[key] = group
    node = graph.node('GeometryNodeGroup', 'Niagara curve sample')
    node.node_tree = group
    graph.put(node.inputs['Coordinate'], coordinate)
    return node.outputs['Value']


def sample(graph, time, minimum, inverse, values, gpu=False):
    """Build one shared group per LUT and range using shared addressing and interpolation."""
    import hashlib
    import json
    from . import linear_interpolation

    key = json.dumps([gpu, minimum, inverse, values], separators=(',', ':'), allow_nan=False)
    group = graph.curve_groups.get(key)
    if group is None:
        digest = hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]

        def _build(tree):
            tree.interface.new_socket(name='Time', in_out='INPUT', socket_type='NodeSocketFloat')
            tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            inner.lut_groups = graph.lut_groups
            inner.scalar_groups = graph.scalar_groups
            inner.recognize_curves = False
            source = inner.node('NodeGroupInput')
            sink = inner.node('NodeGroupOutput')
            address = inner.node('GeometryNodeGroup', 'Curve address (GPU)' if gpu else 'Curve address (CPU)')
            address.node_tree = _address_group(type(graph), 'gpu' if gpu else 'cpu')
            inner.put(address.inputs['Time'], source.outputs['Time'])
            inner.put(address.inputs['Min Time'], float(minimum))
            inner.put(address.inputs['Inverse Range'], float(inverse))
            inner.put(address.inputs['Max Index'], float(len(values) - 1))
            a = inner.lut_lookup(values, address.outputs['Low Index'])
            b = inner.lut_lookup(values, address.outputs['High Index'])
            value = linear_interpolation.sample(inner, a, b, address.outputs['Fraction'], True, False)
            inner.put(sink.inputs['Value'], value)
            arrange_group(tree)

        group = get_or_create_shared_group(f'Niagara Curve Sample {digest}', _build, version=1)
        graph.curve_groups[key] = group
    node = graph.node('GeometryNodeGroup', 'Niagara curve sample')
    node.node_tree = group
    graph.put(node.inputs['Time'], time)
    return node.outputs['Value']
