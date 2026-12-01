"""Recognize the cooked GPU Niagara normalized-age calculation."""

from .expression_reader import ExpressionReader

# Exact float32 lifetime floor in this cooked shader pattern.
_MIN_LIFETIME = 9.999999747378752e-06


def match(expr, expressions):
    """Return the ordered addition operands and lifetime for the particle ABI shape.

    Keep the shader's operand order and minimum lifetime intact. Similar
    arithmetic on unrelated attributes is deliberately not treated as age.
    """
    reader = ExpressionReader(expressions)

    try:
        numerator, denominator = reader.require(expr, 'div')
        first, second = reader.require(numerator, 'add')
        lifetime, minimum = reader.require(denominator, 'max')
        operands = (reader.resolve(first), reader.resolve(second))
        if (operands not in (({'input': 'delta_time'}, {'attribute': 'Niagara.Age'}),
                             ({'attribute': 'Niagara.Age'}, {'input': 'delta_time'}))
                or reader.resolve(lifetime) != {'attribute': 'Niagara.Lifetime'}
                or type(minimum) is not float or minimum != _MIN_LIFETIME):
            return None
        return first, second, lifetime
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def sample(graph, first, second, lifetime):
    """Create an editable group with exactly the original arithmetic order."""

    def build(inner, source):
        age = inner.math('ADD', source['First Addend'], source['Second Addend'])
        lifetime = inner.math('MAXIMUM', source['Lifetime'], _MIN_LIFETIME)
        return inner.math('DIVIDE', age, lifetime)

    return graph.scalar_group('Niagara Normalized Age', 'Niagara normalized age',
                              ('First Addend', 'Second Addend', 'Lifetime'), (first, second, lifetime),
                              'Normalized Age', build)
