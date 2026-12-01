"""View-dependent approximation of Unreal scene textures for Niagara previews.

Collections are interpreted in the modifier object's local Blender space. Camera
lens, render dimensions, clipping planes and emitter world transform are captured
when the graph is built; rebuild after editing them. Camera pose remains live.
"""
import math

from .node_groups import arrange_group, get_or_create_shared_group


NORMAL_CHANNELS = {"normal_x": 0, "normal_y": 1, "normal_z": 2}
CHANNELS = {"depth", "stencil", *NORMAL_CHANNELS}


class ScenePreview:
    def __init__(self, g, context, scene_geometry, stencil_geometry=None, *, emitter=None, camera=None):
        self.g = g
        scene = context.scene
        camera = camera if camera is not None else scene.camera
        if camera is None or camera.type != 'CAMERA':
            raise ValueError('Scene preview requires an active scene camera')
        data = camera.data
        if data.type != 'PERSP' or data.shift_x or data.shift_y:
            raise ValueError('Scene preview requires a centered perspective camera')
        self.width = max(1, int(scene.render.resolution_x * scene.render.resolution_percentage / 100))
        self.height = max(1, int(scene.render.resolution_y * scene.render.resolution_percentage / 100))
        frame = data.view_frame(scene=scene)
        self.hx = max(abs(v.x / v.z) for v in frame)
        self.hy = max(abs(v.y / v.z) for v in frame)
        self.near = float(data.clip_start)
        self.far = float(data.clip_end)
        if not (self.near > 0 and self.far > self.near and self.hx > 0 and self.hy > 0):
            raise ValueError('Invalid camera clipping or field of view')
        info = g.node('GeometryNodeObjectInfo', 'Scene camera (relative)')
        info.transform_space = 'RELATIVE'
        info.inputs['Object'].default_value = camera
        self.center = info.outputs['Location']
        self.right = self._rotate((1, 0, 0), info.outputs['Rotation'])
        self.up = self._rotate((0, 1, 0), info.outputs['Rotation'])
        self.forward = self._rotate((0, 0, -1), info.outputs['Rotation'])
        self.geometry = self._collection(scene_geometry, 'Opaque scene geometry')
        self.stencil = self._collection(stencil_geometry, 'Stencil geometry') if stencil_geometry is not None else None
        # A normal transforms by inverse transpose, including emitter scale.
        self.normal_matrix = emitter.matrix_world.to_3x3().inverted_safe().transposed() if emitter else None
        self._uniforms = self._make_uniforms()

    def _collection(self, socket, label):
        n = self.g.node('GeometryNodeCollectionInfo', label)
        n.transform_space = 'RELATIVE'
        self.g.put(n.inputs['Collection'], socket)
        realize = self.g.node('GeometryNodeRealizeInstances')
        self.g.put(realize.inputs['Geometry'], n.outputs['Instances'])
        return realize.outputs['Geometry']

    def _rotate(self, vector, rotation):
        n = self.g.node('FunctionNodeRotateVector')
        self.g.put(n.inputs['Vector'], vector)
        self.g.put(n.inputs['Rotation'], rotation)
        return n.outputs['Vector']

    def _v(self, op, a, b=None, scale=None):
        n = self.g.node('ShaderNodeVectorMath')
        n.operation = op
        self.g.put(n.inputs[0], a)
        if b is not None:
            self.g.put(n.inputs[1], b)
        if scale is not None:
            self.g.put(n.inputs['Scale'], scale)
        return n.outputs['Value'] if op in {'DOT_PRODUCT', 'LENGTH', 'DISTANCE'} else n.outputs['Vector']

    def _components(self, vector):
        n = self.g.node('ShaderNodeSeparateXYZ')
        self.g.put(n.inputs[0], vector)
        return [n.outputs[k] for k in 'XYZ']

    def _combine(self, xyz):
        n = self.g.node('ShaderNodeCombineXYZ')
        for i, value in enumerate(xyz):
            self.g.put(n.inputs[i], value)
        return n.outputs[0]

    def _ue(self, vector, scale=1):
        x, y, z = self._components(vector)
        return self._combine((self.g.math('MULTIPLY', x, scale),
                              self.g.math('MULTIPLY', y, -scale),
                              self.g.math('MULTIPLY', z, scale)))

    def _make_uniforms(self):
        g = self.g
        r, u, f = (self._ue(v) for v in (self.right, self.up, self.forward))
        c = self._ue(self.center, 100)
        rx = self._v('SCALE', r, scale=1 / self.hx)
        uy = self._v('SCALE', u, scale=1 / self.hy)
        columns = [self._components(v) for v in (rx, uy, f)]
        uniforms = {}
        for base in (0, 4):
            for i in range(3):
                uniforms[f'scene_view_{base+i}_x'] = columns[0][i]
                uniforms[f'scene_view_{base+i}_y'] = columns[1][i]
                uniforms[f'scene_view_{base+i}_z'] = 0.0
                uniforms[f'scene_view_{base+i}_w'] = columns[2][i]
            for component, vector in zip('xyw', (rx, uy, f)):
                uniforms[f'scene_view_{base+3}_{component}'] = g.math('MULTIPLY', self._v('DOT_PRODUCT', vector, c), -1)
            uniforms[f'scene_view_{base+3}_z'] = self.near * 100
        for i, row in enumerate((self._v('SCALE', r, scale=self.hx),
                                  self._v('SCALE', u, scale=self.hy), f, c)):
            for component, value in zip('xyz', self._components(row)):
                uniforms[f'scene_view_{48+i}_{component}'] = value
            uniforms[f'scene_view_{48+i}_w'] = 1.0 if i == 3 else 0.0
        for component, value in zip('xyz', self._components(c)):
            uniforms[f'scene_view_67_{component}'] = value
            uniforms[f'scene_view_69_{component}'] = value
        for index, vector in ((60, f), (61, u), (62, r)):
            for component, value in zip('xyz', self._components(vector)):
                uniforms[f'scene_view_{index}_{component}'] = value
        for index, values in {65: (0, 0, 1 / (self.near * 100), 0),
                              66: (0.5, -0.5, 0.5, 0.5),
                              70: (0, 0, 0, 0),
                              128: (2 * math.atan(self.hx), 2 * math.atan(self.hy), 0, 0),
                              130: (self.width, self.height, 1 / self.width, 1 / self.height),
                              132: (self.width, self.height, 0, 0)}.items():
            for component, value in zip('xyzw', values):
                uniforms[f'scene_view_{index}_{component}'] = float(value)
        return uniforms

    def uniform(self, name):
        if name not in self._uniforms:
            raise ValueError('Unsupported scene uniform: ' + str(name))
        return self._uniforms[name], 'FLOAT'

    def _raycast_group(self):
        graph_cls = type(self.g)

        def _build(tree):
            for name, kind in (
                ('Target Geometry', 'NodeSocketGeometry'),
                ('Center', 'NodeSocketVector'),
                ('Forward', 'NodeSocketVector'),
                ('Right', 'NodeSocketVector'),
                ('Up', 'NodeSocketVector'),
                ('Half X', 'NodeSocketFloat'),
                ('Half Y', 'NodeSocketFloat'),
                ('Near', 'NodeSocketFloat'),
                ('Far', 'NodeSocketFloat'),
                ('Width', 'NodeSocketFloat'),
                ('Height', 'NodeSocketFloat'),
                ('X', 'NodeSocketFloat'),
                ('Y', 'NodeSocketFloat'),
                ('Is Stencil', 'NodeSocketBool'),
            ):
                tree.interface.new_socket(name=name, in_out='INPUT', socket_type=kind)
            for name, kind in (
                ('Is Hit', 'NodeSocketBool'),
                ('Hit Position', 'NodeSocketVector'),
                ('Hit Normal', 'NodeSocketVector'),
                ('Stencil', 'NodeSocketInt'),
                ('Depth', 'NodeSocketFloat'),
            ):
                tree.interface.new_socket(name=name, in_out='OUTPUT', socket_type=kind)

            g = graph_cls(tree, {}, None)
            src = g.node('NodeGroupInput').outputs
            sink = g.node('NodeGroupOutput')
            x_in, y_in = src['X'], src['Y']
            width, height = src['Width'], src['Height']
            x_ok = g.math('MULTIPLY', g.math('GREATER_THAN', x_in, -1), g.math('LESS_THAN', x_in, width))
            y_ok = g.math('MULTIPLY', g.math('GREATER_THAN', y_in, -1), g.math('LESS_THAN', y_in, height))
            in_bounds = g.math('MULTIPLY', x_ok, y_ok)

            px = g.switch('FLOAT', src['Is Stencil'], x_in, g.math('FLOOR', g.math('MULTIPLY', x_in, width)))
            py = g.switch('FLOAT', src['Is Stencil'], y_in, g.math('FLOOR', g.math('MULTIPLY', y_in, height)))
            px = g.math('MINIMUM', g.math('MAXIMUM', px, 0.0), g.math('SUBTRACT', width, 1.0))
            py = g.math('MINIMUM', g.math('MAXIMUM', py, 0.0), g.math('SUBTRACT', height, 1.0))
            sx = g.math('SUBTRACT', g.math('MULTIPLY', g.math('DIVIDE', g.math('ADD', px, 0.5), width), 2.0), 1.0)
            sy = g.math('SUBTRACT', 1.0, g.math('MULTIPLY', g.math('DIVIDE', g.math('ADD', py, 0.5), height), 2.0))
            direction = g.vector_math(
                'ADD', src['Forward'],
                g.vector_math(
                    'ADD',
                    g.vector_math('SCALE', src['Right'], g.math('MULTIPLY', sx, src['Half X'])),
                    g.vector_math('SCALE', src['Up'], g.math('MULTIPLY', sy, src['Half Y'])),
                ),
            )
            start = g.vector_math('ADD', src['Center'], g.vector_math('SCALE', direction, src['Near']))
            ray = g.node('GeometryNodeRaycast', 'Scene raycast')
            ray.data_type = 'INT'
            g.put(ray.inputs['Target Geometry'], src['Target Geometry'])
            g.put(ray.inputs['Source Position'], start)
            g.put(ray.inputs['Ray Direction'], g.vector_math('NORMALIZE', direction))
            g.put(ray.inputs['Ray Length'],
                  g.math('MULTIPLY', g.vector_math('LENGTH', direction), g.math('SUBTRACT', src['Far'], src['Near'])))
            attr = g.node('GeometryNodeInputNamedAttribute', 'NiagaraStencil face attribute')
            attr.data_type = 'INT'
            attr.inputs['Name'].default_value = 'NiagaraStencil'
            g.put(ray.inputs['Attribute'], attr.outputs['Attribute'])

            hit_and_in_bounds = g.math('MULTIPLY', ray.outputs['Is Hit'], in_bounds)
            stencil_val = g.switch('INT', hit_and_in_bounds, ray.outputs['Attribute'], 0)
            depth = g.vector_math('DOT_PRODUCT', g.vector_math('SUBTRACT', ray.outputs['Hit Position'], src['Center']),
                                  src['Forward'])
            rev_z = g.math('DIVIDE', src['Near'], g.math('MAXIMUM', depth, 1e-8))
            depth_val = g.switch('FLOAT', ray.outputs['Is Hit'], rev_z, 0.0)

            g.put(sink.inputs['Is Hit'], ray.outputs['Is Hit'])
            g.put(sink.inputs['Hit Position'], ray.outputs['Hit Position'])
            g.put(sink.inputs['Hit Normal'], ray.outputs['Hit Normal'])
            g.put(sink.inputs['Stencil'], stencil_val)
            g.put(sink.inputs['Depth'], depth_val)
            arrange_group(tree)

        return get_or_create_shared_group('Niagara Scene Raycast', _build, version=1)

    def sample(self, channel, coords):
        if channel not in CHANNELS or len(coords) != 2:
            raise ValueError('Unsupported scene texture sample: ' + str(channel))
        if channel == 'stencil' and self.stencil is None:
            return 0, 'INT'
        g = self.g
        x, y = coords
        node = g.node('GeometryNodeGroup', 'Scene ' + channel)
        node.node_tree = self._raycast_group()
        g.put(node.inputs['Target Geometry'], self.stencil if channel == 'stencil' else self.geometry)
        g.put(node.inputs['Center'], self.center)
        g.put(node.inputs['Forward'], self.forward)
        g.put(node.inputs['Right'], self.right)
        g.put(node.inputs['Up'], self.up)
        g.put(node.inputs['Half X'], self.hx)
        g.put(node.inputs['Half Y'], self.hy)
        g.put(node.inputs['Near'], self.near)
        g.put(node.inputs['Far'], self.far)
        g.put(node.inputs['Width'], float(self.width))
        g.put(node.inputs['Height'], float(self.height))
        g.put(node.inputs['X'], x)
        g.put(node.inputs['Y'], y)
        g.put(node.inputs['Is Stencil'], channel == 'stencil')
        if channel == 'stencil':
            return node.outputs['Stencil'], 'INT'
        if channel == 'depth':
            return node.outputs['Depth'], 'FLOAT'
        normal = node.outputs['Hit Normal']
        if self.normal_matrix is not None:
            parts = self._components(normal)
            rows = self.normal_matrix
            world = [g.math('ADD', g.math('ADD', g.math('MULTIPLY', parts[0], rows[i][0]),
                g.math('MULTIPLY', parts[1], rows[i][1])), g.math('MULTIPLY', parts[2], rows[i][2])) for i in range(3)]
            normal = self._v('NORMALIZE', self._combine(world))
        component = self._components(normal)[NORMAL_CHANNELS[channel]]
        value = g.math('MULTIPLY_ADD', component, -0.5 if channel == 'normal_y' else 0.5, 0.5)
        switch = g.node('GeometryNodeSwitch')
        switch.input_type = 'FLOAT'
        g.put(switch.inputs['Switch'], node.outputs['Is Hit'])
        g.put(switch.inputs['True'], value)
        return switch.outputs['Output'], 'FLOAT'



