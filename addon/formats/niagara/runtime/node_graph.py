"""Lower typed Niagara expressions and assignments into editable Geometry Nodes."""

import hashlib
import json
import math
import operator
import struct

import bpy

from . import (
    attachment_mesh, expression_groups, indexed_buffer, particle_read, skeletal_particle_bridge,
    spawn_cancel, vector_field, wind,
)
from .node_groups import MAX_DATABLOCK_NAME_BYTES, arrange_group, get_or_create_shared_group
from .scene import CHANNELS as SCENE_CHANNELS


_PARTICLE_DELTA = '.talisman_particle_delta_time'
_CAPTURE_TYPES = {'FLOAT': 'FLOAT', 'INT': 'INT', 'FLOAT_VECTOR': 'VECTOR',
                  'FLOAT_COLOR': 'RGBA', 'BOOLEAN': 'BOOLEAN'}
_SOCKET_TYPES = {'FLOAT': 'NodeSocketFloat', 'INT': 'NodeSocketInt', 'FLOAT_VECTOR': 'NodeSocketVector',
                 'FLOAT_COLOR': 'NodeSocketColor', 'BOOLEAN': 'NodeSocketBool'}
_CHUNK_MAX_NODES = 65
_CHUNK_MIN_REFS = 25
_CHUNK_ROOT = '__root__'


def _lift_object_inputs(sub_tree, sub_in):
    """Lift unlinked Object references in sub_tree to NodeSocketObject inputs on sub_tree."""
    obj_inputs = {}
    for nd in sub_tree.nodes:
        if nd.bl_idname == 'GeometryNodeObjectInfo':
            obj_socks = (nd.inputs['Object'],)
        elif nd.bl_idname == 'GeometryNodeGroup':
            obj_socks = tuple(s for s in nd.inputs if s.type == 'OBJECT' and not s.is_linked)
        else:
            continue
        for obj_sock in obj_socks:
            obj = obj_sock.default_value
            if obj is None or obj_sock.is_linked:
                continue
            sock_id = obj_inputs.get(obj)
            if sock_id is None:
                created = sub_tree.interface.new_socket(
                    name=f'Obj {len(obj_inputs)}', in_out='INPUT', socket_type='NodeSocketObject'
                )
                sock_id = created.identifier
                obj_inputs[obj] = sock_id
            sub_tree.links.new(_socket_by_id(sub_in.outputs, sock_id), obj_sock)
            obj_sock.default_value = None
    return obj_inputs


def _socket_by_id(sockets, identifier):
    for socket in sockets:
        if socket.identifier == identifier:
            return socket
    raise KeyError(identifier)


def _same_scalar_default(current, value):
    if type(value) is bool:
        return type(current) is bool and current == value
    if type(value) in (int, float) and type(current) in (int, float):
        if current != value:
            return False
        if value == 0.0:
            return math.copysign(1.0, float(current)) == math.copysign(1.0, float(value))
        return True
    return False


class _Graph:
    def __init__(self, tree, attributes, delta, expressions=None):
        self.tree = tree
        self.nodes = tree.nodes
        self.links = tree.links
        self.attributes = dict(attributes)
        self.attributes['position'] = 'FLOAT_VECTOR'
        self.attributes['id'] = 'INT'
        self.delta = delta
        self.dispatch_inputs = {}
        self._chunk_parent = None
        self._chunk_group_in = None
        self._chunk_outer_refs = None
        self._chunk_wired_inputs = None
        self._chunk_imported = None
        self.stage = None
        self.frames = {}
        self.stage_counts = {}
        self.expression_nodes = {}
        self.vector_fields = {}
        self.vector_field_groups = {}
        self.indexed_buffers = {}
        self.attachment = None
        self.attachment_buffers = {}
        self.attachment_geometry = None
        self.wind_textures = {}
        self.random_hash_group = None
        self.guarded_normalize_group = None
        self.scalar_groups = {}
        self.vab_position_group = None
        self.vab_rotation_group = None
        self.vector_length_groups = {}
        self.three_seed_hash_groups = {}
        self.lut_groups = {}
        self.curve_groups = {}
        self.recognize_curves = True
        self.scene_preview = None
        self.ribbon_id_group = None
        self.skeletal_meshes = {}
        self.skeletal_sample_group = None
        self.particle_sources = {}
        self.particle_buffers = {}
        self.particle_vector_sample_group = None
        if expressions is not None and not isinstance(expressions, list):
            raise ValueError('expressions must be a list')
        self.expressions = expressions or []
        self.expression_ref_stack = []
        self.validated_expression_refs = set()

    def begin_stage(self, name, index):
        frame = self.nodes.new('NodeFrame')
        frame.label = name
        frame.name = name
        frame.location = (index * 1600, 0)
        frame.label_size = 32
        self.frames[name] = frame
        self.stage_counts[name] = 0
        self.stage = name
        self.expression_nodes.clear()

    def node(self, kind, label=None):
        node = self.nodes.new(kind)
        if self.stage is not None:
            count = self.stage_counts[self.stage]
            self.stage_counts[self.stage] = count + 1
            node.parent = self.frames[self.stage]
            # Wrap each stage so large translated shaders remain navigable.
            node.location = ((count % 6) * 230, -(count // 6) * 210)
        if label:
            node.label = label
        return node

    def put(self, socket, value):
        if hasattr(value, 'node'):
            self.links.new(value, socket)
        elif not _same_scalar_default(socket.default_value, value):
            socket.default_value = value

    def math(self, op, *values):
        n = self.node('ShaderNodeMath')
        if op != 'ADD':
            n.operation = op
        for i, value in enumerate(values):
            self.put(n.inputs[i], value)
        return n.outputs[0]

    def integer_math(self, op, *values):
        n = self.node('FunctionNodeIntegerMath')
        if op != 'ADD':
            n.operation = op
        for i, value in enumerate(values):
            self.put(n.inputs[i], value)
        return n.outputs[0]

    def float_compare(self, operation, left, right):
        node = self.node('FunctionNodeCompare')
        if node.data_type != 'FLOAT':
            node.data_type = 'FLOAT'
        if node.operation != operation:
            node.operation = operation
        self.put(node.inputs['A'], left)
        self.put(node.inputs['B'], right)
        eps = node.inputs.get('Epsilon')
        if eps is not None and eps.default_value != 0.0:
            eps.default_value = 0.0
        return node.outputs['Result']

    def switch(self, input_type, predicate, when_true, when_false):
        node = self.node('GeometryNodeSwitch')
        if node.input_type != input_type:
            node.input_type = input_type
        self.put(node.inputs['Switch'], predicate)
        self.put(node.inputs['True'], when_true)
        self.put(node.inputs['False'], when_false)
        return node.outputs[0]

    def bit_math(self, operation, a, b):
        node = self.node('FunctionNodeBitMath')
        if node.operation != operation:
            node.operation = operation
        self.put(node.inputs['A'], a)
        self.put(node.inputs['Shift' if operation == 'SHIFT' else 'B'], b)
        return node.outputs['Value']

    def unsigned_high_24(self, word):
        # Bit Math shifts the underlying 32-bit word and zero-fills on the right.
        return self.bit_math('SHIFT', word, -8)

    def clamp(self, value, lower=0.0, upper=1.0):
        node = self.node('ShaderNodeClamp')
        if node.clamp_type != 'MINMAX':
            node.clamp_type = 'MINMAX'
        for name, source in (('Value', value), ('Min', lower), ('Max', upper)):
            self.put(node.inputs[name], source)
        return node.outputs['Result']

    def vector_math(self, operation, a, b=None):
        node = self.node('ShaderNodeVectorMath')
        if operation != 'ADD':
            node.operation = operation
        self.put(node.inputs[0], a)
        if b is not None:
            self.put(node.inputs['Scale'] if operation == 'SCALE' else node.inputs[1], b)
        return node.outputs['Value' if operation in {'LENGTH', 'DOT_PRODUCT'} else 'Vector']

    def scalar_group(self, name, label, inputs, values, output, build, *, variant=(), version=1):
        group_name = name if not variant else f'{name} {variant}'
        key = (group_name, version)
        group = self.scalar_groups.get(key)
        if group is None:
            def _populate(tree):
                for socket in inputs:
                    tree.interface.new_socket(name=socket, in_out='INPUT', socket_type='NodeSocketFloat')
                tree.interface.new_socket(name=output, in_out='OUTPUT', socket_type='NodeSocketFloat')
                inner = type(self)(tree, {}, None)
                source = inner.node('NodeGroupInput')
                result = build(inner, source.outputs)
                sink = inner.node('NodeGroupOutput')
                inner.put(sink.inputs[output], result)
                arrange_group(tree)

            group = get_or_create_shared_group(group_name, _populate, version=version)
            self.scalar_groups[key] = group

        node = self.node('GeometryNodeGroup', label)
        node.node_tree = group
        for socket, value in zip(inputs, values, strict=True):
            self.put(node.inputs[socket], value)
        return node.outputs[output]

    def separate_xyz(self, vector):
        if not hasattr(vector, 'node'):
            # Keep Blender's float socket conversion (and the sign of zero).
            key = ('separate_literal', struct.pack('>3d', *vector))
        else:
            key = ('separate_socket', vector)
        if key not in self.expression_nodes:
            split = self.node('ShaderNodeSeparateXYZ')
            self.put(split.inputs['Vector'], vector)
            self.expression_nodes[key] = split
        return self.expression_nodes[key].outputs

    def named_attribute(self, name, kind):
        key = ('named_attribute', name, kind)
        if key not in self.expression_nodes:
            node = self.node('GeometryNodeInputNamedAttribute', name)
            if node.data_type != kind:
                node.data_type = kind
            node.inputs['Name'].default_value = name
            self.expression_nodes[key] = node.outputs['Attribute']
        return self.expression_nodes[key]

    def object_geometry(self, obj, label, space='ORIGINAL'):
        key = ('object_geometry', obj, space)
        if key not in self.expression_nodes:
            info = self.node('GeometryNodeObjectInfo', label)
            info.transform_space = space
            info.inputs['Object'].default_value = obj
            self.expression_nodes[key] = info.outputs['Geometry']
        return self.expression_nodes[key]

    def lut_lookup(self, values, index):
        # Keep each cooked table in a reusable group shared across emitters and lookup sites.
        samples = tuple(float(value) for value in values)
        key = tuple(struct.pack('>d', value) for value in samples)
        group = self.lut_groups.get(key)
        if group is None:
            digest = hashlib.sha256(b''.join(key)).hexdigest()[:16]

            def _build(tree):
                tree.interface.new_socket(name='Index', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
                nodes = tree.nodes
                source = nodes.new('NodeGroupInput')
                lookup = nodes.new('GeometryNodeIndexSwitch')
                lookup.label = 'Cooked Niagara samples'
                lookup.data_type = 'FLOAT'
                lookup.index_switch_items.clear()
                for _ in samples:
                    lookup.index_switch_items.new()
                for i, value in enumerate(samples):
                    lookup.inputs[str(i)].default_value = value
                output = nodes.new('NodeGroupOutput')
                source.location = (-240, 0)
                lookup.location = (0, 0)
                output.location = (240, 0)
                tree.links.new(source.outputs['Index'], lookup.inputs['Index'])
                tree.links.new(lookup.outputs['Output'], output.inputs['Value'])

            group = get_or_create_shared_group(f'Niagara Curve LUT {digest}', _build, version=1)
            self.lut_groups[key] = group
        node = self.node('GeometryNodeGroup', 'Niagara curve lookup')
        node.node_tree = group
        self.put(node.inputs['Index'], index)
        return node.outputs['Value']

    def attribute(self, name):
        if name == 'position':
            return self.node('GeometryNodeInputPosition').outputs['Position'], 'FLOAT_VECTOR'
        if name not in self.attributes:
            raise ValueError('Unknown attribute: ' + str(name))
        kind = self.attributes[name]
        return self.named_attribute(name, kind), kind

    def bind_unreal_position(self, bindings, prefix, position):
        def _build(tree):
            tree.interface.new_socket(name='Position', in_out='INPUT', socket_type='NodeSocketVector')
            for axis in 'XYZ':
                tree.interface.new_socket(name=axis, in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(self)(tree, {}, None)
            source = inner.node('NodeGroupInput')
            sink = inner.node('NodeGroupOutput')
            parts = inner.separate_xyz(source.outputs['Position'])
            for axis, scale in (('X', 100.0), ('Y', -100.0), ('Z', 100.0)):
                inner.put(sink.inputs[axis], inner.math('MULTIPLY', parts[axis], scale))
            arrange_group(tree)

        group = get_or_create_shared_group('Niagara Unreal Position', _build, version=1)
        node = self.node('GeometryNodeGroup', 'Unreal cm position')
        node.node_tree = group
        self.put(node.inputs['Position'], position)
        for axis in 'xyz':
            bindings[prefix + axis] = (node.outputs[axis.upper()], 'FLOAT')

    def expr(self, expr):
        if not isinstance(expr, dict):
            return self._build_expression(expr)
        if set(expr) == {'ref'}:
            index = expr['ref']
            if self._chunk_parent is not None:
                key = ('ref', index)
                if key in self.expression_nodes:
                    return self.expression_nodes[key]
                if index in self._chunk_outer_refs:
                    outer_val, kind = self._chunk_outer_refs[index]
                    val = self._import_outer(('ref', index), outer_val, kind, f'R{index}')
                    self.expression_nodes[key] = (val, kind)
                    return val, kind
                if key in self._chunk_parent.expression_nodes:
                    outer_val, kind = self._chunk_parent.expression_nodes[key]
                    val = self._import_outer(('ref', index), outer_val, kind, f'R{index}')
                    self.expression_nodes[key] = (val, kind)
                    return val, kind
            if (isinstance(index, bool) or not isinstance(index, int) or index < 0
                    or index >= len(self.expressions)
                    or (self.expression_ref_stack and index >= self.expression_ref_stack[-1])):
                raise ValueError('Invalid expression reference: ' + repr(index))
            key = ('ref', index)
            if key not in self.expression_nodes:
                # Validate the entire reachable packed graph, even parts replaced
                # by a curve group, before pruning its materialization.
                def references(value, owner):
                    found = []
                    todo = [value]
                    while todo:
                        item = todo.pop()
                        if not isinstance(item, dict):
                            continue
                        if set(item) == {'ref'}:
                            ref = item['ref']
                            if isinstance(ref, bool) or not isinstance(ref, int) or ref < 0 or ref >= owner:
                                raise ValueError('Invalid expression reference: ' + repr(ref))
                            found.append(ref)
                        elif isinstance(item.get('args'), list):
                            todo.extend(reversed(item['args']))
                    return found

                pending = [index]
                validated = set()
                while pending:
                    current = pending.pop()
                    if current in self.validated_expression_refs or current in validated:
                        continue
                    refs = references(self.expressions[current], current)
                    validated.add(current)
                    pending.extend(refs)
                self.validated_expression_refs.update(validated)

                # Packed expressions are topologically ordered. Use an explicit
                # DFS to avoid exhausting Python's stack on large shader graphs.
                pending = [(index, False, None)]
                while pending:
                    current, ready, group = pending.pop()
                    current_key = ('ref', current)
                    if current_key in self.expression_nodes:
                        continue
                    if ready:
                        self.expression_ref_stack.append(current)
                        try:
                            value = self.expressions[current]
                            if group is not None:
                                result = group.build(self)
                            elif isinstance(value, dict) and set(value) == {'ref'}:
                                result = self.expr(value)
                            else:
                                result = self._build_expression(value)
                            self.expression_nodes[current_key] = result
                        finally:
                            self.expression_ref_stack.pop()
                        continue
                    value = self.expressions[current]
                    group = expression_groups.match(value, self.expressions, self.recognize_curves)
                    pending.append((current, True, group))
                    operands = group.operands if group is not None else (value,)
                    dependencies = [ref for operand in operands for ref in references(operand, current)]
                    for ref in reversed(dependencies):
                        if ('ref', ref) not in self.expression_nodes:
                            pending.append((ref, False, None))
            return self.expression_nodes[key]
        key = json.dumps(expr, sort_keys=True, separators=(',', ':'))
        if key not in self.expression_nodes:
            group = expression_groups.match(expr, self.expressions, self.recognize_curves)
            self.expression_nodes[key] = group.build(self) if group is not None else self._build_expression(expr)
        return self.expression_nodes[key]

    def _build_expression(self, expr):
        if isinstance(expr, bool):
            return expr, 'BOOLEAN'
        if isinstance(expr, int):
            if not -(2 ** 31) <= expr < 2 ** 31:
                raise ValueError('Integer literal must fit signed 32-bit range')
            return expr, 'INT'
        if isinstance(expr, float):
            return expr, 'FLOAT'
        if isinstance(expr, (list, tuple)) and len(expr) in (3, 4):
            if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in expr):
                raise ValueError('Vector/color literals must be numeric')
            return tuple(expr), 'FLOAT_VECTOR' if len(expr) == 3 else 'FLOAT_COLOR'
        if not isinstance(expr, dict):
            raise ValueError('Invalid expression: ' + repr(expr))
        if set(expr) == {'attribute'}:
            return self.attribute(expr['attribute'])
        if set(expr) == {'input'}:
            if expr['input'] in self.dispatch_inputs:
                return self._resolve_input(expr['input'])
            if expr['input'] == 'delta_time':
                return self._resolve_delta(), 'FLOAT'
            if expr['input'] == 'particle_delta_time' and _PARTICLE_DELTA in self.attributes:
                return self.attribute(_PARTICLE_DELTA)
            if expr['input'] == 'id':
                return self.attribute('id')
            if isinstance(expr['input'], str) and expr['input'].startswith('scene_view_') and self.scene_preview is not None:
                return self.scene_preview.uniform(expr['input'])
            raise ValueError('Unknown input: ' + str(expr['input']))
        if expr.get('op') == 'skeletal_random_tri_area':
            return skeletal_particle_bridge.area_random_triangle_expression(self, expr)
        if expr.get('op') == 'skeletal_random_tri':
            return skeletal_particle_bridge.random_triangle_expression(self, expr)
        if expr.get('op') == 'skeletal_sample':
            return skeletal_particle_bridge.expression(self, expr)
        if expr.get('op') in ('static_random_tri', 'static_mesh_color'):
            from . import static_particle_bridge
            return static_particle_bridge.expression(self, expr)
        if expr.get('op') in ('particle_count', 'particle_read'):
            return particle_read.expression(self, expr)
        if expr.get('op') == 'scene_sample':
            if (set(expr) != {'op', 'args', 'channel'} or not isinstance(expr['args'], list)
                    or len(expr['args']) != 2 or self.scene_preview is None
                    or expr['channel'] not in SCENE_CHANNELS):
                raise ValueError('Invalid scene texture sample: ' + repr(expr))
            args = [self.expr(arg) for arg in expr['args']]
            coordinate_types = {'INT'} if expr['channel'] == 'stencil' else {'INT', 'FLOAT'}
            if any(kind not in coordinate_types for _, kind in args):
                raise ValueError('Invalid coordinate type for scene ' + expr['channel'])
            return self.scene_preview.sample(expr['channel'], [value for value, _ in args])
        if expr.get('op') == 'sample_vector_field':
            if (set(expr) != {'op', 'args', 'field'} or not isinstance(expr['args'], list)
                    or len(expr['args']) != 3 or expr['field'] not in self.vector_fields):
                raise ValueError('Invalid vector field sample: ' + repr(expr))
            args = [self.expr(arg) for arg in expr['args']]
            if any(kind not in {'FLOAT', 'INT'} for _, kind in args):
                raise ValueError('Vector field coordinates must be scalar')
            return vector_field.sample(self, self.vector_fields[expr['field']], [value for value, _ in args]), 'FLOAT_VECTOR'
        if expr.get('op') == 'sample_wind_texture':
            if (set(expr) != {'op', 'args', 'texture', 'component'} or not isinstance(expr['args'], list)
                    or expr['texture'] not in self.wind_textures or expr['component'] not in ('x', 'y', 'z', 'w')):
                raise ValueError('Invalid wind texture sample: ' + repr(expr))
            args = [self.expr(arg) for arg in expr['args']]
            if any(kind not in {'FLOAT', 'INT'} for _, kind in args):
                raise ValueError('Wind texture coordinates must be scalar')
            return wind.sample(self, self.wind_textures[expr['texture']], [value for value, _ in args],
                               expr['component']), 'FLOAT'
        if expr.get('op') == 'indexed_buffer_read':
            name, lane, args = expr.get('buffer'), expr.get('lane'), expr.get('args')
            if (set(expr) != {'op', 'buffer', 'lane', 'args'} or not isinstance(name, str)
                    or not isinstance(lane, str) or not isinstance(args, list) or len(args) != 1):
                raise ValueError('Invalid indexed shader buffer read')
            index, kind = self.expr(args[0])
            if kind != 'INT':
                raise ValueError('Indexed shader buffer read requires an integer index')
            if name in self.attachment_buffers:
                binding = self.attachment_buffers[name]
                if lane not in (('x',) if binding == 'position' else ('x', 'y', 'z')):
                    raise ValueError('Invalid attachment mesh buffer lane')
                return attachment_mesh.sample(self, binding, lane, index)
            if name not in self.indexed_buffers or lane not in self.indexed_buffers[name][1]:
                raise ValueError('Unknown indexed shader buffer lane')
            return indexed_buffer.sample(self, self.indexed_buffers[name], lane, index)
        if expr.get('op') == 'lut_lookup':
            if set(expr) != {'op', 'args', 'values'} or not isinstance(expr['args'], list) or len(expr['args']) != 1:
                raise ValueError('Invalid LUT lookup: ' + repr(expr))
            values = expr['values']
            if (not isinstance(values, (list, tuple)) or not values
                    or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in values)):
                raise ValueError('LUT values must be a nonempty sequence of finite numbers')
            index, index_type = self.expr(expr['args'][0])
            if index_type != 'INT':
                raise ValueError('LUT lookup requires an integer index')
            return self.lut_lookup(values, index), 'FLOAT'
        if set(expr) != {'op', 'args'} or not isinstance(expr['args'], list):
            raise ValueError('Invalid operation expression: ' + repr(expr))
        op = expr['op']
        args = [self.expr(x) for x in expr['args']]
        scalar = {'FLOAT', 'INT'}
        if (op == 'vfx_spawn_cancel_rate' and len(args) == 4
                and args[0][1] in scalar and args[1][1] in scalar
                and args[2][1] == args[3][1] == 'INT'):
            return spawn_cancel.build(self, *(value for value, _ in args)), 'FLOAT'
        if (op == 'preview_random' and len(args) == 3 and args[0][1] in scalar
                and args[1][1] == args[2][1] == 'INT'):
            def _build_preview_random(tree):
                tree.interface.new_socket(name='Scale', in_out='INPUT', socket_type='NodeSocketFloat')
                tree.interface.new_socket(name='ID', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='Seed', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketFloat')
                inner = type(self)(tree, {}, None)
                source = inner.node('NodeGroupInput').outputs
                sink = inner.node('NodeGroupOutput')
                random = inner.node('FunctionNodeRandomValue', 'VectorVM preview random')
                random.data_type = 'FLOAT'
                limits = {socket.name: socket for socket in random.inputs if socket.enabled}
                limits['Min'].default_value = 0.0
                limits['Max'].default_value = 0.9999999403953552
                inner.put(limits['ID'], source['ID'])
                inner.put(limits['Seed'], source['Seed'])
                value = next(socket for socket in random.outputs if socket.enabled)
                inner.put(sink.inputs['Value'], inner.math('MULTIPLY', source['Scale'], value))
                arrange_group(tree)

            group = get_or_create_shared_group('Niagara Preview Random', _build_preview_random, version=1)
            node = self.node('GeometryNodeGroup', 'VectorVM preview random')
            node.node_tree = group
            self.put(node.inputs['Scale'], args[0][0])
            self.put(node.inputs['ID'], args[1][0])
            self.put(node.inputs['Seed'], args[2][0])
            return node.outputs['Value'], 'FLOAT'
        if op in {'int_bit_and', 'int_bit_or', 'int_bit_xor'} and len(args) == 2 and all(kind in {'INT', 'BOOLEAN'} for _, kind in args):
            values = [value if kind == 'INT' else
                      -int(value) if isinstance(value, bool) else self.integer_math('MULTIPLY', value, -1)
                      for value, kind in args]
            a, b = values
            operation = {'int_bit_and': 'AND', 'int_bit_or': 'OR', 'int_bit_xor': 'XOR'}[op]
            if type(a) is int and type(b) is int:
                return {'AND': operator.and_, 'OR': operator.or_, 'XOR': operator.xor}[operation](a, b), 'INT'
            if operation == 'AND':
                if type(a) is int and a in (0, -1):
                    return (0 if a == 0 else b), 'INT'
                if type(b) is int and b in (0, -1):
                    return (0 if b == 0 else a), 'INT'
            return self.bit_math(operation, a, b), 'INT'
        if op in {'int_rshift', 'int_lshift'} and len(args) == 2 and all(kind == 'INT' for _, kind in args):
            value, shift = (value for value, _ in args)
            if isinstance(shift, int) and not 0 <= shift <= 31:
                raise ValueError('Integer shift count must be between 0 and 31')
            if op == 'int_lshift':
                if not isinstance(shift, int):
                    shift = self.integer_math('MAXIMUM', self.integer_math('MINIMUM', shift, 31), 0)
                return self.bit_math('SHIFT', value, shift), 'INT'
            # The IR uses arithmetic right shift. Blender Bit Math zero-fills.
            if isinstance(shift, int):
                shifted = self.integer_math('DIVIDE_FLOOR', value, 1 << min(shift, 30))
                return (self.integer_math('DIVIDE_FLOOR', shifted, 2) if shift == 31 else shifted), 'INT'
            def _build_rshift(tree):
                tree.interface.new_socket(name='Value', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='Shift', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='Value', in_out='OUTPUT', socket_type='NodeSocketInt')
                inner = type(self)(tree, {}, None)
                source = inner.node('NodeGroupInput').outputs
                sink = inner.node('NodeGroupOutput')
                bounded = inner.integer_math('MAXIMUM', inner.integer_math('MINIMUM', source['Shift'], 30), 0)
                shifted = inner.integer_math('DIVIDE_FLOOR', source['Value'], inner.integer_math('POWER', 2, bounded))
                sign_shift = inner.integer_math('MAXIMUM', inner.integer_math('MINIMUM', source['Shift'], 31), 30)
                result = inner.integer_math('DIVIDE_FLOOR', shifted, inner.integer_math('SUBTRACT', sign_shift, 29))
                inner.put(sink.inputs['Value'], result)
                arrange_group(tree)

            group = get_or_create_shared_group('Niagara Int Arithmetic RShift', _build_rshift, version=1)
            node = self.node('GeometryNodeGroup', 'Arithmetic right shift')
            node.node_tree = group
            self.put(node.inputs['Value'], value)
            self.put(node.inputs['Shift'], shift)
            return node.outputs['Value'], 'INT'
        if op == 'to_int_trunc' and len(args) == 1 and args[0][1] in scalar:
            if args[0][1] == 'INT':
                return args[0]
            n = self.node('FunctionNodeFloatToInt')
            n.rounding_mode = 'TRUNCATE'
            self.put(n.inputs['Float'], args[0][0])
            return n.outputs['Integer'], 'INT'
        if op == 'to_float' and len(args) == 1 and args[0][1] in scalar:
            if args[0][1] == 'FLOAT':
                return args[0]
            return self.math('ADD', args[0][0], 0.0), 'FLOAT'
        # Blender's integer DIVIDE truncates toward zero and returns zero for
        # a zero divisor, matching the VectorVM divi inputs used by particle reads.
        integer_ops = {'int_add': 'ADD', 'int_mul': 'MULTIPLY', 'int_div_safe': 'DIVIDE',
                       'int_srem': 'MODULO', 'int_max': 'MAXIMUM', 'int_min': 'MINIMUM'}
        if op in integer_ops and len(args) == 2 and all(t == 'INT' for _, t in args):
            operation = integer_ops[op]
            return self.integer_math(operation, *(x for x, _ in args)), 'INT'
        if op == 'uint24_from_high' and len(args) == 1 and args[0][1] == 'INT':
            return self.unsigned_high_24(args[0][0]), 'INT'
        boolean_ops = {'bool_not': ('NOT', 1), 'bool_and': ('AND', 2),
                       'bool_or': ('OR', 2)}
        if op in boolean_ops:
            operation, arity = boolean_ops[op]
            if len(args) == arity and all(t == 'BOOLEAN' for _, t in args):
                n = self.node('FunctionNodeBooleanMath')
                n.operation = operation
                for i, (value, _) in enumerate(args):
                    self.put(n.inputs[i], value)
                return n.outputs[0], 'BOOLEAN'
        if op == 'int_nonzero' and len(args) == 1 and args[0][1] == 'INT':
            n = self.node('FunctionNodeCompare')
            n.data_type = 'INT'
            n.operation = 'NOT_EQUAL'
            inputs = [socket for socket in n.inputs if socket.enabled]
            self.put(inputs[0], args[0][0])
            self.put(inputs[1], 0)
            return n.outputs['Result'], 'BOOLEAN'
        unary = {'abs': 'ABSOLUTE', 'sqrt': 'SQRT', 'floor': 'FLOOR', 'ceil': 'CEIL',
                 'sin': 'SINE', 'cos': 'COSINE', 'acos': 'ARCCOSINE', 'trunc': 'TRUNC'}
        if op in unary and len(args) == 1 and args[0][1] in scalar:
            return self.math(unary[op], args[0][0]), 'FLOAT'
        if op == 'saturate' and len(args) == 1 and args[0][1] in scalar:
            return self.clamp(args[0][0]), 'FLOAT'
        if op == 'fma' and len(args) == 3 and all(t in scalar for _, t in args):
            return self.math('MULTIPLY_ADD', *(x for x, _ in args)), 'FLOAT'
        if op in {'int_eq', 'int_slt', 'int_ult'} and len(args) == 2 and all(t == 'INT' for _, t in args):
            def compare_int(operation, left, right):
                n = self.node('FunctionNodeCompare')
                n.data_type = 'INT'
                n.operation = operation
                for socket, value in zip((item for item in n.inputs if item.enabled), (left, right)):
                    self.put(socket, value)
                return n.outputs['Result']
            left, right = (value for value, _ in args)
            if op == 'int_eq':
                return compare_int('EQUAL', left, right), 'BOOLEAN'
            if op == 'int_slt':
                return compare_int('LESS_THAN', left, right), 'BOOLEAN'
            # Flipping the sign bit maps unsigned order onto signed order.
            def _build_ult(tree):
                tree.interface.new_socket(name='A', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='B', in_out='INPUT', socket_type='NodeSocketInt')
                tree.interface.new_socket(name='Result', in_out='OUTPUT', socket_type='NodeSocketBool')
                inner = type(self)(tree, {}, None)
                source = inner.node('NodeGroupInput').outputs
                sink = inner.node('NodeGroupOutput')
                a = inner.bit_math('XOR', source['A'], -(1 << 31))
                b = inner.bit_math('XOR', source['B'], -(1 << 31))
                cmp_node = inner.node('FunctionNodeCompare')
                cmp_node.data_type = 'INT'
                cmp_node.operation = 'LESS_THAN'
                for socket, val in zip((item for item in cmp_node.inputs if item.enabled), (a, b)):
                    inner.put(socket, val)
                inner.put(sink.inputs['Result'], cmp_node.outputs['Result'])
                arrange_group(tree)

            group = get_or_create_shared_group('Niagara Unsigned Int Less Than', _build_ult, version=1)
            node = self.node('GeometryNodeGroup', 'Unsigned int less than')
            node.node_tree = group
            self.put(node.inputs['A'], left)
            self.put(node.inputs['B'], right)
            return node.outputs['Result'], 'BOOLEAN'
        comparisons = {'lt': 'LESS_THAN', 'le': 'LESS_EQUAL', 'gt': 'GREATER_THAN',
                       'ge': 'GREATER_EQUAL', 'eq': 'EQUAL', 'ne': 'NOT_EQUAL'}
        if op in comparisons and len(args) == 2 and all(t in scalar for _, t in args):
            return self.float_compare(comparisons[op], args[0][0], args[1][0]), 'BOOLEAN'
        if op == 'select' and len(args) == 3 and args[0][1] == 'BOOLEAN':
            types = {'FLOAT': 'FLOAT', 'INT': 'INT', 'BOOLEAN': 'BOOLEAN',
                     'FLOAT_VECTOR': 'VECTOR', 'FLOAT_COLOR': 'RGBA'}
            true_type, false_type = args[1][1], args[2][1]
            if true_type == false_type and true_type in types:
                result_type = true_type
            elif true_type in scalar and false_type in scalar:
                result_type = 'FLOAT'
            else:
                raise ValueError('select arms have incompatible types: ' + repr(expr))
            return self.switch(types[result_type], args[0][0], args[1][0], args[2][0]), result_type
        math_ops = {'add': 'ADD', 'sub': 'SUBTRACT', 'mul': 'MULTIPLY',
                    'div': 'DIVIDE', 'min': 'MINIMUM', 'max': 'MAXIMUM', 'pow': 'POWER'}
        if op in math_ops and len(args) == 2 and all(t in scalar for _, t in args):
            return self.math(math_ops[op], *(x for x, _ in args)), 'FLOAT'
        if op == 'quat_euler' and len(args) == 4 and all(t == 'FLOAT' for _, t in args):
            quat = self.node('FunctionNodeQuaternionToRotation')
            for name, (value, _) in zip(('X', 'Y', 'Z', 'W'), args):
                self.put(quat.inputs[name], value)
            euler = self.node('FunctionNodeRotationToEuler')
            self.put(euler.inputs['Rotation'], quat.outputs['Rotation'])
            return euler.outputs['Euler'], 'FLOAT_VECTOR'
        if op == 'combine_color' and len(args) == 4 and all(t in scalar for _, t in args):
            node = self.node('FunctionNodeCombineColor')
            node.mode = 'RGB'
            for channel, (value, _) in zip(('Red', 'Green', 'Blue', 'Alpha'), args):
                self.put(node.inputs[channel], value)
            return node.outputs['Color'], 'FLOAT_COLOR'
        if op == 'combine' and len(args) == 3 and all(t in scalar for _, t in args):
            n = self.node('ShaderNodeCombineXYZ')
            for i, (value, _) in enumerate(args):
                self.put(n.inputs[i], value)
            return n.outputs[0], 'FLOAT_VECTOR'
        if op in ('x', 'y', 'z') and len(args) == 1 and args[0][1] == 'FLOAT_VECTOR':
            return self.separate_xyz(args[0][0])[op.upper()], 'FLOAT'
        vec_ops = {'vector_add': 'ADD', 'vector_sub': 'SUBTRACT',
                   'vector_mul': 'MULTIPLY', 'vector_scale': 'SCALE'}
        if op in vec_ops and len(args) == 2 and args[0][1] == 'FLOAT_VECTOR':
            second = scalar if op == 'vector_scale' else {'FLOAT_VECTOR'}
            if args[1][1] in second:
                return self.vector_math(vec_ops[op], args[0][0], args[1][0]), 'FLOAT_VECTOR'
        raise ValueError('Unsupported operation or operand types: ' + repr(expr))

    def _import_outer(self, cache_key, outer_val, kind, socket_name):
        if not hasattr(outer_val, 'node'):
            return outer_val
        imported = self._chunk_imported.get(cache_key)
        if imported is None:
            sock = self.tree.interface.new_socket(
                name=socket_name, in_out='INPUT', socket_type=_SOCKET_TYPES[kind]
            )
            self._chunk_wired_inputs.append((outer_val, sock.identifier))
            imported = _socket_by_id(self._chunk_group_in.outputs, sock.identifier)
            self._chunk_imported[cache_key] = imported
        return imported

    def _resolve_input(self, name):
        if self._chunk_parent is not None:
            outer_val, kind = self._chunk_parent._resolve_input(name)
            return self._import_outer(('input', name), outer_val, kind, name), kind
        return self.dispatch_inputs[name]

    def _resolve_delta(self):
        if self._chunk_parent is not None:
            return self._import_outer(('delta',), self._chunk_parent._resolve_delta(), 'FLOAT', 'Delta Time')
        return self.delta

    @classmethod
    def _new_chunk(cls, parent, tree, group_in, outer_refs):
        g = cls.__new__(cls)
        g._chunk_parent = parent
        g._chunk_group_in = group_in
        g._chunk_outer_refs = outer_refs
        g._chunk_wired_inputs = []
        g._chunk_imported = {}
        g.tree = tree
        g.nodes = tree.nodes
        g.links = tree.links
        g.attributes = parent.attributes
        g.delta = parent.delta
        g.dispatch_inputs = parent.dispatch_inputs
        g.stage = None
        g.frames = {}
        g.stage_counts = {}
        g.expression_nodes = {}
        g.vector_fields = parent.vector_fields
        g.vector_field_groups = parent.vector_field_groups
        g.indexed_buffers = parent.indexed_buffers
        g.attachment = parent.attachment
        g.attachment_buffers = parent.attachment_buffers
        g.attachment_geometry = None
        g.wind_textures = parent.wind_textures
        g.random_hash_group = parent.random_hash_group
        g.guarded_normalize_group = parent.guarded_normalize_group
        g.scalar_groups = parent.scalar_groups
        g.vab_position_group = parent.vab_position_group
        g.vab_rotation_group = parent.vab_rotation_group
        g.vector_length_groups = parent.vector_length_groups
        g.three_seed_hash_groups = parent.three_seed_hash_groups
        g.lut_groups = parent.lut_groups
        g.curve_groups = parent.curve_groups
        g.recognize_curves = parent.recognize_curves
        g.scene_preview = None
        g.ribbon_id_group = parent.ribbon_id_group
        g.skeletal_meshes = parent.skeletal_meshes
        g.skeletal_sample_group = parent.skeletal_sample_group
        g.particle_sources = parent.particle_sources
        g.particle_buffers = {}
        g.particle_vector_sample_group = parent.particle_vector_sample_group
        g.expressions = parent.expressions
        g.expression_ref_stack = []
        g.validated_expression_refs = parent.validated_expression_refs
        return g

    def _collect_ref_dag(self, roots):
        """Validate reachable expression refs and compute DFS post-order + deps + live users."""
        expressions = self.expressions
        expr_count = len(expressions)

        def references(value, owner):
            found = []
            todo = [value]
            while todo:
                item = todo.pop()
                if not isinstance(item, dict):
                    continue
                if set(item) == {'ref'}:
                    ref = item['ref']
                    if (isinstance(ref, bool) or not isinstance(ref, int) or ref < 0
                            or ref >= expr_count or (owner is not None and ref >= owner)):
                        raise ValueError('Invalid expression reference: ' + repr(ref))
                    found.append(ref)
                elif isinstance(item.get('args'), list):
                    todo.extend(reversed(item['args']))
            return found

        root_refs = []
        for root in roots:
            root_refs.extend(references(root, None))
        if not root_refs:
            return [], {}, {}, {}

        # Validate the entire reachable graph (including pruned parts).
        pending_val = list(root_refs)
        validated = set()
        while pending_val:
            current = pending_val.pop()
            if current in self.validated_expression_refs or current in validated:
                continue
            validated.add(current)
            pending_val.extend(references(expressions[current], current))
        self.validated_expression_refs.update(validated)

        # Walk only non-pruned dependencies (matching expr() exactly).
        users = {}
        deps = {}
        matched_groups = {}
        pending = []
        for r in root_refs:
            users.setdefault(r, set()).add(_CHUNK_ROOT)
            if ('ref', r) not in self.expression_nodes and r not in matched_groups:
                pending.append(r)
        while pending:
            current = pending.pop()
            if current in matched_groups or ('ref', current) in self.expression_nodes:
                continue
            value = expressions[current]
            group = expression_groups.match(value, expressions, self.recognize_curves)
            matched_groups[current] = group
            operands = group.operands if group is not None else (value,)
            dlist = []
            for operand in operands:
                for dep in references(operand, current):
                    dlist.append(dep)
                    users.setdefault(dep, set()).add(current)
                    if ('ref', dep) not in self.expression_nodes and dep not in matched_groups:
                        pending.append(dep)
            deps[current] = dlist

        # DFS post-order from root_refs clusters each root's subgraph together to cut live width.
        eval_order = []
        seen = set()
        for r in root_refs:
            if r in seen or r not in matched_groups:
                continue
            stack = [(r, False)]
            while stack:
                node_ref, expanded = stack.pop()
                if expanded:
                    if node_ref not in seen:
                        seen.add(node_ref)
                        eval_order.append(node_ref)
                elif node_ref not in seen:
                    stack.append((node_ref, True))
                    for dep in reversed(deps.get(node_ref, ())):
                        if dep not in seen and dep in matched_groups:
                            stack.append((dep, False))
        return eval_order, deps, matched_groups, users

    def _evaluate_refs_and_vroots_chunked(self, vroot_exprs, extra_roots=(), label='Eval', max_nodes=_CHUNK_MAX_NODES):
        """Partition large packed expression DAGs into small field sub-groups.

        Compound top-level expressions in ``vroot_exprs`` (e.g. ``combine``/``color``) are
        evaluated inside the chunk where their last dependency finishes so a single Vector/Color
        socket is exported instead of 3-4 separate Float sockets.
        """
        if self.scene_preview is not None or not self.expressions:
            return None
        all_roots = list(vroot_exprs) + list(extra_roots)
        eval_order, deps, matched_groups, users = self._collect_ref_dag(all_roots)
        if len(eval_order) < _CHUNK_MIN_REFS:
            return None

        order_pos = {r: idx for idx, r in enumerate(eval_order)}

        def direct_refs(value):
            found = []
            todo = [value]
            while todo:
                item = todo.pop()
                if not isinstance(item, dict):
                    continue
                if set(item) == {'ref'}:
                    found.append(item['ref'])
                elif isinstance(item.get('args'), list):
                    todo.extend(reversed(item['args']))
            return found

        # Identify which refs are still required directly at the outer scope (extra_roots or bare-ref vroots)
        # vs refs consumed solely by compound vroot_exprs evaluated inside a chunk.
        outer_required = set()
        for root in extra_roots:
            outer_required.update(direct_refs(root))

        ready_at = {}
        vroot_deps = {}
        for idx, rexpr in enumerate(vroot_exprs):
            is_bare_ref = isinstance(rexpr, dict) and set(rexpr) == {'ref'}
            dlist = direct_refs(rexpr)
            if is_bare_ref:
                outer_required.update(dlist)
                continue
            in_dag = [d for d in dlist if d in order_pos]
            if not in_dag:
                outer_required.update(dlist)
                continue
            trigger_pos = max(order_pos[d] for d in in_dag)
            ready_at.setdefault(trigger_pos, []).append(idx)
            vroot_deps[idx] = (trigger_pos, dlist)

        last_use = {}
        for r, consumer_set in users.items():
            if r in outer_required:
                last_use[r] = len(eval_order)
            else:
                last_use[r] = max((order_pos[c] for c in consumer_set if c in order_pos), default=-1)
        for trigger_pos, dlist in vroot_deps.values():
            for d in dlist:
                if trigger_pos > last_use.get(d, -1):
                    last_use[d] = trigger_pos

        outer_refs = {}
        base = self.tree.name[:MAX_DATABLOCK_NAME_BYTES - 19].rstrip()
        chunk_index = 0
        sub_tree = sub_in = sub_out = sub_g = None
        local_refs = []

        def start_chunk():
            nonlocal chunk_index, sub_tree, sub_in, sub_out, sub_g, local_refs
            chunk_index += 1
            sub_tree = bpy.data.node_groups.new(f'{base} {label} {chunk_index}', 'GeometryNodeTree')
            sub_in = sub_tree.nodes.new('NodeGroupInput')
            sub_out = sub_tree.nodes.new('NodeGroupOutput')
            sub_g = _Graph._new_chunk(self, sub_tree, sub_in, outer_refs)
            local_refs = []

        def flush_chunk(current_order_idx):
            nonlocal sub_tree, sub_in, sub_out, sub_g, local_refs
            exported = []
            for lr, val, kind in local_refs:
                if last_use.get(lr, -1) <= current_order_idx:
                    continue
                if not hasattr(val, 'node'):
                    outer_refs[lr] = (val, kind)
                    continue
                sock_name = f'V{lr[1]}' if isinstance(lr, tuple) else f'R{lr}'
                sock = sub_tree.interface.new_socket(
                    name=sock_name, in_out='OUTPUT', socket_type=_SOCKET_TYPES[kind]
                )
                sub_tree.links.new(val, _socket_by_id(sub_out.inputs, sock.identifier))
                exported.append((lr, sock.identifier, kind))

            # Lift any Object references to group inputs so EmitterTemplate sees them on self.tree.
            obj_inputs = _lift_object_inputs(sub_tree, sub_in)

            if not exported:
                bpy.data.node_groups.remove(sub_tree)
                sub_tree = sub_in = sub_out = sub_g = None
                local_refs = []
                return

            arrange_group(sub_tree)
            chunk_node = self.node('GeometryNodeGroup', f'{label} {chunk_index}')
            chunk_node.node_tree = sub_tree
            in_map = {s.identifier: s for s in chunk_node.inputs}
            out_map = {s.identifier: s for s in chunk_node.outputs}
            for outer_sock, in_id in sub_g._chunk_wired_inputs:
                self.links.new(outer_sock, in_map[in_id])
            for obj, in_id in obj_inputs.items():
                in_map[in_id].default_value = obj
            for lr, out_id, kind in exported:
                outer_refs[lr] = (out_map[out_id], kind)
            sub_tree = sub_in = sub_out = sub_g = None
            local_refs = []

        start_chunk()
        total = len(eval_order)
        for pos, r in enumerate(eval_order):
            sub_g.expression_ref_stack.append(r)
            try:
                value = self.expressions[r]
                group = matched_groups[r]
                if group is not None:
                    result = group.build(sub_g)
                elif isinstance(value, dict) and set(value) == {'ref'}:
                    result = sub_g.expr(value)
                else:
                    result = sub_g._build_expression(value)
                sub_g.expression_nodes[('ref', r)] = result
                local_refs.append((r, result[0], result[1]))
            finally:
                sub_g.expression_ref_stack.pop()
            for vidx in ready_at.get(pos, ()):
                vres = sub_g.expr(vroot_exprs[vidx])
                vkey = ('vroot', vidx)
                last_use[vkey] = total
                local_refs.append((vkey, vres[0], vres[1]))
            if len(sub_tree.nodes) >= max_nodes or pos == total - 1:
                flush_chunk(pos)
                if pos < total - 1:
                    start_chunk()

        for r, entry in outer_refs.items():
            if not isinstance(r, tuple) and r in outer_required:
                self.expression_nodes[('ref', r)] = entry
        return {r[1]: entry for r, entry in outer_refs.items() if isinstance(r, tuple) and r[0] == 'vroot'}

    def pre_evaluate_refs_chunked(self, roots, label='Eval', max_nodes=_CHUNK_MAX_NODES):
        """Partition large packed expression DAGs into small field sub-groups to avoid O(N^2) tree rebuilds."""
        self._evaluate_refs_and_vroots_chunked((), extra_roots=roots, label=label, max_nodes=max_nodes)

    def _write_assignments_chunked(self, geometry, assignments, label='Assign', max_nodes=_CHUNK_MAX_NODES):
        """Execute assignments inside sequential Geometry -> Geometry sub-groups so root refs never leave chunks."""
        for assignment in assignments:
            if not isinstance(assignment, dict) or set(assignment) != {'attribute', 'value'}:
                raise ValueError('Invalid assignment: ' + repr(assignment))
        roots = [a['value'] for a in assignments]
        _, deps, matched_groups, _ = self._collect_ref_dag(roots)
        if len(matched_groups) < _CHUNK_MIN_REFS and len(assignments) < 35:
            for assignment in assignments:
                geometry = self.write(geometry, assignment)
            return geometry

        def direct_refs(value):
            found = []
            todo = [value]
            while todo:
                item = todo.pop()
                if not isinstance(item, dict):
                    continue
                if set(item) == {'ref'}:
                    found.append(item['ref'])
                elif isinstance(item.get('args'), list):
                    todo.extend(reversed(item['args']))
            return found

        assign_direct = [direct_refs(a['value']) for a in assignments]

        assign_refs = []
        scheduled = set()
        for direct in assign_direct:
            order = []
            for r in direct:
                if r in scheduled or r not in matched_groups:
                    continue
                stack = [(r, False)]
                while stack:
                    node_ref, expanded = stack.pop()
                    if expanded:
                        if node_ref not in scheduled:
                            scheduled.add(node_ref)
                            order.append(node_ref)
                    elif node_ref not in scheduled:
                        stack.append((node_ref, True))
                        for dep in reversed(deps.get(node_ref, ())):
                            if dep not in scheduled and dep in matched_groups:
                                stack.append((dep, False))
            assign_refs.append(order)

        flat_refs = [r for order in assign_refs for r in order]
        ref_pos = {r: idx for idx, r in enumerate(flat_refs)}
        last_ref_pos = {}
        for consumer, dlist in deps.items():
            cpos = ref_pos.get(consumer)
            if cpos is None:
                continue
            for dep in dlist:
                if cpos > last_ref_pos.get(dep, -1):
                    last_ref_pos[dep] = cpos
        direct_assign_last = {}
        for a_idx, direct in enumerate(assign_direct):
            for r in direct:
                direct_assign_last[r] = a_idx

        outer_refs = {}
        base = self.tree.name[:MAX_DATABLOCK_NAME_BYTES - 19].rstrip()
        chunk_index = 0
        sub_tree = sub_in = sub_out = sub_g = chunk_geom = None
        local_refs = []

        def start_chunk():
            nonlocal chunk_index, sub_tree, sub_in, sub_out, sub_g, chunk_geom, local_refs
            chunk_index += 1
            sub_tree = bpy.data.node_groups.new(f'{base} {label} {chunk_index}', 'GeometryNodeTree')
            sub_tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
            sub_tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
            sub_in = sub_tree.nodes.new('NodeGroupInput')
            sub_out = sub_tree.nodes.new('NodeGroupOutput')
            sub_g = _Graph._new_chunk(self, sub_tree, sub_in, outer_refs)
            chunk_geom = sub_in.outputs['Geometry']
            local_refs = []

        def flush_chunk(next_a_idx, next_ref_pos):
            nonlocal geometry, sub_tree, sub_in, sub_out, sub_g, chunk_geom, local_refs
            sub_g.put(sub_out.inputs['Geometry'], chunk_geom)
            exported = []
            for lr, val, kind in local_refs:
                if last_ref_pos.get(lr, -1) < next_ref_pos and direct_assign_last.get(lr, -1) < next_a_idx:
                    continue
                if not hasattr(val, 'node'):
                    outer_refs[lr] = (val, kind)
                    continue
                sock = sub_tree.interface.new_socket(
                    name=f'R{lr}', in_out='OUTPUT', socket_type=_SOCKET_TYPES[kind]
                )
                sub_tree.links.new(val, _socket_by_id(sub_out.inputs, sock.identifier))
                exported.append((lr, sock.identifier, kind))

            obj_inputs = _lift_object_inputs(sub_tree, sub_in)
            arrange_group(sub_tree)

            chunk_node = self.node('GeometryNodeGroup', f'{label} {chunk_index}')
            chunk_node.node_tree = sub_tree
            in_map = {s.identifier: s for s in chunk_node.inputs}
            out_map = {s.identifier: s for s in chunk_node.outputs}
            self.put(chunk_node.inputs['Geometry'], geometry)
            for outer_sock, in_id in sub_g._chunk_wired_inputs:
                self.links.new(outer_sock, in_map[in_id])
            for obj, in_id in obj_inputs.items():
                in_map[in_id].default_value = obj
            for lr, out_id, kind in exported:
                outer_refs[lr] = (out_map[out_id], kind)
            geometry = chunk_node.outputs['Geometry']
            sub_tree = sub_in = sub_out = sub_g = chunk_geom = None
            local_refs = []

        start_chunk()
        flat_cursor = 0
        last_a = len(assignments) - 1
        for a_idx, assignment in enumerate(assignments):
            for r in assign_refs[a_idx]:
                sub_g.expression_ref_stack.append(r)
                try:
                    value = self.expressions[r]
                    group = matched_groups[r]
                    if group is not None:
                        result = group.build(sub_g)
                    elif isinstance(value, dict) and set(value) == {'ref'}:
                        result = sub_g.expr(value)
                    else:
                        result = sub_g._build_expression(value)
                    sub_g.expression_nodes[('ref', r)] = result
                    local_refs.append((r, result[0], result[1]))
                finally:
                    sub_g.expression_ref_stack.pop()
                flat_cursor += 1
                if len(sub_tree.nodes) >= max_nodes:
                    flush_chunk(a_idx, flat_cursor)
                    start_chunk()
            chunk_geom = sub_g.write(chunk_geom, assignment)
            if len(sub_tree.nodes) >= max_nodes or a_idx == last_a:
                flush_chunk(a_idx + 1, flat_cursor)
                if a_idx < last_a:
                    start_chunk()

        return geometry

    def run_geometry_stage(self, label, geometry, build_fn):
        """Execute a Geometry -> Geometry stage inside a dedicated sub-group to keep the main tree small."""
        if self.scene_preview is not None:
            return build_fn(self, geometry)
        base = self.tree.name[:MAX_DATABLOCK_NAME_BYTES - 19].rstrip()
        stage_tree = bpy.data.node_groups.new(f'{base} {label}', 'GeometryNodeTree')
        stage_tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        stage_tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        stage_in = stage_tree.nodes.new('NodeGroupInput')
        stage_out = stage_tree.nodes.new('NodeGroupOutput')
        stage_g = _Graph._new_chunk(self, stage_tree, stage_in, {})
        result_geom = build_fn(stage_g, stage_in.outputs['Geometry'])
        stage_g.put(stage_out.inputs['Geometry'], result_geom)
        obj_inputs = _lift_object_inputs(stage_tree, stage_in)
        arrange_group(stage_tree)
        stage_node = self.node('GeometryNodeGroup', label)
        stage_node.node_tree = stage_tree
        in_map = {s.identifier: s for s in stage_node.inputs}
        self.put(stage_node.inputs['Geometry'], geometry)
        for outer_sock, in_id in stage_g._chunk_wired_inputs:
            self.links.new(outer_sock, in_map[in_id])
        for obj, in_id in obj_inputs.items():
            in_map[in_id].default_value = obj
        return stage_node.outputs['Geometry']

    def write(self, geometry, assignment):
        if set(assignment) != {'attribute', 'value'}:
            raise ValueError('Invalid assignment: ' + repr(assignment))
        return self.store(geometry, assignment['attribute'], *self.expr(assignment['value']))

    def write_assignments(self, geometry, assignments, label='Assign'):
        if not assignments:
            return geometry
        if self.scene_preview is None and (len(assignments) >= 8 or len(self.expressions) >= _CHUNK_MIN_REFS):
            return self.run_geometry_stage(
                label,
                geometry,
                lambda g, geom: g._write_assignments_chunked(geom, assignments, label=label),
            )
        self.pre_evaluate_refs_chunked(
            [a['value'] for a in assignments if isinstance(a, dict) and 'value' in a],
            label=label,
        )
        for assignment in assignments:
            geometry = self.write(geometry, assignment)
        return geometry

    def store(self, geometry, name, value, value_type):
        self.check_assignment_type(name, value_type)
        expected = self.attributes[name]
        if name == 'position':
            n = self.node('GeometryNodeSetPosition', 'Set position')
            self.put(n.inputs['Geometry'], geometry)
            # An unlinked Position socket keeps the geometry's current position.
            if not hasattr(value, 'node'):
                value, _ = self.expr({'op': 'combine', 'args': list(value)})
            self.put(n.inputs['Position'], value)
        else:
            n = self.node('GeometryNodeStoreNamedAttribute', 'Set ' + name)
            if n.domain != 'POINT':
                n.domain = 'POINT'
            if n.data_type != expected:
                n.data_type = expected
            self.put(n.inputs['Geometry'], geometry)
            n.inputs['Name'].default_value = name
            self.put(n.inputs['Value'], value)
        return n.outputs['Geometry']

    def check_assignment_type(self, name, value_type):
        if name not in self.attributes:
            raise ValueError('Unknown assignment attribute: ' + str(name))
        expected = self.attributes[name]
        if value_type != expected and not (value_type in {'INT', 'FLOAT'} and expected in {'INT', 'FLOAT'}):
            raise ValueError('Type mismatch writing ' + name + ': ' + value_type + ' to ' + expected)

    def _write_update_inline(self, geometry, snapshot, assignments):
        snapshot_exprs = [expression for _, expression in snapshot]
        tail_roots = [a['value'] for a in assignments if isinstance(a, dict) and 'value' in a]
        vroot_values = self._evaluate_refs_and_vroots_chunked(
            snapshot_exprs, extra_roots=tail_roots, label='Update'
        )
        if snapshot:
            capture = self.node('GeometryNodeCaptureAttribute', 'Snapshot next particle values')
            if capture.domain != 'POINT':
                capture.domain = 'POINT'
            capture.capture_items.clear()
            self.put(capture.inputs['Geometry'], geometry)
            captured = []
            for index, (name, expression) in enumerate(snapshot, 1):
                expected = self.attributes[name]
                if vroot_values is not None and (index - 1) in vroot_values:
                    value, actual = vroot_values[index - 1]
                else:
                    value, actual = self.expr(expression)
                self.check_assignment_type(name, actual)
                label = name.encode('utf-8')[-45:].decode('utf-8', errors='ignore')
                item = capture.capture_items.new(_CAPTURE_TYPES[expected], f'{index} {label}')
                self.put(capture.inputs[item.name], value)
                captured.append((name, item.name, expected))
            geometry = capture.outputs['Geometry']
            for name, socket, expected in captured:
                geometry = self.store(geometry, name, capture.outputs[socket], expected)
        for assignment in assignments:
            geometry = self.write(geometry, assignment)
        return geometry

    def write_update(self, geometry, snapshot, assignments):
        if self.scene_preview is None and (len(snapshot) + len(assignments) >= 8 or len(self.expressions) >= _CHUNK_MIN_REFS):
            return self.run_geometry_stage(
                'Update',
                geometry,
                lambda g, geom: g._write_update_inline(geom, snapshot, assignments),
            )
        return self._write_update_inline(geometry, snapshot, assignments)
