"""Background Blender fixture: regions, metadata, cycle/dedup and retries."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from addon.formats.ue_map import loading_regions as regions
from addon.formats.ue_map.streaming import StreamingMapQueue

bpy.ops.preferences.addon_enable(module="addon")
queue = StreamingMapQueue(["End/Content/Root.umap"], ["End/Content/Root.umap", "End/Content/A.umap", "End/Content/B.umap"], content_root="End/Content")
assert queue.resolve("World'/Game/A.A'") == "End/Content/A.umap"
entries = [{"Type": "LevelStreamingDynamic", "Properties": {"WorldAsset": {"AssetPathName": "/Game/B.B"}}}]
probe = {"streamingVolumes": [{"name": "Region", "boundsWorldMin": [100, 200, 300], "boundsWorldMax": [500, 600, 700],
         "properties": {"StreamingLevels": [{"AssetPathName": "/Game/A.A"}, {"AssetPathName": "/Game/B.B"}]}}]}
records = regions.region_records(queue, entries, probe)
assert len(records) == 1 and len(records[0]["paths"]) == 2
operator = SimpleNamespace(bl_idname="import_scene.sqex_generic_unreal_umap", recursive_import=True,
                           defer_streaming_maps=True, scale_factor=0.01, cue4parse_profile="fixture", import_models=False)
session = SimpleNamespace(cache_namespace="fixture-source", streaming_probe=lambda path: probe)
try:
    regions.validate_source(SimpleNamespace(expected_streaming_source="different-source"), session)
    raise AssertionError("Changed source must be rejected")
except ValueError:
    pass
count = regions.create_regions(bpy.context, operator, session, queue, queue.paths[0], entries)
assert count == 1 and queue.paths == ["End/Content/Root.umap"]
obj = next(o for o in bpy.context.scene.objects if o.get("ue_loading_region_maps"))
assert obj.type == "MESH" and len(obj.data.vertices) == 8 and len(obj.data.edges) == 12 and not obj.data.polygons
assert tuple(round(v, 5) for v in obj.location) == (3, -4, 5)
assert obj.hide_render and obj.show_in_front and obj["ue_loading_region_bounds_known"]
assert regions.create_regions(bpy.context, operator, session, queue, queue.paths[0], entries) == 0
options = json.loads(obj["ue_loading_region_options"])
assert options["cue4parse_profile"] == "fixture" and "aes_key" not in options
calls = []
def load(*args, **kwargs):
    calls.append(kwargs)
    if kwargs["virtual_path"].endswith("B.umap") and len(calls) == 2:
        provisional = regions._loaded(bpy.context.scene)
        provisional.add(regions._map_key("fixture-source", 0.01, kwargs["virtual_path"]))
        bpy.context.scene["ue_loaded_streaming_maps"] = json.dumps(sorted(provisional))
        return {"CANCELLED"}
    return {"FINISHED"}
assert regions.load_regions(bpy.context, [obj], run_import=load)[:2] == (1, 0)
assert obj["ue_loading_region_state"] == "FAILED"
assert regions.load_regions(bpy.context, [obj], run_import=load)[:2] == (1, 1)
assert obj["ue_loading_region_state"] == "LOADED"
assert regions.load_regions(bpy.context, [obj], run_import=load)[:2] == (0, 2)
assert regions.load_regions(bpy.context, [obj], force=True, run_import=load)[:2] == (2, 0)
# Metadata stays usable after reopening a blend file.
path = Path(__file__).resolve().parents[1] / ".local/loading-region-fixture.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(path))
bpy.ops.wm.open_mainfile(filepath=str(path))
restored = next(o for o in bpy.context.scene.objects if o.get("ue_loading_region_maps"))
assert json.loads(restored["ue_loading_region_maps"]) == ["End/Content/A.umap", "End/Content/B.umap"]
assert regions.load_regions(bpy.context, [restored], run_import=load)[:2] == (0, 2)
print("LOADING_REGIONS_OK", flush=True)
