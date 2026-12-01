"""Reuse an emitter's node group with independent modifier inputs and simulation state."""

from dataclasses import dataclass, field

import bpy

from ....core.blender.import_cache import live_datablock
from . import user_parameters
from .owner_control import ACTIVE, ACTIVE_PATH


def new_emitter(name, collection, owner, follow_owner, scale):
    mesh = bpy.data.meshes.new(name + ' Source')
    obj = None
    try:
        obj = bpy.data.objects.new(name, mesh)
        collection.objects.link(obj)
        if follow_owner:
            obj.parent = owner
        obj.scale = (scale,) * 3
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        raise


def remove_emitter(obj):
    mesh = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.meshes.remove(mesh)


def _attach_modifier(obj, tree, inputs, owner, active, *, user_sockets=None, user_bindings=None, user_values=None):
    mod = obj.modifiers.new(name='Niagara Simulation', type='NODES')
    mod.node_group = tree
    properties = getattr(mod, 'properties', None)
    for identifier, value in inputs.items():
        if properties is None:
            mod[identifier] = value
        else:
            getattr(properties.inputs, identifier).value = value
    if active is not None:
        if properties is None:
            curve = mod.driver_add(f'["{active}"]')
        else:
            curve = getattr(properties.inputs, active).driver_add('value')
        driver = curve.driver
        driver.type = 'AVERAGE'
        variable = driver.variables.new()
        variable.type = 'SINGLE_PROP'
        variable.targets[0].id_type = 'OBJECT'
        variable.targets[0].id = owner
        variable.targets[0].data_path = ACTIVE_PATH
    if user_sockets:
        user_parameters.attach_drivers(mod, owner, user_sockets, user_bindings or {}, user_values or {})


@dataclass
class EmitterTemplate:
    tree: bpy.types.GeometryNodeTree
    sockets: dict[str, str]
    local_holders: dict[str, bpy.types.Object]
    owner_socket: str | None
    start_socket: str | None
    active_socket: str | None
    user_param_specs: dict = field(default_factory=dict)
    user_sockets: dict[str, str] = field(default_factory=dict)
    default_inputs: dict[str, object] = field(default_factory=dict)

    @classmethod
    def build(cls, tree, group_input, bindings, local_holders, owner_socket, start_socket, active_socket, *,
              user_param_specs=None, user_sockets=None, default_inputs=None):
        """Replace placement object pointers with inputs on the shared graph."""
        keys = {obj: key for key, obj in (*bindings.items(), *local_holders.items())}
        sockets = {}
        for node in tree.nodes:
            if node.bl_idname == 'GeometryNodeObjectInfo':
                object_sockets = (node.inputs['Object'],)
            elif node.bl_idname == 'GeometryNodeGroup':
                object_sockets = tuple(s for s in node.inputs if s.type == 'OBJECT' and not s.is_linked)
            else:
                continue
            for source in object_sockets:
                key = keys.get(source.default_value)
                if key is None:
                    continue
                if key not in sockets:
                    socket = tree.interface.new_socket(name=key, in_out='INPUT', socket_type='NodeSocketObject')
                    sockets[key] = socket.identifier
                identifier = sockets[key]
                output = next(item for item in group_input.outputs if item.identifier == identifier)
                tree.links.new(output, source)
                source.default_value = None
        return cls(tree, sockets, local_holders, owner_socket, start_socket, active_socket,
                   dict(user_param_specs or {}), dict(user_sockets or {}), dict(default_inputs or {}))

    def usable(self, bindings):
        return (live_datablock('node_groups', self.tree)
                and self.sockets.keys() <= bindings.keys() | self.local_holders.keys()
                and all(live_datablock('objects', obj) for obj in self.local_holders.values()))

    def bind(self, obj, bindings, owner, start, extra_inputs=None, *, user_overrides=None):
        inputs = dict(self.default_inputs)
        inputs.update({identifier: bindings[key] for key, identifier in self.sockets.items()})
        inputs.update(extra_inputs or {})
        if self.owner_socket is not None:
            inputs[self.owner_socket] = owner
        if self.start_socket is not None:
            inputs[self.start_socket] = float(start)
            inputs[self.active_socket] = float(owner[ACTIVE])
        resolved, lane_bindings = (
            user_parameters.populate_owner(owner, self.user_param_specs, user_overrides)
            if self.user_param_specs else ({}, {})
        )
        _attach_modifier(obj, self.tree, inputs, owner, self.active_socket,
                         user_sockets=self.user_sockets, user_bindings=lane_bindings, user_values=resolved)

    def instantiate(self, name, collection, owner, start, follow_owner, scale, bindings, *, user_overrides=None):
        obj = new_emitter(name, collection, owner, follow_owner, scale)
        holders = {}
        try:
            for key, source in self.local_holders.items():
                holder = source.copy()
                holders[key] = holder
                collection.objects.link(holder)
            self.bind(obj, bindings | holders, owner, start, user_overrides=user_overrides)
            return obj
        except Exception:
            remove_emitter(obj)
            for holder in holders.values():
                bpy.data.objects.remove(holder, do_unlink=True)
            raise
