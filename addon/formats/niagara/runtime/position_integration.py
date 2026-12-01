"""Recognize the cooked scalar Niagara position integration operation."""

from .expression_reader import ExpressionReader


def match(expr, expressions):
    """Match only matching position/velocity axes and the dispatch delta time."""
    reader = ExpressionReader(expressions)

    try:
        velocity, delta, position = reader.require(expr, 'fma', 3)
        v, d, p = map(reader.resolve, (velocity, delta, position))
        if d != {'input': 'delta_time'}:
            return None
        for axis in 'xyz':
            if v == {'attribute': 'Niagara.Velocity.' + axis} and p == {'attribute': 'Niagara.Position.' + axis}:
                return velocity, delta, position
        return None
    except (ValueError, TypeError, KeyError, RecursionError):
        return None


def sample(graph, velocity, delta, position):
    """Use the same multiply-add node as the ordinary expression lowering."""

    def build(inner, source):
        return inner.math('MULTIPLY_ADD', source['Velocity'], source['Delta Time'], source['Position'])

    return graph.scalar_group('Niagara Integrate Position', 'Niagara integrate position',
                              ('Velocity', 'Delta Time', 'Position'), (velocity, delta, position),
                              'Position', build)
