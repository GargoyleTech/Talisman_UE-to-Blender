"""Materialize embedded frame-major VAB data for Niagara program imports."""

import base64
import binascii
import hashlib
import struct

from ....core.blender.import_cache import live_datablock
from .vab_animation import create_buffer, link_buffer


def bind_buffers(resources, emitters, collection, *, created=None, mesh_cache=None):
    if not isinstance(resources, dict):
        raise ValueError("Expected a mapping of embedded VAB buffers")
    if created is None:
        created = {}
    if mesh_cache is None:
        mesh_cache = {}
    for emitter in emitters:
        renderers = emitter.get("renderers") or [emitter.get("renderer", {})]
        for renderer in renderers:
            settings = renderer.get("vab_animation")
            if not settings or settings.get("buffer") not in resources:
                continue
            name = settings["buffer"]
            resource = resources[name]
            if not isinstance(resource, dict):
                raise ValueError(f"Malformed embedded VAB buffer {name}")
            counts = (settings.get("vertex_count"), settings.get("frame_count"))
            if any(type(n) is not int or n < 1 for n in counts):
                raise ValueError(f"Invalid embedded VAB dimensions for {name}")
            size = 16 * counts[0] * counts[1]
            if size > 32 * 1024 * 1024 or counts != (resource.get("vertices"), resource.get("frames")):
                raise ValueError(f"Embedded VAB dimensions differ for {name}")
            if name not in created:
                encoded = resource.get("records")
                if not isinstance(encoded, str) or len(encoded) != 4 * ((size + 2) // 3):
                    raise ValueError(f"Invalid embedded VAB length for {name}")
                scale = tuple(resource["displacement_scale"])
                axes = tuple(resource["quaternion_axis_sign"])
                digest = resource.get("sha256")
                key = (digest, counts, scale, axes)
                mesh = mesh_cache.get(key)
                if live_datablock("meshes", mesh):
                    created[name] = link_buffer(name, mesh, collection)
                else:
                    try:
                        data = base64.b64decode(encoded, validate=True)
                    except (ValueError, binascii.Error) as error:
                        raise ValueError(f"Invalid embedded VAB encoding for {name}") from error
                    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                        raise ValueError(f"Embedded VAB payload differs for {name}")
                    positions = (value[:3] for value in struct.iter_unpack("<8e", data))
                    rotations = (value[4:] for value in struct.iter_unpack("<8e", data))
                    created[name] = create_buffer(name, positions, collection, scale=scale,
                                                  quaternions=rotations, quaternion_axis_sign=axes, hide=False)
                    mesh_cache[key] = created[name].data
            settings["buffer"] = created[name].name
