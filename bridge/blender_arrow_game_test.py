"""Check audited ArrowComponent samples using private installed-game settings.

Blender --background --factory-startup --python-exit-code 1 --python this_file --
  --config private.json --audit class_support_by_game.csv --report report.json
"""
import argparse
import csv
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
addon.register()
from addon.core.profiles import GamePaths
from addon.formats.unreal_mesh.session import GenericSession
from addon.formats.ue_map import map_import

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
parser.add_argument("--audit", required=True)
parser.add_argument("--report", required=True)
parser.add_argument("--games", nargs="+", default=["hi_fi_rush", "hogwarts_legacy", "tekken_8"])
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
csv.field_size_limit(20_000_000)
with Path(args.audit).open(encoding="utf-8-sig") as stream:
    rows = {row["game"]: row for row in csv.DictReader(stream) if row["className"] == "ArrowComponent"}
report = {"blender": bpy.app.version_string, "maps": []}


def identity(entry):
    return (entry.get("Outer") or {}).get("ObjectPath", "") + "." + entry["Name"]


for game in args.games:
    cfg = config[game]
    map_path = json.loads(rows[game]["examples"])[0]["map"]
    paths = GamePaths(cfg["root"], cfg.get("oodle", ""), cfg.get("usmap", ""), cfg.get("key", ""))
    with GenericSession(paths, cfg["version"], import_textures=False) as session:
        raw = session.request({"action": "generic_sequence", "assetPath": map_path})["sequence"]["exports"]
        expected = [e for e in raw if e["Type"] == "ArrowComponent"]
        entries = session.umap_actors(map_path)["actors"]
    selected = {identity(e): e for e in entries if e["Type"] == "ArrowComponent"}
    assert expected and len(expected) == len(selected), (game, len(expected), len(selected))
    source = {identity(e): e for e in entries}
    for e in list(selected.values()):
        visited = set()
        while True:
            path = (e.get("Properties", {}).get("AttachParent") or {}).get("ObjectPath")
            if not path or path not in source or path in visited:
                break
            visited.add(path)
            e = source[path]
            selected.setdefault(path, {**e, "Type": "SceneComponent", "AttachmentParentOnly": True})
    collection = bpy.data.collections.new(game + "_ArrowValidation")
    bpy.context.scene.collection.children.link(collection)
    objects = {}
    count, missing = map_import.import_map_entries(list(selected.values()), map_path, .01, 1,
        game_features=False, import_lights=False, import_splines=False,
        import_reflection_probes=False, target_collection=collection,
        component_initializer=lambda obj, e: objects.setdefault(identity(e), obj))
    assert count == len(selected) and not missing, (game, count, len(selected), missing)
    bpy.context.view_layer.update()
    checked = 0
    for key, e in selected.items():
        if e["Type"] != "ArrowComponent":
            continue
        obj = objects[key]
        props = e["Properties"]
        display = obj["ue_arrow_display"]
        assert obj.type == display.type == "EMPTY" and display.empty_display_type == "SINGLE_ARROW"
        assert all(k in props for k in ("ArrowColor", "ArrowSize", "ArrowLength")), game
        length = props["ArrowSize"] * props["ArrowLength"] * .01
        assert math.isclose(display.empty_display_size, max(abs(length), .0001), rel_tol=1e-5)
        if length and not props.get("bLightAttachment"):
            direction = display.matrix_world.to_3x3() @ Vector((0, 0, 1))
            expected_direction = obj.matrix_world.to_3x3() @ Vector((1 if length > 0 else -1, 0, 0))
            assert (direction - expected_direction).length < 1e-4, game
        checked += 1
    report["maps"].append({"game": game, "map": map_path, "arrows": checked,
        "attachmentHelpers": count - checked, "missingAssets": len(missing)})
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("ARROW_GAME_OK", game, checked)
addon.unregister()
