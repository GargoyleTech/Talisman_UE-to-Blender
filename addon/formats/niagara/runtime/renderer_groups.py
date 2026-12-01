"""Shared, versioned Geometry Nodes groups for Niagara scheduling and rendering."""

import math

from .node_groups import arrange_group, get_or_create_shared_group


def _socket(group, name, in_out, socket_type, default=None):
    socket = group.interface.new_socket(name=name, in_out=in_out, socket_type=socket_type)
    if default is not None and in_out == 'INPUT':
        socket.default_value = default
    return socket


def _rotate_vector(g, vector, rotation, label):
    node = g.node('FunctionNodeRotateVector', label)
    g.put(node.inputs['Vector'], vector)
    g.put(node.inputs['Rotation'], rotation)
    return node.outputs['Vector']


def _emitter_world_up(g):
    self_object = g.node('GeometryNodeSelfObject')
    info = g.node('GeometryNodeObjectInfo', 'Emitter world rotation')
    info.transform_space = 'ORIGINAL'
    g.put(info.inputs['Object'], self_object.outputs['Self Object'])
    inverse = g.node('FunctionNodeInvertRotation', 'World up in emitter space')
    g.put(inverse.inputs['Rotation'], info.outputs['Rotation'])
    return _rotate_vector(g, (0.0, 0.0, 1.0), inverse.outputs['Rotation'], 'World up')


def _build_group(graph_cls, base_name, sockets, build_fn, *, version=1):
    def build(group):
        for name, in_out, socket_type, default in sockets:
            _socket(group, name, in_out, socket_type, default)
        inner = graph_cls(group, {}, None)
        source = inner.node('NodeGroupInput')
        sink = inner.node('NodeGroupOutput')
        build_fn(inner, source.outputs, sink.inputs)
        arrange_group(group)

    return get_or_create_shared_group(base_name, build, version=version)


def visibility_filter(graph, geometry, tag, value, label):
    """Filter out points whose integer tag differs from value."""
    group = _build_group(
        type(graph),
        'Niagara Renderer Visibility Filter',
        (
            ('Geometry', 'INPUT', 'NodeSocketGeometry', None),
            ('Tag', 'INPUT', 'NodeSocketInt', 0),
            ('Value', 'INPUT', 'NodeSocketInt', 0),
            ('Geometry', 'OUTPUT', 'NodeSocketGeometry', None),
        ),
        _build_visibility_filter,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', label)
    node.node_tree = group
    graph.put(node.inputs['Geometry'], geometry)
    graph.put(node.inputs['Tag'], tag)
    graph.put(node.inputs['Value'], value)
    return node.outputs['Geometry']


def _build_visibility_filter(g, source, sink):
    compare = g.node('FunctionNodeCompare', 'Renderer filter')
    compare.data_type = 'INT'
    compare.operation = 'NOT_EQUAL'
    a, b = [s for s in compare.inputs if s.enabled]
    g.put(a, source['Tag'])
    g.put(b, source['Value'])
    hide = g.node('GeometryNodeDeleteGeometry', 'Hide particles on this renderer')
    hide.domain = 'POINT'
    g.put(hide.inputs['Geometry'], source['Geometry'])
    g.put(hide.inputs['Selection'], compare.outputs['Result'])
    g.put(sink['Geometry'], hide.outputs['Geometry'])


def camera_offset(graph, geometry, camera_location, offset_value):
    """Offset particles toward camera and return (geometry, pre-offset camera vector)."""
    group = _build_group(
        type(graph),
        'Niagara Renderer Camera Offset',
        (
            ('Geometry', 'INPUT', 'NodeSocketGeometry', None),
            ('Camera Location', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 0.0)),
            ('Offset', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Geometry', 'OUTPUT', 'NodeSocketGeometry', None),
            ('Camera Vector', 'OUTPUT', 'NodeSocketVector', None),
        ),
        _build_camera_offset,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Renderer camera offset')
    node.node_tree = group
    graph.put(node.inputs['Geometry'], geometry)
    graph.put(node.inputs['Camera Location'], camera_location)
    graph.put(node.inputs['Offset'], offset_value)
    return node.outputs['Geometry'], node.outputs['Camera Vector']


def _build_camera_offset(g, source, sink):
    pos = g.node('GeometryNodeInputPosition').outputs['Position']
    direction = g.vector_math('SUBTRACT', source['Camera Location'], pos)
    capture = g.node('GeometryNodeCaptureAttribute', 'Camera direction before offset')
    capture.domain = 'POINT'
    capture.capture_items.new('VECTOR', 'Camera Vector')
    g.put(capture.inputs['Geometry'], source['Geometry'])
    g.put(capture.inputs['Camera Vector'], direction)
    offset = g.vector_math('SCALE', g.vector_math('NORMALIZE', direction), source['Offset'])
    move = g.node('GeometryNodeSetPosition', 'Renderer camera offset')
    g.put(move.inputs['Geometry'], capture.outputs['Geometry'])
    g.put(move.inputs['Offset'], offset)
    g.put(sink['Geometry'], move.outputs['Geometry'])
    g.put(sink['Camera Vector'], capture.outputs['Camera Vector'])


def mesh_facing_rotation(graph, direction, orientation=None, camera_up=None, *,
                         locked_axis=None, locked_axis_space='simulation'):
    """Compute mesh facing rotation using shared versioned facing basis groups."""
    if locked_axis is not None:
        lx, ly, lz = (float(v) for v in locked_axis)
        length = math.sqrt(lx * lx + ly * ly + lz * lz)
        axis = (lx / length, ly / length, lz / length)
        group = _build_group(
            type(graph),
            'Niagara Mesh Locked Axis Basis',
            (
                ('Direction', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
                ('Locked Axis', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
                ('World Space', 'INPUT', 'NodeSocketBool', False),
                ('Orientation', 'INPUT', 'NodeSocketRotation', (0.0, 0.0, 0.0)),
                ('Apply Orientation', 'INPUT', 'NodeSocketBool', False),
                ('Rotation', 'OUTPUT', 'NodeSocketRotation', None),
            ),
            _build_mesh_locked_axis_basis,
            version=1,
        )
        node = graph.node('GeometryNodeGroup', 'Niagara locked-axis mesh basis')
        node.node_tree = group
        graph.put(node.inputs['Direction'], direction)
        graph.put(node.inputs['Locked Axis'], axis)
        graph.put(node.inputs['World Space'], locked_axis_space == 'world')
        if orientation is not None:
            graph.put(node.inputs['Orientation'], orientation)
            graph.put(node.inputs['Apply Orientation'], True)
        return node.outputs['Rotation']

    group = _build_group(
        type(graph),
        'Niagara Mesh Facing Basis',
        (
            ('Direction', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
            ('Camera Up', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
            ('Use Camera Up', 'INPUT', 'NodeSocketBool', False),
            ('Orientation', 'INPUT', 'NodeSocketRotation', (0.0, 0.0, 0.0)),
            ('Apply Orientation', 'INPUT', 'NodeSocketBool', False),
            ('Rotation', 'OUTPUT', 'NodeSocketRotation', None),
        ),
        _build_mesh_facing_basis,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Niagara mesh facing basis')
    node.node_tree = group
    graph.put(node.inputs['Direction'], direction)
    if camera_up is not None:
        graph.put(node.inputs['Camera Up'], camera_up)
        graph.put(node.inputs['Use Camera Up'], True)
    if orientation is not None:
        graph.put(node.inputs['Orientation'], orientation)
        graph.put(node.inputs['Apply Orientation'], True)
    return node.outputs['Rotation']


def _apply_optional_orientation(g, basis_rot, orientation, apply_flag):
    compose = g.node('FunctionNodeRotateRotation', 'Apply particle orientation in facing space')
    compose.rotation_space = 'LOCAL'
    g.put(compose.inputs['Rotation'], basis_rot)
    g.put(compose.inputs['Rotate By'], orientation)
    return g.switch('ROTATION', apply_flag, compose.outputs['Rotation'], basis_rot)


def _build_mesh_facing_basis(g, source, sink):
    vector = g.vector_math
    world_z = (0.0, 0.0, 1.0)
    has_dir = g.math('GREATER_THAN', vector('LENGTH', source['Direction']), 0.0)
    x_axis = g.switch('VECTOR', has_dir, vector('NORMALIZE', source['Direction']), world_z)
    split = g.node('ShaderNodeSeparateXYZ')
    g.put(split.inputs[0], x_axis)
    dz = split.outputs['Z']
    near_vertical = g.math('GREATER_THAN', g.math('ABSOLUTE', dz), 0.99)
    alternate = g.node('ShaderNodeCombineXYZ')
    g.put(alternate.inputs['X'], g.math('MULTIPLY', g.math('SIGN', dz), -1.0))
    auto_ref = g.switch('VECTOR', near_vertical, alternate.outputs[0], world_z)
    reference = g.switch('VECTOR', source['Use Camera Up'], source['Camera Up'], auto_ref)
    y_axis = vector('CROSS_PRODUCT', reference, x_axis)
    axes = g.node('FunctionNodeAxesToRotation', 'Niagara mesh facing basis')
    axes.primary_axis = 'X'
    axes.secondary_axis = 'Y'
    g.put(axes.inputs['Primary Axis'], x_axis)
    g.put(axes.inputs['Secondary Axis'], y_axis)
    result = _apply_optional_orientation(g, axes.outputs['Rotation'],
                                         source['Orientation'], source['Apply Orientation'])
    g.put(sink['Rotation'], result)


def _build_mesh_locked_axis_basis(g, source, sink):
    vector = g.vector_math
    world_z = (0.0, 0.0, 1.0)
    has_dir = g.math('GREATER_THAN', vector('LENGTH', source['Direction']), 0.0)
    facing_dir = g.switch('VECTOR', has_dir, vector('NORMALIZE', source['Direction']), world_z)
    local_z = vector('NORMALIZE', source['Locked Axis'])
    self_object = g.node('GeometryNodeSelfObject')
    self_info = g.node('GeometryNodeObjectInfo', 'Emitter world rotation')
    self_info.transform_space = 'ORIGINAL'
    g.put(self_info.inputs['Object'], self_object.outputs['Self Object'])
    inverse = g.node('FunctionNodeInvertRotation', 'World locked axis in emitter space')
    g.put(inverse.inputs['Rotation'], self_info.outputs['Rotation'])
    world_z_axis = vector('NORMALIZE', _rotate_vector(g, local_z, inverse.outputs['Rotation'], 'Locked axis'))
    z_axis = g.switch('VECTOR', source['World Space'], world_z_axis, local_z)
    dot_val = g.math('ABSOLUTE', vector('DOT_PRODUCT', facing_dir, z_axis))
    too_close = g.math('GREATER_THAN', dot_val, 0.99)
    split_z = g.node('ShaderNodeSeparateXYZ')
    g.put(split_z.inputs[0], z_axis)
    z_vertical = g.math('GREATER_THAN', g.math('ABSOLUTE', split_z.outputs['Z']), 0.99)
    fallback = g.switch('VECTOR', z_vertical, (1.0, 0.0, 0.0), world_z)
    safe_facing = g.switch('VECTOR', too_close, fallback, facing_dir)
    y_axis = vector('NORMALIZE', vector('CROSS_PRODUCT', z_axis, safe_facing))
    axes = g.node('FunctionNodeAxesToRotation', 'Niagara locked-axis mesh basis')
    axes.primary_axis = 'Z'
    axes.secondary_axis = 'Y'
    g.put(axes.inputs['Primary Axis'], z_axis)
    g.put(axes.inputs['Secondary Axis'], y_axis)
    result = _apply_optional_orientation(g, axes.outputs['Rotation'],
                                         source['Orientation'], source['Apply Orientation'])
    g.put(sink['Rotation'], result)


def mesh_pivot(graph, points, offset, orientation):
    """Apply mesh pivot offset, rotating by pre-pivot orientation if supplied."""
    group = _build_group(
        type(graph),
        'Niagara Mesh Pivot Offset',
        (
            ('Points', 'INPUT', 'NodeSocketGeometry', None),
            ('Offset', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 0.0)),
            ('Orientation', 'INPUT', 'NodeSocketRotation', (0.0, 0.0, 0.0)),
            ('Has Orientation', 'INPUT', 'NodeSocketBool', False),
            ('Points', 'OUTPUT', 'NodeSocketGeometry', None),
            ('Orientation', 'OUTPUT', 'NodeSocketRotation', None),
        ),
        _build_mesh_pivot,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Mesh pivot offset')
    node.node_tree = group
    graph.put(node.inputs['Points'], points)
    graph.put(node.inputs['Offset'], offset)
    if orientation is not None:
        graph.put(node.inputs['Orientation'], orientation)
        graph.put(node.inputs['Has Orientation'], True)
    return node.outputs['Points'], (node.outputs['Orientation'] if orientation is not None else None)


def _build_mesh_pivot(g, source, sink):
    capture = g.node('GeometryNodeCaptureAttribute', 'Pre-pivot orientation')
    capture.domain = 'POINT'
    capture.capture_items.new('ROTATION', 'Facing')
    g.put(capture.inputs['Geometry'], source['Points'])
    g.put(capture.inputs['Facing'], source['Orientation'])
    rotated = _rotate_vector(g, source['Offset'], capture.outputs['Facing'], 'Rotate mesh pivot')
    offset = g.switch('VECTOR', source['Has Orientation'], rotated, source['Offset'])
    move = g.node('GeometryNodeSetPosition', 'Mesh pivot offset')
    g.put(move.inputs['Geometry'], capture.outputs['Geometry'])
    g.put(move.inputs['Offset'], offset)
    g.put(sink['Points'], move.outputs['Geometry'])
    g.put(sink['Orientation'], capture.outputs['Facing'])


def sprite_quad(graph, pivot=(0.5, 0.5), *, flip_u=False, flip_v=False, material=None):
    """Build a unit XY sprite quad with UVMap, optional UV flips, pivot, and material."""
    group = _build_group(
        type(graph),
        'Niagara Sprite Quad',
        (
            ('Pivot UV', 'INPUT', 'NodeSocketVector', (0.5, 0.5, 0.0)),
            ('Flip U', 'INPUT', 'NodeSocketBool', False),
            ('Flip V', 'INPUT', 'NodeSocketBool', False),
            ('Geometry', 'OUTPUT', 'NodeSocketGeometry', None),
        ),
        _build_sprite_quad,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Sprite quad')
    node.node_tree = group
    graph.put(node.inputs['Pivot UV'], (float(pivot[0]), float(pivot[1]), 0.0))
    graph.put(node.inputs['Flip U'], bool(flip_u))
    graph.put(node.inputs['Flip V'], bool(flip_v))
    quad = node.outputs['Geometry']
    if material is not None:
        set_material = graph.node('GeometryNodeSetMaterial')
        graph.put(set_material.inputs['Geometry'], quad)
        set_material.inputs['Material'].default_value = material
        quad = set_material.outputs['Geometry']
    return quad


def _build_sprite_quad(g, source, sink):
    grid = g.node('GeometryNodeMeshGrid', 'Sprite quad')
    grid.inputs['Vertices X'].default_value = 2
    grid.inputs['Vertices Y'].default_value = 2
    uv_parts = g.node('ShaderNodeSeparateXYZ')
    g.put(uv_parts.inputs['Vector'], grid.outputs['UV Map'])
    u = g.switch('FLOAT', source['Flip U'], g.math('SUBTRACT', 1.0, uv_parts.outputs['X']), uv_parts.outputs['X'])
    v = g.switch('FLOAT', source['Flip V'], g.math('SUBTRACT', 1.0, uv_parts.outputs['Y']), uv_parts.outputs['Y'])
    uv_combine = g.node('ShaderNodeCombineXYZ')
    g.put(uv_combine.inputs['X'], u)
    g.put(uv_combine.inputs['Y'], v)
    uv = g.node('GeometryNodeStoreNamedAttribute', 'Sprite UVMap')
    uv.data_type = 'FLOAT2'
    uv.domain = 'CORNER'
    uv.inputs['Name'].default_value = 'UVMap'
    g.put(uv.inputs['Geometry'], grid.outputs['Mesh'])
    g.put(uv.inputs['Value'], uv_combine.outputs['Vector'])
    pivot_parts = g.node('ShaderNodeSeparateXYZ')
    g.put(pivot_parts.inputs['Vector'], source['Pivot UV'])
    translation = g.node('ShaderNodeCombineXYZ')
    g.put(translation.inputs['X'], g.math('SUBTRACT', 0.5, pivot_parts.outputs['X']))
    g.put(translation.inputs['Y'], g.math('SUBTRACT', pivot_parts.outputs['Y'], 0.5))
    transform = g.node('GeometryNodeTransform', 'Sprite pivot')
    g.put(transform.inputs['Geometry'], uv.outputs['Geometry'])
    g.put(transform.inputs['Translation'], translation.outputs['Vector'])
    g.put(sink['Geometry'], transform.outputs['Geometry'])


def sprite_tangent_transform(graph, instances, facing, reference, *, facing_epsilon=1e-6,
                             use_world_up=False, normalize_reference=False,
                             fallback_up=False, spin=None, size=None):
    """Build and apply the Niagara sprite tangent transform matrix."""
    group = _build_group(
        type(graph),
        'Niagara Sprite Tangent Transform',
        (
            ('Instances', 'INPUT', 'NodeSocketGeometry', None),
            ('Facing', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
            ('Facing Epsilon', 'INPUT', 'NodeSocketFloat', 1e-6),
            ('Reference', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
            ('Use World Up', 'INPUT', 'NodeSocketBool', False),
            ('Normalize Reference', 'INPUT', 'NodeSocketBool', False),
            ('Fallback Up', 'INPUT', 'NodeSocketBool', False),
            ('Spin', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Apply Spin', 'INPUT', 'NodeSocketBool', False),
            ('Size', 'INPUT', 'NodeSocketVector', (1.0, 1.0, 1.0)),
            ('Apply Size', 'INPUT', 'NodeSocketBool', False),
            ('Instances', 'OUTPUT', 'NodeSocketGeometry', None),
        ),
        _build_sprite_tangent_transform,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Apply sprite tangent basis')
    node.node_tree = group
    graph.put(node.inputs['Instances'], instances)
    graph.put(node.inputs['Facing'], facing)
    graph.put(node.inputs['Facing Epsilon'], facing_epsilon)
    if reference is not None:
        graph.put(node.inputs['Reference'], reference)
    graph.put(node.inputs['Use World Up'], bool(use_world_up))
    graph.put(node.inputs['Normalize Reference'], bool(normalize_reference))
    graph.put(node.inputs['Fallback Up'], bool(fallback_up))
    if spin is not None:
        graph.put(node.inputs['Spin'], spin)
        graph.put(node.inputs['Apply Spin'], True)
    if size is not None:
        graph.put(node.inputs['Size'], size)
        graph.put(node.inputs['Apply Size'], True)
    return node.outputs['Instances']


def _build_sprite_tangent_transform(g, source, sink):
    vector = g.vector_math

    def safe_normalize(value, length, epsilon=1e-6):
        return vector('SCALE', value, g.math('DIVIDE', 1.0, g.math('MAXIMUM', length, epsilon)))

    position = g.node('GeometryNodeInputPosition').outputs['Position']
    normal = safe_normalize(source['Facing'], vector('LENGTH', source['Facing']), source['Facing Epsilon'])
    world_up = _emitter_world_up(g)
    raw_ref = source['Reference']
    ref_len = vector('LENGTH', raw_ref)
    norm_ref = safe_normalize(raw_ref, ref_len, 1e-6)
    fallback_ref = g.switch('VECTOR', g.math('GREATER_THAN', ref_len, 1e-6), norm_ref, (0.0, 0.0, 1.0))
    processed_ref = g.switch('VECTOR', source['Fallback Up'], fallback_ref, norm_ref)
    chosen_ref = g.switch('VECTOR', source['Normalize Reference'], processed_ref, raw_ref)
    reference = g.switch('VECTOR', source['Use World Up'], world_up, chosen_ref)

    raw_right = vector('CROSS_PRODUCT', reference, normal)
    right = safe_normalize(raw_right, vector('LENGTH', raw_right), 1e-6)
    up = vector('CROSS_PRODUCT', normal, right)

    sin_val = g.math('SINE', source['Spin'])
    cos_val = g.math('COSINE', source['Spin'])
    spun_right = vector('ADD', vector('SCALE', right, cos_val), vector('SCALE', up, sin_val))
    spun_up = vector('SUBTRACT', vector('SCALE', up, cos_val), vector('SCALE', right, sin_val))
    right = g.switch('VECTOR', source['Apply Spin'], spun_right, right)
    up = g.switch('VECTOR', source['Apply Spin'], spun_up, up)

    dimensions = g.node('ShaderNodeSeparateXYZ', 'Sprite dimensions')
    g.put(dimensions.inputs[0], source['Size'])
    scaled_right = vector('SCALE', right, dimensions.outputs['X'])
    scaled_up = vector('SCALE', up, dimensions.outputs['Y'])
    right = g.switch('VECTOR', source['Apply Size'], scaled_right, right)
    up = g.switch('VECTOR', source['Apply Size'], scaled_up, up)

    matrix = g.node('FunctionNodeCombineMatrix', 'Niagara sprite tangent basis')
    for column, value in enumerate((right, up, normal, position), start=1):
        split = g.node('ShaderNodeSeparateXYZ')
        g.put(split.inputs[0], value)
        for row, axis in enumerate('XYZ', start=1):
            g.put(matrix.inputs[f'Column {column} Row {row}'], split.outputs[axis])
        matrix.inputs[f'Column {column} Row 4'].default_value = float(column == 4)
    transform = g.node('GeometryNodeSetInstanceTransform', 'Apply sprite tangent basis')
    g.put(transform.inputs['Instances'], source['Instances'])
    g.put(transform.inputs['Transform'], matrix.outputs['Matrix'])
    g.put(sink['Instances'], transform.outputs['Instances'])


def sprite_velocity_align(graph, velocity, camera_direction, size=None):
    """Compute velocity-aligned sprite rotation and scale."""
    group = _build_group(
        type(graph),
        'Niagara Sprite Velocity Align',
        (
            ('Velocity', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 0.0)),
            ('Camera Direction', 'INPUT', 'NodeSocketVector', (0.0, 0.0, 1.0)),
            ('Size', 'INPUT', 'NodeSocketVector', (1.0, 1.0, 1.0)),
            ('Has Size', 'INPUT', 'NodeSocketBool', False),
            ('Rotation', 'OUTPUT', 'NodeSocketRotation', None),
            ('Scale', 'OUTPUT', 'NodeSocketVector', None),
        ),
        _build_sprite_velocity_align,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Velocity aligned sprite')
    node.node_tree = group
    graph.put(node.inputs['Velocity'], velocity)
    graph.put(node.inputs['Camera Direction'], camera_direction)
    if size is not None:
        graph.put(node.inputs['Size'], size)
        graph.put(node.inputs['Has Size'], True)
    return node.outputs['Rotation'], node.outputs['Scale']


def _build_sprite_velocity_align(g, source, sink):
    vector = g.vector_math
    velocity = source['Velocity']
    speed = vector('LENGTH', velocity)
    up_length = g.math('MINIMUM', 1.0, g.math('DIVIDE', speed, 1e-6))
    up = vector('SCALE', velocity, g.math('DIVIDE', 1.0, g.math('MAXIMUM', speed, 1e-6)))
    camera_dir = vector('NORMALIZE', source['Camera Direction'])
    right = vector('CROSS_PRODUCT', up, camera_dir)
    right_length = vector('LENGTH', right)
    right_scale = g.math('MINIMUM', 1.0, g.math('DIVIDE', right_length, 1e-6))

    align_up = g.node('FunctionNodeAlignEulerToVector', 'Velocity aligned up')
    align_up.axis = 'Y'
    g.put(align_up.inputs['Vector'], up)
    align_right = g.node('FunctionNodeAlignEulerToVector', 'Velocity aligned right')
    align_right.axis = 'X'
    align_right.pivot_axis = 'Y'
    g.put(align_right.inputs['Rotation'], align_up.outputs['Rotation'])
    g.put(align_right.inputs['Vector'], right)

    basis_scale = g.node('ShaderNodeCombineXYZ')
    g.put(basis_scale.inputs['X'], right_scale)
    g.put(basis_scale.inputs['Y'], up_length)
    basis_scale.inputs['Z'].default_value = 1.0
    scaled = vector('MULTIPLY', source['Size'], basis_scale.outputs['Vector'])
    scale = g.switch('VECTOR', source['Has Size'], scaled, basis_scale.outputs['Vector'])
    g.put(sink['Rotation'], align_right.outputs['Rotation'])
    g.put(sink['Scale'], scale)


def sprite_uv_scale(graph, geometry, uv_scale):
    """Scale realized sprite UVMap around (0.5, 0.5)."""
    group = _build_group(
        type(graph),
        'Niagara Sprite UV Scale',
        (
            ('Geometry', 'INPUT', 'NodeSocketGeometry', None),
            ('UV Scale', 'INPUT', 'NodeSocketVector', (1.0, 1.0, 1.0)),
            ('Geometry', 'OUTPUT', 'NodeSocketGeometry', None),
        ),
        _build_sprite_uv_scale,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Scaled sprite UVMap')
    node.node_tree = group
    graph.put(node.inputs['Geometry'], geometry)
    graph.put(node.inputs['UV Scale'], uv_scale)
    return node.outputs['Geometry']


def _build_sprite_uv_scale(g, source, sink):
    uv = g.node('GeometryNodeInputNamedAttribute', 'Sprite base UVMap')
    uv.data_type = 'FLOAT_VECTOR'
    uv.inputs['Name'].default_value = 'UVMap'
    centered = g.vector_math('SUBTRACT', uv.outputs['Attribute'], (0.5, 0.5, 0.0))
    scaled = g.vector_math('MULTIPLY', centered, source['UV Scale'])
    recentered = g.vector_math('ADD', scaled, (0.5, 0.5, 0.0))
    uv_store = g.node('GeometryNodeStoreNamedAttribute', 'Scaled sprite UVMap')
    uv_store.data_type = 'FLOAT2'
    uv_store.domain = 'CORNER'
    uv_store.inputs['Name'].default_value = 'UVMap'
    g.put(uv_store.inputs['Geometry'], source['Geometry'])
    g.put(uv_store.inputs['Value'], recentered)
    g.put(sink['Geometry'], uv_store.outputs['Geometry'])


def sprite_subimage_uv(graph, geometry, subimage, columns, rows, *, blend=False):
    """Remap realized sprite UVMap into a subimage atlas, with optional blend attributes."""
    group = _build_group(
        type(graph),
        'Niagara Sprite Subimage UV',
        (
            ('Geometry', 'INPUT', 'NodeSocketGeometry', None),
            ('Subimage', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Columns', 'INPUT', 'NodeSocketInt', 1),
            ('Rows', 'INPUT', 'NodeSocketInt', 1),
            ('Blend', 'INPUT', 'NodeSocketBool', False),
            ('Geometry', 'OUTPUT', 'NodeSocketGeometry', None),
        ),
        _build_sprite_subimage_uv,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Sprite atlas UV')
    node.node_tree = group
    graph.put(node.inputs['Geometry'], geometry)
    graph.put(node.inputs['Subimage'], subimage)
    graph.put(node.inputs['Columns'], int(columns))
    graph.put(node.inputs['Rows'], int(rows))
    graph.put(node.inputs['Blend'], bool(blend))
    return node.outputs['Geometry']


def _build_sprite_subimage_uv(g, source, sink):
    index = source['Subimage']
    base = g.math('FLOOR', index)
    columns = source['Columns']
    rows = source['Rows']
    uv_attr = g.node('GeometryNodeInputNamedAttribute', 'Sprite base UVMap')
    uv_attr.data_type = 'FLOAT_VECTOR'
    uv_attr.inputs['Name'].default_value = 'UVMap'
    uv_parts = g.node('ShaderNodeSeparateXYZ')
    g.put(uv_parts.inputs['Vector'], uv_attr.outputs['Attribute'])

    def atlas_uv(tile):
        col = g.math('FLOORED_MODULO', tile, columns)
        row = g.math('FLOOR', g.math('DIVIDE', tile, columns))
        coords = g.node('ShaderNodeCombineXYZ')
        g.put(coords.inputs['X'], g.math('DIVIDE', g.math('ADD', col, uv_parts.outputs['X']), columns))
        top_down = g.math('SUBTRACT', g.math('ADD', row, 1.0), uv_parts.outputs['Y'])
        g.put(coords.inputs['Y'], g.math('SUBTRACT', 1.0, g.math('DIVIDE', top_down, rows)))
        return coords.outputs['Vector']

    next_uv = g.node('GeometryNodeStoreNamedAttribute', 'Sprite next atlas UV')
    next_uv.data_type = 'FLOAT2'
    next_uv.domain = 'CORNER'
    next_uv.inputs['Name'].default_value = 'NiagaraUVNext'
    g.put(next_uv.inputs['Geometry'], source['Geometry'])
    g.put(next_uv.inputs['Value'], atlas_uv(g.math('ADD', base, 1.0)))
    blend_store = g.node('GeometryNodeStoreNamedAttribute', 'Sprite atlas blend')
    blend_store.data_type = 'FLOAT'
    blend_store.domain = 'POINT'
    blend_store.inputs['Name'].default_value = 'NiagaraSubImageBlend'
    g.put(blend_store.inputs['Geometry'], next_uv.outputs['Geometry'])
    g.put(blend_store.inputs['Value'], g.math('SUBTRACT', index, base))
    before_atlas = g.switch('GEOMETRY', source['Blend'], blend_store.outputs['Geometry'], source['Geometry'])

    atlas_store = g.node('GeometryNodeStoreNamedAttribute', 'Sprite atlas UV')
    atlas_store.data_type = 'FLOAT2'
    atlas_store.domain = 'CORNER'
    atlas_store.inputs['Name'].default_value = 'UVMap'
    g.put(atlas_store.inputs['Geometry'], before_atlas)
    g.put(atlas_store.inputs['Value'], atlas_uv(base))
    g.put(sink['Geometry'], atlas_store.outputs['Geometry'])


def simple_spawn_schedule(graph, delta, elapsed, started, spawn_remainder, *,
                          rate, rate_start, rate_stop, burst, burst_time,
                          has_rate_start=None, has_rate_stop=None):
    """Evaluate simple rate-window + burst spawning in a shared versioned group."""
    group = _build_group(
        type(graph),
        'Niagara Simple Spawn Schedule',
        (
            ('Delta Time', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Elapsed', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Started', 'INPUT', 'NodeSocketBool', False),
            ('Spawn Remainder', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Rate', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Has Rate Start', 'INPUT', 'NodeSocketBool', False),
            ('Rate Start', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Has Rate Stop', 'INPUT', 'NodeSocketBool', False),
            ('Rate Stop', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Burst Count', 'INPUT', 'NodeSocketInt', 0),
            ('Burst Time', 'INPUT', 'NodeSocketFloat', 0.0),
            ('Spawned', 'OUTPUT', 'NodeSocketFloat', None),
            ('Total', 'OUTPUT', 'NodeSocketFloat', None),
            ('Spawn Remainder', 'OUTPUT', 'NodeSocketFloat', None),
            ('Next Elapsed', 'OUTPUT', 'NodeSocketFloat', None),
        ),
        _build_simple_spawn_schedule,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Niagara spawn schedule')
    node.node_tree = group
    graph.put(node.inputs['Delta Time'], delta)
    graph.put(node.inputs['Elapsed'], elapsed)
    graph.put(node.inputs['Started'], started)
    graph.put(node.inputs['Spawn Remainder'], spawn_remainder)
    graph.put(node.inputs['Rate'], rate if hasattr(rate, 'node') else float(rate))
    use_start = bool(rate_start) if has_rate_start is None else bool(has_rate_start)
    graph.put(node.inputs['Has Rate Start'], use_start)
    graph.put(node.inputs['Rate Start'], rate_start if hasattr(rate_start, 'node') else float(rate_start))
    use_stop = (rate_stop is not None) if has_rate_stop is None else bool(has_rate_stop)
    graph.put(node.inputs['Has Rate Stop'], use_stop)
    graph.put(node.inputs['Rate Stop'], rate_stop if hasattr(rate_stop, 'node') else (0.0 if rate_stop is None else float(rate_stop)))
    graph.put(node.inputs['Burst Count'], burst if hasattr(burst, 'node') else int(burst))
    graph.put(node.inputs['Burst Time'], burst_time if hasattr(burst_time, 'node') else float(burst_time))
    return (
        node.outputs['Spawned'],
        node.outputs['Total'],
        node.outputs['Spawn Remainder'],
        node.outputs['Next Elapsed'],
    )


def _build_simple_spawn_schedule(g, source, sink):
    elapsed = source['Elapsed']
    next_elapsed = g.math('ADD', elapsed, source['Delta Time'])
    rate_this_step = source['Rate']
    started_rate = g.math('MULTIPLY', rate_this_step,
                          g.float_compare('GREATER_EQUAL', next_elapsed, source['Rate Start']))
    rate_this_step = g.switch('FLOAT', source['Has Rate Start'], started_rate, rate_this_step)
    stopped_rate = g.math('MULTIPLY', rate_this_step,
                          g.float_compare('LESS_THAN', next_elapsed, source['Rate Stop']))
    rate_this_step = g.switch('FLOAT', source['Has Rate Stop'], stopped_rate, rate_this_step)

    total = g.math('ADD', source['Spawn Remainder'], g.math('MULTIPLY', rate_this_step, source['Delta Time']))
    count = g.math('FLOOR', total)
    remainder = g.math('SUBTRACT', total, count)

    not_started = g.node('FunctionNodeBooleanMath')
    not_started.operation = 'NOT'
    g.put(not_started.inputs[0], source['Started'])

    before = g.float_compare('LESS_THAN', elapsed, source['Burst Time'])
    reached = g.float_compare('GREATER_EQUAL', next_elapsed, source['Burst Time'])
    crossing = g.node('FunctionNodeBooleanMath')
    crossing.operation = 'AND'
    g.put(crossing.inputs[0], before)
    g.put(crossing.inputs[1], reached)

    delayed = g.float_compare('GREATER_THAN', source['Burst Time'], 0.0)
    burst_trigger = g.switch('BOOLEAN', delayed, crossing.outputs[0], not_started.outputs[0])
    spawned = g.math('ADD', count, g.math('MULTIPLY', source['Burst Count'], burst_trigger))

    g.put(sink['Spawned'], spawned)
    g.put(sink['Total'], total)
    g.put(sink['Spawn Remainder'], remainder)
    g.put(sink['Next Elapsed'], next_elapsed)


def owner_basis(graph, rotation, scale=None):
    """Compute Unreal row-vector owner basis rows (scaled or unscaled)."""
    group = _build_group(
        type(graph),
        'Niagara Owner Basis',
        (
            ('Rotation', 'INPUT', 'NodeSocketRotation', (0.0, 0.0, 0.0)),
            ('Scale', 'INPUT', 'NodeSocketVector', (1.0, 1.0, 1.0)),
            ('Apply Scale', 'INPUT', 'NodeSocketBool', False),
            ('Row 0', 'OUTPUT', 'NodeSocketVector', None),
            ('Row 1', 'OUTPUT', 'NodeSocketVector', None),
            ('Row 2', 'OUTPUT', 'NodeSocketVector', None),
        ),
        _build_owner_basis,
        version=1,
    )
    node = graph.node('GeometryNodeGroup', 'Niagara owner basis' if scale is not None else 'Niagara owner basis (unscaled)')
    node.node_tree = group
    graph.put(node.inputs['Rotation'], rotation)
    if scale is not None:
        graph.put(node.inputs['Scale'], scale)
        graph.put(node.inputs['Apply Scale'], True)
    return node.outputs['Row 0'], node.outputs['Row 1'], node.outputs['Row 2']


def _build_owner_basis(g, source, sink):
    scale_parts = g.node('ShaderNodeSeparateXYZ', 'Owner scale components')
    g.put(scale_parts.inputs['Vector'], source['Scale'])
    for row, axis in enumerate('XYZ'):
        rotate = g.node('ShaderNodeVectorRotate', 'Owner basis ' + axis)
        rotate.rotation_type = 'EULER_XYZ'
        basis = [0.0, 0.0, 0.0]
        basis[row] = -1.0 if row == 1 else 1.0
        rotate.inputs['Vector'].default_value = basis
        g.put(rotate.inputs['Rotation'], source['Rotation'])
        parts = g.node('ShaderNodeSeparateXYZ')
        g.put(parts.inputs['Vector'], rotate.outputs['Vector'])
        out_vec = g.node('ShaderNodeCombineXYZ')
        for col, output_axis in enumerate('XYZ'):
            component = parts.outputs[output_axis]
            scaled = g.math('MULTIPLY', component, scale_parts.outputs[axis])
            chosen = g.switch('FLOAT', source['Apply Scale'], scaled, component)
            if col == 1:
                chosen = g.math('MULTIPLY', chosen, -1.0)
            g.put(out_vec.inputs[output_axis], chosen)
        g.put(sink[f'Row {row}'], out_vec.outputs['Vector'])
