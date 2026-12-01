"""Loss-aware inspection of D3DDisassemble SM5 assembly; no shader execution.

Instruction indices are zero-based and source lines are one-based. Unknown opcodes
and operand forms are retained verbatim, with unknown roles instead of guesses.
The inventory is syntactic, not a data-flow analysis or Niagara attribute mapping.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

_REGISTER = re.compile(r'^(?P<register>(?:r\d+|v[A-Za-z0-9_]*|o\d+|cb\d+|t\d+|u\d+|g\d+|s\d+))(?P<index>(?:\[[^\]]+\])*)(?:\.(?P<components>[xyzwrgba]+))?$', re.I)
_RESOURCE = re.compile(r'^(?:cb\d+|t\d+|u\d+|g\d+|s\d+)$', re.I)
# Only instructions whose destination count is established here receive roles.
_ONE_DEST = set('mov movc add mul mad div min max sqrt rsq rcp log exp frc round_ni round_ne round_pi round_z dp2 dp3 dp4 iadd imad imax imin umax umin ineg ishl ishr ushr and or xor not ieq ine ige ilt uge ult eq ne ge lt utof itof ftou ftoi bfi bfrev countbits firstbit_hi firstbit_lo firstbit_shi deriv_rtx deriv_rty sample sample_l sample_b sample_d sample_c sample_c_lz gather4'.split())
_TWO_DEST = {'imul', 'umul', 'udiv', 'sincos', 'uaddc', 'usubb'}
_NO_DEST = {'if_z', 'if_nz', 'else', 'endif', 'loop', 'endloop', 'switch', 'endswitch', 'case', 'default', 'break', 'breakc_z', 'breakc_nz', 'continue', 'continuec_z', 'continuec_nz', 'ret', 'retc_z', 'retc_nz', 'discard_z', 'discard_nz', 'sync', 'nop', 'label', 'call', 'callc_z', 'callc_nz'}


def split_operands(text: str) -> list[str]:
    """Split only at top-level commas, preserving vectors and relative indices."""
    result, start, stack = [], 0, []
    pairs = {')': '(', ']': '[', '}': '{'}
    for i, char in enumerate(text):
        if char in '([{':
            stack.append(char)
        elif char in ')]}':
            if stack and stack[-1] == pairs[char]:
                stack.pop()
        elif char == ',' and not stack:
            result.append(text[start:i].strip())
            start = i + 1
    if text.strip():
        result.append(text[start:].strip())
    return result


def parse_operand(text: str) -> dict:
    original = text.strip()
    value = original
    modifiers = []
    if value.startswith('-'):
        modifiers.append('negate')
        value = value[1:].strip()
    if value.startswith('|') and value.endswith('|'):
        modifiers.append('absolute')
        value = value[1:-1].strip()
    result = {'text': original, 'modifiers': modifiers}
    typed = re.fullmatch(r'(\([^()]*\))\s+(.+)', value)
    if typed:
        result['type_annotation'] = typed.group(1)
        value = typed.group(2)
    match = _REGISTER.fullmatch(value)
    if match:
        result.update(kind='register', register=match['register'],
                      index=match['index'] or None,
                      components=match['components'])
    elif re.fullmatch(r'l\(.*\)', value, re.I):
        result.update(kind='literal', values=split_operands(value[2:-1]))
    elif value.lower() == 'null':
        result.update(kind='null')
    else:
        result.update(kind='unknown')
    return result


def _roles(opcode: str, count: int) -> list[str]:
    base = opcode.split('(')[0]
    if base.endswith('_sat'):
        base = base[:-4]
    if base.startswith('dcl_'):
        return ['declaration'] * count
    if base.startswith('store_'):
        return ['memory_write'] + ['read'] * max(0, count - 1)
    if base.startswith('imm_atomic_'):
        return (['write', 'memory_read_write'] + ['read'] * count)[:count]
    if base.startswith('atomic_'):
        return (['memory_read_write'] + ['read'] * count)[:count]
    if base == 'ld' or base.startswith('ld_') or base in _ONE_DEST:
        return (['write'] + ['read'] * count)[:count]
    if base in _TWO_DEST:
        return (['write', 'write'] + ['read'] * count)[:count]
    if base in _NO_DEST or base.startswith('sync_'):
        return ['read'] * count
    return ['unknown'] * count


def normalize_cs_5_0_to_5_1(assembly: str) -> str:
    """Promote D3D11 SM 5.0 compute disassembly to canonical SM 5.1 space-0 syntax.

    SM 5.0 and SM 5.1 share identical compute instructions; only resource declarations
    and single-slot register syntax (`cb0[k]`, `t0`, `u0`, `s0`) differ from SM 5.1
    (`cb0[0][k]`, `T0[0]`, `U0[0]`, `S0[0]`, `space=0`). Non-cs_5_0 input is returned
    verbatim.
    """
    lines = assembly.splitlines()
    if not any(line.strip().lower() == 'cs_5_0' for line in lines):
        return assembly
    out = []
    for line in lines:
        code, sep, comment = line.partition('//')
        stripped = code.strip()
        if stripped.lower() == 'cs_5_0':
            out.append(code.replace('cs_5_0', 'cs_5_1', 1) + (sep + comment if sep else ''))
            continue
        low = stripped.lower()
        if low.startswith('dcl_constantbuffer '):
            code = re.sub(r'\bCB(\d+)\[(\d+)\]', r'CB\1[\1:\1][\2]', code)
            code = code.rstrip() + ', space=0'
        elif low.startswith(('dcl_resource_', 'dcl_uav_', 'dcl_sampler')):
            code = re.sub(r'\bt(\d+)\b', r'T\1[\1:\1]', code)
            code = re.sub(r'\bu(\d+)\b', r'U\1[\1:\1]', code)
            code = re.sub(r'\bs(\d+)\b', r'S\1[\1:\1]', code)
            code = code.rstrip() + ', space=0'
        elif stripped and not low.startswith('dcl_'):
            code = re.sub(r'^(\s*[a-z0-9_]+)_indexable(?:\([^)]*\))+', r'\1', code, flags=re.I)
            code = re.sub(r'\bcb(\d+)\[(?!\d+\]\[)', r'cb\1[\1][', code)
            code = re.sub(r'\bt(\d+)(\.[xyzwrgba]+)?\b', r'T\1[\1]\2', code)
            code = re.sub(r'\bu(\d+)(\.[xyzwrgba]+)?\b', r'U\1[\1]\2', code)
            code = re.sub(r'\bs(\d+)\b', r'S\1[\1]', code)
        out.append(code + (sep + comment if sep else ''))
    return '\n'.join(out)


def parse_sm5_program(payload: bytes) -> dict:
    """Parse a UE SM5 compute shader payload (both stock UE4 and extra-prefix Hogwarts, cs_5_0 and cs_5_1)."""
    from .dxbc import disassemble, parse_ue_sm5_payload
    last_error = None
    for extra in (True, False):
        try:
            native, _ = parse_ue_sm5_payload(payload, extra_prefix_u32=extra)
            return parse_program(normalize_cs_5_0_to_5_1(disassemble(native, hex_literals=True)))
        except Exception as err:
            last_error = err
    raise ValueError(f'Could not parse UE SM5 payload: {last_error}')


def parse_program(assembly: str) -> dict:
    """Return JSON-serializable raw instructions, control spans and I/O inventory."""
    instructions, warnings, spans, stack = [], [], [], []
    profile = None
    for line_no, line in enumerate(assembly.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith('//'):
            continue
        if re.fullmatch(r'[a-z]+_\d+_\d+', stripped, re.I):
            profile = stripped
            continue
        # Disassembler comments are not operands. Keep the complete original line.
        code = stripped.split('//', 1)[0].strip()
        if not code:
            continue
        parts = code.split(None, 1)
        opcode = parts[0]
        raw_operands = split_operands(parts[1]) if len(parts) == 2 else []
        roles = _roles(opcode, len(raw_operands))
        operands = [dict(parse_operand(s), role=role) for s, role in zip(raw_operands, roles)]
        idx = len(instructions)
        inst = {'index': idx, 'line': line_no, 'text': line, 'opcode': opcode, 'operands': operands}
        instructions.append(inst)
        base = opcode.lower().split('(')[0]
        if base in ('if_z', 'if_nz', 'loop', 'switch'):
            stack.append({'kind': 'if' if base.startswith('if_') else base, 'start': idx, 'branches': []})
        elif base in ('else', 'case', 'default'):
            expected = 'if' if base == 'else' else 'switch'
            if stack and stack[-1]['kind'] == expected:
                stack[-1]['branches'].append({'kind': base, 'instruction': idx})
            else:
                warnings.append(f'line {line_no}: unmatched {base}')
        elif base in ('endif', 'endloop', 'endswitch'):
            expected = {'endif': 'if', 'endloop': 'loop', 'endswitch': 'switch'}[base]
            if stack and stack[-1]['kind'] == expected:
                span = stack.pop()
                span['end'] = idx
                spans.append(span)
            else:
                warnings.append(f'line {line_no}: unmatched {base}')
    for span in stack:
        warnings.append(f"instruction {span['start']}: unclosed {span['kind']}")
        span['end'] = None
        spans.append(span)
    inventory = []
    for inst in instructions:
        for position, operand in enumerate(inst['operands']):
            if operand['kind'] == 'register' and _RESOURCE.fullmatch(operand['register']):
                inventory.append({'instruction': inst['index'], 'line': inst['line'],
                                  'opcode': inst['opcode'], 'operand': position,
                                  'register': operand['register'], 'index': operand['index'],
                                  'components': operand['components'], 'role': operand['role'],
                                  'text': operand['text']})
    return {'profile': profile, 'instructions': instructions,
            'control_spans': sorted(spans, key=lambda s: s['start']),
            'resource_inventory': inventory, 'warnings': warnings,
            'unknown_opcodes': sorted({i['opcode'] for i in instructions if any(o['role'] == 'unknown' for o in i['operands'])}),
            'opcode_counts': dict(sorted(Counter(i['opcode'] for i in instructions).items()))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assembly', type=Path, help='D3DDisassemble text file')
    parser.add_argument('-o', '--output', type=Path, help='JSON output (default: stdout)')
    args = parser.parse_args()
    result = parse_program(args.assembly.read_text(encoding='utf-8-sig'))
    serialized = json.dumps(result, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.write_text(serialized, encoding='utf-8')
    else:
        print(serialized, end='')


if __name__ == '__main__':
    main()


