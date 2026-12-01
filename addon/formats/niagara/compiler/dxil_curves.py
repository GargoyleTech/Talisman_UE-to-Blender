"""Recognize Niagara's scalar curve-LUT interpolation in DXIL dataflow.

A match is a proof of the complete sample expression, not just a nearby LUT
read. Reflected names and offsets identify the curve; cooked LUT values must be
provided separately by the caller.
"""


from .dxil_particle import _binding_resolvers, token
from .dxil_ir import ssa_ref


class _NoMatch(Exception):
    pass


def find_curve_samples(function, reflection):
    """Return sample SSA references mapped to reflected curve descriptors.

    Each descriptor contains `age` (the SSA input before range normalization),
    `curve` (the reflected common field prefix), `fields` (field names and
    offsets), `buffer` (the reflected LUT resource), and `line`. An expression
    resolver can substitute the sample at the result SSA reference after binding
    the cooked curve data. Only exact, fully verified stock lerps are reported.
    """
    defs = {inst.result: inst for block in function.blocks for inst in block.instructions
            if inst.result is not None}
    binding, uniform = _binding_resolvers(defs, reflection)
    field_map = {(buf['name'], field['offset']): field
                 for buf in reflection['constant_buffers'] for field in buf['fields']}

    def inst(ref, opcode=None):
        if not ref.startswith('%') or ref[1:] not in defs:
            raise _NoMatch()
        value = defs[ref[1:]]
        if opcode and value.opcode != opcode:
            raise _NoMatch()
        return value

    def operands(ref, opcode):
        return [token(x) for x in inst(ref, opcode).operands if not x.startswith('!')]

    def call(ref, name, opcode):
        value = inst(ref, 'call')
        if value.call_name != name or token(value.operands[0]) != str(opcode):
            raise _NoMatch()
        return [token(x) for x in value.operands[1:]]

    def pair(ref, opcode, known=None):
        values = operands(ref, opcode)
        if len(values) != 2:
            raise _NoMatch()
        if known is None:
            return values
        if values[0] == known:
            return values[1]
        if values[1] == known:
            return values[0]
        raise _NoMatch()

    def extract(ref):
        value = inst(ref, 'extractvalue')
        if len(value.operands) != 2 or token(value.operands[1]) != '0':
            raise _NoMatch()
        return '%' + ssa_ref(value.operands[0])

    def lut_read(ref):
        args = call(extract(ref), 'dx.op.bufferLoad.f32', 68)
        if len(args) != 3 or args[2] != 'undef':
            raise _NoMatch()
        resource = binding(args[0][1:]) if args[0].startswith('%') else None
        if resource is None:
            raise _NoMatch()
        return resource, args[1]

    def field(ref, suffix):
        item = uniform(ref[1:]) if ref.startswith('%') else None
        item_field = field_map.get(item) if item else None
        if not item_field or not item_field['name'].endswith(suffix):
            raise _NoMatch()
        return item, item_field

    def match(root, base, product):
        difference, frac = pair(product, 'fmul')
        try:
            high, low = operands(difference, 'fsub')
            fractional = call(frac, 'dx.op.unary.f32', 22)
        except _NoMatch:
            difference, frac = frac, difference
            high, low = operands(difference, 'fsub')
            fractional = call(frac, 'dx.op.unary.f32', 22)
        if low != base or len(fractional) != 1:
            raise _NoMatch()
        coordinate = fractional[0]
        low_resource, low_addr = lut_read(low)
        high_resource, high_addr = lut_read(high)
        if low_resource != high_resource:
            raise _NoMatch()
        # Extract both address addends by trying each as the common LUT offset.
        low_parts = pair(low_addr, 'add')
        high_parts = pair(high_addr, 'add')
        common = set(low_parts) & set(high_parts)
        if len(common) != 1:
            raise _NoMatch()
        offset = common.pop()
        index = pair(low_addr, 'add', offset)
        upper = pair(high_addr, 'add', offset)
        # Vector/color LUTs interleave four components, with the component
        # encoded as an OR after multiplying the sample index by four.
        def component_address(value):
            channel = 0
            added_channel = False
            value_inst = inst(value)
            if value_inst.opcode == 'add':
                left, right = operands(value, 'add')
                if right not in {'1', '2'}:
                    raise _NoMatch()
                channel, value = int(right), left
                added_channel = True
                value_inst = inst(value)
                if value_inst.opcode != 'mul':
                    raise _NoMatch()
            if value_inst.opcode == 'or':
                left, right = operands(value, 'or')
                if right not in {'1', '2', '3'}:
                    raise _NoMatch()
                channel, value = int(right), left
                value_inst = inst(value)
            if value_inst.opcode == 'mul':
                source, width = operands(value, 'mul')
                if width != '3' or channel >= 3 or (channel and not added_channel):
                    raise _NoMatch()
                return source, channel, 3
            if value_inst.opcode == 'shl':
                source, shift = operands(value, 'shl')
                if shift not in {'1', '2'}:
                    raise _NoMatch()
                width = 1 << int(shift)
                if channel >= width:
                    raise _NoMatch()
                return source, channel, width
            if channel:
                raise _NoMatch()
            return value, 0, 1
        index, low_channel, low_width = component_address(index)
        upper, high_channel, high_width = component_address(upper)
        if (low_channel, low_width) != (high_channel, high_width):
            raise _NoMatch()
        upper_args = call(upper, 'dx.op.binary.i32', 40)
        if len(upper_args) != 2:
            raise _NoMatch()
        cast = inst(index, 'fptoui')
        parts = cast.operands[0].split()
        if len(parts) != 4 or parts[0] != 'float' or parts[2:] != ['to', 'i32']:
            raise _NoMatch()
        floored = parts[1]
        if call(floored, 'dx.op.unary.f32', 27) != [coordinate]:
            raise _NoMatch()
        scaled = pair(coordinate, 'fmul')
        count_float = next((v for v in scaled if v.startswith('%') and
                            inst(v).opcode == 'uitofp'), None)
        if count_float is None:
            raise _NoMatch()
        saturated = pair(coordinate, 'fmul', count_float)
        cast = inst(count_float, 'uitofp').operands[0].split()
        if len(cast) != 4 or cast[0] != 'i32' or cast[2:] != ['to', 'float']:
            raise _NoMatch()
        count = cast[1]
        plus_one = next((v for v in upper_args if v != count), None)
        if count not in upper_args or plus_one is None:
            raise _NoMatch()
        if pair(plus_one, 'add', index) != '1':
            raise _NoMatch()
        normalized, = call(saturated, 'dx.op.unary.f32', 7)
        norm_parts = pair(normalized, 'fmul')
        subtract = next((v for v in norm_parts if v.startswith('%') and
                         inst(v).opcode == 'fsub'), None)
        if subtract is None:
            raise _NoMatch()
        inv_range = pair(normalized, 'fmul', subtract)
        age, minimum = operands(subtract, 'fsub')
        suffixes = {
            'minimum': '_MinTime', 'inverse_range': '_InvTimeRange',
            'count_minus_one': '_CurveLUTNumMinusOne', 'offset': '_LUTOffset',
        }
        refs = {'minimum': minimum, 'inverse_range': inv_range,
                'count_minus_one': count, 'offset': offset}
        fields = {}
        prefixes = set()
        buffers = set()
        for key, suffix in suffixes.items():
            (buffer_name, position), reflected = field(refs[key], suffix)
            expected_type = 'float' if key in {'minimum', 'inverse_range'} else 'uint'
            if reflected['type'] != expected_type:
                raise _NoMatch()
            buffers.add(buffer_name)
            prefixes.add(reflected['name'][:-len(suffix)])
            fields[key] = {'name': reflected['name'], 'offset': position}
        if len(prefixes) != 1 or len(buffers) != 1:
            raise _NoMatch()
        return {'age': age, 'curve': prefixes.pop(), 'fields': fields,
                'channel': low_channel, 'channels': low_width,
                'constant_buffer': buffers.pop(), 'buffer': low_resource,
                'line': inst(root).line}

    found = {}
    for ref, value in defs.items():
        if value.opcode != 'fadd':
            continue
        root = '%' + ref
        try:
            a, b = pair(root, 'fadd')
            for base, product in ((a, b), (b, a)):
                try:
                    found[root] = match(root, base, product)
                    break
                except (ValueError, TypeError, IndexError, _NoMatch):
                    pass
                # Fast-math may combine the LUT base with an unrelated addend
                # before adding the fractional delta.
                try:
                    summed = inst(base, 'fadd')
                    if 'fadd fast ' not in value.text or 'fadd fast ' not in summed.text:
                        continue
                    left, right = pair(base, 'fadd')
                except _NoMatch:
                    continue
                for low, addend in ((left, right), (right, left)):
                    try:
                        found[root] = {**match(root, low, product), 'addend': addend}
                        break
                    except (ValueError, TypeError, IndexError, _NoMatch):
                        pass
                if root in found:
                    break
        except (ValueError, TypeError, IndexError, _NoMatch):
            pass
    return found
