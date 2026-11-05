"""Verify arrow Empty display frames without changing attachment coordinates."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import addon
addon.register()
from addon.formats.ue_map import map_import


def ref(name):
    path = "/Game/Arrows.Map:PersistentLevel." + name
    return {"ObjectPath": path, "ObjectName": f"Object'{path}'"}


def entry(kind, name, **props):
    return {"Type": kind, "Name": name, "Outer": ref(name + "Actor"), "Properties": props}


entries = [
    entry("ArrowComponent", "Authored", ArrowLength=150, ArrowSize=2,
          ArrowColor={"R": 64, "G": 128, "B": 255, "A": 192},
          RelativeLocation={"X": 100, "Y": 200, "Z": 300},
          RelativeRotation={"Pitch": 15, "Yaw": 40, "Roll": 20},
          RelativeScale3D={"X": -2, "Y": 3, "Z": 4},
          AttachParent=ref("ParentActor.Root"), bHiddenInGame=False,
          bIsScreenSizeScaled=True, ScreenSize=.015, bTreatAsASprite=True,
          bUseInEditorScaling=False, SpriteInfo={"Category": "Gameplay"},
          CreationMethod="EComponentCreationMethod::Native", bNetAddressable=True,
          UCSSerializationIndex=7, UCSModifiedProperties=["ArrowColor"]),
    entry("ArrowComponent", "Default"),
    entry("ArrowComponent", "ZeroSize", ArrowSize=0),
    entry("ArrowComponent", "ZeroLength", ArrowLength=0),
    entry("ArrowComponent", "NegativeLength", ArrowLength=-80),
    entry("ArrowComponent", "Hidden", bVisible=False),
    entry("ArrowComponent", "Light", bLightAttachment=True, ArrowLength=120,
          RelativeScale3D={"X": 2, "Y": 3, "Z": 4},
          RelativeRotation={"Yaw": 30}, AttachParent=ref("ParentActor.Root")),
    entry("SceneComponent", "Root", RelativeLocation={"Y": 500},
          RelativeRotation={"Yaw": 25}, RelativeScale3D={"X": 2, "Y": 3, "Z": 4}),
    entry("SceneComponent", "Child", AttachParent=ref("AuthoredActor.Authored"), RelativeLocation={"X": 100}),
]
entries[-2]["Outer"] = ref("ParentActor")
initialized = []
count, missing = map_import.import_map_entries(entries, "Arrows.umap", .01, 1,
    game_features=False, import_lights=False, import_splines=False,
    import_reflection_probes=False, parent_to_root=True,
    component_initializer=lambda obj, _: initialized.append(obj))
assert count == len(entries) and not missing, (count, missing)
root = bpy.data.objects["AuthoredActor.Authored"]
display = root["ue_arrow_display"]
assert root.type == display.type == "EMPTY" and display.empty_display_type == "SINGLE_ARROW"
assert display.parent == root and display["ue_arrow_component"] == root
assert root in initialized and display in initialized
assert root.parent == bpy.data.objects["ParentActor"]
assert tuple(root.scale) == (-2, 3, 4)
assert math.isclose(display.empty_display_size, 3, abs_tol=1e-6)
assert all(abs(a - b) < 1e-6 for a, b in zip(root.color, (64/255, 128/255, 1, 192/255)))
metadata = json.loads(root["ue_arrow_properties"])
assert metadata["SpriteInfo"] == {"Category": "Gameplay"}
assert metadata["bNetAddressable"] and metadata["UCSSerializationIndex"] == 7
assert metadata["UCSModifiedProperties"] == ["ArrowColor"]
assert root["ue_bIsScreenSizeScaled"] and root["ue_bTreatAsASprite"]
assert not root["ue_bUseInEditorScaling"] and math.isclose(root["ue_ScreenSize"], .015)
assert root["ue_hidden_in_game"] is False and root.hide_render and display.hide_render
assert not display.hide_viewport
bpy.context.view_layer.update()
child = bpy.data.objects["ChildActor"]
assert child.parent == root
expected_root = (root.parent.matrix_world @ Matrix.LocRotScale(
    Vector((1, -2, 3)), map_import.rotation_from_relative(entries[0]["Properties"]["RelativeRotation"]),
    Vector((-2, 3, 4))))
assert all((a - b).length < 1e-5 for a, b in zip(expected_root, root.matrix_world))
expected_child = root.matrix_world @ Vector((1, 0, 0))
assert (child.matrix_world.translation - expected_child).length < 1e-5
direction = display.matrix_world.to_3x3() @ Vector((0, 0, 1))
assert (direction - root.matrix_world.to_3x3() @ Vector((1, 0, 0))).length < 1e-5
default = bpy.data.objects["DefaultActor.Default"]
assert default["ue_hidden_in_game"] and not default.hide_viewport
assert math.isclose(default["ue_arrow_display"].empty_display_size, .8, abs_tol=1e-6)
for name in ("ZeroSize", "ZeroLength", "Hidden"):
    assert bpy.data.objects[name + "Actor." + name]["ue_arrow_display"].hide_viewport
negative = bpy.data.objects["NegativeLengthActor.NegativeLength"]["ue_arrow_display"]
assert ((negative.matrix_world.to_3x3() @ Vector((0, 0, 1))) - Vector((-1, 0, 0))).length < 1e-5
light = bpy.data.objects["LightActor.Light"]
light_display = light["ue_arrow_display"]
assert light_display.parent is None
assert (light_display.matrix_world.translation - light.matrix_world.translation).length < 1e-5
assert all(abs(s - 1) < 1e-5 for s in light_display.matrix_world.to_scale())
assert ((light_display.matrix_world.to_3x3() @ Vector((0, 0, 1))) -
        light.matrix_world.to_euler().to_matrix() @ Vector((1, 0, 0))).length < 1e-5, (light_display.matrix_world, light.matrix_world)

# Size and axis corrections affect the display only, including after edits.
child_matrix = child.matrix_world.copy()
display.empty_display_size *= 2
display.rotation_euler.z = .8
bpy.context.view_layer.update()
assert all((a - b).length < 1e-6 for a, b in zip(child_matrix, child.matrix_world))
before = len(bpy.data.objects)
count, _ = map_import.import_map_entries(entries, "ArrowsOff.umap", .01, 1,
    import_models=False, import_lights=False, import_splines=False,
    import_reflection_probes=False, game_features=False)
assert count == 0 and len(bpy.data.objects) == before
assert all(obj.type == "EMPTY" for obj in initialized)

# Light-only imports retain the arrow's frame without adding its display.
for helper_type, game_features in (("ArrowComponent", False), ("ArrowComponent", True),
                                   ("BillboardComponent", False), ("BillboardComponent", True)):
    collection = bpy.data.collections.new("ArrowLightOnly")
    bpy.context.scene.collection.children.link(collection)
    count, _ = map_import.import_map_entries([
        entry("PointLightComponent", "AttachedLight", AttachParent=ref("LightParentActor.LightParent"),
              RelativeLocation={"X": 100}),
        entry(helper_type, "LightParent", RelativeLocation={"Z": 500}, RelativeRotation={"Yaw": 90}),
    ], "ArrowLightOnly", .01, 1, target_collection=collection,
        import_models=False, import_splines=False, import_reflection_probes=False,
        parent_to_root=False, game_features=game_features)
    assert count == 2 and len(collection.all_objects) == 2, [(o.name, o.type) for o in collection.all_objects]
    light_obj = next(o for o in collection.all_objects if o.type == "LIGHT")
    bpy.context.view_layer.update()
    assert light_obj.parent is not None
    assert (light_obj.matrix_world.translation - Vector((0, -1, 5))).length < 1e-5
    assert not any(o.get("ue_arrow_display") for o in collection.all_objects)
addon.unregister()
print("ARROW_COMPONENTS_OK", bpy.app.version_string)
