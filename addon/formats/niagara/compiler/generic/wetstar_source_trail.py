"""Bind the verified WetStar SourceTrail GPU ParticleRead shader."""
import hashlib

from .lower_float import LoweringError

PROGRAM_HASH = 'c83eebb60c51235b0eca1a564098848327a1859b8ff5e4e315932bd60d5a36ff'


def is_program(program):
    text = '\n'.join(i['text'].strip() for i in program['instructions'])
    return hashlib.sha256(text.encode()).hexdigest() == PROGRAM_HASH


def bind(lifted, program, phase, source, *, strict=True):
    if not is_program(program) or not isinstance(source, str) or not source:
        raise LoweringError('Unverified WetStar SourceTrail particle reader')
    if phase != 'spawn':
        return
    nodes = {n['id']: n for n in lifted['nodes']}

    def find(line, op):
        matches = [n for n in nodes.values() if n.get('line') == line and n['op'] == op]
        if len(matches) > 1 or strict and len(matches) != 1:
            raise LoweringError(f'WetStar reader expected one {op} at line {line}')
        return matches[0] if matches else None

    def replace(node, op, **kwargs):
        ident = node['id']
        node.clear()
        node.update(id=ident, op=op, **kwargs)

    def add(op, **kwargs):
        ident = max(nodes, default=-1) + 1
        node = dict(id=ident, op=op, **kwargs)
        lifted['nodes'].append(node)
        nodes[ident] = node
        return ident

    # Shader identity fixes the HLSL function ordering and actual instruction
    # sequence. The first read samples integer NumParticles at index zero.
    count_read = find(147, 'resource_load')
    if count_read is not None and (count_read.get('binding') != 't5' or count_read.get('component') != 'x'):
        raise LoweringError('Unexpected WetStar integer dataset binding')
    zero = add('literal', text='0x00000000')
    if count_read is not None:
        replace(count_read, 'particle_read', args=[zero], source=source,
                attribute='Niagara.NumParticles', value_type='int')

    # imad(-divisor, signed quotient, dividend) at line 158 is the
    # compiler's signed-remainder sequence (lines 151-158). The exact shader
    # identity above verifies the entire sequence. Its divisor can be zero if
    # the source is empty: use an invalid index for that undefined GPU case.
    remainder = find(158, 'imad')
    if remainder is not None:
        neg_divisor, quotient, dividend = remainder['args']
        neg = nodes[neg_divisor]
        quotient_node = nodes[quotient]
        if neg.get('op') != 'negate' or quotient_node.get('op') != 'movc':
            raise LoweringError('Unexpected WetStar signed remainder expression')
        divisor = neg['args'][0]
        if nodes[divisor].get('op') != 'select_nonzero' or nodes[divisor].get('line') != 150:
            raise LoweringError('Unexpected WetStar remainder divisor')
        rem = add('signed_remainder', args=[dividend, divisor])
        nonzero = add('ine', args=[divisor, zero])
        invalid = add('literal', text='0xffffffff')
        replace(remainder, 'select_nonzero', args=[nonzero, rem, invalid])

    # Cooked producer layout proves all eight accessed variables exist and
    # have the types declared by the reader. Constant-buffer attribute-valid
    # and dataset-handle checks are therefore true for this bound emitter.
    for node in list(nodes.values()):
        if node.get('op') == 'ine' and node.get('line') in (139, 142, 201):
            replace(node, 'literal', text='0xffffffff')
        elif node.get('op') == 'unsupported_instruction' and node.get('opcode') == 'ld_uav_typed' and node.get('line') in (140,159,175,189,199,247,261,277):
            replace(node, 'particle_count', args=[], source=source)
        elif node.get('op') == 'ige' and node.get('line') == 161:
            # Each use is paired with an index < count check below. Unsigned
            # comparison rejects negative indices as well as oversized ones.
            replace(node, 'literal', text='0xffffffff')
        elif node.get('op') == 'ilt' and node.get('line') in (143, 163, 177, 191, 203, 249, 263, 279):
            node['op'] = 'ult'

    for node in list(nodes.values()):
        if node.get('op') == 'and' and node.get('line') in (141, 160, 176, 190, 200, 248, 262, 278):
            counts = [arg for arg in node['args'] if nodes[arg].get('op') == 'particle_count']
            if len(counts) != 1:
                raise LoweringError('Unexpected WetStar particle-count guard')
            replace(node, 'mov', args=counts)

    reads = {
        167:'Pos_Lerp0.x',170:'Pos_Lerp0.y',171:'Pos_Lerp0.z',
        181:'Pos_Cur.x',184:'Pos_Cur.y',185:'Pos_Cur.z',
        195:'SpawnDistance',207:'Distance_ThisUpdate_Adjusted',
        253:'Vel_Prev.x',256:'Vel_Prev.y',257:'Vel_Prev.z',
        267:'Vel_Cur.x',270:'Vel_Cur.y',271:'Vel_Cur.z',283:'InheritVelocity',
    }
    for line, attribute in reads.items():
        node = find(line, 'resource_load')
        if node is None:
            continue
        if remainder is None:
            raise LoweringError('WetStar reader index was not found')
        if node.get('binding') != 't4' or node.get('component') != 'x':
            raise LoweringError(f'Unexpected WetStar float dataset binding at line {line}')
        replace(node, 'particle_read', args=[remainder['id']], source=source,
                attribute='Niagara.' + attribute, value_type='float')
