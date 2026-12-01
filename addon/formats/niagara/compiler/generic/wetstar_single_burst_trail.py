"""Profile for the verified WetStar SingleBurstTrail ParticleRead shader."""
from .wetstar_trail_reader import bind_profile, program_hash

PROFILE = {
    'hash': 'ffb00e4e84986e597687fa97ee2971b037dcf9b11e6e275aad1de683e40118a2',
    'count_read': 140, 'int_buffer': 't3', 'float_buffer': 't2', 'remainder': 151,
    'divisor_select': 143, 'validity': (132, 135, 194),
    'counts': (133,152,168,182,192,240,254,270), 'nonnegative': 154,
    'bounds': (136,156,170,184,196,242,256,272),
    'count_masks': (134,153,169,183,193,241,255,271),
    'reads': {160:'Pos_Lerp0.x',163:'Pos_Lerp0.y',164:'Pos_Lerp0.z',
              174:'Pos_Cur.x',177:'Pos_Cur.y',178:'Pos_Cur.z',
              188:'SpawnDistance',200:'Distance_ThisUpdate_Adjusted',
              246:'Vel_Prev.x',249:'Vel_Prev.y',250:'Vel_Prev.z',
              260:'Vel_Cur.x',263:'Vel_Cur.y',264:'Vel_Cur.z',276:'InheritVelocity'},
}

def is_program(program):
    return program_hash(program) == PROFILE['hash']

def bind(lifted, program, phase, source, *, strict=True):
    return bind_profile(lifted, program, phase, source, PROFILE, strict=strict)
