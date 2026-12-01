"""Inspect a DXBC container and optionally disassemble its legacy shader bytecode.

Usage:
  python tools/dxbc.py path/to/shader.bin
  python tools/dxbc.py path/to/shader.bin --disassemble path/to/shader.asm

Only the length declared in the container header is passed to D3DDisassemble;
any Unreal optional data after it remains untouched and is reported separately.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import struct
import sys


class DxbcError(ValueError):
    pass


def _u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise DxbcError(f"32-bit value at offset {offset} exceeds input")
    return struct.unpack_from("<I", data, offset)[0]


def inspect(data: bytes) -> dict:
    if len(data) < 32 or data[:4] != b"DXBC":
        raise DxbcError("input is not a complete DXBC header")
    declared = _u32(data, 24)
    count = _u32(data, 28)
    if declared < 32 or declared > len(data):
        raise DxbcError(f"invalid declared container length {declared} for {len(data)} input bytes")
    if count > (declared - 32) // 4:
        raise DxbcError("chunk offset table exceeds declared container length")
    table_end = 32 + count * 4
    chunks = []
    ranges = []
    for index in range(count):
        offset = _u32(data, 32 + index * 4)
        if offset < table_end or offset + 8 > declared:
            raise DxbcError(f"chunk {index} header is outside the container payload")
        size = _u32(data, offset + 4)
        end = offset + 8 + size
        if end > declared:
            raise DxbcError(f"chunk {index} exceeds declared container length")
        if any(offset < old_end and old_start < end for old_start, old_end in ranges):
            raise DxbcError(f"chunk {index} overlaps another chunk")
        ranges.append((offset, end))
        tag = data[offset:offset + 4].decode("ascii", errors="backslashreplace")
        payload = data[offset + 8:end]
        item = {"index": index, "fourcc": tag, "offset": offset,
                "size": size, "sha256": hashlib.sha256(payload).hexdigest()}
        if tag in ("SHDR", "SHEX") and size >= 4:
            token = _u32(payload, 0)
            item["shader_model"] = f"{(token >> 4) & 15}.{token & 15}"
            item["program_type_id"] = token >> 16
        chunks.append(item)
    return {"input_size": len(data), "input_sha256": hashlib.sha256(data).hexdigest(),
            "container_size": declared,
            "container_sha256": hashlib.sha256(data[:declared]).hexdigest(),
            "trailing_size": len(data) - declared,
            "trailing_sha256": hashlib.sha256(data[declared:]).hexdigest() if len(data) > declared else None,
            "header_version": _u32(data, 20), "chunks": chunks}


def parse_ue_sm5_payload(data: bytes, extra_prefix_u32: bool = False) -> tuple[bytes, dict]:
    """Read the observed UE SM5 resource-table prefix and optional-data suffix."""
    if len(data) < 28:
        raise DxbcError("UE SM5 payload is too short")
    bits = _u32(data, 0)
    cursor = 4
    counts = []
    for index in range(5):
        count = _u32(data, cursor)
        cursor += 4
        if count > (len(data) - cursor) // 4:
            raise DxbcError(f"UE resource table array {index} exceeds payload")
        cursor += count * 4
        counts.append(count)
    extra = None
    if extra_prefix_u32:
        # Shipping SM5 serializes a further uint32 array after the five
        # D3D11 resource-table arrays. Earlier shaders had an empty array,
        # whose length word was previously mistaken for a scalar field.
        extra = _u32(data, cursor)
        cursor += 4
        if extra > (len(data) - cursor) // 4:
            raise DxbcError("UE extra resource table array exceeds payload")
        cursor += extra * 4
    optional_size = _u32(data, len(data) - 4)
    if optional_size < 4 or optional_size > len(data) - cursor:
        raise DxbcError("invalid UE optional-data length")
    optional_start = len(data) - optional_size
    if cursor + 32 > optional_start:
        raise DxbcError("UE payload has no complete DXBC container")
    container_size = _u32(data, cursor + 24)
    if cursor + container_size != optional_start:
        raise DxbcError("DXBC declared length does not meet UE optional-data boundary")
    native = data[cursor:optional_start]
    inspect(native)
    records = []
    pos = optional_start
    while pos < len(data) - 4:
        if pos + 5 > len(data) - 4:
            raise DxbcError("truncated UE optional-data record")
        key = data[pos:pos + 1].decode("ascii", errors="backslashreplace")
        size = _u32(data, pos + 1)
        pos += 5
        if size > len(data) - 4 - pos:
            raise DxbcError("UE optional-data record exceeds suffix")
        records.append({"key": key, "size": size,
                        "sha256": hashlib.sha256(data[pos:pos + size]).hexdigest()})
        pos += size
    return native, {"resource_table_bits": bits, "resource_table_array_counts": counts,
                    "extra_prefix_u32": extra, "container_offset": cursor, "optional_offset": optional_start,
                    "optional_size": optional_size, "optional_records": records}


def disassemble(container: bytes, *, hex_literals: bool = False) -> str:
    if os.name != "nt":
        raise DxbcError("D3DDisassemble requires Windows and d3dcompiler_47.dll")
    try:
        dll = ctypes.WinDLL("d3dcompiler_47.dll")
    except OSError as exc:
        raise DxbcError(f"cannot load d3dcompiler_47.dll: {exc}") from exc
    fn = dll.D3DDisassemble
    fn.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_char_p,
                   ctypes.POINTER(ctypes.c_void_p)]
    fn.restype = ctypes.c_long
    source = ctypes.create_string_buffer(container)
    blob = ctypes.c_void_p()
    hr = fn(source, len(container), 0x80 if hex_literals else 0, None, ctypes.byref(blob))
    if hr < 0 or not blob.value:
        raise DxbcError(f"D3DDisassemble failed (HRESULT 0x{hr & 0xffffffff:08X})")
    try:
        # ID3DBlob: IUnknown methods followed by GetBufferPointer and GetBufferSize.
        vtable = ctypes.cast(blob, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        get_pointer = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vtable[3])
        get_size = ctypes.WINFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(vtable[4])
        raw = ctypes.string_at(get_pointer(blob), get_size(blob))
        return raw.rstrip(b"\0").decode("utf-8", errors="replace")
    finally:
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
        release(blob)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", type=Path, help="raw DXBC container, optionally followed by UE data")
    parser.add_argument("--ue-sm5-payload", action="store_true", help="parse an observed UE SM5 shader resource-table prefix and optional suffix")
    parser.add_argument("--ue-extra-prefix-u32", action="store_true", help="include one unclassified u32 after the five UE resource arrays; requires --ue-sm5-payload")
    parser.add_argument("--hex-literals", action="store_true", help="print immediate literals as exact hexadecimal words (requires --disassemble)")
    parser.add_argument("--disassemble", type=Path, metavar="OUTPUT.asm", help="write D3DDisassemble text for SHDR/SHEX")
    args = parser.parse_args()
    try:
        if args.hex_literals and not args.disassemble:
            raise DxbcError("--hex-literals requires --disassemble")
        data = args.input.read_bytes()
        if args.ue_extra_prefix_u32 and not args.ue_sm5_payload:
            raise DxbcError("--ue-extra-prefix-u32 requires --ue-sm5-payload")
        native, ue = parse_ue_sm5_payload(data, args.ue_extra_prefix_u32) if args.ue_sm5_payload else (data, None)
        result = inspect(native)
        if ue is not None:
            result["ue_sm5_payload"] = ue
            result["source_size"] = len(data)
            result["source_sha256"] = hashlib.sha256(data).hexdigest()
        result["source"] = str(args.input.resolve())
        if args.disassemble:
            if not any(c["fourcc"] in ("SHDR", "SHEX") for c in result["chunks"]):
                raise DxbcError("no SHDR/SHEX chunk; DXIL-only disassembly is not supported")
            if args.input.resolve() == args.disassemble.resolve():
                raise DxbcError("assembly output must differ from input")
            assembly = disassemble(native[:result["container_size"]], hex_literals=args.hex_literals)
            args.disassemble.write_text(assembly, encoding="utf-8")
            result["disassembly"] = str(args.disassemble.resolve())
            result["disassembly_hex_literals"] = args.hex_literals
        print(json.dumps(result, indent=2))
        return 0
    except (DxbcError, OSError) as exc:
        print(f"dxbc: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
