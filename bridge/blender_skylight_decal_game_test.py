"""Sample installed game maps without changing the user's Blender preferences.

Blender --background --factory-startup --python-exit-code 1 --python this_file --
  --config <private-games.json> --report <local-report.json>
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
addon.register()
from addon.core.profiles import GamePaths
from addon.formats.unreal_mesh.session import GenericSession
from addon.formats.unreal_mesh import maps
from addon.formats.unreal_package.session import PackageAssetSession
from addon.formats.ue_map import map_import
from addon.games.kingdom_hearts_0_2.profile import PROFILE as KH02

args_parser = argparse.ArgumentParser()
args_parser.add_argument("--config", required=True)
args_parser.add_argument("--report", required=True)
args = args_parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
report = {"blender": bpy.app.version_string, "maps": []}


def save():
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")


def identity(entry):
    return (entry.get("Outer") or {}).get("ObjectPath", "") + "." + entry["Name"]


def with_parents(entries, selected):
    by_path = {identity(entry): entry for entry in entries}
    selected = {identity(entry): entry for entry in selected}
    for entry in list(selected.values()):
        current, visited = entry, set()
        while True:
            parent = (current.get("Properties", {}).get("AttachParent") or {}).get("ObjectPath")
            if not parent or parent in visited or parent not in by_path:
                break
            visited.add(parent)
            current = by_path[parent]
            # Ancestors only need to preserve their attachment transforms.
            selected.setdefault(parent, {**current, "Type": "SceneComponent", "AttachmentParentOnly": True})
    return list(selected.values())


def clear():
    bpy.context.scene.world = None
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


settings = config["hi_fi_rush"]
paths = GamePaths(settings["root"], settings.get("oodle", ""), settings.get("usmap", ""), settings.get("key", ""))
aliases = {"HbkPointLightComponent": "PointLightComponent", "HbkSpotLightComponent": "SpotLightComponent",
           "HbkRectLightComponent": "RectLightComponent", "HbkDecalComponent": "DecalComponent"}
cases = [
    "Hibiki/Content/Hibiki/Maps/Hideout/ENV/Env_HO_Post.umap",
    "Hibiki/Content/Hibiki/Maps/St05/AreaCentralSpace/ENV/St05_ACS_Env_Post.umap",
    "Hibiki/Content/Hibiki/Maps/Epilogue/SpectraBatteleRoomA/ENV/SpectraBatteleRoomA_Env.umap",
]
with GenericSession(paths, settings["version"], max_texture_resolution=256) as session:
    assets = maps.MapAssets(bpy.context, session, .01)
    for path in cases:
        clear()
        payload = session.umap_actors(path)
        entries = payload["actors"]
        matched = [entry for entry in entries if entry.get("SourceType") in aliases]
        assert matched, path
        for entry in matched:
            assert entry["Type"] == aliases[entry["SourceType"]]
        decals = [entry for entry in matched if entry["Type"] == "DecalComponent"][:16]
        selected = [entry for entry in matched if entry["Type"] != "DecalComponent"] + decals
        static = [entry for entry in entries if entry["Type"] == "StaticMeshComponent"]
        if decals:
            center = decals[0]["Properties"].get("RelativeLocation") or {}
            static.sort(key=lambda entry: sum((entry["Properties"].get("RelativeLocation", {}).get(axis, 0)-center.get(axis, 0))**2 for axis in "XYZ"))
            selected += static[:96]
        focused = with_parents(entries, selected)
        collection = bpy.data.collections.new(Path(path).stem)
        bpy.context.scene.collection.children.link(collection)
        count, missing = map_import.import_map_entries(focused, path, 1., 1., target_collection=collection,
            game_features=False, import_reflection_probes=False, import_splines=False, import_landscapes=False,
            static_mesh_resolver=assets.static if decals else None, component_initializer=assets.initialize_component,
            light_texture_loader=session, light_profile="UE4", import_skylights=False)
        placed = list(collection.all_objects)
        actual_lights = Counter(obj.get("source_type") for obj in placed if obj.type == "LIGHT" and not obj.get("ue_source_helper"))
        expected_lights = Counter(entry["SourceType"] for entry in selected if entry["Type"] != "DecalComponent" and entry.get("SourceType") in aliases)
        assert all(actual_lights[kind] == value for kind, value in expected_lights.items()), (actual_lights, expected_lights)
        decal_objects = [obj for obj in placed if obj.get("ue_decal_plane")]
        assert len(decal_objects) == len(decals)
        result = {"game": "hi_fi_rush", "path": path, "header_alias_counts": dict(Counter(entry["SourceType"] for entry in matched)),
                  "imported_lights": dict(actual_lights), "sampled_decals": len(decal_objects), "created": count,
                  "missing": sorted(missing), "decals": [{"material": obj["ue_decal_material"],
                    "projection": obj["ue_decal_projection"], "triangles": len(obj.data.polygons),
                    "texture": obj["ue_decal_texture_status"]} for obj in decal_objects]}
        report["maps"].append(result)
        save()
        print("HIFI_LIGHT_DECAL_GAME_OK", path, dict(expected_lights), len(decal_objects), flush=True)

sky_cases = [
    ("fnaf_security_breach", "fnaf9/Content/Maps/Daycare/MAP_Daycare_PlayArea_Lights.umap", None),
    ("kingdom_hearts_0_2", "KINGDOM HEARTS 0.2 Birth by Sleep/Content/Maps/dw/umap/dw_01/dw_01_ENV.umap", KH02),
]
for game, path, title_profile in sky_cases:
    clear()
    settings = config[game]
    paths = GamePaths(settings["root"], settings.get("oodle", ""), settings.get("usmap", ""), settings.get("key", ""))
    session = (GenericSession(paths, settings["version"], max_texture_resolution=256) if title_profile is None else
        PackageAssetSession(paths.install_root, paths.oodle_dll, paths.usmap_path, profile=title_profile,
                            aes_key=paths.aes_key, max_texture_resolution=256))
    with session:
        entries = session.umap_actors(path)["actors"]
        skies = [entry for entry in entries if entry["Type"] == "SkyLightComponent"]
        assert skies, path
        count, missing = map_import.import_map_entries(with_parents(entries, skies), path, 1., 1.,
            import_models=False, import_reflection_probes=False, game_features=False, light_texture_loader=session)
        worlds = [world for world in bpy.data.worlds if world.get("ue_skylight") and world.users > 1]
        sky_objects = [obj for obj in bpy.data.objects if obj.get("ue_skylight_world")]
        assert len(sky_objects) == len(skies)
        details = []
        for obj in sky_objects:
            world = bpy.data.worlds[obj["ue_skylight_world"]]
            textures = [node.image for node in world.node_tree.nodes if node.type == "TEX_IMAGE"]
            specified = "Specified" in json.loads(world["ue_skylight_settings"]).get("SourceType", "")
            if specified:
                assert textures and world["ue_skylight_status"] == "Stored cubemap", world["ue_skylight_status"]
                assert textures[0].size[1] == textures[0].size[0] * 6
            details.append({"status": world["ue_skylight_status"], "intensity": world["ue_skylight_intensity"],
                            "texture_size": list(textures[0].size) if textures else None,
                            "image_format": textures[0].get("ue_image_format", "") if textures else ""})
        report["maps"].append({"game": game, "path": path, "skies": details, "created": count, "missing": sorted(missing)})
        save()
        print("SKYLIGHT_GAME_OK", game, details, flush=True)
addon.unregister()
print("SKYLIGHT_DECAL_GAME_TESTS_OK", flush=True)
