"""One row layout for every package UMAP importer."""

from ..language import strings

from .textures import draw_texture_options


def _cell(row, operator, name, *, enabled=True, text=None):
    cell = row.column(align=True)
    cell.enabled = enabled
    cell.prop(operator, name, **({"text": text} if text is not None else {}))


def draw_package_map_options(layout, operator, *, massive_environment=False, show_nanite=True):
    """Keep the same order and dependencies in title and generic dialogs."""
    row = layout.row(align=True)
    _cell(row, operator, "recursive_import")
    _cell(row, operator, "scale_factor")
    row = layout.row(align=True)
    _cell(row, operator, "defer_streaming_maps", enabled=operator.recursive_import)
    _cell(row, operator, "import_height_fog")

    row = layout.row(align=True)
    for name in ("import_models", "import_cameras", "import_helpers", "include_hidden_objects"):
        _cell(row, operator, name)
    if hasattr(operator, "import_niagara"):
        layout.prop(operator, "import_niagara")

    box = layout.box()
    header = box.row(align=True)
    header.alignment = "LEFT"
    header.prop(operator, "show_component_types", text=strings.LABEL_MAP_MODEL_TYPES,
             icon="TRIA_DOWN" if operator.show_component_types else "TRIA_RIGHT", emboss=False)
    if operator.show_component_types:
        components = box.column(align=True)
        components.enabled = operator.import_models
        grid = components.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
        for name in ("import_static_meshes", "import_skeletal_meshes", "import_foliage"):
            _cell(grid, operator, name)
        _cell(grid, operator, "import_collision", enabled=massive_environment)
        for name in ("import_splines", "import_decals", "offset_opposite_faces"):
            _cell(grid, operator, name)
        grid.label(text="")
        components.separator(type="LINE")
        row = components.row(align=True)
        _cell(row, operator, "import_landscapes")
        _cell(row, operator, "landscape_layer_preview", enabled=operator.import_landscapes)
        row = components.row(align=True)
        _cell(row, operator, "landscape_lod", enabled=operator.import_landscapes)
        _cell(row, operator, "max_landscape_vertices", enabled=operator.import_landscapes)

    draw_texture_options(layout, operator, include_import=True)
    if show_nanite and hasattr(operator, "nanite_mode"):
        from .nanite import draw_nanite_options
        draw_nanite_options(layout, operator, enabled=operator.import_models)

    box = layout.box()
    header = box.row(align=True)
    header.alignment = "LEFT"
    header.prop(operator, "show_lights", text=strings.LABEL_MAP_LIGHTS,
             icon="TRIA_DOWN" if operator.show_lights else "TRIA_RIGHT", emboss=False)
    if operator.show_lights:
        local_lights_enabled = operator.import_point_lights or operator.import_spot_lights or operator.import_rect_lights
        lights_enabled = local_lights_enabled or operator.import_directional_lights or operator.import_skylights
        row = box.row(align=True)
        for name in ("import_point_lights", "import_spot_lights", "import_rect_lights", "import_directional_lights"):
            _cell(row, operator, name)
        row = box.row(align=True)
        _cell(row, operator, "import_skylights")
        _cell(row, operator, "import_light_probes")
        _cell(row, operator, "bake_light_parameters", enabled=lights_enabled)
        _cell(row, operator, "always_cast_shadows", enabled=lights_enabled)
        row = box.row(align=True)
        _cell(row, operator, "exposure", enabled=lights_enabled)
        _cell(row, operator, "attenuation_radius_mult", enabled=local_lights_enabled)

    if massive_environment:
        box = layout.box()
        box.label(text=strings.LABEL_MASSIVE_ENVIRONMENT)
        options = box.column(align=True)
        options.enabled = operator.import_models
        row = options.row(align=True)
        _cell(row, operator, "import_originals")
        _cell(row, operator, "import_sway", text=strings.LABEL_WIND_SWAY_AS_SHAPE_KEYS)
        options.prop(operator, "lod_mode", expand=True)
        if operator.lod_mode == "QUALITY":
            options.prop(operator, "lod_quality", slider=True)
        elif operator.lod_mode == "LEVEL":
            options.prop(operator, "lod_level", slider=True)
