"""Read Niagara compute resource and constant-buffer reflection from DXC disassembly.

This consumes the textual reflection comments emitted by dxc -dumpbin, not raw
DXIL. Bindings and field offsets come from each shader, not a fixed ABI profile.
"""


from functools import lru_cache
import re


_BUFFER = re.compile(r'^;\s*cbuffer\s+(\S+)\s*$')


_FIELD = re.compile(r'^;\s+(?:(row_major|column_major)\s+)?(\w+)\s+(\w+)'
                    r'(?:\[(\d+)\])?;\s*;\s*Offset:\s*(\d+)')


_SIZE = re.compile(r'^;\s*}\s*(\S+);\s*;\s*Offset:\s*(\d+)\s+Size:\s*(\d+)')


_RESOURCE = re.compile(r'^;\s*(\S+)\s+(cbuffer|texture|UAV|sampler)\s+(\S+)\s+(\S+)\s+(\S+)\s+(cb|t|u|s)(\d+)\s+(\d+)\s*$')


@lru_cache(maxsize=128)
def parse_reflection(disassembly):
    buffers, resources = [], []
    current = None
    for line in disassembly.splitlines():
        if match := _BUFFER.match(line):
            current = {'name': match[1], 'fields': []}
            buffers.append(current)
        elif current and (match := _FIELD.match(line)):
            matrix_major, kind, name, count, offset = match.groups()
            field = {'name': name, 'type': kind, 'offset': int(offset)}
            if matrix_major:
                field['matrix_major'] = matrix_major
            if count:
                field['array_count'] = int(count)
            current['fields'].append(field)
        elif current and (match := _SIZE.match(line)):
            if match[1] != current['name']:
                raise ValueError('constant buffer name mismatch')
            current.update(offset=int(match[2]), size=int(match[3]))
            current = None
        elif match := _RESOURCE.match(line):
            name, kind, fmt, dimension, resource_id, space, index, count = match.groups()
            resources.append({'name': name, 'type': kind, 'format': fmt,
                              'dimension': dimension, 'id': resource_id,
                              'register_class': space, 'register': int(index),
                              'count': int(count)})
    threads = re.search(r'NumThreads=\((\d+),(\d+),(\d+)\)', disassembly)
    entry = re.search(r'EntryFunctionName:\s*(\S+)', disassembly)
    if current or not buffers or not resources or not threads or not entry:
        raise ValueError('Missing or incomplete DXC reflection in disassembly')
    for buffer in buffers:
        if not any(r['name'] == buffer['name'] and r['type'] == 'cbuffer' for r in resources):
            raise ValueError('Missing resource binding for ' + buffer['name'])
    return {'entry': entry[1], 'threads': [int(x) for x in threads.groups()],
            'constant_buffers': buffers, 'resources': resources}
