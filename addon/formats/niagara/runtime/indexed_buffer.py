"""Expose cooked shader buffer lanes as typed Geometry Nodes fields."""

import math

import bpy


def create_holders(buffers, collection, emitter):
    if not isinstance(buffers, dict):
        raise ValueError('indexed_buffers must be a dictionary')
    holders = {}
    try:
        for name, lanes in buffers.items():
            if not isinstance(name, str) or not isinstance(lanes, dict) or not lanes:
                raise ValueError('Invalid indexed buffer')
            size = None
            for lane, data in lanes.items():
                if (lane not in ('x', 'y', 'z', 'w') or not isinstance(data, dict)
                        or set(data) != {'type', 'values'} or data['type'] not in ('FLOAT', 'INT')
                        or not isinstance(data['values'], list) or not data['values']):
                    raise ValueError(f'Invalid indexed buffer lane {name}.{lane}')
                values = data['values']
                if size is not None and size != len(values):
                    raise ValueError(f'Indexed buffer lanes differ in length for {name}')
                size = len(values)
                if data['type'] == 'INT':
                    valid = all(type(value) is int and -2**31 <= value < 2**31 for value in values)
                else:
                    valid = all(type(value) in (int, float) and math.isfinite(value) for value in values)
                if not valid:
                    raise ValueError(f'Invalid indexed buffer value for {name}.{lane}')
            mesh = bpy.data.meshes.new(f'{emitter} {name} Shader Buffer')
            obj = None
            try:
                mesh.vertices.add(size)
                for lane, data in lanes.items():
                    attribute = mesh.attributes.new(f'buffer_{lane}', data['type'], 'POINT')
                    attribute.data.foreach_set('value', data['values'])
                obj = bpy.data.objects.new(mesh.name, mesh)
                collection.objects.link(obj)
                obj.hide_render = True
                holders[name] = (obj, {lane: data['type'] for lane, data in lanes.items()})
            except Exception:
                if obj is not None:
                    bpy.data.objects.remove(obj, do_unlink=True)
                if mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
                raise
        return holders
    except Exception:
        remove_holders(holders)
        raise


def remove_holders(holders):
    for obj, _ in holders.values():
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def sample(graph, buffer, lane, index):
    obj, types = buffer
    kind = types[lane]
    geometry = graph.object_geometry(obj, obj.name)
    attribute = graph.named_attribute(f'buffer_{lane}', kind)
    lookup = graph.node('GeometryNodeSampleIndex', 'Indexed shader buffer read')
    lookup.data_type = kind
    lookup.domain = 'POINT'
    lookup.clamp = False
    graph.put(lookup.inputs['Geometry'], geometry)
    graph.put(lookup.inputs['Value'], attribute)
    graph.put(lookup.inputs['Index'], index)
    return lookup.outputs['Value'], kind
