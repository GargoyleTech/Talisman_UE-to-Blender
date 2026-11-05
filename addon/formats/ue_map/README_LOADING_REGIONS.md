# On-demand recursive map loading

In a package UMAP importer, enable **Recursively Import Streaming Levels** and
**Create loading cells (load maps on demand)**. The selected map imports normally;
referenced maps become selectable region objects instead of importing immediately.
This applies to the generic, conventional-title and Rebirth package importers.
It does not run a background proximity loader or import every descendant up front.

Select one or more region objects and use **Object > Talisman > Load Selected Map
Regions**. Each associated map imports once, using the saved parent import options,
and creates region objects for its own immediate sublevels. The Python
`loading_regions.load_regions` backend is independent of menu placement so a later
sidebar can call the same implementation.

Rebirth `EndStreamingVolume` and stock `LevelStreamingVolume` brush bounds are
shown as wireframe AABBs, excluded from rendering. Unbounded level references are
labelled **Map reference; bounds unavailable** and shown as cube Empty markers
near the origin. These are reference markers, not inferred spatial boundaries.
Disabled and editor-only volumes are excluded. This is not a World Partition
runtime-hash/HLOD/Data Layer selection implementation.

Custom object properties retain:

- `ue_loading_region_maps` and `ue_loading_region_references`: mounted map paths
  and original references, as JSON arrays.
- `ue_loading_region_parent_map`, `ue_loading_region_bounds_known` and
  `ue_loading_region_bounds_ue`: source map and optional authored world bounds.
- `ue_loading_region_importer`, `ue_loading_region_options` and
  `ue_loading_region_source`: importer, import settings and a source fingerprint.
- `ue_loading_region_state`: UNLOADED, LOADING, LOADED or FAILED.

No AES keys or installation paths are copied into region properties. Loading
uses the current preferences and rejects a changed source fingerprint. Reimport
the parent after changing its game profile/source settings. Region properties
and the scene's loaded-map registry survive saving/reopening the blend file.
Failed requests remain retryable. Overlapping regions and cyclic map references
do not duplicate already loaded maps.

**Reload already loaded maps** in the operator's Adjust Last Operation settings
explicitly bypasses that registry. It adds another import and retains existing
objects. Use it if previously imported map objects were manually removed: the
registry does not monitor arbitrary object deletion. Loading is additive; there
is no automatic unload operation. Moving a region object does not move the
authored map placement or change its source bounds.

The region geometry is a world-space bounding box, not the exact convex streaming
brush or a promise of gameplay activation state. Rebirth streaming target rules
and state variants are preserved as authored map associations; select the wanted
regions deliberately rather than loading all variants together.

## Validation

`bridge/blender_loading_regions_test.py` covers bounds, stored options, source
changes, failures, duplicate requests and blend-file persistence. The real-game
test `bridge/blender_rebirth_loading_regions_game_test.py` imports Rebirth's East
root without geometry and checks that only its parent is registered as loaded.
It then uses the actual Object-menu operator to load a light sublevel and checks
that a repeated request does not duplicate objects. Use an isolated Blender
configuration and pass the ignored private game configuration to the game test.
