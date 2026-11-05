"""Verify AutoGenCollision discovery, BodySetup references and the real operator.

Run in factory Blender with -- GAME_ROOT OODLE_DLL USMAP [REPORT_JSON].
"""

from pathlib import Path
from unittest.mock import patch
import json
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
bpy.ops.preferences.addon_enable(module="addon")
from addon.games.rebirth.importers import packages
from addon.formats.ue_map import map_import

game_root, oodle, usmap, *output = sys.argv[sys.argv.index("--") + 1:]
prefs = bpy.context.preferences.addons["addon"].preferences
prefs.rebirth_install_root = game_root
prefs.oodle_dll = oodle
prefs.rebirth_usmap_path = usmap
prefs.rebirth_import_collision_geometry = False  # Exercise the optional bounds view.
paths_off = packages.refresh_umap_index(game_root, oodle, usmap)[:]
assert not any("/autogencollision/" in path.casefold() for path in paths_off)
prefs.rebirth_import_auto_gen_collision = True
paths_on = packages.refresh_umap_index(game_root, oodle, usmap, include_auto_gen_collision=True)[:]
generated = [path for path in paths_on if "/autogencollision/" in path.casefold()]
assert len(paths_on) == len(paths_off) + len(generated) and generated
selected = [generated[0]]
for prefix in ("1200-", "2400-"):
    selected.append(next(path for path in generated if "/" + prefix in path))

report = {"blender": bpy.app.version_string, "generatedMaps": len(generated), "maps": []}
with packages.PackageAssetSession(game_root, oodle, usmap, import_textures=False) as session:
    for path in selected:
        actors = session.umap_actors(path)["actors"]
        assert not any(entry.get("BodySetupError") for entry in actors)
        expected = [entry for entry in actors if entry.get("BodySetup")]
        assert expected, path
        # Independently derive bounds from the raw source exports, including
        # the per-element transform, before comparing the compact bridge data.
        for entry in expected:
            metadata = entry["BodySetup"]
            asset = entry["Properties"]["CollisionAsset"]["ObjectPath"]
            virtual = asset.split(".", 1)[0].replace("/Game/", "End/Content/") + ".uasset"
            raw = session.request({"action": "generic_sequence", "assetPath": virtual})["sequence"]["exports"]
            body = next(item for item in raw if item["ObjectPath"] == metadata["ObjectPath"])
            points = []
            for convex in body["Properties"].get("AggGeom", {}).get("ConvexElems", []):
                transform = convex.get("Transform") or {}
                loc, rot, scale = map_import.transform_location_rotation_scale(transform, 1.0)
                matrix = Matrix.LocRotScale(loc, rot, scale)
                for vertex in convex.get("VertexData", []):
                    points.append(matrix @ Vector((vertex["X"], -vertex["Y"], vertex["Z"])))
            if points and metadata.get("Bounds"):
                low, high = metadata["Bounds"]["Min"], metadata["Bounds"]["Max"]
                expected_min = Vector((low[0], -high[1], low[2]))
                expected_max = Vector((high[0], -low[1], high[2]))
                actual_min = Vector(tuple(min(point[i] for point in points) for i in range(3)))
                actual_max = Vector(tuple(max(point[i] for point in points) for i in range(3)))
                assert (actual_min - expected_min).length < .1, (path, metadata["ObjectPath"])
                assert (actual_max - expected_max).length < .1, (path, metadata["ObjectPath"])

        before = set(bpy.data.objects)
        # Collision maps contain no MEC datasets. Keep the real package, actor
        # decoding and Blender conversion paths; guard against building meshes.
        with (
            patch.object(packages, "import_umap_paths", side_effect=AssertionError("Collision map requested MEC decoding")),
            patch.object(packages.PackageAssetSession, "extract_raw", side_effect=AssertionError("Collision map requested raw extraction")),
            patch.object(packages, "import_static_mesh_asset", side_effect=AssertionError("Collision preview requested a mesh")),
            patch.object(packages, "import_skeletal_mesh_asset", side_effect=AssertionError("Collision preview requested a rig")),
        ):
            result = bpy.ops.import_scene.ff7r_rebirth_mec_game_packages(
                "EXEC_DEFAULT", virtual_path=path, import_models=True, import_textures=False,
                import_lights=False, import_light_probes=False, import_splines=False,
                recursive_import=False, scale_factor=.01,
            )
        created = set(bpy.data.objects) - before
        cubes = [obj for obj in created if obj.get("source_type") == "BodySetup"]
        assert result == {"FINISHED"} and len(cubes) == len(expected), (path, result, len(cubes), len(expected))
        assert not any(obj.type == "MESH" for obj in created)
        bpy.context.view_layer.update()
        by_path = {obj["ue_body_setup_path"]: obj for obj in cubes}
        for entry in expected:
            cube = by_path[entry["BodySetup"]["ObjectPath"]]
            assert cube.type == "EMPTY" and cube.empty_display_type == "CUBE" and cube.parent is not None
            props = entry["Properties"]
            location = map_import.location_from_relative(props.get("RelativeLocation", {}), .01)
            rotation = map_import.rotation_from_relative(props.get("RelativeRotation", {}))
            scale = map_import.scale_from_entry(props, entry)
            matrix = Matrix.LocRotScale(location, rotation, scale)
            assert max(abs(cube.parent.matrix_world[i][j] - matrix[i][j]) for i in range(4) for j in range(4)) < .001
            assert all("Collision" in collection.name for collection in cube.users_collection)
        report["maps"].append({"path": path, "bodySetupCubes": len(cubes), "meshObjects": 0})

if output:
    Path(output[0]).write_text(json.dumps(report, indent=2), encoding="utf-8")
print("REBIRTH_COLLISION_GAME_OK", json.dumps(report))
