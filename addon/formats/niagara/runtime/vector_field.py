import base64
import hashlib
import math
import struct

import bpy

from . import lattice
from .node_groups import get_or_create_shared_group


def create_holders(fields, collection, name):
    if not isinstance(fields, dict):
        raise ValueError('vector_fields must be a dictionary')
    holders = {}
    created = []
    try:
        for slot, field in fields.items():
            if not isinstance(slot, str) or not isinstance(field, dict) or set(field) != {'dimensions', 'tile', 'values', 'payload_sha256'}:
                raise ValueError('Invalid vector field: ' + str(slot))
            dims, tile = field['dimensions'], field['tile']
            if (not isinstance(dims, (list, tuple)) or len(dims) != 3
                    or any(not isinstance(n, int) or isinstance(n, bool) or n <= 0 for n in dims)
                    or not isinstance(tile, (list, tuple)) or len(tile) != 3
                    or any(not isinstance(x, bool) for x in tile)):
                raise ValueError('Invalid vector field dimensions or tiling: ' + slot)
            try:
                raw = base64.b64decode(field['values'], validate=True)
            except (ValueError, TypeError) as error:
                raise ValueError('Invalid vector field payload: ' + slot) from error
            if len(raw) != math.prod(dims) * 8 or hashlib.sha256(raw).hexdigest() != field['payload_sha256']:
                raise ValueError('Invalid vector field payload length or hash: ' + slot)
            values = [component for voxel in struct.iter_unpack('<4e', raw) for component in voxel[:3]]
            if not all(math.isfinite(value) for value in values):
                raise ValueError('Non-finite vector field payload: ' + slot)
            mesh = bpy.data.meshes.new(name + ' ' + slot + ' Lattice')
            mesh.vertices.add(math.prod(dims))
            mesh.attributes.new('vector_field_value', 'FLOAT_VECTOR', 'POINT').data.foreach_set('vector', values)
            obj = bpy.data.objects.new(name + ' ' + slot + ' Lattice', mesh)
            created.append(obj)
            collection.objects.link(obj)
            obj.hide_render = True
            obj['niagara_vector_field_lattice'] = slot
            holders[slot] = (obj, dims, tile)
        return holders
    except Exception:
        remove_holders(created)
        raise


def remove_holders(holders):
    for obj in holders:
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


LABEL = 'Niagara vector field sample'
_COORDINATES = ('U', 'V', 'W')
_SIZES = ('Size X', 'Size Y', 'Size Z')
_TILES = ('Tile X', 'Tile Y', 'Tile Z')


def sample(graph, field, coordinates):
    obj, dims, tile = field
    group = graph.vector_field_groups.get('shared')
    if group is None:
        def _build(tree):
            tree.interface.new_socket(name='Lattice', in_out='INPUT', socket_type='NodeSocketGeometry')
            for name in _COORDINATES:
                tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
            for name in _SIZES:
                sock = tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketInt')
                sock.default_value = 1
                sock.min_value = 1
            for name in _TILES:
                tree.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocketBool')
            tree.interface.new_socket(name='Sample', in_out='OUTPUT', socket_type='NodeSocketVector')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput')
            source.location = (-240, 0)
            sink = inner.node('NodeGroupOutput')
            sink.location = (4600, 0)
            coord_sockets = [source.outputs[name] for name in _COORDINATES]
            size_sockets = [source.outputs[name] for name in _SIZES]
            tile_sockets = [source.outputs[name] for name in _TILES]
            result = _sample_lattice(inner, source.outputs['Lattice'], size_sockets, tile_sockets, coord_sockets)
            inner.put(sink.inputs['Sample'], result)

        group = get_or_create_shared_group('Niagara Vector Field Sample', _build, version=1)
        graph.vector_field_groups['shared'] = group

    geometry = graph.object_geometry(obj, 'Vector field lattice')
    node = graph.node('GeometryNodeGroup', LABEL)
    node.node_tree = group
    graph.put(node.inputs['Lattice'], geometry)
    for name, value in zip(_COORDINATES, coordinates, strict=True):
        graph.put(node.inputs[name], value)
    for name, size in zip(_SIZES, dims, strict=True):
        graph.put(node.inputs[name], int(size))
    for name, wrapping in zip(_TILES, tile, strict=True):
        graph.put(node.inputs[name], bool(wrapping))
    return node.outputs['Sample']


def _sample_lattice(g, geometry, dims, tile, coordinates):
    g.begin_stage('Address lattice', 0)
    attribute = g.node('GeometryNodeInputNamedAttribute', 'Vector field values')
    attribute.data_type = 'FLOAT_VECTOR'
    attribute.inputs['Name'].default_value = 'vector_field_value'
    axes = [lattice.axis_neighbors(g, coordinate, size, wrapping, linear=True)
            for coordinate, size, wrapping in zip(coordinates, dims, tile, strict=True)]

    g.begin_stage('Fetch neighboring voxels', 1)

    def voxel(x, y, z):
        index = lattice.texel_index(g, dims, x, y, z)
        node = g.node('GeometryNodeSampleIndex', 'Vector field voxel')
        node.data_type = 'FLOAT_VECTOR'
        node.domain = 'POINT'
        g.put(node.inputs['Geometry'], geometry)
        g.put(node.inputs['Value'], attribute.outputs['Attribute'])
        g.put(node.inputs['Index'], index)
        return node.outputs['Value']
    addresses = [axis[:2] for axis in axes]
    corners = [[[voxel(x, y, z) for x in addresses[0]] for y in addresses[1]] for z in addresses[2]]

    g.begin_stage('Trilinear interpolation', 2)

    def mix(samples, fraction):
        if len(samples) == 1:
            return samples[0]
        a, b = samples
        n = g.node('ShaderNodeMix')
        n.data_type = 'VECTOR'
        n.factor_mode = 'UNIFORM'
        g.put(n.inputs[0], fraction)
        inputs = [socket for socket in n.inputs if socket.enabled and socket.name in {'A', 'B'}]
        g.put(inputs[0], a)
        g.put(inputs[1], b)
        return next(socket for socket in n.outputs if socket.enabled)
    slices = [mix([mix(row, axes[0][2]) for row in plane], axes[1][2]) for plane in corners]
    return mix(slices, axes[2][2])
