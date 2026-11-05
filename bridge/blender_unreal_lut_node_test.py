"""Exercise compositor LUT nodes, trilinear sampling and saved packed images."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
bpy.ops.preferences.addon_enable(module="addon")
import addon
from addon.ui import texture_browser as browser
from addon.ui import lut_node
from addon.core.blender import rebirth_compositor as comp

# Do not modify the user's stored preferences during this factory-startup test.
addon.preferences_storage.save_preferences = lambda: None
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = 1
scene.render.compositor_device = "CPU"
scene.render.compositor_precision = "FULL"
scene.render.resolution_x, scene.render.resolution_y = 32, 16
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "OPEN_EXR"
scene.render.image_settings.color_depth = "32"
scene.render.image_settings.color_mode = "RGBA"
scene.render.use_file_extension = True
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"
scene.render.dither_intensity = 0
for obj in tuple(scene.objects):
    if obj.type != "CAMERA":
        bpy.data.objects.remove(obj, do_unlink=True)

root = bpy.data.node_groups.new("LUT test", "CompositorNodeTree")
root.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
scene.compositing_node_group = root
node = root.nodes.new(browser.LUT_NODE_TYPE)
assert node.inputs.keys() == ["Coordinates"]
assert set(node.outputs.keys()) == {"Color", "Atlas"}
assert lut_node._MENU
assert all(comp.NativeEmitter(stage).tree for stage in comp.stages(comp.CONFIG))
area = bpy.context.screen.areas[0]
area.type = "NODE_EDITOR"
area.spaces.active.tree_type = "CompositorNodeTree"
area.spaces.active.pin = True
area.spaces.active.node_tree = root
with bpy.context.temp_override(area=area):
    for index in range(5):
        assert bpy.ops.node.sqex_add_rebirth_compositor_stage(stage=index) == {"FINISHED"}
assert len([n for n in root.nodes if n.type == "GROUP"]) == 5

z, y, x = np.meshgrid(np.linspace(0, 1, 32), np.linspace(0, 1, 32), np.linspace(0, 1, 32), indexing="ij")
volume = np.stack((.1+.6*z, .2+.4*x, .15+.5*y, np.zeros_like(x)), axis=-1).astype("<f2")
rng = np.random.default_rng(513)
pixels = rng.uniform(-.2, 1.2, (16, 32, 4)).astype(np.float32)
pixels[..., 3] = rng.choice([0, .25, .7, 1], (16, 32))

with tempfile.TemporaryDirectory(prefix="unreal_lut_node_") as tmp:
    tmp = Path(tmp)
    payload = tmp/"volume.bin"
    payload.write_bytes(volume.tobytes())
    current = type("State", (), {"signature": "fixture"})()
    entry = {"name": "Test LUT", "path": "fixture.uasset", "objectPath": "/Game/fixture.fixture"}
    info = dict(status="ready", output=str(payload), width=32, height=32, depth=32, pixelFormat="PF_FloatRGBA")
    image = lut_node.load_volume_image(current, entry, info)
    assert lut_node.load_volume_image(current, entry, info) == image
    assert image.packed_file and image.colorspace_settings.name == "Non-Color"
    node.image = image
    assert node.node_tree.nodes["Unreal LUT Atlas"].image == image
    source = bpy.data.images.new("PQ input", 32, 16, alpha=True, float_buffer=True)
    source.colorspace_settings.name, source.alpha_mode = "Non-Color", "CHANNEL_PACKED"
    source.pixels.foreach_set(pixels.ravel())
    source.update()
    source.pack()
    im = root.nodes.new("CompositorNodeImage")
    im.image = source
    root.links.new(im.outputs["Image"], node.inputs["Coordinates"])
    output = root.nodes.new("NodeGroupOutput")
    root.links.new(node.outputs["Color"], output.inputs["Image"])

    def render(name):
        scene.render.filepath = str(tmp/name)
        bpy.ops.render.render(write_still=True)
        read = bpy.data.images.load(str(tmp/name), check_existing=False)
        result = np.array(read.pixels[:]).reshape(16, 32, 4)
        bpy.data.images.remove(read)
        return result

    actual = render("sample.exr")
    # Derive reference by direct volume indexing; half-float quantization makes
    # the stored affine values piecewise linear rather than exactly affine.
    q = np.clip(pixels[..., :3], 0, 1)*31
    low = np.floor(q).astype(int)
    high = np.minimum(low+1, 31)
    f = q-low
    expected = np.zeros((16, 32, 3), dtype=np.float64)
    for iz in (0, 1):
        for iy in (0, 1):
            for ix in (0, 1):
                ixv = (high if ix else low)[..., 0]
                iyv = (high if iy else low)[..., 1]
                izv = (high if iz else low)[..., 2]
                w = (f[..., 0] if ix else 1-f[..., 0])*(f[..., 1] if iy else 1-f[..., 1])*(f[..., 2] if iz else 1-f[..., 2])
                expected += volume[izv, iyv, ixv, :3]*w[..., None]
    error = float(np.max(np.abs(actual[..., :3]-expected)))
    assert error < 1e-5, error
    assert np.allclose(actual[..., 3], pixels[..., 3], atol=1e-6)
    bpy.context.preferences.filepaths.save_version = 0
    node_name = node.name
    bpy.ops.wm.save_as_mainfile(filepath=str(tmp/"lut.blend"))
    bpy.ops.wm.open_mainfile(filepath=str(tmp/"lut.blend"))
    scene = bpy.context.scene
    reloaded = render("reload.exr")
    assert np.array_equal(reloaded, actual)
    assert scene.compositing_node_group.nodes[node_name].image.packed_file
    print("UNREAL_LUT_NODE_OK max_error=", error, flush=True)

bpy.ops.preferences.addon_disable(module="addon")
