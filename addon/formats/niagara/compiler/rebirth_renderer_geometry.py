"""Decode explicitly serialized Rebirth renderer geometry fields.

Property indices come from the installed Rebirth USMAP. Only the fixed-size
prefix is traversed; absent properties are unknown, not UE runtime defaults.
Enum names use the stock UE 4.27 ordering; Rebirth runtime ordering is not verified.
"""


import hashlib
import math
import re
import struct
from .rebirth_exposed_parameters import _count, _properties, _skip


def _property_header(data):
    offset = index = 0
    indices = []
    for _ in range(128):
        if offset + 2 > len(data):
            raise ValueError('truncated renderer property header')
        fragment, = struct.unpack_from('<H', data, offset)
        offset += 2
        if fragment & 0x80:
            raise ValueError('renderer zero masks are not supported')
        index += fragment & 0x7f
        count = fragment >> 9
        indices.extend(range(index, index + count))
        index += count
        if fragment & 0x100:
            return offset, indices
    raise ValueError('renderer property header is too long')


def mesh_geometry(data, metadata):
    """Decode the first Meshes property from the installed Rebirth USMAP schema."""
    if (metadata.get('classPath') != '/Script/Niagara.NiagaraMeshRendererProperties'
            or metadata.get('bytes') != len(data)
            or metadata.get('sha256') != hashlib.sha256(data).hexdigest()):
        raise ValueError('invalid cooked mesh renderer capture')
    top_zeros = set()
    offset, properties = _properties(data, 0, 76, zero_fields=top_zeros)
    if not properties or properties[0] != 0:
        raise ValueError('mesh renderer has no serialized Meshes array')
    offset, count = _count(data, offset, 256)
    if not count:
        raise ValueError('mesh renderer has no mesh slots')

    records = []
    for _ in range(count):
        zeros = set()
        offset, fields = _properties(data, offset, 5, zero_fields=zeros)
        if 0 not in fields:
            raise ValueError('mesh slot has no serialized mesh reference')
        decoded = {}
        for field in fields:
            fmt = ('<i', '<3f', '<3f', '<3f', '<B')[field]
            end = _skip(data, offset, struct.calcsize(fmt))
            decoded[field] = struct.unpack_from(fmt, data, offset)
            offset = end
        ref, = decoded[0]
        references = [row.get('path') for row in metadata.get('imports', ())
                      if row.get('packageIndex') == ref and not row.get('error')]
        if ref >= 0 or len(references) != 1 or not (references[0] or '').startswith('/Game/'):
            raise ValueError('unresolved mesh slot import')
        mesh = references[0]
        package, separator, name = mesh.removeprefix('/Game/').rpartition('.')
        if not separator or name != package.rsplit('/', 1)[-1]:
            raise ValueError('mesh slot must reference a top-level game asset')
        vectors = [list(decoded.get(field, defaults if field not in zeros else (0.0, 0.0, 0.0)))
                   for field, defaults in ((1, (1.0, 1.0, 1.0)), (2, (0.0, 0.0, 0.0)), (3, (0.0, 0.0, 0.0)))]
        if not all(math.isfinite(value) for vector in vectors for value in vector):
            raise ValueError('non-finite mesh slot transform')
        pivot_space, = decoded.get(4, (0,))
        if pivot_space >= 4:
            raise ValueError('unknown mesh pivot space')
        records.append({'mesh': mesh, 'asset': 'End/Content/' + package + '.uasset',
                        'mesh_scale': vectors[0], 'mesh_rotation_raw_degrees': vectors[1],
                        'pivot_offset': vectors[2], 'pivot_offset_space': ('Mesh', 'Simulation', 'World', 'Local')[pivot_space],
                        'serialized_fields': sorted(set(fields) | zeros)})
    mesh_end = offset
    settings = {}
    prefix_settings = {1: 'SourceMode', 8: 'bEnableFrustumCulling',
                       9: 'bEnableCameraDistanceCulling', 10: 'bEnableMeshFlipbook'}
    for field in sorted(set(properties) | top_zeros):
        if field == 0:
            continue
        if field > 10:
            break
        value = 0
        if field not in top_zeros:
            end = _skip(data, offset, 1)
            value = data[offset]
            offset = end
        if field in prefix_settings:
            settings[prefix_settings[field]] = value
    return {'meshes': records, 'mesh_end': mesh_end, 'settings': settings,
            'serialized_property_indices': sorted(set(properties) | top_zeros)}


def _mesh_material_parameters(data, metadata, available_lanes):
    """Match duplicated, cooked Mesh VF binding names to translated lanes."""
    candidates = {}
    for index, name in enumerate(metadata.get('names', ())):
        match = re.fullmatch(r'FX_Gen_Mesh_\d+_SetParticleMaterialParameter\.IndependentParameter([0-5])',
                             name or '', flags=re.IGNORECASE)
        if not match:
            continue
        base = name.casefold()
        axes = 'xyz' if match[1] == '0' else 'xyzw'
        if not all(base + '.' + axis in available_lanes for axis in axes):
            continue
        packed_name = struct.pack('<II', index, 0)
        offsets = {found.start() for found in re.finditer(re.escape(packed_name), data)}
        if any(pos + 56 in offsets for pos in offsets):
            candidates.setdefault(match[1], []).append(base)
    return {slot: names[0] for slot, names in candidates.items() if len(names) == 1}


def mesh_preview_binding(capture, object_name, *, available_lanes=None, mesh_bounds_max=None):
    """Use a single mesh slot with conventional particle transform bindings."""
    geometry = mesh_geometry(*capture)
    if len(geometry['meshes']) != 1:
        raise ValueError('mesh preview requires one mesh slot')
    if any(geometry['settings'].values()):
        raise ValueError('mesh preview requires particle source, no culling and no flipbook')
    mesh, = geometry['meshes']
    pivot_offset = mesh['pivot_offset']
    has_pivot = any(abs(value) > 1e-4 for value in pivot_offset)
    if has_pivot and mesh['pivot_offset_space'] != 'Mesh':
        raise ValueError('mesh slot pivot outside Mesh space is unsupported')
    binding = {'kind': 'mesh', 'object': object_name, 'mesh_scale': mesh['mesh_scale']}
    if available_lanes:
        params = _mesh_material_parameters(*capture, available_lanes)
        if params:
            binding['material_parameters'] = params
    if available_lanes is None or 'position.x' in available_lanes:
        binding['position'] = 'position'
    else:
        binding['default_position'] = [0.0, 0.0, 0.0]
    if available_lanes is None or 'scale.x' in available_lanes:
        binding['scale'] = 'scale'
    if available_lanes is None or 'meshorientation.x' in available_lanes:
        binding['rotation'] = 'meshorientation'
    if available_lanes is not None and 'cameraoffset' in available_lanes:
        binding['camera_offset'] = 'cameraoffset'
    if any(abs(value) > 1e-6 for value in mesh['mesh_rotation_raw_degrees']):
        binding['mesh_rotation'] = mesh['mesh_rotation_raw_degrees']
    if has_pivot:
        bounds_max = mesh_bounds_max(mesh['asset'], mesh['mesh']) if callable(mesh_bounds_max) else mesh_bounds_max
        if bounds_max is None or len(bounds_max) != 3:
            raise ValueError(f"mesh slot pivot requires bounds for {mesh['asset']}")
        # Rebirth's FNiagaraRendererMeshes::Initialize multiplies nonzero PivotOffset
        # by UStaticMesh::GetBoundingBox() max (Origin + BoxExtent, in UE cm) before
        # supplying NiagaraMeshVF.PivotOffset. Convert UE cm -> Blender meters.
        binding['mesh_pivot'] = [
            float(value) * float(bound) * factor
            for value, bound, factor in zip(pivot_offset, bounds_max, (0.01, -0.01, 0.01), strict=True)
        ]
    resources = {object_name: {'asset': mesh['asset']}}
    return binding, geometry, resources


def material_reference(data, metadata):
    """Resolve the serialized Material property against the renderer's imports."""
    offset, indices = _property_header(data)
    if not indices or indices[0] != 0 or offset + 4 > len(data):
        raise ValueError('renderer Material property is missing or truncated')
    package_index, = struct.unpack_from('<i', data, offset)
    matches = [row['path'] for row in metadata['imports'] if row.get('packageIndex') == package_index
               and row.get('path') and not row.get('error')]
    if package_index >= 0 or len(matches) != 1 or not matches[0].startswith('/'):
        raise ValueError('unresolved Niagara renderer material reference')
    return matches[0]


_TEXTURE_BINDING = bytes.fromhex("80150800")
_TEXTURE_TYPE = bytes.fromhex("000131584656a88b70f60100010000000000")


def renderer_texture_references(data, metadata):
    """Read imported texture objects from typed renderer parameter bindings."""
    names = metadata["names"]
    imports = {row["packageIndex"]: row["path"] for row in metadata["imports"]
               if row.get("path") and not row.get("error")}
    textures = {}
    position = 0
    while (offset := data.find(_TEXTURE_BINDING, position)) >= 0:
        position = offset + len(_TEXTURE_BINDING)
        if (position + 64 > len(data) or data[position + 16:position + 34] != _TEXTURE_TYPE
                or data[position + 42:position + 60] != _TEXTURE_TYPE):
            continue
        name_index, number = struct.unpack_from("<II", data, position)
        package_index, = struct.unpack_from("<i", data, position + 60)
        path = imports.get(package_index)
        if number or name_index >= len(names) or not path or not path.startswith("/"):
            continue
        name = names[name_index]
        if name in textures and textures[name] != path:
            # Level or parameter variants can bind several images to the same label.
            name = f"{name} ({path.rsplit('.', 1)[-1]})"
        textures[name] = path
    return textures


def sprite_geometry(data):
    offset, indices = _property_header(data)
    settings = {}
    enums = {1: ('SourceMode', ('Particles', 'Emitter')),
             3: ('Alignment', ('Unaligned', 'VelocityAligned', 'CustomAlignment', 'CustomAlignment')),
             4: ('FacingMode', ('FaceCamera', 'FaceCameraPlane', 'CustomFacingVector',
                                'FaceCameraPosition', 'FaceCameraDistanceBlend')),
             7: ('SortMode', None)}
    for prop in indices:
        if prop > 8:
            break
        if prop == 2:
            raise ValueError('variable-size MaterialUserParamBinding precedes geometry')
        size = {0: 4, 1: 1, 3: 1, 4: 1, 5: 8, 6: 4, 7: 1, 8: 8}[prop]
        if offset + size > len(data):
            raise ValueError('truncated renderer property value')
        if prop in enums:
            name, values = enums[prop]
            raw = data[offset]
            if values is not None:
                if raw >= len(values):
                    raise ValueError('unknown ' + name + ' enum')
                settings[name] = values[raw]
        elif prop == 5:
            pivot = list(struct.unpack_from('<2f', data, offset))
            if not all(math.isfinite(value) for value in pivot):
                raise ValueError('invalid sprite pivot')
            settings['PivotInUVSpace'] = pivot
        elif prop == 8:
            dimensions = list(struct.unpack_from('<2f', data, offset))
            if not all(math.isfinite(value) and value > 0 for value in dimensions):
                raise ValueError('invalid sprite subimage dimensions')
            settings['SubImageSize'] = dimensions
        offset += size
    return settings
