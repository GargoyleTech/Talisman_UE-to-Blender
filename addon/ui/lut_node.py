"""Package-backed volume LUTs and Rebirth compositor stages."""

import uuid
from pathlib import Path

import bpy
import numpy as np

from . import texture_browser as browser
from ..core.blender import rebirth_compositor as comp
from ..language import strings


def image_changed(node, _context):
    if node.node_tree and (image_node := node.node_tree.nodes.get("Unreal LUT Atlas")):
        image_node.image = node.image


def load_volume_image(current, entry, info):
    if info.get("status") != "ready":
        raise RuntimeError(strings.localize_bridge_message(info.get("reason")) or strings.MESSAGE_NO_READABLE_VOLUME_PIXELS)
    if (info.get("width"), info.get("height"), info.get("depth"), info.get("pixelFormat")) != (32, 32, 32, "PF_FloatRGBA"):
        raise ValueError(strings.MESSAGE_EXPECTED_A_32_PF_FLOATRGBA_VOLUME)
    identity = (current.signature, entry["objectPath"].casefold())
    for image in bpy.data.images:
        if (image.get("ue_lut_source"), image.get("ue_virtual_path", "").casefold()) == identity:
            return image
    raw = Path(info["output"]).read_bytes()
    if len(raw) != 32*32*32*8:
        raise ValueError(strings.MESSAGE_THE_VOLUME_PAYLOAD_HAS_AN_UNEXPECTED_SIZE)
    volume = np.frombuffer(raw, dtype="<f2").astype(np.float32).reshape(32, 32, 32, 4)
    if not np.isfinite(volume[..., :3]).all():
        raise ValueError(strings.MESSAGE_THE_VOLUME_CONTAINS_NON_FINITE_RGB_VALUES)
    atlas = np.ones((32, 1024, 4), dtype=np.float32)
    for z in range(32):
        atlas[:, z*32:(z+1)*32, :3] = volume[z, ..., :3]
    image = bpy.data.images.new(entry["name"], 1024, 32, alpha=True, float_buffer=True)
    image.colorspace_settings.name, image.alpha_mode = "Non-Color", "CHANNEL_PACKED"
    image.use_half_precision = False
    image.pixels.foreach_set(np.ascontiguousarray(atlas[::-1]).ravel())
    image.update()
    image.pack()
    image["ue_lut_source"], image["ue_virtual_path"] = identity
    image["ue_package_path"] = entry["path"]
    image["ue_texture_type"], image["ue_pixel_format"] = "VolumeTexture", info["pixelFormat"]
    return image


class SQEX_CompositorNodeUnrealLUT(bpy.types.CompositorNodeCustomGroup):
    bl_idname = browser.LUT_NODE_TYPE
    bl_label = "Unreal Engine Volume LUT"
    bl_description = strings.MESSAGE_BROWSE_AND_SAMPLE_A_32_CUBED_UNREAL_ENGINE_VOLUME_LUT
    bl_icon = "IMAGE_DATA"
    bl_width_default = 360
    bl_width_min = 240
    bl_width_max = 1000

    browser_id: bpy.props.StringProperty(options={"HIDDEN"})
    game_key: bpy.props.StringProperty(default=browser.NONE, options={"HIDDEN"})
    game: bpy.props.EnumProperty(name=strings.LABEL_GAME, description=strings.TEXTURE_BROWSER_GAME,
                                 items=browser.game_items, get=browser.game_get, set=browser.game_set,
                                 update=browser.game_changed)
    browser_open: bpy.props.BoolProperty(name=strings.LABEL_BROWSE_LUTS, default=True)
    browser_entries: bpy.props.CollectionProperty(type=browser.SQEX_PG_texture_browser_entry, options={"SKIP_SAVE"})
    active_index: bpy.props.IntProperty(default=-1, min=-1, update=browser.highlight_changed, options={"SKIP_SAVE"})
    directory: bpy.props.StringProperty(options={"SKIP_SAVE"})
    search: bpy.props.StringProperty(name=strings.LABEL_SEARCH, options={"TEXTEDIT_UPDATE", "SKIP_SAVE"}, update=browser.search_changed)
    browser_page: bpy.props.IntProperty(default=0, min=0, options={"SKIP_SAVE"})
    browser_message: bpy.props.StringProperty(options={"SKIP_SAVE"})
    show_preview: bpy.props.BoolProperty(name=strings.LABEL_PREVIEW, default=False, update=browser.highlight_changed)
    image: bpy.props.PointerProperty(type=bpy.types.Image, update=image_changed)

    @classmethod
    def poll(cls, node_tree):
        return bpy.app.version >= (5, 0, 0) and node_tree.bl_idname == "CompositorNodeTree"

    def init(self, _context):
        self.browser_id = uuid.uuid4().hex
        prefs = browser.preferences()
        last = prefs.texture_browser_last_game if prefs else browser.NONE
        self.game_key = last if any(key == last for key, _label in browser.game_choices()) else browser.NONE
        tree = comp.NativeEmitter(comp.stages(comp.CONFIG)[2]).tree
        tree.name = "Unreal Engine Volume LUT"
        self.node_tree = tree
        group_in = next(n for n in tree.nodes if n.type == "GROUP_INPUT")
        image = tree.nodes.new("CompositorNodeImage")
        image.name, image.label = "Unreal LUT Atlas", "Packed raw 32³ volume"
        image.location = (-350, -200)
        for link in list(group_in.outputs["LUT atlas"].links):
            tree.links.new(image.outputs["Image"], link.to_socket)
        tree.interface.remove(next(s for s in tree.interface.items_tree if s.in_out == "INPUT" and s.name == "LUT atlas"))
        next(s for s in tree.interface.items_tree if s.in_out == "INPUT" and s.name == "PQ").name = "Coordinates"
        next(s for s in tree.interface.items_tree if s.in_out == "OUTPUT" and s.name == "BT2020 PQ").name = "Color"
        tree.interface.new_socket(name="Atlas", in_out="OUTPUT", socket_type="NodeSocketColor")
        group_out = next(n for n in tree.nodes if n.type == "GROUP_OUTPUT")
        tree.links.new(image.outputs["Image"], group_out.inputs["Atlas"])

    def copy(self, node):
        self.browser_id = uuid.uuid4().hex
        if node.node_tree:
            self.node_tree = node.node_tree.copy()
        self.browser_entries.clear()
        self.active_index = -1

    def free(self):
        current = browser._STATES.pop(self.browser_id, None)
        if current:
            current.close()
        tree = self.node_tree
        if tree and tree.users <= 1:
            bpy.data.node_groups.remove(tree)

    def draw_buttons(self, context, layout):
        current = browser._STATES.get(self.browser_id)
        row = layout.row()
        row.enabled = not current or current.batch is None
        browser.draw_game_selector(row, context, self)
        if self.browser_message:
            layout.label(text=self.browser_message, icon="INFO")
        if self.game_key != browser.NONE:
            row = layout.row(align=True)
            row.prop(self, "browser_open", text=strings.LABEL_BROWSE_LUTS, emboss=False,
                     icon="TRIA_DOWN" if self.browser_open else "TRIA_RIGHT")
            browser._button(row, "node.sqex_texture_popup", self, text="", icon="FULLSCREEN_ENTER")
            if self.browser_open:
                browser.draw_browser(layout, context, self)
        if self.image:
            layout.template_ID(self, "image")
            if tuple(self.image.size) != (1024, 32) or self.image.colorspace_settings.name != "Non-Color":
                layout.label(text=strings.LABEL_USE_A_RAW_1024_32_NON_COLOR_LUT_ATLAS, icon="ERROR")


class SQEX_OT_add_rebirth_compositor_stage(bpy.types.Operator):
    bl_idname = "node.sqex_add_rebirth_compositor_stage"
    bl_label = strings.LABEL_ADD_REBIRTH_COMPOSITOR_GROUP
    bl_options = {"REGISTER", "UNDO"}
    stage: bpy.props.IntProperty(min=0, max=4)

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return bool(bpy.app.version >= (5, 0, 0) and space and space.type == "NODE_EDITOR"
                    and space.tree_type == "CompositorNodeTree" and space.edit_tree)

    def execute(self, context):
        definition = comp.stages(comp.CONFIG)[self.stage]
        tree = comp.NativeEmitter(definition).tree
        node = context.space_data.edit_tree.nodes.new("CompositorNodeGroup")
        node.node_tree, node.label = tree, definition.name
        node.location = context.space_data.cursor_location
        return {"FINISHED"}


class SQEX_MT_unreal_compositor(bpy.types.Menu):
    bl_idname = "SQEX_MT_unreal_compositor"
    bl_label = strings.LABEL_UNREAL_ENGINE

    def draw(self, context):
        layout = self.layout
        op = layout.operator("node.add_node", text=strings.LABEL_VOLUME_LUT, icon="IMAGE_DATA")
        op.type, op.use_transform = browser.LUT_NODE_TYPE, True
        layout.separator()
        for index, title in enumerate((strings.LABEL_REBIRTH_INPUT_EXPOSURE, strings.LABEL_REBIRTH_VIGNETTE_AND_PQ, strings.LABEL_REBIRTH_FIRST_LUT_SAMPLING,
                                       strings.LABEL_REBIRTH_BRIGHTNESS_AND_OUTPUT_LUT, strings.LABEL_REBIRTH_BLENDER_OUTPUT)):
            op = layout.operator(SQEX_OT_add_rebirth_compositor_stage.bl_idname, text=title)
            op.stage = index


def draw_menu(self, context):
    if bpy.app.version >= (5, 0, 0):
        self.layout.menu(SQEX_MT_unreal_compositor.bl_idname, icon="NODETREE")


_MENU = None


def register():
    global _MENU
    _MENU = getattr(bpy.types, "NODE_MT_compositor_node_add_all", None)
    if _MENU:
        _MENU.append(draw_menu)


def unregister():
    global _MENU
    if _MENU:
        _MENU.remove(draw_menu)
        _MENU = None


CLASSES = (SQEX_CompositorNodeUnrealLUT, SQEX_OT_add_rebirth_compositor_stage, SQEX_MT_unreal_compositor)
