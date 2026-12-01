"""Browse and import maps and character data directly from Rebirth packages."""

from __future__ import annotations

from ....language import strings

import json
import os
import re
import tempfile
import traceback
from contextlib import ExitStack, nullcontext
from pathlib import Path

import bpy
from bpy_extras import anim_utils

from ....core.profiles import GamePaths
from ..profile import PROFILE as REBIRTH_PROFILE
from ....formats.mec.importer import import_umap_paths
from ....formats.mec.material import image_loader_override
from ....ui.textures import TEXTURE_OPTION_NAMES, texture_properties, texture_options, draw_texture_options
from ....formats.ue_map.package_importer import MapBrowserState, PackageMapSource, make_package_map_importer, component_options
from ....formats.ue_map.streaming import StreamingMapQueue
from ....formats.ue_map.landscapes import import_options as landscape_options
from ....formats.ue_map import collision, map_import
from ....formats.bnm import parser as bnm_parser
from ....formats.bnm import storage as bnm_storage
from ..materials import rmi_particle, rmi_surface
from ....core.blender.reporting import SQEX_LoggedOperator, report
from ....core.package_utils import addon_package_name
from ....core.blender.mouth_rig import generate_mouth_rig
from ....formats.kdi.drivers import (
    AXIS_ORDER_ITEMS,
    COORDINATE_PROFILE_PACKAGE_SKELETON_ROLL_90,
    COORDINATE_PROFILE_REFERENCE,
    COORDINATE_PROFILE_SOURCE_AXES,
    coordinate_profile_axis_order,
)
from ....core.blender.skeletons import (
    _bones_from_gargoyle,
    build_armature_from_bones,
    FACE_FORWARD_UNREAL,
    AXIS_ORDER_UNREAL,
    AXIS_ORDER_PROPERTY,
)
from ... import package_browser
from ....ui.mesh_importer import (
    SKELETAL_OPTION_NAMES,
)
from ....formats.unreal_package.importer import (
    MeshBrowserState, PackageMeshSource, make_package_mesh_importer,
)
from . import effects
from .niagara import NiagaraSession, batch_niagara_visibility


# Compatibility adapters preserve the Rebirth-facing API used by older scripts.
# General importers depend on formats.unreal_package directly.
from ....formats import unreal_package as package_runtime
from ....formats.unreal_package.indexing import MeshAssetIndex, AnimationAssetIndex
from ....formats.unreal_package.session import BridgeRequestError
from ....formats.unreal_package import (  # noqa: F401 - compatibility reexports
    _package_config_key, _mesh_disk_cache_path, _natural_path_key,
    _load_mesh_disk_cache, _save_mesh_disk_cache, _package_search_terms,
    _path_matches_package_search, _search_virtual_paths,
    _static_mesh_material, _apply_face_y_forward,
    _create_variant_bone_collections, _restrict_skeleton_to_referenced_bones,
    _normalize_offset_faces_mode, _face_y_forward_enabled,
    KDI_COORDINATE_PROFILE_PROPERTY, SKELETON_ASSET_PATH_PROPERTY,
    OFFSET_FACES_NONE, OFFSET_FACES_BAKED, OFFSET_FACES_MODIFIER, OFFSET_FACES_ITEMS,
    ATTACHMENT_SOCKETS_NONE, ATTACHMENT_SOCKETS_EMPTIES, ATTACHMENT_SOCKETS_BONES,
    ATTACHMENT_SOCKETS_ITEMS, FACE_FORWARD_ITEMS,
    _ensure_scene_collection, _layer_collection_for, _active_collection,
    _adopt_new_scene_collections,
)


def _gargoyle_command(game_root, oodle_dll, usmap_path, output_json,
                      profile=REBIRTH_PROFILE, aes_key="", **options):
    return package_runtime._gargoyle_command(
        game_root, oodle_dll, usmap_path, output_json,
        profile=profile, aes_key=aes_key, **options,
    )


def _run_gargoyle(*args, profile=REBIRTH_PROFILE, **kwargs):
    return package_runtime._run_gargoyle(*args, profile=profile, **kwargs)


def _run_gargoyle_asset_request(*args, profile=REBIRTH_PROFILE, **kwargs):
    return package_runtime._run_gargoyle_asset_request(*args, profile=profile, **kwargs)


def _mesh_package_signature(game_root, profile=REBIRTH_PROFILE):
    return package_runtime._mesh_package_signature(game_root, profile=profile)


def _texture_package_path(game_path, *, profile=REBIRTH_PROFILE):
    return package_runtime._texture_package_path(game_path, profile=profile)


def _game_asset_path_to_virtual_uasset(asset_path, *, profile=REBIRTH_PROFILE):
    return package_runtime._game_asset_path_to_virtual_uasset(asset_path, profile=profile)


class PackageAssetSession(package_runtime.PackageAssetSession):
    def __init__(self, *args, profile=REBIRTH_PROFILE, **kwargs):
        super().__init__(*args, profile=profile, **kwargs)

    def material_instance(self, asset_path, *, report_errors=True):
        if rmi_particle._particle_name(asset_path) == 'RM_Particle':
            return {}
        return super().material_instance(asset_path, report_errors=report_errors)


def _mesh_hooks():
    return package_runtime.MeshImportHooks(
        material_builder=_build_mesh_material,
        initialize_object=rmi_surface.initialize_external_emissive_context,
        configure_binding=rmi_surface.configure_limbal_eye_drivers,
    )


def _build_mesh_material(name, path, data, session):
    surface = rmi_surface.build_material(name, path, data, session)
    if surface is not None:
        return surface

    def read_parent(parent):
        virtual_path = _game_asset_path_to_virtual_uasset(parent)
        if virtual_path and hasattr(session, 'material_instance'):
            try:
                if isinstance(session, package_runtime.PackageAssetSession):
                    return session.material_instance(virtual_path, report_errors=False)
                return session.material_instance(virtual_path)
            except BridgeRequestError:
                pass
        return {}

    return rmi_particle.build_material(name, path, data, session, read_parent=read_parent)


def import_static_mesh_asset(*args, **kwargs):
    kwargs.setdefault("hooks", _mesh_hooks())
    return package_runtime.import_static_mesh_asset(*args, **kwargs)


def import_skeletal_mesh_asset(*args, **kwargs):
    kwargs.setdefault("hooks", _mesh_hooks())
    return package_runtime.import_skeletal_mesh_asset(*args, **kwargs)


def bind_skeletal_mesh_object(*args, **kwargs):
    kwargs.setdefault("hooks", _mesh_hooks())
    return package_runtime.bind_skeletal_mesh_object(*args, **kwargs)


class PackageStaticMeshResolver(package_runtime.PackageStaticMeshResolver):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("hooks", _mesh_hooks())
        super().__init__(*args, **kwargs)


class PackageSkeletalMeshResolver(package_runtime.PackageSkeletalMeshResolver):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("hooks", _mesh_hooks())
        super().__init__(*args, **kwargs)


_VIRTUAL_UMAPS: list[str] = []
_ALL_VIRTUAL_UMAPS: list[str] = []
_UMAP_INCLUDE_AUTO_GEN_COLLISION = False
_CACHE_KEY: tuple[str, str, str] | None = None
_VIRTUAL_KDIS: list[str] = []
_KDI_CACHE_KEY: tuple[str, str, str] | None = None
_VIRTUAL_SKELETONS: list[str] = []
_SKELETON_CACHE_KEY: tuple[str, str, str] | None = None
_VIRTUAL_STATIC_MESHES: list[str] = []
_VIRTUAL_SKELETAL_MESHES: list[str] = []
_MESH_CACHE_KEY: tuple[str, str, str] | None = None
_MESH_CACHE_SOURCE = ""
_STATIC_MESH_BROWSER = package_browser.make_state(
    strings.LABEL_STATICMESH_ASSETS_C42540B4, initial_directory="End/Content", file_icon="MESH_DATA"
)
_SKELETAL_MESH_BROWSER = package_browser.make_state(
    strings.LABEL_SKELETALMESH_ASSETS_9B06C3A2, initial_directory="End/Content", file_icon="ARMATURE_DATA"
)
_UMAP_BROWSER = package_browser.make_state(
    strings.LABEL_REBIRTH_UMAP_ASSETS,
    initial_directory="End/Content/Level/Game/Field",
    root_directory="End/Content",
    file_icon="FILE",
)

_VIRTUAL_ANIMATIONS: list[str] = []
_ANIMATION_CACHE_KEY: tuple[str, str, str, str] | None = None
_VIRTUAL_CUTSCENES: list[str] = []
_CUTSCENE_CACHE_KEY: tuple[str, str, str] | None = None

DEFAULT_STATIC_MESH_PATH = (
    "End/Content/Environment/Machine/Model/Machine_MagicStore_01A.uasset"
)

# These are the three resident-continent TargetLocation values serialized in
# 0001-WORLD's EndStreamingVolume actors.  They match the WorldTransform
# translations in the matching NaviMap settings.  The MEC renderer adds one of
# them as MassiveEnvironmentOrigin before drawing a continent's local geometry.
MEC_CONTINENTS = {
    "EAST": {
        "label": "East (1xxx)",
        "root_map": "1000-EASTC",
        "level_prefix": "1",
        "origin_ue": (400000.0, 200000.0, 0.0),
    },
    "WEST": {
        "label": "West (2xxx)",
        "root_map": "2000-WESTC",
        "level_prefix": "2",
        "origin_ue": (-630000.0, 480000.0, 0.0),
    },
    "NORTH": {
        "label": "North (3xxx)",
        "root_map": "3000-NORTC",
        "level_prefix": "3",
        "origin_ue": (-160000.0, -700000.0, 0.0),
    },
}
MEC_NEARBY_DEFAULT_VIEW_DISTANCE = 300.0


def _addon_package_name() -> str:
    return addon_package_name(__package__)


def _preferences(context):
    addon = context.preferences.addons.get(_addon_package_name())
    return addon.preferences if addon else None


def _validate_paths(game_root: str, oodle_dll: str, usmap_path: str) -> None:
    if not game_root or not os.path.isdir(game_root):
        raise FileNotFoundError(strings.MESSAGE_SET_A_VALID_FINAL_FANTASY_VII_REBIRTH_INSTALL_FOLDER)
    if oodle_dll and not os.path.isfile(oodle_dll):
        raise FileNotFoundError(strings.MESSAGE_THE_CONFIGURED_OODLE_DLL_DOES_NOT_EXIST)
    if usmap_path and not os.path.isfile(usmap_path):
        raise FileNotFoundError(strings.MESSAGE_THE_CONFIGURED_REBIRTH_USMAP_FILE_DOES_NOT_EXIST)


def refresh_umap_index(game_root: str, oodle_dll: str, usmap_path: str, *, force=False,
                       include_auto_gen_collision=False) -> list[str]:
    global _VIRTUAL_UMAPS, _ALL_VIRTUAL_UMAPS, _CACHE_KEY, _UMAP_INCLUDE_AUTO_GEN_COLLISION
    _validate_paths(game_root, oodle_dll, usmap_path)
    cache_key = _package_config_key(game_root, oodle_dll, usmap_path)
    if force or cache_key != _CACHE_KEY:
        result = _run_gargoyle(
            game_root,
            oodle_dll,
            usmap_path,
            path_filter=".umap",
        )
        _ALL_VIRTUAL_UMAPS = sorted((
            path for path in result.get("files", [])
            if path.lower().endswith(".umap")
        ), key=str.casefold)
        _CACHE_KEY = cache_key
    _UMAP_INCLUDE_AUTO_GEN_COLLISION = bool(include_auto_gen_collision)
    _VIRTUAL_UMAPS = [
        path for path in _ALL_VIRTUAL_UMAPS
        if include_auto_gen_collision or "/autogencollision/" not in path.replace("\\", "/").casefold()
    ]
    return _VIRTUAL_UMAPS


def _continent_origin_in_blender(continent: str, scale_factor: float) -> tuple[float, float, float]:
    """Convert an Unreal TargetLocation to this add-on's Blender coordinates."""
    x, y, z = MEC_CONTINENTS[continent]["origin_ue"]
    return x * scale_factor, -y * scale_factor, z * scale_factor


def _aabb_intersects_sphere(bounds_min, bounds_max, center, radius: float) -> bool:
    """Whether the nearest point of a Blender-space AABB is in a sphere."""
    distance_sq = 0.0
    for value, minimum, maximum in zip(center, bounds_min, bounds_max):
        if value < minimum:
            distance_sq += (minimum - value) ** 2
        elif value > maximum:
            distance_sq += (value - maximum) ** 2
    return distance_sq <= radius * radius


# Main pre-physics <stem>_KDI.uasset plus optional secondary passes (<stem>_KDI_<suffix>);
# _Extra1 runs post-physics in-game (after Bonamik, not simulated here), so secondary passes are best-effort.
_KDI_ASSET_PATTERN = re.compile(r"_KDI(_[A-Za-z0-9_]+)?\.uasset$", re.IGNORECASE)


def refresh_kdi_index(game_root: str, oodle_dll: str, usmap_path: str, *, force=False) -> list[str]:
    global _VIRTUAL_KDIS, _KDI_CACHE_KEY
    _validate_paths(game_root, oodle_dll, usmap_path)
    cache_key = _package_config_key(game_root, oodle_dll, usmap_path)
    if force or cache_key != _KDI_CACHE_KEY:
        result = _run_gargoyle(
            game_root, oodle_dll, usmap_path,
            path_filter="_KDI",
        )
        _VIRTUAL_KDIS = sorted((
            path for path in result.get("files", [])
            if path.lower().endswith(".uasset")
            and _KDI_ASSET_PATTERN.search(os.path.basename(path)) is not None
            and "/autogencollision/" not in path.replace("\\", "/").casefold()
        ), key=str.casefold)
        _KDI_CACHE_KEY = cache_key
    return _VIRTUAL_KDIS


def _search_virtual_kdis(_self, _context, edit_text):
    return _search_virtual_paths(_VIRTUAL_KDIS, edit_text)


def refresh_skeleton_index(game_root: str, oodle_dll: str, usmap_path: str, *, force=False) -> list[str]:
    global _VIRTUAL_SKELETONS, _SKELETON_CACHE_KEY
    _validate_paths(game_root, oodle_dll, usmap_path)
    cache_key = _package_config_key(game_root, oodle_dll, usmap_path)
    if force or cache_key != _SKELETON_CACHE_KEY:
        result = _run_gargoyle(
            game_root, oodle_dll, usmap_path,
            path_filter="_Skeleton",
        )
        _VIRTUAL_SKELETONS = sorted((
            path for path in result.get("files", [])
            if path.lower().endswith(".uasset")
            and os.path.basename(path).lower().endswith("_skeleton.uasset")
            and "/autogencollision/" not in path.replace("\\", "/").casefold()
        ), key=str.casefold)
        _SKELETON_CACHE_KEY = cache_key
    return _VIRTUAL_SKELETONS


def _search_virtual_skeletons(_self, _context, edit_text):
    return _search_virtual_paths(_VIRTUAL_SKELETONS, edit_text)


_mesh_asset_index = MeshAssetIndex()
_animation_asset_index = AnimationAssetIndex()


def refresh_mesh_indices(game_root, oodle_dll, usmap_path, *, force=False):
    """Rebirth's Model-folder policy on the shared package index."""
    global _VIRTUAL_STATIC_MESHES, _VIRTUAL_SKELETAL_MESHES, _MESH_CACHE_KEY, _MESH_CACHE_SOURCE
    _validate_paths(game_root, oodle_dll, usmap_path)
    meshes = _mesh_asset_index.refresh(
        GamePaths(game_root, oodle_dll, usmap_path), REBIRTH_PROFILE,
        path_filter="/Model/", force=force,
    )
    _VIRTUAL_STATIC_MESHES, _VIRTUAL_SKELETAL_MESHES = meshes
    _MESH_CACHE_KEY, _MESH_CACHE_SOURCE = _mesh_asset_index.cache_key, _mesh_asset_index.source
    return meshes


def _search_virtual_static_meshes(_self, _context, edit_text):
    return _search_virtual_paths(
        _VIRTUAL_STATIC_MESHES, edit_text, sort_key=_natural_path_key
    )


def _search_virtual_skeletal_meshes(_self, _context, edit_text):
    return _search_virtual_paths(
        _VIRTUAL_SKELETAL_MESHES, edit_text, sort_key=_natural_path_key
    )


_MESH_SEARCH_POPULATING = False


def _mesh_search_source(operator) -> list[str]:
    if operator.mesh_search_kind == "SKELETAL":
        return _VIRTUAL_SKELETAL_MESHES
    return _VIRTUAL_STATIC_MESHES


def _populate_mesh_search(operator) -> None:
    """Populate an inline list in natural order, bypassing Blender's fuzzy ranking."""
    global _MESH_SEARCH_POPULATING
    matches = _search_virtual_paths(
        _mesh_search_source(operator),
        operator.mesh_search_text,
        sort_key=_natural_path_key,
    )
    selected_path = operator.virtual_path
    selected_index = -1
    _MESH_SEARCH_POPULATING = True
    try:
        operator.mesh_search_results.clear()
        for index, path in enumerate(matches):
            entry = operator.mesh_search_results.add()
            entry.virtual_path = path
            if path == selected_path:
                selected_index = index
        operator.mesh_search_result_index = selected_index
    finally:
        _MESH_SEARCH_POPULATING = False


def _mesh_search_filter_changed(operator, _context):
    _populate_mesh_search(operator)


def _mesh_search_selection_changed(operator, _context):
    if _MESH_SEARCH_POPULATING:
        return
    index = operator.mesh_search_result_index
    if 0 <= index < len(operator.mesh_search_results):
        operator.virtual_path = operator.mesh_search_results[index].virtual_path


class FF7R_PG_mesh_search_entry(bpy.types.PropertyGroup):
    virtual_path: bpy.props.StringProperty()


class FF7R_UL_mesh_search_results(bpy.types.UIList):
    def draw_item(
            self, _context, layout, _data, item, _icon,
            _active_data, _active_propname, _index,
    ):
        layout.label(text=item.virtual_path, icon='MESH_DATA')


def _draw_mesh_search(layout, operator) -> None:
    layout.prop(operator, "virtual_path", icon='PACKAGE')
    layout.prop(operator, "mesh_search_text", text=strings.LABEL_SEARCH, icon='VIEWZOOM')
    layout.template_list(
        FF7R_UL_mesh_search_results.__name__,
        operator.mesh_search_kind,
        operator,
        "mesh_search_results",
        operator,
        "mesh_search_result_index",
        rows=7,
    )


def refresh_animation_index(game_root, oodle_dll, usmap_path, skeleton_asset_path, *,
                            force=False, profile=REBIRTH_PROFILE, aes_key="", include_unlinked=False):
    """FF7 character-family search policy on the shared compatible-clip index."""
    global _VIRTUAL_ANIMATIONS, _ANIMATION_CACHE_KEY
    _validate_paths(game_root, oodle_dll, usmap_path)
    skeleton_asset_path = skeleton_asset_path.replace("\\", "/").lstrip("/")
    family = re.sub(r"_Skeleton$", "", Path(skeleton_asset_path).stem, flags=re.IGNORECASE)
    object_id = family.split("_", 1)[0]
    token = f"{object_id}_" if len(object_id) == 6 else family
    _VIRTUAL_ANIMATIONS = _animation_asset_index.refresh(
        GamePaths(game_root, oodle_dll, usmap_path, aes_key), profile,
        skeleton_asset_path, search_token=token, include_unlinked=include_unlinked, force=force,
    )
    _ANIMATION_CACHE_KEY = _animation_asset_index.cache_key
    return _VIRTUAL_ANIMATIONS


def _search_virtual_animations(_self, _context, edit_text):
    return _search_virtual_paths(
        _VIRTUAL_ANIMATIONS, edit_text, sort_key=_natural_path_key
    )


def refresh_cutscene_index(game_root: str, oodle_dll: str, usmap_path: str, *, force=False) -> list[str]:
    """Index cutscene roots by their required Camera sequence package."""
    global _VIRTUAL_CUTSCENES, _CUTSCENE_CACHE_KEY
    _validate_paths(game_root, oodle_dll, usmap_path)
    cache_key = _package_config_key(game_root, oodle_dll, usmap_path)
    if force or cache_key != _CUTSCENE_CACHE_KEY:
        result = _run_gargoyle(game_root, oodle_dll, usmap_path, path_filter="/Cut/Game/")
        _VIRTUAL_CUTSCENES = sorted(
            (path for path in result.get("files", [])
             if path.casefold().endswith("_camera.uasset") and "/cut/game/" in path.casefold()),
            key=str.casefold,
        )
        _CUTSCENE_CACHE_KEY = cache_key
    return _VIRTUAL_CUTSCENES


def _cutscene_display_path(virtual_path: str) -> str:
    marker = "/cut/game/"
    lowered = virtual_path.casefold()
    offset = lowered.find(marker)
    display = virtual_path[offset + len(marker):] if offset >= 0 else virtual_path
    suffix = "_Camera.uasset"
    return display[:-len(suffix)] if display.casefold().endswith(suffix.casefold()) else display


_CUTSCENE_SEARCH_POPULATING = False


def _populate_cutscene_search(operator) -> None:
    global _CUTSCENE_SEARCH_POPULATING
    matches = _search_virtual_paths(_VIRTUAL_CUTSCENES, operator.cutscene_search_text)
    _CUTSCENE_SEARCH_POPULATING = True
    try:
        operator.cutscene_search_results.clear()
        for path in matches:
            entry = operator.cutscene_search_results.add()
            entry.virtual_path = path
            entry.display_path = _cutscene_display_path(path)
    finally:
        _CUTSCENE_SEARCH_POPULATING = False


def _cutscene_search_filter_changed(operator, _context):
    _populate_cutscene_search(operator)


def _cutscene_search_selection_changed(operator, _context):
    if _CUTSCENE_SEARCH_POPULATING:
        return
    index = operator.cutscene_search_result_index
    if 0 <= index < len(operator.cutscene_search_results):
        operator.virtual_path = operator.cutscene_search_results[index].virtual_path


class FF7R_PG_cutscene_search_entry(bpy.types.PropertyGroup):
    virtual_path: bpy.props.StringProperty()
    display_path: bpy.props.StringProperty()


class FF7R_UL_cutscene_search_results(bpy.types.UIList):
    def draw_item(self, _context, layout, _data, item, _icon, _active_data, _active_propname, _index):
        layout.label(text=item.display_path, icon='SEQUENCE')


def _game_asset_path_to_virtual_umap(asset_path: str) -> str | None:
    """Convert a streamed /Game package reference to its mounted UMAP path."""
    if not isinstance(asset_path, str):
        return None
    path = asset_path.strip().strip("'")
    if "'" in path:
        path = path.split("'", 1)[1].rsplit("'", 1)[0]
    if not path.casefold().startswith("/game/"):
        return None
    package_path = path.split(".", 1)[0]
    return "End/Content/" + package_path[6:] + ".umap"


def _continent_root_streaming_map(continent: str) -> str:
    root_map = MEC_CONTINENTS[continent]["root_map"]
    return f"End/Content/Level/Game/Field/{root_map}/{root_map}.umap"


def _continent_streaming_root_candidates(
        virtual_umaps: list[str], continent: str,
) -> list[str]:
    """Find top-level field maps that own streaming volumes for a continent.

    The continent map is not the only world root.  Gold Saucer, for example,
    is ``2350-GOLDS``: it shares West's coordinate frame but owns the volumes
    that select its Square terrain.  Limit probing to a field map's root UMAP
    (``.../2350-GOLDS/2350-GOLDS.umap``), rather than opening every child
    layout/MEC package.
    """
    prefix = str(MEC_CONTINENTS[continent]["level_prefix"])
    candidates: dict[str, str] = {}
    for asset_path in virtual_umaps:
        normalized = str(asset_path).replace("\\", "/")
        parts = normalized.rsplit("/", 2)
        if len(parts) != 3:
            continue
        parent, folder, filename = parts
        if not parent.casefold().endswith("/level/game/field"):
            continue
        if not re.fullmatch(rf"{re.escape(prefix)}\d{{3}}-[^/]+", folder, re.IGNORECASE):
            continue
        if not filename.casefold().endswith(".umap"):
            continue
        if filename[:-5].casefold() != folder.casefold():
            continue
        candidates.setdefault(normalized.casefold(), normalized)

    # Include the established continent root even if a title update or an
    # incomplete mount index omitted it from the candidate listing.
    continent_root = _continent_root_streaming_map(continent)
    candidates.setdefault(continent_root.casefold(), continent_root)
    return sorted(candidates.values(), key=_natural_path_key)


def _streaming_level_asset_paths(value) -> list[str]:
    """Flatten CUE4Parse's single-item/list representations of StreamingLevels."""
    if isinstance(value, dict):
        asset_path = value.get("AssetPathName")
        if isinstance(asset_path, str):
            return [asset_path]
        for nested in value.values():
            paths = _streaming_level_asset_paths(nested)
            if paths:
                return paths
        return []
    if isinstance(value, (list, tuple)):
        paths = []
        for item in value:
            paths.extend(_streaming_level_asset_paths(item))
        return paths
    return [value] if isinstance(value, str) and value else []


def _nearby_streaming_level_paths(
        streaming_probe: dict,
        location_ue: tuple[float, float, float],
        radius_ue: float,
) -> list[str]:
    """Select the package levels the game's root map streams near one point.

    The root map's EndStreamingVolume brush is the authoritative level-selection
    rule.  Geometry bounds are deliberately not consulted here: once a level is
    chosen by its brush, its MEC component is imported as a whole, as the game
    does.  High-spec-only volumes are excluded because this operator is the
    deliberately coarse context loader.
    """
    selected: dict[str, str] = {}
    for volume in streaming_probe.get("streamingVolumes") or []:
        properties = volume.get("properties") or {}
        if properties.get("bDisabled"):
            continue
        target_type = str(properties.get("StreamingTarget") or "")
        if "HighSpecOnly" in target_type or "Editor" in target_type:
            continue

        bounds_min = volume.get("boundsWorldMin")
        bounds_max = volume.get("boundsWorldMax")
        if bounds_min is not None and bounds_max is not None:
            if not _aabb_intersects_sphere(
                    bounds_min, bounds_max, location_ue, radius_ue):
                continue
        elif not properties.get("bForce"):
            # A volume without a brush cannot be spatially tested.  It is not a
            # nearby-level candidate unless the game marks it permanently loaded.
            continue

        for asset_path in _streaming_level_asset_paths(properties.get("StreamingLevels")):
            virtual_path = _game_asset_path_to_virtual_umap(asset_path)
            if virtual_path is not None:
                selected.setdefault(virtual_path.casefold(), virtual_path)
    return sorted(selected.values(), key=_natural_path_key)


map_import.configure_package_adapters(
    bind_skeletal_mesh_object=bind_skeletal_mesh_object,
    initialize_external_emissive_context=rmi_surface.initialize_external_emissive_context,
)


def _cutscene_animation_names(data: list[dict] | None) -> list[str]:
    """Return the package clip names referenced by skeletal sequence sections."""
    names = set()
    for entry in data or []:
        if not isinstance(entry, dict) or entry.get("Type") != "MovieSceneSkeletalAnimationSection":
            continue
        params = entry.get("Properties", {}).get("Params", {})
        name = params.get("RefOnDisconnected") if isinstance(params, dict) else None
        if isinstance(name, str) and name:
            names.add(name)
    return sorted(names, key=str.casefold)


def _cutscene_actor_ids(data: list[dict] | None, scene_name: str) -> set[str]:
    """Get possessable actor IDs from decoded EndCinemaSequence bindings."""
    actor_ids = set()
    scene_prefix = scene_name + "_"
    for entry in data or []:
        if not isinstance(entry, dict) or entry.get("Type") != "EndCinemaSequence":
            continue
        bindings = entry.get("Properties", {}).get("BindingReferences", {})
        references = bindings.get("BindingIdToReferences", []) if isinstance(bindings, dict) else []
        if not isinstance(references, list):
            continue
        for binding in references:
            refs = binding.get("Value", {}).get("References", []) if isinstance(binding, dict) else []
            external_path = refs[0].get("ExternalObjectPath", {}) if refs else {}
            sub_path = external_path.get("SubPathString", "") if isinstance(external_path, dict) else ""
            actor_name = sub_path.rsplit(".", 1)[-1] if isinstance(sub_path, str) else ""
            if actor_name:
                actor_ids.add(actor_name[len(scene_prefix):] if actor_name.startswith(scene_prefix) else actor_name)
    return actor_ids


def _cutscene_actor_id_for_animation(animation_name: str, actor_ids: set[str]) -> str | None:
    padded_name = f"_{animation_name}_".casefold()
    return next(
        (actor_id for actor_id in sorted(actor_ids, key=len, reverse=True)
         if f"_{actor_id}_".casefold() in padded_name),
        None,
    )


def _armature_from_object(obj) -> bpy.types.Object | None:
    """Find an object's armature root without relying on legacy helper empties."""
    if obj is None:
        return None
    if obj.type == 'ARMATURE':
        return obj
    for candidate in (obj.parent, *obj.children_recursive):
        if candidate is not None and candidate.type == 'ARMATURE':
            return candidate
    return None


def _find_cutscene_armature(scene, actor_id: str | None, skeleton_path: str) -> bpy.types.Object | None:
    """Prefer the bound cutscene actor, falling back to a matching package rig."""
    if actor_id:
        direct = _armature_from_object(scene.objects.get(actor_id))
        if direct is not None:
            return direct
        for obj in scene.objects:
            if obj.get("source_name") == actor_id:
                direct = _armature_from_object(obj)
                if direct is not None:
                    return direct
        # A second actor can use the same Skeleton, but still needs its own mesh.
        return None
    for obj in scene.objects:
        if obj.type == 'ARMATURE' and obj.get(SKELETON_ASSET_PATH_PROPERTY) == skeleton_path:
            return obj
    return None


def _existing_package_animation(virtual_path: str):
    normalized = virtual_path.casefold()
    return next(
        (action for action in bpy.data.actions
         if str(action.get("sqex_animation_virtual_path", "")).casefold() == normalized),
        None,
    )


def _create_cutscene_skeletal_actor(
        context,
        session: PackageAssetSession,
        skeleton_path: str,
        actor_id: str | None,
        scale_factor: float,
        resident_placements: list | None = None,
) -> bpy.types.Object:
    """Load a package mesh and parent it to its newly created package rig.

    Builds the rig through the shared skeleton package pipeline (reusing the
    already-open bridge session) so a cutscene actor gets KDI drivers (and
    their secondary passes), the C_Limbal eye controller, variant bone
    collections, and the KDI coordinate-profile marker without spawning a
    separate bridge process per character.
    """
    try:
        armature_obj, *_notes = _import_skeleton_package(
            context,
            skeleton_path,
            session=session,
            armature_name=actor_id or "",
            scale_factor=scale_factor,
            attachment_sockets=ATTACHMENT_SOCKETS_BONES,
            import_kdi=True,
            import_secondary_kdi=True,
            create_limbal_bone=True,
            create_variant_bone_collections=True,
        )
    except Exception as exc:
        raise RuntimeError(
            strings.MESSAGE_BUILDING_THE_CUTSCENE_ACTOR_S_SKELETON_FAILED.format(skeleton_path=(skeleton_path))
        ) from exc
    if armature_obj is None or armature_obj.type != 'ARMATURE':
        raise RuntimeError(strings.MESSAGE_COULD_NOT_IDENTIFY_THE_BUILT_CUTSCENE_ACTOR_ARMATURE)
    armature_obj[SKELETON_ASSET_PATH_PROPERTY] = skeleton_path
    if actor_id:
        armature_obj["source_name"] = actor_id

    model_marker = "/Model/"
    family_path = skeleton_path.split(model_marker, 1)[0] if model_marker in skeleton_path else str(Path(skeleton_path).parent)
    users = session.skeleton_users(skeleton_path, family_path)
    expected_mesh_name = re.sub(r"_Skeleton$", "", Path(skeleton_path).stem, flags=re.IGNORECASE)
    mesh_info = next(
        (item for item in users
         if isinstance(item, dict) and Path(str(item.get("assetPath", ""))).stem.casefold() == expected_mesh_name.casefold()),
        next((item for item in users if isinstance(item, dict) and item.get("assetPath")), None),
    )
    if mesh_info is None:
        print(f"[FF7R Cutscene] No SkeletalMesh package was found for '{skeleton_path}'.")
        return armature_obj

    mesh_path = str(mesh_info["assetPath"])
    skeletal_mesh = session.skeletal_mesh(mesh_path)
    mesh_obj, _weighted_vertices, _influence_count = import_skeletal_mesh_asset(
        context,
        skeletal_mesh,
        mesh_path,
        armature_obj=armature_obj,
        scale_factor=scale_factor,
        offset_opposite_faces=OFFSET_FACES_BAKED,
        material_session=session,
    )
    mesh_obj.name = f"{armature_obj.name}_Mesh"
    if actor_id:
        mesh_obj["source_name"] = actor_id
    if resident_placements is not None:
        resident = effects.resident_effects(session, mesh_path)
        if resident:
            resident_placements.append((mesh_obj, armature_obj, skeleton_path, resident))
    return armature_obj


# A cutscene names its props by CutsceneID only (WE0007_00), never by asset
# path -- the path would have come from the uncooked temporary level.
_PROP_ID_PATTERN = re.compile(r"^WE\d{4}_\d{2}$")

# UE attaches a weapon to one of these sockets; the importer already brings
# them in as bones under the rig's "Sockets" collection.
_WEAPON_SOCKET_NAMES = ("Attach_Weapon01", "Attach_Weapon_Right01", "Attach_Weapon_Left01")
# Cloud's sword follows R_Weapon_a, including when he shoulders it in GOLDE_0500.
# Attach_Weapon01 belongs to C_Weapon_b and is not the sword's attachment point.
_WEAPON_SOCKET_NAMES_BY_FAMILY = {"0000": ("Attach_Weapon_Right01",)}


def _resolve_prop_mesh_path(cutscene_id: str, *indexes) -> str | None:
    """Map a CutsceneID such as WE0007_00 to its package mesh by exact stem."""
    suffix = f"/{cutscene_id}.uasset".casefold()
    for index in indexes:
        for path in index or ():
            if path.casefold().endswith(suffix):
                return path
    return None


def _attach_prop_to_owner(context, prop_obj, cutscene_id: str):
    """Constrain a weapon to its owner's socket bone.

    The sequence names the weapon and keys its visibility, but its transform
    track is all zeros -- placement lives in the game's equipment system, not in
    the cutscene.  What the data does give is the owner: a weapon's numeric
    family matches its wielder's (WE0007 -> PC0007), and the rigs carry the
    Attach_Weapon sockets UE parents to.  Reconstructing the attachment from
    those two facts is the only route on cooked data.
    """
    family = cutscene_id[2:6]
    owner = next(
        (obj for obj in context.scene.objects
         if obj.type == 'ARMATURE' and re.match(rf"^PC{family}_\d\d$", obj.name)),
        None,
    )
    if owner is None:
        return None, None
    socket_names = _WEAPON_SOCKET_NAMES_BY_FAMILY.get(family, _WEAPON_SOCKET_NAMES)
    bone = next((n for n in socket_names if n in owner.data.bones), None)
    if bone is None:
        return owner, None
    constraint = prop_obj.constraints.new(type='CHILD_OF')
    constraint.name = "FF7R Weapon Socket"
    constraint.target = owner
    constraint.subtarget = bone
    # Clear Child Of's pending inverse so the prop snaps directly to the socket.
    constraint.inverse_matrix.identity()
    if hasattr(constraint, "set_inverse_pending"):
        constraint.set_inverse_pending = False

    # Cancel the owner's actual socket display correction. Source-axis rigs
    # need no correction, while older saved rigs retain their original basis.
    from .animations import _display_corrections_for_armature
    prop_obj.rotation_mode = 'XYZ'
    prop_obj.rotation_euler = _display_corrections_for_armature(owner)[1].to_euler('XYZ')
    return owner, bone


def _apply_cutscene_prop_attachment_events(context, attachment_events) -> int:
    """Key prop ownership from EndCinema's serialized attachment events."""
    applied = 0
    events_by_prop: dict[str, list[dict]] = {}
    for event in attachment_events or ():
        actor_match = re.search(r"(WE\d{4}_\d\d)$", str(event.get("actor", "")))
        parent_match = re.search(r"((?:PC|FA)\d{4}_\d\d)$", str(event.get("parent", "")))
        if actor_match is None or parent_match is None or not event.get("socket"):
            continue
        event = dict(event)
        event["prop_id"] = actor_match.group(1)
        event["parent_id"] = parent_match.group(1)
        events_by_prop.setdefault(event["prop_id"], []).append(event)

    for prop_id, events in events_by_prop.items():
        prop_obj = context.scene.objects.get(prop_id)
        if prop_obj is None:
            continue
        static_constraint = prop_obj.constraints.get("FF7R Weapon Socket")
        if static_constraint is not None:
            prop_obj.constraints.remove(static_constraint)
        for constraint in list(prop_obj.constraints):
            if constraint.name.startswith("FF7R Cutscene Socket "):
                prop_obj.constraints.remove(constraint)
        events.sort(key=lambda event: int(event["tick"]))
        for index, event in enumerate(events):
            owner = context.scene.objects.get(event["parent_id"])
            socket = str(event["socket"])
            if owner is None or owner.type != 'ARMATURE' or socket not in owner.data.bones:
                print(f"[FF7R Cutscene] Attachment skipped: {prop_id} -> "
                      f"{event['parent_id']}:{socket}")
                continue
            constraint = prop_obj.constraints.new(type='CHILD_OF')
            constraint.name = f"FF7R Cutscene Socket {index + 1}"
            constraint.target = owner
            constraint.subtarget = socket
            constraint.inverse_matrix.identity()
            # Constraint sequences use the shared 24,000 Hz movie-scene clock;
            # at their 30 fps display rate there are 800 ticks per Blender frame.
            start = float(event["tick"]) / 800.0
            end = (float(events[index + 1]["tick"]) / 800.0
                   if index + 1 < len(events) else None)
            constraint.influence = 0.0
            constraint.keyframe_insert("influence", frame=start - 1.0)
            constraint.influence = 1.0
            constraint.keyframe_insert("influence", frame=start)
            if end is not None:
                constraint.keyframe_insert("influence", frame=end - 1.0)
                constraint.influence = 0.0
                constraint.keyframe_insert("influence", frame=end)
            action = prop_obj.animation_data.action if prop_obj.animation_data else None
            data_path = f'constraints["{constraint.name}"].influence'
            if action is not None:
                curves = getattr(action, "fcurves", None)
                if curves is None:
                    slot = getattr(prop_obj.animation_data, "action_slot", None)
                    channelbag = anim_utils.action_ensure_channelbag_for_slot(action, slot)
                    curves = channelbag.fcurves
                curve = curves.find(data_path)
                if curve is not None:
                    for keyframe in curve.keyframe_points:
                        keyframe.interpolation = 'CONSTANT'
                    curve.update()
            applied += 1
    return applied


def _load_cutscene_prop_assets(
        context,
        session: PackageAssetSession,
        character_data: list[dict] | None,
        scene_name: str,
        scale_factor: float,
        skeletal_meshes,
        static_meshes,
) -> int:
    """Import weapon props bound by the sequence but carrying no animation.

    These are possessables like WE0007_00 (Cait Sith's megaphone) that
    ``_load_cutscene_character_assets`` never reaches, because that walks
    animation clips and a prop has none.  Naming the object after its
    CutsceneID is what lets the existing visibility keying find it.
    """
    loaded = 0
    for cutscene_id in sorted(_cutscene_actor_ids(character_data, scene_name)):
        if not _PROP_ID_PATTERN.match(cutscene_id):
            continue
        if context.scene.objects.get(cutscene_id) is not None:
            continue
        mesh_path = _resolve_prop_mesh_path(cutscene_id, skeletal_meshes, static_meshes)
        if mesh_path is None:
            print(f"[FF7R Cutscene] No package mesh for prop '{cutscene_id}'.")
            continue
        try:
            prop_obj, _weighted, _influences = import_skeletal_mesh_asset(
                context,
                session.skeletal_mesh(mesh_path),
                mesh_path,
                armature_obj=None,
                scale_factor=scale_factor,
                offset_opposite_faces=OFFSET_FACES_BAKED,
                material_session=session,
            )
        except Exception as exc:
            print(f"[FF7R Cutscene] Prop '{cutscene_id}' could not be loaded: {exc}")
            continue
        prop_obj.name = cutscene_id
        prop_obj["source_name"] = cutscene_id
        if prop_obj.name != cutscene_id:
            print(f"[FF7R Cutscene] Prop '{cutscene_id}' renamed to "
                  f"'{prop_obj.name}'; visibility keying will not find it.")
        owner, bone = _attach_prop_to_owner(context, prop_obj, cutscene_id)
        loaded += 1
        where = f" -> {owner.name}:{bone}" if bone else (
            f" -> {owner.name} (no Attach_Weapon socket)" if owner else " (no owner rig)")
        print(f"[FF7R Cutscene] Prop '{cutscene_id}' from {mesh_path}{where}")
    return loaded


def _load_cutscene_character_assets(
        context,
        session: PackageAssetSession,
        root: str,
        character_data: list[dict] | None,
        scene_name: str,
        scale_factor: float,
        resident_placements: list | None = None,
) -> tuple[int, int]:
    """Ensure the cutscene's character rigs, meshes, and referenced clips exist."""
    from . import animations

    actor_ids = _cutscene_actor_ids(character_data, scene_name)
    package_directory = root.rsplit("/", 1)[0]
    animation_names = _cutscene_animation_names(character_data)
    existing_actions = {
        str(action.get("sqex_animation_virtual_path", "")).casefold(): action
        for action in bpy.data.actions
        if action.get("sqex_animation_virtual_path")
    }
    loaded_rigs = 0
    loaded_actions = 0
    window_manager = context.window_manager
    workspace = context.workspace
    window_manager.progress_begin(0, max(1, len(animation_names)))
    try:
        for animation_index, animation_name in enumerate(animation_names, 1):
            window_manager.progress_update(animation_index - 1)
            if workspace is not None:
                workspace.status_text_set(
                    f"FF7R: loading cutscene animation {animation_index}/{len(animation_names)} "
                    f"({animation_name})"
                )
            if animation_index == 1 or animation_index % 10 == 0:
                print(
                    f"[FF7R Cutscene] Loading animation {animation_index}/"
                    f"{len(animation_names)}: {animation_name}"
                )
            facial = animation_name.casefold().endswith("_fa")
            candidate_paths = (
                [f"{package_directory}/Facial/JP/{animation_name}.uasset",
                 f"{package_directory}/Facial/US/{animation_name}.uasset"]
                if facial else [f"{package_directory}/Motion/{animation_name}.uasset"]
            )
            virtual_path = next(
                (path for path in candidate_paths if path.casefold() in existing_actions),
                None,
            )
            animation = None
            if virtual_path is None:
                for candidate in candidate_paths:
                    try:
                        animation = session.animation_asset(candidate, report_errors=False)
                        if animation:
                            virtual_path = candidate
                            break
                    except Exception:
                        continue
            if not virtual_path:
                print(
                    f"[FF7R Cutscene] Animation unavailable or unsupported: "
                    f"'{animation_name}'."
                )
                continue

            existing_action = existing_actions.get(virtual_path.casefold())
            skeleton_path = (
                (animation or {}).get("skeletonPath")
                or (existing_action.get("sqex_skeleton_asset_path") if existing_action else "")
            )
            if not isinstance(skeleton_path, str) or not skeleton_path:
                print(f"[FF7R Cutscene] Animation '{animation_name}' has no Skeleton source.")
                continue
            actor_id = _cutscene_actor_id_for_animation(animation_name, actor_ids)
            armature_obj = _find_cutscene_armature(context.scene, actor_id, skeleton_path)
            if armature_obj is None:
                try:
                    armature_obj = _create_cutscene_skeletal_actor(
                        context, session, skeleton_path, actor_id, scale_factor, resident_placements
                    )
                    loaded_rigs += 1
                except Exception as exc:
                    print(
                        f"[FF7R Cutscene] Character rig for '{animation_name}' "
                        f"could not be loaded: {exc}"
                    )
                    continue
            # Keep bind-pose actor when prop/environment bPoseAnimation codecs fail to decode.
            if animation is not None and animation.get("undecodable") and not animation.get("tracks"):
                print(
                    f"[FF7R Cutscene] '{animation_name}' has no decodable animation "
                    f"({'pose animation' if animation.get('poseAnimation') else 'unknown codec'}); "
                    f"actor imported at bind pose."
                )
                continue

            if existing_action is None:
                try:
                    if animation is None:
                        animation = session.animation_asset(virtual_path)
                    imported_action, *_ = animations.import_animation_asset(
                        armature_obj,
                        virtual_path,
                        animation,
                        replace_current_action=False,
                        scene=context.scene,
                    )
                    existing_actions[virtual_path.casefold()] = imported_action
                    loaded_actions += 1
                except Exception as exc:
                    print(
                        f"[FF7R Cutscene] Animation '{animation_name}' "
                        f"could not be loaded: {exc}"
                    )
        window_manager.progress_update(len(animation_names))
    finally:
        window_manager.progress_end()
        if workspace is not None:
            workspace.status_text_set(None)
    return loaded_rigs, loaded_actions


class FF7R_REBIRTH_OT_import_cutscene_game_packages(SQEX_LoggedOperator):
    bl_idname = "import_scene.ff7r_rebirth_cutscene_game_packages"
    bl_label = strings.LABEL_CUTSCENE_FROM_REBIRTH_PACKAGES
    bl_description = strings.REBIRTH_CUTSCENE_DESCRIPTION
    bl_options = {'REGISTER', 'UNDO'}

    virtual_path: bpy.props.StringProperty(
        name=strings.LABEL_CUTSCENE_PATH,
        description=strings.REBIRTH_CUTSCENE_VIRTUAL_PATH,
    )
    cutscene_search_text: bpy.props.StringProperty(
        name=strings.LABEL_SEARCH,
        description=strings.REBIRTH_CUTSCENE_CUTSCENE_SEARCH_TEXT,
        options={'SKIP_SAVE'},
        update=_cutscene_search_filter_changed,
    )
    cutscene_search_results: bpy.props.CollectionProperty(
        type=FF7R_PG_cutscene_search_entry, options={'HIDDEN', 'SKIP_SAVE'}
    )
    cutscene_search_result_index: bpy.props.IntProperty(
        default=-1,
        options={'HIDDEN', 'SKIP_SAVE'},
        update=_cutscene_search_selection_changed,
    )
    import_lights: bpy.props.BoolProperty(name=strings.LABEL_IMPORT_LIGHTS, default=True)
    always_cast_shadows: bpy.props.BoolProperty(
        name=strings.LABEL_ALWAYS_CAST_SHADOWS_BC1060D9,
        description=strings.REBIRTH_CUTSCENE_ALWAYS_CAST_SHADOWS,
        default=False,
    )
    import_cameras: bpy.props.BoolProperty(name=strings.LABEL_IMPORT_CAMERAS, default=True)
    import_characters: bpy.props.BoolProperty(name=strings.LABEL_IMPORT_CHARACTERS, default=True)
    import_effects: bpy.props.BoolProperty(name=strings.LABEL_NIAGARA_SYSTEMS, default=True)

    _persisted_props = ("import_cameras", "import_lights", "import_characters", "import_effects", "always_cast_shadows")

    def invoke(self, context, _event):
        prefs = _preferences(context)
        if prefs is None:
            report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
            return {'CANCELLED'}
        try:
            refresh_cutscene_index(
                bpy.path.abspath(prefs.rebirth_install_root),
                bpy.path.abspath(prefs.oodle_dll),
                bpy.path.abspath(prefs.rebirth_usmap_path),
            )
        except Exception as exc:
            report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_CUTSCENE_INDEX_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        self.cutscene_search_text = ""
        self._load_last_import_settings(context)
        _populate_cutscene_search(self)
        return context.window_manager.invoke_props_dialog(self, width=750)

    def draw(self, _context):
        layout = self.layout
        layout.prop(self, "cutscene_search_text", icon='VIEWZOOM')
        layout.template_list(
            FF7R_UL_cutscene_search_results.__name__, "cutscene_search",
            self, "cutscene_search_results", self, "cutscene_search_result_index", rows=9,
        )
        layout.prop(self, "import_characters")
        layout.prop(self, "import_cameras")
        layout.prop(self, "import_lights")
        layout.prop(self, "import_effects")
        layout.prop(self, "always_cast_shadows")
        layout.label(
            text=strings.LABEL_CAMERA_SEQUENCE_PACKAGES_INDEXED.format(count=(len(_VIRTUAL_CUTSCENES))),
            icon='INFO',
        )

    def execute(self, context):
        prefs = _preferences(context)
        if prefs is None:
            report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
            return {'CANCELLED'}
        root = self.virtual_path.strip().replace("\\", "/").lstrip("/")
        if root.lower().endswith(".uasset"):
            root = root[:-7]
        for suffix in ("_camera", "_effect"):
            if root.casefold().endswith(suffix):
                root = root[:-len(suffix)]
                break
        if not root:
            report(self, {'ERROR'}, strings.MESSAGE_ENTER_A_CUTSCENE_ROOT_OR_CAMERA_PACKAGE_PATH)
            return {'CANCELLED'}
        sequence_paths = {
            "camera": root + "_Camera.uasset",
            "character": root + "_Character.uasset",
            "light": root + "_Light.uasset",
            "constraint": root + "_Constraint.uasset",
            "effect": root + "_Effect.uasset",
        }
        cutscene_name = Path(root).name
        scene = context.scene
        cutscene_collection = _ensure_scene_collection(scene, cutscene_name)
        known_collections = {child.name for child in scene.collection.children}
        try:
            from ....formats.ue_map import cutscene_import
            game_root = bpy.path.abspath(prefs.rebirth_install_root)
            oodle_dll = bpy.path.abspath(prefs.oodle_dll)
            usmap_path = bpy.path.abspath(prefs.rebirth_usmap_path)
            with (
                PackageAssetSession(game_root, oodle_dll, usmap_path) as session,
                _active_collection(context, cutscene_collection),
            ):
                decoded = {}
                resident_placements = [] if self.import_effects else None
                requested_kinds = set()
                if self.import_cameras or self.import_characters:
                    # Character strip placement uses camera cuts even when camera
                    # objects themselves are not requested.
                    requested_kinds.add("camera")
                if self.import_characters:
                    requested_kinds.add("character")
                    requested_kinds.add("constraint")
                if self.import_lights:
                    requested_kinds.add("light")
                if not requested_kinds and not self.import_effects:
                    raise ValueError(strings.MESSAGE_SELECT_AT_LEAST_ONE_CUTSCENE_IMPORT_TYPE)
                if self.import_effects:
                    decoded["effect"] = effects.read_cutscene_effects(session, sequence_paths["effect"])
                    if not requested_kinds and not decoded["effect"]:
                        raise ValueError(f"No Niagara effect sequence could be read at '{sequence_paths['effect']}'.")

                for kind in ("camera", "character", "light", "constraint"):
                    if kind not in requested_kinds:
                        continue
                    path = sequence_paths[kind]
                    try:
                        package_data = session.cutscene_asset(path)
                        decoded[kind] = package_data.get("exports") or []
                        if kind == "constraint":
                            decoded["attachment_events"] = package_data.get("attachmentEvents") or []
                    except Exception as exc:
                        if kind == "camera":
                            raise
                        print(f"[FF7R Cutscene] {kind} sequence unavailable: {exc}")

                # Possessable characters live in the cut's temporary level.
                # Import it first so its package SkeletalMesh actors are present
                # under the same CutsceneID names used by BindingReferences.
                if self.import_characters and decoded.get("character"):
                    temp_paths = set()
                    for entry in decoded["character"]:
                        if entry.get("Type") != "EndCinemaSequence":
                            continue
                        refs = entry.get("Properties", {}).get("BindingReferences", {}).get("BindingIdToReferences", [])
                        for ref in refs:
                            asset_path = (ref.get("Value", {}).get("References", [{}])[0]
                                          .get("ExternalObjectPath", {}).get("AssetPathName", ""))
                            temp_path = _game_asset_path_to_virtual_umap(asset_path)
                            if temp_path:
                                temp_paths.add(temp_path)
                    static_resolver = PackageStaticMeshResolver(context, session, prefs.map_scale_factor)
                    skeletal_resolver = PackageSkeletalMeshResolver(context, session, prefs.map_scale_factor)
                    for temp_path in sorted(temp_paths):
                        try:
                            actors = session.umap_actors(temp_path).get("actors") or []
                            map_import.import_map_entries(
                                actors, temp_path, 1.0, 1.0,
                                location_scale=prefs.map_scale_factor,
                                always_cast_shadows=self.always_cast_shadows,
                                static_mesh_resolver=static_resolver,
                                skeletal_mesh_resolver=skeletal_resolver,
                                light_texture_loader=session,
                            )
                        except Exception as exc:
                            # Some cutscene bindings point at runtime-only temporary
                            # levels that have no separately mounted UMAP package.
                            # Their model and animation packages are still available.
                            print(f"[FF7R Cutscene] Temporary level unavailable '{temp_path}': {exc}")
                    loaded_rigs, loaded_actions = _load_cutscene_character_assets(
                        context,
                        session,
                        root,
                        decoded.get("character"),
                        Path(root).name,
                        prefs.map_scale_factor,
                        resident_placements,
                    )
                    if loaded_rigs or loaded_actions:
                        print(
                            f"[FF7R Cutscene] Loaded {loaded_rigs} character rig(s) and "
                            f"{loaded_actions} required animation(s)."
                        )
                    # Props are bound like actors but carry no animation, so the
                    # rig loader above never sees them. Only look up mesh paths
                    # when the sequence actually binds an unimported WE####_## prop.
                    missing_props = [
                        cid for cid in sorted(_cutscene_actor_ids(decoded.get("character"), cutscene_name))
                        if _PROP_ID_PATTERN.match(cid) and context.scene.objects.get(cid) is None
                    ]
                    loaded_props = 0
                    if missing_props:
                        try:
                            found = session.find_files(
                                suffixes=[f"/{cid}.uasset" for cid in missing_props],
                                check_export_types=True,
                            )
                            typed_files = found.get("typedFiles") or []
                            _skeletal_meshes = [
                                item["path"] for item in typed_files
                                if any(str(t).casefold() in {"skeletalmesh", "uskeletalmesh"} or str(t).casefold().endswith(".skeletalmesh")
                                       for t in (item.get("exportTypes") or ()))
                            ]
                            _static_meshes = [
                                item["path"] for item in typed_files
                                if any(str(t).casefold() in {"staticmesh", "ustaticmesh"} or str(t).casefold().endswith(".staticmesh")
                                       for t in (item.get("exportTypes") or ()))
                            ]
                        except Exception:
                            _static_meshes, _skeletal_meshes = refresh_mesh_indices(
                                game_root, oodle_dll, usmap_path)
                        loaded_props = _load_cutscene_prop_assets(
                            context, session, decoded.get("character"), cutscene_name,
                            prefs.map_scale_factor, _skeletal_meshes, _static_meshes,
                        )
                    if loaded_props:
                        print(f"[FF7R Cutscene] Loaded {loaded_props} prop(s).")
                cutscene_import.import_ue_cutscene_data(
                    decoded.get("camera"), decoded.get("character"), decoded.get("light"),
                    cutscene_name,
                    import_lights=self.import_lights,
                    always_cast_shadows=self.always_cast_shadows,
                    import_cameras=self.import_cameras,
                    import_characters=self.import_characters,
                    target_collection=cutscene_collection,
                    light_texture_loader=session,
                    effect_data=decoded.get("effect"),
                )
                if self.import_characters:
                    attached_props = _apply_cutscene_prop_attachment_events(
                        context, decoded.get("attachment_events"))
                    if attached_props:
                        print(f"[FF7R Cutscene] Applied {attached_props} timed prop attachment(s).")
                if resident_placements or decoded.get("effect"):
                    try:
                        with NiagaraSession(GamePaths(game_root, oodle_dll, usmap_path)) as niagara_session, \
                                batch_niagara_visibility(context, niagara_session):
                            scale = prefs.map_scale_factor
                            imported_effects = effects.import_resident_effects(
                                context, session, niagara_session, resident_placements, scale,
                            )
                            imported_effects += effects.import_cutscene_effects(
                                context, niagara_session, decoded.get("effect") or (),
                                cutscene_name, cutscene_collection, scale,
                            )
                            print(f"[FF7R Cutscene] Imported {imported_effects} Niagara effect placement(s).")
                    except (OSError, RuntimeError, ValueError) as exc:
                        print(f"[FF7R Cutscene] Niagara import failed: {exc}")
        except Exception as exc:
            print(f"[FF7R Cutscene] Import failed for '{root}':")
            traceback.print_exc()
            report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_CUTSCENE_IMPORT_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        adopted = _adopt_new_scene_collections(scene, cutscene_collection, known_collections)
        object_count = len(cutscene_collection.all_objects)
        report(self,
            {'INFO'},
            strings.MESSAGE_IMPORTED_PACKAGE_CUTSCENE_INTO_COLLECTION_OBJECT_S.format(cutscene_name=(cutscene_name), name=(cutscene_collection.name), object_count=(object_count))
            + (strings.MESSAGE_LEVEL_COLLECTION_S.format(adopted=(adopted)) if adopted else "") + strings.MESSAGE_TEXT_D4191940,
        )
        self._save_last_import_settings(context)
        return {'FINISHED'}


def _mesh_import_defaults(operator, context):
    prefs = _preferences(context)
    if prefs is None:
        raise RuntimeError(strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
    operator.offset_opposite_faces = OFFSET_FACES_BAKED if prefs.offset_mec_opposite_faces else OFFSET_FACES_NONE


def _mesh_import_browser(operator, context, *, refresh=False):
    if refresh:
        prefs = _preferences(context)
        refresh_mesh_indices(bpy.path.abspath(prefs.rebirth_install_root),
                             bpy.path.abspath(prefs.oodle_dll), bpy.path.abspath(prefs.rebirth_usmap_path))
    skeletal = operator.mesh_kind == "SKELETAL"
    return MeshBrowserState(
        _SKELETAL_MESH_BROWSER if skeletal else _STATIC_MESH_BROWSER,
        _VIRTUAL_SKELETAL_MESHES if skeletal else _VIRTUAL_STATIC_MESHES,
        key=_MESH_CACHE_KEY, source=_MESH_CACHE_SOURCE or "memory",
    )


def _execute_static_meshes(self, context):
    prefs = _preferences(context)
    if prefs is None:
        report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
        return {'CANCELLED'}
    try:
        game_root = bpy.path.abspath(prefs.rebirth_install_root)
        oodle_dll = bpy.path.abspath(prefs.oodle_dll)
        usmap_path = bpy.path.abspath(prefs.rebirth_usmap_path)
        static_meshes, _skeletal_meshes = refresh_mesh_indices(game_root, oodle_dll, usmap_path)
        _STATIC_MESH_BROWSER["paths"] = list(static_meshes)
        virtual_paths = package_browser.resolve_paths(
            context, _STATIC_MESH_BROWSER, self.virtual_path
        )
        if not virtual_paths:
            raise ValueError(strings.MESSAGE_SELECT_AT_LEAST_ONE_STATICMESH_IN_THE_PACKAGE_BROWSER)
        vertex_count = triangle_count = material_count = 0
        with PackageAssetSession(game_root, oodle_dll, usmap_path) as session:
            for virtual_path in virtual_paths:
                static_mesh = session.static_mesh(virtual_path)
                obj = import_static_mesh_asset(
                    context,
                    static_mesh,
                    virtual_path,
                    scale_factor=self.scale_factor,
                    offset_opposite_faces=self.offset_opposite_faces,
                    material_session=session,
                    face_y_forward=_face_y_forward_enabled(self.face_y_forward),
                )
                vertex_count += len(obj.data.vertices)
                triangle_count += len(obj.data.polygons)
                material_count += len(obj.data.materials)
    except Exception as exc:
        report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_STATICMESH_IMPORT_FAILED.format(exc=(exc)))
        return {'CANCELLED'}
    report(self,
        {'INFO'},
        strings.MESSAGE_IMPORTED_REBIRTH_STATICMESH_ASSET_S_VERTICES_TRIANGLES_MATERIA.format(count=(len(virtual_paths)), vertex_count=(vertex_count), triangle_count=(triangle_count), material_count=(material_count)),
    )
    return {'FINISHED'}


def _execute_skeletal_meshes(self, context):
    prefs = _preferences(context)
    if prefs is None:
        report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
        return {'CANCELLED'}
    binding_armature = (
        context.active_object
        if self.bind_active_armature and not self.build_skeleton
        else None
    )
    if self.bind_active_armature and not self.build_skeleton and (
        binding_armature is None or binding_armature.type != 'ARMATURE'
    ):
        report(self, {'ERROR'}, strings.MESSAGE_SELECT_THE_MATCHING_ARMATURE_BEFORE_IMPORTING_OR_DISABLE_BIND)
        return {'CANCELLED'}
    try:
        game_root = bpy.path.abspath(prefs.rebirth_install_root)
        oodle_dll = bpy.path.abspath(prefs.oodle_dll)
        usmap_path = bpy.path.abspath(prefs.rebirth_usmap_path)
        _static_meshes, skeletal_meshes = refresh_mesh_indices(game_root, oodle_dll, usmap_path)
        _SKELETAL_MESH_BROWSER["paths"] = list(skeletal_meshes)
        virtual_paths = package_browser.resolve_paths(
            context, _SKELETAL_MESH_BROWSER, self.virtual_path
        )
        if not virtual_paths:
            raise ValueError(strings.MESSAGE_SELECT_AT_LEAST_ONE_SKELETALMESH_IN_THE_PACKAGE_BROWSER)
        vertex_count = triangle_count = weighted_count = influence_total = 0
        material_count = bound_count = bonamik_asset_count = 0
        resident_placements = []
        # The import has to happen inside the session: building RMI
        # materials reads the material instance and streams its textures
        # back over the same gargoyle process, which must remain open.
        with PackageAssetSession(game_root, oodle_dll, usmap_path) as session:
            for virtual_path in virtual_paths:
                armature_obj = binding_armature
                skeletal_mesh = session.skeletal_mesh(virtual_path)
                # Read the exact Bonamik association while this package
                # session is alive.  The parsed data is embedded after the
                # mesh exists; no physics is created or evaluated here.
                bonamik_assets = _load_skeletal_mesh_bnm_assets(
                    session, skeletal_mesh
                )
                if self.build_skeleton:
                    skeleton_path = skeletal_mesh.get("skeletonPath")
                    if not skeleton_path:
                        raise ValueError(
                            strings.MESSAGE_HAS_NO_ASSOCIATED_SKELETON_ASSET.format(virtual_path=(virtual_path))
                        )
                    mesh_kdi_paths = _skeletal_mesh_kdi_paths(skeletal_mesh)
                    kdi_override = mesh_kdi_paths[0] if mesh_kdi_paths else ""
                    try:
                        armature_obj, *_notes = _import_skeleton_package(
                            context,
                            skeleton_path,
                            session=session,
                            scale_factor=self.scale_factor,
                            import_kdi=self.import_kdi,
                            import_secondary_kdi=True,
                            kdi_virtual_path_override=kdi_override,
                            attachment_sockets=self.attachment_sockets,
                            connect_bones=self.connect_bones,
                            setup_naive_ik=self.setup_naive_ik,
                            create_limbal_bone=self.create_limbal_bone,
                            generate_mouth_controls=self.generate_mouth_controls,
                            create_variant_bone_collections=self.create_variant_bone_collections,
                            import_mesh_referenced_bones_only=self.import_mesh_referenced_bones_only,
                            referenced_bone_names_json=json.dumps(skeletal_mesh.get("boneNames") or []),
                            face_y_forward=self.face_y_forward,
                            preserve_ue_axis_order=self.preserve_ue_axis_order,
                        )
                    except Exception as exc:
                        raise RuntimeError(
                            strings.MESSAGE_BUILDING_THE_ASSOCIATED_SKELETON_FOR_FAILED.format(virtual_path=(virtual_path))
                        ) from exc
                    if armature_obj is None or armature_obj.type != 'ARMATURE':
                        raise RuntimeError(strings.MESSAGE_COULD_NOT_IDENTIFY_THE_BUILT_ARMATURE)
                obj, weighted_vertices, influence_count = import_skeletal_mesh_asset(
                    context,
                    skeletal_mesh,
                    virtual_path,
                    armature_obj=armature_obj,
                    scale_factor=self.scale_factor,
                    offset_opposite_faces=self.offset_opposite_faces,
                    material_session=session,
                    face_y_forward=_face_y_forward_enabled(self.face_y_forward),
                )
                vertex_count += len(obj.data.vertices)
                triangle_count += len(obj.data.polygons)
                weighted_count += weighted_vertices
                influence_total += influence_count
                material_count += len(obj.data.materials)
                bound_count += int(armature_obj is not None)
                resident = effects.resident_effects(session, virtual_path)
                if resident:
                    resident_placements.append((obj, armature_obj, skeletal_mesh.get("skeletonPath"), resident))
                if bonamik_assets:
                    try:
                        bnm_storage.store_bnm_assets(
                            armature_obj or obj,
                            bonamik_assets,
                            source_mesh_path=virtual_path,
                        )
                        bonamik_asset_count += len(bonamik_assets)
                    except Exception as exc:
                        print(
                            f"  Warning: associated BNM data for '{virtual_path}' "
                            f"could not be stored: {exc}"
                        )
            if resident_placements:
                try:
                    with NiagaraSession(GamePaths(game_root, oodle_dll, usmap_path)) as niagara_session, \
                            batch_niagara_visibility(context, niagara_session):
                        imported_effects = effects.import_resident_effects(
                            context, session, niagara_session, resident_placements, self.scale_factor,
                        )
                        print(f"[FF7R SkeletalMesh] Imported {imported_effects} resident Niagara effect placement(s).")
                except (OSError, RuntimeError, ValueError) as exc:
                    print(f"[FF7R SkeletalMesh] Niagara import failed: {exc}")
    except Exception as exc:
        report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_SKELETALMESH_IMPORT_FAILED.format(exc=(exc)))
        return {'CANCELLED'}
    report(self,
        {'INFO'},
        strings.MESSAGE_IMPORTED_REBIRTH_SKELETALMESH_ASSET_S_VERTICES_TRIANGLES_WEIGH.format(count=(len(virtual_paths)), vertex_count=(vertex_count), triangle_count=(triangle_count), weighted_count=(weighted_count), influence_total=(influence_total), material_count=(material_count), bound_count=(bound_count))
        + (
            strings.MESSAGE_BONAMIK_DATA_ASSET_S_RECORDED.format(bonamik_asset_count=(bonamik_asset_count))
            if bonamik_asset_count else ""
        ),
    )
    return {'FINISHED'}


FF7R_REBIRTH_OT_import_static_mesh_game_packages = make_package_mesh_importer(
    class_name="FF7R_REBIRTH_OT_import_static_mesh_game_packages",
    bl_idname="import_scene.ff7r_rebirth_static_mesh_game_packages", module_name=__name__, mesh_kind="STATIC",
    default_virtual_path=DEFAULT_STATIC_MESH_PATH, description=strings.REBIRTH_STATIC_MESH_DESCRIPTION,
    source=PackageMeshSource(
        strings.LABEL_REBIRTH, _mesh_import_browser, _execute_static_meshes, defaults=_mesh_import_defaults,
        property_defaults={"offset_opposite_faces": OFFSET_FACES_BAKED},
        material_summary=strings.MESSAGE_SUPPORTS_UPDATED_FLATTENED_MESHES_AND_EARLIER_CONVENTIONAL_LAY),
)
FF7R_REBIRTH_OT_import_skeletal_mesh_game_packages = make_package_mesh_importer(
    class_name="FF7R_REBIRTH_OT_import_skeletal_mesh_game_packages",
    bl_idname="import_scene.ff7r_rebirth_skeletal_mesh_game_packages", module_name=__name__, mesh_kind="SKELETAL",
    description=strings.REBIRTH_SKELETAL_MESH_DESCRIPTION,
    source=PackageMeshSource(
        strings.LABEL_REBIRTH, _mesh_import_browser, _execute_skeletal_meshes, defaults=_mesh_import_defaults,
        game_options=SKELETAL_OPTION_NAMES,
        property_defaults={"offset_opposite_faces": OFFSET_FACES_BAKED},
        material_summary=strings.MESSAGE_IMPORTS_COORDINATE0_COORDINATE3_SKIN_WEIGHTS_AND_RMI_SURFACE_M),
)


class FF7R_REBIRTH_OT_import_nearby_mec_terrain(SQEX_LoggedOperator):
    """Bring in only the coarse MEC culling groups near one Blender position."""

    bl_idname = "import_scene.ff7r_rebirth_nearby_mec_terrain"
    bl_label = strings.LABEL_EXPERIMENTAL_NEARBY_MEC_TERRAIN
    bl_description = (
        strings.REBIRTH_NEARBY_MEC_TERRAIN_DESCRIPTION
    )
    bl_options = {'REGISTER', 'UNDO'}

    continent: bpy.props.EnumProperty(
        name=strings.LABEL_CONTINENT,
        description=strings.REBIRTH_NEARBY_MEC_TERRAIN_CONTINENT,
        items=tuple(
            (key, config["label"], f"Use {config['label']} world origin")
            for key, config in MEC_CONTINENTS.items()
        ),
        default="WEST",
    )
    location: bpy.props.FloatVectorProperty(
        name=strings.LABEL_CONTINENT_LOCAL_BLENDER_LOCATION,
        description=(
            strings.REBIRTH_NEARBY_MEC_TERRAIN_LOCATION
        ),
        size=3,
        subtype='TRANSLATION',
        default=(0.0, 0.0, 0.0),
    )
    place_in_world_space: bpy.props.BoolProperty(
        name=strings.LABEL_PLACE_AT_CONTINENT_WORLD_ORIGIN,
        description=(
            strings.REBIRTH_NEARBY_MEC_TERRAIN_PLACE_IN_WORLD_SPACE
        ),
        default=False,
    )
    view_distance: bpy.props.FloatProperty(
        name=strings.LABEL_VIEW_DISTANCE,
        description=(
            strings.REBIRTH_NEARBY_MEC_TERRAIN_VIEW_DISTANCE
        ),
        default=MEC_NEARBY_DEFAULT_VIEW_DISTANCE,
        min=1.0,
        soft_max=2000.0,
        subtype='DISTANCE',
    )

    _persisted_props = (
        "continent", "location", "place_in_world_space", "view_distance"
    )

    def invoke(self, context, _event):
        prefs = _preferences(context)
        if prefs is None:
            report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
            return {'CANCELLED'}
        self._load_last_import_settings(context)
        return context.window_manager.invoke_props_dialog(self, width=480)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "continent")
        layout.prop(self, "location")
        layout.prop(self, "place_in_world_space")
        layout.prop(self, "view_distance")
        prefs = _preferences(context)
        scale = prefs.map_scale_factor if prefs else 0.01
        origin = _continent_origin_in_blender(self.continent, scale)
        box = layout.box()
        box.label(text=strings.LABEL_COORDINATES_ARE_LOCAL_TO_THE_SELECTED_CONTINENT, icon='INFO')
        placement = (
            f"World origin applied: ({origin[0]:.2f}, {origin[1]:.2f}, {origin[2]:.2f})"
            if self.place_in_world_space else
            "Terrain will be placed at continent-local coordinates."
        )
        box.label(text=placement)
        box.label(text=strings.LABEL_USES_THE_GAME_S_STREAMING_VOLUMES_THEN_IMPORTS_COARSEST_LOD_WI)

    def execute(self, context):
        prefs = _preferences(context)
        if prefs is None:
            report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
            return {'CANCELLED'}

        game_root = bpy.path.abspath(prefs.rebirth_install_root)
        oodle_dll = bpy.path.abspath(prefs.oodle_dll)
        usmap_path = bpy.path.abspath(prefs.rebirth_usmap_path)
        scale_factor = float(prefs.map_scale_factor)
        target_location = tuple(float(value) for value in self.location)
        view_distance = float(self.view_distance)
        continent_world_offset = _continent_origin_in_blender(
            self.continent, scale_factor
        )
        placement_offset = (
            continent_world_offset if self.place_in_world_space else (0.0, 0.0, 0.0)
        )
        # Root-map EndStreamingVolume brushes are expressed in their
        # continent-local UE coordinates.  The user enters that same local
        # Blender coordinate; MassiveEnvironmentOrigin is only added when the
        # selected MEC geometry is placed in the Blender world below.
        location_ue = (
            target_location[0] / scale_factor,
            -target_location[1] / scale_factor,
            target_location[2] / scale_factor,
        )
        root_streaming_map = _continent_root_streaming_map(self.continent)

        continent_label = MEC_CONTINENTS[self.continent]["label"]
        nearby_collection = bpy.data.collections.new(
            f"MEC Nearby - {continent_label}"
        )
        context.scene.collection.children.link(nearby_collection)
        nearby_collection["ff7r_mec_nearby_continent"] = self.continent
        nearby_collection["ff7r_mec_nearby_location"] = target_location
        nearby_collection["ff7r_mec_nearby_view_distance"] = view_distance
        nearby_collection["ff7r_mec_place_in_world_space"] = self.place_in_world_space
        nearby_collection["ff7r_mec_continent_world_offset"] = continent_world_offset
        nearby_collection["ff7r_mec_world_offset"] = placement_offset

        maps_with_geometry = 0
        failures: list[tuple[str, str]] = []
        window_manager = context.window_manager
        try:
            with tempfile.TemporaryDirectory(prefix="ff7r_nearby_mec_") as temp_dir:
                candidate_roots = _continent_streaming_root_candidates(
                    refresh_umap_index(game_root, oodle_dll, usmap_path),
                    self.continent,
                )
                with PackageAssetSession(game_root, oodle_dll, usmap_path) as package_session:
                    selected_paths: dict[str, str] = {}
                    selected_roots: list[str] = []
                    probe_failures: list[tuple[str, str]] = []
                    for root_index, candidate_root in enumerate(candidate_roots, 1):
                        try:
                            streaming_probe = package_session.streaming_probe(candidate_root)
                            paths = _nearby_streaming_level_paths(
                                streaming_probe,
                                location_ue,
                                view_distance / scale_factor,
                            )
                            if paths:
                                selected_roots.append(candidate_root)
                            for virtual_path in paths:
                                selected_paths.setdefault(
                                    virtual_path.casefold(), virtual_path
                                )
                        except Exception as exc:
                            probe_failures.append((candidate_root, str(exc)))
                            print(
                                "Nearby MEC streaming probe failed: "
                                f"{candidate_root}: {exc}"
                            )
                        finally:
                            # Probing map roots is far cheaper than decoding
                            # MEC packages, but a full continent can still
                            # visit many maps. Periodically trim the gargoyle's
                            # package cache before starting actual imports.
                            if root_index % 8 == 0:
                                package_session.release_batch_memory()

                    virtual_paths = sorted(selected_paths.values(), key=_natural_path_key)
                    if not virtual_paths:
                        raise RuntimeError(
                            strings.MESSAGE_THE_SELECTED_POINT_DOES_NOT_INTERSECT_A_USABLE_STREAMING_VOLUM
                        )
                    nearby_collection["ff7r_mec_streaming_root"] = root_streaming_map
                    nearby_collection["ff7r_mec_streaming_roots"] = selected_roots
                    nearby_collection["ff7r_mec_streaming_root_count"] = len(candidate_roots)
                    nearby_collection["ff7r_mec_streaming_probe_failures"] = len(probe_failures)
                    nearby_collection["ff7r_mec_streaming_location_ue"] = location_ue
                    package_session.release_batch_memory()
                    window_manager.progress_begin(0, max(1, len(virtual_paths)))
                    for index, virtual_path in enumerate(virtual_paths, 1):
                        window_manager.progress_update(index - 1)
                        try:
                            map_temp_dir = os.path.join(temp_dir, f"{index:04d}")
                            os.makedirs(map_temp_dir, exist_ok=True)
                            local_umap = os.path.join(
                                map_temp_dir, os.path.basename(virtual_path)
                            )
                            package_session.extract_raw(virtual_path, local_umap)
                            try:
                                package_session.extract_raw(
                                    os.path.splitext(virtual_path)[0] + ".ubulk",
                                    os.path.splitext(local_umap)[0] + ".ubulk",
                                    report_errors=False,
                                )
                            except Exception:
                                pass

                            previous_children = len(nearby_collection.children)
                            normalized_local = os.path.normcase(os.path.realpath(local_umap))
                            import_umap_paths(
                                context,
                                [local_umap],
                                lod_mode="QUALITY",
                                lod_quality=0.0,
                                import_originals=False,
                                offset_opposite_faces=False,
                                import_sway=False,
                                scale_factor=scale_factor,
                                tex_root="",
                                tex_match_by_filename=False,
                                import_names_by_path={normalized_local: []},
                                world_offset=placement_offset,
                                untextured=True,
                                parent_collection=nearby_collection,
                                collection_prefix=f"{nearby_collection.name} :: ",
                            )
                            if len(nearby_collection.children) > previous_children:
                                maps_with_geometry += 1
                        except Exception as exc:
                            failures.append((virtual_path, str(exc)))
                            print(f"Nearby MEC map failed: {virtual_path}: {exc}")
                        finally:
                            try:
                                package_session.release_batch_memory()
                            except Exception as exc:
                                print(f"Nearby MEC bridge cleanup failed: {exc}")
                        window_manager.progress_update(index)
        except Exception as exc:
            if not nearby_collection.children:
                bpy.data.collections.remove(nearby_collection)
            report(self, {'ERROR'}, strings.MESSAGE_NEARBY_MEC_TERRAIN_IMPORT_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        finally:
            window_manager.progress_end()

        if not nearby_collection.children:
            bpy.data.collections.remove(nearby_collection)
            detail = f" First failure: {failures[0][1]}" if failures else ""
            report(self,
                {'WARNING'},
                strings.MESSAGE_THE_SELECTED_STREAMING_LEVELS_CONTAINED_NO_MASSIVE_ENVIRONMENT + detail,
            )
            return {'CANCELLED'}

        self._save_last_import_settings(context)
        message = (
            strings.MESSAGE_IMPORTED_NEARBY_UNTEXTURED_LOWEST_LOD_MEC_TERRAIN_FROM_MAP_S.format(maps_with_geometry=(maps_with_geometry))
        )
        if failures:
            message += strings.MESSAGE_PACKAGE_S_COULD_NOT_BE_SCANNED.format(count=(len(failures)))
        report(self, {'INFO'}, message)
        return {'FINISHED'}


def _package_umap_defaults(operator, context):
    prefs = _preferences(context)
    if prefs is None:
        raise RuntimeError(strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
    operator.offset_opposite_faces = prefs.offset_mec_opposite_faces
    operator.scale_factor = prefs.map_scale_factor


def _package_umap_browser(operator, context, *, refresh=False):
    prefs = _preferences(context)
    include_collision = bool(getattr(prefs, "rebirth_import_auto_gen_collision", False))
    if refresh or include_collision != _UMAP_INCLUDE_AUTO_GEN_COLLISION:
        refresh_umap_index(
            bpy.path.abspath(prefs.rebirth_install_root),
            bpy.path.abspath(prefs.oodle_dll),
            bpy.path.abspath(prefs.rebirth_usmap_path),
            include_auto_gen_collision=include_collision,
        )
    return MapBrowserState(_UMAP_BROWSER, _VIRTUAL_UMAPS,
                           key=(_CACHE_KEY, include_collision, len(_VIRTUAL_UMAPS)))


def _execute_package_umaps(self, context):
    prefs = _preferences(context)
    game_root = bpy.path.abspath(prefs.rebirth_install_root)
    oodle_dll = bpy.path.abspath(prefs.oodle_dll)
    usmap_path = bpy.path.abspath(prefs.rebirth_usmap_path)
    include_collision = bool(getattr(prefs, "rebirth_import_auto_gen_collision", False))
    if not _VIRTUAL_UMAPS or include_collision != _UMAP_INCLUDE_AUTO_GEN_COLLISION:
        refresh_umap_index(game_root, oodle_dll, usmap_path,
                           include_auto_gen_collision=include_collision)
    _UMAP_BROWSER["paths"] = list(_VIRTUAL_UMAPS)
    virtual_paths = package_browser.resolve_paths(
        context, _UMAP_BROWSER, self.virtual_path
    )
    if not virtual_paths:
        report(self, {'ERROR'}, strings.MESSAGE_HIGHLIGHT_OR_SELECT_AT_LEAST_ONE_UMAP_FROM_THE_PACKAGE_BROWSER)
        return {'CANCELLED'}
    queue = StreamingMapQueue(virtual_paths, _VIRTUAL_UMAPS, content_root="End/Content")
    virtual_paths = queue.paths
    exposure_mult = 2.0 ** self.exposure

    completed_map_total = 0
    processed_total = 0
    skipped_total = 0
    unresolved_total = 0
    actor_created_total = 0
    niagara_created_total = 0
    actor_missing_total: set[str] = set()
    decal_batch = []
    failures: list[tuple[str, str]] = []
    window_manager = context.window_manager
    progress_max = len(_VIRTUAL_UMAPS) if self.recursive_import else len(virtual_paths)
    window_manager.progress_begin(0, max(1, progress_max))
    try:
        with tempfile.TemporaryDirectory(prefix="ff7r_mec_") as temp_dir:
            package_session = PackageAssetSession(game_root, oodle_dll, usmap_path, import_textures=self.import_textures, **texture_options(self))
            niagara_session = None
            fallback_niagara_assets = {}

            def mounted_niagara():
                nonlocal niagara_session
                if niagara_session is None:
                    niagara_session = effect_stack.enter_context(NiagaraSession(
                        GamePaths(game_root, oodle_dll, usmap_path), import_textures=self.import_textures,
                        **texture_options(self),
                    ))
                    effect_stack.enter_context(batch_niagara_visibility(context, niagara_session))
                return niagara_session

            def import_niagara(entry, collection, anchor):
                nonlocal niagara_created_total
                imported = effects.import_map_effect(
                    context, mounted_niagara, entry, collection, anchor, self.scale_factor,
                    fallback_niagara_assets.setdefault(collection.name, {}),
                    actor_payload.get("niagaraNames", ()),
                )
                niagara_created_total += imported
                return imported

            from ....formats.ue_map.loading_regions import validate_source
            validate_source(self, package_session)
            with package_session, ExitStack() as effect_stack:
                collision_resolver = (
                    collision.PackageCollisionResolver(package_session, self.scale_factor)
                    if self.import_models and self.import_collision and include_collision and
                    getattr(prefs, "rebirth_import_collision_geometry", True) else None
                )
                static_mesh_resolver = (
                    PackageStaticMeshResolver(
                        context,
                        package_session,
                        self.scale_factor,
                        offset_opposite_faces=self.offset_opposite_faces,
                    )
                    if self.import_models
                    else None
                )
                skeletal_mesh_resolver = (
                    PackageSkeletalMeshResolver(
                        context,
                        package_session,
                        self.scale_factor,
                        offset_opposite_faces=self.offset_opposite_faces,
                    )
                    if self.import_models
                    else None
                )
                loader_context = (
                    image_loader_override(package_session)
                    if self.import_textures
                    else nullcontext()
                )
                with loader_context:
                    for map_index, virtual_path in enumerate(virtual_paths, 1):
                        window_manager.progress_update(map_index - 1)
                        print(
                            f"Package batch map {map_index}/{len(virtual_paths)}: {virtual_path}"
                        )
                        try:
                            import_mec = self.import_models and "/autogencollision/" not in virtual_path.replace("\\", "/").casefold()
                            map_temp_dir = os.path.join(temp_dir, f"{map_index:04d}")
                            os.makedirs(map_temp_dir, exist_ok=True)
                            local_umap = os.path.join(map_temp_dir, os.path.basename(virtual_path))
                            if import_mec:
                                package_session.extract_raw(virtual_path, local_umap)
                                virtual_ubulk = os.path.splitext(virtual_path)[0] + ".ubulk"
                                local_ubulk = os.path.splitext(local_umap)[0] + ".ubulk"
                                try:
                                    package_session.extract_raw(
                                        virtual_ubulk,
                                        local_ubulk,
                                        report_errors=False,
                                    )
                                except Exception:
                                    pass

                            actor_payload = None
                            if self.import_niagara or self.import_models or self.import_cameras or self.import_helpers or (self.import_lights and (self.import_point_lights or self.import_spot_lights or self.import_rect_lights or self.import_directional_lights or self.import_skylights)) or self.import_light_probes or self.recursive_import:
                                try:
                                    if self.import_niagara:
                                        import_names, actor_payload = package_session.umap_data(virtual_path, include_niagara=True)
                                    else:
                                        import_names, actor_payload = package_session.umap_data(virtual_path)
                                except Exception as actor_read_error:
                                    # Actor parsing is newer and less universal than
                                    # MEC; retain the established MEC import path.
                                    import_names = package_session.import_names(virtual_path) if import_mec else []
                                    failures.append((f"{virtual_path} [actor data]", str(actor_read_error)))
                                    print(f"Package actor data read failed: {virtual_path}: {actor_read_error}")
                            else:
                                import_names = package_session.import_names(virtual_path) if import_mec else []
                            try:
                                # Check package pressure before Blender's geometry
                                # build, retaining small useful dependency caches
                                # while the bridge stays within its memory budget.
                                package_session.release_batch_memory()
                            except Exception as cleanup_error:
                                # Cleanup is an optimization; it must never discard
                                # an otherwise successful map import.
                                print(f"Package bridge cleanup failed: {cleanup_error}")
                            normalized_local = os.path.normcase(os.path.realpath(local_umap))
                            if import_mec:
                                try:
                                    processed, skipped, unresolved = import_umap_paths(
                                        context,
                                        [local_umap],
                                        lod_mode=self.lod_mode,
                                        lod_quality=self.lod_quality,
                                        lod_level=self.lod_level,
                                        import_originals=self.import_originals,
                                        offset_opposite_faces=self.offset_opposite_faces,
                                        import_sway=self.import_sway,
                                        scale_factor=self.scale_factor,
                                        tex_root="",
                                        tex_match_by_filename=False,
                                        import_names_by_path={normalized_local: import_names},
                                    )
                                    processed_total += processed
                                    skipped_total += skipped
                                    unresolved_total += unresolved
                                except Exception as mec_error:
                                    failures.append((f"{virtual_path} [MEC]", str(mec_error)))
                                    print(f"Package MEC import failed: {virtual_path}: {mec_error}")

                            actor_data = (actor_payload or {}).get("actors") or []
                            if (self.import_niagara or self.import_models or self.import_cameras or self.import_helpers or self.import_lights or self.import_light_probes) and actor_data:
                                try:
                                    actor_created, actor_missing = map_import.import_map_entries(
                                        actor_data,
                                        virtual_path,
                                        exposure_mult=exposure_mult,
                                        attenuation_radius_mult=self.attenuation_radius_mult,
                                        location_scale=self.scale_factor,
                                        always_cast_shadows=self.always_cast_shadows,
                                        static_mesh_resolver=static_mesh_resolver,
                                        skeletal_mesh_resolver=skeletal_mesh_resolver,
                                        import_models=self.import_models,
                                        import_lights=self.import_lights,
                                        import_point_lights=self.import_point_lights,
                                        import_spot_lights=self.import_spot_lights,
                                        import_rect_lights=self.import_rect_lights,
                                        import_directional_lights=self.import_directional_lights,
                                        import_skylights=self.import_skylights,
                                        import_height_fog=self.import_height_fog,
                                        decal_batch=decal_batch,
                                        import_splines=self.import_models and self.import_splines,
                                        import_collision=include_collision and self.import_collision,
                                        collision_mesh_resolver=collision_resolver,
                                        bake_light_parameters=self.bake_light_parameters,
                                        import_reflection_probes=self.import_light_probes,
                                        light_texture_loader=package_session,
                                        niagara_importer=import_niagara if self.import_niagara else None,
                                        **landscape_options(self),
                                        **component_options(self),
                                    )
                                    actor_created_total += actor_created
                                    actor_missing_total |= actor_missing
                                except Exception as actor_error:
                                    failures.append((f"{virtual_path} [actors]", str(actor_error)))
                                    print(f"Package actor import failed: {virtual_path}: {actor_error}")

                            from ....formats.ue_map.loading_regions import create_regions
                            actor_created_total += create_regions(context, self, package_session, queue, virtual_path, actor_data)
                            if self.recursive_import and not self.defer_streaming_maps:
                                queue.extend(actor_data)
                            completed_map_total += 1
                        except Exception as map_error:
                            failures.append((virtual_path, str(map_error)))
                            print(f"Package batch map failed: {virtual_path}: {map_error}")
                        if self.import_textures:
                            try:
                                # Texture requests happen during Blender's import,
                                # after the early package cleanup above.
                                package_session.release_batch_memory()
                            except Exception as cleanup_error:
                                print(f"Package bridge cleanup failed: {cleanup_error}")
                        window_manager.progress_update(map_index)
    except Exception as exc:
        report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_IMPORT_FAILED.format(exc=(exc)))
        return {'CANCELLED'}
    finally:
        window_manager.progress_end()

    map_import.decals.project_decals(decal_batch)
    if not processed_total and not actor_created_total:
        detail = f" First failure: {failures[0][1]}" if failures else ""
        report(self, {'WARNING'}, strings.MESSAGE_NO_SELECTED_UMAP_PRODUCED_IMPORTABLE_GEOMETRY_OR_ACTORS.format(detail=(detail)))
        return {'CANCELLED'}
    message = strings.MESSAGE_COMPLETED_PACKAGE_UMAP_S.format(completed_map_total=(completed_map_total), count=(len(virtual_paths)))
    if processed_total:
        message += strings.MESSAGE_MEC_DATASET_S.format(processed_total=(processed_total))
    if skipped_total:
        message += strings.MESSAGE_SKIPPED.format(skipped_total=(skipped_total))
    if failures:
        message += strings.MESSAGE_STAGE_FAILURE_S.format(count=(len(failures)))
    if unresolved_total:
        message += strings.MESSAGE_UNRESOLVED_TEXTURE_PATH_S.format(unresolved_total=(unresolved_total))
    if standard_actor_count := actor_created_total - niagara_created_total:
        message += strings.MESSAGE_ACTOR_LIGHT_OBJECT_S.format(actor_created_total=standard_actor_count)
    if niagara_created_total:
        message += strings.MESSAGE_NIAGARA_MAP_IMPORT_COUNT.format(count=niagara_created_total)
    if actor_missing_total:
        message += strings.MESSAGE_ACTOR_ASSET_S_UNAVAILABLE.format(count=(len(actor_missing_total)))
        missing_preview = sorted(actor_missing_total, key=str.casefold)
        if len(missing_preview) > 20:
            missing_preview = missing_preview[:20] + ["..."]
        print(
            "[FF7R Package UMAP] ERROR: "
            f"{len(actor_missing_total)} actor asset(s) could not be loaded: "
            + ", ".join(missing_preview)
        )
    report(self, {'INFO'}, message)
    return {'FINISHED'}


FF7R_REBIRTH_OT_import_mec_game_packages = make_package_map_importer(
    class_name="FF7R_REBIRTH_OT_import_mec_game_packages",
    bl_idname="import_scene.ff7r_rebirth_mec_game_packages",
    module_name=__name__,
    source=PackageMapSource(strings.LABEL_REBIRTH, _package_umap_browser, _execute_package_umaps,
                            defaults=_package_umap_defaults),
    massive_environment=True,
    offset_faces_default=True,
    light_probes_default=False,
    configuration_properties={"import_niagara": bpy.props.BoolProperty(
        name=strings.LABEL_NIAGARA_SYSTEMS, default=False, description=strings.MAP_IMPORT_NIAGARA,
    )},
    persisted_configuration=("import_niagara",),
)


class FF7R_REBIRTH_OT_import_kdi_game_packages(SQEX_LoggedOperator):
    bl_idname = "import_scene.ff7r_rebirth_kdi_game_packages"
    bl_label = strings.LABEL_KINEDRIVER_JSON_FROM_REBIRTH_PACKAGES
    bl_description = strings.REBIRTH_KDI_DESCRIPTION
    bl_options = {'REGISTER', 'UNDO'}

    virtual_path: bpy.props.StringProperty(
        name=strings.LABEL_PACKAGE_KDI,
        description=strings.REBIRTH_KDI_VIRTUAL_PATH,
        search=_search_virtual_kdis,
        search_options={'SORT'},
    )
    replace_previous_generated: bpy.props.BoolProperty(
        name=strings.LABEL_REPLACE_PREVIOUS_GENERATED_KDI_LAYER,
        default=True,
    )
    # The package skeleton applies a +90-degree roll to align with the established
    # loose-JSON KDI convention. Its KDI scalar target channels therefore cycle
    # X -> Y, Y -> Z, Z -> X. Loose-file/umodel armatures retain XZY.
    translation_axis_order: bpy.props.EnumProperty(
        name=strings.LABEL_TRANSLATION_AXIS_MAPPING,
        items=AXIS_ORDER_ITEMS,
        default="YZX",
    )
    scale_axis_order: bpy.props.EnumProperty(
        name=strings.LABEL_SCALE_AXIS_MAPPING,
        items=AXIS_ORDER_ITEMS,
        default="YZX",
    )

    # Exclude axis orders: derived from active armature on invoke to avoid stale conventions.
    _persisted_props = ("replace_previous_generated",)

    def invoke(self, context, _event):
        prefs = _preferences(context)
        if prefs is None:
            report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
            return {'CANCELLED'}
        armature = context.active_object
        if armature and armature.type == "ARMATURE":
            package_profile = armature.get(KDI_COORDINATE_PROFILE_PROPERTY)
            axis_order = coordinate_profile_axis_order(package_profile or COORDINATE_PROFILE_REFERENCE)
            self.translation_axis_order = axis_order
            self.scale_axis_order = axis_order
        self._load_last_import_settings(context)
        try:
            paths = refresh_kdi_index(
                bpy.path.abspath(prefs.rebirth_install_root),
                bpy.path.abspath(prefs.oodle_dll),
                bpy.path.abspath(prefs.rebirth_usmap_path),
            )
        except Exception as exc:
            report(self, {'ERROR'}, str(exc))
            return {'CANCELLED'}
        if not paths:
            report(self, {'WARNING'}, strings.MESSAGE_NO_KDI_ASSETS_WERE_FOUND_IN_THE_MOUNTED_GAME_PACKAGES)
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=850)

    def draw(self, _context):
        layout = self.layout
        layout.label(text=strings.LABEL_KDI_ASSETS_MOUNTED.format(count=(len(_VIRTUAL_KDIS))), icon='PACKAGE')
        layout.prop(self, "virtual_path", icon='VIEWZOOM')
        layout.separator()
        layout.prop(self, "replace_previous_generated")
        layout.label(text=strings.LABEL_EXPERIMENTAL_TARGET_AXIS_MAPPING)
        layout.prop(self, "translation_axis_order")
        layout.prop(self, "scale_axis_order")

    def execute(self, context):
        prefs = _preferences(context)
        virtual_path = self.virtual_path.strip().replace("\\", "/")
        if not _VIRTUAL_KDIS:
            refresh_kdi_index(
                bpy.path.abspath(prefs.rebirth_install_root),
                bpy.path.abspath(prefs.oodle_dll),
                bpy.path.abspath(prefs.rebirth_usmap_path),
            )
        if virtual_path not in _VIRTUAL_KDIS:
            report(self, {'ERROR'}, strings.MESSAGE_CHOOSE_A_KDI_PATH_FROM_THE_PACKAGE_SEARCH_RESULTS)
            return {'CANCELLED'}

        try:
            with tempfile.TemporaryDirectory(prefix="sqex_kdi_") as temp_dir:
                session = PackageAssetSession(
                    bpy.path.abspath(prefs.rebirth_install_root),
                    bpy.path.abspath(prefs.oodle_dll),
                    bpy.path.abspath(prefs.rebirth_usmap_path),
                )
                with session:
                    kdi_asset = session.kdi_asset(virtual_path)
                kdi_path = os.path.join(temp_dir, os.path.basename(virtual_path) + ".json")
                with open(kdi_path, "w", encoding="utf-8") as stream:
                    json.dump([kdi_asset], stream, ensure_ascii=False, indent=2)
                result = bpy.ops.import_scene.sqex_kinedriver_json(
                    filepath=kdi_path,
                    replace_previous_generated=self.replace_previous_generated,
                    translation_axis_order=self.translation_axis_order,
                    scale_axis_order=self.scale_axis_order,
                    coordinate_profile=(
                        context.active_object.get(
                            KDI_COORDINATE_PROFILE_PROPERTY,
                            COORDINATE_PROFILE_REFERENCE,
                        )
                        if context.active_object and context.active_object.type == "ARMATURE"
                        else COORDINATE_PROFILE_REFERENCE
                    ),
                )
        except Exception as exc:
            report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_KDI_IMPORT_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        if result != {'FINISHED'}:
            report(self, {'ERROR'}, strings.MESSAGE_THE_KDI_DRIVER_GENERATOR_COULD_NOT_COMPLETE)
            return {'CANCELLED'}
        self._save_last_import_settings(context)
        report(self, {'INFO'}, strings.MESSAGE_IMPORTED_KDI_DRIVERS_FROM.format(virtual_path=(virtual_path)))
        return {'FINISHED'}


def _kdi_path_for_skeleton(virtual_path: str) -> str | None:
    """Derive the associated KDI asset's virtual path from a Skeleton's, if any.

    Character asset folders name these as siblings, e.g. ``PC0000_00_Skeleton.uasset``
    next to ``PC0000_00_KDI.uasset`` -- same directory, ``_Skeleton`` swapped for
    ``_KDI``. Confirmed for Cloud; callers must still check the mounted _KDI index,
    since plenty of Skeletons (most enemies/props) have no KineDriver rig at all.
    """
    suffix = "_skeleton.uasset"
    if not virtual_path.casefold().endswith(suffix):
        return None
    return virtual_path[: -len(suffix)] + "_KDI.uasset"


def _secondary_kdi_paths_for_skeleton(virtual_path: str, available: list[str]) -> list[str]:
    """Sibling ``<stem>_KDI_<suffix>.uasset`` passes for a Skeleton, if any."""
    main = _kdi_path_for_skeleton(virtual_path)
    if main is None:
        return []
    return _secondary_kdi_paths_for_main(main, available)


def _secondary_kdi_paths_for_main(main: str, available: list[str]) -> list[str]:
    """Return secondary passes belonging to one explicit main KDI asset."""
    prefix = main[: -len(".uasset")] + "_"
    lowered = prefix.casefold()
    return sorted(
        (path for path in available
         if path.casefold().startswith(lowered) and path.casefold().endswith(".uasset")),
        key=str.casefold,
    )


def _skeletal_mesh_kdi_paths(skeletal_mesh: dict) -> list[str]:
    """Normalized KDI references authored on this exact SkeletalMesh variant."""
    paths = []
    seen = set()
    for value in skeletal_mesh.get("kdiPaths") or []:
        if not isinstance(value, str):
            continue
        path = value.strip().replace("\\", "/").lstrip("/")
        key = path.casefold()
        if path and key not in seen:
            paths.append(path)
            seen.add(key)
    return paths


def _skeletal_mesh_bnm_paths(skeletal_mesh: dict) -> tuple[str, ...]:
    """Return the exact Bonamik assets authored for this mesh variant.

    BNM follows the mesh's AssetUserData association, rather than the shared
    Skeleton naming convention.  Keep this beside the KDI resolver because the
    two lists are siblings in ``SQEX_KBD_AssetUserData``.
    """
    return bnm_parser.associated_bnm_paths(skeletal_mesh)


def _load_skeletal_mesh_bnm_assets(
        session: PackageAssetSession,
        skeletal_mesh: dict,
) -> list[tuple[str, bnm_parser.BonamikAsset]]:
    """Read and validate BNM data without turning it into Blender physics.

    This is deliberately best-effort.  A new or partially mapped Bonamik
    record must not prevent its render mesh from importing; it is reported to
    the console and can be investigated with the gargoyle's standalone ``bnm``
    action.
    """
    assets: list[tuple[str, bnm_parser.BonamikAsset]] = []
    for bnm_path in _skeletal_mesh_bnm_paths(skeletal_mesh):
        try:
            asset = bnm_parser.parse_bnm(
                session.bnm_asset(bnm_path, report_errors=False)
            )
            assets.append((bnm_path, asset))
        except Exception as exc:
            print(f"  Warning: associated BNM '{bnm_path}' could not be read: {exc}")
    return assets


def _import_secondary_kdi_passes(
        secondary_assets: list[tuple[str, dict]],
        temp_dir: str,
) -> str:
    """Stack a character's secondary KDI passes onto the main layer.

    Takes assets already fetched from the gargoyle rather than a live session:
    drivers are built after the session block has closed, so anything read
    lazily here would find the gargoyle gone.

    Each is imported additively, so a pass that re-drives a channel the main
    layer already owns has that channel skipped rather than clobbering it. A
    failure here only shortens the report -- it must never fail the import,
    since the skeleton and the main KDI layer are already in place.
    """
    armature = bpy.context.active_object
    preserve_ue_axis_order = bool(
        armature
        and armature.type == "ARMATURE"
        and armature.get(AXIS_ORDER_PROPERTY) == AXIS_ORDER_UNREAL
    )
    coordinate_profile = (
        COORDINATE_PROFILE_REFERENCE
        if preserve_ue_axis_order
        else COORDINATE_PROFILE_PACKAGE_SKELETON_ROLL_90
    )
    if armature and armature.type == "ARMATURE":
        coordinate_profile = armature.get(KDI_COORDINATE_PROFILE_PROPERTY, coordinate_profile)
    axis_order = coordinate_profile_axis_order(coordinate_profile)
    from ....formats.kdi.drivers import import_kdi_asset_data

    imported, skipped = [], []
    for secondary_path, asset in secondary_assets:
        label = os.path.basename(secondary_path)
        try:
            if not (asset and asset.get("Properties")) or armature is None or armature.type != "ARMATURE":
                skipped.append(label)
                continue
            import_kdi_asset_data(
                bpy.context,
                armature,
                asset,
                Path(label + ".json"),
                replace_previous_generated=False,
                additive=True,
                translation_axis_order=axis_order,
                scale_axis_order=axis_order,
                coordinate_profile=coordinate_profile,
                source_label=secondary_path,
            )
            imported.append(label)
        except Exception as exc:
            print(f"  Warning: secondary KDI '{secondary_path}' was not imported: {exc}")
            skipped.append(label)
    note = ""
    if imported:
        note += f"; stacked {len(imported)} secondary KDI pass(es): {', '.join(imported)}"
    if skipped:
        note += f"; {len(skipped)} secondary pass(es) skipped: {', '.join(skipped)}"
    return note


def _character_family_search_path(virtual_path: str) -> str | None:
    """Return the narrow game-package prefix for one playable-character family."""
    match = re.search(r"/Character/Player/(PC\d{4})_\d{2}(?:_|/)", virtual_path, re.IGNORECASE)
    if match is None:
        return None
    return f"Character/Player/{match.group(1).upper()}_"


def _restrict_skeleton_to_folder_mesh_bones(
        skeleton_asset: dict,
        usage: dict,
        skeleton_virtual_path: str,
) -> tuple[dict, int, int]:
    """Keep the folder mesh's complete ReferenceSkeleton and parent hierarchy."""
    folder = skeleton_virtual_path.split("/Model/", 1)[0].casefold()
    referenced_bones = set()
    for mesh in usage.get("meshes") or []:
        if str(mesh.get("variantFolder") or "").casefold() == folder:
            # Mesh ReferenceSkeleton is the subset FModel/umodel export. It includes
            # unweighted procedural/KDI bones such as R_TopBeltOsKdi; BoneMap and
            # ActiveBoneIndices intentionally do not.
            referenced_bones.update(mesh.get("referenceBoneNames") or [])
    if not referenced_bones:
        raise ValueError(strings.MESSAGE_NO_MESH_REFERENCESKELETON_BONES_WERE_FOUND_BESIDE_THIS_SKELETO)
    return _restrict_skeleton_to_referenced_bones(
        skeleton_asset, referenced_bones
    )


def _resolve_kdi_paths_with_session(
        session: PackageAssetSession,
        kdi_virtual_path: str | None,
        *,
        import_secondary_kdi: bool,
) -> tuple[str | None, list[str]]:
    if not kdi_virtual_path or not kdi_virtual_path.casefold().endswith(".uasset"):
        return None, []
    try:
        stem_prefix = kdi_virtual_path[:-len(".uasset")]
        candidates = session.find_files(prefix=stem_prefix, suffix=".uasset").get("files") or []
    except Exception:
        return None, []
    matched_main = next(
        (path for path in candidates if path.casefold() == kdi_virtual_path.casefold()),
        None,
    )
    secondary = (
        _secondary_kdi_paths_for_main(matched_main or kdi_virtual_path, candidates)
        if import_secondary_kdi
        else []
    )
    return matched_main, secondary


def _import_skeleton_package(
        context,
        virtual_path: str,
        *,
        session: PackageAssetSession | None = None,
        armature_name: str = "",
        scale_factor: float = 0.01,
        connect_bones: bool = False,
        attachment_sockets: str = ATTACHMENT_SOCKETS_BONES,
        setup_naive_ik: bool = False,
        create_limbal_bone: bool = True,
        generate_mouth_controls: bool = False,
        import_secondary_kdi: bool = True,
        import_kdi: bool = False,
        kdi_virtual_path_override: str = "",
        referenced_bone_names_json: str = "",
        create_variant_bone_collections: bool = True,
        import_mesh_referenced_bones_only: bool = False,
        face_y_forward: str = FACE_FORWARD_UNREAL,
        preserve_ue_axis_order: bool = False,
        warning_reporter=None,
) -> tuple[bpy.types.Object, str, str, str, str]:
    """Import one Rebirth Skeleton package (optionally reusing an already-open session)."""
    prefs = _preferences(context)
    kdi_override = kdi_virtual_path_override.strip().replace("\\", "/").lstrip("/")
    requested_kdi = (
        (kdi_override or _kdi_path_for_skeleton(virtual_path))
        if import_kdi
        else None
    )

    referenced_bone_names = set()
    if referenced_bone_names_json.strip():
        try:
            decoded_bone_names = json.loads(referenced_bone_names_json)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                strings.MESSAGE_THE_SKELETALMESH_REFERENCESKELETON_BONE_LIST_IS_INVALID
            ) from exc
        if not isinstance(decoded_bone_names, list):
            raise RuntimeError(
                strings.MESSAGE_THE_SKELETALMESH_REFERENCESKELETON_BONE_LIST_IS_INVALID
            )
        referenced_bone_names = {
            name for name in decoded_bone_names
            if isinstance(name, str) and name
        }

    def _fetch(active_session: PackageAssetSession):
        skeleton_asset = active_session.skeleton_asset(virtual_path)
        kdi_virtual_path = None
        secondary_kdi_paths: list[str] = []
        if requested_kdi is not None:
            kdi_virtual_path, secondary_kdi_paths = _resolve_kdi_paths_with_session(
                active_session, requested_kdi, import_secondary_kdi=import_secondary_kdi
            )
        kdi_asset = None
        secondary_kdi_assets: list[tuple[str, dict]] = []
        if kdi_virtual_path is not None:
            try:
                kdi_asset = active_session.kdi_asset(kdi_virtual_path)
            except Exception as exc:
                print(f"  Warning: associated KDI '{kdi_virtual_path}' could not be fetched: {exc}")
            for secondary_path in secondary_kdi_paths:
                try:
                    secondary_kdi_assets.append(
                        (secondary_path, active_session.kdi_asset(secondary_path))
                    )
                except Exception as exc:
                    print(f"  Warning: secondary KDI '{secondary_path}' could not be fetched: {exc}")
        variant_bone_usage = None
        family_search_path = _character_family_search_path(virtual_path)
        needs_variant_usage = (
            (
                (create_variant_bone_collections and not import_mesh_referenced_bones_only)
                or (import_mesh_referenced_bones_only and not referenced_bone_names)
            )
            and family_search_path is not None
        )
        if needs_variant_usage:
            try:
                variant_bone_usage = active_session.skeleton_bone_usage(
                    virtual_path, family_search_path
                )
            except Exception as exc:
                print(f"  Warning: variant bone usage could not be read: {exc}")
        return skeleton_asset, kdi_virtual_path, kdi_asset, secondary_kdi_assets, variant_bone_usage

    if session is not None:
        skeleton_asset, kdi_virtual_path, kdi_asset, secondary_kdi_assets, variant_bone_usage = _fetch(session)
    else:
        with PackageAssetSession(
            bpy.path.abspath(prefs.rebirth_install_root),
            bpy.path.abspath(prefs.oodle_dll),
            bpy.path.abspath(prefs.rebirth_usmap_path),
        ) as owned_session:
            skeleton_asset, kdi_virtual_path, kdi_asset, secondary_kdi_assets, variant_bone_usage = _fetch(owned_session)
    if not skeleton_asset.get("bones"):
        raise RuntimeError(strings.MESSAGE_THE_BRIDGE_RETURNED_NO_BONES_FOR_THIS_ASSET)
    reduced_bone_note = ""
    if import_mesh_referenced_bones_only:
        if referenced_bone_names:
            skeleton_asset, referenced_count, retained_count = (
                _restrict_skeleton_to_referenced_bones(
                    skeleton_asset, referenced_bone_names
                )
            )
        else:
            if not variant_bone_usage:
                raise RuntimeError(
                    strings.MESSAGE_MESH_BONE_USAGE_IS_UNAVAILABLE_CANNOT_MAKE_A_REDUCED_SKELETON
                )
            skeleton_asset, referenced_count, retained_count = (
                _restrict_skeleton_to_folder_mesh_bones(
                    skeleton_asset, variant_bone_usage, virtual_path
                )
            )
        reduced_bone_note = (
            strings.MESSAGE_RETAINED_HIERARCHY_BONE_S_FROM_MESH_REFERENCESKELETON_BONE_S.format(
                retained_count=retained_count, referenced_count=referenced_count
            )
        )
    skeleton_stem = os.path.basename(virtual_path)
    if skeleton_stem.lower().endswith(".uasset"):
        skeleton_stem = skeleton_stem[: -len(".uasset")]
    socket_data = (
        skeleton_asset.get("sockets") or []
        if attachment_sockets != ATTACHMENT_SOCKETS_NONE
        else []
    )
    armature_obj = build_armature_from_bones(
        context,
        armature_name.strip()
        or skeleton_asset.get("name")
        or skeleton_stem,
        _bones_from_gargoyle(skeleton_asset),
        socket_data,
        scale_factor=scale_factor,
        connect_bones=connect_bones,
        create_socket_empties=(attachment_sockets == ATTACHMENT_SOCKETS_EMPTIES),
        create_socket_bones=(attachment_sockets == ATTACHMENT_SOCKETS_BONES),
        setup_naive_ik=setup_naive_ik,
        create_limbal_bone=create_limbal_bone,
        face_y_forward=_face_y_forward_enabled(face_y_forward),
        preserve_ue_axis_order=preserve_ue_axis_order,
    )
    armature_obj[SKELETON_ASSET_PATH_PROPERTY] = virtual_path
    armature_obj[KDI_COORDINATE_PROFILE_PROPERTY] = (
        COORDINATE_PROFILE_SOURCE_AXES
        if preserve_ue_axis_order
        else COORDINATE_PROFILE_PACKAGE_SKELETON_ROLL_90
    )

    collection_note = ""
    if variant_bone_usage and not import_mesh_referenced_bones_only:
        created_collections = _create_variant_bone_collections(
            armature_obj, variant_bone_usage
        )
        if created_collections:
            bone_count = sum(created_collections.values())
            collection_note = (
                strings.MESSAGE_CREATED_VARIANT_BONE_COLLECTION_S_WITH_EXCLUSIVE_BONE_S.format(
                    count=len(created_collections), bone_count=bone_count
                )
            )

    kdi_note = ""
    if kdi_asset and kdi_asset.get("Properties"):
        from ....formats.kdi.drivers import import_kdi_asset_data

        for obj in context.selected_objects:
            obj.select_set(False)
        context.view_layer.objects.active = armature_obj
        armature_obj.select_set(True)
        try:
            _kdi_res, kdi_message = import_kdi_asset_data(
                context,
                armature_obj,
                kdi_asset,
                Path(os.path.basename(kdi_virtual_path) + ".json"),
                replace_previous_generated=True,
                translation_axis_order="XYZ" if preserve_ue_axis_order else "YZX",
                scale_axis_order="XYZ" if preserve_ue_axis_order else "YZX",
                coordinate_profile=(
                    COORDINATE_PROFILE_SOURCE_AXES
                    if preserve_ue_axis_order
                    else COORDINATE_PROFILE_PACKAGE_SKELETON_ROLL_90
                ),
                source_label=kdi_virtual_path,
            )
            print(f"[Talisman INFO] {kdi_message}")
            kdi_note = strings.MESSAGE_ALSO_IMPORTED_KDI_DRIVERS_FROM.format(kdi_virtual_path=kdi_virtual_path)
            if secondary_kdi_assets:
                kdi_note += _import_secondary_kdi_passes(
                    secondary_kdi_assets,
                    "",
                )
        except Exception as exc:
            kdi_note = strings.MESSAGE_THE_ASSOCIATED_KDI_COULD_NOT_BE_IMPORTED_DC4D01E8.format(exc=exc)

    mouth_note = ""
    if generate_mouth_controls:
        try:
            mouth_count = generate_mouth_rig(context, armature_obj)
            mouth_note = strings.MESSAGE_ADDED_JAW_CONTROL_FOR_MOUTH_BONES.format(mouth_count=mouth_count)
            if armature_obj.get("sqex_lip_rig"):
                mouth_note += strings.MESSAGE_AND_8_SMOOTH_LIP_HANDLES
        except Exception as exc:
            mouth_note = strings.MESSAGE_MOUTH_CONTROLS_SKIPPED
            if warning_reporter is not None:
                warning_reporter(strings.MESSAGE_MOUTH_CONTROLS_SKIPPED_4003C1E3.format(exc=exc))
    return armature_obj, reduced_bone_note, collection_note, kdi_note, mouth_note


class FF7R_REBIRTH_OT_import_skeleton_game_packages(SQEX_LoggedOperator):
    bl_idname = "import_scene.ff7r_rebirth_skeleton_game_packages"
    bl_label = strings.LABEL_SKELETON_FROM_REBIRTH_PACKAGES
    bl_description = strings.REBIRTH_SKELETON_DESCRIPTION
    bl_options = {'REGISTER', 'UNDO'}

    virtual_path: bpy.props.StringProperty(
        name=strings.LABEL_PACKAGE_SKELETON,
        description=strings.REBIRTH_KDI_VIRTUAL_PATH,
        search=_search_virtual_skeletons,
        search_options={'SORT'},
    )
    armature_name: bpy.props.StringProperty(
        name=strings.LABEL_ARMATURE_NAME,
        description=strings.REBIRTH_SKELETON_ARMATURE_NAME,
        default="",
    )
    scale_factor: bpy.props.FloatProperty(name=strings.LABEL_SCALE, default=0.01, min=0.0001, max=100.0)
    connect_bones: bpy.props.BoolProperty(
        name=strings.LABEL_CONNECT_BONES_TO_PARENT,
        description=(
            strings.REBIRTH_SKELETAL_MESH_CONNECT_BONES
        ),
        default=False,
    )
    attachment_sockets: bpy.props.EnumProperty(
        name=strings.LABEL_ATTACHMENT_SOCKETS,
        description=strings.REBIRTH_SKELETAL_MESH_ATTACHMENT_SOCKETS,
        items=ATTACHMENT_SOCKETS_ITEMS,
        default=ATTACHMENT_SOCKETS_EMPTIES,
    )
    setup_naive_ik: bpy.props.BoolProperty(
        name=strings.LABEL_CREATE_LIMB_IK_CONTROLS,
        description=(
            strings.REBIRTH_SKELETAL_MESH_SETUP_NAIVE_IK
        ),
        default=False,
    )
    create_limbal_bone: bpy.props.BoolProperty(
        name=strings.LABEL_CREATE_C_LIMBAL_EYE_CONTROLLER,
        description=(
            strings.REBIRTH_SKELETON_CREATE_LIMBAL_BONE
        ),
        default=False,
    )
    generate_mouth_controls: bpy.props.BoolProperty(
        name=strings.LABEL_GENERATE_MOUTH_CONTROLS_EXPERIMENTAL,
        description=(
            strings.REBIRTH_SKELETAL_MESH_GENERATE_MOUTH_CONTROLS
        ),
        default=False,
    )
    import_secondary_kdi: bpy.props.BoolProperty(
        name=strings.LABEL_ALSO_IMPORT_SECONDARY_KDI_PASSES,
        description=(
            strings.REBIRTH_SKELETON_IMPORT_SECONDARY_KDI
        ),
        default=True,
    )
    import_kdi: bpy.props.BoolProperty(
        name=strings.LABEL_IMPORT_ASSOCIATED_KDI,
        description=(
            strings.REBIRTH_SKELETON_IMPORT_KDI
        ),
        # Internal override for full-rig callers (e.g. cutscene importer); default is armature-only.
        default=False,
    )
    kdi_virtual_path_override: bpy.props.StringProperty(
        name=strings.LABEL_KDI_PATH_OVERRIDE,
        description=(
            strings.REBIRTH_SKELETON_KDI_VIRTUAL_PATH_OVERRIDE
        ),
        default="",
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    referenced_bone_names_json: bpy.props.StringProperty(
        name=strings.LABEL_MESH_REFERENCESKELETON_BONES,
        description=strings.REBIRTH_SKELETON_REFERENCED_BONE_NAMES_JSON,
        default="",
        options={'HIDDEN', 'SKIP_SAVE'},
    )
    create_variant_bone_collections: bpy.props.BoolProperty(
        name=strings.LABEL_CREATE_VARIANT_BONE_COLLECTIONS,
        description=(
            strings.REBIRTH_SKELETAL_MESH_CREATE_VARIANT_BONE_COLLECTIONS
        ),
        default=True,
    )
    import_mesh_referenced_bones_only: bpy.props.BoolProperty(
        name=strings.LABEL_ONLY_IMPORT_BONES_USED_BY_MESHES_IN_THIS_FOLDER,
        description=(
            strings.REBIRTH_SKELETON_IMPORT_MESH_REFERENCED_BONES_ONLY
        ),
        default=False,
    )
    face_y_forward: bpy.props.EnumProperty(
        name=strings.LABEL_FACE_FORWARD,
        description=strings.REBIRTH_SKELETON_FACE_Y_FORWARD,
        items=FACE_FORWARD_ITEMS,
        default=FACE_FORWARD_UNREAL,
    )
    preserve_ue_axis_order: bpy.props.BoolProperty(
        name=strings.LABEL_KEEP_ORIGINAL_UE_AXIS_ORDERING,
        description=strings.REBIRTH_SKELETON_PRESERVE_UE_AXIS_ORDER,
        default=False,
    )

    _persisted_props = (
        "scale_factor",
        "connect_bones",
        "attachment_sockets",
        "setup_naive_ik",
        "create_limbal_bone",
        "generate_mouth_controls",
        "create_variant_bone_collections",
        "import_mesh_referenced_bones_only",
        "face_y_forward",
        "preserve_ue_axis_order",
    )

    def invoke(self, context, _event):
        prefs = _preferences(context)
        if prefs is None:
            report(self, {'ERROR'}, strings.MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE)
            return {'CANCELLED'}
        self._load_last_import_settings(context)
        try:
            paths = refresh_skeleton_index(
                bpy.path.abspath(prefs.rebirth_install_root),
                bpy.path.abspath(prefs.oodle_dll),
                bpy.path.abspath(prefs.rebirth_usmap_path),
            )
        except Exception as exc:
            report(self, {'ERROR'}, str(exc))
            return {'CANCELLED'}
        if not paths:
            report(self, {'WARNING'}, strings.MESSAGE_NO_SKELETON_ASSETS_WERE_FOUND_IN_THE_MOUNTED_GAME_PACKAGES)
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=850)

    def draw(self, _context):
        layout = self.layout
        layout.label(text=strings.LABEL_SKELETON_ASSETS_MOUNTED.format(count=(len(_VIRTUAL_SKELETONS))), icon='PACKAGE')
        layout.prop(self, "virtual_path", icon='VIEWZOOM')
        layout.separator()
        layout.prop(self, "armature_name")
        layout.prop(self, "scale_factor")
        layout.prop(self, "connect_bones")
        layout.prop(self, "attachment_sockets")
        layout.prop(self, "setup_naive_ik")
        layout.prop(self, "create_limbal_bone")
        layout.prop(self, "generate_mouth_controls")
        layout.prop(self, "create_variant_bone_collections")
        layout.prop(self, "import_mesh_referenced_bones_only")
        layout.prop(self, "face_y_forward")
        layout.prop(self, "preserve_ue_axis_order")

    def execute(self, context):
        prefs = _preferences(context)
        virtual_path = self.virtual_path.strip().replace("\\", "/")
        if not _VIRTUAL_SKELETONS:
            refresh_skeleton_index(
                bpy.path.abspath(prefs.rebirth_install_root),
                bpy.path.abspath(prefs.oodle_dll),
                bpy.path.abspath(prefs.rebirth_usmap_path),
            )
        if virtual_path not in _VIRTUAL_SKELETONS:
            report(self, {'ERROR'}, strings.MESSAGE_CHOOSE_A_SKELETON_PATH_FROM_THE_PACKAGE_SEARCH_RESULTS)
            return {'CANCELLED'}

        try:
            armature_obj, reduced_bone_note, collection_note, kdi_note, mouth_note = _import_skeleton_package(
                context,
                virtual_path,
                armature_name=self.armature_name,
                scale_factor=self.scale_factor,
                connect_bones=self.connect_bones,
                attachment_sockets=self.attachment_sockets,
                setup_naive_ik=self.setup_naive_ik,
                create_limbal_bone=self.create_limbal_bone,
                generate_mouth_controls=self.generate_mouth_controls,
                import_secondary_kdi=self.import_secondary_kdi,
                import_kdi=self.import_kdi,
                kdi_virtual_path_override=self.kdi_virtual_path_override,
                referenced_bone_names_json=self.referenced_bone_names_json,
                create_variant_bone_collections=self.create_variant_bone_collections,
                import_mesh_referenced_bones_only=self.import_mesh_referenced_bones_only,
                face_y_forward=self.face_y_forward,
                preserve_ue_axis_order=self.preserve_ue_axis_order,
                warning_reporter=lambda msg: report(self, {'WARNING'}, msg),
            )
        except Exception as exc:
            report(self, {'ERROR'}, strings.MESSAGE_PACKAGE_SKELETON_IMPORT_FAILED.format(exc=(exc)))
            return {'CANCELLED'}
        self._save_last_import_settings(context)
        report(self, {'INFO'}, strings.MESSAGE_IMPORTED_SKELETON_AS.format(name=(armature_obj.name), reduced_bone_note=(reduced_bone_note), collection_note=(collection_note), kdi_note=(kdi_note), mouth_note=(mouth_note)))
        return {'FINISHED'}


CLASSES = (
    FF7R_PG_mesh_search_entry,
    FF7R_UL_mesh_search_results,
    FF7R_PG_cutscene_search_entry,
    FF7R_UL_cutscene_search_results,
    FF7R_REBIRTH_OT_import_static_mesh_game_packages,
    FF7R_REBIRTH_OT_import_skeletal_mesh_game_packages,
    FF7R_REBIRTH_OT_import_cutscene_game_packages,
    FF7R_REBIRTH_OT_import_nearby_mec_terrain,
    FF7R_REBIRTH_OT_import_mec_game_packages,
    FF7R_REBIRTH_OT_import_kdi_game_packages,
    FF7R_REBIRTH_OT_import_skeleton_game_packages,
)


def register_runtime_properties() -> None:
    """The shared package browser owns the runtime browser property."""


def unregister_runtime_properties() -> None:
    """Remove the legacy property when reloading over an older add-on build."""
    if hasattr(bpy.types.WindowManager, "ff7r_package_browser"):
        del bpy.types.WindowManager.ff7r_package_browser
