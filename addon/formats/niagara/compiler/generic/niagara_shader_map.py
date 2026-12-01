"""Read a cooked Niagara GPU script's UE4 shared shader-map resource.

Offset search is confined to a captured script export. A candidate must
serialize through the complete shader-map resource and end at the export bound.
The resulting resource hash can be checked against the platform code archive.
"""

import argparse
import hashlib
import json
import struct
from pathlib import Path


class ShaderMapError(ValueError):
    pass


class Reader:
    def __init__(self, data, offset):
        self.data = data
        self.offset = offset

    def take(self, size):
        end = self.offset + size
        if size < 0 or end > len(self.data):
            raise ShaderMapError("Read outside script export")
        field = self.data[self.offset:end]
        self.offset = end
        return field

    def count(self, maximum, field, minimum=0):
        value = struct.unpack("<I", self.take(4))[0]
        if not minimum <= value <= maximum:
            raise ShaderMapError(f"Unexpected {field} count {value}")
        return value

    def expect_one(self, field):
        self.count(1, field, minimum=1)

    def data_interface(self):
        length = struct.unpack("<i", self.take(4))[0]
        if not 1 <= abs(length) <= 1024:
            raise ShaderMapError("Invalid data interface class string length")
        wide = length < 0
        text = self.take(abs(length) * (2 if wide else 1)).decode("utf-16-le" if wide else "ascii")
        if not text.endswith("\0") or "\0" in text[:-1] or not text.startswith("Class /Script/"):
            raise ShaderMapError("Invalid data interface class string")
        return text[:-1]


def _parse_one_resource(cur, start):
    cur.expect_one("cooked")
    permutations = cur.count(1024, "shader permutation", minimum=1)
    stages = [struct.unpack("<II", cur.take(8)) for _ in range(cur.count(1024, "stage map"))]
    cur.expect_one("valid shader map")
    frozen_size = cur.count(16 * 1024 * 1024, "frozen shader map byte", minimum=128)
    frozen_offset = cur.offset
    frozen = cur.take(frozen_size)

    patch_counts = [cur.count(1024, "memory image patch group") for _ in range(3)]
    for group, count in enumerate(patch_counts):
        for _ in range(count):
            cur.take(8)  # Vtable type hash or serialized FName
            for _ in range(cur.count(65536, "memory image patch")):
                if group == 0:
                    cur.take(4)  # Vtable offset
                cur.count(frozen_size - 1, "memory image destination offset")

    shader_type_count = cur.count(256, "shader type", minimum=1)
    vertex_factory_count = cur.count(256, "vertex factory")
    shader_types = [cur.take(8).hex() for _ in range(shader_type_count)]
    vertex_factories = [cur.take(8).hex() for _ in range(vertex_factory_count)]
    interfaces = [cur.data_interface() for _ in range(cur.count(256, "data interface"))]
    dependencies = [{"type_hash_le": cur.take(8).hex(),
                     "layout_bytes": cur.count(16 * 1024 * 1024, "type layout byte"),
                     "layout_hash": cur.take(20).hex()}
                    for _ in range(cur.count(256, "type layout dependency", minimum=1))]

    shared = cur.count(1, "shared shader code")
    inline_entries = []
    if shared == 1:
        hash_offset = cur.offset
        resource_hash = cur.take(20).hex()
        mode = "shared"
    else:
        # Stock UE 4.26-4.27 FShaderMapResourceCode::Serialize:
        #   FSHAHash ResourceHash (20B)
        #   TArray<FSHAHash> ShaderHashes
        #   TArray<FShaderEntry> ShaderEntries { TArray<uint8> Code; int32 UncompressedSize; uint8 Frequency; }
        hash_offset = cur.offset
        resource_hash = cur.take(20).hex()
        hash_count = cur.count(1024, "inline shader hash", minimum=1)
        shader_hashes = [cur.take(20).hex() for _ in range(hash_count)]
        entry_count = cur.count(1024, "inline shader entry", minimum=1)
        for idx in range(entry_count):
            code_size = cur.count(64 * 1024 * 1024, "inline shader code byte", minimum=1)
            code_offset = cur.offset
            cur.take(code_size)
            uncompressed_size = cur.count(64 * 1024 * 1024, "inline shader uncompressed byte", minimum=1)
            frequency = cur.take(1)[0]
            inline_entries.append({
                "hash": shader_hashes[idx] if idx < len(shader_hashes) else None,
                "code_offset": code_offset,
                "code_size": code_size,
                "uncompressed_size": uncompressed_size,
                "frequency": frequency,
            })
        mode = "inline"

    return {
        "export_sha256": hashlib.sha256(cur.data).hexdigest(),
        "resource_offset": start,
        "mode": mode,
        "resource_hash": resource_hash,
        "resource_hash_offset": hash_offset,
        "permutation_count": permutations,
        "stage_entries": stages,
        "frozen_offset": frozen_offset,
        "frozen_bytes": frozen_size,
        "frozen_sha256": hashlib.sha256(frozen).hexdigest(),
        "patch_counts": patch_counts,
        "shader_types_le": shader_types,
        "vertex_factories_le": vertex_factories,
        "data_interface_classes": interfaces,
        "dependencies": dependencies,
        **({"inline_entries": inline_entries} if inline_entries else {}),
    }


def parse_shader_resources(data, start):
    """Walk one or more UE4 cooked Niagara platform shader-map resources (shared or inline)."""
    cur = Reader(data, start)
    platform_count = cur.count(16, "platform resource", minimum=1)
    resources = []
    for _ in range(platform_count):
        res_start = cur.offset
        resources.append(_parse_one_resource(cur, res_start))
    if cur.offset != len(data):
        raise ShaderMapError("Shader map does not end at the captured export boundary")
    return resources


def parse_shared_resource(data, start):
    """Walk the one-resource Windows layout verified on Hogwarts sample exports."""
    cur = Reader(data, start)
    cur.expect_one("platform resource")
    res = _parse_one_resource(cur, start)
    if res["mode"] != "shared":
        raise ShaderMapError("Unexpected shared shader code count 0")
    if cur.offset != len(data):
        raise ShaderMapError("Shader map does not end at the captured export boundary")
    res.pop("mode", None)
    return res


def locate_shader_resources(data, property_end=None):
    """Locate one or more cooked platform shader-map resources (shared archive or inline code)."""
    if property_end is not None:
        guid_presence = Reader(data, property_end).count(1, "UObject GUID presence")
        return parse_shader_resources(data, property_end + 4 + 16 * guid_presence)

    matches = []
    for count in (1, 2, 3, 4):
        prefix = struct.pack("<II", count, 1)
        start = data.find(prefix)
        while start >= 0:
            try:
                matches.append(parse_shader_resources(data, start))
            except (ShaderMapError, UnicodeError):
                pass
            start = data.find(prefix, start + 1)
    if len(matches) != 1:
        raise ShaderMapError(f"Expected one complete shader resource table, found {len(matches)}")
    return matches[0]


def locate_shared_resource(data, property_end=None):
    # The property decoder can provide the boundary before the UObject GUID
    # field. Without it, accept only a unique complete parse of a bounded export.
    if property_end is not None:
        guid_presence = Reader(data, property_end).count(1, "UObject GUID presence")
        return parse_shared_resource(data, property_end + 4 + 16 * guid_presence)

    matches = []
    prefix = struct.pack("<II", 1, 1)
    start = data.find(prefix)
    while start >= 0:
        try:
            matches.append(parse_shared_resource(data, start))
        except (ShaderMapError, UnicodeError):
            pass
        start = data.find(prefix, start + 1)
    if len(matches) != 1:
        raise ShaderMapError(f"Expected one complete shared shader resource, found {len(matches)}")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--property-end", type=int)
    args = parser.parse_args()
    try:
        result = locate_shared_resource(args.export.read_bytes(), args.property_end)
    except (OSError, ShaderMapError, UnicodeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
