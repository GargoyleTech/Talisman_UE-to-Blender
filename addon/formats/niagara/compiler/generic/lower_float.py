"""Lower typed scalar DXBC dataflow into the Niagara Lab program format."""

import math
import struct
from functools import cache


class LoweringError(ValueError):
    pass


_FLOAT_ALU = {
    "add": "add", "sub": "sub", "mul": "mul", "mad": "fma", "div": "div",
    "min": "min", "max": "max", "sqrt": "sqrt", "sin": "sin", "cos": "cos",
    "saturate": "saturate", "round_ni": "floor", "round_pi": "ceil", "round_z": "trunc",
}
_FLOAT_TESTS = {"eq", "ne", "lt", "ge"}
_INT_ORDER = {"ige", "ilt", "uge", "ult"}
_INT_ALU = {"iadd": "int_add", "int_mul_low": "int_mul"}


def operation(op, *args):
    return {"op": op, "args": list(args)}


def _i32(value):
    return (value + 2**31) % 2**32 - 2**31


def _literal(text, kind):
    try:
        if kind in {"int", "bool"}:
            value = int(text, 0)
            if not -2**31 <= value < 2**32:
                raise ValueError("outside 32-bit storage")
            return _i32(value) if kind == "int" else value != 0
        value = (struct.unpack("<f", struct.pack("<I", int(text, 16)))[0]
                 if text.startswith("0x") else float(text))
        if not math.isfinite(value):
            raise ValueError("non-finite shader literal")
        return value
    except (ValueError, OverflowError, struct.error) as error:
        raise LoweringError(f"Cannot interpret {text} as {kind}") from error


def _integer(op, left, right):
    if type(left) is int and type(right) is int:
        return _i32(left + right if op == "int_add" else left * right)
    if op == "int_add" and right == 0:
        return left
    if op == "int_add" and left == 0:
        return right
    if op == "int_mul" and (left == 0 or right == 0):
        return 0
    return operation(op, left, right)


def _choose(predicate, yes, no):
    if isinstance(predicate, bool):
        return yes if predicate else no
    return yes if yes is no or (not isinstance(yes, (dict, list)) and yes == no) else operation("select", predicate, yes, no)


def _unsigned_division(dividend, divisor, remainder):
    if divisor == 0:
        return -1
    if type(dividend) is int and type(divisor) is int:
        return _i32(divmod(dividend % 2**32, divisor % 2**32)[int(remainder)])
    if divisor == 1:
        return 0 if remainder else dividend

    # The logical right shift puts the numerator within the signed range.
    # Doubling its quotient can undershoot by at most one. Recover that bit
    # with an unsigned comparison against the remainder of the doubled quotient.
    if type(dividend) is int:
        half = (dividend % 2**32) >> 1
    else:
        signed_half = operation("int_rshift", dividend, 1)
        high_half = _integer("int_add", 2**31 - 1, _integer("int_add", signed_half, 1))
        half = _choose(operation("int_slt", dividend, 0), high_half, signed_half)
    negative_divisor = _integer("int_mul", divisor, -1)
    quotient = _integer("int_mul", operation("int_div_safe", half, divisor), 2)
    rest = _integer("int_add", dividend, _integer("int_mul", quotient, negative_divisor))
    small = _choose(
        operation("int_ult", rest, divisor),
        rest if remainder else quotient,
        _integer("int_add", rest, negative_divisor) if remainder else _integer("int_add", quotient, 1),
    )
    if type(divisor) is int and divisor > 0:
        return small

    # A divisor with its high bit set can fit into the dividend only once.
    large = _choose(operation("int_ult", dividend, divisor),
                    dividend if remainder else 0,
                    _integer("int_add", dividend, negative_divisor) if remainder else 1)
    if type(divisor) is int:
        return large
    finite = _choose(operation("int_slt", divisor, 0), large, small)
    return _choose(operation("int_eq", divisor, 0), -1, finite)


def lower_outputs(lifted, bindings, *, kind="float", kinds=None, particle_inputs=None, tables=None):
    """Bind ordered outputs and typed particle loads in a lifted program.

    Particle inputs are keyed by (instruction index, destination lane). Their
    address expressions must already have been checked by the dataset ABI pass.
    Numeric host bindings describe the caller's runtime model.
    """
    nodes = {node["id"]: node for node in lifted["nodes"]}
    particle_inputs = particle_inputs or {}
    tables = tables or {}

    def int_literal(index, value):
        node = nodes[index]
        return node["op"] == "literal" and _literal(node["text"], "int") == value

    def known_int(value):
        return type(value) is int

    def nonzero(value):
        return value != 0 if known_int(value) else operation("int_nonzero", value)

    def bound(register, expected):
        if register not in bindings:
            raise LoweringError(f"No Niagara binding for {register}")
        value = bindings[register]
        return nonzero(value) if expected == "bool" and not isinstance(value, bool) else value

    @cache
    def full_mask(index):
        node = nodes[index]
        op = node['op']
        if op in _FLOAT_TESTS | _INT_ORDER | {'ieq', 'ine'}:
            return True
        if op == 'literal':
            return _literal(node['text'], 'int') in {-1, 0}
        if op in {'mov', 'not'}:
            return full_mask(node['args'][0])
        if op in {'and', 'or'}:
            return all(full_mask(arg) for arg in node['args'])
        if op in {'select_nonzero', 'movc'}:
            return all(full_mask(arm) for arm in node['args'][1:])
        return False

    @cache
    def mask_result(index):
        node = nodes[index]
        op = node["op"]
        if op in _FLOAT_TESTS | {"ieq", "ine", "ult"}:
            return True
        if op == "literal":
            return _literal(node["text"], "int") in {-1, 0, 1}
        if op == "mov":
            return mask_result(node["args"][0])
        if op == "and":
            return all(mask_result(arg) for arg in node["args"])
        if op in {'not', 'or'}:
            return full_mask(index)
        if op in {"select_nonzero", "movc"}:
            return all(mask_result(arm) for arm in node["args"][1:])
        return False

    @cache
    def lower(index, expected):
        node = nodes[index]
        op = node["op"]
        args = node.get("args", [])
        if op == "literal":
            return _literal(node["text"], expected)
        if op in {"region_input", "register"} or op == "unsupported_operand" and node.get("register"):
            return bound(node["register"], expected)
        if op == "particle_count" and expected == "int":
            return {"op": "particle_count", "source": node["source"], "args": []}
        if op == "particle_read" and expected in {"float", "int"}:
            return {"op": "particle_read", "source": node["source"], "attribute": node["attribute"],
                    "args": [lower(args[0], "int")]}
        if op == "particle_input":
            key = (node["instruction"], node["destination_lane"])
            if key not in particle_inputs:
                raise LoweringError(f"No resolved particle load at line {node['line']} ({node['binding']})")
            return particle_inputs[key]
        if op == 'magic_occlusion' and expected == 'float' and len(args) == 4:
            return operation('magic_occlusion', *(lower(arg, 'float') for arg in args))
        if op == "vector_field_sample" and expected == "float":
            field = {"op": "sample_vector_field", "args": [lower(arg, "float") for arg in args],
                     "field": node["binding"]}
            return operation(node["component"], field)
        if op == "wind_texture_sample" and expected == "float":
            return {"op": "sample_wind_texture", "args": [lower(arg, "float") for arg in args],
                    "texture": node["binding"], "component": node["component"]}
        if op == "scene_sample":
            channel = node["channel"]
            coordinate_kind = "int" if channel == "stencil" else "float"
            result_kind = "int" if channel == "stencil" else "float"
            if expected == result_kind:
                return {"op": "scene_sample", "args": [lower(arg, coordinate_kind) for arg in args],
                        "channel": channel}
        if op == "indexed_buffer_load":
            lane = node["component"]
            field = node["resource"]["lanes"].get(lane, {})
            kind = field.get("type")
            if kind != ("FLOAT" if expected == "float" else "INT" if expected in {"int", "bool"} else None) or kind is None:
                raise LoweringError(f"Unsupported indexed buffer lane type at line {node['line']}")
            address = lower(args[0], "int")
            if known_int(address) and not node["resource"].get("live"):
                values = field["values"]
                value = values[address] if 0 <= address < len(values) else 0
                return (float(value) if expected == "float" else nonzero(value) if expected == "bool" else value)
            result = {"op": "indexed_buffer_read", "buffer": node["binding"], "lane": lane,
                      "args": [address]}
            return nonzero(result) if expected == "bool" else result
        if op in {"resource_load", "float_array_load"}:
            is_array = op == "float_array_load"
            values = node["resource"]["samples"] if is_array else tables.get(node["binding"])
            if values is None or node["component"] != "x" or expected != "float":
                raise LoweringError(f"Unsupported scalar LUT read at line {node['line']}")
            address = lower(args[0], "int" if is_array else "lut_index")
            return {"op": "lut_lookup", "args": [address], "values": values}
        if (op in {"ftou", "ftoi"} and expected == "lut_index"
                or op == "ftoi" and expected in {"int", "bool"}):
            converted = operation("to_int_trunc", lower(args[0], "float"))
            return nonzero(converted) if expected == "bool" else converted
        if op == "ftou" and expected in {"int", "bool"}:
            value = lower(args[0], "float")
            if type(value) in (int, float):
                converted = _i32(max(0, min(2**32 - 1, math.trunc(value))))
            else:
                high = operation("int_add", -2**31, operation("to_int_trunc", operation("sub", value, float(2**31))))
                unsigned = _choose(operation("ge", value, float(2**31)), high, operation("to_int_trunc", value))
                capped = _choose(operation("ge", value, float(2**32)), -1, unsigned)
                converted = _choose(operation("ge", value, 0.0), capped, 0)
            return nonzero(converted) if expected == "bool" else converted
        if op == "mov":
            return lower(args[0], expected)
        if op in {"select_nonzero", "movc"}:
            predicate = lower(args[0], "bool")
            if isinstance(predicate, bool):
                return lower(args[1] if predicate else args[2], expected)
            return _choose(predicate, lower(args[1], expected), lower(args[2], expected))
        if op in _FLOAT_ALU and expected == "float":
            return operation(_FLOAT_ALU[op], *(lower(arg, "float") for arg in args))
        if op == "exp" and expected == "float":
            exponent = nodes[args[0]]
            if exponent["op"] == "mul":
                for logarithm_id, factor_id in (exponent["args"], exponent["args"][::-1]):
                    logarithm, factor = nodes[logarithm_id], nodes[factor_id]
                    if logarithm["op"] == "log" and factor["op"] == "literal":
                        power = _literal(factor["text"], "float")
                        if power > 0.0:
                            # Preserve the zero endpoint of the shader's
                            # random-radius power law without storing -infinity.
                            return operation("pow", lower(logarithm["args"][0], "float"), power)
            return operation("pow", 2.0, lower(args[0], "float"))
        if op == "rsq" and expected == "float":
            return operation("div", 1.0, operation("sqrt", lower(args[0], "float")))
        if op == "rcp" and expected == "float":
            return operation("div", 1.0, lower(args[0], "float"))
        if op in {"dp2", "dp3", "dp4"} and expected == "float":
            size = int(op[-1])
            terms = [operation("mul", lower(lhs, "float"), lower(rhs, "float"))
                     for lhs, rhs in zip(args[:size], args[size:], strict=True)]
            result = terms[0]
            for term in terms[1:]:
                result = operation("add", result, term)
            return result
        if op in _FLOAT_TESTS and expected in {"bool", "float", "int"}:
            comparison = operation(op, *(lower(arg, "float") for arg in args))
            # DXBC comparisons write a full 32-bit mask, not integer one.
            return _choose(comparison, -1, 0) if expected == "int" else comparison
        if op == "bfi" and expected in {"int", "bool"} and len(args) == 4:
            width, offset = (lower(arg, "int") for arg in args[:2])
            if known_int(width) and known_int(offset):
                width, offset = width & 31, offset & 31
                prior = lower(args[3], "int")
                value = prior
                if width:
                    mask = _i32(((1 << width) - 1) << offset)
                    inserted = _integer("int_mul", lower(args[2], "int"), _i32(1 << offset))
                    if width + offset < 32:
                        inserted = inserted & mask if known_int(inserted) else operation("int_bit_and", inserted, mask)
                    rest = prior & ~mask if known_int(prior) else operation("int_bit_and", prior, ~mask)
                    # The two bit ranges are disjoint.
                    value = _integer("int_add", inserted, rest)
                return nonzero(value) if expected == "bool" else value
        if op in {"umin", "umax"} and expected in {"int", "bool"}:
            lhs, rhs = (lower(arg, "int") for arg in args)
            if op == "umin" and (lhs == 0 or rhs == 0):
                return False if expected == "bool" else 0
            if op == "umax" and (lhs == -1 or rhs == -1):
                return True if expected == "bool" else -1
            if op == "umax":
                lhs, rhs = rhs, lhs
            less = lhs % 2**32 < rhs % 2**32 if known_int(lhs) and known_int(rhs) else operation("int_ult", lhs, rhs)
            value = _choose(less, lhs, rhs)
            return nonzero(value) if expected == "bool" else value
        if op in {"imax", "imin", "signed_remainder", "ineg"} and expected in {"int", "bool"}:
            values = [lower(arg, "int") for arg in args]
            if op == "ineg":
                value = _integer("int_mul", values[0], -1)
            else:
                value = operation({"imax": "int_max", "imin": "int_min", "signed_remainder": "int_srem"}[op], *values)
            return nonzero(value) if expected == "bool" else value
        if op in _INT_ALU or op == "imad":
            lhs, rhs = (lower(arg, "int") for arg in args[:2])
            if op == "imad":
                value = _integer("int_add", _integer("int_mul", lhs, rhs), lower(args[2], "int"))
            else:
                value = _integer(_INT_ALU[op], lhs, rhs)
            if expected == "int":
                return value
            if expected == "bool":
                return nonzero(value)
        if op in {"udiv_quotient", "udiv_remainder"} and expected in {"int", "bool"}:
            value = _unsigned_division(*(lower(arg, "int") for arg in args), op == "udiv_remainder")
            return nonzero(value) if expected == "bool" else value
        if op in {"ieq", "ine"} and expected in {"bool", "int"}:
            lhs, rhs = (lower(arg, "int") for arg in args)
            if known_int(lhs) and known_int(rhs):
                result = (lhs == rhs) if op == "ieq" else (lhs != rhs)
            else:
                difference = _integer("int_add", lhs, _integer("int_mul", rhs, -1))
                result = nonzero(difference)
                if op == "ieq":
                    result = operation("bool_not", result)
            return _choose(result, -1, 0) if expected == "int" else result
        if op in _INT_ORDER and expected in {"bool", "int"}:
            lhs, rhs = (lower(arg, "int") for arg in args)
            if known_int(lhs) and known_int(rhs):
                if op.startswith("u"):
                    lhs, rhs = lhs & 0xffffffff, rhs & 0xffffffff
                result = lhs < rhs
            else:
                result = operation("int_ult" if op.startswith("u") else "int_slt", lhs, rhs)
            if op.endswith("ge"):
                result = not result if isinstance(result, bool) else operation("bool_not", result)
            return _choose(result, -1, 0) if expected == "int" else result
        if op == "and" and expected == "int":
            first, mask = args
            shift = nodes[first]
            if (shift["op"] in {"ishr", "ushr"} and int_literal(shift["args"][1], 8)
                    and int_literal(mask, 0x00ffffff)):
                return operation("uint24_from_high", lower(shift["args"][0], "int"))
        if op == 'and' and expected == 'float':
            for mask, value in (args, args[::-1]):
                if full_mask(mask):
                    # A DXBC comparison mask is either all ones or all zeroes,
                    # so bitwise AND preserves any float payload or clears it.
                    return _choose(lower(mask, 'bool'), lower(value, 'float'), 0.0)
        if op == 'frc' and expected == 'float':
            value = lower(args[0], 'float')
            return operation('sub', value, operation('floor', value))
        if op in {'and', 'or', 'not'} and expected == 'int' and full_mask(index):
            return _choose(lower(index, 'bool'), -1, 0)
        if op == "and" and expected == "bool":
            # DXBC comparisons produce 0 or 0xffffffff. Restrict this
            # simplification to masks whose possible nonzero values all share
            # bit zero; arbitrary nonzero integers cannot be treated this way.
            if all(mask_result(arg) for arg in args):
                lhs, rhs = (lower(arg, "bool") for arg in args)
                return _choose(lhs, rhs, False)
        if op == 'not' and expected == 'bool' and full_mask(args[0]):
            return operation('bool_not', lower(args[0], 'bool'))
        if op == 'or' and expected == 'bool' and all(full_mask(arg) for arg in args):
            lhs, rhs = (lower(arg, 'bool') for arg in args)
            return _choose(lhs, True, rhs)
        if op in {'and', 'or'} and expected in {'int', 'bool'}:
            lhs, rhs = (lower(arg, 'int') for arg in args)
            if known_int(lhs) and known_int(rhs):
                value = lhs & rhs if op == 'and' else lhs | rhs
            else:
                value = operation('int_bit_' + op, lhs, rhs)
            return nonzero(value) if expected == 'bool' else value
        if op == "ushr" and expected in {"int", "bool"}:
            value, count = (lower(arg, "int") for arg in args)
            if known_int(count):
                count &= 31
                if known_int(value):
                    result = _i32((value % 2**32) >> count)
                elif count:
                    result = operation("int_bit_and", operation("int_rshift", value, count), (1 << (32 - count)) - 1)
                else:
                    result = value
                return nonzero(result) if expected == "bool" else result
        if op == "xor" and expected in {"int", "bool"}:
            lhs, rhs = (lower(arg, "int") for arg in args)
            value = lhs ^ rhs if known_int(lhs) and known_int(rhs) else operation("int_bit_xor", lhs, rhs)
            return nonzero(value) if expected == "bool" else value
        if op in {"utof", "itof"} and expected == "float":
            value = lower(args[0], "int")
            if known_int(value):
                return struct.unpack("<f", struct.pack("<f", value if op == "itof" else value % 2**32))[0]
            if op == "itof" or isinstance(value, dict) and value.get("op") == "uint24_from_high":
                return operation("to_float", value)
            # Preserve unsigned rounding near a float32 midpoint. Keep the
            # removed low bit as a sticky bit before converting the high half.
            half = operation("int_add", 2**31 - 1, operation("int_add", 1, operation("int_rshift", value, 1)))
            add_sticky_bit = operation("bool_and", nonzero(operation("int_bit_and", value, 1)),
                                       operation("bool_not", nonzero(operation("int_bit_and", half, 1))))
            rounded_half = operation("int_add", half, _choose(add_sticky_bit, 1, 0))
            return _choose(operation("int_slt", value, 0),
                           operation("mul", operation("to_float", rounded_half), 2.0),
                           operation("to_float", value))
        if op == "negate" and expected == "float":
            return operation("sub", 0.0, lower(args[0], expected))
        if op == "negate" and expected == "int":
            return _integer("int_mul", lower(args[0], expected), -1)
        if op == "absolute" and expected == "float":
            return operation("abs", lower(args[0], expected))
        where = f" at line {node['line']}" if "line" in node else ""
        raise LoweringError(f"DXBC {node.get('opcode', op)}{where} is outside the {expected} lowering subset")

    return {register: lower(index, (kinds or {}).get(register, kind))
            for register, index in lifted["outputs"].items()}
