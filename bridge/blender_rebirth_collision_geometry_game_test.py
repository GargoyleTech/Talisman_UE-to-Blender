"""Validate native collision meshes through the real Rebirth package operator.

Run in factory Blender with -- GAME_ROOT OODLE_DLL USMAP [REPORT_JSON].
"""

from pathlib import Path
from unittest.mock import patch
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
bpy.ops.preferences.addon_enable(module="addon")
from addon.games.rebirth.importers import packages
from addon.formats.ue_map import map_import
from addon.formats.unreal_package.paths import _texture_package_path

game_root, oodle, usmap, *output = sys.argv[sys.argv.index("--") + 1:]
prefs = bpy.context.preferences.addons["addon"].preferences
prefs.rebirth_install_root = game_root
prefs.oodle_dll = oodle
prefs.rebirth_usmap_path = usmap
prefs.rebirth_import_auto_gen_collision = True
prefs.rebirth_import_collision_geometry = True
paths = packages.refresh_umap_index(game_root, oodle, usmap, include_auto_gen_collision=True)
selected = [
    next(path for path in paths if path.endswith(suffix))
    for suffix in (
        "0000-COMON_VR_Gilgamesh_Terrain_Grid_1000000.umap",
        "1200-GRASA_01Alps_Terrain_Grid_2006007.umap",
        "2400-GONGA_01SeaSide_Terrain_Grid_1000006.umap",
    )
]
report = {"blender": bpy.app.version_string, "maps": [], "meshes": 0, "triangles": 0}
kinds = set()
with packages.PackageAssetSession(game_root, oodle, usmap, import_textures=False) as session:
    for path in selected:
        actors = session.umap_actors(path)["actors"]
        expected = {}
        for entry in actors:
            source = (entry.get("CollisionGeometry") or {}).get("ObjectPath")
            if not source:
                continue
            virtual, _name = _texture_package_path(source, profile=session.profile)
            payload = session.collision_mesh(virtual)
            assert not payload.get("warnings"), (source, payload.get("warnings"))
            if payload.get("triangleCount"):
                expected[source] = (entry, payload)
        assert expected, path
        before = set(bpy.data.objects)
        with (
            patch.object(packages, "import_umap_paths", side_effect=AssertionError("Collision requested MEC")),
            patch.object(packages.PackageAssetSession, "extract_raw", side_effect=AssertionError("Collision requested raw extraction")),
        ):
            result = bpy.ops.import_scene.ff7r_rebirth_mec_game_packages(
                "EXEC_DEFAULT", virtual_path=path, import_models=True, import_textures=False,
                import_lights=False, import_light_probes=False, import_splines=False,
                recursive_import=False, scale_factor=.01,
            )
        assert result == {"FINISHED"}, (path, result)
        objects = set(bpy.data.objects) - before
        imported = [obj for obj in objects if obj.type == "MESH"]
        assert {obj["ue_collision_asset_path"] for obj in imported} == set(expected)
        bpy.context.view_layer.update()
        map_triangles = 0
        for obj in imported:
            entry, payload = expected[obj["ue_collision_asset_path"]]
            mesh = obj.data
            assert json.loads(mesh["ue_collision_physical_materials"]) == payload["physicalMaterials"]
            coordinates = np.empty((len(mesh.vertices), 3), dtype=np.float32)
            mesh.vertices.foreach_get("co", coordinates.reshape(-1))
            source_coordinates = np.asarray(payload["positions"], dtype=np.float32) * np.array((.01, -.01, .01), dtype=np.float32)
            assert np.array_equal(coordinates, source_coordinates), obj.name
            indices = np.empty(len(mesh.loops), dtype=np.int32)
            mesh.loops.foreach_get("vertex_index", indices)
            source_indices = payload["indices"].reshape(-1, 3)[:, (0, 2, 1)]
            assert np.array_equal(indices.reshape(-1, 3), source_indices), obj.name
            for field, attr in (("collisionMaterialIndices", "ue_collision_material_index"),
                                ("collisionShapeIndices", "ue_collision_shape_index")):
                values = np.empty(len(mesh.polygons), dtype=np.int32)
                mesh.attributes[attr].data.foreach_get("value", values)
                assert np.array_equal(values, payload[field]), (obj.name, field)
            if "HEIGHTFIELD" in payload["geometryKinds"]:
                assert 127 not in payload["collisionMaterialIndices"]
                faces = coordinates[indices.reshape(-1, 3)]
                assert np.all(np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])[:, 2] > 0)
            props = entry["Properties"]
            expected_matrix = Matrix.LocRotScale(
                map_import.location_from_relative(props.get("RelativeLocation", {}), .01),
                map_import.rotation_from_relative(props.get("RelativeRotation", {})),
                map_import.scale_from_entry(props, entry))
            assert max(abs(obj.matrix_world[i][j] - expected_matrix[i][j]) for i in range(4) for j in range(4)) < .001
            assert obj.display_type == "WIRE" and obj.hide_render
            kinds.update(payload["geometryKinds"])
            map_triangles += len(mesh.polygons)
        report["meshes"] += len(imported)
        report["triangles"] += map_triangles
        report["maps"].append({"path": path, "meshes": len(imported), "triangles": map_triangles,
                               "boundsFallbacks": sum(obj.get("source_type") == "BodySetup" for obj in objects)})
assert kinds == {"HEIGHTFIELD", "TRIANGLE_MESH", "CONVEX_HULL"}, kinds
report["geometryKinds"] = sorted(kinds)
if output:
    Path(output[0]).write_text(json.dumps(report, indent=2), encoding="utf-8")
print("REBIRTH_COOKED_COLLISION_GAME_OK", json.dumps(report))
