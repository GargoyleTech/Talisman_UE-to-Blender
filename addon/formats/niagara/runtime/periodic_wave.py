"""Group scaled and offset sine/cosine arithmetic from Niagara programs."""

from .expression_reader import ExpressionReader

LABEL = 'Niagara periodic wave'


def match(expr, expressions):
    """Return (phase, amplitude, offset, trig, add_offset_first, mul_trig_first).

    The exact supported shape is ``offset + amplitude * trig(phase)``;
    addition and multiplication may appear in either order. No phase or
    output range is assumed. Reject ambiguous shapes and cyclic references.
    """
    reader = ExpressionReader(expressions)

    try:
        add = reader.operands(expr, 'add', 2)
        if add is None:
            return None
        matches = []
        for offset_index in (0, 1):
            multiply = reader.operands(add[1 - offset_index], 'mul', 2)
            if multiply is None:
                continue
            for trig_index in (0, 1):
                for trig in ('sin', 'cos'):
                    phase = reader.operands(multiply[trig_index], trig, 1)
                    if phase is not None:
                        matches.append((phase[0], multiply[1 - trig_index], add[offset_index],
                                        trig, offset_index == 0, trig_index == 0))
        if len(matches) == 1:
            reader.validate(expr)
            return matches[0]
        return None
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None


def sample(graph, phase, amplitude, offset, trig, add_offset_first, mul_trig_first):
    """Wrap the same trig, multiply, and add nodes in their original order."""
    if (trig not in ('sin', 'cos') or type(add_offset_first) is not bool
            or type(mul_trig_first) is not bool):
        raise ValueError('Invalid periodic wave operation or operand order')

    def build(inner, source):
        wave = inner.math('SINE' if trig == 'sin' else 'COSINE', source['Phase'])
        factors = (wave, source['Amplitude']) if mul_trig_first else (source['Amplitude'], wave)
        scaled = inner.math('MULTIPLY', *factors)
        terms = (source['Offset'], scaled) if add_offset_first else (scaled, source['Offset'])
        return inner.math('ADD', *terms)

    wave_name = 'Sine' if trig == 'sin' else 'Cosine'
    order = {
        (True, False): '(O+A*W)',
        (True, True): '(O+W*A)',
        (False, False): '(A*W+O)',
        (False, True): '(W*A+O)',
    }[(add_offset_first, mul_trig_first)]
    return graph.scalar_group(f'Niagara {wave_name} Wave {order}', LABEL,
                              ('Phase', 'Amplitude', 'Offset'), (phase, amplitude, offset),
                              'Value', build)
