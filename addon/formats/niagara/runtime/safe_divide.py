"""Recognize guarded scalar divisions ``select(abs(b) > threshold, a / b, fallback)``."""

import math

from .expression_reader import ExpressionReader
from .vector_length import same

LABEL = 'Niagara safe divide'
GROUP_NAME = 'Niagara Safe Divide'
GROUP_VERSION = 1


def match(expr, expressions):
    """Return (numerator, denominator, threshold, fallback) for a guarded divide."""
    reader = ExpressionReader(expressions)

    try:
        guard, quotient, fallback = reader.require(expr, 'select', 3)
        magnitude, threshold = reader.require(guard, 'gt', 2)
        guarded_denom, = reader.require(magnitude, 'abs', 1)
        numerator, denominator = reader.require(quotient, 'div', 2)
        if not same(reader.resolve(guarded_denom), reader.resolve(denominator)):
            return None
        limit = reader.resolve(threshold)
        if type(limit) not in (int, float) or not math.isfinite(limit) or limit < 0:
            return None
        reader.validate(expr)
        return numerator, denominator, threshold, fallback
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None


def sample(graph, numerator, denominator, threshold, fallback):
    """Wrap ABSOLUTE, GREATER_THAN, DIVIDE, and Switch in a shared versioned group."""

    def build(inner, source):
        valid = inner.float_compare('GREATER_THAN', inner.math('ABSOLUTE', source['Denominator']), source['Threshold'])
        quotient = inner.math('DIVIDE', source['Numerator'], source['Denominator'])
        return inner.switch('FLOAT', valid, quotient, source['Fallback'])

    return graph.scalar_group(
        GROUP_NAME, LABEL,
        ('Numerator', 'Denominator', 'Threshold', 'Fallback'),
        (numerator, denominator, threshold, fallback),
        'Value', build, version=GROUP_VERSION,
    )
