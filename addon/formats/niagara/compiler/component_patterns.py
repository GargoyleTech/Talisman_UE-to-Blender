"""Conservative recognition of reusable semantic components in DXIL dataflow.

Matchers only inspect a caller-supplied map of active SSA definitions. A failed
match returns None; callers must retain their ordinary lowering path.
"""


import math
from .dxil_ir import parse_number
from .dxil_particle import _dxop, token


def _number(value):
    try:
        return parse_number(value)
    except ValueError:
        return None


def _nonnegative(value, definitions):
    """Prove the finite result of a literal or recognized intrinsic nonnegative."""
    candidates = [value]
    if value.startswith("%"):
        instruction = definitions.get(value)
        # These intrinsics cannot produce a negative finite value. NaNs retain
        # the original shader's unspecified power-domain behavior.
        if (_dxop(instruction) == "unary" and instruction.call_name == "dx.op.unary.f32"):
            parts = [token(item) for item in instruction.operands if not item.startswith("!")]
            if len(parts) == 2 and parts[0] in {"6", "7", "24"}:  # Abs, Saturate, Sqrt
                return True
        if _dxop(instruction) != "binary" or instruction.call_name != "dx.op.binary.f32":
            return False
        parts = [token(item) for item in instruction.operands if not item.startswith("!")]
        if len(parts) != 3 or parts[0] != "35":
            return False
        candidates = parts[1:]
    for candidate in candidates:
        if not candidate.startswith("%"):
            number = _number(candidate)
            if type(number) in {int, float} and math.isfinite(number) and number >= 0:
                return True
    return False


def match_positive_constant_power(instruction, definitions):
    """Match exp2(log2(base) * exponent), returning (base SSA token, exponent).

    This recognizes a constant positive exponent and a provably nonnegative
    base, the domain for which the existing Blender power lowering is used.
    Operands may be multiplied in either order. Definitions must be limited to
    the active execution path, so no inactive instruction can create a match.
    """
    if not instruction or instruction.opcode != "call" or instruction.call_name != "dx.op.unary.f32":
        return None
    parts = [token(item) for item in instruction.operands if not item.startswith("!")]
    if len(parts) != 2 or parts[0] != "21":
        return None
    product = definitions.get(parts[1])
    if not product or product.opcode != "fmul":
        return None
    factors = [token(item) for item in product.operands if not item.startswith("!")]
    if len(factors) != 2:
        return None
    for logarithm, exponent in (factors, factors[::-1]):
        log_inst = definitions.get(logarithm)
        if not log_inst or log_inst.opcode != "call" or log_inst.call_name != "dx.op.unary.f32":
            continue
        log_parts = [token(item) for item in log_inst.operands if not item.startswith("!")]
        if len(log_parts) != 2 or log_parts[0] != "23" or exponent.startswith("%"):
            continue
        power = _number(exponent)
        base = log_parts[1]
        if (type(power) in {int, float} and math.isfinite(power) and power > 0
                and _nonnegative(base, definitions)):
            return base, float(power)
    return None
