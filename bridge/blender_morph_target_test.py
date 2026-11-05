"""Sparse shape-key import, mirrored coordinates, map sources and armature order."""
from pathlib import Path
import sys
import json

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from addon.formats.unreal_package.mesh_import import import_skeletal_mesh_asset, import_static_mesh_datablock


def payload():
    return {
        "name": "MorphFixture", "lodIndex": 2,
        "positions": [[0, 0, 0], [10, 0, 0], [0, 10, 0]],
        "normals": [[0, 0, 1]] * 3, "indices": [0, 1, 2], "sections": [],
        "boneNames": ["Root"], "weights": [[[0, 1]]] * 3,
        "morphTargets": [
            {"name": "Smile", "lodIndex": 2, "baseVertexCount": 3,
             "sourceIndices": [2], "positionDeltas": [[2, 3, 4]], "hasNormalDeltas": True},
            {"name": "Blink", "lodIndex": 2, "baseVertexCount": 3,
             "sourceIndices": [0], "positionDeltas": [[0, 0, 5]]},
            {"name": "WrongLod", "lodIndex": 0, "baseVertexCount": 3,
             "sourceIndices": [0], "positionDeltas": [[0, 0, 1]]},
            {"name": "InvalidIndex", "lodIndex": 2, "baseVertexCount": 3,
             "sourceIndices": [3], "positionDeltas": [[0, 0, 1]]},
            {"name": "FractionalIndex", "lodIndex": 2, "baseVertexCount": 3,
             "sourceIndices": [1.5], "positionDeltas": [[0, 0, 1]]},
        ],
    }


def close(actual, expected):
    assert (Vector(actual) - Vector(expected)).length < 1e-6, (actual, expected)


for face_y in (False, True):
    obj, weighted, influences = import_skeletal_mesh_asset(
        bpy.context, payload(), "/Game/MorphFixture.MorphFixture",
        scale_factor=0.1, game_features=False, face_y_forward=face_y)
    keys = obj.data.shape_keys.key_blocks
    assert list(keys.keys()) == ["Basis", "Smile", "Blink"]
    assert weighted == 3 and influences == 3
    assert all(key.value == 0 for key in list(keys)[1:])
    expected = (-1.3, -0.2, 0.4) if face_y else (0.2, -1.3, 0.4)
    close(keys["Smile"].data[2].co, expected)
    close(keys["Smile"].data[1].co, keys["Basis"].data[1].co)
    # Each target adds to Basis, not to the previous morph's modified geometry.
    close(keys["Blink"].data[2].co, keys["Basis"].data[2].co)
    assert obj.data["ue_morph_target_count"] == 2
    assert "WrongLod" in obj.data["ue_morph_warnings"]
    assert "FractionalIndex" in obj.data["ue_morph_warnings"]

# The map source path removes its temporary object; shape keys must remain on
# the mesh and be present on placements sharing that source datablock.
mesh = import_static_mesh_datablock(bpy.context, payload(), "/Game/MapMorph.MapMorph", scale_factor=0.1)
assert mesh.shape_keys is not None
placement = bpy.data.objects.new("MapMorphPlacement", mesh)
bpy.context.collection.objects.link(placement)
assert placement.data.shape_keys.key_blocks.get("Smile") is not None

arm_data = bpy.data.armatures.new("MorphRig")
arm = bpy.data.objects.new("MorphRig", arm_data)
bpy.context.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
bone = arm_data.edit_bones.new("Root")
bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")
skinned, _, _ = import_skeletal_mesh_asset(bpy.context, payload(), "/Game/Skinned.Skinned", armature_obj=arm,
                                          scale_factor=0.1, game_features=False)
skinned.data.shape_keys.key_blocks["Smile"].value = 1
bpy.context.view_layer.update()
evaluated = skinned.evaluated_get(bpy.context.evaluated_depsgraph_get())
close(evaluated.data.vertices[2].co, (0.2, -1.3, 0.4))
assert skinned.modifiers[0].type == "ARMATURE"
if "--fixture" in sys.argv:
    path = sys.argv[sys.argv.index("--fixture") + 1]
    real = json.loads(Path(path).read_text())
    from addon.formats.unreal_package.mesh_import import import_static_mesh_asset
    obj = import_static_mesh_asset(bpy.context, real, "/Game/MorphFixture.Real", scale_factor=0.01,
                                   game_features=False)
    assert obj.data["ue_morph_target_count"] == len(real["morphTargets"])
    first = real["morphTargets"][0]
    index = first["sourceIndices"][0]
    delta = first["positionDeltas"][0]
    co = obj.data.shape_keys.key_blocks[first["name"]].data[index].co
    basis = obj.data.shape_keys.key_blocks["Basis"].data[index].co
    close(co - basis, (delta[0] * 0.01, -delta[1] * 0.01, delta[2] * 0.01))
    print("MORPH_REAL_BLENDER_OK", real["name"], obj.data["ue_morph_target_count"], flush=True)
print("MORPH_BLENDER_TESTS_OK", flush=True)
