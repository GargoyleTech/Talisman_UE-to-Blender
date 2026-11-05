"""Receiver projection and environment render regressions in real Blender."""
from pathlib import Path
import math
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import addon
addon.register()
from addon.formats.ue_map import decals, map_import, skylights

for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
collection = bpy.data.collections.new("ProjectedDecalFixture")
bpy.context.scene.collection.children.link(collection)


def mesh_object(name, vertices, faces, matrix=None):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    if matrix is not None:
        obj.matrix_world = matrix
    return obj


def decal(name, **props):
    return decals.create_decal_object(name, {"DecalSize": dict(X=100, Y=100, Z=100), **props}, collection)


# A folded receiver crosses both the box sides and its depth limit. An
# excluded overlapping surface and one entirely beyond the box must not leak.
receiver = mesh_object("Folded", [(-.5, -2, -2), (-.5, 2, -2), (-.5, 2, 0), (-.5, -2, 0),
                                (3, -2, 2), (3, 2, 2)], [(0, 1, 2, 3), (3, 2, 5, 4)])
excluded = mesh_object("Excluded", [(.2, -2, -2), (.2, 2, -2), (.2, 2, 2), (.2, -2, 2)], [(0, 1, 2, 3)])
excluded["ue_receives_decals"] = False
outside = mesh_object("OutsideDepth", [(4, -2, -2), (4, 2, -2), (4, 2, 2), (4, -2, 2)], [(0, 1, 2, 3)])
obj = decal("Projected")
before = [tuple(v.co) for v in receiver.data.vertices]
assert decals.project_decals([obj]) == 1
assert obj["ue_decal_receiver_count"] == 1
assert len(obj.data.polygons) > 2
assert before == [tuple(v.co) for v in receiver.data.vertices]
assert all(max(abs(c) for c in vertex.co) < 1.001 for vertex in obj.data.vertices)
assert all(abs(vertex.co.x - .2) > .001 for vertex in obj.data.vertices)
for loop in obj.data.loops:
    uv = obj.data.uv_layers[0].data[loop.index].uv
    point = obj.data.vertices[loop.vertex_index].co
    assert abs(uv.x - (point.z * .5 + .5)) < .001
    assert abs(uv.y - (point.y * .5 + .5)) < .001
depths = [item.value for item in obj.data.attributes["ue_decal_depth"].data]
assert max(depths) > .999 and min(depths) == -.5
# No eligible surface: keep the material preview and label the fallback.
empty = decal("NoReceiver")
empty.location.x = 20
assert decals.project_decals([empty]) == 0
assert "no eligible receiver" in empty["ue_decal_projection"]
zero = decal("ZeroBox", DecalSize=dict(X=0, Y=100, Z=100))
assert decals.project_decals([zero]) == 0 and "degenerate" in zero["ue_decal_projection"]
limited = decal("Budget")
assert decals.project_decals([limited], max_triangles=1) == 0
assert "budget" in limited["ue_decal_projection"] and len(limited.data.polygons) == 1

# Parent transforms, nonuniform scale and mirroring are handled in decal space.
frame = Matrix.Translation((8, 3, 2)) @ Matrix.Rotation(.7, 4, "Z") @ Matrix.Diagonal((-2, .7, 1.3, 1))
placed = mesh_object("TransformedReceiver", [(0, -2, -2), (0, 2, -2), (0, 2, 2), (0, -2, 2)], [(0, 1, 2, 3)], frame)
parent = bpy.data.objects.new("Parent", None)
collection.objects.link(parent)
parent.matrix_world = frame
transformed = decal("Transformed")
transformed.parent = parent
assert decals.project_decals([transformed]) == 1
assert transformed["ue_decal_receiver_count"] == 1
assert all(abs(vertex.co.x) < .001 for vertex in transformed.data.vertices)

# Collection instances contribute their evaluated surfaces, even though their
# backing source collection is not linked directly into the scene.
source_collection = bpy.data.collections.new("InstanceSource")
source = mesh_object("Source", [(0, -2, -2), (0, 2, -2), (0, 2, 2), (0, -2, 2)], [(0, 1, 2, 3)])
collection.objects.unlink(source)
source_collection.objects.link(source)
instance = bpy.data.objects.new("ReceiverInstance", None)
instance.instance_type = "COLLECTION"
instance.instance_collection = source_collection
instance.location.x = 30
collection.objects.link(instance)
instanced_decal = decal("InstanceProjection")
instanced_decal.location.x = 30
assert decals.project_decals([instanced_decal]) == 1
assert instanced_decal["ue_decal_receiver_count"] == 1
instance["ue_receives_decals"] = False
excluded_instance = decal("ExcludedInstance")
excluded_instance.location.x = 30
assert decals.project_decals([excluded_instance]) == 0

# Native ISM/HISM uses a hidden backing mesh and Geometry Nodes instances.
map_import.import_map_entries([{"Type": "InstancedStaticMeshComponent", "Name": "NativeInstances",
    "Properties": {"StaticMesh": {"ObjectPath": "/Game/Receiver.Receiver"},
        "PerInstanceSMData": [{"Translation": dict(X=5000), "Rotation": dict(W=1), "Scale3D": dict(X=1, Y=1, Z=1)}]}}],
    "InstancedReceiver", 1., 1., static_mesh_resolver=lambda path: source.data,
    target_collection=collection, import_lights=False, import_reflection_probes=False,
    game_features=False, parent_to_root=False)
gn_decal = decal("GNProjection")
gn_decal.location.x = 50
assert decals.project_decals([gn_decal]) == 1
assert gn_decal["ue_decal_receiver_count"] == 1

# Recursive imports can place decals before the receiver's sublevel. Batch
# projection happens only after all selected maps have been assembled.
batch = []
count, _ = map_import.import_map_entries([{"Type": "HbkDecalComponent", "Name": "DeferredDecal",
    "Properties": {"RelativeLocation": dict(X=6000), "DecalSize": dict(X=100, Y=100, Z=100)}}],
    "EarlyDecalMap", 1, 1, target_collection=collection, import_lights=False,
    import_reflection_probes=False, game_features=False, decal_batch=batch)
assert count == 1 and len(batch) == 1 and len(batch[0].data.polygons) == 1
mesh_object("LateReceiver", [(60, -2, -2), (60, 2, -2), (60, 2, 2), (60, -2, 2)], [(0, 1, 2, 3)])
assert decals.project_decals(batch) == 1
assert batch[0]["source_type"] == "HbkDecalComponent"

# Render the environment without surfaces; each face has a different HDR
# color. This checks real shader output, handedness and lookup rotation.
for item in list(bpy.data.objects):
    bpy.data.objects.remove(item, do_unlink=True)
colors = [(2, .1, .2, 1), (.1, 2, .3, 1), (.2, .3, 2, 1),
          (2, 2, .1, 1), (.1, 2, 2, 1), (2, .1, 2, 1)]
image = bpy.data.images.new("HDRCubeAtlas", 16, 96, float_buffer=True)
image.colorspace_settings.name = "Non-Color"
pixels = np.zeros((96, 16, 4), dtype=np.float32)
for index, color in enumerate(colors):
    pixels[(5-index)*16:(6-index)*16, :, :] = color
image.pixels.foreach_set(pixels.ravel())
image["ue_texture_layout"] = "CUBE_ATLAS"


class Textures:
    import_textures = True
    def __call__(self, path):
        return image


props = {"SourceType": "SLS_SpecifiedCubemap", "Cubemap": "/Game/Cube.Cube", "Intensity": .5,
         "LinearLightColor": dict(R=1, G=.5, B=.25), "bLowerHemisphereIsBlack": False}
sky = skylights.create_skylight("Sky", props, collection, Textures(), 2.)
assert sky["ue_skylight_status"] == "Stored cubemap"
scene = bpy.context.scene
scene.world = bpy.data.worlds[sky["ue_skylight_world"]]
camera_data = bpy.data.cameras.new("SkyCamera")
camera = bpy.data.objects.new("SkyCamera", camera_data)
collection.objects.link(camera)
scene.camera = camera
camera_data.lens = 200
scene.render.engine = "CYCLES"
scene.cycles.samples = 32
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = 8
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "OPEN_EXR"
scene.render.film_transparent = False
import tempfile


def rendered(direction):
    camera.rotation_euler = Vector(direction).to_track_quat("-Z", "Y").to_euler()
    with tempfile.TemporaryDirectory() as directory:
        scene.render.filepath = str(Path(directory) / "sky.exr")
        bpy.ops.render.render(write_still=True)
        rendered_image = bpy.data.images.load(scene.render.filepath, check_existing=False)
        array = np.array(rendered_image.pixels[:]).reshape(8, 8, 4)
        result = array[3:5, 3:5, :3].mean(axis=(0, 1))
        bpy.data.images.remove(rendered_image)
    return result


directions = [(1, 0, 0), (-1, 0, 0), (0, -1, 0), (0, 1, 0), (0, 0, 1), (0, 0, -1)]
for index, direction in enumerate(directions):
    value = rendered(direction)
    expected = np.array(colors[index][:3]) * (1, .5, .25)
    assert np.allclose(value, expected, atol=.02), (index, value, expected)
rotated = skylights.create_skylight("RotatedSky", {**props, "SourceCubemapAngle": 90}, collection, Textures(), 2.)
scene.world = bpy.data.worlds[rotated["ue_skylight_world"]]
assert np.allclose(rendered((1, 0, 0)), np.array(colors[2][:3]) * (1, .5, .25), atol=.02)
lower = skylights.create_skylight("LowerSky", {**props, "bLowerHemisphereIsBlack": True,
    "LowerHemisphereColor": dict(R=.4, G=.2, B=.8)}, collection, Textures(), 2.)
scene.world = bpy.data.worlds[lower["ue_skylight_world"]]
assert np.allclose(rendered((0, 0, -1)), (.4, .1, .2), atol=.02)
hidden = skylights.create_skylight("HiddenSky", {"bVisible": False}, collection)
assert hidden.hide_render and not hidden["ue_skylight_active_on_import"]
assert scene.world.name == lower["ue_skylight_world"]

# Independent switches and raw Hibiki JSON aliases.
entries = [{"Type": "SkyLightComponent", "Name": "MapSky", "Properties": {}},
           *[{"Type": "Hbk" + kind + "LightComponent", "Name": "Hbk" + kind, "Properties": {"Intensity": 100}}
             for kind in ("Point", "Spot", "Rect")]]
count, _ = map_import.import_map_entries(entries, "SkyFixture", 1, 1, import_models=False,
    import_reflection_probes=False, import_point_lights=False, import_spot_lights=False,
    import_rect_lights=False, import_directional_lights=False)
assert count == 1
count, _ = map_import.import_map_entries(entries, "DisabledSky", 1, 1, import_models=False,
    import_reflection_probes=False, import_skylights=False)
assert count == 3
for name, kind in (("HbkPoint", "POINT"), ("HbkSpot", "SPOT"), ("HbkRect", "AREA")):
    obj = bpy.data.objects[name]
    assert obj.type == "LIGHT" and obj.data.type == kind and obj["source_type"] == name + "LightComponent"
count, _ = map_import.import_map_entries(entries, "AllOff", 1, 1, import_models=False,
    import_reflection_probes=False, import_lights=False)
assert count == 0

# A real render checks that signed box depth survives attribute interpolation
# and actually modulates opacity, rather than merely existing as metadata.
for obj in list(bpy.data.objects):
    if obj != camera:
        bpy.data.objects.remove(obj, do_unlink=True)
white = bpy.data.images.new("DecalWhite", 2, 2, alpha=True)
white.pixels = [1., 1., 1., 1.] * 4


class DecalTextures:
    cache_namespace = "decal-depth-render"
    pbr_mapping = {}
    def material_instance(self, path):
        return {"textures": [{"path": "/Game/Decal_D.Decal_D", "labels": ["BaseColor"]}]}
    def __call__(self, path):
        return white


depth_receiver = mesh_object("DepthReceiver", [(-.9, -2, -2), (-.9, 2, -2), (-.9, 2, 2), (-.9, -2, 2)], [(0, 1, 2, 3)])
depth_decal = decals.create_decal_object("DepthRender", {"DecalSize": dict(X=100, Y=100, Z=100),
    "DecalMaterial": "/Game/Depth.Depth"}, collection, material_session=DecalTextures())
assert decals.project_decals([depth_decal]) == 1
depth_receiver.hide_render = True
material = depth_decal.data.materials[0]
nodes, links = material.node_tree.nodes, material.node_tree.links
principled = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
opacity = principled.inputs["Alpha"].links[0].from_socket
emission = nodes.new("ShaderNodeEmission")
transparent = nodes.new("ShaderNodeBsdfTransparent")
mix = nodes.new("ShaderNodeMixShader")
links.new(opacity, mix.inputs[0])
links.new(transparent.outputs[0], mix.inputs[1])
links.new(emission.outputs[0], mix.inputs[2])
output = next(node for node in nodes if node.type == "OUTPUT_MATERIAL")
links.new(mix.outputs[0], output.inputs["Surface"])
for node in scene.world.node_tree.nodes:
    if node.type == "BACKGROUND":
        node.inputs["Strength"].default_value = 0.
camera.location = (5, 0, 0)
scene.cycles.samples = 256
value = rendered((-1, 0, 0))
assert np.allclose(value, (.4, .4, .4), atol=.05), value
addon.unregister()
print("SKYLIGHT_DECAL_PROJECTION_OK", bpy.app.version_string)
