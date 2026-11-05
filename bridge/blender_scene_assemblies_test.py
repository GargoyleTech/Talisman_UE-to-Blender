"""Blender placement and duplicate guards for prefab/rest geometry imports.

Run with --background --factory-startup --python this_file. Optional:
-- --samples <local probe folder> --report <json path> validates real decoded meshes.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
addon.register()
from addon.formats.ue_map import assemblies, map_import
from addon.formats.unreal_package.mesh_import import import_static_mesh_datablock


def ref(path):
    return {"ObjectPath": path, "ObjectName": f"Object'{path}'"}


content = '''Begin Map
Begin Level
Begin Actor Class=/Script/Engine.StaticMeshActor Name=Part
Begin Object Class=/Script/Engine.StaticMeshComponent Name="StaticMeshComponent0"
End Object
Begin Object Name="StaticMeshComponent0"
StaticMesh=StaticMesh'"/Game/Test/Part.Part"'
RelativeLocation=(X=100,Y=0,Z=0)
RelativeScale3D=(X=1,Y=2,Z=3)
OverrideMaterials(0)=Material'"/Game/Test/Surface.Surface"'
End Object
RootComponent="StaticMeshComponent0"
End Actor
End Level
End Map'''
prefab = {"Type": "SceneComponent", "SourceType": "PrefabComponent", "Name": "PrefabComponent",
          "Outer": ref("/Game/Test.Test:PersistentLevel.Prefab"), "AttachmentParentOnly": True,
          "Properties": {"RelativeLocation": {"X": 1000, "Y": 2000}, "RelativeRotation": {"Yaw": 90}},
          "Assembly": {"Format": "T3D", "Content": content, "SerializedMembers": False}}
source = bpy.data.meshes.new("RestFixture")
source.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
calls = []


def resolve(path):
    calls.append(path)
    return source


collection = bpy.data.collections.new("PrefabFixture")
bpy.context.scene.collection.children.link(collection)
created, missing = map_import.import_map_entries(
    [copy.deepcopy(prefab)], "PrefabFixture.umap", 1, 1, static_mesh_resolver=resolve,
    target_collection=collection, game_features=False, import_lights=False, import_reflection_probes=False)
bpy.context.view_layer.update()
meshes = [obj for obj in collection.all_objects if obj.type == "MESH"]
assert len(meshes) == 1 and created == 2 and not missing
assert (meshes[0].matrix_world.translation - Vector((10, -21, 0))).length < 1e-5
assert all(abs(a-b) < 1e-5 for a, b in zip(meshes[0].scale, (1, 2, 3)))
assert calls == ["/Game/Test/Part.Part"]
assert assemblies._components(content)[0]["objects"]["StaticMeshComponent0"]["props"]["OverrideMaterials"][0]["ObjectPath"] == "/Game/Test/Surface.Surface"
existing = copy.deepcopy(prefab)
existing["Assembly"]["SerializedMembers"] = True
assert len(assemblies.expand_prefabs([existing])) == 1, "Serialized prefab duplicated its template"
existing["Assembly"]["SerializedMembers"] = False
existing["Assembly"]["Content"] = content.replace("End Actor", "")
assert len(assemblies.expand_prefabs([existing])) == 1 and existing["Assembly"].get("Warning")
for bad in ("(X=1e999,Y=0,Z=0)",):
    existing["Assembly"]["Content"] = content.replace("(X=100,Y=0,Z=0)", bad)
    assert len(assemblies.expand_prefabs([existing])) == 1 and existing["Assembly"].get("Warning")

parser = argparse.ArgumentParser()
parser.add_argument("--samples")
parser.add_argument("--report")
args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
report = {"blender": bpy.app.version_string, "prefabFixture": "passed", "meshes": []}
if args.samples:
    samples = Path(args.samples)
    for mesh_path in sorted(samples.glob("*-mesh-*.json")):
        record = json.loads(mesh_path.read_text())
        payload = record["mesh"]
        mesh = import_static_mesh_datablock(bpy.context, payload, record["path"],
                                            scale_factor=.01, game_features=False)
        assert len(mesh.vertices) == payload["vertexCount"]
        assert len(mesh.polygons) == payload["triangleCount"]
        assert len(mesh.uv_layers) == len(payload["uvChannels"])
        assert len(mesh.materials) > 0
        placement = {"Type": "StaticMeshComponent", "SourceType": "GeometryCollectionComponent",
                     "Name": "Rest", "Outer": ref("/Game/Test.Test:PersistentLevel.RestActor"),
                     "Properties": {"StaticMesh": ref(record["path"]), "RelativeLocation": {"X": 100},
                                    "DestructionPreview": payload["geometrySource"]}}
        reused = dict(placement, Name="Rest2")
        target = bpy.data.collections.new(mesh_path.stem)
        bpy.context.scene.collection.children.link(target)
        resolutions = []

        def real_resolver(path):
            resolutions.append(path)
            return mesh

        count, missing = map_import.import_map_entries(
            [placement, reused], mesh_path.name, 1, 1, static_mesh_resolver=real_resolver,
            target_collection=target, game_features=False, import_lights=False, import_reflection_probes=False)
        objects = [obj for obj in target.all_objects if obj.type == "MESH"]
        assert count == 2 and not missing and len(resolutions) == 1
        assert len(objects) == 2 and objects[0].data == objects[1].data == mesh
        assert all(obj.get("ue_destruction_preview") == payload["geometrySource"] for obj in objects)
        report["meshes"].append({"sample": mesh_path.name, "vertices": len(mesh.vertices),
                                 "triangles": len(mesh.polygons), "uvLayers": len(mesh.uv_layers)})
    # Real prefab metadata must suppress template recovery when map members exist.
    for game, number in (("cosmic_shake", 1), ("anomalous", 2), ("pubg", 3)):
        path = samples / f"{game}-map-{number}.json"
        if not path.exists():
            continue
        entries = json.loads(path.read_text())["actors"]
        prefabs = [entry for entry in entries if entry.get("SourceType") == "PrefabComponent"]
        assert prefabs and all("Assembly" in entry for entry in prefabs)
        expanded = assemblies.expand_prefabs(prefabs)
        for entry in prefabs:
            if entry["Assembly"].get("SerializedMembers"):
                assert not entry["Assembly"].get("RecoveredComponents")
        report[game] = {"prefabs": len(prefabs), "recoveredComponents": len(expanded)-len(prefabs)}
if args.report:
    Path(args.report).write_text(json.dumps(report, indent=2))
print("SCENE_ASSEMBLIES_AND_DESTRUCTION_OK", json.dumps(report))
