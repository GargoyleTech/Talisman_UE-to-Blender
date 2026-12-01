"""Bind Field Materia mesh CPU VMs using the observed Rebirth LWC layout.

LWC owner size is supported by resident Rebirth DXIL reflection, while the rest
of the layout follows stock UE 4.27 and the recovered execution store. Callers
must supply every live offset and execution-index/random expression explicitly.
"""


import math
import struct
from .particle_vm_lower import dependencies, lower, VectorVMLoweringError


def curve_expression(curve, time, component=0):
    """Stock Niagara CPU LUT sampler expressed in ordinary scalar GN IR."""
    samples = curve['samples']
    count = curve['num_samples_minus_one']
    channels = curve.get('channels', 1)
    if (not samples or not 0 <= component < channels or len(samples) != (count + 1) * channels
            or any(not math.isfinite(v) for v in samples)):
        raise VectorVMLoweringError('invalid curve LUT')
    values = samples[component::channels]
    if count == 0:
        return float(values[0])
    def op(name, *args): return {'op': name, 'args': list(args)}
    coord = op('min', op('max', op('mul', op('mul', op('sub', time, curve['min_time']),
                                               curve['inv_time_range']), float(count)), 0.0), float(count))
    lo = op('to_int_trunc', coord)
    hi = op('to_int_trunc', op('min', op('add', op('to_float', lo), 1.0), float(count)))
    a = {'op': 'lut_lookup', 'args': [lo], 'values': values}
    b = {'op': 'lut_lookup', 'args': [hi], 'values': values}
    return op('add', a, op('mul', op('sub', b, a), op('sub', coord, op('to_float', lo))))


def compile_particle_profile(vm, lanes, runtime, profile, *, execution_index, random_value, math_mode, external_functions=None, persistent_ids=None, output_overrides=None):
    """Compile a decoded particle VM phase; runtime keys are (byte offset, type).

    This function deliberately has no guessed runtime defaults. `vm` must be
    returned by the verified capture decoder, with the recovered `curves` added.
    Identity fields are checked but are not a substitute for calling that
    decoder on the original bytes. A caller should provide independent evidence
    of the UE kernel mode and note RNG differences when using preview random.
    """
    if not profile or (vm.get('capture_sha256'), vm.get('bytecode_sha256')) != profile[:2]:
        raise VectorVMLoweringError('unexpected particle VM identity')
    raw = bytes.fromhex(vm['literal_bytes_hex']); base, size = profile[2:]
    if len(raw) != size: raise VectorVMLoweringError('literal buffer size mismatch')
    signatures = {key: binding[1:] for key, binding in (external_functions or {}).items()
                  if isinstance(binding, tuple)}
    report = dependencies(vm, lanes, external_signatures=signatures, persistent_ids=persistent_ids, output_overrides=output_overrides)
    needed = {tuple(item[1:]) for entries in report.values() for item in entries if item[0] == 'constant'}
    bindings = dict(runtime)
    for offset, typ in needed:
        if not base <= offset < base + size:
            if (offset, typ) not in bindings:
                raise VectorVMLoweringError(f'missing live particle VM binding {(offset, typ)}')
            continue
        pos = offset - base
        if pos % 4 or pos + 4 > len(raw): raise VectorVMLoweringError('misaligned literal')
        word = struct.unpack_from('<i', raw, pos)[0]
        if typ == 'float':
            value = struct.unpack_from('<f', raw, pos)[0]
            if not math.isfinite(value): raise VectorVMLoweringError('nonfinite float literal')
        elif typ == 'int': value = word
        elif typ == 'bool':
            if word not in (0, -1): raise VectorVMLoweringError('non-mask boolean literal')
            value = word != 0
        else: raise VectorVMLoweringError(f'unsupported type {typ}')
        bindings[(offset, typ)] = value
    curves = {owner: (lambda data: lambda x: curve_expression(data, x))(data)
              for owner, data in vm['curves'].items()}
    return lower(vm, lanes, bindings, curves, execution_index=execution_index,
                 random_value=random_value, math_mode=math_mode, external_functions=external_functions,
                 persistent_ids=persistent_ids, output_overrides=output_overrides)
