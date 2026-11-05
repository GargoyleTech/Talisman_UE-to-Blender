"""Game-neutral package UMAP operator definitions and dialog lifecycle.

Title modules supply a source (browser/index configuration and import backend).
All standard UMAP operators use this factory, including generic Unreal. Keep
new options, persistence, dialog sizing and capability sections here.
"""

from dataclasses import dataclass

import bpy

from ...core.blender.reporting import SQEX_LoggedOperator, report
from ...games import package_browser
from ...language import strings
from ...ui.map_importer import draw_package_map_options
from ...ui.textures import TEXTURE_OPTION_NAMES, texture_properties
from .landscapes import OPTION_NAMES as LANDSCAPE_OPTION_NAMES


# One width for every standard package UMAP dialog.
UMAP_DIALOG_WIDTH = 800
UMAP_BROWSER_ROWS = 12


COMPONENT_OPTION_NAMES = ("import_static_meshes", "import_foliage", "import_skeletal_meshes",
                          "import_decals", "import_cameras", "import_helpers", "include_hidden_objects")


def component_options(operator):
    return {name: getattr(operator, name) for name in COMPONENT_OPTION_NAMES}


MAP_OPTION_NAMES = (
    *COMPONENT_OPTION_NAMES, "import_collision", "show_component_types", "show_lights", "show_textures",
    "recursive_import", "defer_streaming_maps", "import_height_fog", "scale_factor", "import_models", "import_splines", "offset_opposite_faces", *LANDSCAPE_OPTION_NAMES,
    "import_textures", *TEXTURE_OPTION_NAMES, "import_point_lights", "import_spot_lights", "import_rect_lights", "import_directional_lights", "import_skylights",
    "always_cast_shadows", "exposure", "attenuation_radius_mult", "import_light_probes", "bake_light_parameters",
)


def map_properties(*, offset_faces_default=True, light_probes_default=False):
    """Return fresh RNA properties so operator settings stay independent."""
    return {
        **texture_properties(),
        "expected_streaming_source": bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"}),
        **{key: bpy.props.BoolProperty(name=label, default=True, description=description) for key, label, description in (
            ("import_static_meshes", strings.LABEL_STATIC_MESHES, strings.MESSAGE_IMPORT_STATIC_MESH_PLACEMENTS),
            ("import_foliage", strings.LABEL_FOLIAGE, strings.MESSAGE_IMPORT_INSTANCED_FOLIAGE_AND_OTHER_INSTANCED_MESHES),
            ("import_skeletal_meshes", strings.LABEL_SKELETAL_MESHES, strings.MESSAGE_IMPORT_SKELETAL_MESH_PLACEMENTS),
            ("import_decals", strings.LABEL_DECALS, strings.MESSAGE_IMPORT_DECAL_COMPONENTS),
            ("import_cameras", strings.LABEL_CAMERAS, strings.MESSAGE_IMPORT_CAMERAS_AND_SCENE_CAPTURES),
            ("import_helpers", strings.LABEL_HELPERS_AND_MARKERS, strings.MESSAGE_IMPORT_ARROWS_BILLBOARDS_TEXT_LAYOUT_MARKERS_AND_EFFECTS),
            ("include_hidden_objects", strings.LABEL_INCLUDE_HIDDEN_OBJECTS, strings.MESSAGE_INCLUDE_COMPONENTS_MARKED_HIDDEN_OR_NOT_VISIBLE_GAME_LOGIC_MAY),
        )},
        "show_component_types": bpy.props.BoolProperty(name=strings.LABEL_COMPONENT_TYPES, default=True),
        "show_textures": bpy.props.BoolProperty(name=strings.LABEL_TEXTURES, default=True),
        "show_lights": bpy.props.BoolProperty(name=strings.LABEL_MAP_LIGHTS, default=True),
        "import_collision": bpy.props.BoolProperty(name=strings.LABEL_COLLISION, default=True,
            description=strings.MESSAGE_IMPORT_COLLISION_FROM_SUPPORTED_REBIRTH_COLLISION_PACKAGES_ENA),
        "recursive_import": bpy.props.BoolProperty(
            name=strings.LABEL_RECURSIVELY_IMPORT_STREAMING_LEVELS, default=False,
            description=strings.MAP_RECURSIVE_IMPORT),
        "scale_factor": bpy.props.FloatProperty(
            name=strings.LABEL_SCALE, default=0.01, min=0.000001, max=100.0,
            description=strings.SHARED_SCALE_FACTOR),
        "defer_streaming_maps": bpy.props.BoolProperty(
            name=strings.LABEL_DEFER_STREAMING_MAPS, default=False,
            description=strings.MAP_DEFER_STREAMING_MAPS),
        "import_height_fog": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_HEIGHT_FOG, default=True,
            description=strings.MAP_IMPORT_HEIGHT_FOG),
        "import_models": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_MODELS, default=True, description=strings.MAP_IMPORT_MODELS),
        "import_splines": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_SPLINES, default=True, description=strings.MAP_IMPORT_SPLINES),
        "import_landscapes": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_TERRAIN, default=True, description=strings.MAP_IMPORT_LANDSCAPES),
        "landscape_lod": bpy.props.IntProperty(
            name=strings.LABEL_TERRAIN_LOD, default=1, min=0, max=7, description=strings.MAP_LANDSCAPE_LOD),
        "max_landscape_vertices": bpy.props.IntProperty(
            name=strings.LABEL_TERRAIN_VERTEX_BUDGET, default=1_000_000, min=0, max=200_000_000,
            description=strings.MAP_LANDSCAPE_BUDGET),
        "landscape_layer_preview": bpy.props.BoolProperty(
            name=strings.LABEL_PREVIEW_PAINTED_LAYERS, default=False, description=strings.MAP_LANDSCAPE_PREVIEW),
        "offset_opposite_faces": bpy.props.BoolProperty(
            name=strings.LABEL_OFFSET_OVERLAPPING_FACES, default=offset_faces_default,
            description=strings.SHARED_OFFSET_OPPOSITE_FACES),
        "import_textures": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_AND_PACK_DDS_TEXTURES, default=True,
            description=strings.MAP_IMPORT_TEXTURES),
        "import_point_lights": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_POINT_LIGHTS, default=True, description=strings.MAP_IMPORT_POINT_LIGHTS),
        "import_spot_lights": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_SPOT_LIGHTS, default=True, description=strings.MAP_IMPORT_SPOT_LIGHTS),
        "import_rect_lights": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_AREA_LIGHTS, default=True, description=strings.MAP_IMPORT_RECT_LIGHTS),
        "import_directional_lights": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_SUN_LIGHTS, default=True, description=strings.MAP_IMPORT_DIRECTIONAL_LIGHTS),
        "import_skylights": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_SKYLIGHTS, default=True,
            description=strings.MESSAGE_IMPORT_SKYLIGHTS_AS_WORLD_ENVIRONMENTS_USE_STORED_CUBEMAPS_WHE),
        "always_cast_shadows": bpy.props.BoolProperty(
            name=strings.LABEL_ALWAYS_CAST_SHADOWS, default=False, description=strings.MAP_ALWAYS_CAST_SHADOWS),
        "bake_light_parameters": bpy.props.BoolProperty(
            name=strings.LABEL_BAKE_LIGHT_PARAMETERS, default=True, description=strings.MAP_BAKE_LIGHT_PARAMETERS),
        "exposure": bpy.props.FloatProperty(
            name=strings.LABEL_LIGHT_EXPOSURE, default=5.0, min=-16.0, max=16.0,
            description=strings.MAP_EXPOSURE),
        "attenuation_radius_mult": bpy.props.FloatProperty(
            name=strings.LABEL_ATTENUATION_RADIUS_MULTIPLIER, default=1.0, min=0.0, max=100.0,
            description=strings.MAP_ATTENUATION_RADIUS_MULT),
        "import_light_probes": bpy.props.BoolProperty(
            name=strings.LABEL_GENERATE_LIGHT_PROBES, default=light_probes_default, description=strings.MAP_IMPORT_LIGHT_PROBES),
    }


def load_map_import_settings(operator, context):
    """Migrate the remembered master light switch into the visible controls."""
    operator._load_last_import_settings(context)
    if not operator.import_lights:
        operator.import_point_lights = False
        operator.import_spot_lights = False
        operator.import_rect_lights = False
        operator.import_directional_lights = False
        operator.import_skylights = False
        operator.import_lights = True


MASSIVE_ENVIRONMENT_OPTION_NAMES = (
    "import_originals", "import_sway", "lod_mode", "lod_quality", "lod_level",
)


def massive_environment_properties():
    return {
        "import_originals": bpy.props.BoolProperty(name=strings.LABEL_IMPORT_ORIGINALS_AT_ORIGIN, default=False),
        "import_sway": bpy.props.BoolProperty(name=strings.LABEL_WIND_SWAY_AS_SHAPE_KEYS, default=True),
        "lod_mode": bpy.props.EnumProperty(
            name=strings.LABEL_LOD_LEVEL, default="QUALITY", items=(
                ("QUALITY", strings.LABEL_QUALITY, strings.REBIRTH_MEC_LOD_MODE_QUALITY),
                ("LEVEL", strings.LABEL_LEVEL, strings.REBIRTH_MEC_LOD_MODE_LEVEL),
                ("ALL", strings.LABEL_ALL_LODS, strings.REBIRTH_MEC_LOD_MODE_ALL),
            )),
        "lod_quality": bpy.props.FloatProperty(name=strings.LABEL_QUALITY, default=1.0, min=0.0, max=1.0, subtype='FACTOR'),
        "lod_level": bpy.props.IntProperty(name=strings.LABEL_LEVEL, default=0, min=-13, max=0),
    }


@dataclass
class MapBrowserState:
    browser: dict
    paths: list
    key: object = None
    ready: bool = True
    source: str = "mounted packages"
    messages: tuple = ()


@dataclass
class PackageMapSource:
    """Source configuration and backend hooks; common map controls stay here."""
    game_label: str
    browser_state: object
    execute: object
    defaults: object = None
    configure: object = None
    show_nanite: object = None


class PackageMapOperator:
    """Shared lifecycle; concrete RNA properties are added by the factory."""

    def invoke(self, context, _event):
        source = self._map_source
        try:
            if source.defaults is not None:
                source.defaults(self, context)
            load_map_import_settings(self, context)
            state = source.browser_state(self, context, refresh=True)
            if state.ready and not state.paths:
                raise ValueError(strings.MESSAGE_NO_UMAP_ASSETS_WERE_FOUND.format(game_label=(source.game_label)))
            package_browser.activate(context, state.browser, state.paths, dialog_operator=self.bl_idname)
            self._map_browser_key = state.key
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_UMAP_INDEX_FAILED.format(game_label=(source.game_label), exc=(exc)))
            return {"CANCELLED"}
        return package_browser.invoke_dialog(self, context, width=UMAP_DIALOG_WIDTH)

    def check(self, context):
        state = self._map_source.browser_state(self, context)
        if getattr(self, "_map_browser_key", None) != state.key:
            package_browser.activate(context, state.browser, state.paths, dialog_operator=self.bl_idname)
            self._map_browser_key = state.key
        return True

    def draw(self, context):
        layout = self.layout
        source = self._map_source
        if source.configure is not None:
            source.configure(self, context, layout)
        state = source.browser_state(self, context)
        browser = layout.column()
        browser.enabled = state.ready
        package_browser.draw(browser, context, state.browser, rows=UMAP_BROWSER_ROWS)
        if state.ready:
            layout.label(text=strings.LABEL_UMAP_ASSETS_INDEXED.format(count=(len(state.paths)), game_label=(source.game_label), source=strings.index_source_label(state.source)), icon="PACKAGE")
        else:
            layout.label(text=strings.LABEL_LOAD_THE_ASSET_LIST_AFTER_CHOOSING_OR_CHANGING_MOUNT_SETTINGS, icon="INFO")
        for text, icon in state.messages:
            layout.label(text=text, icon=icon)
        layout.separator()
        draw_package_map_options(
            layout, self, massive_environment=self._massive_environment,
            show_nanite=source.show_nanite(self, context) if source.show_nanite is not None else True,
        )

    def cancel(self, context):
        package_browser.close_dialog(self)
        self._save_last_import_settings(context)

    def execute(self, context):
        package_browser.close_dialog(self)
        try:
            result = self._map_source.execute(self, context)
        except Exception as exc:
            report(self, {"ERROR"}, strings.MESSAGE_UMAP_IMPORT_FAILED.format(game_label=(self._map_source.game_label), exc=(exc)))
            return {"CANCELLED"}
        if result == {"FINISHED"}:
            self._save_last_import_settings(context)
        return result


def make_package_map_importer(*, class_name, bl_idname, source, module_name,
                              massive_environment=False, offset_faces_default=True,
                              light_probes_default=False, configuration_properties=None,
                              persisted_configuration=()):
    """Build every standard package UMAP operator from the same definition."""
    properties = {
        **map_properties(offset_faces_default=offset_faces_default, light_probes_default=light_probes_default),
        "virtual_path": bpy.props.StringProperty(
            name=strings.LABEL_UMAP_PATH, description=strings.MAP_VIRTUAL_PATH, options={"HIDDEN"}),
        # Existing scripts and saved preferences can still use the old master switch.
        "import_lights": bpy.props.BoolProperty(
            name=strings.LABEL_IMPORT_LIGHTS, default=True, options={"HIDDEN"}, description=strings.MAP_IMPORT_LIGHTS),
    }
    persisted = (*MAP_OPTION_NAMES, "import_lights", *persisted_configuration)
    if massive_environment:
        properties.update(massive_environment_properties())
        persisted += MASSIVE_ENVIRONMENT_OPTION_NAMES
    if configuration_properties is not None:
        properties.update(configuration_properties)
    return type(class_name, (PackageMapOperator, SQEX_LoggedOperator), {
        "__module__": module_name,
        "__annotations__": properties,
        "bl_idname": bl_idname,
        "bl_label": strings.LABEL_UMAP_FROM_PACKAGES.format(game_label=(source.game_label)),
        "bl_description": strings.MAP_DESCRIPTION.format(game_label=source.game_label),
        "bl_options": {"REGISTER", "UNDO"},
        "_persisted_props": persisted,
        "_map_source": source,
        "_massive_environment": massive_environment,
        "mesh_kind": "UMAP",
    })
