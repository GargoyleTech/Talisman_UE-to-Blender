"""Rebirth Niagara import, package browser and generic-material session."""

from dataclasses import dataclass
import json
import os

import bpy

from ....core.blender.reporting import SQEX_LoggedOperator, report
from ....core.package_utils import addon_package_name
from ....formats.niagara.package_data import decode_package
from ....formats.niagara.resources import import_mesh_resources
from ....formats.unreal_mesh.session import GenericSession
from ....formats.unreal_package.paths import _game_asset_path_to_virtual_uasset
from ....formats.unreal_package.session import BridgeRequestError, _run_gargoyle_asset_request
from ....language import strings
from ....ui.textures import TEXTURE_OPTION_NAMES, draw_texture_options, texture_options, texture_properties
from ... import package_browser
from ..materials import rmi_particle
from ..profile import PROFILE


DEFAULT_FOLDER = "End/Content/Effect"
_BROWSER = package_browser.make_state(
    strings.LABEL_NIAGARA_SYSTEMS, initial_directory=DEFAULT_FOLDER, root_directory="End/Content", file_icon="PARTICLES",
)
_INDEX_KEY = None


def _paths(context):
    addon = context.preferences.addons.get(addon_package_name(__package__))
    if addon is None:
        raise RuntimeError(strings.MESSAGE_TALISMAN_PREFERENCES_ARE_UNAVAILABLE)
    paths = PROFILE.paths_from_preferences(addon.preferences, bpy.path.abspath)
    if not paths.install_root or not os.path.isdir(paths.install_root):
        raise FileNotFoundError(strings.MESSAGE_SET_A_VALID_FINAL_FANTASY_VII_REBIRTH_INSTALL_FOLDER)
    for path, label in ((paths.oodle_dll, "Oodle DLL"), (paths.usmap_path, "Rebirth .usmap")):
        if path and not os.path.isfile(path):
            raise FileNotFoundError(strings.MESSAGE_THE_CONFIGURED_DOES_NOT_EXIST.format(label=(label)))
    return paths


class NiagaraSession(GenericSession):
    """Use Rebirth mesh decoding, Particle presets, and generic fallback materials."""

    def __init__(self, paths, **options):
        super().__init__(paths, "GAME_FinalFantasy7Rebirth", nanite_mode="FALLBACK", **options)
        self._niagara_programs = {}
        self._niagara_program_meta = {}
        self._niagara_sim_failures = {}
        self._niagara_captures = {}
        self._niagara_disassembly = {}
        self._niagara_shader_archives = None
        self._niagara_shader_archives_stack = None
        self._niagara_emitter_templates = {}
        self._niagara_renderer_meshes = {}
        self._niagara_material_properties = {}
        self._niagara_mesh_bounds = {}
        self._niagara_vab_meshes = {}
        self._niagara_visibility_queue = None
        # Keep native Rebirth geometry/export decoding. Material and texture
        # inventories and images use GenericSession.generic_* operations.
        self.profile = PROFILE

    def __exit__(self, _exc_type, _exc, _traceback):
        try:
            if self._niagara_shader_archives_stack is not None:
                self._niagara_shader_archives_stack.close()
                self._niagara_shader_archives_stack = None
                self._niagara_shader_archives = None
        finally:
            super().__exit__(_exc_type, _exc, _traceback)

    def request(self, payload, *, report_errors=True):
        if payload.get("action") in {"generic_material", "generic_texture"}:
            # Rebirth does not load the generic provider's virtual-path aliases.
            # Keep the object selector while addressing the mounted package.
            virtual = _game_asset_path_to_virtual_uasset(payload.get("assetPath"), profile=PROFILE)
            if virtual:
                payload = dict(payload, assetPath=virtual)
        return super().request(payload, report_errors=report_errors)

    def _particle_properties(self, path):
        asset = _game_asset_path_to_virtual_uasset(path, profile=PROFILE)
        if asset is None or rmi_particle._particle_name(path) == 'RM_Particle':
            return {}
        key = asset.casefold()
        if key not in self._niagara_material_properties:
            try:
                data = self.request({'action': 'material', 'assetPath': asset}, report_errors=False).get('material') or {}
            except BridgeRequestError:
                data = {}
            self._niagara_material_properties[key] = data
        return self._niagara_material_properties[key]

    def build_niagara_material(self, name, path, data, loader, **bindings):
        from ....formats.unreal_mesh.materials import build_material

        material = rmi_particle.build_material(
            name, path, self._particle_properties(path), loader, read_parent=self._particle_properties,
            **bindings,
        )
        return material if material is not None else build_material(name, path, data, loader)


def batch_niagara_visibility(context, session):
    from ....formats.niagara.runtime import batch_visibility

    return batch_visibility(context, session)


def _mesh_resource_package(session, asset_path):
    from ....formats.niagara.compiler import _capture_package
    from ....formats.niagara.compiler.vertex_animation import mesh_renderer_material_bindings

    report = session.niagara_asset(asset_path)
    bindings = {}
    try:
        _, captures = _capture_package(session, asset_path)
    except (AttributeError, RuntimeError, OSError, ValueError):
        captures = {}
    for index, (data, metadata) in captures.items():
        if metadata.get('classPath') != '/Script/Niagara.NiagaraMeshRendererProperties':
            continue
        try:
            bindings[index] = mesh_renderer_material_bindings(data, metadata)
        except (KeyError, ValueError):
            continue
    return decode_package(report, asset_path, mesh_material_bindings=bindings)


@dataclass
class NiagaraImportResult:
    collection: object = None
    objects: tuple = ()
    used_fallback: bool = False
    failure: str = ""
    warnings: tuple = ()


def import_niagara_system(context, asset_path, session, *, collection=None, parent=None,
                         scale_factor=0.01, activation_frames=None, deactivation_frames=None,
                         select=False, user_overrides=None, mesh_fallback=True):
    """Import one mounted system or recover its explicit mesh references."""
    sim_failures = getattr(session, "_niagara_sim_failures", None)
    failure_key = (asset_path.casefold(), tuple(sorted((user_overrides or {}).items())))
    if sim_failures is not None and failure_key in sim_failures:
        reason = sim_failures[failure_key]
    else:
        try:
            from ....formats.niagara.runtime import import_simulation

            imported = import_simulation(
                context, asset_path, session, collection=collection, parent=parent,
                scale_factor=scale_factor, activation_frames=activation_frames,
                deactivation_frames=deactivation_frames,
                user_overrides=user_overrides,
            )
        except Exception as exc:
            reason = str(exc)
            print(f"[Niagara simulation WARNING] {asset_path}: {reason}")
            if sim_failures is not None and failure_key not in getattr(session, "_niagara_programs", ()):
                sim_failures[failure_key] = reason
        else:
            omitted = json.loads(imported.get("ue_niagara_omitted_emitters", "[]"))
            warnings = (strings.MESSAGE_NIAGARA_OMITTED_EMITTERS.format(emitters=", ".join(omitted)),) if omitted else ()
            return NiagaraImportResult(imported, tuple(imported.all_objects), warnings=warnings)

    if not mesh_fallback:
        return NiagaraImportResult(used_fallback=True, failure=reason)
    try:
        package = _mesh_resource_package(session, asset_path)
        fallback = import_mesh_resources(
            context, package, session, profile=PROFILE, scale_factor=scale_factor,
            parent_collection=collection, select=select,
        )
    except Exception as exc:
        print(f"[Niagara resource WARNING] {asset_path}: {exc}")
        return NiagaraImportResult(used_fallback=True, failure=f"{reason}\n{exc}")
    return NiagaraImportResult(fallback.collection, fallback.objects, used_fallback=True,
                               failure=reason, warnings=(*fallback.warnings, *fallback.failures))


def refresh_index(context, folder=DEFAULT_FOLDER, *, force=False):
    global _INDEX_KEY
    paths = _paths(context)
    folder = folder.strip().replace("\\", "/").strip("/")
    key = (paths, folder)
    if force or key != _INDEX_KEY:
        response = _run_gargoyle_asset_request(
            paths.install_root, paths.oodle_dll, paths.usmap_path,
            {"action": "niagara_index", "pathFilter": folder}, profile=PROFILE,
        )
        index = response.get("index")
        if not isinstance(index, dict):
            raise RuntimeError(strings.MESSAGE_THE_BUNDLED_BRIDGE_DOES_NOT_SUPPORT_NIAGARA_INDEXING_REINSTALL)
        if index.get("failures") and not index.get("readablePackages"):
            raise ValueError(strings.MESSAGE_NO_READABLE_PACKAGE_HEADERS_WERE_FOUND_IN_THIS_FOLDER)
        _BROWSER["paths"] = list(index.get("paths") or [])
        _INDEX_KEY = key
    return _BROWSER["paths"]


def _activate(context, paths, folder):
    folder = folder.strip().replace("\\", "/").strip("/")
    _BROWSER["directory"] = folder if folder.startswith("End/Content") and any(
        p.startswith(folder + "/") for p in paths) else "End/Content"
    package_browser.activate(context, _BROWSER, paths,
                             dialog_operator=FF7R_REBIRTH_OT_import_niagara_game_packages.bl_idname)


class FF7R_REBIRTH_OT_refresh_niagara_assets(SQEX_LoggedOperator):
    bl_idname = "wm.ff7r_rebirth_refresh_niagara_assets"
    bl_label = strings.LABEL_REFRESH_NIAGARA_ASSETS
    bl_description = strings.REBIRTH_NIAGARA_REFRESH
    bl_options = {'INTERNAL'}
    path_filter: bpy.props.StringProperty(options={'HIDDEN'})

    def execute(self, context):
        try:
            _activate(context, refresh_index(context, self.path_filter, force=True), self.path_filter)
        except Exception as exc:
            report(self, {'ERROR'}, strings.MESSAGE_NIAGARA_ASSET_LIST_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        return {'FINISHED'}


class FF7R_REBIRTH_OT_import_niagara_game_packages(SQEX_LoggedOperator):
    bl_idname = "import_scene.ff7r_rebirth_niagara_game_packages"
    bl_label = strings.LABEL_NIAGARA_FROM_REBIRTH_PACKAGES
    bl_description = strings.REBIRTH_NIAGARA_DESCRIPTION
    bl_options = {'REGISTER', 'UNDO'}
    _persisted_props = ("scale_factor", "import_textures", *TEXTURE_OPTION_NAMES)

    virtual_path: bpy.props.StringProperty(
        name=strings.LABEL_ASSET_PATH, description=strings.REBIRTH_NIAGARA_VIRTUAL_PATH, options={'HIDDEN'},
    )
    path_filter: bpy.props.StringProperty(
        name=strings.LABEL_ASSET_FOLDER, default=DEFAULT_FOLDER, description=strings.REBIRTH_NIAGARA_FOLDER,
    )
    scale_factor: bpy.props.FloatProperty(
        name=strings.LABEL_SCALE, default=0.01, min=0.000001, max=100, description=strings.SHARED_SCALE_FACTOR,
    )
    import_textures: bpy.props.BoolProperty(
        name=strings.LABEL_IMPORT_TEXTURES, default=True, description=strings.REBIRTH_MEC_IMPORT_TEXTURES,
    )
    __annotations__.update(texture_properties())

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, _event):
        try:
            self._load_last_import_settings(context)
            self.virtual_path = ""
            _activate(context, refresh_index(context, self.path_filter), self.path_filter)
        except Exception as exc:
            report(self, {'ERROR'}, strings.MESSAGE_NIAGARA_ASSET_LIST_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        return package_browser.invoke_dialog(self, context, width=1000)

    def draw(self, context):
        layout = self.layout
        folder = layout.row(align=True)
        folder.prop(self, "path_filter")
        folder.operator(FF7R_REBIRTH_OT_refresh_niagara_assets.bl_idname,
                        text=strings.LABEL_REFRESH_ASSETS, icon="FILE_REFRESH").path_filter = self.path_filter
        package_browser.draw(layout, context, _BROWSER)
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
            paths = _paths(context)
            if self.virtual_path.strip():
                path = self.virtual_path.strip().replace("\\", "/")
                virtual = _game_asset_path_to_virtual_uasset(path, profile=PROFILE)
                if not virtual:
                    raise ValueError(strings.MESSAGE_USE_A_MOUNTED_REBIRTH_UASSET_PATH_OR_A_GAME_OBJECT_PATH)
                selected_paths = [virtual]
            else:
                selected_paths = package_browser.selected_paths(context, _BROWSER)
            if not selected_paths:
                raise ValueError(strings.MESSAGE_SELECT_AT_LEAST_ONE_NIAGARA_SYSTEM_IN_THE_PACKAGE_BROWSER)
            simulations = fallback_meshes = failures = partial = 0
            with NiagaraSession(paths, import_textures=self.import_textures, **texture_options(self)) as mounted, \
                    batch_niagara_visibility(context, mounted):
                for asset_path in selected_paths:
                    result = import_niagara_system(context, asset_path, mounted,
                                                  scale_factor=self.scale_factor, select=True)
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
            report(self, {'ERROR'}, strings.MESSAGE_NIAGARA_IMPORT_FAILED.format(exc=exc))
            return {'CANCELLED'}
        if not (simulations or fallback_meshes):
            report(self, {'WARNING'}, strings.MESSAGE_NO_NIAGARA_SYSTEMS_OR_MESHES_IMPORTED)
            return {'CANCELLED'}
        self._save_last_import_settings(context)
        report(self, {'WARNING'} if failures or fallback_meshes or partial else {'INFO'},
               strings.MESSAGE_IMPORTED_NIAGARA_SYSTEMS_AND_MESHES.format(
                   systems=simulations, meshes=fallback_meshes)
               + (strings.MESSAGE_NIAGARA_PARTIAL_IMPORTS_SEE_CONSOLE.format(count=partial) if partial else "")
               + (strings.MESSAGE_RESOURCE_FAILURE_S_SEE_CONSOLE.format(count=failures) if failures else ""))
        return {'FINISHED'}


CLASSES = (FF7R_REBIRTH_OT_refresh_niagara_assets, FF7R_REBIRTH_OT_import_niagara_game_packages)
