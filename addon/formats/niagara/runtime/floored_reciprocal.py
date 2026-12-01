"""Group the floored scalar reciprocal used for Niagara inverse mass."""

import math

from .expression_reader import ExpressionReader

LABEL = 'Niagara floored reciprocal'


def match(expr, expressions):
    """Return (value, floor, floor_first) for ``1 / max(value, floor)``.

    The floor must resolve to a finite positive scalar literal. This preserves
    the shader's behavior for negative values; it is not a signed reciprocal
    with an absolute-value guard. Cyclic and malformed references are rejected.
    """
    reader = ExpressionReader(expressions)

    try:
        division = reader.operands(expr, 'div')
        if division is None:
            return None
        numerator = reader.resolve(division[0])
        if type(numerator) not in (int, float) or numerator != 1:
            return None
        maximum = reader.operands(division[1], 'max')
        if maximum is None:
            return None
        candidates = []
        for floor_index in (0, 1):
            floor = reader.resolve(maximum[floor_index])
            if type(floor) in (int, float) and math.isfinite(floor) and floor > 0:
                candidates.append((maximum[1 - floor_index], maximum[floor_index], floor_index == 0))
        if len(candidates) == 1:
            reader.validate(expr)
            return candidates[0]
        return None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
        return None


def sample(graph, value, floor, floor_first):
    """Wrap MAXIMUM and DIVIDE without changing operand order."""
    if type(floor_first) is not bool:
        raise ValueError('Floored reciprocal operand order must be boolean')

    def build(inner, source):
        order = ('Floor', 'Value') if floor_first else ('Value', 'Floor')
        denominator = inner.math('MAXIMUM', *(source[name] for name in order))
        return inner.math('DIVIDE', 1.0, denominator)

    name = 'Niagara Floored Reciprocal (Floor First)' if floor_first else 'Niagara Floored Reciprocal'
    return graph.scalar_group(name, LABEL,
                              ('Value', 'Floor'), (value, floor),
                              'Value', build)
