"""Exercise cooked collision meshes, placement, sharing and bounds fallback in Blender."""

from pathlib import Path
import json
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
bpy.ops.preferences.addon_enable(module="addon")
from addon.games.rebirth.profile import PROFILE
from addon.formats.ue_map import collision, map_import

prefs = bpy.context.preferences.addons["addon"].preferences
assert prefs.bl_rna.properties["rebirth_import_collision_geometry"].default is True
prefs.rebirth_import_collision_geometry = True


class Session:
    profile = PROFILE
    calls = []

    def collision_mesh(self, path):
        self.calls.append(path)
        if "Unsupported" in path:
            return {"triangleCount": 0, "warnings": ["Unsupported fixture"]}
        return {"name": "NativeFixture", "vertexCount": 3, "triangleCount": 1,
                "positions": [[0, 0, 128], [100, 0, 128], [0, 100, 128]], "indices": [0, 1, 2],
                "collisionMaterialIndices": [12], "collisionShapeIndices": [4],
                "physicalMaterials": [{"index": 12, "objectPath": "/Game/Physics/Stone.Stone"}],
                "geometryKinds": ["HEIGHTFIELD"], "parts": [], "warnings": []}


def ref(path):
    return {"ObjectPath": path, "ObjectName": f"Object'{path}'"}


asset = "/Game/Collision/Height.Height"
entries = [{"Type": "CollisionAssetComponent", "Name": "CollisionAssetComponent0",
            "Outer": ref(f"/Game/M.M:PersistentLevel.Placement{i}"),
            "CollisionGeometry": {"ObjectPath": asset},
            "Properties": {"RelativeLocation": {"X": i * 1000, "Y": 200, "Z": 300},
                           "RelativeRotation": {"Yaw": 20}, "RelativeScale3D": {"X": 2, "Y": 3, "Z": 4},
                           "BodyInstance": {"CollisionProfileName": "Terrain"}}} for i in range(2)]
metadata = {"Name": "BodySetup_0", "ObjectPath": "/Game/Collision/Unsupported.Unsupported:BodySetup_0",
            "Bounds": {"Min": [-100, -100, -100], "Max": [100, 100, 100]}}
entries.append({"Type": "CollisionAssetComponent", "Name": "Unsupported",
                "CollisionGeometry": {"ObjectPath": "/Game/Collision/Unsupported.Unsupported"},
                "BodySetup": metadata, "Properties": {}})
resolver = collision.PackageCollisionResolver(Session(), .01)
before = set(bpy.data.objects)
count, missing = map_import.import_map_entries(entries, "CookedFixture.umap", 1, 1,
    import_collision=True, collision_mesh_resolver=resolver, import_lights=False, import_reflection_probes=False,
    import_splines=False, game_features=False, parent_to_root=False)
objects = set(bpy.data.objects) - before
meshes = [obj for obj in objects if obj.type == "MESH"]
cubes = [obj for obj in objects if obj.get("source_type") == "BodySetup"]
assert count == 6 and not missing and len(meshes) == 2 and len(cubes) == 1
assert meshes[0].data == meshes[1].data and len(Session.calls) == 2
assert set(Session.calls) == {"End/Content/Collision/Height.uasset", "End/Content/Collision/Unsupported.uasset"}
mesh = meshes[0].data
assert len(mesh.vertices) == 3 and len(mesh.polygons) == 1
assert list(mesh.polygons[0].vertices) == [0, 2, 1]
assert tuple(mesh.vertices[2].co) == (0, -1, np.float32(1.28))
assert mesh.attributes["ue_collision_material_index"].data[0].value == 12
assert mesh.attributes["ue_collision_shape_index"].data[0].value == 4
assert json.loads(mesh["ue_collision_physical_materials"])[0]["objectPath"] == "/Game/Physics/Stone.Stone"
assert all(not p.use_smooth for p in mesh.polygons)
for obj in meshes:
    assert obj.display_type == "WIRE" and obj.hide_render and obj["ue_collision_geometry_source"] == "COOKED_PHYSX"
    assert obj.parent is not None and tuple(obj.location) == (0, 0, 0)
    assert tuple(obj.scale) == (1, 1, 1) and tuple(obj.parent.scale) == (2, 3, 4)
    assert "Terrain" in obj["ue_collision_body_instance"]
bpy.context.view_layer.update()
for obj in meshes:
    expected = obj.parent.matrix_world @ Vector((0, 0, np.float32(1.28)))
    assert (obj.matrix_world @ mesh.vertices[0].co - expected).length < 1e-5
assert cubes[0].empty_display_type == "CUBE"
assert cubes[0]["ue_collision_geometry_source"] == "BODY_SETUP_BOUNDS_PREVIEW"

# Disabling cooked geometry keeps the original BodySetup-only representation.
before = set(bpy.data.objects)
map_import.import_map_entries(entries, "BoundsFixture.umap", 1, 1, import_collision=True,
    import_lights=False, import_reflection_probes=False, import_splines=False,
    game_features=False, parent_to_root=False)
objects = set(bpy.data.objects) - before
assert not any(obj.type == "MESH" for obj in objects)
assert sum(obj.get("source_type") == "BodySetup" for obj in objects) == 1
print("REBIRTH_COLLISION_GEOMETRY_FIXTURE_OK")
