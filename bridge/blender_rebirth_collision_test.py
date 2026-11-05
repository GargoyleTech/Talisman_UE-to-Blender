"""Check opt-in collision discovery and real Blender BodySetup cube previews."""

from pathlib import Path
from unittest.mock import patch
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
bpy.ops.preferences.addon_enable(module="addon")
from addon.games.rebirth.importers import packages
from addon.formats.ue_map import map_import
from addon.formats.ue_map.streaming import StreamingMapQueue
from addon.language import strings

prefs = bpy.context.preferences.addons["addon"].preferences
assert not prefs.rebirth_import_auto_gen_collision
assert prefs.bl_rna.properties["rebirth_import_auto_gen_collision"].description == (
    strings.PREFERENCES_REBIRTH_IMPORT_AUTO_GEN_COLLISION)

regular = "End/Content/Maps/Fixture.umap"
generated = "End/Content/Maps/AutoGenCollision/Fixture_Grid.umap"
mixed = "End\\Content\\Maps\\AUTOGENCOLLISION\\Other.UMAP"
with (
    patch.object(packages, "_validate_paths"),
    patch.object(packages, "_run_gargoyle", return_value={"files": [regular, generated, mixed, "Other.uasset"]}) as index,
    patch.multiple(packages, _CACHE_KEY=None, _VIRTUAL_UMAPS=[], _ALL_VIRTUAL_UMAPS=[],
                   _UMAP_INCLUDE_AUTO_GEN_COLLISION=False),
):
    excluded = packages.refresh_umap_index("fixture", "", "")[:]
    assert excluded == [regular]
    included = packages.refresh_umap_index("fixture", "", "", include_auto_gen_collision=True)[:]
    assert set(included) == {regular, generated, mixed}
    assert packages.refresh_umap_index("fixture", "", "") == excluded
    assert index.call_count == 1  # Changing the option reuses the mounted index.
    entries = [{"Type": "LevelStreamingDynamic", "Properties": {
        "WorldAsset": {"AssetPathName": "/Game/Maps/AutoGenCollision/Fixture_Grid.Fixture_Grid"}}}]
    for paths, expected in ((excluded, [regular]), (included, [regular, generated])):
        queue = StreamingMapQueue([regular], paths, content_root="End/Content")
        queue.extend(entries)
        assert queue.paths == expected
    prefs.rebirth_install_root = "fixture"
    prefs.rebirth_import_auto_gen_collision = True
    state = packages._package_umap_browser(None, bpy.context)
    assert set(state.paths) == set(included)
    prefs.rebirth_import_auto_gen_collision = False
    state_off = packages._package_umap_browser(None, bpy.context)
    assert state_off.paths == excluded and state_off.key != state.key
    assert index.call_count == 1


def ref(path):
    return {"ObjectName": f"Object'{path}'", "ObjectPath": path}


parent_path = "/Game/Maps/Fixture.Fixture:PersistentLevel.Parent.Root"
metadata = {"Name": "BodySetup_0", "ObjectPath": "/Game/Collision.Shape:BodySetup_0",
            "Bounds": {"Min": [-100, 200, -50], "Max": [300, 800, 150]}}
entries = [
    {"Type": "CollisionAssetComponent", "Name": "CollisionAssetComponent0",
     "Outer": ref("/Game/Maps/Fixture.Fixture:PersistentLevel.CollisionActor"),
     "BodySetup": metadata,
     "Properties": {"AttachParent": ref(parent_path), "RelativeLocation": {"X": 200, "Y": 300},
                    "RelativeRotation": {"Yaw": 25}, "RelativeScale3D": {"X": 2, "Y": 3, "Z": 4},
                    "CollisionAsset": ref("/Game/Collision.Shape")}},
    {"Type": "SceneComponent", "Name": "Root", "AttachmentParentOnly": True,
     "Outer": ref("/Game/Maps/Fixture.Fixture:PersistentLevel.Parent"),
     "Properties": {"RelativeLocation": {"X": 1000, "Y": -500}, "RelativeRotation": {"Yaw": 90}}},
    {"Type": "CollisionAssetComponent", "Name": "HeightFieldWithoutBodySetup", "Properties": {}},
]
options = dict(import_lights=False, import_reflection_probes=False, import_splines=False,
               game_features=False, parent_to_root=False, import_collision=True)
before = set(bpy.data.objects)
count, missing = map_import.import_map_entries(entries, "CollisionFixture.umap", 1, 1, **options)
created = set(bpy.data.objects) - before
cubes = [obj for obj in created if obj.get("source_type") == "BodySetup"]
assert count == 3 and not missing and len(cubes) == 1
cube = cubes[0]
placement, root = cube.parent, cube.parent.parent
assert cube.type == "EMPTY" and cube.empty_display_type == "CUBE"
assert cube["ue_body_setup_path"] == metadata["ObjectPath"] and cube["ue_body_setup_has_bounds"]
assert cube["ue_collision_asset_path"] == "/Game/Collision.Shape"
assert not cube.data and tuple(cube.location) == (1, -5, .5) and tuple(cube.scale) == (2, 3, 1)
assert tuple(placement.scale) == (2, 3, 4) and root is not None
bpy.context.view_layer.update()
parent_matrix = Matrix.LocRotScale(Vector((10, 5, 0)),
    map_import.rotation_from_relative({"Yaw": 90}), Vector((1, 1, 1)))
component_matrix = Matrix.LocRotScale(Vector((2, -3, 0)),
    map_import.rotation_from_relative({"Yaw": 25}), Vector((2, 3, 4)))
for x in (-100, 300):
    for y in (200, 800):
        for z in (-50, 150):
            authored = Vector((x * .01, -y * .01, z * .01))
            local = Vector(((-1 if x == -100 else 1), (1 if y == 200 else -1), (-1 if z == -50 else 1)))
            assert (cube.matrix_world @ local - parent_matrix @ component_matrix @ authored).length < 1e-4

for switches in ({"import_collision": False}, {"import_models": False}):
    before = set(bpy.data.objects)
    map_import.import_map_entries(entries, "CollisionDisabled.umap", 1, 1, **{**options, **switches})
    assert not any(obj.get("source_type") == "BodySetup" for obj in set(bpy.data.objects) - before)

# Reused BodySetups still get independent placements; absent bounds stay marked.
second = {**entries[0], "Outer": ref("/Game/Maps/Fixture.Fixture:PersistentLevel.SecondActor"),
          "BodySetup": {**metadata, "Bounds": None}, "Properties": {"RelativeLocation": {"Z": 100}}}
before = set(bpy.data.objects)
count, missing = map_import.import_map_entries([entries[0], entries[1], second], "CollisionReuse.umap", 1, 1, **options)
cubes = [obj for obj in set(bpy.data.objects) - before if obj.get("source_type") == "BodySetup"]
assert count == 5 and not missing and len(cubes) == 2 and cubes[0].parent != cubes[1].parent
marker = next(obj for obj in cubes if not obj["ue_body_setup_has_bounds"])
assert tuple(marker.location) == (0, 0, 0) and tuple(marker.parent.location) == (0, 0, 1)
print("REBIRTH_COLLISION_FIXTURE_OK")
