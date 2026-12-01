"""Profile for the verified WetStar SecondburstTrail ParticleRead shader."""
from .wetstar_trail_reader import bind_profile, program_hash

PROFILE = {
    'hash': '0d18610062733c56d0c74fec4ee461886ebb776fedf80056eeb62dc13893c0fc',
    'count_read': 195, 'int_buffer': 't5', 'float_buffer': 't4', 'remainder': 206,
    'divisor_select': 198, 'validity': (187,190,249),
    'counts': (188,207,223,237,247,295,309,325), 'nonnegative': 209,
    'bounds': (191,211,225,239,251,297,311,327),
    'count_masks': (189,208,224,238,248,296,310,326),
    'reads': {215:'Pos_Lerp0.x',218:'Pos_Lerp0.y',219:'Pos_Lerp0.z',
              229:'Pos_Cur.x',232:'Pos_Cur.y',233:'Pos_Cur.z',
              243:'SpawnDistance',255:'Distance_ThisUpdate_Adjusted',
              301:'Vel_Prev.x',304:'Vel_Prev.y',305:'Vel_Prev.z',
              315:'Vel_Cur.x',318:'Vel_Cur.y',319:'Vel_Cur.z',331:'InheritVelocity'},
}

def is_program(program):
    return program_hash(program) == PROFILE['hash']

def bind(lifted, program, phase, source, *, strict=True):
    return bind_profile(lifted, program, phase, source, PROFILE, strict=strict)
