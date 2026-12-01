"""Recognize the ordered scalar bounds used by Niagara shaders."""

import math

from .expression_reader import ExpressionReader

LABEL = 'Niagara bounded scalar'


def match(expr, expressions):
    """Return value, lower bound and upper bound for min(max(value, lo), hi)."""
    reader = ExpressionReader(expressions)

    def bound(value):
        return ((type(value) is float and math.isfinite(value))
                or (type(value) is int and -(2 ** 31) <= value < 2 ** 31))

    try:
        floor, upper = reader.require(expr, 'min')
        value, lower = reader.require(floor, 'max')
        lo, hi = reader.resolve(lower), reader.resolve(upper)
        if bound(lo) and bound(hi) and lo <= hi:
            return value, lower, upper
    except ValueError:
        return None
    return None


def sample(graph, value, lower, upper):
    """Group the same minimum and maximum nodes in their original order."""

    def build(inner, source):
        floor = inner.math('MAXIMUM', source['Value'], source['Lower Bound'])
        return inner.math('MINIMUM', floor, source['Upper Bound'])

    return graph.scalar_group('Niagara Bounded Scalar', LABEL,
                              ('Value', 'Lower Bound', 'Upper Bound'), (value, lower, upper),
                              'Value', build)
