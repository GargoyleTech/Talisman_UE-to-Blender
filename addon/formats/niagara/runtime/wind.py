"""Exact float wind texture storage and Geometry Nodes sampling."""

import base64
import hashlib
import math
import struct

import bpy

from . import lattice, vector_field
from .node_groups import arrange_group, get_or_create_shared_group


def create_holders(textures, collection, name):
    if not isinstance(textures, dict):
        raise ValueError('wind_textures must be a dictionary')
    holders = {}
    created = []
    try:
        for slot, texture in textures.items():
            if (not isinstance(slot, str) or not isinstance(texture, dict)
                    or set(texture) != {'dimensions', 'tile', 'filter', 'values', 'payload_sha256'}):
                raise ValueError('Invalid wind texture: ' + str(slot))
            dims, tile = texture['dimensions'], texture['tile']
            if (not isinstance(dims, (list, tuple)) or len(dims) not in (2, 3)
                    or any(not isinstance(n, int) or isinstance(n, bool) or n <= 0 for n in dims)
                    or not isinstance(tile, (list, tuple)) or len(tile) != len(dims)
                    or any(not isinstance(x, bool) for x in tile)
                    or texture['filter'] not in ('linear', 'nearest')):
                raise ValueError('Invalid wind texture dimensions, tiling or filter: ' + slot)
            try:
                raw = base64.b64decode(texture['values'], validate=True)
            except (ValueError, TypeError) as error:
                raise ValueError('Invalid wind texture payload: ' + slot) from error
            if len(raw) != math.prod(dims) * 16 or hashlib.sha256(raw).hexdigest() != texture['payload_sha256']:
                raise ValueError('Invalid wind texture payload length or hash: ' + slot)
            values = list(struct.iter_unpack('<4f', raw))
            if not all(math.isfinite(component) for pixel in values for component in pixel):
                raise ValueError('Non-finite wind texture payload: ' + slot)
            if len(values) == 1:
                holders[slot] = (None, tuple(dims), tuple(tile), texture['filter'], values[0])
                continue
            mesh = bpy.data.meshes.new(name + ' ' + slot + ' Wind Texture')
            try:
                mesh.vertices.add(len(values))
                for index, component in enumerate('xyzw'):
                    mesh.attributes.new('wind_texture_' + component, 'FLOAT', 'POINT').data.foreach_set(
                        'value', [pixel[index] for pixel in values])
                obj = bpy.data.objects.new(name + ' ' + slot + ' Wind Texture', mesh)
            except Exception:
                bpy.data.meshes.remove(mesh)
                raise
            created.append(obj)
            collection.objects.link(obj)
            obj.hide_render = True
            obj['niagara_vector_field_lattice'] = slot
            holders[slot] = (obj, tuple(dims), tuple(tile), texture['filter'], None)
        return holders
    except Exception:
        vector_field.remove_holders(created)
        raise


def holder_objects(holders):
    return [field[0] for field in holders.values() if field[0] is not None]


def _wind_sample_group(graph_cls, rank):
    coords = ('U', 'V', 'W')[:rank]
    sizes = ('Size X', 'Size Y', 'Size Z')[:rank]
    tiles = ('Tile X', 'Tile Y', 'Tile Z')[:rank]

    def _build(tree):
        tree.interface.new_socket(name='Lattice', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Value', in_out='INPUT', socket_type='NodeSocketFloat')
        for name in coords:
            tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
        for name in sizes:
            sock = tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketInt')
            sock.default_value = 1
            sock.min_value = 1
        for name in tiles:
            tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketBool')
        linear_sock = tree.interface.new_socket(name='Linear', in_out='INPUT', socket_type='NodeSocketBool')
        linear_sock.default_value = True
        tree.interface.new_socket(name='Sample', in_out='OUTPUT', socket_type='NodeSocketFloat')

        inner = graph_cls(tree, {}, None)
        src = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')
        dim_sockets = [src[name] for name in sizes]
        axes = [lattice.axis_neighbors(inner, src[c], src[s], src[t], linear=src['Linear'])
                for c, s, t in zip(coords, sizes, tiles, strict=True)]

        def pixel(x, y, z):
            index = lattice.texel_index(inner, dim_sockets, x, y, z)
            node = inner.node('GeometryNodeSampleIndex', 'Wind texture texel')
            node.data_type = 'FLOAT'
            node.domain = 'POINT'
            inner.put(node.inputs['Geometry'], src['Lattice'])
            inner.put(node.inputs['Value'], src['Value'])
            inner.put(node.inputs['Index'], index)
            return node.outputs['Value']

        def interpolate(axis, indices):
            if axis == rank:
                return pixel(*(indices + [0] * (3 - rank)))
            low, high, fraction = axes[axis]
            a = interpolate(axis + 1, indices + [low])
            b = interpolate(axis + 1, indices + [high])
            lerped = inner.math('ADD', a, inner.math('MULTIPLY', inner.math('SUBTRACT', b, a), fraction))
            return inner.switch('FLOAT', src['Linear'], lerped, a)

        inner.put(sink.inputs['Sample'], interpolate(0, []))
        arrange_group(tree)

    return get_or_create_shared_group(f'Niagara Wind Texture {rank}D Sample', _build, version=1)


def sample(g, texture, coordinates, component):
    obj, dims, tile, filtering, constant = texture
    if len(coordinates) != len(dims) or component not in 'xyzw' or len(component) != 1:
        raise ValueError('Invalid wind texture coordinates or component')
    if constant is not None:
        return constant['xyzw'.index(component)]
    rank = len(dims)
    geometry = g.object_geometry(obj, 'Wind texture lattice')
    attribute = g.named_attribute('wind_texture_' + component, 'FLOAT')
    node = g.node('GeometryNodeGroup', f'Wind texture {rank}D sample')
    node.node_tree = _wind_sample_group(type(g), rank)
    g.put(node.inputs['Lattice'], geometry)
    g.put(node.inputs['Value'], attribute)
    for name, value in zip(('U', 'V', 'W')[:rank], coordinates, strict=True):
        g.put(node.inputs[name], value)
    for name, size in zip(('Size X', 'Size Y', 'Size Z')[:rank], dims, strict=True):
        g.put(node.inputs[name], int(size))
    for name, wrapping in zip(('Tile X', 'Tile Y', 'Tile Z')[:rank], tile, strict=True):
        g.put(node.inputs[name], bool(wrapping))
    g.put(node.inputs['Linear'], filtering == 'linear')
    return node.outputs['Sample']
