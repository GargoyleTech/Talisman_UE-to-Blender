"""Link a captured Rebirth Niagara compute export to its archived SM6 program."""


import hashlib
import re
from .dxil import inspect


def link_compute(data, metadata, archive):
    digest = hashlib.sha256(data).hexdigest()
    if (metadata.get("classPath") != "/Script/Niagara.NiagaraScript"
            or not re.fullmatch(r"GPUComputeScript(?:_\d+)?", metadata.get("name", ""))
            or metadata.get("sha256") != digest or metadata.get("bytes") != len(data)):
        raise ValueError("Expected a verified Rebirth GPU compute export capture")

    # The observed Rebirth export ends with the shared-shader-code flag and
    # the map hash. Require that hash to resolve uniquely in the supplied archive.
    if len(data) < 24 or data[-24:-20] != b"\x01\x00\x00\x00":
        raise ValueError("Expected the shared shader map at the end of the export")
    resource = data[-20:].hex()
    if not any(data[-20:]):
        raise ValueError("Local GPU script has a zero shared shader resource key")
    maps = archive.find(resource)
    if len(maps) != 1:
        raise ValueError(f"Expected one archive map for {resource}, found {len(maps)}")
    kernels = archive.shaders(maps[0])
    if len(kernels) != 1:
        raise ValueError("Expected a single Rebirth stage in the matched shader map")
    index = kernels[0]
    payload = archive.data(index)
    container = inspect(payload)
    programs = [part for part in container["parts"] if part["fourcc"] == "DXIL"]
    if len(programs) != 1 or programs[0]["shader_kind"] != "compute":
        raise ValueError("The matched shader map did not contain one DXIL compute program")
    start = container["container_offset"]
    native = payload[start:start + container["container_size"]]
    record = archive.record(index)
    # Rebirth uses a different shader frequency enum from the stock archive.
    record.pop("stage", None)
    return native, {
        "asset": metadata["path"], "script": metadata["name"], "outer": metadata["outer"],
        "export_index": metadata["index"], "export_sha256": digest,
        "map_index": maps[0], "shader_map_hash": resource, "archive_record": record,
        "archive_payload_sha256": hashlib.sha256(payload).hexdigest(),
        "container_sha256": hashlib.sha256(native).hexdigest(),
        "container": container,
    }
