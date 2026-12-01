"""Decode a captured Niagara curve's cooked shader LUT.

Input is an ArchiveProbe export and its metadata, not an arbitrary package.  The
UE4 tagged-property parser validates bounds and the export digest.  Missing
time fields use UE4 NiagaraDataInterfaceCurveBase constructor defaults.
"""
import argparse
import json
import math
from pathlib import Path
import sys

from .cooked_properties import decode_properties


def decode_curve(data, metadata):
    channels = {
        '/Script/Niagara.NiagaraDataInterfaceCurve': 1,
        '/Script/Niagara.NiagaraDataInterfaceVector2DCurve': 2,
        '/Script/Niagara.NiagaraDataInterfaceVectorCurve': 3,
        '/Script/Niagara.NiagaraDataInterfaceVector4Curve': 4,
        '/Script/Niagara.NiagaraDataInterfaceColorCurve': 4,
    }.get(metadata.get('classPath'))
    if channels is None:
        raise ValueError('expected a supported Niagara curve export')
    if not metadata.get('sha256'):
        raise ValueError('capture metadata must include export SHA-256')
    report = decode_properties(data, metadata)
    if report['property_end'] is None:
        raise ValueError('cannot decode curve properties: ' + report.get('parse_error', 'unknown error'))
    tags = report['properties']
    by_name = {}
    for tag in tags:
        name = tag['name']
        if name in by_name:
            raise ValueError('duplicate property: ' + name)
        if 'decodeError' in tag or tag.get('unconsumedBytes'):
            raise ValueError('invalid property: ' + name)
        by_name[name] = tag

    def get(name, kind, default=None):
        tag = by_name.get(name)
        if tag is None:
            return default
        if tag['type'] != kind or tag['index'] != 0:
            raise ValueError('unexpected type or array index for ' + name)
        return tag['value']

    lut_tag = by_name.get('ShaderLUT')
    if not by_name and data[report['property_end']:] in (b'', b'\x00\x00\x00\x00'):
        # Default-constructed empty UE4 curve (delta-serialized against CDO): FRichCurve::Eval returns 0.
        lut = [0.0] * channels
        minimum, maximum, inverse, count_minus_one = 0.0, 1.0, 1.0, 0.0
    else:
        if not lut_tag or lut_tag['info'].get('InnerType') != 'FloatProperty':
            raise ValueError('missing scalar float ShaderLUT')
        lut = get('ShaderLUT', 'ArrayProperty')
        minimum = get('LUTMinTime', 'FloatProperty', 0.0)
        maximum = get('LUTMaxTime', 'FloatProperty', 1.0)
        inverse = get('LUTInvTimeRange', 'FloatProperty', 1.0)
        count_minus_one = get('LUTNumSamplesMinusOne', 'FloatProperty', 0.0)
    if not isinstance(lut, list) or not lut or len(lut) > 100000:
        raise ValueError('invalid ShaderLUT size')
    if len(lut) % channels or count_minus_one != len(lut) // channels - 1:
        raise ValueError('LUT sample count does not match ShaderLUT')
    if count_minus_one == 0 and minimum == maximum and math.isfinite(minimum) and not math.isfinite(inverse):
        # Single-key constant curve: UE computes 1/(max-min)=inf, but sampling returns lut[0..channels-1].
        inverse = 0.0
    if not all(math.isfinite(x) for x in [minimum, maximum, inverse, count_minus_one, *lut]):
        raise ValueError('non-finite curve data')
    if maximum < minimum or inverse < 0:
        raise ValueError('invalid LUT time range')
    result = {'package': metadata.get('path'), 'export_index': metadata.get('index'),
            'export_name': metadata.get('name'), 'outer': metadata.get('outer'),
            'source_sha256': report['source_sha256'], 'min_time': minimum,
            'max_time': maximum, 'inv_time_range': inverse,
            'num_samples_minus_one': count_minus_one, 'samples': lut,
            'property_end': report['property_end'],
            'trailing_bytes_hex': data[report['property_end']:].hex()}
    if channels != 1:
        result['channels'] = channels
    return result


def sample_curve(curve, time):
    """Sample the LUT with UE's clamped, linear interpolation."""
    if not math.isfinite(time):
        raise ValueError('sample time must be finite')
    n = curve['num_samples_minus_one']
    p = max(0.0, min(n, (time - curve['min_time']) * curve['inv_time_range'] * n))
    i = int(p)
    j = min(i + 1, int(n))
    channels = curve.get('channels', 1)
    values = [curve['samples'][i * channels + c] + (p - i) *
              (curve['samples'][j * channels + c] - curve['samples'][i * channels + c])
              for c in range(channels)]
    return values[0] if channels == 1 else values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('metadata', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        curve = decode_curve(args.export.read_bytes(), json.loads(args.metadata.read_text(encoding='utf-8')))
        rendered = json.dumps(curve, indent=2, allow_nan=False) + '\n'
        if args.output:
            if args.output.resolve() in (args.export.resolve(), args.metadata.resolve()):
                raise ValueError('output must differ from inputs')
            args.output.write_text(rendered, encoding='utf-8')
        else:
            sys.stdout.write(rendered)
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print('curve_data: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
