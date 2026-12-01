"""Profile for the verified WetStar SingleBurstSmoke ParticleRead shader."""
from .wetstar_trail_reader import bind_profile, program_hash
from .wetstar_second_burst_smoke import PROFILE as SECOND_SMOKE_PROFILE

PROFILE = {**SECOND_SMOKE_PROFILE,
           'hash': '4e4105ad4da8262b0d80d200c757d2c404502258baaf53e0256995631e75e64e'}


def is_program(program):
    return program_hash(program) == PROFILE['hash']


def bind(lifted, program, phase, source, *, strict=True):
    return bind_profile(lifted, program, phase, source, PROFILE, strict=strict)
