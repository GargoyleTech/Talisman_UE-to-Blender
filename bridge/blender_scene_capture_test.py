"""Capture camera optics, source identities and persistent live portal anchors."""
import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import addon
addon.register()
from addon.formats.ue_map import map_import


def ref(path):
    return {"ObjectPath": path, "ObjectName": f"Object'{path}'"}


def entry(kind, name, **props):
    return {"Type": kind, "Name": name, "Outer": ref("/Game/Map.Map:PersistentLevel." + name + "Actor"), "Properties": props}


target = "/Game/RT_Monitor.RT_Monitor"
parent = "/Game/Map.Map:PersistentLevel.ParentActor.Root"
entries = [
    entry("SceneCaptureComponent2D", "Capture", FOVAngle=60, TextureTarget=ref(target),
          TextureTargetSizeX=1280, TextureTargetSizeY=720, AttachParent=ref(parent),
          RelativeLocation={"X": 100, "Y": 200, "Z": 300}, RelativeRotation={"Yaw": 30},
          CaptureSource="ESceneCaptureSource::SCS_FinalColorLDR", bCaptureEveryFrame=False,
          bCaptureOnMovement=True, ShowOnlyActors=[ref("/Game/Map.Map:PersistentLevel.Prop")],
          bEnableClipPlane=True, ClipPlaneBase={"X": 100}, ClipPlaneNormal={"X": 1},
          bOverride_CustomNearClippingPlane=True, CustomNearClippingPlane=5),
    entry("SceneCaptureComponent2D", "Ortho", ProjectionType="ECameraProjectionMode::Orthographic",
          OrthoWidth=400, TextureTarget=ref(target), TextureTargetSizeX=256, TextureTargetSizeY=512),
    entry("SBSceneCaptureComponent2D", "Alias", FOVAngle=45),
    entry("RSSceneCaptureComponent2D", "Custom", bUseCustomProjectionMatrix=True,
          CustomProjectionMatrix={"M": [1, 0, 0, 0]}, RenderCalcProjectionMtx={"Y": 2}),
    entry("SceneCaptureComponent2D", "NoTarget"),
    entry("SceneCaptureComponent2D", "Hidden", bVisible=False),
    entry("SceneComponent", "Root", RelativeLocation={"X": 1000}, RelativeRotation={"Yaw": 20}),
]
entries[-1]["Outer"] = ref("/Game/Map.Map:PersistentLevel.ParentActor")
scene = bpy.context.scene
original_camera = scene.camera
resolution = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
materials = len(bpy.data.materials)
initialized = []
collection = bpy.data.collections.new("CaptureFixture")
scene.collection.children.link(collection)
count, missing = map_import.import_map_entries(entries, "Captures.umap", 1, 1,
    target_collection=collection, game_features=False, import_lights=False, import_splines=False,
    import_reflection_probes=False, light_texture_loader=SimpleNamespace(cache_namespace="fixture-game"),
    component_initializer=lambda obj, _: initialized.append(obj))
assert count == len(entries) and not missing
assert scene.camera == original_camera
assert resolution == (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
assert len(bpy.data.materials) == materials
capture = bpy.data.objects["CaptureActor.Capture"]
assert capture in initialized and capture.type == "CAMERA"
assert math.isclose(capture.data.angle_x, math.radians(60), rel_tol=1e-6)
assert math.isclose(capture.data.clip_start, .05, rel_tol=1e-6)
assert math.isclose(capture["ue_camera_aspect_ratio"], 1280/720, rel_tol=1e-6)
assert capture["ue_capture_texture_target"] == target
assert capture["ue_capture_source_id"] == "fixture-game"
assert capture["ue_capture_component_path"] == "/Game/Map.Map:PersistentLevel.CaptureActor.Capture"
assert capture["ue_capture_map"] == "Captures.umap"
settings = json.loads(capture["ue_capture_settings"])
assert settings["bCaptureEveryFrame"] is False and settings["bCaptureOnMovement"]
assert settings["ClipPlaneNormal"] == {"X": 1} and len(settings["ShowOnlyActors"]) == 1
assert capture["ue_capture_source"].endswith("SCS_FinalColorLDR")
assert not capture["ue_capture_aspect_fallback"]
bpy.context.view_layer.update()
assert capture.parent == bpy.data.objects["ParentActor"]
assert (capture.matrix_world.translation - capture.parent.matrix_world @ Vector((1, -2, 3))).length < 1e-5
forward = capture.matrix_world.to_quaternion() @ Vector((0, 0, -1))
expected = map_import.rotation_from_relative({"Yaw": 50}).to_quaternion() @ Vector((1, 0, 0))
assert (forward - expected).length < 1e-5
ortho = bpy.data.objects["OrthoActor.Ortho"]
assert ortho.data.type == "ORTHO" and math.isclose(ortho.data.ortho_scale, 4)
assert ortho["ue_capture_texture_target"] == capture["ue_capture_texture_target"]
assert ortho["ue_capture_component_path"] != capture["ue_capture_component_path"]
assert math.isclose(ortho["ue_camera_aspect_ratio"], .5)
assert bpy.data.objects["HiddenActor.Hidden"].hide_viewport
custom = bpy.data.objects["CustomActor.Custom"]
assert "approximation" in custom["ue_capture_projection_status"]
assert json.loads(custom["ue_capture_settings"])["RenderCalcProjectionMtx"] == {"Y": 2}
alias = bpy.data.objects["AliasActor.Alias"]
assert alias["source_type"] == "SBSceneCaptureComponent2D"
assert alias["ue_capture_aspect_fallback"] and alias["ue_camera_aspect_ratio"] == 1
assert bpy.data.objects["NoTargetActor.NoTarget"]["ue_capture_texture_target"] == ""

# The camera remains a live positional/directional anchor after edits and saving.
original_position = capture.matrix_world.translation.copy()
capture.parent.location.z += 2
bpy.context.view_layer.update()
assert (capture.matrix_world.translation - original_position - Vector((0, 0, 2))).length < 1e-5
expected_position = capture.matrix_world.translation.copy()
with tempfile.TemporaryDirectory(prefix="capture-anchor-") as temporary:
    path = str(Path(temporary) / "capture.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    capture = bpy.data.objects["CaptureActor.Capture"]
    assert capture["ue_capture_texture_target"] == target
    assert capture["ue_capture_source_id"] == "fixture-game"
    assert (capture.matrix_world.translation - expected_position).length < 1e-5

before = len(bpy.data.objects)
count, _ = map_import.import_map_entries(entries, "CapturesOff.umap", 1, 1,
    import_models=False, import_lights=False, import_splines=False, import_reflection_probes=False, game_features=False)
assert count == 0 and len(bpy.data.objects) == before

# Disabling camera import must still retain a capture frame used by a light.
for game_features in (False, True):
    collection = bpy.data.collections.new("CaptureLightOnly")
    bpy.context.scene.collection.children.link(collection)
    count, _ = map_import.import_map_entries([
        entry("PointLightComponent", "AttachedLight", AttachParent=ref("/Game/Map.Map:PersistentLevel.CaptureParentActor.CaptureParent"),
              RelativeLocation={"X": 100}),
        entry("SceneCaptureComponent2D", "CaptureParent", RelativeLocation={"Z": 500}, RelativeRotation={"Yaw": 90}),
    ], "CaptureLightOnly", 1, 1, target_collection=collection, import_models=False,
        import_splines=False, import_reflection_probes=False, parent_to_root=False, game_features=game_features)
    assert count == 2 and len(collection.all_objects) == 2
    assert not any(obj.type == "CAMERA" for obj in collection.all_objects)
    light = next(obj for obj in collection.all_objects if obj.type == "LIGHT")
    bpy.context.view_layer.update()
    assert (light.matrix_world.translation - Vector((0, -1, 5))).length < 1e-5
addon.unregister()
print("SCENE_CAPTURE_COMPONENTS_OK", bpy.app.version_string)
