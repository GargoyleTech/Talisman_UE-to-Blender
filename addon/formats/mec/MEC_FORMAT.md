# Massive Environment (.umap / .ubulk) format reference

Everything confirmed about the binary layout used by the `MassiveEnvironment` format,
gathered from: matching the parser against ~1900 files across two game builds, a
RenderDoc capture of the running game (a full compute-shader dump plus the
base-pass pixel shader, with resource bindings and DXIL type declarations), and
static analysis of the game executable in Ghidra. `parser.py` implements
everything marked **used**; this document also records what's known but unused
(safe to leave alone, or worth exploring for an exporter) and what's still
**unknown**.

Status markers used throughout:

- **used** — read by `parser.py`, feeds the Blender import
- **confirmed** — its meaning is established (by shader source, cross-file
  statistics, or both), but the importer doesn't need it
- **redundant** — a second copy of a value stored elsewhere; both copies were
  checked and always agreed, in every file sampled
- **unknown** — value read and catalogued, meaning not established


## The two format eras

A 2026 game update changed three things about this format simultaneously.
Everything else — every offset, every count, every record layout — is
byte-for-byte identical between the two.

| | Pre-2026 | Post-2026 |
|---|---|---|
| Export property serialization | UE tagged properties | UE unversioned properties |
| `MassiveEnvironmentComponent0` property list size | 37 bytes | 6 bytes |
| Vertex tangent frame | 8 bytes/vertex, two `FPackedNormal` | 4 bytes/vertex, `R10G10B10A2_UNORM` |
| `FMeshletCullData` record size | 80 bytes | 68 bytes |

`thirteen[5]` is the running *offset* of the third buffer in the meshlet
chain: `meshlet_count * 96` pre-2026 (the two buffers in front of it are 16
and 80 bytes per meshlet) and `meshlet_count * 84` post-2026 (16 and 68 bytes
per meshlet). See [The meshlet buffer chain](#the-meshlet-buffer-chain).

The parser detects which era a file is in from the property-list format (see
below) and, independently, from each group's stated buffer byte sizes — it
never assumes one from the other, since in principle they could vary
independently (the update happened to change all three, not because they're
coupled).

## Container structure (`.umap`)

Standard UE4-style cooked package framing, unremarkable except where noted:

- Fixed header, then `name_table_offset`/`name_table_size_bytes` — a flat
  array of UE4-style length-prefixed strings (`byte b1, byte b2` then `b2`
  characters; `b1 != 0` means null-terminated within that count, `b1 == 0`
  means exactly `b2` bytes with no terminator).
- `export_table_offset` .. `import_table_end` — a flat table of 8-byte
  hex-string hashes, one per negative import reference. A reference `ref < 0`
  resolves to `import_hashes[-ref - 1]`.
- `export_list_offset` — pairs of `(index, type)` int32, `type == 1` marks a
  real export; some entries grow the list (`idx >= export_count`) rather than
  describing an export.
- Export table: 72-byte records per export, starting at `import_table_end`.
  Byte 8 is `int64 size`; byte 16 is `int32 type_idx` (index into the name
  table, giving the export's class name). Export payload offsets are
  **cumulative in append order** (the order exports appear in the export
  list), not sorted by index — get this wrong and every export after the
  first misaligns.
- `header_size + bulk_data_size = asset_data_offset`, the start of export
  payloads.

Property serialization is **file-wide**, not specific to this component —
every export switched formats together in the 2026 update.

## Locating the component

`seek_group_array()` finds the group array by its own trailing signature
rather than by decoding the property list in front of it:

```
int32 == 4                    (GROUP_ARRAY_MARKER, always 4)
int32 in [1, 4096]             (num_groups)
int32 == 51                    (GROUP_HEADER_TAG, the first group's hdr_a)
```

searched within 512 bytes of the export's start. This is deliberate: it makes
the parser blind to *how* the property list in front of it is encoded, so a
third property-serialization format wouldn't break it. It also means a
component with a placeholder/empty property list and `num_groups == 0` is
handled as a real case (no `.ubulk`, nothing to import) rather than an error.

### Property list, for reference

- **Tagged** (pre-2026, 37 bytes for this component): `int64 name_idx` +
  `int64 type_idx` + `int32 size` + `int32 pad` + type-specific payload +
  `int64 name_idx(None)` terminator. This component's one property is
  `StreamingProxy` (`ObjectProperty`, a 4-byte object reference).
- **Unversioned** (post-2026, 6 bytes): a `uint16` `FFragment` —
  `SkipNum:7, HasAnyZeroes:1, IsLast:1, ValueNum:7` — followed by `ValueNum`
  raw 4-byte values. For this component: fragment `0x0301`
  (`SkipNum=1, ValueNum=1, IsLast=true`) then the 4-byte object reference.

## Group header

One group = one **culling group**: a bindless-array slot on the GPU side, and
one contiguous block of the `.ubulk` on the file side. Groups tile the
`.ubulk` exactly with zero bytes of slack at either end (confirmed on every
file checked).

Fields are listed in read order. Sizes in bytes; `int32` unless noted.

| Field | Size | Status | Notes |
|---|---|---|---|
| `hdr_a` | 4 | used | always `51` |
| `hdr_b` | 32 | mixed | see [hdr_b](#hdr_b-32-bytes) below |
| `hdr_c` | 4 | used | this group's byte size within the `.ubulk` |
| `hdr_d` | 4 | redundant | always equals `hdr_c` |
| `ubulk_off` | 4 | used | this group's byte offset within the `.ubulk` |
| *(pad)* | 4 | confirmed | always `0` |
| `n_tex_primary` + `n_tex_primary` × int32 | 4 + 4n | used | **texture** ref array; negative entries are import refs. Every entry resolves to a texture asset, and `n_tex_primary == max(texture index in MaterialInfo) + 1`. No material asset is referenced anywhere in the file pair |
| `n_tex_secondary` + `n_tex_secondary` × int32 | 4 + 4n | used | continuation of the same array, appended to the first. Also textures. Non-empty in ~40% of groups — never assume it's empty |
| `bbox` | 24 | used | 6 floats, min then max. Centre offsets **control point positions**, not vertex positions (vertices stay group-local) |
| *(byte)* | 1 | confirmed | always `1` |
| `seven[0]` | 4 | confirmed | **identical to `hdr_b` byte 20**. A feature bitfield: bit 1 = secondary texture-ref array present, bit 2 = LoD hierarchy present, bit 3 = deformation buffers present, bit 5 = two UV channels (8-byte UV stride). Exact on 491/491 post-update groups. Bit 0 does **not** track material reconstruction: original source uassets with the same material-switch set (`Color_`, `Metallic_`, `Normal_`, `Roughness_`, `Occlusion_`, `Isotropy_`, `Coordinate0_`, `Standard_`) occur in both bit-0 states. It is therefore most likely an engine-side shader, culling, or batching flag; preserve it for round-tripping, but do not use it to choose material slots or material nodes. Bit 4 is strongly foliage-related: 63/64 set cases came from files named `*Grass*`; the exception is `2350-GOLDS_SQWonder_Terrain_Strip.umap` group 2, which contains foliage placed far out of bounds. |
| `seven[1]` | 4 | unknown | high-entropy, hash/ID-shaped stable content/source-group identifier candidate. 476 values over 491 post-update groups; all 15 repeats paired corresponding groups in Low/full or otherwise duplicated maps, while their `hdr_b` GUIDs remained distinct. It is not any 32-bit chunk of that GUID. |
| `seven[2]` | 4 | confirmed | expanded meshlet workload: for every control point, sum the `MeshInfo` meshlet count of every mesh type in its `PrimitiveInfo` range, then sum over control points. Exact on 491/491 post-update groups. |
| `seven[3]` | 4 | mixed | expanded node/mesh-instance workload candidate. The naive count of mesh types selected by every control point matches 475/491 post-update groups; the remaining 16 are larger, indicating an additional per-mesh fan-out not yet identified. **Ruled out**: texture-slot count. |
| `seven[4]` | 4 | redundant | always equals `n_tex_primary` |
| `seven[5]` | 4 | redundant | equals `n_tex_secondary` (verified 2872/2872 groups pre-update, 550/550 post) |
| `seven[6]` | 4 | redundant | always equals `hdr_c` |
| `meshlet_count` | 4 | used | number of `FMeshlet` records |
| `meshlets_offset` | 4 | used | byte offset (from `ubulk_off`) of the `FMeshlet` table |
| `thirteen[0]` | 4 | used | `FMeshlet` table byte size (`meshlet_count * 16`) — closes the first descriptor |
| `thirteen[1..12]` | 48 | used | four `(count, offset, byte_size)` descriptors — see [The meshlet buffer chain](#the-meshlet-buffer-chain) |
| `vi_cnt` | 4 | used | unique-vertex-index count |
| `vi_off` | 4 | used | byte offset (from `ubulk_off`) |
| *(pad)* | 4 | redundant | restates `vi_cnt * 4` (the buffer's own byte size) |
| `pt_cnt` | 4 | used | primitive-index count |
| `pt_off` | 4 | used | byte offset |
| *(pad)* | 4 | redundant | restates `pt_cnt * 4` |
| `position_float_count` | 4 | used | **float** count, not vertex count — `vert_cnt = this // 3` |
| `positions_offset` | 4 | used | byte offset |
| *(pad)* | 4 | redundant | restates `vert_cnt * 12` |
| *(pad)* | 4 | redundant | restates the **UV** buffer's own byte size (descriptors overlap by one field — see below) |
| `texcoords_offset` | 4 | used | byte offset |
| `texcoords_bytes` | 4 | used | this buffer's own size: `vert_cnt * 4` (1 channel) or `* 8` (2 channels) |
| *(pad)* | 4 | redundant | restates the **tangent** buffer's own byte size |
| `tangents_offset` | 4 | used | byte offset |
| `tangents_bytes` | 4 | used | own size: `vert_cnt * 8` (pre-2026) or `* 4` (post) |
| `blk60[0..14]` | 60 | mixed | see [blk60/blk20/blk40](#blk60-blk20-blk40) below |
| `blk20[0..4]` | 20 | mixed | ″ |
| `blk40[0..9]` | 40 | mixed | ″ |
| `control_point_count` | 4 | used | |
| `control_points_offset` | 4 | used | byte offset |
| *(size)* | 4 | redundant | `control_point_count * 32` — not always `0` |
| `cluster_count` | 4 | used | |
| `cluster_offset` | 4 | used | byte offset |
| *(size)* | 4 | redundant | `cluster_count * 144` — not always `0` |
| `mesh_type_count` | 4 | used | |
| `submesh_count` | 4 | used | |
| `mesh_infos_offset` | 4 | **used** | byte offset of the `FMassiveEnvironmentMeshInfo` table; the offset that closes the last gap in the `.ubulk` |
| `mesh_infos_bytes` | 4 | used | `mesh_type_count * 112` |
| `material_info_count` | 4 | used | always equals `mesh_type_count` |
| `material_infos_offset` | 4 | used | byte offset. Always the group's tail: `material_infos_offset + mesh_type_count*112 == hdr_c` |
| `thirteen2[0]` | 4 | redundant | `mesh_type_count * 112` (material-info table size) |
| `thirteen2[1,3,5,7,9,11,12]` | 28 | confirmed | always `0` — the block is `(value, pad)` pairs |
| `thirteen2[2]` | 4 | redundant | `FMeshletLODGroup` count (same as `thirteen[4]`) |
| `thirteen2[4]` | 4 | redundant | `meshlet_count` |
| `thirteen2[6]` | 4 | used | base-mip unique-vertex-index count — see [The base-mip subset](#the-base-mip-subset) |
| `thirteen2[8]` | 4 | used | base-mip primitive-index count |
| `thirteen2[10]` | 4 | used | base-mip vertex count |
| `trailing20` | 20 | mostly unknown | `[0..3]` always `0`. `[4]` ranges 0..10 and is non-zero only when the group has LoD hierarchy nodes, but 24/411 hierarchy-bearing groups still store 0. Across 491 post-update groups it did **not** equal node count, reconstructed tree depth, or maximum LoD count. |
| `mt_submesh_counts` | `mesh_type_count` × 4 | used | per-mesh-type submesh/LOD count, feeds the cumsum table below |
| submesh records | `submesh_count` × 64 | mixed | see [Submesh record](#submesh-record-64-bytes) |
| cumsum table | `(mesh_type_count*2-1)` × 4 | used | running total of submesh index per mesh type; final pair sums to `submesh_count` |

### The meshlet buffer chain

`meshlet_count`, `meshlets_offset` and `thirteen[0..12]` are not two known
fields plus thirteen mysteries — they are **five `(count, offset, byte_size)`
descriptors** in the same shape the rest of the header uses, describing five
buffers laid end to end:

| # | Buffer | count | offset | size | stride |
|---|---|---|---|---|---|
| 1 | `FMeshlet` | `meshlet_count` | `meshlets_offset` | `thirteen[0]` | 16 |
| 2 | `FMeshletCullData` | `thirteen[1]` | `thirteen[2]` | `thirteen[3]` | 80 pre-2026 / 68 post |
| 3 | `FMeshletLODGroup` | `thirteen[4]` | `thirteen[5]` | `thirteen[6]` | 64 |
| 4 | `MeshletGroupIndices` | `thirteen[7]` | `thirteen[8]` | `thirteen[9]` | 4 |
| 5 | `FMeshletLODHierarchyNode` | `thirteen[10]` | `thirteen[11]` | `thirteen[12]` | 416 |

The chain starts at `meshlets_offset` and its end lands exactly on `vi_off`.
Verified on **2872 groups / 918 files** pre-2026 and **550 groups** post-2026,
with zero exceptions.

`blk20[0..4]` is a second copy of those five byte sizes, in order.

### The base-mip subset

`thirteen2[6]`, `[8]`, `[10]` are the unique-vertex-index / primitive-index /
vertex counts of a **base-mip subset**, and `blk40[0..4]` restates its five
buffer byte sizes (`vi*4`, `pt*4`, `vert*12`, `vert*uv_stride`,
`vert*tangent_stride`).

That subset is the **coarsest LoD of every mesh type, physically packed at the
front** of the vi / pt / position buffers:

```
sum(vertex count of the last submesh of each mesh type) == thirteen2[10]
```

323/323 groups. This is the mesh mip-streaming residency block — the shaders
carry `RequestedMeshMipIndices` / `CurrentMeshMipIndices` buffers for it. A
"coarsest LoD only" import is therefore a contiguous prefix read.

### `hdr_b` (32 bytes)

```
[0:4]    always 0
[4:20]   16-byte FGuid, high entropy, unique per source asset
         (groups from the same source asset can share one)
[20]     1 byte - identical to seven[0] (see above); a feature bitfield whose
         bits 1, 2, 3 and 5 are now resolved
[21:28]  always 0
[28:32]  always 01 05 01 00 - looks like a version tag
```

### `blk60`, `blk20`, `blk40`

None of these are scratch. All three are structured:

- **`blk60`** — five more `(count, offset, byte_size)` descriptors, every one
  with stride 4. They only *looked* like "five separate copies of
  `control_points_offset`" because when all five counts are `0` the offsets all
  collapse to the same value (the start of the control-point block). In the
  groups that use them the five are distinct buffers. Self-consistent
  (count `0` ⇒ size `0`) on 323/323 groups; 114 non-empty descriptors seen,
  all stride 4.
- **`blk20[0..4]`** — the five byte sizes of the [meshlet
  chain](#the-meshlet-buffer-chain), in order. 2872/2872 groups.
- **`blk40[0..4]`** — the five byte sizes of the [base-mip
  subset](#the-base-mip-subset). 323/323. `blk40[8]` is the only other slot
  ever non-zero (35 of 323 groups); `blk40[5,6,7,9]` always `0`.

The `blk60` buffers are the **vertex deformation** system — see [Vertex
deformation](#vertex-deformation-deformcontext) for what each one is and how
it is addressed. Submesh record columns 9–14 give per-submesh `(first, count)`
ranges into the first three of them (their sums match the `blk60` counts
exactly), while the mesh shader addresses them per-cluster via the cluster
record; both descriptors coexist.

### Submesh record (64 bytes)

16 × int32 — six `(first, count)` pairs plus two scalars. Fully resolved:

```
col0        FMeshletLODGroup count for this submesh
col1, col2  first meshlet, meshlet count
col3, col4  first unique-vertex-index, count
col5, col6  first primitive index, count
col7, col8  first vertex, vertex count
col9..col14 three more (first, count) pairs, indexing the blk60 buffers.
            Zero unless the group uses them.
col15       FMeshletLODGroup index; 0 on the last record (terminator)
```

Note `col3` and `col7` are *different index spaces* — `col3` indexes
`UniqueVertexIndices` (`vi_cnt` entries), `col7` the position stream
(`vert_cnt` entries), and the two counts differ.

Confirmed by exact tiling, on 2872 groups pre-2026 and 550 post:

```
sum(col2) == meshlet_count      max(col3+col4) == vi_cnt
sum(col4) == vi_cnt             max(col5+col6) == pt_cnt
sum(col6) == pt_cnt             max(col7+col8) == vert_cnt
sum(col8) == vert_cnt
sum(col0) == FMeshletLODGroup count
sum(col10) / sum(col12) / sum(col14) == the three blk60 counts
```

None of these decode as floats, which is consistent — the LoD error
thresholds live in `FMassiveEnvironmentMeshInfo`, not here. `col15`'s exact
convention (first vs. exclusive-end of the LoD-group range) verifies as
exclusive-end in most groups but not all, so treat `col0` as solid and `col15`
as indicative.

## Per-record layouts (`.ubulk`)

All offsets below are `group.ubulk_off + <field>_offset + index * stride`.

### `FMeshlet` (16 bytes) — confirmed name and layout

```c
struct FMeshlet { int VertexCount, VertexOffset, PrimitiveCount, PrimitiveOffset; };
```

- `VertexCount` — **not read by this importer**, but confirmed read by the
  game's own mesh shader (feeds `SetMeshOutputCounts` directly). Range 3..128,
  mean ~59 — the standard mesh-shader 128-vertex meshlet cap.
- `VertexOffset` — used, base into `UniqueVertexIndices`.
- `PrimitiveCount` — used. Range 1..64 — the matching 64-primitive cap.
- `PrimitiveOffset` — used, base into the packed primitive-index buffer.

### Cluster record — `FMassiveEnvironmentPrimitiveInfo` (144 bytes)

Confirmed name: the culling compute shaders bind this exact table as
`StructuredBuffer<FMassiveEnvironmentPrimitiveInfo> PrimitiveInfosSRVs[]`
(stride 144, bindless space 3), indexed by the control point's cluster index.

```
[0:4]    int32   first mesh-type index this cluster draws (inclusive)
[4:8]    int32   last mesh-type index (inclusive)
[8:12]   int32   unknown - small values, and 0x7FFFFFFF (INT_MAX) in SQRound
[12:16]  int32   FLAGS bitfield, not "always 7" - 2, 5 and 7 all observed.
                 GenerateMassiveEnvironmentBatchedNodesCS tests bit 1 (0x2)
                 to choose between the LoD-hierarchy path and a direct path;
                 the groups with 0 hierarchy nodes are exactly the ones with
                 bit 1 clear.
[16:20]  int32   DeformContextA byte offset   } zero in groups without vertex
[20:24]  int32   DeformContextA byte size     } deformation - which is most of
[24:28]  int32   DeformContextB byte offset   } them. See Vertex deformation
[28:32]  int32   DeformContextB byte size     } below.
[32:36]  int32   DeformContextC byte offset   }
[36:40]  int32   DeformContextC byte size     }
[40:48]  -       always 0
[48:52]  int32   DeformContextA frame count; the mesh shader wraps the
                 animation index with max(1, this). Exactly
                 DeformContextA_size / 64 in every cluster checked.
[52:56]  int32   a second modulus, read the same way as [48:52]. Unresolved:
                 in SQRound group 1 (which has no deformation buffers) the
                 values 7906/162/1032 sum to `thirteen2[10]`, suggesting a
                 coarsest-LoD vertex count instead — the two readings can't
                 both be right for every group.
[56:92]  -       always 0
[92:96]  int32   repeats [0:4] (redundant)
[96:108] float3  bounds centre, local to the group. Exactly (min+max)/2,
                 confirmed on 2666 records across both builds
[108:112]float   bounding sphere radius. ~1.09x the longest half-axis,
                 ~0.85x the box half-diagonal - a real fitted sphere,
                 not a derived corner distance
[112:124]float3  bounds min
[124:128]float   per-primitive **animation speed** multiplier, not amplitude -
                 see the frame-index formula below. The disassembly shows it
                 multiplying the *time* term that produces the DeformContextA
                 frame index, never the offset itself. 1.0 in groups without
                 deformation.
[128:140]float3  bounds max (max >= min confirmed on all 2666 records)
[140:144]float   feeds a camera-distance falloff (`sat(1 - this * distance-term)`)
                 that IS multiplied into the final translation offset later in
                 the shader - so this one really is an amplitude-ish scale
                 (LOD/distance fade for the sway effect). 0 in groups without
                 deformation - not padding.
```

The bounding centre is rotated by the owning control point's quaternion at
runtime, the same rotation the mesh shader applies to vertex positions.

### Vertex deformation — `DeformContext`

The four `blk60` buffers are a **vertex animation system**. The base-pass mesh
shader binds them as `DeformContextASRVs` / `BSRVs` / `CSRVs` (space 9/10/11,
`ByteAddressBuffer`) and `DeformContextIndicesSRVs` (space 12,
`StructuredBuffer<int>`), one bindless slot per culling group. All four base
offsets come from the **cluster record**, not the submesh record.

| blk60 | bound as | indexed by | payload |
|---|---|---|---|
| `blk60[0..2]` | `DeformContextA` | `cluster[16] + frame*64` | per frame: **4 × (half4 translation, half4 quaternion)** — four sway transforms |
| `blk60[3..5]` | `DeformContextB` | `cluster[24] + (deformIndex << 2)` | per deform vertex: **ubyte4**, one 0–255 weight per transform |
| `blk60[6..8]` | `DeformContextC` | `cluster[32]`, four 8-byte loads | per cluster: 4 × half4, only `.xy` populated (±31-ish) — per-transform 2D constant, plausibly pivot/phase |
| `blk60[9..11]` | `DeformContextIndices` | vertex index | one `int32` per vertex; `-1` = this vertex is not deformed |

This is a wind-sway system: four animated "bones" per cluster, byte weights
per vertex. The mesh shader's flow: read `DeformContextIndices[vertexIndex]`;
if `-1`, branch straight past all deformation. Otherwise fetch the vertex's
`ubyte4` from `B` and unpack it (`& 255`, `>> 8`, `>> 16`, `>> 24`), compute a
floating frame index (below), sample `A` at that index wrapped by
`max(1, cluster[48])` — **twice**, at adjacent frames, keeping the fraction
for interpolation and feeding the second sample into the previous-frame
position for motion vectors — decode each transform's eight `half`s via
`f16tof32`, and fade the result by the `cluster[140]`-driven distance falloff.

**Frame index derivation** (confirmed identical in `MainInBasePass`,
`MainInPrePass` and `MainInShadowDepthBatched`, both captures, down to the
exact float32 literal in the LLVM IR — `fmul float %EnvironmentTime,
5.994006e+01`):

```
frameIndex = ControlPointIndex + View_EnvironmentTime * 59.9401 * cluster[124]
```

`59.9401` is exactly `60000/1001` — the NTSC "60 fps" rate — so
`DeformContextA` entries are spaced **1/59.94 real seconds apart**.
`cluster[124]` multiplies straight into this term, so it's a per-primitive
speed multiplier on top of the global 59.94 base rate — the importer
currently only applies the global rate, not this per-primitive factor, since
its typical range wasn't sampled this session. `View_EnvironmentTime` is real
elapsed level time (a `View`-cbuffer float, byte offset 2768, immediately
followed by `View_PreviousEnvironmentTime` — sampled a frame apart for the
motion-vector second sample). The `ControlPointIndex` term (the placing
control point's index, masked `& 0x3FFFFFFF` same as elsewhere, cast to
float) is added as a per-instance **phase offset** in frame units — it's why
identical mesh instances placed by different control points don't sway in
lockstep.

Payload facts from decoding SQRound group 0's regions directly: the
quaternions are near-identity (|xyz| ≤ 0.007, w = 1.0 exactly) with the
translation dominated by one axis cycling 0.007..2.49 over the 45 frames —
gentle sway, as expected. The four sub-records within a frame read like
phase-staggered taps of one curve. `B` weights are **not** normalized (row
sums range 0..255, all-zero rows exist), so they are independent per-transform
amplitudes, not skin weights.

Verified on SQRound group 0 (the only group in that file with deformation):

```
cluster A sizes 2880/3840/3840/1920  sum 12480 == blk60[2]   (A buffer size)
cluster B sizes 23200/24784/4464/2608 sum 55056 == blk60[5]
cluster C sizes 32/32/32/32           sum 128   == blk60[8]  (32 B per cluster)
A_size/64 == cluster[48] for all four clusters (45/60/60/30 frames)
DeformContextIndices count == vert_cnt (37875); 24118 are -1
```

What the 32 `half`s in an `A` record actually mean — offsets, rotations, or
something else — is still open, as is the payload of `B` and `C`.

### Control point record — `FMassiveEnvironmentControlPoint` (32 bytes)

```c
struct FMassiveEnvironmentControlPoint { int; float3 Position; float4 Quaternion; };
```

```
[0:4]    uint32  cluster index, masked with 0x3FFFFFFF - the top TWO bits are
                 reserved, not one. Both CullMassiveEnvironmentControlPointsCS
                 and GenerateMassiveEnvironmentBatchedNodesCS mask with
                 0x3FFFFFFF. Neither bit was set in any sampled file, so their
                 meaning is unknown, but 0x7FFFFFFF is wrong.
[4:16]   float3  Position, local to the group's bbox centre
[16:32]  float4  Quaternion, stored (x, y, z, w)
```

World position (from the mesh shader): `MassiveEnvironmentOrigin +
RenderDataPositions[cullingGroup] + controlPoint.Position + rotate(quat,
localVertexPosition)`. `MassiveEnvironmentOrigin` is a **per-continent**
offset supplied elsewhere at runtime, not per-file — deliberately not applied
by this importer (loading multiple continents into one Blender scene is rare
enough not to be worth the complexity).

### Material info record — `FMassiveEnvironmentMaterialInfo` (112 bytes)

One record per mesh type (`material_info_count == mesh_type_count`).

```
[0:56]    14 × int32   texture indices (import refs), -1 for unused slots
[56:112]  14 × float   matching texture's world-space size, 0 for unused slots
```

Index *i* in one half pairs with index *i* in the other. The game's own
streaming pass does, per slot:

```c
if (size[i] > 0)
    InterlockedUMax(RequestedTextureSizes[textureBase + index[i]], screenScale * size[i]);
```

so the float half drives **streaming mip selection**, not a draw or cull
distance. (It does correlate with a mesh's bounding radius, just because a
physically larger object needs a larger texture.)

The two validity tests are **exactly equivalent**: `index[i] == -1` ⟺
`size[i] <= 0` on 43,315/43,315 mesh types across both builds. Stopping at the
first `-1` is therefore not a compromise. The valid slots are also always a
**dense prefix** — no holes, same sample — so the count of valid slots doubles
as the array length.

Beware when reading this table with numpy: the record is 28 `int32`-sized
fields, but only the **first 14** are indices. Scanning all 28 for the `-1`
terminator runs into the float half, which is `-1` as an int32 only if its bits
are exactly `0xFFFFFFFF`, so a fully-populated record silently yields 28
entries instead of 14.

#### Slot layout

The 14 index slots are **positional with fixed meaning**, established from the
MEC base-pass pixel shader. It samples slots 0–7 with UV1 and slots 9–13 with
UV2, and never loads slots 5 or 8 at all:

```
layer 1 (UV1)   0 = BaseColor   1 = Metalness  2 = Normal  3 = Roughness
                4 = AO          5 = Alpha (never sampled)  6 = mask
                7 = _CM         layer 1's actual colour map
                8 = reserved
layer 2 (UV2)   9 = BaseColor  10 = Metalness 11 = Normal 12 = Roughness
               13 = AO
```

Layer 2 comes from `/Game/Environment/Tile/Texture/T_Tile_*` and is world-space
tiling — the asset names carry `_8m_` / `_16m_`.

Occupancy is only ever **7 or 14** valid slots (43,315 mesh types, both builds):
one layer, or a base layer plus a tiling detail layer. There is nothing in
between. In the 14-slot case slot 0 is a constant white and the colour lives in
slot 7 (706/710 post-update, 437/437 pre), and slot 8 is a constant white in
1147/1147.

**A "present" slot is not necessarily meaningful.** Unused slots are not left
at `-1`; the cooker writes explicit constant-texture refs with valid sizes:

```
/Game/Renderer/Texture/000000FF_BC4     constant black
/Game/Renderer/Texture/FFFFFFFF_BC4     constant white
/Game/Renderer/Texture/FFFFFFFF_sRGB    constant white, sRGB
```

#### Slot count is a per-group property

A group's UV channel count and its mesh types' slot count are the same fact
seen twice:

```
texcoords_bytes == vert_cnt * 4  ⟺  every mesh type in the group has  7 slots
texcoords_bytes == vert_cnt * 8  ⟺  every mesh type in the group has 14 slots
```

A biconditional with no exceptions on **1450 groups / 53,252 mesh types**
(random sample, 250 files per build; one further group failed the header
self-check and was excluded rather than counted either way). No group mixes the
two layouts — the `(1 channel, has 14-slot)` and `(2 channels, all 7-slot)`
cells are both empty, and `mixed == 0` in every sample. So the UV stride
predicts the material layout for a whole group, and vice versa; a parser can
use either as a consistency check on the other.

#### How the layers combine

From the same pixel shader, for reference when authoring materials — these are
render decisions rather than format, but they are only recoverable from the
shader:

```
albedo    = sRGB_decode( Overlay( base = sRGB(slot7),
                                  blend = sRGB(sat(slot9 * slot0)) ) )
metallic  = sat(slot1 + slot10)
roughness = sqrt(sat(slot3^2 + slot12^2))
AO        = m = slot4*slot13; n = min(slot4, slot13); t = m + 1 - n
            -> (1 - t^5)^5 * (m - n) + n
normal    = reoriented normal mapping of layer 2 onto layer 1, with layer 2
            first rotated into layer 1's tangent frame using screen-space UV
            derivatives
```

There is **no blend mask** — slot 8 is genuinely unread, and the layers combine
with these fixed operators. AO goes to its own GBuffer channel and is never
multiplied into albedo.

## Vertex streams (`.ubulk`)

All three streams are `vert_cnt` records, group-local, Y negated on import for
Blender's coordinate convention.

- **Positions** — `float3`, 12 bytes/vertex.
- **UVs** — `half2`, 4 bytes/vertex (1 channel) or 8 bytes (2 channels, second
  channel at `+4`). V is flipped (`1 - v`) on import. The channel count is
  determined by the group's material layout and vice versa — see [Slot count is
  a per-group property](#slot-count-is-a-per-group-property). The second channel
  is the UV set the tiling detail layer samples with.
- **Tangent frame** — 8 bytes/vertex pre-2026, 4 bytes post. See below.

### Tangent frame decode

**Pre-2026 (8 bytes)**: two `FPackedNormal`-shaped records, tangent then
normal. The normal's signed bytes sit at `[4:7]`, scaled by `1/128`.

**Post-2026 (4 bytes)**: a single `R10G10B10A2_UNORM` vertex attribute — the
DXGI format was confirmed present in the RenderDoc capture.

```
bits 0-9    u = px + py, UNORM: value/511.5 - 1
bits 10-19  v = py - px, same scale
bits 20-29  tangent rotation about the normal (unused by the importer)
bits 30-31  sign; bit 0 set means nz >= 0
```

`px, py` are an octahedral projection of the normal onto a square rotated 45°,
so `nx = (u-v)/2`, `ny = (u+v)/2`, `|nz| = 1 - |nx| - |ny|`. This is
algebraically identical to the game's own mesh shader math
(`nx = x-y, ny = x+y-1`, sign from `round(w*3) & 1` on the UNORM-decoded
channels) — confirmed by decompiling the albedo mesh shader, not just fitted
empirically. Median error against the pre-2026 encoding, measured on 226,912
matched vertices across a real update: **0.17°**.

Note the game also declares a `half4` (8-byte) container for the identical
four fields in some shader permutations — the stride can vary while the
decode does not; the parser reads the stride from the header rather than
assuming it from the format era.

## Redundancy table

Every value the format stores more than once. An exporter must keep all
copies of each consistent or the file will be internally contradictory (never
observed in the wild, so unclear how the game would react to a mismatch):

| Value | Stored at |
|---|---|
| `hdr_c` (this group's ubulk byte size) | `hdr_c`, `hdr_d`, `seven[6]` |
| `seven[0]` | `seven[0]`, `hdr_b` byte 20 |
| `n_tex_primary` | texture-ref count, `seven[4]` |
| `n_tex_secondary` | second texture-ref count, `seven[5]` |
| `meshlet_count` | `thirteen[1]`, `thirteen[7]`, `thirteen2[4]` |
| `meshlet_count * 16` (`FMeshlet` table size) | `thirteen[0]`, `thirteen[2]`, `blk20[0]` |
| `FMeshletCullData` size | `thirteen[3]`, `blk20[1]` |
| `FMeshletLODGroup` size | `thirteen[6]`, `blk20[2]` |
| `FMeshletLODGroup` count | `thirteen[4]`, `thirteen2[2]`, `sum(submesh col0)` |
| `MeshletGroupIndices` size | `thirteen[9]`, `blk20[3]` |
| `FMeshletLODHierarchyNode` size | `thirteen[12]`, `blk20[4]` |
| base-mip buffer sizes | `blk40[0..4]`, derivable from `thirteen2[6,8,10]` |
| `vi_cnt * 4` (vi buffer size) | the pad after `vi_off` |
| `pt_cnt * 4` (pt buffer size) | the pad after `pt_off` |
| `vert_cnt * 12` (positions size) | the pad after `positions_offset` |
| UV buffer's own size | restated in the pad *before* `texcoords_offset` (descriptors overlap by one field) |
| tangent buffer's own size | restated in the pad *before* `tangents_offset` |
| `mesh_type_count * 112` | `mesh_infos_bytes`, `thirteen2[0]` (two *different* 112-byte tables of the same length — MeshInfo and MaterialInfo) |
| `control_point_count * 32` | the size field after `control_points_offset` |
| `cluster_count * 144` | the size field after `cluster_offset` |

## Fields confirmed always zero

Safe candidates for an exporter to leave empty:

- The pad after `ubulk_off`
- `thirteen2[1,3,5,7,9,11,12]`
- `blk40[5,6,7,9]`
- Submesh record columns 9–14 — **only** in groups that don't use the `blk60`
  buffers; they are real `(first, count)` pairs otherwise
- Cluster record bytes `[16:52]`, `[56:92]`, `[140:144]`
- `hdr_b` bytes `[0:4]` and `[21:28]`

The fields after `control_points_offset` and `cluster_offset` are
`count * 32` and `count * 144`, not zero — do not leave these empty. The
field right after `submesh_count` is `mesh_infos_offset`; writing zeros there
would produce a file whose `MeshInfo` table is unreachable.

## Structures in the file

These five structs are all physically present in the file pair, at offsets
inside the group header and the meshlet buffer chain.

Their DXIL type declarations, from the compute shaders:

```c
struct FMeshletCullData { float4; float4; float; float3; float; float3; int; };
// 80 bytes pre-2026, 68 since. Per meshlet. In the file - buffer 2 of the
// meshlet chain. First float4 is a bounding centre+radius, rotated by the
// control point quaternion the same way a vertex is.

struct FMeshletLODGroup { int x4; float4 x3; };
// 64 bytes. In the file - buffer 3 of the chain. See below.

struct FMeshletLODHierarchyNode { float4[8]; float4[8]; float4[8]; int[8]; };
// 416 bytes, 8-ary tree. In the file - buffer 5 of the chain. Child index
// high bit = leaf flag, -1 = empty slot.

struct FMassiveEnvironmentMeshInfo { int x6; int[2]; float4; float[16]; };
// 112 bytes, one per mesh type. In the file at mesh_infos_offset.

struct FMassiveEnvironmentPrimitiveInfo { ... };
// 144 bytes. In the file - this is the cluster record.
```

`MeshletGroupIndices` (stride 4, buffer 4 of the chain) is a plain `int` buffer
and is also in the file. It holds a permutation of meshlet indices, not group
indices, despite the name.

These structs carry no `Z_Construct_UScriptStruct` UE property reflection,
which is why only their shader-resource use is visible.

### `FMassiveEnvironmentMeshInfo` (112 bytes, one per mesh type)

```
[0:4]    int     mesh type index (self)
[4:8]    int     first meshlet        [8:12]  int  meshlet count
[12:16]  int     LoD hierarchy root node index << 16, low bits a flag/count
                 (0 for every mesh type in groups with no hierarchy nodes)
[16:20]  int     first submesh        [20:24] int  submesh (LoD) count
                 - matches the cumsum table exactly
[24:32]  int[2]  always 0
[32:48]  float4  bounding sphere: centre + radius, group-local
[48:112] float[16] per-LoD error threshold, LOD0 = 0, unused entries 0
```

The `float[16]` is the runtime LoD metric: the shader indexes it at
`(lod << 2) + 48` in a descending loop, picking the LoD where
`error * scale < threshold`. Cross-confirmed independently — the same values
appear as the LoD error interval in `FMeshletLODGroup`'s third `float4`.

### `FMeshletLODGroup` (64 bytes)

```
[0:4]    int     first meshlet        [4:8]   int  meshlet count
[8:16]   int x2  the previous (finer) LoD group's (first, count)
[16:32]  float4  bounding sphere of this group
[32:48]  float4  the parent group's bounding sphere
[48:64]  float4  .z / .w = this group's LoD error interval (min, max);
                 .z is -1 for LOD0. Matches MeshInfo's float[16].
```

`sum(meshlet count)` over the table equals `meshlet_count` exactly, in every
group checked.

## Shader-side bindings

One bindless descriptor array per culling group, so the group index doubles as
the array slot. Compute passes (`space` in `register(t0, spaceN)`):

| space | binding | struct / stride |
|---|---|---|
| 2 | `ControlPointsSRVs` | `FMassiveEnvironmentControlPoint`, 32 |
| 3 | `PrimitiveInfosSRVs` | `FMassiveEnvironmentPrimitiveInfo`, 144 |
| 4 | `MeshInfosSRVs` | `FMassiveEnvironmentMeshInfo`, 112 |
| 5 | `MaterialInfosSRVs` | `FMassiveEnvironmentMaterialInfo`, 112 |
| 6 | `CurrentMeshMipIndicesSRVs` | `int` (runtime state, not in file) |
| 7 | `CullDataSRVs` | `FMeshletCullData`, 80 / 68 |
| 8 | `MeshletLODGroupsSRVs` | `FMeshletLODGroup`, 64 |
| 9 | `MeshletGroupIndicesSRVs` | `int`, 4 |
| 10 | `MeshletLODHierarchyNodesSRVs` | `FMeshletLODHierarchyNode`, 416 |

The base-pass pixel shader uses different spaces: `MaterialTextures[]` at
space 21, `MaterialInfosSRVs[]` at space 22.

`cbuffer MassiveEnvironmentCullingGroups` is
`RenderDataCounters[128]` (int4; `.z` is the group's alpha-test texture index
— see the slot-5 note under Open questions), `TextureOffsets[128]` (int4),
`RenderDataPositions[128]` (float3), `RenderDataLODParameters[128]` (float4) —
so **128 groups per pass**. The batched-node packing gives the culling group
index only 8 bits (`node.y >> 24`, control point index in the low 24), a hard
ceiling of 256 groups.

## Format coverage

- **By bytes** in the `.ubulk`: **100%** accounted for, both builds. Groups tile
  the `.ubulk` exactly, and within a group the meshlet chain, the four
  geometry streams, control points, cluster/`PrimitiveInfo`, `MeshInfo` and
  `MaterialInfo` tile it with no gaps.
- **By group-header int32 slots**: `seven[2]` is resolved and `seven[0]` is a
  mostly resolved feature bitfield. Remaining work is `seven[0]` bits 0 and 4,
  `seven[1]`, the extra fan-out represented by `seven[3]`, `trailing20[4]`, and
  the purpose (rather than value pattern) of always-zero `trailing20[0..3]`.
  `hdr_b`'s GUID is identified but unused.
- **By record**: control-point, `FMeshlet`, `MaterialInfo`, `MeshInfo`,
  `FMeshletLODGroup` and the submesh record are ~100% resolved; the cluster
  record has two unknown int32s; `FMeshletCullData` and
  `FMeshletLODHierarchyNode` have confirmed layouts but partly unidentified
  field meanings.
- **Verification scale**: 2872 groups / 918 files pre-2026 and 550 groups
  post-2026 for the header and chain invariants; 43,315 mesh types across both
  builds for the `MaterialInfo` claims.

## Open questions / active work

- `seven[0]` bit 0's exact engine meaning. It does not encode the material
  switch set used by the source uassets; identical switch sets occur in both
  bit-0 states. Treat it as an engine-side shader/culling/batching flag and
  preserve it, but do not use it for material reconstruction. Bit 4 is a
  foliage-specialisation candidate (63/64 set cases are in `*Grass*` files);
  the SQWonder group-2 out-of-bounds foliage explains the lone filename
  exception.
- `seven[1]` — stable content/source-group ID candidate; its generating hash or
  source field remains unknown.
- `seven[3]` — probably the batched-node workload paired with `seven[2]`'s
  expanded meshlet workload. A simple expanded mesh-instance count explains
  475/491 groups; identify what creates the extra fan-out in the remaining 16.
- `trailing20[0..3]` (always `0`); `trailing20[4]` is non-zero only in
  hierarchy-bearing groups, but is not node count, tree depth, or max LoD count.
- `DeformContextC`'s exact meaning (4 × half2 per cluster — pivot? phase?) and
  the interpolation weighting between `A`'s four phase-staggered sub-records.
  The buffer shapes, addressing and unpack math are all resolved.
- Cluster record `[8:12]`, and `[52:56]` (two conflicting readings — see the
  cluster record notes).
- The two reserved high bits of the control point's cluster index — masked off
  by the shaders, never set in any sampled file.
- `FMassiveEnvironmentMeshInfo` `[12:16]`'s low 16 bits (the hierarchy root
  index occupies the high 16).
- Whether slot 5 (alpha) is ever sampled. Five base-pass PS permutations from
  three captures all skip it. A **masked MEC path does exist** — a prepass PS
  (`MainInPrePass`, hash `acc63498`, present in all three captures) samples an alpha
  texture and `discard`s against spatiotemporal blue noise (stochastic alpha
  test, resolved by TAA) — but its texture index comes from the **runtime
  cbuffer**, `RenderDataCounters[group].z`, packed by the mesh shader into an
  interpolant's high 12 bits (`(alphaTex << 20) | visibilityID`). One alpha
  texture per culling group, and still no shader reads slot 5. Slot 6 *is*
  sampled, in every permutation including single-layer ones: one channel,
  written straight to a GBuffer target (`SV_Target4.z` in the rock shader),
  identity unknown.
- How the per-group alpha-texture index in `RenderDataCounters[group].z` is
  populated from file data — `seven[2]` is now ruled out because it is the
  expanded meshlet workload; plausible candidates include `seven[1]`, the
  unresolved part of `seven[3]`, and the remaining bitfield/trailing fields.
  Field-injection tests could target them
  with a specific prediction: corrupting the right one should break foliage
  alpha cutout but nothing else.
- **In progress**: live field-injection testing — corrupting one unknown
  field at a time in a copy of a real map and observing the effect in-game
  (crash / visual change / no change). See `C:\tmp\sqround test\` for the
  current batch and its README for what each test targets.