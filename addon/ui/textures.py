"""Shared texture memory controls for map importers."""

from ..language import strings

import bpy


TEXTURE_OPTION_NAMES = ("max_texture_resolution", "texture_mip_offset")
TEXTURE_RESOLUTION_ITEMS = (
    ("0", strings.LABEL_TEXT_0_UNLIMITED, strings.MESSAGE_KEEP_THE_ORIGINAL_TEXTURE_RESOLUTION, 0),
    *((str(1 << exponent), str(1 << exponent), strings.MESSAGE_MAXIMUM_TEXTURE_WIDTH_OR_HEIGHT, exponent + 1)
      for exponent in range(16)),
)


def _snap_texture_resolution(operator, _context):
    value = operator.max_texture_resolution
    snapped = 1 << (value.bit_length() - 1) if value > 0 else 0
    if value != snapped:
        operator.max_texture_resolution = snapped


def _resolution_choice_get(operator):
    return operator.max_texture_resolution.bit_length()


def _resolution_choice_set(operator, value):
    operator.max_texture_resolution = 1 << (value - 1) if value else 0


def texture_properties():
    return {
        "max_texture_resolution": bpy.props.IntProperty(
            name=strings.LABEL_MAX_TEXTURE_RESOLUTION, default=0, min=0, max=32768, soft_max=8192,
            description=(strings.SHARED_MAX_TEXTURE_RESOLUTION),
            update=_snap_texture_resolution, options={"HIDDEN"},
        ),
        # Keep the integer API and saved importer settings compatible. Only the
        # UI uses an enum, so its arrows/dropdown select discrete powers of two.
        "max_texture_resolution_choice": bpy.props.EnumProperty(
            name=strings.LABEL_MAX_TEXTURE_RESOLUTION, items=TEXTURE_RESOLUTION_ITEMS,
            get=_resolution_choice_get, set=_resolution_choice_set,
            description=strings.SHARED_MAX_TEXTURE_RESOLUTION,
            options={"SKIP_SAVE"},
        ),
        "texture_mip_offset": bpy.props.IntProperty(
            name=strings.LABEL_TEXTURE_MIP_OFFSET, default=0, min=-16, max=0,
            description=(strings.SHARED_TEXTURE_MIP_OFFSET),
        ),
    }


def texture_options(operator):
    return {name: getattr(operator, name) for name in TEXTURE_OPTION_NAMES}


def draw_texture_options(layout, operator, *, include_import=False):
    box = layout.box()
    if include_import:
        header = box.row(align=True)
        header.alignment = "LEFT"
        header.prop(operator, "show_textures", text=strings.LABEL_TEXTURES,
                    icon="TRIA_DOWN" if operator.show_textures else "TRIA_RIGHT", emboss=False)
        if operator.show_textures:
            box.prop(operator, "import_textures")
            row = box.row(align=True)
            row.enabled = operator.import_textures
            resolution = row.column(align=True)
            split = resolution.split(factor=0.72, align=True)
            split.label(text=strings.LABEL_MAX_TEXTURE_RESOLUTION)
            split.prop(operator, "max_texture_resolution_choice", text="")
            row.prop(operator, "texture_mip_offset")
    else:
        box.label(text=strings.LABEL_TEXTURE_MEMORY, icon="TEXTURE")
        for name in TEXTURE_OPTION_NAMES:
            box.prop(operator, "max_texture_resolution_choice" if name == "max_texture_resolution" else name)
