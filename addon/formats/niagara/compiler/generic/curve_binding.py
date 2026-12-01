"""Recover Niagara curve constant-buffer fields from lifted DXBC.

This recognizes the address calculation for adjacent interleaved LUT
loads, not arbitrary buffer access. It makes no assumptions about CB slots.
"""
from __future__ import annotations
import re
import struct

_CB = re.compile(r'^cb\d+(?:\[\d+\])+\.[xyzw]$', re.I)


def recover_curve_bindings(lifted: dict) -> dict:
    """Return field-register names for each reachable curve resource.

    Reject unrecognized loads, unpaired addresses, and inconsistent fields.
    Each binding maps to min_time, inv_time_range, and num_samples_minus_one.
    """
    nodes = {n['id']: n for n in lifted['nodes']}

    def unpack(index, op, count):
        n = nodes.get(index, {})
        args = n.get('args', [])
        return args if n.get('op') == op and len(args) == count else None

    def cb(index):
        n = nodes.get(index, {})
        name = n.get('register', '')
        return name if n.get('op') == 'register' and _CB.fullmatch(name) else None

    def one(index):
        n = nodes.get(index, {})
        if n.get('op') != 'literal':
            return False
        try:
            text = n['text'].strip().lower()
            # Parsed bytecode preserves float constants as their IEEE-754
            # words, whereas disassembly text prints decimal literals.
            return int(text, 16) == 0x3f800000 if text.startswith('0x') else float(text) == 1.0
        except (ValueError, KeyError):
            return False

    def base(index):
        # floor(saturate((time - min) * inv_range) * N)
        floor = unpack(index, 'round_ni', 1)
        mul = unpack(floor[0], 'mul', 2) if floor else None
        if not mul:
            return None
        candidates = []
        for frac, num in (mul, mul[::-1]):
            num_name = cb(num)
            sat = unpack(frac, 'saturate', 1)
            scaled = unpack(sat[0], 'mul', 2) if sat else None
            if not num_name or not scaled:
                continue
            for delta, inv in (scaled, scaled[::-1]):
                inv_name = cb(inv)
                add = unpack(delta, 'add', 2)
                mad = unpack(delta, 'mad', 3)
                # When sample time is a literal zero, the compiler folds
                # (time - min) to just -min before multiplying by inv_range.
                neg_delta = unpack(delta, 'negate', 1)
                if not inv_name or not (add or mad or neg_delta):
                    continue
                # A preceding time multiplication can be folded into the
                # subtraction by the compiler: mad(time, scale, -min).
                for neg in (add if add else mad[2:] if mad else [delta]):
                    arg = unpack(neg, 'negate', 1)
                    min_name = cb(arg[0]) if arg else None
                    if min_name:
                        candidates.append((min_name, inv_name, num_name))
        candidates = set(candidates)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def neighbor(index):
        # movc(floor < N, floor + 1, floor)
        select = unpack(index, 'movc', 3)
        if not select:
            return None
        cond = unpack(select[0], 'lt', 2)
        plus = unpack(select[1], 'add', 2)
        floor = select[2]
        fields = base(floor)
        if not cond or not plus or not fields:
            return None
        if cond[0] != floor or cb(cond[1]) != fields[2]:
            return None
        if not ((plus[0] == floor and one(plus[1])) or
                (plus[1] == floor and one(plus[0]))):
            return None
        return floor, fields

    def literal(index):
        n = nodes.get(index, {})
        if n.get('op') != 'literal':
            return None
        try:
            text = n['text'].strip().lower()
            return (struct.unpack('<f', struct.pack('<I', int(text, 16)))[0]
                    if text.startswith('0x') else float(text))
        except (ValueError, KeyError, OverflowError, struct.error):
            return None

    def stride_index(index):
        # Vector LUTs store channels interleaved: stride * sample + channel.
        # DXBC may express multiplication by two as add(x, x).
        n = nodes.get(index, {})
        args = n.get('args', [])
        op = n.get('op')
        if op == 'mad' and len(args) == 3:
            for value, factor in (args[:2], args[1::-1]):
                stride, channel = literal(factor), literal(args[2])
                if stride in (2, 3, 4) and channel in range(int(stride)):
                    return value, int(stride), int(channel)
        if op == 'add' and len(args) == 2:
            if args[0] == args[1]:
                return args[0], 2, 0
            for value, offset in (args, args[::-1]):
                channel = literal(offset)
                mul = unpack(value, 'mul', 2)
                if mul:
                    for base_index, factor in (mul, mul[::-1]):
                        stride = literal(factor)
                        if stride in (2, 3, 4) and channel in range(int(stride)):
                            return base_index, int(stride), int(channel)
        mul = unpack(index, 'mul', 2)
        if mul:
            for value, factor in (mul, mul[::-1]):
                stride = literal(factor)
                if stride in (2, 3, 4):
                    return value, int(stride), 0
        return index, 1, 0

    grouped = {}
    loads = [n for n in lifted['nodes'] if n['op'] == 'resource_load']
    for load in loads:
        binding = load['binding']
        coords = load.get('args', [])
        address = unpack(coords[0], 'ftou', 1) if coords else None
        if load.get('component') != 'x' or not address:
            raise ValueError(f'Unsupported scalar curve load at line {load.get("line")}')
        floor, channels, channel = stride_index(address[0])
        fields = base(floor)
        if fields:
            kind = 'base'
        else:
            pair = neighbor(floor)
            if not pair:
                raise ValueError(f'Unrecognized curve address at line {load.get("line")}')
            floor, fields = pair
            kind = 'neighbor'
        grouped.setdefault(binding, []).append((floor, fields, kind, channels, channel))

    result = {}
    for binding, entries in grouped.items():
        fields_set = {entry[1] for entry in entries}
        if len(fields_set) != 1:
            raise ValueError(f'Ambiguous curve fields for {binding}')
        strides = {entry[3] for entry in entries}
        if len(strides) != 1:
            raise ValueError(f'Inconsistent curve channel count for {binding}')
        channels = strides.pop()
        for floor, _, _, _, _ in entries:
            pairs = {(kind, channel) for f, _, kind, _, channel in entries if f == floor}
            # Shader optimization can discard unused vector components. Each
            # component that remains must still have both adjacent samples;
            # the stride, rather than the set of loads, gives the LUT width.
            used_channels = {channel for _, channel in pairs}
            if pairs != {(kind, channel) for kind in ('base', 'neighbor') for channel in used_channels}:
                raise ValueError(f'Unpaired curve addresses for {binding}')
        minimum, inverse, count = fields_set.pop()
        result[binding] = {'min_time': minimum, 'inv_time_range': inverse,
                           'num_samples_minus_one': count}
        if channels != 1:
            result[binding]['channels'] = channels
    return result
