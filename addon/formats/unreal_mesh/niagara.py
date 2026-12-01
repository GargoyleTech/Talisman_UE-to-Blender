"""Generic UE 4.26-5.7 Niagara package browser, session, and import operator."""

from __future__ import annotations

from dataclasses import dataclass
import json

import bpy

from ...core.blender.reporting import SQEX_LoggedOperator, report
from ...games import package_browser
from ...language import strings
from ...ui.textures import (
    TEXTURE_OPTION_NAMES,
    draw_texture_options,
    texture_options,
    texture_properties,
)
from ..niagara.package_data import decode_package
from ..niagara.resources import import_mesh_resources
from ..niagara.runtime import batch_visibility, import_simulation
from . import importer, session


_BROWSER = package_browser.make_state(
    strings.LABEL_UNREAL_NIAGARA_ASSETS, file_icon="PARTICLES"
)
_INDEX: dict[tuple[str, str], list[str]] = {}


def _config_properties():
    properties = importer._configuration_properties()
    return {key: properties[key] for key in ("cue4parse_profile", "path_filter")}


def _key(context, operator):
    return (
        session.source_id(
            importer._paths(context, operator, validate=False),
            importer._game_version(context, operator),
        ),
        operator.path_filter.strip(),
    )


def _selected_paths(context, operator) -> list[str]:
    if operator.virtual_path.strip():
        return [operator.virtual_path.strip().replace("\\", "/")]
    index = _INDEX.get(_key(context, operator))
    if index is None:
        raise ValueError(strings.MESSAGE_LOAD_THE_NIAGARA_LIST_FIRST)
    paths = package_browser.selected_paths(context, _BROWSER)
    if not paths:
        raise ValueError(
            strings.MESSAGE_SELECT_AT_LEAST_ONE_NIAGARA_SYSTEM_IN_THE_PACKAGE_BROWSER
        )
    if any(path not in index for path in paths):
        raise ValueError(
            strings.MESSAGE_REFRESH_THE_NIAGARA_LIST_AFTER_CHANGING_THE_GAME_PROFILE
        )
    return paths


class GenericNiagaraSession(session.GenericSession):
    """GenericSession with per-session Niagara compilation and resource caches."""

    def __init__(self, paths, version, **options):
        super().__init__(paths, version, nanite_mode="FALLBACK", **options)
        self._niagara_programs = {}
        self._niagara_program_meta = {}
        self._niagara_sim_failures = {}
        self._niagara_dumps = {}
        self._niagara_captures = {}
        self._niagara_disassembly = {}
        self._niagara_shader_archives = None
        self._niagara_shader_archives_stack = None
        self._niagara_emitter_templates = {}
        self._niagara_renderer_meshes = {}
        self._niagara_mesh_bounds = {}
        self._niagara_vab_meshes = {}
        self._niagara_visibility_queue = None

    def __exit__(self, _exc_type, _exc, _traceback):
        try:
            if self._niagara_shader_archives_stack is not None:
                self._niagara_shader_archives_stack.close()
                self._niagara_shader_archives_stack = None
                self._niagara_shader_archives = None
        finally:
            super().__exit__(_exc_type, _exc, _traceback)


@dataclass
class NiagaraImportResult:
    collection: object = None
    objects: tuple = ()
    used_fallback: bool = False
    failure: str = ""
    warnings: tuple = ()


def import_generic_niagara_system(
    context,
    asset_path: str,
    mounted: GenericNiagaraSession,
    *,
    collection=None,
    parent=None,
    scale_factor: float = 0.01,
    activation_frames=None,
    deactivation_frames=None,
    select: bool = False,
    user_overrides=None,
    mesh_fallback: bool = True,
) -> NiagaraImportResult:
    """Import one mounted UE 4.26-5.7 NiagaraSystem or recover its mesh references."""
    sim_failures = getattr(mounted, "_niagara_sim_failures", None)
    failure_key = (
        asset_path.casefold(),
        tuple(sorted((user_overrides or {}).items())),
    )
    if sim_failures is not None and failure_key in sim_failures:
        reason = sim_failures[failure_key]
    else:
        try:
            imported = import_simulation(
                context,
                asset_path,
                mounted,
                collection=collection,
                parent=parent,
                scale_factor=scale_factor,
                activation_frames=activation_frames,
                deactivation_frames=deactivation_frames,
                user_overrides=user_overrides,
            )
        except Exception as exc:
            reason = str(exc)
            print(f"[Niagara simulation WARNING] {asset_path}: {reason}")
            if sim_failures is not None and failure_key not in getattr(
                mounted, "_niagara_programs", ()
            ):
                sim_failures[failure_key] = reason
        else:
            omitted = json.loads(imported.get("ue_niagara_omitted_emitters", "[]"))
            omitted_events = json.loads(imported.get("ue_niagara_omitted_events", "[]"))
            omitted_collisions = json.loads(imported.get("ue_niagara_omitted_collisions", "[]"))
            approximate_spaces = json.loads(imported.get("ue_niagara_event_space_previews", "[]"))
            default_mesh_samples = json.loads(imported.get("ue_niagara_default_mesh_samples", "[]"))
            scene_collision = imported.get("ue_niagara_scene_collision_preview")
            warnings = tuple(
                message for message in (
                    strings.MESSAGE_NIAGARA_OMITTED_EMITTERS.format(emitters=", ".join(omitted)) if omitted else None,
                    strings.MESSAGE_NIAGARA_OMITTED_EVENTS.format(emitters=", ".join(omitted_events)) if omitted_events else None,
                    strings.MESSAGE_NIAGARA_OMITTED_COLLISIONS.format(emitters=", ".join(omitted_collisions)) if omitted_collisions else None,
                    strings.MESSAGE_NIAGARA_EVENT_SPACE_APPROXIMATION.format(emitters=", ".join(approximate_spaces)) if approximate_spaces else None,
                    strings.MESSAGE_NIAGARA_DEFAULT_MESH_SAMPLES.format(emitters=", ".join(default_mesh_samples)) if default_mesh_samples else None,
                    strings.MESSAGE_NIAGARA_SCENE_COLLISION_PREVIEW.format(collection=scene_collision) if scene_collision else None,
                ) if message
            )
            return NiagaraImportResult(
                imported, tuple(imported.all_objects), warnings=warnings
            )

    if not mesh_fallback:
        return NiagaraImportResult(used_fallback=True, failure=reason)
    try:
        package = decode_package(mounted.niagara_asset(asset_path), asset_path)
        fallback = import_mesh_resources(
            context,
            package,
            mounted,
            profile=mounted.profile,
            scale_factor=scale_factor,
            parent_collection=collection,
            select=select,
        )
    except Exception as exc:
        print(f"[Niagara resource WARNING] {asset_path}: {exc}")
        return NiagaraImportResult(used_fallback=True, failure=f"{reason}\n{exc}")
    return NiagaraImportResult(
        fallback.collection,
        fallback.objects,
        used_fallback=True,
        failure=reason,
        warnings=(*fallback.warnings, *fallback.failures),
    )


class SQEX_OT_index_generic_unreal_niagara(SQEX_LoggedOperator):
    bl_idname = "wm.sqex_index_generic_unreal_niagara"
    bl_label = strings.LABEL_LOAD_REFRESH_NIAGARA_LIST
    bl_description = strings.GENERIC_NIAGARA_INDEX_DESCRIPTION
    bl_options = {"INTERNAL"}

    def execute(self, context):
        try:
            with session.GenericSession(
                importer._paths(context, self),
                importer._game_version(context, self),
            ) as mounted:
                index = mounted.request(
                    {
                        "action": "generic_asset_index",
                        "assetClass": "NiagaraSystem",
                        "pathFilter": self.path_filter.strip(),
                    }
                )["index"]
            paths = [item["path"] for item in index.get("assets") or []]
            _INDEX[_key(context, self)] = paths
            package_browser.activate(
                context,
                _BROWSER,
                paths,
                dialog_operator=SQEX_OT_import_generic_unreal_niagara.bl_idname,
            )
            for warning in index.get("warnings") or []:
                print(f"[Unreal Niagara WARNING] {warning}")
            report(
                self,
                {"WARNING"} if index.get("warnings") else {"INFO"},
                strings.MESSAGE_FOUND_NIAGARA_ASSETS.format(count=(len(paths))),
            )
            return {"FINISHED"}
        except Exception as exc:
            report(
                self,
                {"ERROR"},
                strings.MESSAGE_NIAGARA_INDEXING_FAILED.format(exc=(exc)),
            )
            return {"CANCELLED"}


SQEX_OT_index_generic_unreal_niagara.__annotations__ = _config_properties()


class SQEX_OT_import_generic_unreal_niagara(SQEX_LoggedOperator):
    bl_idname = "import_scene.sqex_generic_unreal_niagara"
    bl_label = strings.LABEL_IMPORT_GENERIC_UNREAL_NIAGARA
    bl_description = strings.GENERIC_NIAGARA_DESCRIPTION
    bl_options = {"REGISTER", "UNDO"}
    _persisted_props = (
        "cue4parse_profile",
        "path_filter",
        "scale_factor",
        "import_textures",
        *TEXTURE_OPTION_NAMES,
    )

    virtual_path: bpy.props.StringProperty(
        name=strings.LABEL_NIAGARA_PACKAGE,
        description=strings.GENERIC_PACKAGE_PATH,
    )
    scale_factor: bpy.props.FloatProperty(
        name=strings.LABEL_SCALE,
        default=0.01,
        min=0.000001,
        max=100,
        description=strings.SHARED_SCALE_FACTOR,
    )
    import_textures: bpy.props.BoolProperty(
        name=strings.LABEL_IMPORT_TEXTURES,
        default=True,
        description=strings.REBIRTH_MEC_IMPORT_TEXTURES,
    )
    __annotations__.update(_config_properties())
    __annotations__.update(texture_properties())

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def invoke(self, context, _event):
        self._load_last_import_settings(context)
        self.virtual_path = ""
        self._browser_key = _key(context, self)
        package_browser.activate(
            context,
            _BROWSER,
            _INDEX.get(self._browser_key) or [],
            dialog_operator=self.bl_idname,
        )
        return package_browser.invoke_dialog(self, context, width=1050)

    def check(self, context):
        key = _key(context, self)
        if key != getattr(self, "_browser_key", None):
            package_browser.activate(
                context,
                _BROWSER,
                _INDEX.get(key) or [],
                dialog_operator=self.bl_idname,
            )
            self._browser_key = key
        return True

    def draw(self, context):
        layout = self.layout
        importer._draw_profile_selector(layout, context, self)
        layout.label(
            text=strings.LABEL_USES_THE_SAME_GAME_PATHS_MAPPINGS_KEY_AND_OODLE_SETTINGS_AS_GE,
            icon="PREFERENCES",
        )
        layout.prop(self, "path_filter")
        refresh = layout.operator(
            SQEX_OT_index_generic_unreal_niagara.bl_idname, icon="FILE_REFRESH"
        )
        refresh.cue4parse_profile = self.cue4parse_profile
        refresh.path_filter = self.path_filter
        package_browser.draw(layout, context, _BROWSER, rows=7)
        layout.prop(self, "virtual_path")
        layout.prop(self, "scale_factor")
        layout.prop(self, "import_textures")
        textures = layout.column()
        textures.enabled = self.import_textures
        draw_texture_options(textures, self)

    def cancel(self, context):
        package_browser.close_dialog(self)
        self._save_last_import_settings(context)

    def execute(self, context):
        package_browser.close_dialog(self)
        try:
            paths = importer._paths(context, self)
            game_version = importer._game_version(context, self)
            pbr_mapping = importer._pbr_mapping(context, self)
            selected_paths = _selected_paths(context, self)
            simulations = fallback_meshes = failures = partial = 0
            with GenericNiagaraSession(
                paths,
                game_version,
                pbr_mapping=pbr_mapping,
                import_textures=self.import_textures,
                **texture_options(self),
            ) as mounted, batch_visibility(context, mounted):
                for asset_path in selected_paths:
                    result = import_generic_niagara_system(
                        context,
                        asset_path,
                        mounted,
                        scale_factor=self.scale_factor,
                        select=True,
                    )
                    if result.collection is None:
                        failures += 1
                    elif result.used_fallback:
                        fallback_meshes += len(result.objects)
                    else:
                        simulations += 1
                        partial += bool(result.warnings)
                    for warning in result.warnings:
                        print(f"[Niagara WARNING] {asset_path}: {warning}")
        except Exception as exc:
            report(
                self,
                {"ERROR"},
                strings.MESSAGE_NIAGARA_IMPORT_FAILED.format(exc=exc),
            )
            return {"CANCELLED"}
        if not (simulations or fallback_meshes):
            report(
                self,
                {"WARNING"},
                strings.MESSAGE_NO_NIAGARA_SYSTEMS_OR_MESHES_IMPORTED,
            )
            return {"CANCELLED"}
        self._save_last_import_settings(context)
        report(
            self,
            {"WARNING"} if failures or fallback_meshes or partial else {"INFO"},
            strings.MESSAGE_IMPORTED_NIAGARA_SYSTEMS_AND_MESHES.format(
                systems=simulations, meshes=fallback_meshes
            )
            + (
                strings.MESSAGE_NIAGARA_PARTIAL_IMPORTS_SEE_CONSOLE.format(
                    count=partial
                )
                if partial
                else ""
            )
            + (
                strings.MESSAGE_RESOURCE_FAILURE_S_SEE_CONSOLE.format(count=failures)
                if failures
                else ""
            ),
        )
        return {"FINISHED"}


CLASSES = (
    SQEX_OT_index_generic_unreal_niagara,
    SQEX_OT_import_generic_unreal_niagara,
)
