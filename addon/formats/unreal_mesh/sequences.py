"""Blender dialog and explicit binding overrides for generic LevelSequences."""

from ...language import strings

import json
import math

import bpy

from ...core.blender.reporting import SQEX_LoggedOperator, report
from ...games import package_browser
from ...core.blender.collections import _active_collection
from . import importer, sequence_import, session
from .sequence_data import Graph, asset_path


_BROWSER = package_browser.make_state(strings.LABEL_UNREAL_LEVELSEQUENCE_ASSETS, file_icon="CAMERA_DATA")
_INDEX = {}


def _config_properties():
    properties = importer._configuration_properties()
    return {key: properties[key] for key in ("cue4parse_profile", "path_filter")}


def _key(context, operator):
    return (session.source_id(importer._paths(context, operator, validate=False), importer._game_version(context, operator)),
            operator.path_filter.strip())


def _selected_paths(context, operator):
    if operator.virtual_path.strip():
        return [operator.virtual_path.strip()]
    index = _INDEX.get(_key(context, operator))
    if index is None:
        raise ValueError(strings.MESSAGE_LOAD_THE_SEQUENCE_LIST_FIRST)
    paths = package_browser.selected_paths(context, _BROWSER)
    if not paths:
        raise ValueError(strings.MESSAGE_SELECT_AT_LEAST_ONE_LEVELSEQUENCE_ITS_NESTED_SHOTS_ARE_IMPORTE)
    if any(path not in index for path in paths):
        raise ValueError(strings.MESSAGE_REFRESH_THE_SEQUENCE_LIST_AFTER_CHANGING_THE_GAME_PROFILE)
    return paths


def _selected_path(context, operator):
    paths = _selected_paths(context, operator)
    if len(paths) != 1:
        raise ValueError(strings.MESSAGE_SELECT_EXACTLY_ONE_LEVELSEQUENCE_TO_INSPECT_ACTOR_BINDINGS)
    return paths[0]


def _binding_key(context, operator, path):
    return _key(context, operator)[0] + "|" + asset_path(path).casefold()


class SQEX_PG_generic_sequence_binding(bpy.types.PropertyGroup):
    key: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    target: bpy.props.PointerProperty(type=bpy.types.Object, name=strings.LABEL_SCENE_OBJECT,
        description=strings.GENERIC_SEQUENCE_BINDING_TARGET)


class SQEX_UL_generic_sequence_bindings(bpy.types.UIList):
    def draw_item(self, _context, layout, _data, item, _icon, _active_data, _active_property, _index):
        row = layout.row()
        row.label(text=item.label)
        row.prop(item, "target", text="")


class SQEX_OT_index_generic_unreal_sequence(SQEX_LoggedOperator):
    bl_idname = "wm.sqex_index_generic_unreal_sequence"
    bl_label = strings.LABEL_LOAD_REFRESH_SEQUENCE_LIST
    bl_options = {"INTERNAL"}

    def execute(self, context):
        try:
            with session.GenericSession(importer._paths(context, self), importer._game_version(context, self)) as mounted:
                index = mounted.request({"action": "generic_asset_index", "assetClass": "LevelSequence", "pathFilter": self.path_filter.strip()})["index"]
            paths = [item["path"] for item in index.get("assets") or []]
            _INDEX[_key(context, self)] = paths
            package_browser.activate(context, _BROWSER, paths, dialog_operator=SQEX_OT_import_generic_unreal_sequence.bl_idname)
            for warning in index.get("warnings") or []:
                print(f"[Unreal sequence WARNING] {warning}")
            report(self, {"WARNING"} if index.get("warnings") else {"INFO"}, strings.MESSAGE_FOUND_LEVELSEQUENCE_ASSETS.format(count=(len(paths))))
            return {"FINISHED"}
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_SEQUENCE_INDEXING_FAILED.format(exc=(exc)))
            return {"CANCELLED"}


SQEX_OT_index_generic_unreal_sequence.__annotations__ = _config_properties()


class SQEX_OT_inspect_generic_sequence_bindings(SQEX_LoggedOperator):
    bl_idname = "wm.sqex_inspect_generic_sequence_bindings"
    bl_label = strings.LABEL_INSPECT_ACTOR_BINDINGS
    bl_description = strings.GENERIC_SEQUENCE_BINDINGS_DESCRIPTION
    bl_options = {"INTERNAL"}

    virtual_path: bpy.props.StringProperty()

    def execute(self, context):
        try:
            path = _selected_path(context, self)
            with session.GenericSession(importer._paths(context, self), importer._game_version(context, self)) as mounted:
                graph = Graph(lambda path: mounted.request({"action": "generic_sequence", "assetPath": path})["sequence"], path)
            state = context.window_manager
            old = {item.key: item.target for item in state.sqex_generic_sequence_bindings} if state.sqex_generic_sequence_binding_key == _binding_key(context, self, path) else {}
            state.sqex_generic_sequence_bindings.clear()
            for instance, binding_id, binding in graph.bindings():
                item = state.sqex_generic_sequence_bindings.add()
                item.key = instance.binding_key(binding_id)
                item.label = (binding.get("Name") or binding_id) + " — " + asset_path(instance.sequence.path).rsplit("/", 1)[-1]
                item.target = old.get(item.key)
            state.sqex_generic_sequence_binding_key = _binding_key(context, self, path)
            state.sqex_generic_sequence_binding_index = 0
            report(self, {"INFO"}, strings.MESSAGE_READ_BINDINGS_ACROSS_SEQUENCE_INSTANCES_EMPTY_TARGETS_USE_AUTO.format(count=(len(state.sqex_generic_sequence_bindings)), count_2=(len(graph.instances))))
            return {"FINISHED"}
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_BINDING_INSPECTION_FAILED.format(exc=(exc)))
            return {"CANCELLED"}


SQEX_OT_inspect_generic_sequence_bindings.__annotations__.update(_config_properties())


def import_sequence_path(self, context, mounted, path, overrides):
    runner = None
    try:
        runner = sequence_import.Importer(context, mounted, path, start_frame=self.start_frame, factor=self.scale_factor,
            load_missing=self.load_missing, import_models=self.import_models, import_cameras=self.import_cameras,
            import_lights=self.import_lights, import_animation=self.import_animation, replace_existing=self.replace_existing, overrides=overrides)
        with _active_collection(context, runner.collection):
            result = runner.run()
        if self.set_frame_range:
            context.scene.frame_start = self.start_frame
            context.scene.frame_end = max(self.start_frame, math.ceil(runner.end_frame)-1)
        context.scene.frame_set(self.start_frame)
        return runner, result
    except Exception:
        if runner is not None:
            runner.rollback()
        raise


def import_selected_sequences(self, context, mounted, paths, overrides=None):
    """Run the common single/batch workflow for a configured sequence session."""
    overrides = overrides or {}
    separate_scenes = len(paths) > 1
    source_scene = context.scene
    imported, failed = [], []
    for path in paths:
        if not separate_scenes:
            runner, result = self._import_path(context, mounted, path, overrides)
            continue
        target_scene = bpy.data.scenes.new(asset_path(path).rsplit("/", 1)[-1])
        target_scene.render.fps = source_scene.render.fps
        target_scene.render.fps_base = source_scene.render.fps_base
        try:
            try:
                # Mesh/armature operators also read the window's
                # scene when selecting objects and changing mode.
                if context.window is not None:
                    context.window.scene = target_scene
                with context.temp_override(scene=target_scene, view_layer=target_scene.view_layers[0]):
                    runner, result = self._import_path(context, mounted, path, {})
            finally:
                if context.window is not None:
                    context.window.scene = source_scene
            imported.append((target_scene, result))
        except Exception as exc:
            bpy.data.scenes.remove(target_scene)
            failed.append(path)
            print(f"[Unreal cutscene ERROR] Import failed for {path}: {exc}")
    if separate_scenes:
        if not imported:
            raise ValueError(strings.MESSAGE_ALL_SELECTED_CUTSCENES_FAILED_SEE_THE_CONSOLE_FOR_INDIVIDUAL_E)
        if context.window is not None:
            context.window.scene = imported[0][0]
        warnings = failed or any(result["warnings"] for _, result in imported)
        report(self, {"WARNING"} if warnings else {"INFO"},
               strings.MESSAGE_IMPORTED_CUTSCENES_INTO_SEPARATE_SCENES_FAILED_EACH_CUTSCENE_H.format(count=(len(imported)), count_2=(len(failed))))
        self._save_last_import_settings(context)
        return {"FINISHED"}
    report(self, {"WARNING"} if result["warnings"] else {"INFO"},
           strings.MESSAGE_IMPORTED_SEQUENCE_INSTANCES_OBJECTS_ANIMATION_SECTIONS_CAMERA.format(value=(result['sequenceInstances']), value_2=(result['objects']), value_3=(result['animationStrips']), value_4=(result['cameraCuts']), count=(len(result['unresolvedBindings'])), value_5=(runner.collection['ue_import_report'])))
    self._save_last_import_settings(context)
    return {"FINISHED"}


def sequence_properties():
    """Fresh RNA controls shared by generic and title-specific sequence dialogs."""
    return {
        'virtual_path': bpy.props.StringProperty(name=strings.LABEL_SEQUENCE_PACKAGE, description=strings.GENERIC_PACKAGE_PATH),
        'start_frame': bpy.props.IntProperty(name=strings.LABEL_START_FRAME, default=1),
        'scale_factor': bpy.props.FloatProperty(name=strings.LABEL_IMPORT_SCALE, default=0.01, min=0.000001),
        'load_missing': bpy.props.BoolProperty(name=strings.LABEL_LOAD_MISSING_BOUND_ACTORS, default=True,
            description=strings.GENERIC_SEQUENCE_LOAD_MISSING),
        'import_models': bpy.props.BoolProperty(name=strings.LABEL_IMPORT_MODELS_52730172, default=True),
        'import_cameras': bpy.props.BoolProperty(name=strings.LABEL_IMPORT_CAMERAS_AND_CUTS, default=True),
        'import_lights': bpy.props.BoolProperty(name=strings.LABEL_IMPORT_LIGHTS, default=True),
        'import_animation': bpy.props.BoolProperty(name=strings.LABEL_IMPORT_SKELETAL_ANIMATION, default=True),
        'replace_existing': bpy.props.BoolProperty(name=strings.LABEL_REPLACE_EXISTING_ANIMATION, default=False,
            description=strings.GENERIC_SEQUENCE_REPLACE_EXISTING),
        'set_frame_range': bpy.props.BoolProperty(name=strings.LABEL_SET_SCENE_PLAYBACK_RANGE, default=True),
        'binding_overrides': bpy.props.StringProperty(name=strings.LABEL_BINDING_OVERRIDES, options={"HIDDEN"},
            description=strings.GENERIC_SEQUENCE_BINDING_OVERRIDES),
    }


class SQEX_OT_import_generic_unreal_sequence(SQEX_LoggedOperator):
    bl_idname = "import_scene.sqex_generic_unreal_sequence"
    bl_label = strings.LABEL_IMPORT_GENERIC_UNREAL_CUTSCENE
    bl_description = strings.GENERIC_SEQUENCE_DESCRIPTION
    bl_options = {"REGISTER", "UNDO"}

    __annotations__ = sequence_properties()

    _persisted_props = (
        "cue4parse_profile", "path_filter", "scale_factor", "load_missing", "import_models",
        "import_cameras", "import_lights", "import_animation", "replace_existing", "set_frame_range",
    )

    def invoke(self, context, _event):
        self.start_frame = context.scene.frame_current
        self._load_last_import_settings(context)
        self._browser_key = _key(context, self)
        package_browser.activate(context, _BROWSER, _INDEX.get(self._browser_key) or [], dialog_operator=self.bl_idname)
        return context.window_manager.invoke_props_dialog(self, width=1050)

    def check(self, context):
        key = _key(context, self)
        if key != getattr(self, "_browser_key", None):
            package_browser.activate(context, _BROWSER, _INDEX.get(key) or [], dialog_operator=self.bl_idname)
            self._browser_key = key
        return True

    def draw(self, context):
        layout = self.layout
        importer._draw_profile_selector(layout, context, self)
        layout.label(text=strings.LABEL_USES_THE_SAME_GAME_PATHS_MAPPINGS_KEY_AND_OODLE_SETTINGS_AS_GE, icon="PREFERENCES")
        layout.prop(self, "path_filter")
        refresh = layout.operator(SQEX_OT_index_generic_unreal_sequence.bl_idname, icon="FILE_REFRESH")
        refresh.cue4parse_profile, refresh.path_filter = self.cue4parse_profile, self.path_filter
        package_browser.draw(layout, context, _BROWSER, rows=7)
        layout.label(text=strings.LABEL_MULTIPLE_SELECTIONS_IMPORT_INTO_SEPARATE_SCENES_NESTED_SHOTS_S, icon="SCENE_DATA")
        layout.prop(self, "virtual_path")
        try:
            selected = _selected_paths(context, self)
        except ValueError:
            selected = []
        binding_row = layout.row()
        binding_row.enabled = len(selected) == 1
        inspect = binding_row.operator(SQEX_OT_inspect_generic_sequence_bindings.bl_idname, icon="VIEWZOOM")
        inspect.cue4parse_profile, inspect.path_filter, inspect.virtual_path = self.cue4parse_profile, self.path_filter, self.virtual_path
        state = context.window_manager
        matching = len(selected) == 1 and state.sqex_generic_sequence_binding_key == _binding_key(context, self, selected[0])
        if matching and len(state.sqex_generic_sequence_bindings):
            layout.template_list(SQEX_UL_generic_sequence_bindings.__name__, "", state, "sqex_generic_sequence_bindings", state,
                                 "sqex_generic_sequence_binding_index", rows=5)
            layout.label(text=strings.LABEL_OPTIONAL_SCENE_OBJECT_OVERRIDES_EMPTY_TARGETS_ARE_RESOLVED_AUT)
        row = layout.row()
        row.prop(self, "start_frame")
        row.prop(self, "scale_factor")
        row = layout.row()
        for key in ("import_models", "import_cameras", "import_lights", "import_animation"):
            row.prop(self, key)
        for key in ("load_missing", "replace_existing", "set_frame_range"):
            layout.prop(self, key)
        layout.label(text=strings.LABEL_BLUEPRINT_LOGIC_WWISE_AND_UNSUPPORTED_EFFECTS_BECOME_REPORT_EN, icon="INFO")

    _import_path = import_sequence_path

    def execute(self, context):
        try:
            paths = _selected_paths(context, self)
            separate_scenes = len(paths) > 1
            overrides = json.loads(self.binding_overrides or "{}")
            if not isinstance(overrides, dict) or any(not isinstance(key, str) or not isinstance(value, str) for key, value in overrides.items()):
                raise ValueError(strings.MESSAGE_BINDING_OVERRIDES_MUST_MAP_BINDING_IDS_TO_SCENE_OBJECT_NAMES)
            if separate_scenes and overrides:
                raise ValueError(strings.MESSAGE_EXPLICIT_BINDING_OVERRIDES_REQUIRE_A_SINGLE_SELECTED_LEVELSEQU)
            state = context.window_manager
            if not separate_scenes and state.sqex_generic_sequence_binding_key == _binding_key(context, self, paths[0]):
                overrides.update({item.key: item.target for item in state.sqex_generic_sequence_bindings if item.target})
            with session.GenericSession(importer._paths(context, self), importer._game_version(context, self),
                                        pbr_mapping=importer._pbr_mapping(context, self),
                                        prune_material_textures=importer._selected_profile(context, self).prune_material_textures,
                                        hidden_object_patterns=importer._hidden_object_patterns(context, self)) as mounted:
                mounted.profile_id = self.cue4parse_profile
                return import_selected_sequences(self, context, mounted, paths, overrides)
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_UNREAL_CUTSCENE_IMPORT_FAILED.format(exc=(exc)))
            return {"CANCELLED"}


SQEX_OT_import_generic_unreal_sequence.__annotations__.update(_config_properties())
CLASSES = (SQEX_PG_generic_sequence_binding, SQEX_UL_generic_sequence_bindings, SQEX_OT_index_generic_unreal_sequence,
           SQEX_OT_inspect_generic_sequence_bindings, SQEX_OT_import_generic_unreal_sequence)


def register_runtime_properties():
    bpy.types.WindowManager.sqex_generic_sequence_bindings = bpy.props.CollectionProperty(type=SQEX_PG_generic_sequence_binding)
    bpy.types.WindowManager.sqex_generic_sequence_binding_key = bpy.props.StringProperty()
    bpy.types.WindowManager.sqex_generic_sequence_binding_index = bpy.props.IntProperty()


def unregister_runtime_properties():
    for name in ("sqex_generic_sequence_bindings", "sqex_generic_sequence_binding_key", "sqex_generic_sequence_binding_index"):
        if hasattr(bpy.types.WindowManager, name):
            delattr(bpy.types.WindowManager, name)
