"""Translate the supported Niagara IR into a live Geometry Nodes simulation.

IR positions and velocities must already be converted to Blender coordinates.
The compiler rejects operations and renderers it cannot represent faithfully.
"""

import json
import math

import bpy

from . import (
    event_transport, fog_probe, indexed_buffer, particle_read, point_light,
    renderer_groups, ribbon, user_parameters, vab_animation, vector_field, wind,
)
from .emitter_instances import EmitterTemplate, new_emitter, remove_emitter
from .node_graph import _Graph, _PARTICLE_DELTA, _socket_by_id
from .node_groups import remove_new_node_groups
from .scene import ScenePreview


_TYPES = {'FLOAT', 'INT', 'FLOAT_VECTOR', 'FLOAT_COLOR', 'BOOLEAN'}
_PENDING_UPDATE_PREFIX = 'niagara_pending.'


def _values(root):
    stack = [root]
    while stack:
        value = stack.pop()
        yield value
        if isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, (list, tuple)):
            stack.extend(value)


def pending_particle_sources(emitters):
    """Keep explicitly sampled temporaries available to other emitters."""
    return {value['source'] for value in _values(emitters)
            if isinstance(value, dict) and value.get('op') == 'particle_read'
            and isinstance(value.get('source'), str)
            and isinstance(value.get('attribute'), str)
            and value['attribute'].startswith(_PENDING_UPDATE_PREFIX)}


def _update_snapshot(emitter, types):
    """Recognize the compiler's temporary writes followed by matching copies."""
    update = emitter.get('update', [])
    if not isinstance(update, list):
        return [], update
    staged = {}
    for row in update:
        pending = row.get('attribute') if isinstance(row, dict) else None
        if not isinstance(pending, str) or not pending.startswith(_PENDING_UPDATE_PREFIX):
            break
        actual = pending.removeprefix(_PENDING_UPDATE_PREFIX)
        if (set(row) != {'attribute', 'value'} or pending in staged
                or pending not in types or types[pending] != types.get(actual)):
            return [], update
        staged[pending] = row['value']
    count = len(staged)
    if count == 0 or len(update) < 2 * count:
        return [], update

    expressions = emitter.get('expressions') or []
    snapshot = []
    copied = set()
    for row in update[count:2 * count]:
        if not isinstance(row, dict) or set(row) != {'attribute', 'value'} or not isinstance(row['attribute'], str):
            return [], update
        pending = _PENDING_UPDATE_PREFIX + row['attribute']
        read = row['value']
        if isinstance(read, dict) and set(read) == {'ref'}:
            index = read['ref']
            if not isinstance(expressions, list) or type(index) is not int or not 0 <= index < len(expressions):
                return [], update
            read = expressions[index]
        if pending not in staged or pending in copied or read != {'attribute': pending}:
            return [], update
        copied.add(pending)
        snapshot.append((row['attribute'], staged[pending]))
    tail = update[2 * count:]
    # Walk reachable expressions after removing the matched copy operations.
    roots = [value for key, value in emitter.items() if key not in {'attributes', 'update', 'expressions'}]
    roots.extend((list(staged.values()), tail))
    visited = set()
    while roots:
        for value in _values(roots.pop()):
            if isinstance(value, str) and value in staged:
                return [], update
            if isinstance(value, dict) and set(value) == {'ref'}:
                index = value['ref']
                if (isinstance(expressions, list) and type(index) is int
                        and 0 <= index < len(expressions) and index not in visited):
                    roots.append(expressions[index])
                    visited.add(index)
    return snapshot, tail


def _renderer_settings(renderer, attributes, scene_camera):
    if not isinstance(renderer, dict):
        raise ValueError('Each renderer must be a dictionary')
    kind = renderer.get('kind', 'points')
    if kind not in ('none', 'points', 'mesh', 'sprite', 'light', 'ribbon', 'fog_probe'):
        raise ValueError('Unsupported renderer: ' + str(renderer.get('kind')))
    allowed = {'none': {'kind'},
               'points': {'kind', 'radius_attribute', 'position_attribute'},
               'fog_probe': {'kind', 'position_attribute', 'radius_attribute', 'density_attribute', 'albedo_attribute'},
               'light': {'kind', 'color_attribute', 'radius_attribute', 'position_attribute',
                         'intensity_attribute', 'source_radius', 'inverse_squared', 'falloff_exponent'},
               'ribbon': {'kind', 'width_attribute', 'sort_attribute', 'group_attribute', 'group_acquire_tag_attribute',
                          'position_attribute', 'color_attribute',
                          'twist_attribute', 'uv_mode', 'uv_tiling_distance', 'width_segments', 'shape',
                          'tube_subdivisions', 'camera', 'material'},
               'mesh': {'kind', 'object', 'scale_attribute', 'rotation_attribute', 'position_attribute',
                        'vab_animation', 'material_overrides', 'camera', 'camera_offset_attribute',
                        'facing', 'alignment_velocity_attribute', 'mesh_pivot_attribute',
                        'locked_axis', 'locked_axis_space',
                        'mesh_index_attribute', 'mesh_index_value'},
               'sprite': {'kind', 'size_attribute', 'rotation_attribute', 'camera', 'material',
                          'pivot_uv', 'signed_size_flip_x', 'signed_size_flip_xy', 'facing', 'position_attribute',
                          'subimage_size', 'subimage_attribute', 'subimage_blend', 'camera_offset_attribute',
                          'alignment_velocity_attribute', 'uv_scale_attribute', 'color_attribute', 'realize_instances',
                          'facing_vector_attribute', 'facing_velocity_fallback'}}[kind]
    if kind in {'mesh', 'sprite'}:
        allowed |= {'visibility_attribute', 'visibility_value', 'realize_instances'}
        if not isinstance(renderer.get('realize_instances', False), bool):
            raise ValueError('realize_instances must be boolean')
    unknown = set(renderer) - allowed
    if unknown:
        raise ValueError('Unsupported renderer options: ' + ', '.join(sorted(unknown)))
    if kind == 'fog_probe' and (set(renderer) != allowed
            or attributes.get(renderer['density_attribute']) != 'FLOAT'
            or attributes.get(renderer['albedo_attribute']) != 'FLOAT_VECTOR'):
        raise ValueError('Fog probes require position, radius, density and albedo attributes')
    for selector in ('visibility', 'mesh_index'):
        key, value = selector + '_attribute', selector + '_value'
        if key in renderer or value in renderer:
            if (attributes.get(renderer.get(key)) != 'INT' or type(renderer.get(value)) is not int
                    or not -2**31 <= renderer[value] < 2**31):
                raise ValueError(f'Renderer {selector} requires an integer attribute and int32 comparison value')
    for key, expected in (('color_attribute', 'FLOAT_COLOR'),
                          ('uv_scale_attribute', 'FLOAT_VECTOR'),
                          ('facing_vector_attribute', 'FLOAT_VECTOR'),
                          ('alignment_velocity_attribute', 'FLOAT_VECTOR'),
                          ('position_attribute', 'FLOAT_VECTOR'),
                          ('mesh_pivot_attribute', 'FLOAT_VECTOR'),
                          ('size_attribute', 'FLOAT_VECTOR'),
                          ('scale_attribute', 'FLOAT_VECTOR'),
                          ('radius_attribute', 'FLOAT'),
                          ('subimage_attribute', 'FLOAT'),
                          ('camera_offset_attribute', 'FLOAT'),
                          ('rotation_attribute', 'FLOAT' if kind == 'sprite' else 'FLOAT_VECTOR')):
        bound = renderer.get(key)
        if bound is not None and attributes.get(bound) != expected:
            raise ValueError(key + ' must name an attribute of type ' + expected)
    if kind == 'light':
        point_light.validate(renderer, attributes)
    if kind == 'ribbon':
        ribbon.validate(renderer, attributes)
    source = None
    facing = None
    pivot = None
    flip_x = False
    flip_xy = False
    if kind == 'mesh':
        facing = renderer.get('facing', 'default')
        if facing not in {'default', 'velocity', 'camera_position', 'camera_plane'}:
            raise ValueError('Unsupported mesh facing: ' + str(facing))
        if (facing == 'velocity') != ('alignment_velocity_attribute' in renderer):
            raise ValueError('Mesh velocity facing requires a velocity attribute')
        if 'locked_axis' in renderer or 'locked_axis_space' in renderer:
            axis = renderer.get('locked_axis')
            if (not isinstance(axis, (list, tuple)) or len(axis) != 3
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in axis)
                    or sum(v * v for v in axis) == 0.0):
                raise ValueError('Mesh locked_axis must be a finite nonzero 3D vector')
            space = renderer.get('locked_axis_space', 'simulation')
            if space not in {'simulation', 'world', 'local'}:
                raise ValueError('Unsupported mesh locked_axis_space: ' + str(space))
        source = bpy.data.objects.get(renderer.get('object', ''))
        if source is None:
            raise ValueError('Mesh renderer requires an existing object')
        if 'vab_animation' in renderer:
            vab_animation.validate(source, attributes, renderer, renderer['vab_animation'])
        overrides = renderer.get('material_overrides', {})
        if not isinstance(overrides, dict):
            raise ValueError('Mesh material overrides must be a dictionary')
        for slot, name in overrides.items():
            if not isinstance(slot, str) or not slot.isdecimal() or str(int(slot)) != slot:
                raise ValueError('Mesh material override slot must be a nonnegative integer string')
            if not isinstance(name, str) or bpy.data.materials.get(name) is None:
                raise ValueError('Mesh override material not found: ' + str(name))
    camera = None
    material = None
    if kind in {'sprite', 'ribbon'} or facing in {'camera_position', 'camera_plane'} or renderer.get('camera_offset_attribute'):
        camera_name = renderer.get('camera')
        camera = bpy.data.objects.get(camera_name) if camera_name else scene_camera
        if camera_name and camera is None:
            raise ValueError('Renderer camera object not found: ' + str(camera_name))
        if camera is not None and camera.type != 'CAMERA':
            raise ValueError('Renderer camera must be a camera object')
        if kind == 'ribbon' and camera is None:
            raise ValueError('Ribbon renderer requires an active camera')
        if kind == 'mesh' and camera is None:
            raise ValueError('Camera-facing or camera-offset meshes require an active camera')
    if kind == 'sprite':
        facing = renderer.get('facing', 'camera_position')
        if facing not in ('camera_position', 'camera_plane', 'custom'):
            raise ValueError('Unsupported sprite facing: ' + str(facing))
        if (facing == 'custom') != bool(renderer.get('facing_vector_attribute')):
            raise ValueError('Custom sprite facing requires a facing vector attribute')
        if facing == 'custom' and camera is None:
            raise ValueError('Custom sprite facing requires an active camera')
        if renderer.get('alignment_velocity_attribute') and facing == 'camera_plane':
            raise ValueError('Sprite alignment requires camera_position or custom facing')
        fallback = renderer.get('facing_velocity_fallback', False)
        if type(fallback) is not bool or (fallback and (facing != 'custom' or not renderer.get('alignment_velocity_attribute'))):
            raise ValueError('The sprite velocity fallback requires custom facing and an alignment attribute')
        pivot = renderer.get('pivot_uv', (0.5, 0.5))
        if (not isinstance(pivot, (tuple, list)) or len(pivot) != 2
                or any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in pivot)):
            raise ValueError('pivot_uv must contain two finite numbers')
        flip_x = renderer.get('signed_size_flip_x', False)
        if not isinstance(flip_x, bool) or (flip_x and not renderer.get('size_attribute')):
            raise ValueError('signed_size_flip_x requires a size_attribute and must be boolean')
        flip_xy = renderer.get('signed_size_flip_xy', False)
        if not isinstance(flip_xy, bool) or (flip_xy and not renderer.get('size_attribute')):
            raise ValueError('signed_size_flip_xy requires a size_attribute and must be boolean')
        atlas = renderer.get('subimage_size')
        if atlas is not None and (not isinstance(atlas, (tuple, list)) or len(atlas) != 2
                or any(not isinstance(x, int) or isinstance(x, bool) or x <= 0 for x in atlas)):
            raise ValueError('subimage_size must contain two positive integers')
        blend = renderer.get('subimage_blend', False)
        if not isinstance(blend, bool):
            raise ValueError('subimage_blend must be boolean')
        if (atlas is None) != (renderer.get('subimage_attribute') is None):
            raise ValueError('subimage_size and subimage_attribute must be supplied together')
        if blend and atlas is None:
            raise ValueError('subimage_blend requires a subimage atlas')
    if kind in {'sprite', 'ribbon'}:
        material_name = renderer.get('material')
        if material_name:
            material = bpy.data.materials.get(material_name)
            if material is None:
                raise ValueError('Renderer material not found: ' + str(material_name))

    return kind, source, camera, material, facing, pivot, flip_x, flip_xy


def _mesh_facing_rotation(g, direction, orientation, camera_up=None, *, locked_axis=None, locked_axis_space='simulation'):
    return renderer_groups.mesh_facing_rotation(
        g, direction, orientation, camera_up,
        locked_axis=locked_axis, locked_axis_space=locked_axis_space,
    )


def _rotate_vector(g, vector, rotation, label):
    node = g.node('FunctionNodeRotateVector', label)
    g.put(node.inputs['Vector'], vector)
    g.put(node.inputs['Rotation'], rotation)
    return node.outputs['Vector']


def _mesh_pivot(g, points, offset, orientation):
    return renderer_groups.mesh_pivot(g, points, offset, orientation)


def _sprite_tangent_transform(g, instances, camera, renderer, size, camera_vector):
    position = g.node('GeometryNodeInputPosition').outputs['Position']
    facing_attribute = renderer.get('facing_vector_attribute')
    use_world_up = False
    normalize_reference = False
    fallback_up = False
    reference = None
    if facing_attribute is None:
        if camera_vector is None:
            info = g.node('GeometryNodeObjectInfo', 'Sprite camera position')
            info.transform_space = 'RELATIVE'
            info.inputs['Object'].default_value = camera
            camera_vector = g.vector_math('SUBTRACT', info.outputs['Location'], position)
        facing = camera_vector
        facing_epsilon = 1e-8
        use_world_up = True
    else:
        facing = g.attribute(facing_attribute)[0]
        facing_epsilon = 1e-6
    if facing_attribute and (alignment := renderer.get('alignment_velocity_attribute')):
        reference = g.attribute(alignment)[0]
        normalize_reference = True
        fallback_up = bool(renderer.get('facing_velocity_fallback'))
    elif facing_attribute:
        info = g.node('GeometryNodeObjectInfo', 'Custom sprite camera up')
        info.transform_space = 'RELATIVE'
        info.inputs['Object'].default_value = camera
        reference = _rotate_vector(g, (0.0, 1.0, 0.0), info.outputs['Rotation'], 'Camera up')
    spin = g.attribute(renderer['rotation_attribute'])[0] if renderer.get('rotation_attribute') else None
    return renderer_groups.sprite_tangent_transform(
        g, instances, facing, reference,
        facing_epsilon=facing_epsilon,
        use_world_up=use_world_up,
        normalize_reference=normalize_reference,
        fallback_up=fallback_up,
        spin=spin,
        size=size,
    )


_LOCATION_EVENT_INTS = {'Event.ParticleID.Index', 'Event.ParticleID.AcquireTag', 'Event.LocalSpace'}
_LOCATION_EVENT_FLOATS = {f'Event.{name}.{axis}' for name in ('Position', 'Velocity', 'Acceleration') for axis in 'XYZ'}
_LOCATION_EVENT_FLOATS |= {'Event.NormalizedAge', 'Event.Random', 'Event.DistanceTraveled'}
_LOCATION_EVENT_FLOATS |= {f'Event.Color.{axis}' for axis in 'RGBA'}


def _capture_location_events(graph, geometry, phase):
    """Capture VM event outputs on the phase's unmodified particle domain."""
    if not isinstance(phase, dict) or set(phase) != {'condition', 'payload'} or not isinstance(phase['payload'], dict):
        raise ValueError('Invalid LocationEvent phase')
    if set(phase['payload']) != _LOCATION_EVENT_FLOATS | _LOCATION_EVENT_INTS:
        raise ValueError('Invalid LocationEvent payload lanes')
    condition, kind = graph.expr(phase['condition'])
    if kind != 'BOOLEAN':
        raise ValueError('LocationEvent condition must be boolean')
    fields = []
    for name, expr in phase['payload'].items():
        value, kind = graph.expr(expr)
        expected = 'INT' if name in _LOCATION_EVENT_INTS else 'FLOAT'
        if kind != expected:
            raise ValueError('Invalid LocationEvent field type: ' + name)
        fields.append((name, expected, value))
    return event_transport.filter_events(graph, geometry, condition, fields)


def _apply_every_particle_events(g, particles, events, handler, alive_attribute):
    """Run an EveryParticle handler once per event, in source order."""
    size = g.node('GeometryNodeAttributeDomainSize', 'Event records to process')
    size.component = 'POINTCLOUD'
    g.put(size.inputs['Geometry'], events)
    repeat_in = g.node('GeometryNodeRepeatInput', 'Each particle event')
    repeat_out = g.node('GeometryNodeRepeatOutput', 'Apply each particle event')
    repeat_in.pair_with_output(repeat_out)
    repeat_out.repeat_items.clear()
    repeat_out.repeat_items.new('GEOMETRY', 'Particles')
    g.put(repeat_in.inputs['Iterations'], size.outputs['Point Count'])
    g.put(repeat_in.inputs['Particles'], particles)
    state = repeat_in.outputs['Particles']
    for name in sorted(_LOCATION_EVENT_FLOATS | _LOCATION_EVENT_INTS):
        kind = 'INT' if name in _LOCATION_EVENT_INTS else 'FLOAT'
        source = g.node('GeometryNodeInputNamedAttribute', 'Read ' + name)
        source.data_type = kind
        source.inputs['Name'].default_value = name
        sample = g.node('GeometryNodeSampleIndex', 'Current ' + name)
        sample.data_type = kind
        sample.domain = 'POINT'
        g.put(sample.inputs['Geometry'], events)
        g.put(sample.inputs['Value'], source.outputs['Attribute'])
        g.put(sample.inputs['Index'], repeat_in.outputs['Iteration'])
        store = g.node('GeometryNodeStoreNamedAttribute', 'Apply ' + name)
        store.data_type = kind
        store.domain = 'POINT'
        store.inputs['Name'].default_value = name
        g.put(store.inputs['Geometry'], state)
        g.put(store.inputs['Value'], sample.outputs['Value'])
        state = store.outputs['Geometry']
    particle_count = g.node('GeometryNodeAttributeDomainSize', 'Event execution particle count')
    particle_count.component = 'POINTCLOUD'
    g.put(particle_count.inputs['Geometry'], state)
    g.dispatch_inputs = {**g.dispatch_inputs,
                         'existing_count': (particle_count.outputs['Point Count'], 'INT'),
                         'existing_index': (g.node('GeometryNodeInputIndex').outputs['Index'], 'INT')}
    assignments = list(handler['every_particle_assignments'].items())
    if alive_attribute is not None:
        if alive_attribute in handler['every_particle_assignments']:
            raise ValueError('Event handler alive output is duplicated')
        assignments.append((alive_attribute, handler['every_particle_alive']))
    state = g.write_update(state, assignments, [])
    state = g.write_assignments(state, handler.get('post_assignments', []), label='EventAllPost')
    g.put(repeat_out.inputs['Particles'], state)
    return repeat_out.outputs['Particles']


def build_emitter(context, emitter, collection, owner=None, *, particle_sources=None, attachment=None,
                  export_particles=False, activation_frame=None, light_templates=None, preserve_pending=False,
                  event_source=None, scene_camera=None, scale=1.0, bindings=None, templates=None,
                  user_overrides=None):
    """Create and link an emitter object; return it. Raises ValueError on unsupported IR."""
    name = emitter.get('name', 'Niagara Emitter')
    follow_owner = emitter.get('follow_owner', False)
    scene_camera = scene_camera if scene_camera is not None else context.scene.camera
    bindings = dict(bindings or {})
    if scene_camera is not None:
        bindings.setdefault('Camera', scene_camera)
    for producer, (obj, _) in (particle_sources or {}).items():
        bindings['Particles: ' + producer] = obj
    event_objects = (list(event_source) if isinstance(event_source, (list, tuple))
                     else [event_source] if event_source is not None else [])
    event_names = emitter.get('location_event_sources') or ([emitter['location_event_source']]
                  if emitter.get('location_event_source') else [])
    for source_name, obj in zip(event_names, event_objects):
        bindings['Location Events: ' + source_name] = obj
    # Scene texture previews capture the emitter's normal transform in the graph.
    if emitter.get('scene_view'):
        templates = None
    shader_cam_spec = emitter.get('shader_camera_view')
    needs_fov_driver = isinstance(shader_cam_spec, dict) and bool(shader_cam_spec.get('fov'))
    needs_width_driver = isinstance(shader_cam_spec, dict) and bool(shader_cam_spec.get('width'))
    key = (
        name,
        context.scene if (needs_fov_driver or needs_width_driver) else None,
        scene_camera if needs_fov_driver else None,
        owner is not None,
        activation_frame is not None,
        follow_owner,
        export_particles,
        preserve_pending,
    )
    if templates is not None:
        template = templates.get(key)
        if template is not None and template.usable(bindings):
            return template.instantiate(
                name, collection, owner, activation_frame, follow_owner, scale, bindings,
                user_overrides=user_overrides,
            )

    # Packed expression tables and direct expressions can both contain input nodes.
    pending = [emitter]
    owner_velocity = False
    owner_basis = False
    owner_basis_no_scale = False
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            input_name = str(value.get('input', ''))
            owner_velocity |= input_name.startswith(('owner_velocity_', 'previous_owner_velocity_'))
            if input_name.startswith('owner_basis_no_scale_'):
                owner_basis_no_scale = True
            elif input_name.startswith('owner_basis_'):
                owner_basis = True
            pending.extend(value.values())
        elif isinstance(value, (list, tuple)):
            pending.extend(value)
    location_events = emitter.get('location_events')
    if location_events is not None:
        if (not isinstance(location_events, dict) or location_events.get('source_event') not in {'LocationEvent', 'DeathEvent'}
                or set(location_events) - {'source_event', 'spawn', 'existing', 'max_events_per_tick'}
                or not {'spawn', 'existing'} <= location_events.keys()
                or type(location_events.get('max_events_per_tick', 64)) is not int
                or location_events.get('max_events_per_tick', 64) < 0
                or not emitter.get('update_existing_only', False)):
            raise ValueError('Invalid LocationEvent producer')
    event_handler = emitter.get('location_event_handler')
    source_name = emitter.get('location_event_source')
    if event_handler is not None:
        if (not event_names or len(event_names) != len(event_objects) or any(obj is None for obj in event_objects)
                or not isinstance(event_handler, dict)
                or not {'source_event', 'max_events_per_tick', 'spawn_per_event', 'assignments', 'alive'} <= event_handler.keys()
                or set(event_handler) - {'source_event', 'max_events_per_tick', 'spawn_per_event', 'min_spawn_per_event', 'assignments', 'alive', 'post_assignments', 'every_particle_assignments', 'every_particle_alive'}
                or not isinstance(event_handler.get('post_assignments', []), list)
                or event_handler['source_event'] not in {'LocationEvent', 'DeathEvent'}
                or type(event_handler['max_events_per_tick']) is not int or event_handler['max_events_per_tick'] < 0
                or type(event_handler['spawn_per_event']) is not int or event_handler['spawn_per_event'] < 0
                or ('min_spawn_per_event' in event_handler and
                    (type(event_handler['min_spawn_per_event']) is not int or
                     not 0 <= event_handler['min_spawn_per_event'] <= event_handler['spawn_per_event']))
                or not isinstance(event_handler['assignments'], dict)
                or ('every_particle_assignments' in event_handler and
                    (not isinstance(event_handler['every_particle_assignments'], dict) or 'every_particle_alive' not in event_handler))
                or ('every_particle_alive' in event_handler and 'every_particle_assignments' not in event_handler)
                or not emitter.get('update_existing_only', False)):
            raise ValueError('Invalid LocationEvent receiver')
    elif source_name is not None or emitter.get('location_event_sources') is not None or event_objects:
        raise ValueError('LocationEvent source requires a receiver handler')
    attributes = emitter.get('attributes', {})
    if not isinstance(attributes, dict) or any(t not in _TYPES for t in attributes.values()):
        raise ValueError('Unsupported attribute types')
    if particle_read.BUFFER_TAG in attributes:
        raise ValueError('Reserved particle buffer marker')
    if 'position' in attributes and attributes['position'] != 'FLOAT_VECTOR':
        raise ValueError('position must be FLOAT_VECTOR')
    if 'id' in attributes and attributes['id'] != 'INT':
        raise ValueError('id must be INT')
    if any(attributes.get(k, 'FLOAT') != 'FLOAT' for k in ('age', 'lifetime')):
        raise ValueError('age and lifetime must be FLOAT')
    rate = float(emitter.get('spawn_rate', 0.0))
    burst = emitter.get('burst_count', 0)
    burst_time = float(emitter.get('burst_time', 0.0))
    rate_start = float(emitter.get('spawn_rate_start', 0.0))
    rate_stop_value = emitter.get('spawn_rate_stop')
    rate_stop = None if rate_stop_value is None else float(rate_stop_value)
    if (not math.isfinite(rate_start) or rate_start < 0 or
            rate_stop is not None and (not math.isfinite(rate_stop) or rate_stop <= rate_start)):
        raise ValueError('The spawn-rate window must be finite and ordered')
    if (rate_start or rate_stop is not None) and not rate > 0:
        raise ValueError('A spawn-rate window requires a positive spawn rate')
    advance_tick = emitter.get('advance_emitter_tick', False)
    if not isinstance(advance_tick, bool):
        raise ValueError('advance_emitter_tick must be boolean')
    rate_interpolation = emitter.get('interpolated_rate_spawn', False)
    burst_interpolation = emitter.get('interpolated_burst_spawn', False)
    update_existing_only = emitter.get('update_existing_only', False)
    dispatch_inputs = emitter.get('dispatch_inputs', False)
    if type(follow_owner) is not bool or (follow_owner and owner is None):
        raise ValueError('follow_owner needs a valid Niagara owner')
    if not isinstance(dispatch_inputs, bool):
        raise ValueError('dispatch_inputs must be boolean')
    if not isinstance(update_existing_only, bool):
        raise ValueError('update_existing_only must be boolean')
    if (not math.isfinite(rate) or rate < 0 or not math.isfinite(burst_time) or burst_time < 0
            or not isinstance(burst, int) or isinstance(burst, bool) or burst < 0):
        raise ValueError('spawn_rate, burst_count, and burst_time must be finite and nonnegative')
    if not isinstance(rate_interpolation, bool) or (rate_interpolation and (rate <= 0 or burst > 0)):
        raise ValueError('interpolated_rate_spawn requires a positive rate and no burst')
    if not isinstance(burst_interpolation, bool) or (burst_interpolation and (rate > 0 or burst <= 0)):
        raise ValueError('interpolated_burst_spawn requires a burst and no continuous rate')
    distance = emitter.get('distance_spawn')
    if distance is not None:
        if not isinstance(distance, dict) or set(distance) != {'state', 'count', 'interval', 'start_dt', 'spawn_group'}:
            raise ValueError('Invalid distance_spawn')
        if rate or burst or not dispatch_inputs or owner is None:
            raise ValueError('distance_spawn requires an Owner and dispatch inputs, without rate or burst')
        if not isinstance(distance['state'], dict):
            raise ValueError('distance_spawn state must be a dictionary')
        for state_name, spec in distance['state'].items():
            if (not isinstance(state_name, str) or not state_name or not isinstance(spec, dict)
                    or set(spec) != {'type', 'initial', 'next'} or spec['type'] not in {'FLOAT', 'INT', 'BOOLEAN'}
                    or not isinstance(spec['initial'], (bool, int, float))):
                raise ValueError('Invalid distance_spawn state: ' + str(state_name))
    stateful = emitter.get('stateful_spawn')
    if stateful is not None:
        if (not isinstance(stateful, dict) or not {'state', 'groups'} <= set(stateful)
                or set(stateful) - {'state', 'groups', 'shader_inputs', 'event_enabled'}
                or not isinstance(stateful.get('shader_inputs', {}), dict)
                or not isinstance(stateful['state'], dict) or not isinstance(stateful['groups'], list)
                or not stateful['groups'] and event_handler is None
                or any(not isinstance(group, dict) or set(group) != {'count', 'interval', 'start_dt', 'spawn_group'}
                       for group in stateful['groups'])):
            raise ValueError('Invalid stateful_spawn')
        if distance is not None or rate or burst or not dispatch_inputs:
            raise ValueError('stateful_spawn requires dispatch inputs, without another spawn schedule')
        for state_name, spec in stateful['state'].items():
            if (not isinstance(state_name, str) or not state_name or not isinstance(spec, dict)
                    or set(spec) != {'type', 'initial', 'next'} or spec['type'] not in {'FLOAT', 'INT', 'BOOLEAN'}
                    or not isinstance(spec['initial'], (bool, int, float))):
                raise ValueError('Invalid stateful_spawn state: ' + str(state_name))
    schedule = stateful if stateful is not None else distance
    interpolated = rate_interpolation or burst_interpolation or schedule is not None
    emitter_mode = emitter.get('emitter_mode')
    if emitter_mode is not None:
        if (not isinstance(emitter_mode, dict) or set(emitter_mode) != {'state', 'outputs', 'visible'}
                or not isinstance(emitter_mode['state'], dict)
                or not isinstance(emitter_mode['outputs'], list)):
            raise ValueError('Invalid emitter-mode renderer data')
        if (schedule is not None or rate or burst or emitter.get('spawn') or emitter.get('update')
                or emitter.get('alive_attribute') or export_particles):
            raise ValueError('Emitter-mode renderer data is independent of particle simulation')
        for state_name, spec in emitter_mode['state'].items():
            if (not isinstance(state_name, str) or not state_name or not isinstance(spec, dict)
                    or set(spec) != {'type', 'initial', 'next'} or spec['type'] not in {'FLOAT', 'INT', 'BOOLEAN'}
                    or not isinstance(spec['initial'], (bool, int, float))):
                raise ValueError('Invalid emitter-mode state: ' + str(state_name))
        schedule = emitter_mode
    if _PARTICLE_DELTA in attributes:
        raise ValueError('Reserved internal particle delta attribute')
    if 'renderer' in emitter and 'renderers' in emitter:
        raise ValueError('Use renderer or renderers, not both')
    if 'renderers' in emitter:
        renderers = emitter['renderers']
        if not isinstance(renderers, list) or not renderers:
            raise ValueError('renderers must be a nonempty list')
    else:
        renderers = [emitter.get('renderer') or {'kind': 'points'}]
    renderer_settings = [_renderer_settings(r, attributes, scene_camera) for r in renderers]
    for _, _, renderer_cam, *_ in renderer_settings:
        if renderer_cam is not None and renderer_cam != scene_camera:
            bindings.setdefault('Camera: ' + renderer_cam.name, renderer_cam)
    user_param_specs = user_parameters.validate(emitter.get('user_parameters'))
    alive_attribute = emitter.get('alive_attribute')
    if alive_attribute is not None and attributes.get(alive_attribute) != 'BOOLEAN':
        raise ValueError('alive_attribute must name a BOOLEAN attribute')

    scene_view = emitter.get('scene_view')
    camera_view = emitter.get('camera_view', False)
    if type(camera_view) is not bool:
        raise ValueError('camera_view must be boolean')
    if camera_view and scene_camera is None:
        raise ValueError('This Niagara emitter needs an active scene camera for proximity parameters')
    shader_camera_view = emitter.get('shader_camera_view')
    if shader_camera_view is not None:
        if (not isinstance(shader_camera_view, dict) or not {'fov', 'position'} <= set(shader_camera_view) or set(shader_camera_view) - {'fov', 'position', 'forward', 'width'}
                or any(type(value) is not bool for value in shader_camera_view.values())):
            raise ValueError('shader_camera_view must specify boolean fov and position')
        camera = scene_camera
        needs_camera = any(shader_camera_view.get(key) for key in ('fov', 'position', 'forward'))
        if needs_camera and (camera is None or camera.type != 'CAMERA'):
            raise ValueError('This Niagara emitter needs an active scene camera')
        if shader_camera_view['fov'] and camera.data.type != 'PERSP':
            raise ValueError('The Niagara camera field of view requires a perspective camera')
    scene_collections = {}
    if scene_view is not None:
        if (not isinstance(scene_view, dict) or set(scene_view) != {'geometry', 'stencil'}
                or not isinstance(scene_view['geometry'], str) or not scene_view['geometry']
                or scene_view['stencil'] is not None and not isinstance(scene_view['stencil'], str)):
            raise ValueError('Scene preview requires a Blender geometry collection name')
        for key, label in (('geometry', 'Scene Geometry'), ('stencil', 'Stencil Geometry')):
            collection_name = scene_view[key]
            if collection_name is not None:
                source_collection = bpy.data.collections.get(collection_name)
                if source_collection is None:
                    raise ValueError(f"Scene preview collection '{collection_name}' is missing")
                scene_collections[label] = source_collection

    prior_groups = set(bpy.data.node_groups)
    obj = new_emitter(name, collection, owner, follow_owner, scale)
    holders = {}
    buffer_holders = {}
    wind_holders = {}
    lights = []
    try:
        tree = bpy.data.node_groups.new(name + ' Simulation', 'GeometryNodeTree')
        holders = vector_field.create_holders(emitter.get('vector_fields', {}), collection, name)
        buffers = emitter.get('indexed_buffers', {})
        mesh_bindings = emitter.get('attachment_buffers', {})
        if not isinstance(mesh_bindings, dict):
            raise ValueError('attachment_buffers must be a dictionary')
        if mesh_bindings:
            if (attachment is None or not isinstance(buffers, dict) or set(mesh_bindings) != {'position', 'normal'}
                    or any(not isinstance(slot, str) or slot not in buffers for slot in mesh_bindings.values())
                    or len(set(mesh_bindings.values())) != 2):
                raise ValueError('Invalid editable attachment buffer bindings')
            buffers = {slot: values for slot, values in buffers.items() if slot not in mesh_bindings.values()}
        buffer_holders = indexed_buffer.create_holders(buffers, collection, name)
        wind_holders = wind.create_holders(emitter.get('wind_textures', {}), collection, name)
        tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        owner_socket = start_socket = active_socket = None
        if owner is not None:
            owner_socket = tree.interface.new_socket(name='Owner', in_out='INPUT', socket_type='NodeSocketObject').identifier
        if activation_frame is not None:
            start_socket = tree.interface.new_socket(name='Start Frame', in_out='INPUT', socket_type='NodeSocketFloat').identifier
            active_socket = tree.interface.new_socket(name='Owner Active', in_out='INPUT', socket_type='NodeSocketFloat').identifier
            tree.interface.items_tree['Owner Active'].hide_in_modifier = True
        scene_sockets = {label: tree.interface.new_socket(name=label, in_out='INPUT', socket_type='NodeSocketCollection')
                         for label in scene_collections}
        user_sockets = {}
        for param_name, spec in user_param_specs.items():
            sock = tree.interface.new_socket(
                name=param_name, in_out='INPUT', socket_type=user_parameters.SOCKET_TYPES[spec['type']]
            )
            sock.default_value = spec['default']
            user_sockets[param_name] = sock.identifier
        simple_spawn = emitter_mode is None and schedule is None
        default_inputs = {}
        spawn_sockets = {}
        if simple_spawn:
            rate_sock = tree.interface.new_socket(name='Spawn Rate', in_out='INPUT', socket_type='NodeSocketFloat')
            rate_sock.min_value = 0.0
            rate_sock.default_value = rate
            spawn_sockets['rate'] = rate_sock.identifier
            default_inputs[rate_sock.identifier] = rate
            if rate_start:
                start_rate_sock = tree.interface.new_socket(
                    name='Spawn Rate Start', in_out='INPUT', socket_type='NodeSocketFloat'
                )
                start_rate_sock.min_value = 0.0
                start_rate_sock.default_value = rate_start
                spawn_sockets['rate_start'] = start_rate_sock.identifier
                default_inputs[start_rate_sock.identifier] = rate_start
            if rate_stop is not None:
                stop_rate_sock = tree.interface.new_socket(
                    name='Spawn Rate Stop', in_out='INPUT', socket_type='NodeSocketFloat'
                )
                stop_rate_sock.min_value = 0.0
                stop_rate_sock.default_value = rate_stop
                spawn_sockets['rate_stop'] = stop_rate_sock.identifier
                default_inputs[stop_rate_sock.identifier] = rate_stop
            burst_sock = tree.interface.new_socket(name='Burst Count', in_out='INPUT', socket_type='NodeSocketInt')
            burst_sock.min_value = 0
            burst_sock.default_value = burst
            spawn_sockets['burst'] = burst_sock.identifier
            default_inputs[burst_sock.identifier] = burst
            burst_time_sock = tree.interface.new_socket(
                name='Burst Time', in_out='INPUT', socket_type='NodeSocketFloat'
            )
            burst_time_sock.min_value = 0.0
            burst_time_sock.default_value = burst_time
            spawn_sockets['burst_time'] = burst_time_sock.identifier
            default_inputs[burst_time_sock.identifier] = burst_time
        g = _Graph(tree, attributes, None, emitter.get('expressions'))
        skeletal_specs = emitter.get('skeletal_meshes', {})
        if not isinstance(skeletal_specs, dict):
            raise ValueError('skeletal_meshes must be a dictionary')
        for binding_name, spec in skeletal_specs.items():
            if (not isinstance(binding_name, str) or not binding_name or not isinstance(spec, dict)
                    or set(spec) != {'current', 'previous', 'uv_map', 'tangent', 'handedness'}
                    or any(not isinstance(value, str) or not value for value in spec.values())):
                raise ValueError('Invalid skeletal mesh binding')
            current, previous = (bpy.data.objects.get(spec[key]) for key in ('current', 'previous'))
            if current is None or previous is None or current.type != 'MESH' or previous.type != 'MESH':
                raise ValueError('Skeletal bindings require existing current and previous mesh objects')
            g.skeletal_meshes[binding_name] = dict(spec, current=current, previous=previous)
        static_specs = emitter.get('sample_meshes', {})
        if not isinstance(static_specs, dict):
            raise ValueError('sample_meshes must be a dictionary')
        for binding_name, spec in static_specs.items():
            if (not isinstance(binding_name, str) or not binding_name or binding_name in g.skeletal_meshes
                    or not isinstance(spec, dict) or not isinstance(spec.get('object'), str)):
                raise ValueError('Invalid static mesh sampling binding')
            mesh_obj = bpy.data.objects.get(spec['object'])
            if mesh_obj is None or mesh_obj.type != 'MESH':
                raise ValueError('Static mesh sampling requires an imported mesh object')
            try:
                sections = json.loads(mesh_obj.data.get('_niagara_triangle_sections', '[]'))
            except (TypeError, ValueError):
                raise ValueError('Invalid static mesh sampling sections') from None
            g.skeletal_meshes[binding_name] = {
                'current': mesh_obj, 'previous': mesh_obj, 'uv_map': 'Coordinate0', 'tangent': 'ff7r_tangent',
                'handedness': 'ff7r_tangent_sign', 'space': 'ORIGINAL', 'sections': sections,
            }
        g.particle_sources = particle_sources or {}
        if event_handler is not None:
            g.attributes.update({name: 'FLOAT' for name in _LOCATION_EVENT_FLOATS})
            g.attributes.update({name: 'INT' for name in _LOCATION_EVENT_INTS})
        g.vector_fields = holders
        g.indexed_buffers = buffer_holders
        g.attachment = attachment
        g.attachment_buffers = {slot: mode for mode, slot in mesh_bindings.items()}
        g.wind_textures = wind_holders
        if interpolated:
            g.attributes[_PARTICLE_DELTA] = 'FLOAT'
        group_in = g.node('NodeGroupInput')
        if scene_sockets:
            g.scene_preview = ScenePreview(g, context, group_in.outputs['Scene Geometry'],
                                           group_in.outputs.get('Stencil Geometry'), emitter=obj, camera=scene_camera)
        group_out = g.node('NodeGroupOutput')
        sim_in = g.node('GeometryNodeSimulationInput')
        sim_out = g.node('GeometryNodeSimulationOutput')
        group_in.location = (-500, 0)
        sim_in.location = (-250, 0)
        sim_out.location = (4550, 0)
        group_out.location = (6450, 0)
        sim_in.pair_with_output(sim_out)
        if location_events is not None:
            sim_out.state_items.new('GEOMETRY', 'Location Events')
        if emitter_mode is None:
            sim_out.state_items.new('FLOAT', 'Spawn Remainder')
            sim_out.state_items.new('INT', 'Next ID')
        sim_out.state_items.new('BOOLEAN', 'Started')
        sim_out.state_items.new('FLOAT', 'Elapsed')
        g.links.new(group_in.outputs['Geometry'], sim_in.inputs['Geometry'])
        g.delta = sim_in.outputs['Delta Time']
        shared_inputs = {}
        for param_name, sock_id in user_sockets.items():
            shared_inputs[user_parameters.INPUT_PREFIX + param_name] = (
                _socket_by_id(group_in.outputs, sock_id), user_param_specs[param_name]['type']
            )
        if advance_tick:
            sim_out.state_items.new('INT', 'Dispatch Tick')
            dispatch_tick = sim_in.outputs['Dispatch Tick']
            shared_inputs['dispatch_tick'] = (dispatch_tick, 'INT')
            g.put(sim_out.inputs['Dispatch Tick'], g.integer_math('ADD', dispatch_tick, 1))
        g.dispatch_inputs = dict(shared_inputs)

        g.begin_stage('Scheduling', 0)
        elapsed = sim_in.outputs['Elapsed']
        shared_inputs['elapsed'] = (elapsed, 'FLOAT')
        shared_inputs['owner_execution_state'] = (0, 'INT')
        active = None
        if activation_frame is not None:
            clock = g.node('GeometryNodeInputSceneTime', 'Niagara activation frame')
            g.put(sim_out.inputs['Skip'], g.float_compare('LESS_THAN', clock.outputs['Frame'], group_in.outputs['Start Frame']))
            active = group_in.outputs['Owner Active']
            shared_inputs['owner_execution_state'] = (g.integer_math('SUBTRACT', 1, active), 'INT')
        if dispatch_inputs:
            domain_size = g.node('GeometryNodeAttributeDomainSize', 'Existing particle count')
            domain_size.component = 'POINTCLOUD'
            g.put(domain_size.inputs['Geometry'], sim_in.outputs['Geometry'])
            shared_inputs['existing_count'] = (domain_size.outputs['Point Count'], 'INT')
            if emitter_mode is None:
                shared_inputs['total_spawned'] = (sim_in.outputs['Next ID'], 'INT')
        if owner is not None:
            sim_out.state_items.new('VECTOR', 'Previous Owner Position')
            info = g.node('GeometryNodeObjectInfo', 'Owner position')
            info.transform_space = 'RELATIVE'
            g.put(info.inputs['Object'], group_in.outputs['Owner'])
            current = info.outputs['Location']
            if owner_basis:
                rows = renderer_groups.owner_basis(g, info.outputs['Rotation'], info.outputs['Scale'])
                for row, row_vec in enumerate(rows):
                    parts = g.separate_xyz(row_vec)
                    for col, output_axis in enumerate('XYZ'):
                        shared_inputs[f'owner_basis_{row}{col}'] = (parts[output_axis], 'FLOAT')
            if owner_basis_no_scale:
                rows = renderer_groups.owner_basis(g, info.outputs['Rotation'])
                for row, row_vec in enumerate(rows):
                    parts = g.separate_xyz(row_vec)
                    for col, output_axis in enumerate('XYZ'):
                        shared_inputs[f'owner_basis_no_scale_{row}{col}'] = (parts[output_axis], 'FLOAT')
            previous_switch = g.node('GeometryNodeSwitch', 'First owner sample')
            previous_switch.input_type = 'VECTOR'
            g.put(previous_switch.inputs['Switch'], sim_in.outputs['Started'])
            g.put(previous_switch.inputs['True'], sim_in.outputs['Previous Owner Position'])
            g.put(previous_switch.inputs['False'], current)
            g.put(sim_out.inputs['Previous Owner Position'], current)
            g.bind_unreal_position(shared_inputs, 'owner_position_', current)
            g.bind_unreal_position(shared_inputs, 'previous_owner_position_', previous_switch.outputs[0])
            if owner_velocity:
                sim_out.state_items.new('VECTOR', 'Previous Owner Velocity')
                displacement = g.node('ShaderNodeVectorMath', 'Owner displacement')
                displacement.operation = 'SUBTRACT'
                g.put(displacement.inputs[0], current)
                g.put(displacement.inputs[1], previous_switch.outputs[0])
                velocity = g.node('ShaderNodeVectorMath', 'Owner velocity')
                velocity.operation = 'SCALE'
                g.put(velocity.inputs[0], displacement.outputs['Vector'])
                g.put(velocity.inputs['Scale'], g.math('DIVIDE', 1.0, g.math('MAXIMUM', g.delta, 1e-8)))
                previous_velocity = g.node('GeometryNodeSwitch', 'First owner velocity')
                previous_velocity.input_type = 'VECTOR'
                g.put(previous_velocity.inputs['Switch'], sim_in.outputs['Started'])
                g.put(previous_velocity.inputs['True'], sim_in.outputs['Previous Owner Velocity'])
                g.put(sim_out.inputs['Previous Owner Velocity'], velocity.outputs['Vector'])
                g.bind_unreal_position(shared_inputs, 'owner_velocity_', velocity.outputs['Vector'])
                g.bind_unreal_position(shared_inputs, 'previous_owner_velocity_', previous_velocity.outputs[0])
        if camera_view:
            camera = g.node('GeometryNodeObjectInfo', 'Niagara camera position')
            camera.transform_space = 'RELATIVE'
            camera.inputs['Object'].default_value = scene_camera
            g.bind_unreal_position(shared_inputs, 'camera_position_', camera.outputs['Location'])
            if owner is None:
                shared_inputs.update({'owner_position_' + axis: (0.0, 'FLOAT') for axis in 'xyz'})
        if shader_camera_view:
            camera = scene_camera
            if shader_camera_view['position']:
                camera_info = g.node('GeometryNodeObjectInfo', 'Shader View world camera position')
                camera_info.transform_space = 'ORIGINAL'
                camera_info.inputs['Object'].default_value = camera
                g.bind_unreal_position(shared_inputs, 'shader_camera_position_', camera_info.outputs['Location'])
            if shader_camera_view.get('forward', False):
                camera_info = g.node('GeometryNodeObjectInfo', 'Shader View camera direction')
                camera_info.transform_space = 'ORIGINAL'
                camera_info.inputs['Object'].default_value = camera
                rotate = g.node('ShaderNodeVectorRotate', 'Camera forward')
                rotate.rotation_type = 'EULER_XYZ'
                rotate.inputs['Vector'].default_value = (0, 0, -1)
                g.put(rotate.inputs['Rotation'], camera_info.outputs['Rotation'])
                parts = g.node('ShaderNodeSeparateXYZ')
                g.put(parts.inputs['Vector'], rotate.outputs['Vector'])
                for axis, sign in (('x', 1.0), ('y', -1.0), ('z', 1.0)):
                    shared_inputs['shader_camera_forward_' + axis] = (g.math('MULTIPLY', parts.outputs[axis.upper()], sign), 'FLOAT')
            if shader_camera_view['fov']:
                # The sensor fit is captured at graph construction. Lens and render
                # aspect are driven live; rebuild after changing the camera or fit.
                data = camera.data
                value = g.node('ShaderNodeValue', 'Shader View horizontal FOV')
                driver = value.outputs[0].driver_add('default_value').driver
                def variable(name, target, path):
                    var = driver.variables.new()
                    var.name = name
                    var.type = 'SINGLE_PROP'
                    var.targets[0].id_type = 'CAMERA' if target == data else 'SCENE'
                    var.targets[0].id = target
                    var.targets[0].data_path = path
                variable('lens', data, 'lens')
                variable('sensor', data, 'sensor_height' if data.sensor_fit == 'VERTICAL' else 'sensor_width')
                for name, path in (('rx', 'render.resolution_x'), ('ry', 'render.resolution_y'),
                                   ('px', 'render.pixel_aspect_x'), ('py', 'render.pixel_aspect_y')):
                    variable(name, context.scene, path)
                aspect = '(rx*px/(ry*py))'
                factor = (aspect if data.sensor_fit == 'VERTICAL' else
                          ('min(1,' + aspect + ')' if data.sensor_fit == 'AUTO' else '1'))
                driver.expression = '2*atan(sensor*' + factor + '/(2*lens))'
                shared_inputs['shader_camera_fov'] = (value.outputs[0], 'FLOAT')
            if shader_camera_view.get('width', False):
                value = g.node('ShaderNodeValue', 'Shader View render width')
                driver = value.outputs[0].driver_add('default_value').driver
                for name, prop in (('width', 'resolution_x'), ('percent', 'resolution_percentage')):
                    var = driver.variables.new()
                    var.name = name
                    var.type = 'SINGLE_PROP'
                    var.targets[0].id_type = 'SCENE'
                    var.targets[0].id = context.scene
                    var.targets[0].data_path = 'render.' + prop
                driver.expression = 'max(1, floor(width * percent / 100))'
                shared_inputs['shader_view_width'] = (value.outputs[0], 'FLOAT')
        schedule_sockets = {}
        if schedule is not None:
            for index, (state_name, spec) in enumerate(schedule['state'].items(), 1):
                label = f"Schedule {index} {state_name.rsplit('.', 1)[-1]}"
                # Blender can truncate long names. Keep the identifier of the
                # socket it actually created, separate from the cooked key.
                socket_name = sim_out.state_items.new(spec['type'], label).name
                schedule_sockets[state_name] = socket_name
                sim_in.inputs[socket_name].default_value = spec['initial']
                shared_inputs[state_name] = (sim_in.outputs[socket_name], spec['type'])
        g.dispatch_inputs = dict(shared_inputs)
        if schedule is not None:
            sched_roots = [spec['next'] for spec in schedule['state'].values()]
            if stateful is not None:
                sched_roots.extend(stateful.get('shader_inputs', {}).values())
            g.pre_evaluate_refs_chunked(sched_roots, label='Schedule')
            for state_name, spec in schedule['state'].items():
                value, value_type = g.expr(spec['next'])
                if value_type != spec['type'] and not (value_type in {'INT', 'FLOAT'} and spec['type'] in {'INT', 'FLOAT'}):
                    raise ValueError('Invalid distance state value: ' + state_name)
                g.put(sim_out.inputs[schedule_sockets[state_name]], value)
        if stateful is not None:
            shader_inputs = stateful.get('shader_inputs', {})
            if any(not isinstance(name, str) or not name or name in shared_inputs for name in shader_inputs):
                raise ValueError('Invalid System VM shader input name')
            shader_values = {name: g.expr(expr) for name, expr in shader_inputs.items()}
            if any(value_type not in {'FLOAT', 'INT'} for _, value_type in shader_values.values()):
                raise ValueError('System VM shader inputs must resolve to scalar values')
            shared_inputs.update(shader_values)
            g.dispatch_inputs.update(shader_values)
        event_enabled = None
        if event_handler is not None and stateful is not None and 'event_enabled' in stateful:
            event_enabled, event_enabled_type = g.expr(stateful['event_enabled'])
            if event_enabled_type != 'BOOLEAN':
                raise ValueError('Event receiver execution state must be boolean')
        if emitter_mode is not None:
            next_elapsed = g.math('ADD', elapsed, g.delta)
            # An emitter-mode renderer consumes one record written by the system VM.
            g.begin_stage('Emitter Render Data', 1)
            visible, visible_type = g.expr(emitter_mode['visible'])
            if visible_type != 'BOOLEAN':
                raise ValueError('Emitter-mode visibility must be boolean')
            if active is not None:
                visible = g.integer_math('MULTIPLY', visible, active)
            record = g.node('GeometryNodePoints', 'Emitter renderer record')
            g.put(record.inputs['Count'], visible)
            state = record.outputs['Points']
            state = g.write_assignments(state, emitter_mode['outputs'], label='Emitter')
        else:
            rate_val = _socket_by_id(group_in.outputs, spawn_sockets['rate']) if simple_spawn else rate
            rate_start_val = (
                _socket_by_id(group_in.outputs, spawn_sockets['rate_start'])
                if 'rate_start' in spawn_sockets else rate_start
            )
            rate_stop_val = (
                _socket_by_id(group_in.outputs, spawn_sockets['rate_stop'])
                if 'rate_stop' in spawn_sockets else rate_stop
            )
            burst_val = _socket_by_id(group_in.outputs, spawn_sockets['burst']) if simple_spawn else burst
            burst_time_val = (
                _socket_by_id(group_in.outputs, spawn_sockets['burst_time']) if simple_spawn else burst_time
            )
            spawned, total, remainder, next_elapsed = renderer_groups.simple_spawn_schedule(
                g, g.delta, elapsed, sim_in.outputs['Started'], sim_in.outputs['Spawn Remainder'],
                rate=rate_val, rate_start=rate_start_val, rate_stop=rate_stop_val,
                burst=burst_val, burst_time=burst_time_val,
                has_rate_start=bool(rate_start), has_rate_stop=rate_stop is not None,
            )
            if distance is not None:
                spawned, count_type = g.expr(distance['count'])
                if count_type not in {'INT', 'FLOAT'}:
                    raise ValueError('distance_spawn count must be numeric')
                distance_interval, interval_type = g.expr(distance['interval'])
                distance_start, start_type = g.expr(distance['start_dt'])
                distance_group, group_type = g.expr(distance['spawn_group'])
                if interval_type not in {'INT', 'FLOAT'} or start_type not in {'INT', 'FLOAT'} or group_type != 'INT':
                    raise ValueError('Invalid distance_spawn dispatch values')
            groups = []
            if stateful is not None:
                g.pre_evaluate_refs_chunked(
                    [group[k] for group in stateful['groups'] for k in ('count', 'interval', 'start_dt', 'spawn_group')],
                    label='ScheduleGroups',
                )
                spawned = 0
                for group in stateful['groups']:
                    values = [g.expr(group[key]) for key in ('count', 'interval', 'start_dt', 'spawn_group')]
                    if values[0][1] not in {'INT', 'FLOAT'} or values[1][1] not in {'INT', 'FLOAT'} or values[2][1] not in {'INT', 'FLOAT'} or values[3][1] != 'INT':
                        raise ValueError('Invalid stateful_spawn dispatch values')
                    group_count = g.integer_math('MAXIMUM', values[0][0], 0)
                    groups.append((spawned, group_count, values[1][0], values[2][0], values[3][0]))
                    spawned = g.integer_math('ADD', spawned, group_count)
            if active is not None:
                spawned = g.integer_math('MULTIPLY', spawned, active)
            g.begin_stage('Spawn', 1)
            points = g.node('GeometryNodePoints')
            g.put(points.inputs['Count'], spawned)
            index = g.node('GeometryNodeInputIndex')
            group_offset, group_count, group_interval, group_start, group_id = 0, spawned, 0.0, 0.0, 0
            if stateful is not None:
                # Each group owns a contiguous range in the single dispatch point cloud.
                for offset, size, interval_value, start_value, id_value in groups:
                    compare = g.node('FunctionNodeCompare', 'Spawn group range')
                    compare.data_type = 'INT'
                    compare.operation = 'GREATER_EQUAL'
                    enabled = [socket for socket in compare.inputs if socket.enabled]
                    g.put(enabled[0], index.outputs['Index'])
                    g.put(enabled[1], offset)
                    selected = []
                    for old, value, kind in ((group_offset, offset, 'INT'), (group_count, size, 'INT'),
                                             (group_interval, interval_value, 'FLOAT'), (group_start, start_value, 'FLOAT'),
                                             (group_id, id_value, 'INT')):
                        switch = g.node('GeometryNodeSwitch')
                        switch.input_type = kind
                        g.put(switch.inputs['Switch'], compare.outputs['Result'])
                        g.put(switch.inputs['True'], value)
                        g.put(switch.inputs['False'], old)
                        selected.append(switch.outputs[0])
                    group_offset, group_count, group_interval, group_start, group_id = selected
            new_id = g.integer_math('ADD', sim_in.outputs['Next ID'], index.outputs['Index'])
            fresh = g.write(points.outputs['Points'], {'attribute': 'id', 'value': 0})
            # Replace the temporary literal with a field socket, avoiding a public IR socket escape.
            id_store = fresh.node
            g.put(id_store.inputs['Value'], new_id)
            if interpolated:
                if stateful is not None:
                    local_index = g.integer_math('SUBTRACT', index.outputs['Index'], group_offset)
                    birth_delta = g.math('SUBTRACT', g.delta, g.math('ADD', group_start, g.math('MULTIPLY', local_index, group_interval)))
                elif distance is not None:
                    birth_delta = g.math('SUBTRACT', g.delta, g.math('ADD', distance_start, g.math('MULTIPLY', index.outputs['Index'], distance_interval)))
                elif burst_interpolation:
                    birth_delta = g.math('SUBTRACT', next_elapsed, burst_time_val)
                else:
                    # Spawn index counts oldest to newest; the remainder gives
                    # the time since each birth.
                    birth_delta = g.math(
                        'DIVIDE', g.math('SUBTRACT', total, g.math('ADD', index.outputs['Index'], 1)), rate_val
                    )
                birth_delta = g.math('MINIMUM', g.delta, g.math('MAXIMUM', 0.0, birth_delta))
                fresh = g.write(fresh, {'attribute': _PARTICLE_DELTA, 'value': 0.0})
                g.put(fresh.node.inputs['Value'], birth_delta)
            if dispatch_inputs:
                if stateful is not None:
                    first_age = g.math('SUBTRACT', g.delta, group_start)
                    interval = group_interval
                elif distance is not None:
                    first_age = g.math('SUBTRACT', g.delta, distance_start)
                    interval = distance_interval
                elif rate > 0:
                    first_age = g.math('DIVIDE', g.math('SUBTRACT', total, 1.0), rate_val)
                    first_age = g.math('MINIMUM', g.delta, g.math('MAXIMUM', 0.0, first_age))
                    interval = g.math('DIVIDE', 1.0, rate_val) if simple_spawn else 1.0 / rate
                else:
                    first_age = g.math('MINIMUM', g.delta, g.math('MAXIMUM', 0.0, g.math('SUBTRACT', next_elapsed, burst_time_val)))
                    interval = 0.0
                g.dispatch_inputs.update({
                    'spawn_index': (index.outputs['Index'], 'INT'),
                    'spawned_count': (g.integer_math('ADD', spawned, 0), 'INT'),
                    'spawn_interval': (interval, 'FLOAT'),
                    'spawn_start_dt': (group_start if stateful is not None else distance_start if distance is not None else g.math('SUBTRACT', g.delta, first_age), 'FLOAT'),
                    'spawn_group': (group_id if stateful is not None else distance_group if distance is not None else 0, 'INT'),
                    'spawn_group_offset': (group_offset, 'INT'),
                    'spawn_group_count': (group_count, 'INT'),
                })
            if location_events is not None:
                spawn_events = event_transport.limit_events(
                    g, _capture_location_events(g, fresh, location_events['spawn']),
                    location_events.get('max_events_per_tick', 64))
            fresh = g.write_assignments(fresh, emitter.get('spawn', []), label='Spawn')
            event_fresh = None
            if event_handler is not None:
                # Event spawn is a separate dispatch after ordinary particle spawn.
                # The source Object Info dependency forces producer evaluation first.
                g.begin_stage('Event Spawn', 2)
                if len(event_objects) == 1:
                    all_event_records = event_transport.read_events(g, event_objects[0])
                else:
                    combined = g.node('GeometryNodeJoinGeometry', 'Combine event sources')
                    # Multi-input links evaluate newest first; preserve cooked handler order.
                    for source in reversed(event_objects):
                        g.put(combined.inputs['Geometry'], event_transport.read_events(g, source))
                    all_event_records = combined.outputs['Geometry']
                records = all_event_records
                if event_handler['max_events_per_tick']:
                    records = event_transport.limit_events(g, records, event_handler['max_events_per_tick'])
                if active is not None or event_enabled is not None:
                    enabled = g.node('GeometryNodeSwitch', 'Allow Niagara event spawning')
                    enabled.input_type = 'GEOMETRY'
                    gate = event_enabled if active is None else active if event_enabled is None else g.integer_math('MULTIPLY', active, event_enabled)
                    g.put(enabled.inputs['Switch'], gate)
                    g.put(enabled.inputs['True'], records)
                    records = enabled.outputs[0]
                event_amount = event_handler['spawn_per_event']
                if 'min_spawn_per_event' in event_handler:
                    random_amount = g.node('FunctionNodeRandomValue', 'Event spawn count')
                    random_amount.data_type = 'INT'
                    g.put(random_amount.inputs['Min'], event_handler['min_spawn_per_event'])
                    g.put(random_amount.inputs['Max'], event_amount)
                    g.put(random_amount.inputs['ID'], g.node('GeometryNodeInputIndex').outputs['Index'])
                    g.put(random_amount.inputs['Seed'], shared_inputs.get('dispatch_tick', (0, 'INT'))[0])
                    count_store = g.node('GeometryNodeStoreNamedAttribute', 'Snapshot event spawn count')
                    count_store.domain = 'POINT'
                    count_store.data_type = 'INT'
                    count_store.inputs['Name'].default_value = '.talisman_event_spawn_count'
                    g.put(count_store.inputs['Geometry'], records)
                    g.put(count_store.inputs['Value'], random_amount.outputs['Value'])
                    records = count_store.outputs['Geometry']
                    count_read = g.node('GeometryNodeInputNamedAttribute', 'Event spawn count')
                    count_read.data_type = 'INT'
                    count_read.inputs['Name'].default_value = '.talisman_event_spawn_count'
                    event_amount = count_read.outputs['Attribute']
                event_fresh, duplicate_index = event_transport.duplicate_events(g, records, event_amount)
                event_count = g.node('GeometryNodeAttributeDomainSize', 'Event spawned particle count')
                event_count.component = 'POINTCLOUD'
                g.put(event_count.inputs['Geometry'], event_fresh)
                event_count = event_count.outputs['Point Count']
                event_index = g.node('GeometryNodeInputIndex', 'Event spawn index').outputs['Index']
                event_fresh = g.write(event_fresh, {'attribute': 'id', 'value': 0})
                g.put(event_fresh.node.inputs['Value'], g.integer_math('ADD',
                      g.integer_math('ADD', sim_in.outputs['Next ID'], spawned), event_index))
                if interpolated:
                    event_fresh = g.write(event_fresh, {'attribute': _PARTICLE_DELTA, 'value': 0.0})
                    g.put(event_fresh.node.inputs['Value'], g.math('MULTIPLY', g.delta, 0.5))
                g.dispatch_inputs = {**shared_inputs, 'spawn_index': (event_index, 'INT'),
                    'spawned_count': (event_count, 'INT'), 'spawn_interval': (0.0, 'FLOAT'),
                    'spawn_start_dt': (g.math('MULTIPLY', g.delta, 0.5), 'FLOAT'), 'spawn_group': (0, 'INT'),
                    'spawn_group_offset': (0, 'INT'), 'spawn_group_count': (event_count, 'INT'),
                    'total_spawned': (g.integer_math('ADD', sim_in.outputs['Next ID'], spawned), 'INT')}
                if location_events is not None:
                    event_spawn_events = _capture_location_events(g, event_fresh, location_events['spawn'])
                    combined_spawn_events = g.node('GeometryNodeJoinGeometry', 'Ordinary and event-spawned events')
                    g.put(combined_spawn_events.inputs['Geometry'], event_spawn_events)
                    g.put(combined_spawn_events.inputs['Geometry'], spawn_events)
                    spawn_events = event_transport.limit_events(
                        g, combined_spawn_events.outputs['Geometry'], location_events.get('max_events_per_tick', 64))
                event_fresh = g.write_assignments(event_fresh, emitter.get('spawn', []), label='EventSpawn')
                g.begin_stage('Event Handler', 3)
                # UE executes the handler separately for each source event.
                # Its execution index and count are local to that event, even
                # when the preceding particle spawn was a combined dispatch.
                g.dispatch_inputs['spawn_index'] = (duplicate_index, 'INT')
                g.dispatch_inputs['spawned_count'] = (event_amount, 'INT')
                event_assignments = list(event_handler['assignments'].items())
                if any(name not in attributes for name, _ in event_assignments):
                    raise ValueError('Unknown event handler attribute')
                if alive_attribute is not None:
                    if alive_attribute in event_handler['assignments']:
                        raise ValueError('Event handler alive output is duplicated')
                    event_assignments.append((alive_attribute, event_handler['alive']))
                event_fresh = g.write_update(event_fresh, event_assignments, [])
                g.begin_stage('Event Derived Fields', 4)
                event_fresh = g.write_assignments(event_fresh, event_handler.get('post_assignments', []), label='EventPost')
                if 'min_spawn_per_event' in event_handler:
                    remove_count = g.node('GeometryNodeRemoveAttribute', 'Clear event spawn count')
                    remove_count.inputs['Name'].default_value = '.talisman_event_spawn_count'
                    g.put(remove_count.inputs['Geometry'], event_fresh)
                    event_fresh = remove_count.outputs['Geometry']
                spawned = g.integer_math('ADD', spawned, event_count)
            if dispatch_inputs:
                # The GPU shader's dispatch bounds use existing + spawned for
                # both old and new threads. Keep the same total available when
                # evaluating the existing-particle branch of that dispatch.
                shared_inputs['spawned_count'] = (spawned, 'INT')
            g.dispatch_inputs = shared_inputs
            previous = sim_in.outputs['Geometry']
            if interpolated:
                previous = g.write(previous, {'attribute': _PARTICLE_DELTA, 'value': 0.0})
                g.put(previous.node.inputs['Value'], g.delta)
            g.begin_stage('Update and Cull', 5 if event_handler is not None else 2)
            if dispatch_inputs:
                shared_inputs['existing_index'] = (g.node('GeometryNodeInputIndex').outputs['Index'], 'INT')
                g.dispatch_inputs = shared_inputs
            if location_events is not None:
                existing_events = event_transport.limit_events(
                    g, _capture_location_events(g, previous, location_events['existing']),
                    location_events.get('max_events_per_tick', 64))
                combined_events = g.node('GeometryNodeJoinGeometry', 'Update then spawn events')
                # Join Geometry evaluates newly inserted multi-input links first.
                # Connect spawn first so update records precede spawn records.
                g.put(combined_events.inputs['Geometry'], spawn_events)
                g.put(combined_events.inputs['Geometry'], existing_events)
                g.put(sim_out.inputs['Location Events'], combined_events.outputs['Geometry'])
            snapshot, updates = ([], emitter.get('update', [])) if preserve_pending else _update_snapshot(emitter, g.attributes)
            if update_existing_only:
                state = g.write_update(previous, snapshot, updates)
                joined = g.node('GeometryNodeJoinGeometry')
                g.put(joined.inputs['Geometry'], state)
                g.put(joined.inputs['Geometry'], fresh)
                state = joined.outputs['Geometry']
            else:
                joined = g.node('GeometryNodeJoinGeometry')
                g.put(joined.inputs['Geometry'], previous)
                g.put(joined.inputs['Geometry'], fresh)
                state = g.write_update(joined.outputs['Geometry'], snapshot, updates)
            if event_fresh is not None:
                with_events = g.node('GeometryNodeJoinGeometry', 'Append event-spawned particles')
                g.put(with_events.inputs['Geometry'], state)
                g.put(with_events.inputs['Geometry'], event_fresh)
                state = with_events.outputs['Geometry']
            if alive_attribute is not None:
                alive, _ = g.attribute(alive_attribute)
                invert = g.node('FunctionNodeBooleanMath')
                invert.operation = 'NOT'
                g.put(invert.inputs[0], alive)
                delete = g.node('GeometryNodeDeleteGeometry')
                delete.domain = 'POINT'
                g.put(delete.inputs['Geometry'], state)
                g.put(delete.inputs['Selection'], invert.outputs[0])
                state = delete.outputs['Geometry']
            elif 'age' in attributes and 'lifetime' in attributes:
                age, _ = g.attribute('age')
                lifetime, _ = g.attribute('lifetime')
                compare = g.node('FunctionNodeCompare')
                compare.data_type = 'FLOAT'
                compare.operation = 'GREATER_EQUAL'
                g.put(compare.inputs[0], age)
                g.put(compare.inputs[1], lifetime)
                delete = g.node('GeometryNodeDeleteGeometry')
                delete.domain = 'POINT'
                g.put(delete.inputs['Geometry'], state)
                g.put(delete.inputs['Selection'], compare.outputs['Result'])
                state = delete.outputs['Geometry']
            if event_handler is not None and 'every_particle_assignments' in event_handler:
                g.begin_stage('Event All Particles', 6)
                state = _apply_every_particle_events(g, state, all_event_records, event_handler, alive_attribute)
            g.put(sim_out.inputs['Spawn Remainder'], remainder)
            g.put(sim_out.inputs['Next ID'], g.integer_math('ADD', sim_in.outputs['Next ID'], spawned))
        g.put(sim_out.inputs['Geometry'], state)
        sim_out.inputs['Started'].default_value = True
        g.put(sim_out.inputs['Elapsed'], next_elapsed)
        render_stage = (7 if event_handler is not None and 'every_particle_assignments' in event_handler
                        else 6 if event_handler is not None else (2 if emitter_mode is not None else 3))
        sim_out.location = (render_stage * 1600 - 250, 0)
        group_out.location = ((render_stage + 1) * 1600 + 250, 0)
        g.begin_stage('Rendering', render_stage)
        rendered = []
        for renderer, settings in zip(renderers, renderer_settings):
            kind, source, camera, material, facing, pivot, flip_x, flip_xy = settings
            result = sim_out.outputs['Geometry']
            for selector, label in (('visibility', 'Renderer visibility tag'), ('mesh_index', 'Particle mesh index')):
                if selector + '_attribute' not in renderer:
                    continue
                tag, _ = g.attribute(renderer[selector + '_attribute'])
                result = renderer_groups.visibility_filter(g, result, tag, renderer[selector + '_value'], label)
            if renderer.get('position_attribute'):
                position_value, _ = g.attribute(renderer['position_attribute'])
                set_position = g.node('GeometryNodeSetPosition', 'Renderer position')
                g.put(set_position.inputs['Geometry'], result)
                g.put(set_position.inputs['Position'], position_value)
                result = set_position.outputs['Geometry']
            if kind == 'sprite' and renderer.get('color_attribute'):
                color, _ = g.attribute(renderer['color_attribute'])
                store = g.node('GeometryNodeStoreNamedAttribute', 'Sprite bound color')
                store.data_type = 'FLOAT_COLOR'
                store.domain = 'POINT'
                store.inputs['Name'].default_value = 'niagara_sprite_color'
                g.put(store.inputs['Geometry'], result)
                g.put(store.inputs['Value'], color)
                result = store.outputs['Geometry']
            if kind == 'points' and renderer.get('radius_attribute'):
                radius = g.node('GeometryNodeSetPointRadius')
                g.put(radius.inputs['Points'], result)
                value, _ = g.attribute(renderer['radius_attribute'])
                g.put(radius.inputs['Radius'], value)
                result = radius.outputs['Points']
            sprite_tangents = kind == 'sprite' and camera is not None and (
                facing == 'custom' or facing == 'camera_position' and not renderer.get('alignment_velocity_attribute'))
            sprite_camera_vector = None
            if camera is not None and renderer.get('camera_offset_attribute'):
                camera_offset_info = g.node('GeometryNodeObjectInfo', 'Camera offset target')
                camera_offset_info.transform_space = 'RELATIVE'
                camera_offset_info.inputs['Object'].default_value = camera
                offset_value, _ = g.attribute(renderer['camera_offset_attribute'])
                result, captured_camera_vector = renderer_groups.camera_offset(
                    g, result, camera_offset_info.outputs['Location'], offset_value)
                if sprite_tangents and facing == 'camera_position':
                    sprite_camera_vector = captured_camera_vector
            if kind in ('mesh', 'sprite'):
                instance = g.node('GeometryNodeInstanceOnPoints')
                g.put(instance.inputs['Points'], result)
            if kind == 'mesh':
                info = g.node('GeometryNodeObjectInfo')
                info.inputs['Object'].default_value = source
                mesh_geometry = info.outputs['Geometry']
                for slot, name in renderer.get('material_overrides', {}).items():
                    material_index = g.node('GeometryNodeInputMaterialIndex')
                    compare = g.node('FunctionNodeCompare')
                    compare.data_type = 'INT'
                    compare.operation = 'EQUAL'
                    g.put(compare.inputs['A'], material_index.outputs['Material Index'])
                    compare.inputs['B'].default_value = int(slot)
                    replacement = g.node('GeometryNodeSetMaterial', 'Mesh material override ' + slot)
                    g.put(replacement.inputs['Geometry'], mesh_geometry)
                    g.put(replacement.inputs['Selection'], compare.outputs['Result'])
                    replacement.inputs['Material'].default_value = bpy.data.materials[name]
                    mesh_geometry = replacement.outputs['Geometry']
                if 'vab_animation' in renderer:
                    mesh_geometry = vab_animation.store_vertex_id(g, mesh_geometry, renderer['vab_animation'].get('rotate_normals', False))
                g.put(instance.inputs['Instance'], mesh_geometry)
                if scale := renderer.get('scale_attribute'):
                    g.put(instance.inputs['Scale'], g.attribute(scale)[0])
                rotation = renderer.get('rotation_attribute')
                orientation = g.attribute(rotation)[0] if rotation else None
                locked_axis = renderer.get('locked_axis')
                locked_axis_space = renderer.get('locked_axis_space', 'simulation')
                if facing == 'velocity':
                    velocity, _ = g.attribute(renderer['alignment_velocity_attribute'])
                    orientation = _mesh_facing_rotation(
                        g, velocity, orientation, locked_axis=locked_axis, locked_axis_space=locked_axis_space)
                elif facing in {'camera_position', 'camera_plane'}:
                    camera_info = g.node('GeometryNodeObjectInfo', 'Mesh facing camera')
                    camera_info.transform_space = 'RELATIVE'
                    camera_info.inputs['Object'].default_value = camera
                    if facing == 'camera_plane':
                        camera_rotation = camera_info.outputs['Rotation']
                        direction = _rotate_vector(g, (0.0, 0.0, 1.0), camera_rotation, 'Camera plane facing')
                        up = _rotate_vector(g, (0.0, 1.0, 0.0), camera_rotation, 'Camera up')
                        orientation = _mesh_facing_rotation(
                            g, direction, orientation, up,
                            locked_axis=locked_axis, locked_axis_space=locked_axis_space)
                    else:
                        position = g.node('GeometryNodeInputPosition')
                        direction = g.node('ShaderNodeVectorMath', 'Vector to camera')
                        direction.operation = 'SUBTRACT'
                        g.put(direction.inputs[0], camera_info.outputs['Location'])
                        g.put(direction.inputs[1], position.outputs['Position'])
                        orientation = _mesh_facing_rotation(
                            g, direction.outputs['Vector'], orientation,
                            locked_axis=locked_axis, locked_axis_space=locked_axis_space)
                if pivot := renderer.get('mesh_pivot_attribute'):
                    result, orientation = _mesh_pivot(g, result, g.attribute(pivot)[0], orientation)
                    g.put(instance.inputs['Points'], result)
                if orientation is not None:
                    g.put(instance.inputs['Rotation'], orientation)
                result = instance.outputs['Instances']
                if 'vab_animation' in renderer:
                    result = vab_animation.deform(g, result, renderer, renderer['vab_animation'], orientation)
                if renderer.get('realize_instances'):
                    realize = g.node('GeometryNodeRealizeInstances', 'Mesh particle material attributes')
                    g.put(realize.inputs['Geometry'], result)
                    result = realize.outputs['Geometry']
            elif kind == 'sprite':
                # A unit XY quad has +Z normal. Capture the grid's per-corner UVs
                # under a conventional material-facing name before instancing.
                quad = renderer_groups.sprite_quad(g, pivot, material=material)
                g.put(instance.inputs['Instance'], quad)
                size = None
                if renderer.get('size_attribute'):
                    size, _ = g.attribute(renderer['size_attribute'])
                    if flip_x or flip_xy:
                        absolute = g.node('ShaderNodeVectorMath')
                        absolute.operation = 'ABSOLUTE'
                        g.put(absolute.inputs[0], size)
                        size = absolute.outputs['Vector']
                    if not sprite_tangents:
                        g.put(instance.inputs['Scale'], size)
                rotation = None
                if camera is not None and not sprite_tangents:
                    camera_info = g.node('GeometryNodeObjectInfo', 'Sprite camera')
                    camera_info.transform_space = 'RELATIVE'
                    camera_info.inputs['Object'].default_value = camera
                    if facing == 'camera_plane':
                        rotation = camera_info.outputs['Rotation']
                    else:
                        position = g.node('GeometryNodeInputPosition')
                        direction = g.node('ShaderNodeVectorMath')
                        direction.operation = 'SUBTRACT'
                        g.put(direction.inputs[0], camera_info.outputs['Location'])
                        g.put(direction.inputs[1], position.outputs['Position'])
                        align = g.node('FunctionNodeAlignEulerToVector')
                        align.axis = 'Z'
                        g.put(align.inputs['Vector'], direction.outputs['Vector'])
                        rotation = align.outputs['Rotation']
                if camera is not None and not sprite_tangents and renderer.get('alignment_velocity_attribute'):
                    velocity, _ = g.attribute(renderer['alignment_velocity_attribute'])
                    rotation, size = renderer_groups.sprite_velocity_align(
                        g, velocity, direction.outputs['Vector'], size)
                    g.put(instance.inputs['Scale'], size)
                if not sprite_tangents and renderer.get('rotation_attribute'):
                    spin, _ = g.attribute(renderer['rotation_attribute'])
                    rotate = g.node('FunctionNodeRotateEuler')
                    rotate.rotation_type = 'AXIS_ANGLE'
                    rotate.space = 'LOCAL'
                    rotate.inputs['Axis'].default_value = (0.0, 0.0, 1.0)
                    if rotation is not None:
                        g.put(rotate.inputs['Rotation'], rotation)
                    g.put(rotate.inputs['Angle'], spin)
                    rotation = rotate.outputs['Rotation']
                if rotation is not None:
                    g.put(instance.inputs['Rotation'], rotation)
                if flip_x or flip_xy:
                    original_size, _ = g.attribute(renderer['size_attribute'])
                    separate = g.node('ShaderNodeSeparateXYZ')
                    g.put(separate.inputs['Vector'], original_size)
                    signs = []
                    for axis in ('X', 'Y') if flip_xy else ('X',):
                        negative = g.node('FunctionNodeCompare')
                        negative.data_type = 'FLOAT'
                        negative.operation = 'LESS_THAN'
                        g.put(negative.inputs[0], separate.outputs[axis])
                        negative.inputs[1].default_value = 0.0
                        positive = g.node('FunctionNodeBooleanMath')
                        positive.operation = 'NOT'
                        g.put(positive.inputs[0], negative.outputs[0])
                        signs.append((positive.outputs[0], negative.outputs[0]))
                    combined = g.node('GeometryNodeJoinGeometry')
                    for x_flipped, y_flipped in ((False, False), (True, False),
                                                  (False, True), (True, True)) if flip_xy else ((False, False), (True, False)):
                        selection = signs[0][int(x_flipped)]
                        if flip_xy:
                            both = g.node('FunctionNodeBooleanMath')
                            both.operation = 'AND'
                            g.put(both.inputs[0], selection)
                            g.put(both.inputs[1], signs[1][int(y_flipped)])
                            selection = both.outputs[0]
                        branch = instance if not x_flipped and not y_flipped else g.node('GeometryNodeInstanceOnPoints')
                        if branch != instance:
                            flipped_quad = renderer_groups.sprite_quad(
                                g, pivot, flip_u=x_flipped, flip_v=y_flipped, material=material)
                            g.put(branch.inputs['Points'], result)
                            g.put(branch.inputs['Instance'], flipped_quad)
                            if not sprite_tangents:
                                g.put(branch.inputs['Scale'], size)
                            if rotation is not None:
                                g.put(branch.inputs['Rotation'], rotation)
                        g.put(branch.inputs['Selection'], selection)
                        g.put(combined.inputs['Geometry'], branch.outputs['Instances'])
                    result = combined.outputs['Geometry']
                else:
                    result = instance.outputs['Instances']
                if sprite_tangents:
                    result = _sprite_tangent_transform(g, result, camera, renderer, size, sprite_camera_vector)
                if (renderer.get('subimage_size') is not None or renderer.get('uv_scale_attribute')
                        or renderer.get('realize_instances') or renderer.get('color_attribute')):
                    # Realize so particle attributes are available on the mesh.
                    realize = g.node('GeometryNodeRealizeInstances', 'Sprite vertices')
                    g.put(realize.inputs['Geometry'], result)
                    result = realize.outputs['Geometry']
                if renderer.get('uv_scale_attribute'):
                    scale, _ = g.attribute(renderer['uv_scale_attribute'])
                    result = renderer_groups.sprite_uv_scale(g, result, scale)
                if renderer.get('subimage_size') is not None:
                    index, _ = g.attribute(renderer['subimage_attribute'])
                    columns, rows = renderer['subimage_size']
                    result = renderer_groups.sprite_subimage_uv(
                        g, result, index, columns, rows, blend=renderer.get('subimage_blend', False))
            if kind == 'ribbon':
                result = ribbon.build(g, result, renderer, camera, material)
            if kind == 'light':
                template = point_light.create_template(name, renderer)
                lights.append(template)
                result = point_light.instance(g, result, template, renderer)
            if kind == 'fog_probe':
                result = fog_probe.build(g, result, renderer)
            if kind == 'none':
                result = g.node('GeometryNodeJoinGeometry', 'Simulation only').outputs['Geometry']
            rendered.append(result)
        if len(rendered) == 1:
            result = rendered[0]
        else:
            joined_renderers = g.node('GeometryNodeJoinGeometry', 'Join renderers')
            for branch in rendered:
                g.put(joined_renderers.inputs['Geometry'], branch)
            result = joined_renderers.outputs['Geometry']
        if export_particles:
            result = particle_read.export_buffer(g, result, sim_out.outputs['Geometry'])
        if location_events is not None:
            result = event_transport.export_events(g, result, sim_out.outputs['Location Events'])
        g.put(group_out.inputs['Geometry'], result)
        local_holders = {
            'Vector Field: ' + slot: value[0] for slot, value in holders.items()
        } | {
            'Shader Buffer: ' + slot: value[0] for slot, value in buffer_holders.items()
        } | {
            'Wind Texture: ' + slot: value[0] for slot, value in wind_holders.items() if value[0] is not None
        }
        template = EmitterTemplate.build(
            tree, group_in, bindings, local_holders, owner_socket, start_socket, active_socket,
            user_param_specs=user_param_specs, user_sockets=user_sockets, default_inputs=default_inputs,
        )
        # Attach only after wiring the modifier graph and its zone sockets.
        template.bind(
            obj, bindings | local_holders, owner, activation_frame,
            {socket.identifier: scene_collections[label] for label, socket in scene_sockets.items()},
            user_overrides=user_overrides,
        )
        if light_templates is not None:
            light_templates.extend(lights)
        if templates is not None:
            templates[key] = template
        return obj
    except Exception:
        vector_field.remove_holders(item[0] for item in holders.values())
        indexed_buffer.remove_holders(buffer_holders)
        vector_field.remove_holders(wind.holder_objects(wind_holders))
        remove_emitter(obj)
        remove_new_node_groups(prior_groups)
        point_light.remove_unused(lights)
        raise

