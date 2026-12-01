"""Group the original arithmetic for an unclamped scalar interpolation."""

from .expression_reader import ExpressionReader
from .vector_length import same


LABEL = 'Niagara linear interpolation'


def match(expr, expressions):
    """Return (a, b, factor, add_base_first, multiply_factor_first).

    Accept only ``a + factor * (b - a)`` and its commuted add/multiply
    forms. The factor is intentionally not clamped. References may alias
    other references, but malformed or cyclic expression graphs are rejected.
    """
    reader = ExpressionReader(expressions)

    try:
        add = reader.operands(expr, 'add')
        if add is None:
            return None
        matches = []
        for base_index in (0, 1):
            base = add[base_index]
            multiply = reader.operands(add[1 - base_index], 'mul')
            if multiply is None:
                continue
            for factor_index in (0, 1):
                difference = reader.operands(multiply[1 - factor_index], 'sub')
                if difference is not None and same(reader.resolve(base), reader.resolve(difference[1])):
                    matches.append((base, difference[0], multiply[factor_index],
                                    base_index == 0, factor_index == 0))
        if len(matches) == 1:
            reader.validate(expr)
            return matches[0]
        return None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None


def sample(graph, a, b, factor, add_base_first, multiply_factor_first):
    """Wrap SUBTRACT, MULTIPLY and ADD without clamping or reassociation."""
    if type(add_base_first) is not bool or type(multiply_factor_first) is not bool:
        raise ValueError('Interpolation operand order must use boolean flags')

    def build(inner, source):
        difference = inner.math('SUBTRACT', source['B'], source['A'])
        factors = (source['Factor'], difference) if multiply_factor_first else (difference, source['Factor'])
        scaled = inner.math('MULTIPLY', *factors)
        terms = (source['A'], scaled) if add_base_first else (scaled, source['A'])
        return inner.math('ADD', *terms)

    suffix = {
        (True, False): '',
        (True, True): ' (A+F*D)',
        (False, False): ' (D*F+A)',
        (False, True): ' (F*D+A)',
    }[(add_base_first, multiply_factor_first)]
    return graph.scalar_group('Niagara Linear Interpolation' + suffix, LABEL,
                              ('A', 'B', 'Factor'), (a, b, factor),
                              'Value', build)
