"""Compatibility imports for the squared-length component."""

from .vector_length import match_squared as match, sample_squared

LABEL = 'Niagara vector length squared'


def sample(graph, sockets):
    if len(sockets) != 3:
        raise ValueError('Expected three scalar components')
    return sample_squared(graph, *sockets)
