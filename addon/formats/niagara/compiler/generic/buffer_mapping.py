"""Infer dataset component ordinals from cooked Niagara attribute order.

Usage: python tools/buffer_mapping.py properties.json archiveprobe.json
       python tools/buffer_mapping.py properties.json archiveprobe.json --bindings source-bindings.json

Source identities and cumulative cooked order are hypotheses; shader stores or
other independent evidence are needed to corroborate physical layout.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

# Only types whose scalar component layout is known to this tool. Unknown types
# block all subsequent ordinals because even their scalar category is unknown.
TYPES = {
    '/Script/Niagara.NiagaraFloat': ('float', ('',)),
    '/Script/Niagara.NiagaraInt32': ('int', ('',)),
    '/Script/Niagara.NiagaraBool': ('int', ('',)),
    # FNiagaraDataSetAccessorTypeInfo<FNiagaraID> reads these in this order.
    '/Script/Niagara.NiagaraID': ('int', ('Index', 'AcquireTag')),
    '/Script/Niagara.NiagaraRandInfo': ('int', ('Seed1', 'Seed2', 'Seed3')),
    '/Script/CoreUObject.Vector2D': ('float', ('x', 'y')),
    '/Script/CoreUObject.Vector2f': ('float', ('x', 'y')),
    '/Script/CoreUObject.Vector': ('float', ('x', 'y', 'z')),
    '/Script/CoreUObject.Vector3f': ('float', ('x', 'y', 'z')),
    '/Script/Niagara.NiagaraPosition': ('float', ('x', 'y', 'z')),
    '/Script/CoreUObject.Vector4': ('float', ('x', 'y', 'z', 'w')),
    '/Script/CoreUObject.Vector4f': ('float', ('x', 'y', 'z', 'w')),
    '/Script/CoreUObject.Quat': ('float', ('x', 'y', 'z', 'w')),
    '/Script/CoreUObject.Quat4f': ('float', ('x', 'y', 'z', 'w')),
    '/Script/CoreUObject.LinearColor': ('float', ('r', 'g', 'b', 'a')),
    '/Script/Niagara.NiagaraMatrix': ('float', tuple(f'Row{r}.{c}' for r in range(4) for c in 'xyzw')),
    '/Script/CoreUObject.Matrix44f': ('float', tuple(f'Row{r}.{c}' for r in range(4) for c in 'xyzw')),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def layout(report, metadata, bindings=None):
    attrs = report.get('attributes')
    if not isinstance(attrs, list):
        raise ValueError('report has no successfully decoded attribute array')
    imports = metadata.get('imports', [])
    if not isinstance(imports, list):
        raise ValueError('metadata imports must be an array')
    refs = {x['packageIndex']: x.get('path') for x in imports
            if isinstance(x, dict) and isinstance(x.get('packageIndex'), int) and not x.get('error')}
    tables = bindings or {}
    candidates = []
    for direction in ('inputs', 'outputs'):
        table = tables.get(direction, [])
        if not isinstance(table, list):
            raise ValueError(f'bindings {direction} must be an array')
        candidates.extend((direction, x) for x in table if isinstance(x, dict))
    counters = {'float': 0, 'int': 0}
    known = True
    rows = []
    unresolved = []
    for attr in attrs:
        name = attr.get('name') if isinstance(attr, dict) else None
        definitions = attr.get('typeDefinition') if isinstance(attr, dict) else None
        if not isinstance(name, str) or not isinstance(definitions, list):
            raise ValueError('invalid decoded attribute entry')
        ref_tags = [t for t in definitions if t.get('name') == 'ClassStructOrEnum']
        ref = ref_tags[0].get('value') if len(ref_tags) == 1 and not ref_tags[0].get('decodeError') else None
        type_path = refs.get(ref)
        spec = TYPES.get(type_path)
        if spec is None:
            known = False
            unresolved.append({'attribute': name, 'object_reference': ref, 'type_path': type_path})
            rows.append({'attribute': name, 'object_reference': ref, 'type_path': type_path,
                         'scalar': None, 'physical_ordinal_hypothesis': None,
                         'reason': 'unresolved or unsupported type; later ordinals are also unknown'})
            continue
        scalar, lanes = spec
        for lane in lanes:
            full_name = name + ('.' + lane if lane else '')
            matches = [dict(direction=d, dataset=x.get('dataset'), scalar=x.get('scalar'),
                            logical_component=x.get('component'), lines=x.get('lines'))
                       for d, x in candidates if x.get('attribute_lane') == full_name and x.get('scalar') == scalar]
            rows.append({'attribute': name, 'attribute_lane': full_name, 'object_reference': ref,
                         'type_path': type_path, 'scalar': scalar,
                         'physical_ordinal_hypothesis': counters[scalar] if known else None,
                         'source_matches': matches})
            counters[scalar] += 1
    return {'status': 'inferred' if known else 'incomplete',
            'interpretation': 'Sequential per-scalar ordinals inferred from cooked attribute order and resolved types; not verified by shader stores.',
            'counts_if_complete': counters if known else None, 'unresolved_types': unresolved, 'lanes': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('properties', type=Path)
    parser.add_argument('metadata', type=Path)
    parser.add_argument('--bindings', type=Path, help='JSON output from dataset_bindings.py')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        prop_bytes, metadata_bytes = args.properties.read_bytes(), args.metadata.read_bytes()
        props, meta = json.loads(prop_bytes), json.loads(metadata_bytes)
        if props.get('metadata_sha256') and props['metadata_sha256'] != sha(metadata_bytes):
            raise ValueError('metadata does not match the metadata used to decode this report')
        if props.get('source_sha256') and meta.get('sha256') and props['source_sha256'].lower() != meta['sha256'].lower():
            raise ValueError('metadata and decoded export hashes disagree')
        source = args.bindings.read_bytes() if args.bindings else None
        bindings = json.loads(source) if source is not None else None
        result = layout(props, meta, bindings)
        result['provenance'] = {'properties': str(args.properties.resolve()), 'properties_sha256': sha(prop_bytes),
                                'metadata': str(args.metadata.resolve()), 'metadata_sha256': sha(metadata_bytes),
                                'bindings': str(args.bindings.resolve()) if args.bindings else None,
                                'bindings_sha256': sha(source) if source is not None else None,
                                'package': props.get('package'), 'export_name': props.get('export_name'),
                                'export_sha256': props.get('source_sha256'), 'export_index': props.get('export_index')}
        rendered = json.dumps(result, indent=2) + '\n'
        if args.output:
            if args.output.resolve() in [x.resolve() for x in (args.properties, args.metadata, args.bindings) if x]:
                raise ValueError('output must differ from inputs')
            args.output.write_text(rendered, encoding='utf-8')
        else:
            sys.stdout.write(rendered)
        return 0
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f'buffer_mapping: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

