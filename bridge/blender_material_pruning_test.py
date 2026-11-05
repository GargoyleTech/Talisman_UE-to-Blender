"""Use isolated BLENDER_USER_CONFIG; optional --config private.json --samples probe-dir."""
import argparse
import json
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from addon.ui import preferences as ui
from addon.core.blender.preferences_storage import _snapshot, _restore
from addon.core.profiles import GamePaths
from addon.formats.unreal_mesh.session import GenericSession
from addon.formats.unreal_mesh.materials import build_material

bpy.ops.preferences.addon_enable(module="addon")
prefs = bpy.context.preferences.addons["addon"].preferences
profiles = ui.ensure_generic_unreal_profiles(prefs)
a, b = profiles.add(), profiles.add()
a.profile_id, b.profile_id = "pruning-a", "pruning-b"
assert not a.prune_material_textures and not b.prune_material_textures
a.prune_material_textures = True
assert not b.prune_material_textures
saved = _snapshot(a)
_restore(b, saved)
assert b.prune_material_textures
ui._apply_generic_profile_template(a, ui._DEFAULT_GENERIC_UNREAL_PROFILES[0])
assert not a.prune_material_textures
paths = GamePaths("fixture")
off = GenericSession(paths, "GAME_UE4_27")
on = GenericSession(paths, "GAME_UE4_27", prune_material_textures=True)
assert off.cache_namespace == on.cache_namespace
assert off.texture_namespace != on.texture_namespace

class FixtureImages:
    cache_namespace = off.cache_namespace
    def __init__(self, namespace):
        self.texture_namespace = namespace
        self.calls = []
    def __call__(self, path):
        self.calls.append(path)
        return bpy.data.images.new("PruningCacheFixture", width=1, height=1)

full_images, pruned_images = FixtureImages(off.texture_namespace), FixtureImages(on.texture_namespace)
inventory = {"textures": [{"path": "/Game/Color.Color", "labels": ["Color"]},
                           {"path": "/Game/Unused.Unused", "labels": ["Unused"]}]}
full = build_material("FullFixture", "/Game/Cache.Cache", inventory, full_images)
pruned = build_material("PrunedFixture", "/Game/Cache.Cache",
                        {"textures": inventory["textures"][:1]}, pruned_images)
assert full != pruned and len(full_images.calls) == 2 and len(pruned_images.calls) == 1
assert build_material("FullFixture", "/Game/Cache.Cache", inventory, full_images) == full

args = argparse.ArgumentParser()
args.add_argument("--config")
args.add_argument("--samples")
opts = args.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
if opts.config:
    games = json.loads(Path(opts.config).read_text())
    for game, target in (("five_laps", "MI_garage_gastank"), ("tekken_8", "MI_CH_femalebody_leg_skin"),
                         ("stellar_blade", "MI_Ocean_OverWater_Gerstner"), ("rebirth", None)):
        config = games[game]
        data = json.loads((Path(opts.samples) / (game + ("-expanded.json" if game != "rebirth" else ".json"))).read_text())
        sample = next(s for s in data["samples"] if s.get("ok") and
                      (target is None or target in s["requestedPath"]))
        path = sample["objectPath"]
        paths = GamePaths(config["root"], config["oodle"], config.get("usmap", ""), config.get("key", ""))
        results = []
        namespaces = []
        for enabled in (False, True):
            with GenericSession(paths, config["version"], prune_material_textures=enabled) as mounted:
                namespaces.append(mounted.texture_namespace)
                result = mounted.material_instance(path)
                assert result.get("textures"), (game, result.get("warnings"))
                results.append(result)
        baseline, filtered = results
        original = {t["path"].casefold() for t in baseline["textures"]}
        remaining = {t["path"].casefold() for t in filtered["textures"]}
        pruning = filtered["pruning"]
        skipped = {s["path"].casefold() for s in pruning["skipped"]}
        assert remaining <= original and original - remaining == skipped
        assert baseline["pruning"]["status"] == "disabled"
        if game == "five_laps":
            assert any("paintbucket_aorm" in path for path in skipped), (pruning, filtered.get("warnings"))
        if game == "tekken_8":
            assert any("flowmap_dummy" in path for path in remaining)
        if game == "rebirth":
            assert pruning["status"].startswith("unknown") and remaining == original
        class Images:
            cache_namespace = game
            texture_namespace = namespaces[1]
            calls = []
            def __call__(self, path):
                self.calls.append(path.casefold())
                return bpy.data.images.new("PruningFixture", width=1, height=1)
        images = Images()
        material = build_material("PruningFixture", path, filtered, images)
        assert set(images.calls) == remaining
        assert json.loads(material["ue_texture_pruning"]) == pruning
        print("PRUNING_GAME_OK", game, len(original), len(remaining), pruning["status"], flush=True)
print("MATERIAL_PRUNING_BLENDER_OK", flush=True)
