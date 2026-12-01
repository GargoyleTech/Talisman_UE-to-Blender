"""Construct Niagara GPU LUT sampling in the existing scalar expression IR."""


def gpu_curve_expression(age, minimum, inverse, values):
    """Build the GPU sampling expression, preserving its operation order.

    The caller validates the finite scalar LUT and its range. This GPU order
    saturates normalized time before scaling, unlike the CPU VM sampler.
    """
    def op(name, *args):
        return {"op": name, "args": list(args)}

    count = float(len(values) - 1)
    fraction = op("saturate", op("mul", op("sub", age, minimum), inverse))
    position = op("mul", count, fraction)
    floor = op("floor", position)
    low = op("to_int_trunc", floor)
    high = op("to_int_trunc", op("min", op("add", floor, 1.0), count))
    low_sample = {"op": "lut_lookup", "args": [low], "values": values}
    high_sample = {"op": "lut_lookup", "args": [high], "values": values}
    return op("add", low_sample, op(
        "mul", op("sub", high_sample, low_sample), op("sub", position, floor)
    ))
