# Square Enix instanced meshes

`InstancedStaticMeshComponent` and `HierarchicalInstancedStaticMeshComponent`
now reach the same instancing path as foliage in the SQEX map importers.
They retain their original `SourceType` for inspection. Existing raw JSON
entries using either native class name are accepted by the Blender importer too.

The title whitelist already included these classes, but emitted their original
names. Blender only handled the normalized foliage name, so these placements
were skipped. Native instance data already worked for Rebirth and Crisis Core.
Remake and the KH titles also needed their older cooked matrix arrays read.

## Legacy cooked data

Observed Remake/KH ISM exports end with an explicitly framed array of 80-byte
records: a 64-byte affine matrix followed by four render-side floats. These
ordinary ISMs omit `NumBuiltInstances`. The fallback infers a count only when
the bulk stride/count framing exactly fills the remaining export. HISM/foliage
arrays use their explicit authored count and may have additional native data
after the array. Conventional 64-byte matrices are also accepted.

The decoder validates payload bounds and every matrix, preserves valid zero
scale, and rejects ambiguous layouts. It does not substitute one rigid mesh
when an array is empty or cannot be decoded. Runtime density/culling, cluster
management and construction scripts are not executed.

## Placement and hierarchy

Instance points and rotations/scales remain local to the component. The
component transform lives on the Geometry Nodes object, so its parent/socket
hierarchy and subsequent edits apply once. This also preserves nonuniform
component scale combined with rotated instances instead of decomposing the
combined transform into each point. Source geometry is shared.

## Validation on 24 October 2026

The bridge probe covered 20 installed maps. The following counts include only
the two newly connected native component classes; existing foliage placements
were checked separately for regressions.

| Title | Maps probed | ISM/HISM transforms exported after the fix |
|---|---:|---:|
| Final Fantasy VII Rebirth | 2 | 2,390 |
| Final Fantasy VII Remake | 4 | 2,344 |
| Crisis Core Reunion | 4 | 2,090 |
| Kingdom Hearts III | 6 | 7,586 |
| Kingdom Hearts 0.2 | 4 | 19,102 |
| Total | 20 | 33,512 |

Blender 5.1.2 additionally imported 21 selected native components across seven
maps, using real mesh assets and 1,466 placements. Counts, finite point data,
original class identity, parent chains and sampled world matrices passed.
These are representative imports, not complete-scene validation of all maps.

`InstanceTests` covers framing, both strides, corrupted interior records,
overflow/truncation, ambiguity and zero scale. The Blender fixture covers raw
and normalized ISM/HISM/foliage names, deferred parents, negative/nonuniform
scale, shared geometry and empty arrays. Existing generic UMAP and bulk
transform regression assertions also passed.

Private inputs and detailed results are in `.local/sqex-instancing/`.
No game files or release-version metadata were changed.
