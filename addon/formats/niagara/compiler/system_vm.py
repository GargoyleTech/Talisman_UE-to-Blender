"""Decode UE 4.27 VectorVM instructions and their serialized operands."""


import struct


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def num(self, fmt):
        size = struct.calcsize('<' + fmt)
        if self.pos + size > len(self.data):
            raise ValueError(f'truncated bytecode at offset {self.pos}')
        value = struct.unpack_from('<' + fmt, self.data, self.pos)[0]
        self.pos += size
        return value


_OPCODES = (
    "done add sub mul div mad lerp rcp rsq sqrt neg abs exp exp2 log log2 sin cos "
    "tan asin acos atan atan2 ceil floor fmod frac trunc clamp min max pow round "
    "sign step random noise cmplt cmple cmpgt cmpge cmpeq cmpneq select addi subi "
    "muli divi clampi mini maxi absi negi signi randomi cmplti cmplei cmpgti cmpgei "
    "cmpeqi cmpneqi bit_and bit_or bit_xor bit_not bit_lshift bit_rshift logic_and "
    "logic_or logic_xor logic_not f2i i2f f2b b2f i2b b2i inputdata_float "
    "inputdata_int32 inputdata_half inputdata_noadvance_float "
    "inputdata_noadvance_int32 inputdata_noadvance_half outputdata_float "
    "outputdata_int32 outputdata_half acquireindex external_func_call exec_index "
    "noise2D noise3D enter_stat_scope exit_stat_scope update_id acquire_id "
    "NumOpcodes"
).split()
_ARITIES = {
    1: (
        "rcp rsq sqrt neg abs exp exp2 log log2 sin cos tan asin acos atan ceil floor "
        "frac trunc round sign random noise absi negi signi randomi bit_not logic_not "
        "f2i i2f f2b b2f i2b b2i"
    ),
    2: (
        "add sub mul div atan2 fmod min max pow step cmplt cmple cmpgt cmpge cmpeq "
        "cmpneq addi subi muli divi mini maxi cmplti cmplei cmpgti cmpgei cmpeqi cmpneqi"
        " bit_and bit_or bit_xor bit_lshift bit_rshift logic_and logic_or logic_xor "
        "noise2D"
    ),
    3: (
        "mad lerp clamp select clampi noise3D"
    ),
}


def opcode_profile():
    """Return the UE 4.27 VectorVM opcode table and optimized operand counts."""
    return _OPCODES, {op: arity for arity, ops in _ARITIES.items() for op in ops.split()}


def properties(tags):
    if not isinstance(tags, list):
        raise ValueError('expected tagged property list')
    return {tag['name']: tag.get('value') for tag in tags}


def decode_bytecode(code, functions, registers, names, arities, *, ext_fn_idx_size=1):
    r = Reader(code)
    records = []

    def register(value):
        if value >= registers:
            raise ValueError(f'register {value} outside {registers} registers at {r.pos}')
        return value

    while r.pos < len(code):
        start = r.pos
        index = r.num('B')
        if index >= len(names) or names[index] == 'NumOpcodes':
            raise ValueError(f'unknown opcode {index} at {start}')
        op = names[index]
        row = {'offset': start, 'op': op}
        if op in arities:
            arity = arities[op]
            mask = r.num('B')
            if mask >= 1 << arity:
                raise ValueError(f'invalid operand mask {mask} for {op} at {start}')
            sources = []
            for i in range(arity):
                value = r.num('H')
                sources.append({'constant': value} if mask & (1 << i) else {'register': register(value)})
            row.update(sources=sources, destination=register(r.num('H')))
        elif op.startswith('inputdata'):
            row.update(dataset=r.num('H'), component=r.num('H'), destination=register(r.num('H')))
        elif op.startswith('outputdata') or op == 'acquireindex':
            mask = r.num('B')
            if mask not in (0, 1):
                raise ValueError(f'invalid source mask {mask} at {start}')
            row['dataset'] = r.num('H')
            if op.startswith('outputdata'):
                row['indexRegister'] = register(r.num('H'))
            value = r.num('H')
            row['source'] = {'constant': value} if mask else {'register': register(value)}
            if op == 'acquireindex':
                row['destination'] = register(r.num('H'))
            else:
                row['component'] = r.num('H')
        elif op == 'external_func_call':
            index = r.num('H' if ext_fn_idx_size == 2 else 'B')
            if index >= len(functions):
                raise ValueError(f'external function index {index} out of range at {start}')
            function = properties(functions[index])
            row.update(functionIndex=index, functionName=function['Name'], owner=function['OwnerName'])
            row['inputs'] = [r.num('H') for _ in function['InputParamLocations']]
            row['outputs'] = [r.num('H') for _ in range(function['NumOutputs'])]
            for value in row['inputs']:
                if value & 0x8000:
                    register(value & 0x7fff)
            for value in row['outputs']:
                if value & 0x7fff != 0x7fff:
                    register(value & 0x7fff)
        elif op == 'exec_index':
            row['destination'] = register(r.num('H'))
        elif op == 'enter_stat_scope':
            row['scopeConstant'] = r.num('H')
        elif op == 'exit_stat_scope':
            pass
        elif op in ('update_id', 'acquire_id'):
            row.update(dataset=r.num('H'), registers=[register(r.num('H')), register(r.num('H'))])
        elif op == 'done':
            if r.pos != len(code):
                raise ValueError(f'trailing bytes after done at {start}')
        else:
            raise ValueError(f'unsupported opcode {op} at {start}')
        row['size'] = r.pos - start
        records.append(row)
        if op == 'done':
            return records
    raise ValueError('bytecode has no terminal done')
