# Rebirth generated collision

Enable **Import AutoGenCollision Maps** in the add-on's **Rebirth** preferences.
**Import Cooked Collision Geometry**, enabled by default, imports the supported
native surfaces as editable meshes in each map's `_Collision` collection. It
requires **Import models**. Meshes use wire display and are hidden from renders.
Disable the geometry preference to use the original BodySetup cube previews.

## Why the first cubes missed the surfaces

The `.umap` files place `CollisionAssetComponent`s. Each component references
a separate `CollisionAsset` under `/Game/Environment/Collision/AutoGenerate/`.
Some assets also reference a `BodySetup`; its `AggGeom` provided the first
preview's overall bounds. That single bounding cube does not reproduce its
individual hulls or any native triangle mesh.

The significant missing data follows the CollisionAsset's ordinary UObject
properties. CUE4Parse's generic UObject reader did not retain this native
payload. Sampled `Height_IK_*` and `Height_TRN_*` assets have no BodySetup at all:
their collision lives in cooked heightfield records in that payload. They were
therefore completely absent from the first implementation.

The bridge now registers a Rebirth-only CollisionAsset reader and preserves its
native stream. It decodes the recognized records without extracting MEC/render
geometry or depending on a separate PhysX installation.

## Observed cooked layouts

These are **Rebirth's aligned layouts**, identified in actual package bytes.
They are not interchangeable with a stock sequential PhysX cooking stream.
The decoder checks record headers, supported versions, counts, finite values,
buffer boundaries and index ranges. Unknown or malformed records produce
diagnostics; later supported records can still import.

| Record | Observed version | Imported geometry |
|---|---|---|
| `NXS\x01 HFHF` | 1 | Signed-height grid with authored diagonal splits and independent per-triangle material/hole flags. |
| `NXS\x01 MESH` | 15 | Native vertices and triangles, accepting 8-, 16- or 32-bit indices and optional per-triangle material indices. |
| `NXS\x01 CVXM`, `ICE\x01 CLHL` | 13, 9 | Individual cooked convex hulls, reconstructed from polygon descriptors, native vertices and byte-sized polygon references. |

The [PhysX heightfield sample specification](https://nvidiagameworks.github.io/PhysX/4.1/documentation/physxapi/files/structPxHeightFieldSample.html)
defines signed 16-bit heights, material/tessellation bits and the hole material.
The [heightfield reader](https://github.com/NVIDIAGameWorks/PhysX/blob/4.1/physx/source/geomutils/src/hf/GuHeightField.cpp)
and [convex reader](https://github.com/NVIDIAGameWorks/PhysX/blob/4.1/physx/source/geomutils/src/convex/GuConvexMesh.cpp)
provide the reference record fields. The Rebirth-specific packing below was
established from local game data rather than assumed from those stock readers.

### Heightfields

The scalar header ends at byte 86 relative to the `NXS` header. Samples begin
at byte 96 after alignment padding. Each sample is four bytes: signed height,
material 0 with the tessellation bit, and material 1 with a reserved bit.
Material 127 is a hole; the two triangles are tested independently. The high
bit selects the authored diagonal, rather than an importer-selected split.

Rebirth asset-local coordinates are `(row, column, signed_height / 128)`.
The 1/128 height units exactly reproduced the serialized local bounds for all
20 sampled 512 × 512 heightfields. Authored component location, rotation and
scale, plus the map's coordinate scale/Y reflection, are applied separately.
Only vertices used by non-hole triangles are retained. Empty tiles create no
phantom grid, and omitted cells are not filled or decimated.

### Triangle meshes and convex hulls

Triangle vertices begin at byte 32; index and material arrays begin at their
next 16-byte boundaries. Triangle indices and materials are read from the
cooked collision asset, independently of the game's visible render mesh.

Convex descriptors begin at byte 48. Each 20-byte descriptor contains a face
plane, a reference offset and a vertex count. The bulk buffer stores polygon
descriptors before vertices, then adjacency tables and polygon references.
The importer triangulates these actual hull faces. It does not replace them
with boxes or guess a new convex hull from an unordered point set. BodySetup
element transforms and serialized `SQEX_InstancedTransforms` are retained;
malformed records do not shift subsequent element/transform indices.

## Blender data and current limits

One mesh datablock is shared by repeated placements of a collision asset in a
batch. A separate transform helper preserves the component frame and attachment
chain. Mesh face attributes `ue_collision_material_index` and
`ue_collision_shape_index` retain the cooked material and shape identifiers.
Object/data custom properties retain source paths, geometry kinds, part
descriptions, physical-material reference tables and decode warnings; component BodyInstance settings are retained
on the object as JSON.

These are authored collision surfaces. The importer does not simulate the
game's collision-channel filtering, IK queries, navigation, streaming state,
contact offsets or physics. Multiple named collision roles can overlap.
Only the explicitly listed record variants are supported. Other layouts are
reported, and an available BodySetup cube remains a clearly labeled bounds
fallback. Some assets contain neither supported cooked records nor retained
simple geometry. No replacement fine surface is invented for them.

## Validation

The research sample covered 30 maps and 227 unique CollisionAssets: 20
heightfield assets, 18 triangle-mesh assets, 152 convex-hull assets and 37
assets without recognized cooked records. All 11,718 recognized records decoded
without errors, producing 5,559,074 triangles. Cooked hull counts matched each
BodySetup's convex-element count throughout this sample. This is a sample of
the installed game, not a claim that every collision asset was audited.

The real Blender operator imported 11 meshes / 364,186 triangles across three
maps spanning all supported record types, with exact binary-stream coordinates,
topology, face attributes, placement checks, no hole faces and no bounds
fallbacks. Separate Blender 4.5/5.1 fixtures verify mesh sharing, wire display,
nonuniform component scaling and the optional bounds path.

`dotnet run --project bridge/CollisionTests -c Release` checks synthetic signed
heights, both diagonals, per-triangle holes/material bits, index widths, convex
faces, partial/unknown records and malformed input. No game content is included
in these tests. `bridge/blender_rebirth_collision_geometry_game_test.py` accepts
`GAME_ROOT OODLE_DLL USMAP [REPORT_JSON]` after Blender's `--` separator.
