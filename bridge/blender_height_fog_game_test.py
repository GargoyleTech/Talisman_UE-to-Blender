"""Validate stock fog export/import using ignored private game configuration."""
import argparse
import csv
import json
from pathlib import Path
import sys
import tempfile

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from addon.core.profiles import GamePaths
from addon.formats.unreal_mesh.session import GenericSession
from addon.formats.ue_map import height_fog, map_import

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
parser.add_argument("--audit", required=True)
parser.add_argument("--report", required=True)
parser.add_argument("--games", nargs="+", default=["five_laps", "stellar_blade", "amid_evil"])
args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
scratch = ROOT / ".local" / "height-fog-game-temp"
scratch.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(scratch)
config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
csv.field_size_limit(20_000_000)
with Path(args.audit).open(encoding="utf-8-sig") as stream:
    rows = [row for row in csv.DictReader(stream) if row.get("className") == "ExponentialHeightFogComponent"]
report = {"blender": bpy.app.version_string, "maps": []}
for game in args.games:
    cfg = config[game]
    row = next(row for row in rows if row["game"] == game)
    map_path = json.loads(row["examples"])[0]["map"]
    paths = GamePaths(cfg["root"], cfg.get("oodle", ""), cfg.get("usmap", ""), cfg.get("key", ""))
    with GenericSession(paths, cfg["version"], import_textures=False) as session:
        entries = session.umap_actors(map_path)["actors"]
    fogs = [entry for entry in entries if entry["Type"] == "ExponentialHeightFogComponent"
            and not (entry.get("Properties") or {}).get("ContextA")]
    assert fogs, game
    collection = bpy.data.collections.new(game + "_FogValidation")
    bpy.context.scene.collection.children.link(collection)
    objects = {}
    count, missing = map_import.import_map_entries(fogs, map_path, 1, 1,
        game_features=False, import_models=False, import_lights=False, import_cameras=False,
        import_helpers=False, import_reflection_probes=False, import_height_fog=True,
        target_collection=collection, parent_to_root=False,
        component_initializer=lambda obj, entry: objects.setdefault(entry["Name"], obj))
    assert count == len(fogs) and not missing
    bpy.context.view_layer.update()
    samples = []
    for entry in fogs:
        props = entry.get("Properties") or {}
        obj = objects[entry["Name"]]
        volume = bpy.data.objects[obj["ue_fog_volume_name"]]
        layers = height_fog.layers_from_properties(props)
        assert obj.get("ue_height_fog") and volume.parent == obj
        assert obj["ue_fog_density_0"] == layers[0][0]
        assert obj["ue_fog_height_falloff_0"] == layers[0][1]
        assert obj["ue_fog_density_1"] == layers[1][0]
        samples.append({"name": entry["Name"], "density": obj["ue_fog_density_0"],
            "falloff": obj["ue_fog_height_falloff_0"], "secondDensity": obj["ue_fog_density_1"],
            "startDistance": obj["ue_fog_start_distance"], "maxOpacity": obj["ue_fog_max_opacity"],
            "sourceProperties": sorted(props), "hiddenRender": volume.hide_render})
    report["maps"].append({"game": game, "map": map_path, "fogs": samples})
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("HEIGHT_FOG_GAME_OK", game, len(fogs), flush=True)
print("HEIGHT_FOG_GAME_VALIDATION_OK", flush=True)
