"""Universal StaticMesh/SkeletalMesh operator definitions and dialog lifecycle.

Game modules supply source configuration, defaults, capabilities and import
backends. RNA options, persistence and presentation are defined once here.
"""

from dataclasses import dataclass, field
from typing import Callable

import bpy

from ...core.blender.reporting import SQEX_LoggedOperator, report
from ...games import package_browser
from ...language import strings
from ...ui.mesh_importer import (
    CORE_SKELETAL_OPTIONS, GAME_SKELETAL_OPTIONS,
    SKELETAL_OPTION_LABELS, SKELETAL_OPTION_DESCRIPTIONS, draw_package_mesh_options,
)
from . import options


MESH_DIALOG_WIDTH = 1000
MESH_BROWSER_ROWS = 12
MESH_OPTION_NAMES = ("scale_factor", "face_y_forward", "offset_opposite_faces")
SKELETAL_OPTION_NAMES = ("build_skeleton", "bind_active_armature", *CORE_SKELETAL_OPTIONS)


def mesh_properties(mesh_kind, *, game_options=(), defaults=None):
    defaults = defaults or {}
    properties = {
        "virtual_path": bpy.props.StringProperty(name=strings.LABEL_ASSET_PATH, options={"HIDDEN"}),
        "scale_factor": bpy.props.FloatProperty(
            name=strings.LABEL_SCALE, description=strings.SHARED_SCALE_FACTOR,
            default=defaults.get("scale_factor", 0.01), min=0.000001, max=100.0),
        "face_y_forward": bpy.props.EnumProperty(
            name=strings.LABEL_FACE_FORWARD, description=strings.SHARED_FACE_Y_FORWARD,
            items=options.FACE_FORWARD_ITEMS,
            default=defaults.get("face_y_forward", options.FACE_FORWARD_UNREAL)),
        "offset_opposite_faces": bpy.props.EnumProperty(
            name=strings.LABEL_OFFSET_FACES, description=strings.SHARED_OFFSET_OPPOSITE_FACES,
            items=options.OFFSET_FACES_ITEMS,
            default=defaults.get("offset_opposite_faces", options.OFFSET_FACES_NONE)),
    }
    if mesh_kind == "STATIC":
        return properties
    if mesh_kind != "SKELETAL":
        raise ValueError(strings.MESSAGE_UNKNOWN_MESH_KIND.format(mesh_kind=(mesh_kind)))
    properties.update({
        "build_skeleton": bpy.props.BoolProperty(
            name=strings.LABEL_BUILD_SKELETON_FROM_PACKAGE, default=defaults.get("build_skeleton", True),
            description=strings.SHARED_SKELETAL_BUILD_SKELETON),
        "bind_active_armature": bpy.props.BoolProperty(
            name=strings.LABEL_BIND_ACTIVE_ARMATURE, default=defaults.get("bind_active_armature", True),
            description=strings.SHARED_SKELETAL_BIND_ACTIVE_ARMATURE),
        "attachment_sockets": bpy.props.EnumProperty(
            name=SKELETAL_OPTION_LABELS["attachment_sockets"],
            description=SKELETAL_OPTION_DESCRIPTIONS["attachment_sockets"],
            items=options.ATTACHMENT_SOCKETS_ITEMS,
            default=defaults.get("attachment_sockets", options.ATTACHMENT_SOCKETS_EMPTIES)),
    })
    for name in (*CORE_SKELETAL_OPTIONS, *GAME_SKELETAL_OPTIONS):
        if name == "attachment_sockets":
            continue
        available = name in CORE_SKELETAL_OPTIONS or name in game_options
        properties[name] = bpy.props.BoolProperty(
            name=SKELETAL_OPTION_LABELS[name], description=SKELETAL_OPTION_DESCRIPTIONS[name],
            default=defaults.get(name, name in {"import_kdi", "create_variant_bone_collections"}) if available else False,
            # Retain unsupported legacy keyword arguments for scripts, without
            # drawing or remembering inapplicable controls.
            options=set() if available else {"HIDDEN", "SKIP_SAVE"},
        )
    return properties


@dataclass
class MeshBrowserState:
    browser: dict
    paths: list
    key: object = None
    ready: bool = True
    source: str = "mounted packages"
    messages: tuple = ()


@dataclass
class PackageMeshSource:
    game_label: str
    browser_state: Callable
    execute: Callable
    defaults: Callable | None = None
    configure: Callable | None = None
    game_options: frozenset = frozenset()
    property_defaults: dict = field(default_factory=dict)
    material_summary: str = ""


class PackageMeshOperator:
    def invoke(self, context, _event):
        source = self._mesh_source
        try:
            if source.defaults is not None:
                source.defaults(self, context)
            self._load_last_import_settings(context)
            state = source.browser_state(self, context, refresh=True)
            if state.ready and not state.paths:
                raise ValueError(strings.MESSAGE_NO_MESH_ASSETS_WERE_FOUND.format(game_label=(source.game_label), value=strings.mesh_kind_label(self.mesh_kind)))
            package_browser.activate(context, state.browser, state.paths, dialog_operator=self.bl_idname)
            self._mesh_browser_key = state.key
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_MESH_INDEX_FAILED.format(game_label=(source.game_label), exc=(exc)))
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=MESH_DIALOG_WIDTH)

    def check(self, context):
        state = self._mesh_source.browser_state(self, context)
        if getattr(self, "_mesh_browser_key", None) != state.key:
            package_browser.activate(context, state.browser, state.paths, dialog_operator=self.bl_idname)
            self._mesh_browser_key = state.key
        return True

    def draw(self, context):
        layout = self.layout
        source = self._mesh_source
        if source.configure is not None:
            source.configure(self, context, layout)
        state = source.browser_state(self, context)
        browser = layout.column()
        browser.enabled = state.ready
        package_browser.draw(browser, context, state.browser, rows=MESH_BROWSER_ROWS)
        if state.ready:
            layout.label(text=strings.LABEL_MESH_ASSETS_INDEXED.format(count=(len(state.paths)), game_label=(source.game_label), value=strings.mesh_kind_label(self.mesh_kind), source=strings.index_source_label(state.source)), icon="PACKAGE")
        else:
            layout.label(text=strings.LABEL_LOAD_THE_ASSET_LIST_AFTER_CHOOSING_OR_CHANGING_MOUNT_SETTINGS, icon="INFO")
        for text, icon in state.messages:
            layout.label(text=text, icon=icon)
        draw_package_mesh_options(layout, self, mesh_kind=self.mesh_kind,
                                  game_label=source.game_label, game_options=source.game_options)
        if source.material_summary:
            layout.label(text=source.material_summary)

    def cancel(self, context):
        self._save_last_import_settings(context)

    def execute(self, context):
        try:
            result = self._mesh_source.execute(self, context)
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_MESH_IMPORT_FAILED.format(game_label=(self._mesh_source.game_label), exc=(exc)))
            return {"CANCELLED"}
        if result == {"FINISHED"}:
            self._save_last_import_settings(context)
        return result


def make_package_mesh_importer(*, class_name, bl_idname, module_name, mesh_kind, source,
                               configuration_properties=None, persisted_configuration=(),
                               default_virtual_path="", description=None):
    properties = mesh_properties(mesh_kind, game_options=source.game_options, defaults=source.property_defaults)
    properties["virtual_path"] = bpy.props.StringProperty(
        name=strings.LABEL_ASSET_PATH, default=default_virtual_path, options={"HIDDEN"})
    persisted = (*MESH_OPTION_NAMES, *persisted_configuration)
    if mesh_kind == "SKELETAL":
        persisted += (*SKELETAL_OPTION_NAMES, *(name for name in GAME_SKELETAL_OPTIONS if name in source.game_options))
    if configuration_properties is not None:
        if set(configuration_properties) & set(properties):
            raise ValueError(strings.MESSAGE_SOURCE_CONFIGURATION_MUST_NOT_OVERRIDE_SHARED_MESH_OPTIONS)
        properties.update(configuration_properties)
    label = strings.LABEL_STATICMESH if mesh_kind == "STATIC" else strings.LABEL_SKELETALMESH
    return type(class_name, (PackageMeshOperator, SQEX_LoggedOperator), {
        "__module__": module_name, "__annotations__": properties,
        "bl_idname": bl_idname, "bl_label": strings.LABEL_FROM_PACKAGES.format(label=(label), game_label=(source.game_label)),
        "bl_description": description or strings.MESSAGE_IMPORT_ASSETS.format(game_label=(source.game_label), label=(label)),
        "bl_options": {"REGISTER", "UNDO"}, "mesh_kind": mesh_kind,
        "_persisted_props": persisted, "_mesh_source": source,
    })
