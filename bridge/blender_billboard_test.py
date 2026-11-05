"""Real billboard geometry, alpha rendering, attachment and camera evaluation."""
from pathlib import Path
import math
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import addon
addon.register()
from addon.formats.ue_map import billboards, map_import


class Textures:
    def __init__(self):
        self.calls = []
        self.image = bpy.data.images.new("BillboardAtlas", width=8, height=4, alpha=True)
        self.image["ue_texture_source_width"] = 128
        self.image["ue_texture_source_height"] = 64
        self.image.pixels = [1, 0, 0, 0] * 16 + [0, 1, 0, 1] * 16

    def __call__(self, path):
        self.calls.append(path)
        return None if "Missing" in path else self.image


def entry(kind, name, **props):
    result = {"Type": kind, "Name": name, "Properties": props}
    if name in {"Atlas", "Parent"}:
        result["Outer"] = ref("/Game/Fixture.Map:PersistentLevel." + name + "Owner")
    return result


def ref(path):
    if path in {"Atlas", "Parent"}:
        path = "/Game/Fixture.Map:PersistentLevel." + path + "Owner." + path
    return {"ObjectPath": path, "ObjectName": f"Object'{path}'"}


session = Textures()
path = "/Game/Sprite.Sprite"
parent = ref("Parent")
entries = [
    entry("BillboardComponent", "Atlas", Sprite=ref(path), U=32, V=16, UL=64, VL=32,
          RelativeScale3D={"X": -2, "Y": 3, "Z": 4}, bHiddenInGame=False,
          AttachParent=parent, RelativeLocation={"X": 100}, bIsScreenSizeScaled=True),
    entry("BillboardComponent", "Full", Sprite=ref(path), UL=0, VL=0),
    entry("BillboardComponent", "InheritedScale", Sprite=ref(path), bAbsoluteScale=False,
          RelativeScale3D={"X": 2, "Y": 2, "Z": 2}, AttachParent=parent, bHiddenInGame=False),
    entry("BillboardComponent", "Hidden", Sprite=ref(path), bVisible=False),
    entry("BillboardComponent", "Missing", Sprite=ref("/Game/Missing.Missing")),
    entry("BillboardComponent", "NoSprite"),
    entry("SceneComponent", "Parent", RelativeLocation={"Y": 200},
          RelativeRotation={"Yaw": 25}, RelativeScale3D={"X": 2, "Y": 3, "Z": 5}),
    entry("SceneComponent", "AttachedChild", AttachParent=ref("Atlas"), RelativeLocation={"Z": 100}),
]
scene = bpy.context.scene
original_camera = scene.camera
initialized = []
count, missing = map_import.import_map_entries(entries, "Billboards.umap", .01, 1,
    game_features=False, import_lights=False, import_reflection_probes=False,
    light_texture_loader=session, component_initializer=lambda obj, _: initialized.append(obj))
assert count == len(entries) and not missing, (count, missing)
root = bpy.data.objects["AtlasOwner.Atlas"]
sprite = root["ue_billboard_sprite"]
assert sprite["ue_billboard_component"] == root
assert sprite in initialized and root in initialized
assert root.parent == bpy.data.objects["ParentOwner"]
assert bpy.data.objects["AttachedChild"].parent == root
assert sprite.parent is None  # constraints prevent inherited scale/shear
assert scene.camera == original_camera
assert not sprite.hide_render and not sprite.hide_viewport
assert bpy.data.objects["Full"]["ue_billboard_sprite"].hide_render
assert bpy.data.objects["Hidden"]["ue_billboard_sprite"].hide_viewport
assert root["ue_billboard_screen_size_scaled"]
assert any("texture unavailable" in obj.name for obj in bpy.data.objects if obj.get("ue_billboard"))
assert len([obj for obj in bpy.data.objects if obj.get("ue_billboard_visual")]) == 4
mesh = sprite.data
assert math.isclose(max(v.co.x for v in mesh.vertices), .16, abs_tol=1e-6)
assert math.isclose(max(v.co.y for v in mesh.vertices), .08, abs_tol=1e-6)
assert [tuple(round(x, 5) for x in point.uv) for point in mesh.uv_layers.active.data] == [
    (.25, .25), (.75, .25), (.75, .75), (.25, .75)]
full = bpy.data.objects["Full"]["ue_billboard_sprite"]
assert math.isclose(max(v.co.x for v in full.data.vertices), .32, abs_tol=1e-6)
assert full.data.materials[0] == mesh.materials[0]
camera_constraint = sprite.constraints["Billboard — assign camera"]
assert camera_constraint.type == "COPY_ROTATION" and camera_constraint.target is None
assert camera_constraint.owner_space == camera_constraint.target_space == "WORLD"
bpy.context.view_layer.update()
assert full.matrix_world.to_quaternion().rotation_difference(bpy.data.objects["Full"].matrix_world.to_quaternion()).angle < 1e-5
assert not sprite["ue_receives_decals"]

camera = bpy.data.objects.new("BillboardTestCamera", bpy.data.cameras.new("BillboardTestCamera"))
scene.collection.objects.link(camera)
camera.location = (9, -8, 7)
camera.rotation_euler = (.8, -.4, .7)
camera_constraint.target = camera
bpy.context.view_layer.update()
depsgraph = bpy.context.evaluated_depsgraph_get()
evaluated = sprite.evaluated_get(depsgraph).matrix_world
assert (evaluated.translation - root.matrix_world.translation).length < 1e-5
assert all(abs(evaluated.to_scale()[i] - 4) < 1e-5 for i in range(3)), evaluated
assert evaluated.to_quaternion().rotation_difference(camera.matrix_world.to_quaternion()).angle < 1e-5
inherited = bpy.data.objects["InheritedScale"]["ue_billboard_sprite"]
assert all(abs(inherited.evaluated_get(depsgraph).matrix_world.to_scale()[i] - 10) < 1e-5 for i in range(3))
child_matrix = bpy.data.objects["AttachedChild"].matrix_world.copy()
for camera_type in ("PERSP", "ORTHO"):
    camera.data.type = camera_type
    camera.rotation_euler.z += .4
    bpy.context.view_layer.update()
    evaluated = sprite.evaluated_get(depsgraph).matrix_world
    assert evaluated.to_quaternion().rotation_difference(camera.matrix_world.to_quaternion()).angle < 1e-5
    assert all((a - b).length < 1e-6 for a, b in zip(child_matrix, bpy.data.objects["AttachedChild"].matrix_world))
root.scale = (0, 0, 0)
bpy.context.view_layer.update()
assert sprite.evaluated_get(depsgraph).matrix_world.to_scale().length < 1e-6

# Disabled texture imports and loader errors leave only an editable helper.
collection = bpy.data.collections.new("BillboardFallbacks")
scene.collection.children.link(collection)
helper, visual = billboards.create_billboard("DisabledTextures", {"Sprite": ref(path)}, collection)
assert visual is None and helper.type == "EMPTY"
def failed_loader(_):
    raise ValueError("fixture missing image")
helper, visual = billboards.create_billboard("FailedTexture", {"Sprite": ref(path)}, collection, texture_loader=failed_loader)
assert visual is None and "fixture missing image" in helper["ue_billboard_status"]
# Native bridge dimensions take precedence over a selected decoded mip's size.
native_root, native_sprite = billboards.create_billboard("NativeDimensions",
    {"Sprite": ref(path), "SpriteWidth": 256, "SpriteHeight": 128}, collection, texture_loader=session)
assert math.isclose(max(v.co.x for v in native_sprite.data.vertices), .64, abs_tol=1e-6)
cutoff_root, cutoff_sprite = billboards.create_billboard("ZeroCutoff",
    {"Sprite": ref(path), "OpacityMaskRefVal": 0}, collection, texture_loader=session)
assert cutoff_sprite.data.materials[0] != sprite.data.materials[0]
assert cutoff_sprite.data.materials[0]["ue_billboard_cutoff"] == 0
before = len(bpy.data.objects)
count, _ = map_import.import_map_entries(entries, "BillboardsOff.umap", .01, 1,
    import_models=False, import_lights=False, import_splines=False, import_reflection_probes=False,
    game_features=False, light_texture_loader=session)
assert count == 0 and len(bpy.data.objects) == before

# Render the real graph: opaque green top, transparent red bottom.
for obj in scene.objects:
    obj.hide_render = True
render_root, render_sprite = billboards.create_billboard("RenderSprite",
    {"Sprite": ref(path), "bHiddenInGame": False, "OpacityMaskRefVal": .5}, collection, texture_loader=session)
camera.hide_render = False
scene.camera = camera
camera.data.type = "ORTHO"
camera.data.ortho_scale = .8
camera.location = (0, 0, 2)
camera.rotation_euler = (0, 0, 0)
render_sprite.constraints["Billboard — assign camera"].target = camera
scene.render.engine = "CYCLES"
scene.cycles.samples = 8
scene.render.resolution_x = scene.render.resolution_y = 32
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
scene.render.image_settings.file_format = "OPEN_EXR"
import tempfile
with tempfile.TemporaryDirectory(prefix="billboard-render-") as temporary:
    scene.render.filepath = str(Path(temporary) / "sprite.exr")
    bpy.ops.render.render(write_still=True)
    result = bpy.data.images.load(scene.render.filepath)
    pixels = list(result.pixels)
    def pixel(x, y):
        return pixels[(y * 32 + x) * 4:(y * 32 + x + 1) * 4]
    assert pixel(16, 19)[1] > .8 and pixel(16, 19)[3] > .9, pixel(16, 19)
    assert pixel(16, 12)[3] < .05, pixel(16, 12)
    bpy.data.images.remove(result)
addon.unregister()
print("BILLBOARD_COMPONENTS_OK")
