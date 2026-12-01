"""Lower pure DXIL scalar instructions to Niagara Lab expression objects.

The caller resolves typed LLVM operands and is responsible for control flow,
resource reads, and the validity of LLVM's poison-producing operations.
Unsupported operations raise instead of silently approximating shader results.
"""


class ScalarLoweringError(ValueError):
    pass


def _op(name, *args):
    return {"op": name, "args": list(args)}


def _i32(n):
    return (n + 2**31) % 2**32 - 2**31


def _nonnegative(value):
    """Recognize integers proven to be in the signed, unsigned overlap."""
    if type(value) is int:
        return value >= 0
    if isinstance(value, dict):
        op, args = value.get('op'), value.get('args', [])
        return (op == 'uint24_from_high' or
                op == 'int_bit_and' and len(args) == 2 and
                any(type(x) is int and 0 <= x < 2**31 for x in args))
    return False


def _unsigned_float(value):
    half = _op('int_add', 2**31 - 1, _op('int_add', 1, _op('int_rshift', value, 1)))
    sticky = _op('bool_and', _op('int_nonzero', _op('int_bit_and', value, 1)),
                 _op('bool_not', _op('int_nonzero', _op('int_bit_and', half, 1))))
    rounded_half = _op('int_add', half, _op('select', sticky, 1, 0))
    return _op('select', _op('int_slt', value, 0),
               _op('mul', _op('to_float', rounded_half), 2.0), _op('to_float', value))


def _unit_float(value):
    if not isinstance(value, dict):
        return False
    if value.get("op") == "saturate":
        return True
    args = value.get("args", ())
    if value.get('op') == 'mul' and len(args) == 2:
        for scaled, factor in (args, args[::-1]):
            if (factor == 2.0**-24 and isinstance(scaled, dict) and scaled.get('op') == 'to_float'
                    and len(scaled.get('args', ())) == 1 and isinstance(scaled['args'][0], dict)
                    and scaled['args'][0].get('op') == 'uint24_from_high'):
                return True
            if factor == 2.0**-32 and isinstance(scaled, dict) and scaled.get('op') == 'select':
                tail = scaled.get('args', ())[-1:]
                if tail and isinstance(tail[0], dict) and tail[0].get('op') == 'to_float':
                    source, = tail[0]['args']
                    if scaled == _unsigned_float(source):
                        return True
    return (value.get("op") == "sub" and len(args) == 2
            and args[1] == _op("floor", args[0]))


def lower_scalar(op, type_name, operands, resolve, *, predicate=None, dx_opcode=None):
    """Return an expression for one scalar instruction.

    `type_name` is the LLVM operand type (i1, i32 or float), including for
    comparisons and conversions; `operands` are untyped value tokens. `resolve`
    takes (token, LLVM type) and returns an expression. For DX intrinsics use
    op='call' and pass the numerical opcode, omitting the opcode operand itself.
    """
    operands = list(operands)

    def args(count, kind=type_name):
        if len(operands) != count:
            raise ScalarLoweringError(f'{op} expects {count} operands, got {len(operands)}')
        return [resolve(x, kind) for x in operands]

    if op in {'fadd', 'fsub', 'fmul', 'fdiv'} and type_name == 'float':
        return _op({'fadd': 'add', 'fsub': 'sub', 'fmul': 'mul', 'fdiv': 'div'}[op], *args(2))
    if op in {'add', 'sub', 'mul'} and type_name == 'i32':
        a, b = args(2)
        if type(a) is int and type(b) is int:
            return _i32({'add': lambda: a + b, 'sub': lambda: a - b, 'mul': lambda: a * b}[op]())
        if op == 'sub':
            return _op('int_add', a, _op('int_mul', b, -1))
        return _op('int_add' if op == 'add' else 'int_mul', a, b)
    if op in {'and', 'or'} and type_name in {'i1', 'i32'}:
        a, b = args(2)
        if type_name == 'i1':
            return _op('bool_' + op, a, b)
        if type(a) is int and type(b) is int:
            return _i32((a & b) if op == 'and' else (a | b))
        return _op('int_bit_' + op, a, b)
    if op == 'xor' and type_name == 'i1':
        a, b = args(2)
        if type(a) is bool:
            a, b = b, a
        if type(b) is bool:
            return _op('bool_not', a) if b else a
        return _op('select', a, _op('bool_not', b), b)
    if op == 'xor' and type_name == 'i32':
        a, b = args(2)
        return _i32(a ^ b) if type(a) is int and type(b) is int else _op('int_bit_xor', a, b)
    if op in {'shl', 'lshr'} and type_name == 'i32':
        a, b = args(2)
        if type(b) is not int or not 0 <= b < 32:
            raise ScalarLoweringError('DXIL shift needs a constant count in 0..31')
        if type(a) is int:
            return _i32((a << b) if op == 'shl' else ((a & 0xffffffff) >> b))
        if op == 'shl':
            return _op('int_lshift', a, b)
        if b == 0:
            return a
        if b == 8:
            return _op('uint24_from_high', a)
        if _nonnegative(a):
            return _op('int_rshift', a, b)
        # Arithmetic shift preserves the sign bit; masking its replicated high
        # bits yields the exact unsigned shift while retaining i32 storage.
        return _op('int_bit_and', _op('int_rshift', a, b), (1 << (32 - b)) - 1)
    if op == 'select':
        if len(operands) != 3:
            raise ScalarLoweringError('select expects condition and two arms')
        cond = resolve(operands[0], 'i1')
        if type(cond) is bool:
            return resolve(operands[1 if cond else 2], type_name)
        a, b = (resolve(x, type_name) for x in operands[1:])
        return a if a == b else _op('select', cond, a, b)
    if op in {'zext', 'sext'} and type_name == 'i1':
        a, = args(1)
        true_value = 1 if op == 'zext' else -1
        return (true_value if a else 0) if type(a) is bool else _op('select', a, true_value, 0)
    if op == 'sitofp' and type_name == 'i32':
        a, = args(1)
        return float(a) if type(a) is int and abs(a) <= 2**24 else _op('to_float', a)
    if op == 'uitofp' and type_name == 'i1':
        a, = args(1)
        return float(a) if type(a) is bool else _op('select', a, 1.0, 0.0)
    if op == 'uitofp' and type_name == 'i32':
        a, = args(1)
        if _nonnegative(a):
            return _op('to_float', a)
        if type(a) is int:
            return float(a & 0xffffffff)
        # Round an unsigned 32-bit value to float32 without first rounding
        # two separate halves. The low sticky bit preserves midpoint ties.
        return _unsigned_float(a)
    if op == 'fptosi' and type_name == 'float':
        a, = args(1)
        if type(a) in (float, int) and -2**31 <= a < 2**31:
            return int(a)
        # Shader random conversion: an unsigned upper-24-bit integer scaled
        # into a finite, representable positive signed range.
        if isinstance(a, dict) and a.get('op') == 'mul' and len(a.get('args', [])) == 2:
            for value, scale in (a['args'], a['args'][::-1]):
                # DXC can scale the array size before multiplying by the integer RNG.
                # Evaluate this literal product only for the range proof.
                if (isinstance(scale, dict) and scale.get('op') == 'mul'
                        and len(scale.get('args', ())) == 2
                        and all(type(factor) in (int, float) for factor in scale['args'])):
                    scale = scale['args'][0] * scale['args'][1]
                if type(scale) in (int, float) and 0 <= scale <= 2**31 - 128 and _unit_float(value):
                    return _op('to_int_trunc', a)
                if (type(scale) in (int, float) and 0 <= scale < 128 and
                        isinstance(value, dict) and value.get('op') == 'to_float' and
                        len(value.get('args', [])) == 1 and isinstance(value['args'][0], dict) and
                        value['args'][0].get('op') == 'uint24_from_high'):
                    return _op('to_int_trunc', a)
        raise ScalarLoweringError('signed float-to-int requires a proven representable range')
    if op == 'fptoui' and type_name == 'float':
        a, = args(1)
        if type(a) in (float, int) and 0 <= a < 2**31:
            return int(a)
        if _unit_float(a):
            return _op("to_int_trunc", a)
        if isinstance(a, dict) and a.get("op") == "mul":
            x, y = a["args"]
            if any(type(scale) in (int, float) and 0 <= scale < 2**31 and _unit_float(value)
                   for scale, value in ((x, y), (y, x))):
                return _op("to_int_trunc", a)
        raise ScalarLoweringError('unsigned float-to-int requires a proven range below 2**31')
    if op == 'fcmp' and type_name == 'float':
        comparisons = {'olt': 'lt', 'ole': 'le', 'ogt': 'gt', 'oge': 'ge', 'oeq': 'eq', 'one': 'ne'}
        if predicate in comparisons:
            return _op(comparisons[predicate], *args(2))
        unordered = {'ult': 'ge', 'ule': 'gt', 'ugt': 'le', 'uge': 'lt'}
        if predicate in unordered:
            # The ordered complement is false for unordered operands.
            return _op('bool_not', _op(unordered[predicate], *args(2)))
    if op == 'icmp' and type_name == 'i32':
        a, b = args(2)
        if predicate in {'eq', 'ne'}:
            if type(a) is int and type(b) is int:
                return (a == b) if predicate == 'eq' else (a != b)
            result = _op('int_nonzero', _op('int_add', a, _op('int_mul', b, -1)))
            return result if predicate == 'ne' else _op('bool_not', result)
        if type(a) is int and type(b) is int and predicate in {'slt', 'sle', 'sgt', 'sge', 'ult', 'ule', 'ugt', 'uge'}:
            if predicate[0] == 'u':
                a, b = a & 0xffffffff, b & 0xffffffff
            return {'lt': a < b, 'le': a <= b, 'gt': a > b, 'ge': a >= b}[predicate[1:]]
        # Preserve integer precision and two's-complement unsigned ordering.
        # Reduce all ordered predicates to strict less-than plus boolean NOT.
        if predicate in {'slt', 'sle', 'sgt', 'sge', 'ult', 'ule', 'ugt', 'uge'}:
            direction = predicate[1:]
            if direction in {'gt', 'le'}:
                a, b = b, a
            result = _op('int_slt' if predicate[0] == 's' else 'int_ult', a, b)
            return _op('bool_not', result) if direction in {'le', 'ge'} else result
        raise ScalarLoweringError(f'exact dynamic i32 comparison {predicate} is unsupported')
    if op == 'call' and type_name == 'i32' and dx_opcode in {37, 38}:
        a, b = args(2)
        if type(a) is int and type(b) is int:
            return max(a, b) if dx_opcode == 37 else min(a, b)
        return _op('int_max' if dx_opcode == 37 else 'int_min', a, b)
    if op == 'call' and type_name == 'i32' and dx_opcode == 40:
        a, b = args(2)
        if type(a) is int and type(b) is int:
            return a if (a & 0xffffffff) <= (b & 0xffffffff) else b
        return _op('select', _op('int_ult', a, b), a, b)
    if op == 'call' and type_name == 'float':
        unary = {6: 'abs', 7: 'saturate', 12: 'cos', 13: 'sin', 15: 'acos', 24: 'sqrt', 27: 'floor', 28: 'ceil', 29: 'trunc'}
        if dx_opcode in unary:
            return _op(unary[dx_opcode], *args(1))
        if dx_opcode == 21:
            return _op('pow', 2.0, *args(1))
        if dx_opcode == 14:
            a, = args(1)
            return _op('div', _op('sin', a), _op('cos', a))
        if dx_opcode == 25:
            return _op('div', 1.0, _op('sqrt', *args(1)))
        if dx_opcode == 22:
            a, = args(1)
            return _op('sub', a, _op('floor', a))
        if dx_opcode in {35, 36}:
            return _op('max' if dx_opcode == 35 else 'min', *args(2))
        if dx_opcode == 46:
            return _op('fma', *args(3))
        if dx_opcode == 55:
            a = args(6)
            return _op('add', _op('add', _op('mul', a[0], a[3]), _op('mul', a[1], a[4])), _op('mul', a[2], a[5]))
        if dx_opcode == 56:
            a = args(8)
            return _op('add', _op('add', _op('mul', a[0], a[4]), _op('mul', a[1], a[5])),
                       _op('add', _op('mul', a[2], a[6]), _op('mul', a[3], a[7])))
    raise ScalarLoweringError(f'unsupported DXIL scalar operation {op} {type_name} predicate={predicate!r} opcode={dx_opcode!r}')
