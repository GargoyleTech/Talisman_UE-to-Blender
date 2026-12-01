"""Recognize reusable Niagara subexpressions before building their input nodes."""

from dataclasses import dataclass
import json
from typing import Callable, Sequence

from . import (
    bounded_scalar, curve_sample, floored_reciprocal, gpu_random_hash, gpu_three_seed_hash,
    guarded_normalize, linear_interpolation, normalized_age, periodic_wave, position_integration,
    positive_power, safe_divide, vector_length,
)


@dataclass(frozen=True)
class GroupCall:
    sample: Callable
    operands: Sequence
    options: tuple = ()
    input_types: tuple = ()
    output_type: str = 'FLOAT'

    def build(self, graph):
        inputs = [graph.expr(operand) for operand in self.operands]
        kinds = tuple(kind for _, kind in inputs)
        if self.input_types:
            valid = kinds == self.input_types
        else:
            valid = all(kind in {'FLOAT', 'INT'} for kind in kinds)
        if not valid:
            raise ValueError(f'Unexpected input types {kinds} for {self.sample.__module__}.{self.sample.__name__}')
        return self.sample(graph, *(value for value, _ in inputs), *self.options), self.output_type


# Each match returns the listed number of scalar operands, then any literal
# options (such as operand order). Earlier entries take precedence.
_SCALAR_PATTERNS = {
    'div': ((normalized_age.match, normalized_age.sample, 3),
            (floored_reciprocal.match, floored_reciprocal.sample, 2)),
    'fma': ((position_integration.match, position_integration.sample, 3),),
    'pow': ((positive_power.match, positive_power.sample, 3),),
    'min': ((bounded_scalar.match, bounded_scalar.sample, 3),),
    'sqrt': ((vector_length.match, vector_length.sample_length, 3),),
    'add': ((vector_length.match_squared, vector_length.sample_squared, 3),
            (linear_interpolation.match, linear_interpolation.sample, 3),
            (periodic_wave.match, periodic_wave.sample, 3)),
}


def _guarded_component(graph, x, y, z, threshold, fallback, axis, key):
    return guarded_normalize.sample(graph, (x, y, z, threshold, fallback), axis, key)


def match(expr, expressions, recognize_curves):
    if not isinstance(expr, dict) or not isinstance(op := expr.get('op'), str):
        return None
    if recognize_curves and op == 'add':
        for matcher, gpu in ((curve_sample.match, False), (curve_sample.match_gpu, True)):
            if result := matcher(expr, expressions):
                time, minimum, inverse, samples = result
                return GroupCall(curve_sample.sample, (time,), (minimum, inverse, samples, gpu))
    if recognize_curves and op == 'fma':
        if result := curve_sample.match_dxbc(expr, expressions):
            return GroupCall(curve_sample.sample_dxbc, result[:1], result)
    if op == 'mul':
        if result := gpu_random_hash.match(expr, expressions):
            return GroupCall(gpu_random_hash.sample, result, input_types=('INT', 'INT', 'INT', 'FLOAT'))
    if op == 'uint24_from_high':
        if result := gpu_three_seed_hash.match(expr, expressions):
            return GroupCall(gpu_three_seed_hash.sample, result[:3], result[3:], ('INT',) * 3, 'INT')
        if result := gpu_random_hash.match_int(expr, expressions):
            return GroupCall(gpu_random_hash.sample_int, result[:3], result[3:], ('INT',) * 3, 'INT')
    if op == 'select':
        if result := guarded_normalize.match(expr, expressions):
            operands, axis = result
            key = ('guarded_normalize', json.dumps(operands, sort_keys=True, separators=(',', ':')))
            return GroupCall(_guarded_component, operands, (axis, key))
        if result := safe_divide.match(expr, expressions):
            return GroupCall(safe_divide.sample, result)
    for matcher, sample, arity in _SCALAR_PATTERNS.get(op, ()):
        if result := matcher(expr, expressions):
            return GroupCall(sample, result[:arity], result[arity:])
    return None
