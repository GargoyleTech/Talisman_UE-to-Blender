"""Validate audited capture cameras and render-target links in installed games."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
addon.register()
from addon.core.profiles import GamePaths
from addon.formats.unreal_mesh.session import GenericSession
from addon.formats.ue_map import map_import, scene_captures

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
parser.add_argument("--audit", required=True)
parser.add_argument("--report", required=True)
parser.add_argument("--games", nargs="+", default=["fnaf_security_breach", "hi_fi_rush", "tekken_8"])
args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
config = json.loads(Path(args.config).read_text(encoding="utf-8-sig"))
csv.field_size_limit(20_000_000)
with Path(args.audit).open(encoding="utf-8-sig") as stream:
    rows = [row for row in csv.DictReader(stream) if row["className"] in scene_captures.COMPONENT_TYPES]
report = {"blender": bpy.app.version_string, "maps": []}


def identity(entry):
    return (entry.get("Outer") or {}).get("ObjectPath", "") + "." + entry["Name"]


for game in args.games:
    cfg = config[game]
    row = next(row for row in rows if row["game"] == game)
    map_path = json.loads(row["examples"])[0]["map"]
    paths = GamePaths(cfg["root"], cfg.get("oodle", ""), cfg.get("usmap", ""), cfg.get("key", ""))
    with GenericSession(paths, cfg["version"], import_textures=False) as session:
        raw = session.request({"action": "generic_sequence", "assetPath": map_path})["sequence"]["exports"]
        expected = [e for e in raw if e["Type"] in scene_captures.COMPONENT_TYPES]
        entries = session.umap_actors(map_path)["actors"]
    selected = {identity(e): e for e in entries if e["Type"] == "SceneCaptureComponent2D"}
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
    collection = bpy.data.collections.new(game + "_CaptureValidation")
    bpy.context.scene.collection.children.link(collection)
    objects = {}
    camera = bpy.context.scene.camera
    count, missing = map_import.import_map_entries(list(selected.values()), map_path, 1, 1,
        game_features=False, import_lights=False, import_splines=False,
        import_reflection_probes=False, target_collection=collection, light_texture_loader=session,
        component_initializer=lambda obj, e: objects.setdefault(identity(e), obj))
    assert count == len(selected) and not missing
    assert bpy.context.scene.camera == camera
    bpy.context.view_layer.update()
    captures = []
    for key, e in selected.items():
        if e["Type"] != "SceneCaptureComponent2D":
            continue
        obj = objects[key]
        props = e["Properties"]
        assert obj.type == "CAMERA" and obj["ue_scene_capture_2d"]
        assert obj["ue_capture_component_path"] == key
        assert obj["ue_capture_source_id"] == session.cache_namespace
        target = props.get("TextureTarget") or {}
        assert obj["ue_capture_texture_target"] == scene_captures.reference_path(target)
        if obj.data.type == "PERSP" and not props.get("bUseCustomProjectionMatrix"):
            assert math.isclose(obj.data.angle_x, math.radians(props["FOVAngle"]), abs_tol=1e-5)
        captures.append({"component": key, "target": obj["ue_capture_texture_target"],
            "targetSize": list(obj["ue_capture_target_size"]), "aspectFallback": obj["ue_capture_aspect_fallback"],
            "projection": obj.data.type, "sourceType": e.get("SourceType"),
            "fov": props["FOVAngle"]})
    report["maps"].append({"game": game, "map": map_path, "captures": captures,
        "attachmentHelpers": count - len(captures), "missingAssets": len(missing)})
    Path(args.report).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("SCENE_CAPTURE_GAME_OK", game, len(captures), "with targets", sum(bool(c["target"]) for c in captures))
addon.unregister()
