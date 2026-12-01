"""Resolve Rebirth mesh renderer materials and cooked vertex animation buffers."""

import base64
import hashlib
import math
import struct

from .rebirth_exposed_parameters import _count, _properties, _skip
from .rebirth_renderer_geometry import mesh_geometry


_MESH_RENDERER = "/Script/Niagara.NiagaraMeshRendererProperties"
_SHADER_BUFFER = "/Script/Engine.ShaderResourceBuffer"
_BUFFER_PREFIX = bytes.fromhex("00 01 00 00 00 00 01 00 00 00 04 00 00 00")
_MAX_BUFFER_BYTES = 32 * 1024 * 1024
_TYPE_DEFINITION_PREFIX = bytes.fromhex("00 01 31 58 46 56")

# Property indices in Rebirth's unversioned NiagaraMeshRendererProperties schema.
_OVERRIDE_MATERIALS = 11
_SUBIMAGE_SIZE = 12
_SUBIMAGE_INDEX_BINDING = 25
_MATERIAL_PARAMETER_BINDINGS = 32
_VERTEX_ANIMATION_KIND = 66
_SOFT_BODY = 2


def _read(data, pos, fmt):
    end = _skip(data, pos, struct.calcsize(fmt))
    return end, struct.unpack_from(fmt, data, pos)


def _name(data, pos, names):
    pos, (index, number) = _read(data, pos, "<II")
    if index >= len(names):
        raise ValueError("Invalid renderer name index")
    name = names[index]
    return pos, f"{name}_{number - 1}" if number else name


def _variable(data, pos, names, *, with_data=False):
    pos, name = _name(data, pos, names)
    end = _skip(data, pos, 18)
    if not data.startswith(_TYPE_DEFINITION_PREFIX, pos):
        raise ValueError("Unsupported Niagara renderer variable type definition")
    if with_data:
        end, size = _count(data, end, 65536)
        end = _skip(data, end, size)
    return end, name


def _reference(index, imports):
    if not index:
        return None
    path = imports.get(index)
    if index > 0 or not path or not path.startswith("/Game/"):
        raise ValueError("Unresolved Niagara renderer asset reference")
    return path


def _mesh_material_overrides(data, pos, names, imports):
    pos, count = _count(data, pos, 256)
    materials = {}
    for slot in range(count):
        pos, fields = _properties(data, pos, 2)
        if 0 in fields:
            pos, (index,) = _read(data, pos, "<i")
            if path := _reference(index, imports):
                materials[str(slot)] = path
        if 1 in fields:
            # NiagaraUserParameterBinding optionally contains one NiagaraVariable.
            pos, parameter_fields = _properties(data, pos, 1)
            if parameter_fields:
                pos, _ = _variable(data, pos, names, with_data=True)
    return pos, materials


def _mesh_renderer_prefix(data, metadata, names, imports):
    geometry = mesh_geometry(data, metadata)
    _, fields = _properties(data, 0, 76)
    pos = geometry["mesh_end"]
    materials_enabled = False
    materials, dimensions = {}, None
    for field in fields:
        if field == 0:
            continue
        if field < _OVERRIDE_MATERIALS:
            pos, (value,) = _read(data, pos, "<B")
            if field == 3:
                materials_enabled = value == 1
        elif field == _OVERRIDE_MATERIALS:
            pos, materials = _mesh_material_overrides(data, pos, names, imports)
        elif field == _SUBIMAGE_SIZE:
            pos, dimensions = _read(data, pos, "<2f")
        else:
            break
    return pos, fields, materials if materials_enabled else {}, dimensions


def _attribute_binding(data, pos, names):
    pos, fields = _properties(data, pos, 6)
    variables = {}
    for field in fields:
        if field < 3:
            pos, variables[field] = _variable(data, pos, names, with_data=field in {0, 2})
        else:
            pos, (variables[field],) = _read(data, pos, "<B")
    return pos, variables


def _material_parameters(data, pos, names, imports):
    pos, count = _count(data, pos, 256)
    textures, buffers, constants = {}, {}, {}
    for _ in range(count):
        pos, fields = _properties(data, pos, 10)
        if 0 not in fields:
            raise ValueError("Missing cooked material parameter name")
        pos, name = _name(data, pos, names)
        for variable_field in (1, 2):
            if variable_field in fields:
                pos, _ = _variable(data, pos, names)
        constant = None
        if 3 in fields:
            pos, constant = _read(data, pos, '<4f')
        path = None
        if 4 in fields:
            pos, (index,) = _read(data, pos, "<i")
            path = _reference(index, imports)
        flags = {}
        for field in fields:
            if field >= 5:
                pos, (value,) = _read(data, pos, "<B")
                if value not in {0, 1}:
                    raise ValueError("Invalid cooked material parameter flag")
                flags[field] = bool(value)
        if path and flags.get(7) and not flags.get(8):
            textures[name] = path
        if path and flags.get(8) and flags.get(5) and not flags.get(6):
            buffers[name] = path
        if constant is not None and not any(flags.get(field) for field in (7, 8)) and all(map(math.isfinite, constant)):
            constants[name] = constant
    return pos, textures, buffers, constants


def _mesh_renderer_parameters(data, pos, fields, names, imports):
    subimage = None
    for field in fields:
        if field <= _SUBIMAGE_SIZE:
            continue
        if field < 20:
            pos = _skip(data, pos, (1, 1, 12, 1, 4, 4, 4)[field - 13])
        elif field < _MATERIAL_PARAMETER_BINDINGS:
            pos, variables = _attribute_binding(data, pos, names)
            if (_SUBIMAGE_INDEX_BINDING == field
                    and variables.get(4) == 1 and variables.get(3, 0) in {0, 1}):
                subimage = next(
                    (variables[key] for key in (2, 1, 0) if variables.get(key) not in {None, "None"}),
                    "SubImageIndex",
                )
        elif field == _MATERIAL_PARAMETER_BINDINGS:
            pos, textures, buffers, constants = _material_parameters(data, pos, names, imports)
            return pos, subimage, textures, buffers, constants
        else:
            break
    return pos, subimage, {}, {}, {}


def _atlas_size(dimensions):
    if dimensions and all(math.isfinite(value) and 1 <= value <= 16384 and value.is_integer() for value in dimensions):
        return tuple(map(int, dimensions))
    return ()


def mesh_renderer_material_bindings(data, metadata):
    names = metadata['names']
    imports = {row['packageIndex']: row.get('path') for row in metadata['imports'] if not row.get('error')}
    pos, fields, _, dimensions = _mesh_renderer_prefix(data, metadata, names, imports)
    _, _, textures, buffers, constants = _mesh_renderer_parameters(data, pos, fields, names, imports)
    return {'textures': textures, 'constants': constants,
            'atlas_size': () if buffers.get('DeformContext0') else _atlas_size(dimensions)}


def _vertex_animation_kind(data, pos, fields, names):
    fixed_sizes = {39: 4, 40: 12, 41: 1, 43: 4, 44: 4, 48: 16}
    narrow_enums = {59, 61, 65}
    for field in fields:
        if field <= _MATERIAL_PARAMETER_BINDINGS:
            continue
        if field == _VERTEX_ANIMATION_KIND:
            return _read(data, pos, "<B")[1][0]
        if field in {33, 34, 35, 36, 37, 38, 45}:
            pos, _ = _attribute_binding(data, pos, names)
        elif field in fixed_sizes:
            pos = _skip(data, pos, fixed_sizes[field])
        elif field in {46, 47} or 49 <= field <= 64 or field in narrow_enums:
            pos = _skip(data, pos, 1)
        else:
            raise ValueError("Unsupported cooked property before the vertex animation kind")
    return None


def _vertex_buffer(captures, object_path, vertices, frames, scale):
    name = object_path.rsplit(".", 1)[-1]
    matches = [(data, metadata) for data, metadata in captures.values()
               if metadata.get("classPath") == _SHADER_BUFFER and metadata.get("name") == name]
    if len(matches) != 1:
        raise ValueError("Unresolved cooked vertex animation buffer export")
    data, metadata = matches[0]
    extent, (size,) = _read(data, len(_BUFFER_PREFIX), "<I")
    if (metadata.get("bytes") != len(data)
            or metadata.get("sha256") != hashlib.sha256(data).hexdigest()
            or not data.startswith(_BUFFER_PREFIX) or extent + size != len(data)
            or size != 16 * vertices * frames or size > _MAX_BUFFER_BYTES):
        raise ValueError("Cooked vertex animation buffer and renderer dimensions disagree")
    payload = data[extent:]
    if any(not all(map(math.isfinite, record)) for record in struct.iter_unpack("<8e", payload)):
        raise ValueError("Nonfinite cooked vertex animation record")
    return {
        "vertices": vertices,
        "frames": frames,
        "records": base64.b64encode(payload).decode("ascii"),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "displacement_scale": [scale, -scale, scale],
        "quaternion_axis_sign": [-1, 1, -1],
    }


def bind_mesh_renderer_resources(emitter, renderer_captures, capture_exports, mesh_resources, buffers, *,
                                 scale_factor=0.01):
    """Attach decoded materials, image references and verified soft vertex animation."""
    renderers = emitter.get("renderers") or [emitter.get("renderer", {})]
    if len(renderers) != len(renderer_captures):
        return ("Cooked renderer exports do not match the translated renderers",)
    warnings = []
    for renderer, (data, metadata) in zip(renderers, renderer_captures, strict=True):
        if renderer.get("kind") != "mesh" or metadata.get("classPath") != _MESH_RENDERER:
            continue
        try:
            names = metadata["names"]
            imports = {row["packageIndex"]: row.get("path") for row in metadata["imports"] if not row.get("error")}
            pos, fields, materials, dimensions = _mesh_renderer_prefix(data, metadata, names, imports)
            if materials:
                renderer["material_overrides"] = materials
            pos, subimage, textures, buffer_paths, constants = _mesh_renderer_parameters(data, pos, fields, names, imports)
            if textures:
                mesh_resources[renderer["object"]]["textures"] = textures
            atlas_size = () if buffer_paths.get('DeformContext0') else _atlas_size(dimensions)
            particle_name = 'Niagara.' + (subimage or 'SubImageIndex').removeprefix('Particles.')
            atlas_attr = next((name for name, kind in emitter['attributes'].items()
                               if kind == 'FLOAT' and name.casefold() == particle_name.casefold()), '') if atlas_size else ''
            if constants or atlas_size:
                renderer['particle_material'] = {'constants': constants, 'atlas_size': atlas_size, 'atlas_attribute': atlas_attr}
            buffer_path = buffer_paths.get("DeformContext0")
            if not buffer_path or _vertex_animation_kind(data, pos, fields, names) != _SOFT_BODY:
                continue
            particle_name = "Niagara." + (subimage or "").removeprefix("Particles.")
            if not dimensions or emitter["attributes"].get(particle_name) != "FLOAT":
                raise ValueError("Missing cooked vertex animation dimensions or particle frame binding")
            if not all(math.isfinite(value) and value >= 1 and value.is_integer() for value in dimensions):
                raise ValueError("Invalid cooked vertex animation dimensions")
            vertices, frames = map(int, dimensions)
            if buffer_path not in buffers:
                buffers[buffer_path] = _vertex_buffer(capture_exports(buffer_path), buffer_path, vertices, frames,
                                                      scale_factor)
            resource = buffers[buffer_path]
            if (vertices, frames) != (resource["vertices"], resource["frames"]):
                raise ValueError("Cooked renderers disagree about shared vertex animation dimensions")
            renderer["vab_animation"] = {
                "buffer": buffer_path,
                "vertex_count": vertices,
                "frame_count": frames,
                "subimage_attribute": particle_name,
                "rotate_normals": True,
                "rotate_tangents": True,
            }
        except (ValueError, KeyError, OSError, RuntimeError) as exc:
            warnings.append(f"{metadata.get('name', 'Mesh renderer')}: {exc}")
    return tuple(warnings)
