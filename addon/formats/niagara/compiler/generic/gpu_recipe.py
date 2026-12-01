"""Read and lower known Niagara shader variants for game-specific recipes."""

import hashlib

from .dxbc import disassemble, inspect, parse_ue_sm5_payload
from .dxbc_lanes import lift_region
from .dxbc_program import parse_program
from .lower_float import lower_outputs
from .niagara_shader_map import locate_shared_resource
from ..shader_archive import Archive


def read_verified_compute(export, archive_path, *, export_hash, map_hash, shader_hash):
    raw = export.read_bytes()
    if hashlib.sha256(raw).hexdigest() != export_hash:
        raise ValueError("GPU script differs from the verified cooked export")
    resource = locate_shared_resource(raw)
    if resource["resource_hash"] != map_hash or resource["data_interface_classes"]:
        raise ValueError("Shader map or data-interface layout differs from the verified export")
    with Archive(archive_path) as archive:
        maps = archive.find(map_hash)
        if len(maps) != 1:
            raise ValueError("Expected one matching Niagara map in the shader archive")
        shaders = archive.shaders(maps[0])
        if len(shaders) != 1:
            raise ValueError("Expected one shader in the verified Niagara map")
        shader = archive.data(shaders[0])
        archive_entry = archive.record(shaders[0])
    if hashlib.sha256(shader).hexdigest() != shader_hash:
        raise ValueError("Shader bytes differ from the verified build")
    native, _ = parse_ue_sm5_payload(shader, extra_prefix_u32=True)
    program = parse_program(disassemble(native, hex_literals=True))
    if program["profile"] != "cs_5_1":
        raise ValueError("Expected a shader model 5.1 compute program")
    return program, archive_entry, inspect(native)["container_sha256"]


def lift_outputs(program, start, end, outputs, bindings, *, kind="float"):
    return lower_outputs(lift_region(program, start, end, outputs), bindings, kind=kind)


def attribute(name):
    return {"attribute": name}


def assign(name, value):
    return {"attribute": name, "value": value}
