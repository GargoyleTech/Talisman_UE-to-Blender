"""MassiveEnvironmentComponent .umap importer for the combined FF7R addon."""

from ...language import strings

import os
import json
import bpy

from ...core.blender import render_settings
from ...core.blender.reporting import SQEX_LoggedOperator, report
from ...core.package_utils import addon_package_name
from ...core.blender.import_cache import scoped_import
from .parser import (
    BinReader,
    build_import_hash_table,
    build_objects_from_component,
    clear_unresolved_texture_hashes,
    get_unresolved_texture_hashes,
)
from .material import build_texture_index, has_image_loader_override, load_hash_table
from .material import texture_limits
from ...ui.textures import TEXTURE_OPTION_NAMES, texture_properties, texture_options, draw_texture_options


TextureIndexCache = dict[tuple[str, str], dict[str, str]]


def _addon_package_name():
    return addon_package_name(__package__)


def _get_addon_preferences(context):
    addon = context.preferences.addons.get(_addon_package_name())
    return addon.preferences if addon else None


def _get_texture_settings(context, fallback_tex_root="", fallback_tex_ext="dds"):
    prefs = _get_addon_preferences(context)
    if prefs:
        return prefs.game_texture_root, prefs.texture_extension, prefs.texture_match_by_filename
    return fallback_tex_root, fallback_tex_ext, False


def _texture_index_cache_key(tex_root: str, tex_ext: str) -> tuple[str, str]:
    return os.path.normcase(os.path.realpath(tex_root)), tex_ext.lstrip(".").lower()


def _get_texture_index(
        tex_root: str,
        tex_ext: str,
        texture_index_cache: TextureIndexCache | None,
) -> dict[str, str]:
    if texture_index_cache is None:
        return build_texture_index(tex_root, tex_ext)

    key = _texture_index_cache_key(tex_root, tex_ext)
    tex_index = texture_index_cache.get(key)
    if tex_index is None:
        tex_index = build_texture_index(tex_root, tex_ext)
        texture_index_cache[key] = tex_index
    return tex_index


@scoped_import
def import_umap_paths(
        context,
        paths,
        *,
        lod_bias=0,
        lod_mode=None,
        lod_quality=1.0,
        lod_level=0,
        import_originals=False,
        create_map_origin=True,
        offset_opposite_faces=False,
        import_sway=True,
        scale_factor=0.01,
        tex_root=None,
        tex_ext=None,
        tex_match_by_filename=None,
        texture_index_cache: TextureIndexCache | None = None,
        import_names_by_path: dict[str, list[str | None]] | None = None,
        world_offset=(0.0, 0.0, 0.0),
        group_filter=None,
        instance_filter=None,
        untextured=False,
        parent_collection=None,
        collection_prefix="",
):
    """Import one or more .umap files from Python.

    Texture settings default to addon preferences. Passing tex_root or tex_ext
    overrides only that value. When tex_match_by_filename is True (or None and
    the preference is enabled) textures are matched by filename only, ignoring
    the full /Game/ path hierarchy.
    """
    if isinstance(paths, (str, bytes, os.PathLike)):
        paths = [paths]

    clear_unresolved_texture_hashes()

    render_settings.ensure_cycles_transparent_bounces(getattr(context, "scene", None))

    pref_tex_root, pref_tex_ext, pref_match_by_filename = _get_texture_settings(context)
    if tex_root is None:
        tex_root = pref_tex_root
    if tex_ext is None:
        tex_ext = pref_tex_ext
    if tex_match_by_filename is None:
        tex_match_by_filename = pref_match_by_filename

    if tex_root:
        print(f"Texture root: {tex_root!r}  ext: {tex_ext!r}  match_by_filename: {tex_match_by_filename}")
    elif has_image_loader_override():
        print("Package texture streaming enabled - DDS images will be packed into the Blend file.")
    else:
        print("No texture root set - materials will have empty image nodes.")

    tex_index = (
        _get_texture_index(tex_root, tex_ext, texture_index_cache)
        if tex_match_by_filename and tex_root
        else None
    )

    # Loose exports may need the legacy hash CSV. Package-backed imports supply
    # CUE4Parse's exact import map and deliberately bypass that lookup table.
    if import_names_by_path is None:
        load_hash_table()

    processed = 0
    skipped = 0
    lod_bias = max(0, int(lod_bias))
    if lod_mode is None:
        lod_mode = "LEVEL" if lod_bias else "QUALITY"
    lod_quality = max(0.0, min(1.0, float(lod_quality)))
    lod_level = min(0, int(lod_level))

    for path in paths:
        umap_path = os.fspath(path)
        file_name = os.path.basename(umap_path)
        base_name = os.path.splitext(file_name)[0]
        ubulk_path = os.path.splitext(umap_path)[0] + ".ubulk"

        if not os.path.isfile(umap_path):
            print(f"Skipping {file_name}: file not found")
            skipped += 1
            continue

        umap_len = os.path.getsize(umap_path)
        ubulk_len = os.path.getsize(ubulk_path) if os.path.isfile(ubulk_path) else 0
        # Read straight into the parser's combined buffer, avoiding two retained
        # input byte strings plus a full concatenation of large MEC payloads.
        combined = bytearray(umap_len + ubulk_len)
        with open(umap_path, 'rb') as source:
            if source.readinto(memoryview(combined)[:umap_len]) != umap_len:
                raise OSError(f"Incomplete UMAP read: {umap_path}")
        if ubulk_len:
            with open(ubulk_path, 'rb') as source:
                if source.readinto(memoryview(combined)[umap_len:]) != ubulk_len:
                    raise OSError(f"Incomplete bulk read: {ubulk_path}")
        umap_data = memoryview(combined)[:umap_len]
        reader     = BinReader(combined)

        try:
            for _ in range(6):
                reader.read_int32()
            name_table_offset = reader.read_int32()
            reader.read_int32()
            reader.read_int32()
            name_table_size_bytes = reader.read_int32()
            export_table_offset = reader.read_int32()
            import_table_end = reader.read_int32()
            export_list_offset = reader.read_int32()
            header_size = reader.read_int32()
            bulk_data_size = reader.read_int32()
            asset_data_offset = header_size + bulk_data_size

            if export_table_offset < 0 or import_table_end < export_table_offset or import_table_end > len(umap_data):
                raise ValueError(
                    strings.MESSAGE_INVALID_IMPORT_TABLE_RANGE_START_END_UMAP_SIZE.format(export_table_offset=(export_table_offset), import_table_end=(import_table_end), count=(len(umap_data)))
                )

            import_hashes = build_import_hash_table(umap_data, export_table_offset, import_table_end)

            name_count = name_table_size_bytes // 8 - 1
            reader.seek(name_table_offset)
            name_table = [reader.read_ue4_string() for _ in range(name_count)]

            reader.seek(export_list_offset)
            reader.read_int32()
            export_count = reader.read_int32()

            export_indices = []
            i = 0
            while i < export_count:
                idx = reader.read_int32()
                typ = reader.read_int32()
                if idx >= export_count:
                    reader.read_int32()
                    reader.read_int32()
                    export_count += 1
                elif typ == 1:
                    export_indices.append(idx)
                i += 1

            max_idx = max(export_indices) if export_indices else 0
            export_offsets = [0] * (max_idx + 1)
            export_sizes = [0] * (max_idx + 1)
            export_type_idx = [0] * (max_idx + 1)
            cur_off = asset_data_offset

            for exp_idx in export_indices:
                reader.seek(import_table_end + 72 * exp_idx)
                export_offsets[exp_idx] = cur_off
                reader.read_int64()
                size = reader.read_int64()
                export_sizes[exp_idx] = size
                cur_off += size
                type_idx = reader.read_int32()
                for _ in range(3):
                    reader.read_int32()
                for _ in range(4):
                    reader.read_uint64()
                reader.read_int32()
                reader.read_int32()
                export_type_idx[exp_idx] = type_idx

            found = False
            for exp_idx in range(max_idx + 1):
                if exp_idx not in export_indices:
                    continue
                if export_type_idx[exp_idx] >= len(name_table):
                    continue
                if name_table[export_type_idx[exp_idx]].lower() != "massiveenvironmentcomponent0":
                    continue

                normalized_path = os.path.normcase(os.path.realpath(umap_path))
                import_names = (
                    import_names_by_path.get(normalized_path)
                    if import_names_by_path is not None
                    else None
                )
                meta_path = os.path.splitext(umap_path)[0] + ".metadata.json"
                if import_names is not None:
                    print(f"CUE4Parse metadata: {len(import_names)} import names")
                elif os.path.isfile(meta_path):
                    try:
                        with open(meta_path, encoding="utf-8") as meta_file:
                            meta = json.load(meta_file)

                        def parse_entry(entry):
                            if entry is None:
                                return None
                            path = entry.get("ObjectPath", "")
                            return (path[:-2] if path.endswith(".0") else path) or entry.get("ObjectName") or None

                        import_names = [parse_entry(entry) for entry in meta.get("ImportMap", [])]
                        print(f"Metadata: {len(import_names)} import names")
                    except Exception as ex:
                        print(f"Warning: metadata load failed: {ex}")

                collection_base_name = f"{collection_prefix}{base_name}"
                build_objects_from_component(
                    context, collection_base_name, combined, umap_len,
                    export_offsets[exp_idx], reader, name_table, import_hashes,
                    scale_factor=scale_factor,
                    create_originals=import_originals,
                    create_map_origin=create_map_origin,
                    lod_bias=lod_bias,
                    lod_mode=lod_mode,
                    lod_quality=lod_quality,
                    lod_level=lod_level,
                    import_names=import_names,
                    tex_root=tex_root,
                    tex_ext=tex_ext,
                    tex_index=tex_index,
                    offset_opposite_faces=offset_opposite_faces,
                    import_sway=import_sway,
                    world_offset=world_offset,
                    group_filter=group_filter,
                    instance_filter=instance_filter,
                    untextured=untextured,
                    parent_collection=parent_collection,
                )
                found = True
                break

            if found:
                processed += 1
            else:
                print(f"No MassiveEnvironmentComponent0 found in {file_name}, skipping.")
                skipped += 1

        except Exception as e:
            print(f"Error processing {file_name}: {e}")
            import traceback; traceback.print_exc()
            skipped += 1

    unresolved_count = len(get_unresolved_texture_hashes())
    if unresolved_count:
        print(f"Unknown texture hashes: {unresolved_count}")

    return processed, skipped, unresolved_count


# ============================================================
#  Import operator
# ============================================================

class FF7R_REBIRTH_OT_import_mec_umap(SQEX_LoggedOperator):
    bl_idname = "import_scene.ff7r_rebirth_mec_umap"
    bl_label = strings.LABEL_FF7R_MASSIVE_ENVIRONMENT_UMAP_UMAP
    bl_description = (
        strings.LOOSE_MAP_DESCRIPTION
    )
    bl_options = {'REGISTER', 'UNDO'}

    directory:   bpy.props.StringProperty(subtype='DIR_PATH', options={'SKIP_SAVE'})
    files:       bpy.props.CollectionProperty(name=strings.LABEL_FILE_LIST, type=bpy.types.OperatorFileListElement, options={'SKIP_SAVE'})
    filter_glob: bpy.props.StringProperty(default="*.umap", options={'HIDDEN'})

    # Fallback texture settings - used when addon prefs are inaccessible (Blender 4.5 bug)
    fallback_tex_root: bpy.props.StringProperty(
        name=strings.LABEL_TEXTURE_ROOT,
        description=(
            strings.LOOSE_MAP_FALLBACK_TEX_ROOT
        ),
        default="",
        subtype='DIR_PATH',
    )
    fallback_tex_ext: bpy.props.StringProperty(
        name=strings.LABEL_TEXTURE_EXTENSION,
        description=strings.LOOSE_MAP_FALLBACK_TEX_EXT,
        default="dds",
    )

    import_originals: bpy.props.BoolProperty(
        name=strings.LABEL_IMPORT_ORIGINALS_AT_ORIGIN,
        description=strings.LOOSE_MAP_IMPORT_ORIGINALS,
        default=False,
    )

    create_map_origin: bpy.props.BoolProperty(
        name=strings.LABEL_CREATE_MAP_ORIGIN,
        description=(
            strings.LOOSE_MAP_CREATE_MAP_ORIGIN
        ),
        default=True,
    )

    offset_opposite_faces: bpy.props.BoolProperty(
        name=strings.LABEL_OFFSET_OPPOSITE_OVERLAPPING_FACES,
        description=(
            strings.LOOSE_MAP_OFFSET_OPPOSITE_FACES
        ),
        default=True,
    )

    import_sway: bpy.props.BoolProperty(
        name=strings.LABEL_IMPORT_WIND_SWAY_AS_SHAPE_KEYS,
        description=(
            strings.LOOSE_MAP_IMPORT_SWAY
        ),
        default=True,
    )

    lod_mode: bpy.props.EnumProperty(
        name=strings.LABEL_LOD_LEVEL,
        description=strings.LOOSE_MAP_LOD_MODE,
        items=(
            ("QUALITY", strings.LABEL_QUALITY, strings.LOOSE_MAP_LOD_MODE_QUALITY),
            ("LEVEL", strings.LABEL_LEVEL, strings.LOOSE_MAP_LOD_MODE_LEVEL),
            ("ALL", strings.LABEL_ALL_LODS, strings.LOOSE_MAP_LOD_MODE_ALL),
        ),
        default="QUALITY",
    )

    lod_quality: bpy.props.FloatProperty(
        name=strings.LABEL_QUALITY,
        description=strings.LOOSE_MAP_LOD_QUALITY,
        default=1.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
    )

    lod_level: bpy.props.IntProperty(
        name=strings.LABEL_LEVEL,
        description=strings.LOOSE_MAP_LOD_LEVEL,
        default=0,
        min=-13,
        max=0,
        soft_min=-13,
        soft_max=0,
    )

    scale_factor: bpy.props.FloatProperty(
        name=strings.LABEL_SCALE,
        description=strings.LOOSE_MAP_SCALE_FACTOR,
        default=0.01,
        min=0.0001, max=100.0,
        soft_min=0.001, soft_max=10.0,
    )

    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'SKIP_SAVE', 'HIDDEN'})

    _persisted_props = (
        *TEXTURE_OPTION_NAMES,
        "import_originals",
        "create_map_origin",
        "offset_opposite_faces",
        "import_sway",
        "lod_mode",
        "lod_quality",
        "lod_level",
        "scale_factor",
    )

    def invoke(self, context, event):
        prefs = _get_addon_preferences(context)
        if prefs:
            self.offset_opposite_faces = getattr(prefs, "offset_mec_opposite_faces", False)
        self._load_last_import_settings(context)
        if self.files:              # called from drag-and-drop (files already resolved)
            return context.window_manager.invoke_props_dialog(self)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "import_originals")
        layout.prop(self, "create_map_origin")
        layout.prop(self, "offset_opposite_faces")
        layout.prop(self, "import_sway")
        layout.label(text=strings.LABEL_LOD_LEVEL_844116FD)
        layout.prop(self, "lod_mode", expand=True)
        if self.lod_mode == "QUALITY":
            layout.prop(self, "lod_quality", slider=True)
        elif self.lod_mode == "LEVEL":
            layout.prop(self, "lod_level", slider=True)
        else:
            row = layout.row()
            row.enabled = False
            row.prop(self, "lod_quality", text="", slider=True)
        layout.separator(factor=0.7)
        layout.prop(self, "scale_factor")
        draw_texture_options(layout, self)

        prefs = _get_addon_preferences(context)
        if prefs:
            box = layout.box()
            box.label(text=strings.LABEL_TEXTURE_LOOKUP, icon='TEXTURE')
            box.prop(prefs, "game_texture_root")
            row = box.row()
            row.label(text=strings.LABEL_EXTENSION)
            row.prop(prefs, "texture_extension", text="")
        else:
            box = layout.box()
            box.label(text=strings.LABEL_TEXTURE_LOOKUP_PREFERENCES_UNAVAILABLE, icon='INFO')
            box.prop(self, "fallback_tex_root")
            row = box.row()
            row.label(text=strings.LABEL_EXTENSION)
            row.prop(self, "fallback_tex_ext", text="")

    def execute(self, context):
        paths = [os.path.join(self.directory, file_elem.name) for file_elem in self.files]
        if not paths and self.filepath:
            paths = [self.filepath]

        prefs_available = _get_addon_preferences(context) is not None

        with texture_limits(self.max_texture_resolution, self.texture_mip_offset):
            processed, skipped, unresolved_count = import_umap_paths(
                context,
                paths,
                lod_mode=self.lod_mode,
                lod_quality=self.lod_quality,
                lod_level=self.lod_level,
                import_originals=self.import_originals,
                create_map_origin=self.create_map_origin,
                offset_opposite_faces=self.offset_opposite_faces,
                import_sway=self.import_sway,
                scale_factor=self.scale_factor,
                tex_root=None if prefs_available else self.fallback_tex_root,
                tex_ext=None if prefs_available else self.fallback_tex_ext,
            )

        if processed == 0:
            report(self, {'WARNING'}, strings.MESSAGE_NO_VALID_MASSIVEENVIRONMENTCOMPONENT0_FOUND_IN_SELECTED_FILES)
        else:
            msg = f"Imported {processed} file(s)"
            if skipped:
                msg += f" ({skipped} skipped)"
            report(self, {'INFO'}, msg)

        if unresolved_count:
            report(self,
                {'WARNING'},
                strings.MESSAGE_UNKNOWN_TEXTURE_HASH_ES_SEE_CONSOLE_FOR_DETAILS.format(unresolved_count=(unresolved_count)),
            )

        self._save_last_import_settings(context)
        return {'FINISHED'}

FF7R_REBIRTH_OT_import_mec_umap.__annotations__.update(texture_properties())


if hasattr(bpy.types, "FileHandler"):
    class FF7R_REBIRTH_FH_import_mec_umap(bpy.types.FileHandler):
        bl_idname = "FF7R_REBIRTH_FH_import_mec_umap"
        bl_label = strings.LABEL_FF7R_MASSIVE_ENVIRONMENT_UMAP
        bl_import_operator = FF7R_REBIRTH_OT_import_mec_umap.bl_idname
        bl_file_extensions = ".umap"

        @classmethod
        def poll_drop(cls, context):
            return context.area and context.area.type == 'VIEW_3D'
else:
    FF7R_REBIRTH_FH_import_mec_umap = None
