"""Read the compact GPU constant banks used by inherited Rebirth emitters."""


import hashlib
import math
import re
import struct
from .oodle import decompress


_TYPES = {
    "aa067f8f": ("f", 1), "3541b28b": ("f", 3), "ac5e1105": ("f", 2),
    "0c51a7e2": ("f", 4), "1cd205e2": ("i", 1), "b2b33c41": ("i", 1),
    "5e8a160c": ("i", 1), "5ee8d052": ("i", 1), "58c71c3a": ("i", 1),
    "eca9623f": ("i", 1),  # UpdateMeshOrientation.Rotation Coordinate Space
    "914865c9": ("i", 1),  # FX_R_NM_SubUVAnimation.SubUV Animation Mode
    "64d84f9d": ("i", 1),  # TorusLocation.Randomness Mode
    "9a606b83": ("i", 1),  # SphereLocation.Sphere Distribution enum; adjacent offsets establish one lane
    "c5bfaa73": ("i", 1),  # Vector2D Locked Axes enum; adjacent bank offsets prove one 32-bit lane
}


_CHILD_PREFIX = bytes.fromhex("0004010a0103")


_CHILD_STORE = bytes.fromhex("0801040103")


_PARENT_PREFIX = bytes.fromhex("0102010a0103080105")


def decode_bank(data, metadata, oodle):
    """Read named compact values and prove that every scalar byte is accounted for."""
    if (metadata.get("classPath") != "/Script/Niagara.NiagaraScript"
            or not re.fullmatch(r"GPUComputeScript(?:_\d+)?", metadata.get("name", ""))
            or metadata.get("bytes") != len(data)
            or metadata.get("sha256") != hashlib.sha256(data).hexdigest()):
        raise ValueError("GPU constant bank does not match its capture metadata")
    if data.startswith(_CHILD_PREFIX) and data[10:15] == _CHILD_STORE:
        table, compressed = 19, True
    elif data.startswith(_PARENT_PREFIX):
        table, compressed = 13, False
    else:
        raise ValueError("Unrecognized Rebirth GPU constant bank prefix")
    if len(data) < table + 4:
        raise ValueError("Truncated Rebirth GPU constant bank")
    count, = struct.unpack_from("<I", data, table - 4)
    end = table + count * 30
    if not 0 < count <= 4096 or end + 4 > len(data):
        raise ValueError("Invalid Rebirth GPU constant table size")
    stored_size, = struct.unpack_from("<I", data, end)
    bank_start = end + 4
    bank_end = bank_start + stored_size
    if not stored_size or bank_end + 4 * compressed > len(data):
        raise ValueError("Invalid Rebirth GPU constant bank extent")
    target_size = struct.unpack_from("<I", data, bank_end)[0] if compressed else stored_size
    if target_size > count * 16 or target_size % 4:
        raise ValueError("Invalid Rebirth GPU constant bank size")
    names = metadata["names"]
    rows = {}
    ranges = []
    owner = None
    for offset in range(table, end, 30):
        record = data[offset:offset + 30]
        index, number = struct.unpack_from("<II", record)
        fingerprint = record[14:18].hex()
        if (number or index >= len(names) or record[8:14] != bytes.fromhex("000131584656")
                or record[18:26] not in (bytes.fromhex("0100020000000000"), bytes.fromhex("0100030000000000"))
                or fingerprint not in _TYPES):
            raise ValueError("Unexpected Rebirth GPU constant storage descriptor")
        name = names[index]
        pieces = name.split(".", 2)
        if len(pieces) != 3 or pieces[0] != "Constants" or name in rows:
            raise ValueError("Unexpected Rebirth GPU constant name")
        if owner is None:
            owner = pieces[1]
        if pieces[1] != owner:
            raise ValueError("GPU bank mixes incompatible constant owners")
        start, = struct.unpack_from("<I", record, 26)
        fmt, width = _TYPES[fingerprint]
        stop = start + width * 4
        if start % 4 or stop > target_size:
            raise ValueError(f"Invalid byte range for GPU constant {name}")
        ranges.append((start, stop))
        rows[name] = (pieces[2], fingerprint, start, fmt, width)
    ordered = sorted(ranges)
    if (ordered[0][0] != 0 or ordered[-1][1] != target_size
            or any(a[1] != b[0] for a, b in zip(ordered, ordered[1:]))):
        raise ValueError("GPU constant ranges overlap or leave unaccounted bytes")
    bank = data[bank_start:bank_end]
    if compressed:
        if not bank.startswith(b"\x8c\x06"):
            raise ValueError("Unexpected Oodle GPU constant header")
        bank = decompress(bank, target_size, oodle)
    result = {}
    for name, (suffix, fingerprint, start, fmt, width) in rows.items():
        values = struct.unpack_from(f"<{width}{fmt}", bank, start)
        if fmt == "f" and not all(math.isfinite(v) for v in values):
            raise ValueError(f"Nonfinite GPU constant {name}")
        if fingerprint == "b2b33c41" and values[0] not in (0, -1):
            raise ValueError(f"Invalid Niagara bool {name}")
        result[name] = {"suffix": suffix, "type_fingerprint": fingerprint,
                        "byte_offset": start, "value": values[0] if width == 1 else list(values)}
    return result


def bind_inherited_constants(uniforms, reflection, child, parent):
    """Require the same typed names and apply the child's values by reflected name."""
    def signature(rows):
        return [(row["suffix"], row["type_fingerprint"]) for row in rows.values()]

    if signature(child) != signature(parent):
        raise ValueError("Parent and child GPU execution stores have different typed names")
    values = {}
    for row in child.values():
        suffix = row["suffix"].replace(".", "_").replace("/", "ASC47")
        symbol = "Constants_Emitter_" + re.sub(r"[^A-Za-z0-9_]", "", suffix)
        if symbol in values:
            raise ValueError(f"Ambiguous shader constant {symbol}")
        values[symbol] = row
    bound = set()
    for buffer in reflection["constant_buffers"]:
        name = buffer["name"]
        if name not in ("FNiagaraExternalParameters", "PREV_FNiagaraExternalParameters"):
            continue
        for field in buffer["fields"]:
            key = field["name"].removeprefix("PREV_")
            if not key.startswith("Constants_Emitter_"):
                continue
            if key not in values:
                raise ValueError(f"Missing inherited GPU constant {key}")
            row = values[key]
            kind = field["type"]
            value = row["value"]
            lanes = list(value) if isinstance(value, list) else [value]
            scalar = "float" if _TYPES[row["type_fingerprint"]][0] == "f" else "i32"
            if kind == "float4":
                if scalar != "float" or len(lanes) not in (2, 3, 4):
                    raise ValueError(f"Unexpected inherited GPU parameter {key}")
                lanes += [0.0] * (4 - len(lanes))
            elif kind not in (("float",) if scalar == "float" else ("int", "uint", "bool")) or len(lanes) != 1:
                raise ValueError(f"Unexpected inherited GPU parameter {key}")
            for i, item in enumerate(lanes):
                uniforms[name, field["offset"] + 4*i, scalar] = item
            bound.add(key)
    if not bound:
        raise ValueError("Parent DXIL has no reflected inherited constants")
    return len(bound)
