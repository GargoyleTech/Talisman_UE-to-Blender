"""Group a nonnegative constant-power pattern in compiled GPU code."""

import math

from .expression_reader import ExpressionReader


def match(expr, expressions):
    """Recognize a power of an explicitly clamped nonnegative scalar."""
    reader = ExpressionReader(expressions)

    try:
        base, exponent = reader.require(expr, 'pow')
        power = reader.resolve(exponent)
        if type(power) not in (int, float) or not math.isfinite(power) or power <= 0:
            return None
        left, right = reader.require(base, 'max')
        values = (reader.resolve(left), reader.resolve(right))
        if any(type(value) in (int, float) and value == 0 for value in values):
            return left, right, exponent
        return None
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def sample(graph, left, right, exponent):
    """Wrap the existing MAXIMUM and POWER nodes in their original order."""

    def build(inner, source):
        base = inner.math('MAXIMUM', source['A'], source['B'])
        return inner.math('POWER', base, source['Exponent'])

    return graph.scalar_group('Niagara Positive Power', 'Niagara positive power',
                              ('A', 'B', 'Exponent'), (left, right, exponent),
                              'Value', build)
