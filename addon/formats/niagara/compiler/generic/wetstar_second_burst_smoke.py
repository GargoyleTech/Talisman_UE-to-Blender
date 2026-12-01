"""Profile for the verified WetStar SecondburstSmoke ParticleRead shader."""
from .wetstar_trail_reader import bind_profile, program_hash
from .wetstar_single_burst_trail import PROFILE as SINGLE_PROFILE

# The entire reader sequence is the same, shifted two disassembly lines.
PROFILE = {**SINGLE_PROFILE,
           'hash': '8399960fcac655c5c2467ffaa086f32e2e61c86233936c4b905857f854d0f8e1'}
for _key in ('count_read', 'remainder', 'divisor_select', 'nonnegative'):
    PROFILE[_key] = SINGLE_PROFILE[_key] + 2
for _key in ('validity', 'counts', 'bounds', 'count_masks'):
    PROFILE[_key] = tuple(line + 2 for line in SINGLE_PROFILE[_key])
PROFILE['reads'] = {line + 2: name for line, name in SINGLE_PROFILE['reads'].items()}


def is_program(program):
    return program_hash(program) == PROFILE['hash']


def bind(lifted, program, phase, source, *, strict=True):
    return bind_profile(lifted, program, phase, source, PROFILE, strict=strict)
