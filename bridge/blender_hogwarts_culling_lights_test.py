"""Validate LightCulling map components against a header inventory and real maps.

Blender --background --factory-startup --python-exit-code 2 --python this_file --
  --config <private-games.json> --inventory <hogwarts-maps.jsonl> --report <report.json>
Optional --map <mounted-path> restricts validation. Without it, all matching maps run.
The inventory uses path/types entries from the header-only component audit.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALIASES = {
    "PointLightComponentWithCullingSettings": ("PointLightComponent", "POINT"),
    "SpotLightComponentWithCullingSettings": ("SpotLightComponent", "SPOT"),
    "RectLightComponentWithCullingSettings": ("RectLightComponent", "AREA"),
}


def identity(entry):
    return entry["Outer"]["ObjectPath"] + "." + entry["Name"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--map", action="append")
    parser.add_argument("--report", required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    settings = json.loads(Path(args.config).read_text())["hogwarts_legacy"]
    inventory = [json.loads(line) for line in Path(args.inventory).read_text(encoding="utf-8-sig").splitlines() if line]
    cases = [row for row in inventory if any(row["types"].get(kind) for kind in ALIASES)
             and (not args.map or row["path"] in args.map)]
    assert cases, "No LightCulling components in the selected inventory maps."
    if args.map:
        assert {row["path"] for row in cases} == set(args.map)
    bpy.ops.preferences.addon_enable(module="addon")
    import addon
    from addon.core.profiles import GamePaths
    from addon.formats.unreal_mesh.session import GenericSession
    from addon.formats.unreal_mesh import maps
    from addon.formats.ue_map import light_photometry, map_import
    from addon.ui.preferences import ensure_generic_unreal_profiles

    paths = GamePaths(settings["root"], settings.get("oodle", ""), settings.get("usmap", ""), settings.get("key", ""))
    prefs = bpy.context.preferences.addons["addon"].preferences
    profile = ensure_generic_unreal_profiles(prefs).add()
    profile.profile_id = "hogwarts_culling_lights_regression"
    profile.name = "Hogwarts culling lights regression"
    profile.game_path, profile.game_version = paths.install_root, settings["version"]
    profile.usmap_path, profile.aes_key = paths.usmap_path, paths.aes_key
    prefs.oodle_dll = paths.oodle_dll
    report = {"blender": bpy.app.version_string, "maps": [], "components": {}}
    totals = Counter()

    def clear_scene():
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for data in list(bpy.data.lights):
            if data.users == 0:
                bpy.data.lights.remove(data)
        for collection in list(bpy.data.collections):
            bpy.data.collections.remove(collection)

    with GenericSession(paths, settings["version"], import_textures=False) as mounted:
        assets = maps.MapAssets(bpy.context, mounted, .01)
        for case_index, row in enumerate(cases):
            path = row["path"]
            clear_scene()
            payload = mounted.umap_actors(path)
            expected = [entry for entry in payload["actors"] if entry.get("SourceType") in ALIASES]
            counts = Counter(entry["SourceType"] for entry in expected)
            assert counts == Counter({kind: row["types"][kind] for kind in ALIASES if row["types"].get(kind)}), (path, counts)
            by_path = {identity(entry): entry for entry in payload["actors"] if entry.get("Outer")}
            # Keep authored transforms on every referenced ancestor while isolating
            # these lights from unrelated meshes, terrain, probes and light classes.
            selected = {identity(entry): entry for entry in expected}
            for entry in expected:
                current = entry
                visited = set()
                while True:
                    parent = (current.get("Properties", {}).get("AttachParent") or {}).get("ObjectPath")
                    if not parent or parent in visited:
                        break
                    visited.add(parent)
                    assert parent in by_path, (path, "missing attachment", parent)
                    current = by_path[parent]
                    selected.setdefault(parent, dict(current, Type="SceneComponent", AttachmentParentOnly=True))
            focused = dict(payload, actors=list(selected.values()))
            # The first map goes through the registered operator, including the
            # existing profile and option path. Reuse the already-read payload.
            if case_index == 0:
                original = GenericSession.umap_actors
                GenericSession.umap_actors = lambda self, requested_path: focused
                try:
                    result = bpy.ops.import_scene.sqex_generic_unreal_umap(
                        cue4parse_profile=profile.profile_id, virtual_path=path, recursive_import=False,
                        import_models=False, import_textures=False, import_splines=False,
                        import_landscapes=False, import_light_probes=False, bake_light_parameters=False,
                        exposure=0.0,
                    )
                    assert result == {"FINISHED"}, result
                finally:
                    GenericSession.umap_actors = original
            else:
                maps.import_map(bpy.context, mounted, assets, path, actor_payload=focused,
                                import_models=False, import_splines=False, import_landscapes=False,
                                bake_light_parameters=False)
            bpy.context.view_layer.update()
            placed = {obj.get("ue_component_path"): obj for obj in bpy.data.objects if obj.get("ue_component_path")}
            for entry in expected:
                source = entry["SourceType"]
                normalized, blender_type = ALIASES[source]
                assert entry["Type"] == normalized
                obj = placed[identity(entry)]
                assert obj.type == "LIGHT" and obj.data.type == blender_type, (path, identity(entry))
                assert obj["source_type"] == source
                assert all(math.isfinite(v) for row_values in obj.matrix_world for v in row_values)
                props = entry["Properties"]
                assert math.isclose(obj["ue_intensity"], props.get("Intensity", 5000), rel_tol=1e-5)
                if "AttenuationRadius" in props:
                    assert math.isclose(obj["ue_attenuation_radius"], props["AttenuationRadius"]*.01, rel_tol=1e-5)
                if blender_type == "SPOT":
                    inner, outer = light_photometry.cone_angles(props, "UE4")
                    assert math.isclose(obj["ue_inner_cone_half_angle"], inner, abs_tol=1e-6)
                    assert math.isclose(obj["ue_outer_cone_half_angle"], outer, abs_tol=1e-6)
                if props.get("AttachParent"):
                    assert obj.parent == placed[props["AttachParent"]["ObjectPath"]]
                    expected_local = map_import.location_from_relative(props.get("RelativeLocation", {}), .01)
                    assert (obj.location - Vector(expected_local)).length < 1e-4
                assert obj.hide_render == (not props.get("bVisible", True) or not props.get("bAffectsWorld", True)
                                           or props.get("bHiddenInGame", False))
            # Existing independent type switches must also filter the aliases.
            if case_index == 0:
                clear_scene()
                maps.import_map(bpy.context, mounted, assets, path, actor_payload=focused,
                                import_models=False, import_splines=False, import_landscapes=False,
                                import_point_lights=False, import_spot_lights=False, import_rect_lights=False)
                assert not any(obj.type == "LIGHT" for obj in bpy.data.objects)
            totals.update(counts)
            report["maps"].append({"path": path, "components": dict(counts)})
            report["components"] = dict(totals)
            Path(args.report).write_text(json.dumps(report, indent=2))
            print("HOGWARTS_CULLING_MAP_OK", case_index+1, len(cases), path, dict(counts), flush=True)
    addon.unregister()
    print("HOGWARTS_CULLING_LIGHTS_OK", len(cases), dict(totals), flush=True)


if __name__ == "__main__":
    main()
