"""Read UE 4.27 version 2 shader archives and their asset associations.

This layout and LZ4 codec are based on UE 4.27 ShaderCodeArchive; other
engine forks or versions must be verified independently.
"""


import struct
from pathlib import Path


MAX_ARRAY_ITEMS = 10_000_000


MAX_SHADER_SIZE = 256 * 1024 * 1024


def lz4(data, expected):
    """Decompress one raw LZ4 block, checking all offsets and output lengths."""
    if expected < 0 or expected > MAX_SHADER_SIZE:
        raise ValueError('invalid LZ4 output size')
    output = bytearray()
    cursor = 0

    def read_length(initial):
        nonlocal cursor
        length = initial
        if length == 15:
            while True:
                if cursor >= len(data):
                    raise ValueError('truncated LZ4 length')
                value = data[cursor]
                cursor += 1
                length += value
                if length > expected:
                    raise ValueError('LZ4 length exceeds output size')
                if value != 255:
                    break
        return length

    while cursor < len(data):
        token = data[cursor]
        cursor += 1
        length = read_length(token >> 4)
        if cursor + length > len(data) or len(output) + length > expected:
            raise ValueError('invalid LZ4 literals')
        output.extend(data[cursor:cursor + length])
        cursor += length
        if cursor == len(data):
            break
        if cursor + 2 > len(data):
            raise ValueError('truncated LZ4 offset')
        offset = data[cursor] | (data[cursor + 1] << 8)
        cursor += 2
        if not offset or offset > len(output):
            raise ValueError('invalid LZ4 offset')
        length = read_length(token & 15) + 4
        if len(output) + length > expected:
            raise ValueError('invalid LZ4 match')
        for _ in range(length):
            output.append(output[-offset])
    if len(output) != expected:
        raise ValueError('LZ4 size mismatch')
    return bytes(output)


class Archive:
    def __init__(self, path, *, offset=0, length=None):
        self.path = Path(path)
        self.f = self.path.open('rb')
        try:
            self.f.seek(0, 2)
            file_size = self.f.tell()
            if type(offset) is not int or not 0 <= offset < file_size:
                raise ValueError('invalid archive file offset')
            if length is None:
                length = file_size - offset
            if type(length) is not int or not 0 < length <= file_size - offset:
                raise ValueError('invalid archive range length')
            self.size = offset + length
            self.f.seek(offset)
            self._read_header()
        except Exception:
            self.f.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def close(self):
        self.f.close()

    def _read(self, length):
        if length < 0 or length > self.size - self.f.tell():
            raise ValueError('truncated archive')
        data = self.f.read(length)
        if len(data) != length:
            raise ValueError('short archive read')
        return data

    def _array(self, fmt):
        count = struct.unpack('<I', self._read(4))[0]
        item_size = struct.calcsize(fmt)
        if count > MAX_ARRAY_ITEMS or count > (self.size - self.f.tell()) // item_size:
            raise ValueError('invalid archive array count')
        return list(struct.iter_unpack(fmt, self._read(count * item_size)))

    def _read_header(self):
        self.version = struct.unpack('<I', self._read(4))[0]
        if self.version != 2:
            raise ValueError(f'unsupported archive version {self.version}; expected 2')
        self.maps = [item[0].hex().upper() for item in self._array('<20s')]
        self.hashes = [item[0].hex().upper() for item in self._array('<20s')]
        self.map_entries = self._array('<IIII')
        self.entries = self._array('<QIIB')
        self.preloads = self._array('<QQ')
        self.indices = [item[0] for item in self._array('<I')]
        self.base = self.f.tell()
        if len(self.maps) != len(self.map_entries) or len(self.hashes) != len(self.entries):
            raise ValueError('archive array count mismatch')
        for start, count, preload_start, preload_count in self.map_entries:
            if start + count > len(self.indices):
                raise ValueError('invalid shader map range')
            if preload_start + preload_count > len(self.preloads):
                raise ValueError('invalid shader preload range')
        if any(index >= len(self.entries) for index in self.indices):
            raise ValueError('invalid shader index')
        if any(offset + size > self.size - self.base for offset, size, _, _ in self.entries):
            raise ValueError('shader data outside archive')

    @staticmethod
    def _check_index(index, count, label):
        if not isinstance(index, int) or not 0 <= index < count:
            raise IndexError(f'{label} index out of range: {index}')

    def find(self, hash):
        if not hasattr(self, '_map_lookup'):
            self._map_lookup = {}
            for index, value in enumerate(self.maps):
                self._map_lookup.setdefault(value, []).append(index)
        return list(self._map_lookup.get(hash.upper(), ()))

    def shaders(self, map_index):
        self._check_index(map_index, len(self.map_entries), 'shader map')
        start, count, _, _ = self.map_entries[map_index]
        return self.indices[start:start + count]

    def data(self, index):
        self._check_index(index, len(self.entries), 'shader')
        offset, size, raw_size, _ = self.entries[index]
        if raw_size > MAX_SHADER_SIZE or size > MAX_SHADER_SIZE:
            raise ValueError('shader size exceeds limit')
        self.f.seek(self.base + offset)
        stored = self._read(size)
        return stored if size == raw_size else lz4(stored, raw_size)

    def record(self, index):
        self._check_index(index, len(self.entries), 'shader')
        offset, size, raw_size, frequency = self.entries[index]
        return dict(index=index, hash=self.hashes[index], frequency=frequency,
                    stage='compute' if frequency == 5 else 'other',
                    offset=self.base + offset, stored_size=size,
                    uncompressed_size=raw_size,
                    codec='none' if size == raw_size else 'lz4')
