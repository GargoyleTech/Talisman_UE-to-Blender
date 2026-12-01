"""Lower typed scalar DXBC dataflow into the Niagara Lab program format."""


class LoweringError(ValueError):
    pass


def operation(op, *args):
    return {"op": op, "args": list(args)}
