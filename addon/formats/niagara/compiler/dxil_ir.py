"""Small lossless parser for textual LLVM/DXIL function bodies.

This module deliberately leaves typed operands as text: LLVM integer widths,
fast-math flags, signed predicates, and hexadecimal FP bit patterns must not be
silently normalized by the parser. Consumers decide which operations they can
lower and should reject the rest.
"""


from dataclasses import dataclass, field
from functools import lru_cache
import re
import struct


class DXILParseError(ValueError):
    """Invalid or unsupported textual function structure."""


@dataclass
class Instruction:
    result: str | None
    opcode: str
    operands: list[str]
    call_name: str | None
    phi_pairs: list[tuple[str, str]]
    text: str
    line: int
    comment: str = ""


@dataclass
class Block:
    label: str
    instructions: list[Instruction] = field(default_factory=list)
    predecessors: list[str] = field(default_factory=list)


@dataclass
class Function:
    name: str
    blocks: list[Block]
    header: str


def split_top_level(text: str, delimiter: str = ',') -> list[str]:
    """Split operands without splitting nested aggregate/call operands."""
    parts, stack, start = [], [], 0
    matching = {')': '(', ']': '[', '}': '{', '>': '<'}
    quoted = escaped = False
    for i, char in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char in '([{<':
            stack.append(char)
        elif char in ')]}>':
            if not stack or stack.pop() != matching[char]:
                raise DXILParseError(f"unbalanced operand: {text}")
        elif char == delimiter and not stack:
            parts.append(text[start:i].strip())
            start = i + 1
    if stack or quoted:
        raise DXILParseError(f"unbalanced operand: {text}")
    parts.append(text[start:].strip())
    return parts


def parse_number(value: str):
    """Decode a scalar LLVM literal, including LLVM's double-bit hex floats.

    Type widths and signedness remain the caller's responsibility. Hex values
    are decoded as IEEE-754 doubles only when written in the 16-digit LLVM
    floating-point form; integer hex literals otherwise remain integers.
    """
    value = value.strip()
    if value in ('true', 'false'):
        return value == 'true'
    if re.fullmatch(r'0x[0-9A-Fa-f]{16}', value):
        return struct.unpack('>d', bytes.fromhex(value[2:]))[0]
    if re.fullmatch(r'[-+]?\d+', value):
        return int(value, 10)
    if re.fullmatch(r'0x[0-9A-Fa-f]+', value):
        return int(value, 16)
    try:
        return float(value)
    except ValueError as exc:
        raise DXILParseError(f"not a numeric literal: {value}") from exc


def _instruction(source: str, line: int) -> Instruction:
    code, _, comment = source.partition(';')
    code = code.strip()
    match = re.match(r'^(?:(%[-\w.$]+)\s*=\s*)?(.*)$', code)
    result = match.group(1)[1:] if match.group(1) else None
    body = match.group(2)
    op = re.match(r'^(?:(?:tail|musttail|notail)\s+)?([\w.]+)(?:\s+|$)(.*)$', body)
    if not op:
        raise DXILParseError(f"line {line}: invalid instruction: {source}")
    opcode, rest = op.groups()
    call_name = None
    phi_pairs = []
    if opcode == 'call':
        call = re.search(r'@([\w.$-]+)\s*\(', rest)
        if not call:
            raise DXILParseError(f"line {line}: unsupported call: {source}")
        call_name = call.group(1)
        start = call.end()
        depth = 1
        end = start
        while end < len(rest) and depth:
            if rest[end] == '(':
                depth += 1
            elif rest[end] == ')':
                depth -= 1
            end += 1
        if depth:
            raise DXILParseError(f"line {line}: unclosed call: {source}")
        operands = split_top_level(rest[start:end - 1]) if rest[start:end - 1].strip() else []
    else:
        operands = split_top_level(rest) if rest else []
    if opcode == 'phi':
        pairs = re.findall(r'\[\s*(.*?)\s*,\s*%([-\w.$]+)\s*\]', rest)
        if not pairs:
            raise DXILParseError(f"line {line}: unsupported phi: {source}")
        phi_pairs = [(value.strip(), label) for value, label in pairs]
    return Instruction(result, opcode, operands, call_name, phi_pairs, code, line, comment.strip())


@lru_cache(maxsize=128)
def parse_text(text: str, entry: str | None = None) -> Function:
    """Parse one function from DXC textual disassembly, preserving block order."""
    lines = text.splitlines()
    starts = []
    for i, line in enumerate(lines):
        match = re.match(r'^\s*define\b.*?@([\w.$-]+)\s*\(', line)
        if match and (entry is None or match.group(1) == entry):
            starts.append((i, match.group(1)))
    if len(starts) != 1:
        raise DXILParseError(f"expected one matching function for {entry!r}, found {len(starts)}")
    start, name = starts[0]
    if '{' not in lines[start]:
        raise DXILParseError(f"line {start + 1}: multiline function header unsupported")
    blocks = [Block('0')]
    labels = {'0'}
    ended = False
    for i in range(start + 1, len(lines)):
        line = lines[i].strip()
        if line == '}':
            ended = True
            break
        label = re.match(r'^(?:;\s*<label>:\s*|)([-\w.$]+):?(?:\s*;.*)?$', line)
        # Old DXC prints numeric labels as comments; LLVM also prints foo:.
        if line.startswith('; <label>:'):
            label = re.match(r'^;\s*<label>:\s*([-\w.$]+)', line)
        elif not re.match(r'^[-\w.$]+:', line):
            label = None
        if label:
            name_label = label.group(1)
            preds = re.search(r'preds\s*=\s*(.*)', line)
            predecessors = re.findall(r'%([-\w.$]+)', preds.group(1)) if preds else []
            if name_label in labels:
                if name_label == '0' and len(blocks) == 1 and not blocks[0].instructions:
                    blocks[0].predecessors = predecessors
                    continue
                raise DXILParseError(f"line {i + 1}: duplicate block {name_label}")
            labels.add(name_label)
            blocks.append(Block(name_label, predecessors=predecessors))
        elif line and not line.startswith(';'):
            try:
                blocks[-1].instructions.append(_instruction(line, i + 1))
            except DXILParseError as exc:
                raise DXILParseError(f"line {i + 1}: {exc}") from exc
    if not ended:
        raise DXILParseError(f"function {name} has no closing brace")
    if not blocks[0].instructions and len(blocks) > 1:
        blocks.pop(0)
    if not any(block.instructions for block in blocks):
        raise DXILParseError(f"function {name} has no instructions")
    return Function(name, blocks, lines[start].strip())


def ssa_ref(operand: str) -> str | None:
    """Return the trailing SSA reference in a typed operand, without '%'.

    Aggregate operands and casts require their own parsing; this helper avoids
    mistaking a leading named LLVM type such as %dx.types.Handle for a value.
    """
    match = re.search(r'(?:^|\s)%([-\w.$]+)\s*$', operand)
    return match.group(1) if match else None
