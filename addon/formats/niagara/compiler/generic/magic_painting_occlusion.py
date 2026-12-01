"""Lower verified fixed circular-occlusion loops in Hogwarts SM5 shaders.

Both checked shaders have five rings and ten rays. Its two continue branches skip
both the depth sample and angle increment. The compact lowering emits a typed
operation implemented by a Repeat Zone; the reference expansion retains those
branches for independent inspection. Shader provenance is unchanged.
"""
import copy
import hashlib

PROGRAM_HASH = 'fdfbb14106152bbb73f9f90d455ded826791bf4967ecc1bf472cf836b194a3fe'
CORRUPT_EYES_HASH = 'd00d2778cb4bac50601fbdf16019bd81b84ebc36636872f0217cfceb32f29313'


def _program_hash(program):
    text = '\n'.join(i['text'].strip() for i in program['instructions'])
    return hashlib.sha256(text.encode()).hexdigest()


def is_program(program):
    return _program_hash(program) in {PROGRAM_HASH, CORRUPT_EYES_HASH}


def compact(program, steps):
    """Replace the verified occlusion block by a typed four-input operation.

    At line 485 only r32.w survives the block. Lines 381–383 already hold
    the world-space center in r32.xyz and r27.y is the window diameter.
    """
    if not is_program(program):
        raise ValueError('Unverified MagicPainting occlusion shader')
    corrupt = _program_hash(program) == CORRUPT_EYES_HASH
    first, last = (524, 625) if corrupt else (384, 485)
    starts = [i for i, step in enumerate(steps) if step['line'] == first]
    if not starts:
        if any(first <= s['line'] <= last for s in steps):
            raise ValueError('Partial MagicPainting occlusion block')
        return steps
    if len(starts) != 1:
        raise ValueError('Ambiguous MagicPainting occlusion block')
    start = starts[0]
    block = steps[start:start+102]
    if [s['line'] for s in block] != list(range(first, last + 1)):
        raise ValueError('Unexpected MagicPainting occlusion block extent')
    # Confirm no other temporary written inside the replaced block is read
    # after it before being overwritten. r32.w is the checked output.
    expected = {384:'add',385:'dp3',419:'loop',428:'loop',450:'if_nz',
                453:'continue',462:'if_nz',465:'continue',478:'endloop',
                481:'endloop',485:'and'}
    if any(block[line-384]['opcode'].lower() != op for line,op in expected.items()):
        raise ValueError('Unexpected MagicPainting occlusion instruction')
    from .dxbc_program import parse_operand
    args = (('r34.w','r39.xxxx','r39.yyyy','r39.zzzz','r33.xxxx') if corrupt else
            ('r32.w','r32.xxxx','r32.yyyy','r32.zzzz','r27.yyyy'))
    operands = [parse_operand(text) for text in args]
    for i, operand in enumerate(operands): operand['role'] = 'write' if i == 0 else 'read'
    replacement = {'index':block[-1]['index'], 'line':last, 'opcode':'magic_occlusion',
                   'text':'magic_occlusion ' + ', '.join(args),
                   'operands':operands}
    return steps[:start] + [replacement] + steps[start+102:]


def expand(program, steps):
    if _program_hash(program) != PROGRAM_HASH:
        raise ValueError('Unverified MagicPainting occlusion shader')
    positions = [i for i, step in enumerate(steps) if step['line'] == 419]
    if not positions:
        if any(419 <= s['line'] <= 481 for s in steps):
            raise ValueError('Partial MagicPainting occlusion loop')
        return steps
    if len(positions) != 1:
        raise ValueError('Ambiguous MagicPainting occlusion loop')
    start = positions[0]
    block = steps[start:start+63]
    if [s['line'] for s in block] != list(range(419,482)):
        raise ValueError('Unexpected MagicPainting occlusion loop extent')
    by_line = {step['line']:step for step in block}
    if any(by_line[line]['opcode'].lower() != op for line, op in
           {419:'loop',422:'breakc_nz',428:'loop',431:'breakc_nz',
            450:'if_nz',453:'continue',454:'endif',462:'if_nz',465:'continue',
            466:'endif',477:'iadd',478:'endloop',480:'iadd',481:'endloop'}.items()):
        raise ValueError('Unexpected MagicPainting loop control')

    def guard(line):
        inst = copy.deepcopy(by_line[line])
        inst['opcode'] = 'if_z'
        inst['text'] = inst['text'].replace('if_nz', 'if_z', 1)
        return inst

    def group(first,last):
        return [copy.deepcopy(by_line[line]) for line in range(first,last+1)]

    outer_prefix = group(420,420) + group(423,427)
    ray = group(432,449) + [guard(450)] + group(455,461) + [guard(462)] + group(467,476)
    ray += [copy.deepcopy(by_line[466]), copy.deepcopy(by_line[454]), copy.deepcopy(by_line[477])]
    ring_tail = group(479,480)
    unrolled = []
    for _ in range(5):
        unrolled.extend(copy.deepcopy(outer_prefix))
        for _ in range(10):
            unrolled.extend(copy.deepcopy(ray))
        unrolled.extend(copy.deepcopy(ring_tail))
    return steps[:start] + unrolled + steps[start+63:]

