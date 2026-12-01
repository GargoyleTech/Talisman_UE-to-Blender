"""Read bounded cached Niagara DI records in the observed stock UE 4.27 layout.

Only the three observed zero masks are supported. The caller authenticates the
capture and checks the returned names, type and object reference. This parser
does not establish the game fork's runtime binding behavior.
"""

import struct

_TYPE_PREFIX = bytes.fromhex("000131584656")
_TYPE_SUFFIX = bytes.fromhex("0100010000000000")


def read_cached_di_record(data, names, offset):
    """Read one six-field record, failing closed on unsupported zero masks."""
    if type(offset) is not int or offset < 0 or offset + 3 > len(data):
        raise ValueError("invalid cached DI record offset")
    if data[offset : offset + 2] != b"\x80\x0d":
        raise ValueError("unsupported cached DI record header")
    mask = data[offset + 2]
    if mask not in (0x10, 0x20, 0x24):
        raise ValueError("unsupported cached DI zero mask")
    pos = offset + 3

    def take(size):
        nonlocal pos
        if pos + size > len(data):
            raise ValueError("truncated cached DI record")
        result = data[pos : pos + size]
        pos += size
        return result

    def fname():
        index, number = struct.unpack("<II", take(8))
        if number or index >= len(names) or not isinstance(names[index], str):
            raise ValueError("invalid cached DI FName")
        return names[index]

    (reference,) = struct.unpack("<i", take(4))
    name = fname()
    user_pointer = 0 if mask & 0x04 else struct.unpack("<i", take(4))[0]
    typ = take(18)
    if typ[:6] != _TYPE_PREFIX or typ[10:] != _TYPE_SUFFIX:
        raise ValueError("unsupported cached DI type descriptor")
    read = None if mask & 0x10 else fname()
    write = None if mask & 0x20 else fname()
    return {
        "reference": reference,
        "name": name,
        "user_pointer_index": user_pointer,
        "type_fingerprint": typ[6:10].hex(),
        "registered_read": read,
        "registered_write": write,
        "inline_payload_offset": pos,
        "zero_mask": mask,
    }
