"""Bounded UE4.26 tagged-property inspection for the supplied local fixture.

Not an importer: unknown native structs remain opaque and failures are retained.
"""
from pathlib import Path
import hashlib
import json
import struct




class Reader:
    def __init__(self, data, names, pos=0, end=None, padding=False):
        self.data, self.names, self.pos = data, names, pos
        self.end = len(data) if end is None else end
        self.padding = padding

    def take(self, size):
        if size < 0 or self.pos + size > self.end:
            raise ValueError(f'out of bounds: {self.pos}+{size}>{self.end}')
        start = self.pos
        self.pos += size
        return self.data[start:self.pos]

    def num(self, fmt):
        return struct.unpack('<' + fmt, self.take(struct.calcsize('<' + fmt)))[0]

    def name(self):
        index, number = self.num('i'), self.num('i')
        if not 0 <= index < len(self.names) or not 0 <= number < 10000000:
            raise ValueError(f'invalid FName {index},{number}')
        return self.names[index] + (f'_{number-1}' if number else '')

    def string(self):
        size = self.num('i')
        if not size:
            return ''
        raw = self.take(size if size > 0 else -size * 2)
        if not raw.endswith(b'\0' if size > 0 else b'\0\0'):
            raise ValueError('unterminated string')
        return raw[:-1].decode('utf-8') if size > 0 else raw[:-2].decode('utf-16le')

    def count(self):
        value = self.num('i')
        if not 0 <= value <= 100000:
            raise ValueError(f'invalid count {value}')
        return value

    def tag_header(self):
        start = self.pos
        name = self.name()
        if name == 'None':
            return None
        kind, size, index = self.name(), self.num('i'), self.num('i')
        info = {}
        if kind == 'StructProperty':
            info = {'StructType': self.name(), 'StructGuid': self.take(16).hex()}
        elif kind == 'BoolProperty':
            info['Bool'] = bool(self.num('B'))
        elif kind in ['ByteProperty', 'EnumProperty']:
            info['EnumName'] = self.name()
        elif kind in ['ArrayProperty', 'SetProperty']:
            info['InnerType'] = self.name()
        elif kind == 'MapProperty':
            info['InnerType'], info['ValueType'] = self.name(), self.name()
        guid = self.num('B')
        if guid not in [0, 1]:
            raise ValueError('invalid property GUID flag')
        if guid:
            info['PropertyGuid'] = self.take(16).hex()
        return {'name': name, 'type': kind, 'size': size, 'index': index,
                'tagStart': start, 'payloadStart': self.pos, 'payloadEnd': self.pos + size, 'info': info}

    def tags(self):
        result = []
        while len(result) < 4096:
            tag = self.tag_header()
            if tag is None:
                return result
            if tag['size'] < 0 or tag['payloadEnd'] > self.end:
                raise ValueError('property exceeds enclosing bounds')
            child = Reader(self.data, self.names, self.pos, tag['payloadEnd'], self.padding)
            try:
                tag['value'] = child.value(tag['type'], tag['info'])
                if child.pos != child.end:
                    tag['unconsumedBytes'] = child.end-child.pos
            except (ValueError, AssertionError, UnicodeError, struct.error) as error:
                tag['decodeError'] = str(error)
            result.append(tag)
            self.pos = tag['payloadEnd']
        raise ValueError('unterminated tag list')

    def native_variable(self, kind):
        start = self.pos
        name = self.name()
        type_tags = self.tags()
        result = {'name': name, 'typeDefinition': type_tags, 'start': start}
        if kind == 'NiagaraVariable':
            if self.padding:
                result['unknownBefore'] = [self.num('i'), self.num('i')]
            size = self.count()
            result['dataStart'] = self.pos
            raw = self.take(size)
            result['dataHex'] = raw.hex()
            if size and size % 4 == 0:
                result['asFloat32'] = list(struct.unpack('<'+'f'*(size//4), raw))
                result['asInt32'] = list(struct.unpack('<'+'i'*(size//4), raw))
            if self.padding:
                result['unknownAfter'] = self.num('i')
        elif kind == 'NiagaraVariableWithOffset':
            result['offset'] = self.num('i')
        result['end'] = self.pos
        return result

    def value(self, kind, info):
        if kind == 'BoolProperty':
            return info['Bool'] if 'Bool' in info else bool(self.num('B'))
        if kind in ['IntProperty', 'ObjectProperty', 'WeakObjectProperty']:
            return self.num('i')
        if kind in ['UInt32Property']:
            return self.num('I')
        if kind == 'UInt16Property':
            return self.num('H')
        if kind == 'FloatProperty':
            return self.num('f')
        if kind == 'DoubleProperty':
            return self.num('d')
        if kind in ['NameProperty', 'EnumProperty']:
            return self.name()
        if kind in ['StrProperty']:
            return self.string()
        if kind == 'ByteProperty':
            return self.name() if info.get('EnumName', 'None') != 'None' else self.num('B')
        if kind == 'StructProperty':
            name = info['StructType']
            if name in ['NiagaraVariable', 'NiagaraVariableBase', 'NiagaraVariableWithOffset']:
                return self.native_variable(name)
            if name == 'NiagaraDataInterfaceGPUParamInfo':
                # Modern fixture profile (Niagara custom version 71), as written
                # by NiagaraShader.cpp; older-version gates are not modeled.
                symbol, class_name = self.string(), self.string()
                functions = []
                for _ in range(self.count()):
                    definition, instance = self.name(), self.string()
                    specifiers = [(self.name(), self.name()) for _ in range(self.count())]
                    functions.append({'definition': definition, 'instance': instance, 'specifiers': specifiers})
                return {'symbol': symbol, 'className': class_name, 'functions': functions}
            if name in ['Guid']:
                return self.take(16).hex()
            if name in ['Vector', 'Rotator', 'Vector2D', 'LinearColor', 'Vector4']:
                size = {'Vector': 3, 'Rotator': 3, 'Vector2D': 2, 'LinearColor': 4, 'Vector4': 4}[name]
                return [self.num('f') for _ in range(size)]
            return self.tags()
        if kind == 'ArrayProperty':
            count = self.count()
            inner = info['InnerType']
            if inner == 'ByteProperty':
                raw = self.take(count)
                return {'count': count, 'hex': raw.hex(), 'sha256': hashlib.sha256(raw).hexdigest()}
            if inner == 'StructProperty':
                header = self.tag_header()
                if header is None or header['type'] != 'StructProperty':
                    raise ValueError('missing array struct descriptor')
                values = [self.value(inner, header['info']) for _ in range(count)]
                return {'count': count, 'structType': header['info']['StructType'], 'values': values}
            return [self.value(inner, {}) for _ in range(count)]
        raise ValueError('unsupported value type '+kind)



def find_tag(tags, name):
    if not isinstance(tags, list):
        return None
    return next((x for x in tags if isinstance(x, dict) and x.get('name') == name), None)


def value_of(tags, name):
    tag = find_tag(tags, name)
    if not tag or 'decodeError' in tag or tag.get('unconsumedBytes'):
        return None
    return tag.get('value')


def decode_properties(data, meta):
    """Inspect a bounded export against its ArchiveProbe package name table."""
    names = meta['names']
    if not isinstance(names, list) or not all(isinstance(x, str) for x in names):
        raise ValueError('metadata names must be a string array')
    digest = hashlib.sha256(data).hexdigest()
    if meta.get('sha256') and digest.lower() != meta['sha256'].lower():
        raise ValueError('export SHA-256 does not match metadata')
    report = {'source_sha256': digest, 'source_size': len(data), 'package': meta.get('path'),
              'export_index': meta.get('index'), 'export_name': meta.get('name'),
              'profile': 'UE4 tagged properties; NiagaraVariable without extra padding',
              'property_end': None, 'usage': None, 'rapid_iteration_parameters': None,
              'script_execution_param_store': None, 'attributes': None,
              'attribute_register_components': None, 'data_interfaces': None}
    reader = Reader(data, names)
    try:
        tags = reader.tags()
        report['property_end'] = reader.pos
        report['usage'] = value_of(tags, 'Usage')
        report['rapid_iteration_parameters'] = value_of(tags, 'RapidIterationParameters')
        report['script_execution_param_store'] = value_of(tags, 'ScriptExecutionParamStore')
        vm = value_of(tags, 'CachedScriptVM')
        attrs = value_of(vm, 'Attributes')
        if isinstance(attrs, dict):
            report['attributes'] = attrs.get('values')
        report['data_interfaces'] = {'vm_info': value_of(vm, 'DataInterfaceInfo'),
                                     'gpu_param_info': value_of(vm, 'DIParamInfo'),
                                     'default_interfaces': value_of(tags, 'CachedDefaultDataInterfaces')}
        report['properties'] = tags
    except (ValueError, AssertionError, UnicodeError, struct.error, RecursionError) as exc:
        report['parse_error'] = str(exc)
    return report


def main():
    import argparse
    import math
    import sys
    parser = argparse.ArgumentParser(description='Inspect a sample-profile UE4 cooked Niagara export with its ArchiveProbe JSON names.')
    parser.add_argument('export', type=Path, help='raw export bytes')
    parser.add_argument('metadata', type=Path, help='ArchiveProbe JSON with package name table and SHA-256')
    parser.add_argument('--output', type=Path, help='write JSON report (default stdout)')
    args = parser.parse_args()
    try:
        data = args.export.read_bytes()
        metadata_bytes = args.metadata.read_bytes()
        meta = json.loads(metadata_bytes)
        report = decode_properties(data, meta)
        report.update(source=str(args.export.resolve()), metadata=str(args.metadata.resolve()),
                      metadata_sha256=hashlib.sha256(metadata_bytes).hexdigest())
        def clean(obj):
            if isinstance(obj, float) and not math.isfinite(obj):
                return None
            if isinstance(obj, dict):
                return {k: clean(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [clean(v) for v in obj]
            return obj
        rendered = json.dumps(clean(report), indent=2, allow_nan=False) + '\n'
        if args.output:
            if args.output.resolve() in (args.export.resolve(), args.metadata.resolve()):
                raise ValueError('output must differ from inputs')
            args.output.write_text(rendered, encoding='utf-8')
        else:
            sys.stdout.write(rendered)
        return 0 if report['property_end'] is not None else 1
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f'cooked_properties: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
