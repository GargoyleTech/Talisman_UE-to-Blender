"""Disassemble bounded Rebirth SystemSpawnScript and SystemUpdateScript exports.

Structural decoding covers the compact layout and the single-interface
VFXSpawnCancelRate layout, plus inline system curve interfaces. Other exports use validated capture profiles.

Supply a compatible local Oodle DLL and the UE 4.27 Engine/Source tree.
The output describes bytecode and literals for subsequent schedule recovery.
"""


import ctypes


def decompress(data, expected_size, dll):
    if dll is None:
        raise ValueError("Oodle is required to read compressed Niagara bytecode")
    library = ctypes.CDLL(str(dll.resolve()))
    func = library.OodleLZ_Decompress
    func.restype = ctypes.c_int64
    func.argtypes = [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p, ctypes.c_int64,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                     ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_int64, ctypes.c_int]
    source = ctypes.create_string_buffer(data)
    target = ctypes.create_string_buffer(expected_size)
    result = func(source, len(data), target, expected_size, 1, 0, 0, None, 0,
                  None, None, None, 0, 3)
    if result != expected_size:
        raise ValueError(f'Oodle returned {result}, expected {expected_size} bytes')
    return target.raw
