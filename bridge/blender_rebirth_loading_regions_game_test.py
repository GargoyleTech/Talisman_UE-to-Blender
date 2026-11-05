"""Real Rebirth deferred parent import; private config path is never printed."""
import json
import os
from pathlib import Path
import sys
import tempfile

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
temp = ROOT / ".local/loading-region-game-temp"
temp.mkdir(exist_ok=True)
tempfile.tempdir = str(temp)
from addon.formats.ue_map import loading_regions
from addon.games.rebirth.importers import packages

config = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text())["rebirth"]
bpy.ops.preferences.addon_enable(module="addon")
prefs = bpy.context.preferences.addons["addon"].preferences
prefs.rebirth_install_root = config["root"]
prefs.rebirth_usmap_path = config["usmap"]
prefs.oodle_dll = config["oodle"]
for obj in list(bpy.context.scene.objects):
    bpy.data.objects.remove(obj, do_unlink=True)
root = "End/Content/Level/Game/Field/1000-EASTC/1000-EASTC.umap"
result = bpy.ops.import_scene.ff7r_rebirth_mec_game_packages("EXEC_DEFAULT", virtual_path=root,
    recursive_import=True, defer_streaming_maps=True, import_models=False, import_textures=False,
    import_helpers=False, import_cameras=False, import_lights=False, import_point_lights=False,
    import_spot_lights=False, import_rect_lights=False, import_directional_lights=False,
    import_skylights=False, import_height_fog=False, import_light_probes=False)
assert result == {"FINISHED"}, result
cells = [o for o in bpy.context.scene.objects if o.get("ue_loading_region_maps")]
assert cells and any(o["ue_loading_region_bounds_known"] for o in cells)
assert all(o["ue_loading_region_parent_map"] == root for o in cells)
assert all(o.hide_render for o in cells)
assert all(o.get("ue_loading_region_maps") or o.type == "EMPTY" for o in bpy.context.scene.objects)
report = {"root": root, "regions": len(cells), "bounded": sum(bool(o["ue_loading_region_bounds_known"]) for o in cells),
          "associatedMaps": sorted({p for o in cells for p in json.loads(o["ue_loading_region_maps"])}),
          "loadedRegistryCount": len(json.loads(bpy.context.scene["ue_loaded_streaming_maps"]))}
assert report["loadedRegistryCount"] == 1, "Only the selected parent map may be marked loaded"
# Exercise the real Object-menu operator against one associated light sublevel.
cell = next(o for o in cells if len(json.loads(o["ue_loading_region_maps"])) == 1 and
            "TinyBronco_Light" in o["ue_loading_region_maps"])
options = json.loads(cell["ue_loading_region_options"])
options.update(import_lights=True, import_point_lights=True, import_spot_lights=True,
               import_rect_lights=True, import_directional_lights=True)
cell["ue_loading_region_options"] = json.dumps(options)
bpy.ops.object.select_all(action="DESELECT")
cell.select_set(True)
bpy.context.view_layer.objects.active = cell
assert bpy.ops.object.talisman_load_map_regions() == {"FINISHED"}
assert cell["ue_loading_region_state"] == "LOADED"
assert any(o.type == "LIGHT" for o in bpy.context.scene.objects)
count = len(bpy.context.scene.objects)
bpy.ops.object.select_all(action="DESELECT")
cell.select_set(True)
bpy.context.view_layer.objects.active = cell
assert bpy.ops.object.talisman_load_map_regions() == {"FINISHED"}
assert len(bpy.context.scene.objects) == count, "Repeated loading must not duplicate sublevel objects"
report["clickedMap"] = json.loads(cell["ue_loading_region_maps"])[0]
report["clickedLightCount"] = sum(o.type == "LIGHT" for o in bpy.context.scene.objects)
(ROOT / ".local/rebirth-loading-regions-report.json").write_text(json.dumps(report, indent=2))
print("REBIRTH_DEFERRED_REGIONS_OK", report["regions"], report["bounded"], len(report["associatedMaps"]), flush=True)
