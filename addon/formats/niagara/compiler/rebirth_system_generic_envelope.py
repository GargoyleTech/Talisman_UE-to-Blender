"""Universal structural decoder for cooked Rebirth FNiagaraVMExecutableData system VMs.

Used as a fallback in rebirth_system_vm.disassemble_structural when a system
combines data interfaces (curves, light, trail, appendix mesh, collision query,
attribute reader, function library, material, fog) not matched by a fixed
envelope profile. Every instruction, register, external call signature, and
constant buffer bound is still verified against UE 4.27's VectorVM opcodes.
"""


import hashlib
import struct
from .discover_rebirth_gpu_curves import discover_named_curves
from .oodle import decompress
from .rebirth_exposed_parameters import _properties
from .system_vm import decode_bytecode, opcode_profile


_CODE_MARKER = bytes.fromhex("d5b3cad7224630900def41b050211e2e")


_TYPE_HEADER = bytes.fromhex("000131584656")


_CURVE_FINGERPRINTS = {
    "557f8780": 1,  # FloatCurve
    "65389bcb": 2,  # Vector2Curve
    "d132c1a7": 3,  # VectorCurve
    "99ab34a6": 4,  # ColorCurve
}


_ENCODING_TAGS = {
    bytes.fromhex("0004010201020703"): ("oodle", False),
    bytes.fromhex("0004010201020702"): ("raw", False),
    bytes.fromhex("00040102010202040303"): ("oodle", False),
    bytes.fromhex("00040102010202040302"): ("raw", False),
    bytes.fromhex("00040102010202020403"): ("oodle", False),
    bytes.fromhex("00040102010202020402"): ("raw", False),
    bytes.fromhex("00040102010205020103"): ("oodle", False),
    bytes.fromhex("00040102010205020102"): ("raw", False),
    bytes.fromhex("000401020102020401020103"): ("oodle", False),
    bytes.fromhex("000401020102020401020102"): ("raw", False),
    bytes.fromhex("0004010602020403"): ("oodle", True),
    bytes.fromhex("0004010602020402"): ("raw", True),
    bytes.fromhex("0004010602040303"): ("oodle", True),
    bytes.fromhex("0004010602040302"): ("raw", True),
    bytes.fromhex("00040106020703"): ("oodle", True),
    bytes.fromhex("00040106020702"): ("raw", True),
    bytes.fromhex("00040102010602040303"): ("oodle", True),
    bytes.fromhex("00040102010602020403"): ("oodle", True),
    bytes.fromhex("0002020602020403"): ("raw", True),
    bytes.fromhex("0002020602040303"): ("raw", True),
    bytes.fromhex("00020206020703"): ("raw", True),
}


def _fname(data, offset, names):
    if offset + 8 > len(data):
        return None
    index, number = struct.unpack_from("<II", data, offset)
    if number > 0xFFFF or index >= len(names) or not isinstance(names[index], str) or not names[index]:
        return None
    return f"{names[index]}_{number - 1}" if number else names[index]


def _scan_store_info(data, marker_pos, names):
    """Extract external parameter byte size and inline curve owners from the store before marker_pos."""
    external_size = 4
    # Look for the standard execution-store header: 00040307 <external:u32> <padded:u32> <count:u32>
    store_tag = bytes.fromhex("00040307")
    pos = data.find(store_tag, 0, marker_pos)
    if pos < 0:
        store_tag = bytes.fromhex("00040305")
        pos = data.find(store_tag, 0, marker_pos)
    curve_owners = {}
    if pos >= 0 and pos + 16 <= marker_pos:
        ext, padded, count = struct.unpack_from("<III", data, pos + 4)
        table_start = pos + 16
        table_end = table_start + count * 30
        if 0 <= ext <= 32768 and ext % 4 == 0 and 1 <= count <= 512 and table_end <= marker_pos:
            external_size = ext
            for row in range(table_start, table_end, 30):
                if data[row + 8 : row + 14] != _TYPE_HEADER:
                    continue
                name = _fname(data, row, names)
                fp = data[row + 14 : row + 18].hex()
                if name and fp in _CURVE_FINGERPRINTS:
                    public = name.removeprefix("__INTERNAL__.")
                    curve_owners[public] = _CURVE_FINGERPRINTS[fp]
    return external_size, curve_owners


def _parse_external_functions(tail, names):
    """Locate and parse the FVMExternalFunctionBindingInfo array inside the VM tail.

    UE 4.27 unversioned header for FVMExternalFunctionBindingInfo (5 properties:
    0=Name, 1=OwnerName, 2=InputParamLocations, 3=NumOutputs, 4=FunctionSpecifiers):
    - 00 0b: no zero mask (all 5 properties serialized)
    - 80 0b <mask>: 1-byte zero mask; bit i=1 means property i is default/omitted.
    """
    if len(tail) < 8:
        return []
    best = None
    for pos in range(0, len(tail) - 4):
        count, = struct.unpack_from("<I", tail, pos)
        if not 1 <= count <= 1024:
            continue
        cursor = pos + 4
        if cursor + 2 > len(tail) or tail[cursor : cursor + 2] not in (b"\x80\x0b", b"\x00\x0b"):
            continue
        funcs = []
        ok = True
        for _ in range(count):
            if cursor + 2 > len(tail):
                ok = False
                break
            tag = tail[cursor : cursor + 2]
            if tag == b"\x00\x0b":
                mask = 0x00
                cursor += 2
            elif tag == b"\x80\x0b":
                if cursor + 3 > len(tail):
                    ok = False
                    break
                mask = tail[cursor + 2]
                if mask & 0xE3:  # Name (bit 0) and OwnerName (bit 1) must be present; bits 5..7 unused
                    ok = False
                    break
                cursor += 3
            else:
                ok = False
                break
            fn_name = _fname(tail, cursor, names)
            owner_name = _fname(tail, cursor + 8, names)
            if not fn_name or not owner_name:
                ok = False
                break
            cursor += 16
            if not (mask & 0x04):  # InputParamLocations
                if cursor + 4 > len(tail):
                    ok = False
                    break
                in_count, = struct.unpack_from("<I", tail, cursor)
                if in_count > 64 or cursor + 4 + in_count > len(tail):
                    ok = False
                    break
                flags = tail[cursor + 4 : cursor + 4 + in_count]
                if any(b not in (0, 1) for b in flags):
                    ok = False
                    break
                cursor += 4 + in_count
            else:
                flags = b""
            if not (mask & 0x08):  # NumOutputs
                if cursor + 4 > len(tail):
                    ok = False
                    break
                num_outputs, = struct.unpack_from("<I", tail, cursor)
                if num_outputs > 64:
                    ok = False
                    break
                cursor += 4
            else:
                num_outputs = 0
            if not (mask & 0x10):  # FunctionSpecifiers: TArray<FVMFunctionSpecifier> (each: 00 05 + 2 FNames = 18B)
                if cursor + 4 > len(tail):
                    ok = False
                    break
                spec_count, = struct.unpack_from("<I", tail, cursor)
                if spec_count > 32 or cursor + 4 + spec_count * 18 > len(tail):
                    ok = False
                    break
                cursor += 4
                for _ in range(spec_count):
                    if tail[cursor : cursor + 2] != b"\x00\x05":
                        ok = False
                        break
                    cursor += 18
                if not ok:
                    break
            funcs.append({
                "name": fn_name,
                "owner": owner_name,
                "input_param_locations": [bool(b) for b in flags],
                "num_outputs": num_outputs,
            })
        if ok and (cursor == len(tail) or tail[cursor] == 0x03):
            if best is None or len(funcs) > len(best):
                best = funcs
    return best if best is not None else []


def disassemble_generic(data, metadata, oodle):
    """Structurally decode any cooked Rebirth system VM via FNiagaraVMExecutableData."""
    script = metadata.get("name", "")
    if script not in ("SystemSpawnScript", "SystemUpdateScript"):
        raise ValueError("generic system VM decoder requires SystemSpawnScript or SystemUpdateScript")
    usage = 11 if script == "SystemSpawnScript" else 12
    names = metadata.get("names", [])
    digest = hashlib.sha256(data).hexdigest()

    marker_pos = data.find(_CODE_MARKER)
    if marker_pos < 0:
        raise ValueError("unrecognized Rebirth system VM envelope (missing VM marker)")
    header_after = _CODE_MARKER + bytes([usage]) + bytes.fromhex("0001000314000000")
    if data[marker_pos : marker_pos + len(header_after)] != header_after:
        raise ValueError("unrecognized Rebirth system VM header after marker")
    tag_start = marker_pos + len(header_after) + 20  # skip 20-byte compile hash

    encoding = None
    extra_prefix = False
    tag_len = 0
    for tag, (enc, has_prefix) in _ENCODING_TAGS.items():
        if data.startswith(tag, tag_start):
            encoding, extra_prefix, tag_len = enc, has_prefix, len(tag)
            break
    if encoding is None:
        try:
            body_header, fields = _properties(data, tag_start, 17)
            # ByteCode, optional UncompressedSize, NumTempRegisters,
            # optional NumUserPtrs, and ScriptLiterals precede the VM tail.
            leading = [field for field in fields if field <= 5]
            if not {0, 3, 5} <= set(leading) or 2 in leading:
                raise ValueError("unsupported leading VM fields")
        except ValueError as exc:
            raise ValueError(f"unrecognized Rebirth system VM encoding tag {data[tag_start:tag_start+12].hex()}") from exc
        encoding = "oodle" if 1 in leading else "raw"
        extra_prefix = 4 in leading
        tag_len = body_header - tag_start

    start = tag_start + tag_len + 4
    if start > len(data):
        raise ValueError("truncated Rebirth system VM bytecode header")
    packed_size, = struct.unpack_from("<I", data, start - 4)
    end = start + packed_size
    trailer_size = (12 if encoding == "oodle" else 8) + (4 if extra_prefix else 0)
    literal_start = end + trailer_size
    if not packed_size or literal_start > len(data):
        raise ValueError("invalid Rebirth system VM body extent")

    if encoding == "oodle":
        if data[start : start + 2] != b"\x8c\x06":
            raise ValueError("unrecognized Rebirth system VM compression header")
        size, registers = struct.unpack_from("<II", data, end)
        literal_size, = struct.unpack_from("<I", data, literal_start - 4)
    else:
        size = packed_size
        registers, = struct.unpack_from("<I", data, end)
        literal_size, = struct.unpack_from("<I", data, literal_start - 4)

    if not 0 < size <= 16 * 1024**2 or registers > 0xFFFF or literal_size % 4:
        raise ValueError("invalid Rebirth system VM register or literal size")
    literal_end = literal_start + literal_size
    if literal_end > len(data):
        raise ValueError("truncated Rebirth system VM literals")

    literals = data[literal_start:literal_end]
    tail = data[literal_end:]
    code = data[start:end]
    if encoding == "oodle":
        code = decompress(code, size, oodle)

    external_size, curve_owners = _scan_store_info(data, marker_pos, names)
    functions = _parse_external_functions(tail, names)
    opcodes, arities = opcode_profile()
    signatures = [
        [
            {"name": "Name", "value": fn["name"]},
            {"name": "OwnerName", "value": fn["owner"]},
            {"name": "InputParamLocations", "value": fn["input_param_locations"]},
            {"name": "NumOutputs", "value": fn["num_outputs"]},
        ]
        for fn in functions
    ]
    instructions = decode_bytecode(code, signatures, registers, opcodes, arities)
    literal_base = 32 + external_size
    for row in instructions:
        operands = [*row.get("sources", ()), row.get("source", {})]
        constants = [operand["constant"] for operand in operands if "constant" in operand]
        if row["op"] == "external_func_call":
            constants.extend(value for value in row["inputs"] if not value & 0x8000)
        if any(offset % 4 or offset + 4 > literal_base + len(literals) for offset in constants):
            raise ValueError("system VM constant operand outside aligned buffer bounds")

    curves = {}
    if curve_owners:
        requested = {owner: (ch, owner) for owner, ch in curve_owners.items()}
        try:
            curves = discover_named_curves(data, metadata, requested)
            for curve in curves.values():
                curve.update(export_index=metadata["index"], source_sha256=digest)
        except ValueError:
            # Recover curves individually so unused/missing curves do not block independent schedules.
            for owner, ch in curve_owners.items():
                try:
                    found = discover_named_curves(data, metadata, {owner: (ch, owner)})
                    for k, v in found.items():
                        v.update(export_index=metadata["index"], source_sha256=digest)
                        curves[k] = v
                except ValueError:
                    continue

    return {
        "script": script,
        "capture_sha256": digest,
        "compressed_offset": start,
        "compressed_size": packed_size,
        "bytecode_sha256": hashlib.sha256(code).hexdigest(),
        "bytecode_size": len(code),
        "registers": registers,
        "literal_bytes_hex": literals.hex(),
        "external_parameter_size": external_size,
        "literal_base": literal_base,
        "external_functions": functions,
        "instructions": instructions,
        "envelope": "rebirth_generic_system_vm",
        "bytecode_encoding": encoding,
        **({"system_curves": curves} if curves else {}),
        "interpretation": "Structurally decoded generic Rebirth system VM.",
    }
