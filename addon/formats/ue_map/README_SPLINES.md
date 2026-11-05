# Authored spline paths

All package UMAP imports, including SQEX titles, have an independent **Import splines** switch
(enabled by default). It works with **Import models** disabled and follows the
same selected maps and recursive streaming-level queue. Curves are placed in
each map's `_Splines` collection, under that map's origin.

`SplineComponent` and native subclasses whose names end in `SplineComponent`
(including Hi-Fi Rush's `TngSplineComponent`) become editable 3D Bezier curves.
Their component transforms, parent attachments, input points, cooked arrive/leave
tangents, nonuniform input keys and closed loops are retained. Curve handles are
free handles: Blender must not recalculate Unreal's cooked auto tangents.
Blender path animation is disabled so attached spans inherit only the authored
component transform, without an extra offset along the parent curve.
Linear spans remain straight; constant-interpolation jumps are split into
disconnected splines so the importer does not invent connecting geometry.

Hogwarts Legacy's `PathRuntime.PathComponent` is an explicit alias for this
same converter. It uses authored `SplineCurves.Position` points and cooked
tangents; `LinearizedPath` and `UUID` are retained in `ue_spline_properties`
as source metadata. The sampled linearized path does not replace the authored
Bezier shape. This does not run the game's path-following or movement logic.

The source uses Unreal coordinates; the Blender points/handles use `(X, -Y, Z)`
multiplied by the import scale. For each Hermite span, the Bezier handles are
`P0 + LeaveTangent0 * key_interval / 3` and
`P1 - ArriveTangent1 * key_interval / 3`. Closing spans use the serialized loop
key interval, including an explicit loop-position override when present.

The Curve datablock retains:

- `ue_spline_properties`: JSON containing the original `SplineCurves` (position,
  quaternion rotation, XYZ scale and reparameterization data) and serialized
  spline settings, including the default up vector. Older `SplineInfo`,
  `SplineRotInfo` and `SplineScaleInfo` are retained when present.
- `ue_spline_point_indices`: JSON mapping each Blender spline's control points
  to the original position-curve indices, including split constant spans.
- `ue_spline_coordinate_scale` and `ue_spline_schema` (`1` for paths, `2` for
  grouped mesh spans).

Objects carry the normal map/component source identities plus
`ue_spline_closed_loop` and `ue_spline_point_count`. Curves use Z-Up twist with
editable control-point tilt. Authored paths derive tilt from the quaternion
rotation curve's rotated DefaultUpVector and the actual tangent, rather than
copying a quaternion Euler channel. Original quaternion/XYZ scale data remains
retained; scalar radius stays at its default. No bevel is generated.
Empty paths without serialized points are logged and retained as
transform empties, so their children keep the correct placement. Disabling the
spline switch also retains transform nodes needed by mesh/light imports.

`SplineMeshComponent` and native subclasses (including `HbkSplineMeshComponent`)
use the exact two-point Hermite spans in `SplineParams`. The importer groups
them by owning actor, path/attachment frame and saved source mesh. Each source
mesh gets one `NODE_<mesh name>` Curve with a separate, disconnected Bezier
spline for every segment assigned to that mesh. Mesh choices come from the
cooked components; the importer does not rerun random selection or resample the
path. Groups from different actors or explicitly attached paths stay separate.
Full object and datablock names are passed to Blender: Blender 5.x uses its
255-byte UTF-8 ID-name limit, while Blender 4.x applies its native 63-byte limit
and duplicate suffixes. Group/source links use object references and full Unreal
paths, so truncation or identical name prefixes do not change mesh assignments.

Each grouped curve is parented at the authored path's origin with an identity
local transform. This also handles a path and its generated segments being
siblings under the same actor root. Component transforms are baked into both
points and handles in that path's local space, preserving world shapes under
rotated and nonuniformly scaled roots. If there is no unambiguous authored
path, the actual attachment frame supplies the origin. Individual span objects
are removed; a component with attached children retains only an Empty frame.

With **Import models** enabled, one ordinary source mesh object is also placed
at that same origin for each grouped curve. Only the origin's world position
is copied: source meshes keep their own rotation and scale. They sit directly
under the map origin, outside the curve and actor attachment hierarchy, so
editing a path/actor rotation or scale does not change a mesh object's pose.
Placement is performed on import or when rerunning the generator; no transform
following constraint is added. The map origin still controls the whole map.
The object's original mesh pivot,
geometry, UVs and materials are retained, and source mesh datablocks remain
shared across groups/maps. **Import models** disabled still imports grouped
curves without loading source meshes. **Import splines** disabled suppresses
both these curves and their mesh sources. On Blender 5.x, each source mesh gets
the supplied **Deform Along Curves** Geometry Nodes modifier described below.
Blender 4.x retains the curves and source meshes with a version note on the
source object; the authored bundle nodes require Blender 5.0 or newer.

`ue_spline_kind` distinguishes `PATH` from `MESH_SPAN`. Grouped objects also
carry `ue_spline_grouped`, `ue_spline_span_count`, `ue_spline_mesh_path` and
`ue_component_paths` (JSON). `ue_spline_parent_curve` identifies the parent path
when available. `ue_spline_source_object` and the source mesh object's
`ue_spline_curve_object` are reciprocal Blender object references.

The grouped Curve datablock's `ue_spline_segments` JSON stores each segment's
original name, owner, source class, full component properties, construction
order, target `SplineIndices` and `ComponentToCurve` matrix. This preserves
per-span source meshes, material overrides, up direction, forward axis,
boundaries and roll/scale settings when serialized. Segments are sorted by
`UCSSerializationIndex`, falling back to export order. For compatibility,
`ue_spline_properties` retains the first span's original spline settings;
`ue_spline_segments` is authoritative for the complete group. Source meshes
receive common material overrides; differing per-span overrides stay recorded
for later deformation support. Unreadable source meshes are reported without
discarding their grouped curves.

Run `bridge/blender_spline_import_test.py` in background Blender for numeric
Hermite/Bezier, transform, attachment, loop, interpolation and import-option
coverage. `bridge/blender_spline_mesh_pool_test.py` checks mesh grouping, exact
world shapes, shared mesh sources, coincident origins, attached children,
material overrides, missing sources and both import switches. The bridge
GeometryTests cover native subclass classification.

## Authored deformation generator

[`spline_deformation.py`](spline_deformation.py) reconstructs the supplied
`R_Deform Along Curves UE v1` group entirely in Python, with the requested
bounds-aware length normalization and removal of the original-mesh passthrough.
The shared graph includes the authored bundle/array setup, bounds-aware
normalization and editable XYZ source scaling. Component-space per-segment
deformation is built only for the explicit script fallback.
It needs no reference `.blend` file at runtime and contains no scene-specific
object references. Imports automatically attach it to each pooled source mesh,
setting **Curves Object** to that source's matching `NODE_` curve.

Modifier inputs follow the saved instance on `sm_motorist_barriere_1.002`,
including values that differ from the node group's interface defaults:

| Input | Saved modifier value |
| --- | --- |
| Offset along curve | 0 |
| Deform | Enabled |
| Normalize length | Enabled |
| Normalize offset | Disabled |
| Eat | Disabled |
| Rotate axis? | Derived from the segment's Unreal forward axis; see below |
| Ignore world position | Enabled |

No Subdivision modifier is created. The original mesh data, UVs, pivot and
material slots stay shared; deformation remains an editable modifier. Graphs
are reused across source objects while each modifier has its own curve input.
Repeated attachment reuses the modifier even after it has been renamed.

**Rotate axis?** aligns the source's Unreal forward axis with the deformer’s X
direction. Values displayed in Blender are:

| Unreal forward axis | Rotate axis? X | Rotate axis? Y | Rotate axis? Z |
| --- | ---: | ---: | ---: |
| X, or no serialized override | 0° | 0° | 0° |
| Y | 0° | 0° | +90° |
| Z | 0° | +90° | 0° |

Unreal +Y imports as Blender -Y, which determines the sign of the Y-forward
conversion. This prepares the longitudinal axis; endpoint tilt independently
accounts for Unreal's transverse-axis mapping and StartRoll/EndRoll. Component metadata is read
for every segment in a pooled curve. Unknown or differing axes leave the input
at zero and record `ue_spline_forward_axis_warning` on that curve object. Missing
overrides retain the existing X-forward assumption; inherited Blueprint defaults
are not resolved. Rerunning the standalone generator updates existing imported
source modifiers from their retained segment metadata as well as new imports.

**Tilt and roll** use Unreal's component-space reference frame. Cooked
StartRoll/EndRoll (radians) become editable endpoint tilts relative to Blender
Z-Up. Y-forward meshes include a +90-degree transverse-axis compensation;
Z-forward meshes include -90 degrees. These are independent of Rotate axis?.
Grouped spans recompute compensation after component transforms are baked into
their control points. Rotation and nonuniform scale of the curve/parent are
applied after constructing the curve-space frame, avoiding a new world-Z frame.

Two-point spans evaluate their exact editable Bezier cubic at the normalized
source parameter. Endpoint tilt interpolates at that same parameter, replacing
the old arc-length sampling. The **Smooth tilt** modifier input initializes
from bSmoothInterpRollScale and selects smoothstep when enabled. Mixed smooth
settings within a group receive a warning and require the segment-profile
fallback for exact interpolation. Multi-point user curves retain Blender's
ordinary curve sampling. Subsequent generator runs preserve manual point-tilt
and Smooth tilt edits. initialize_tilt(curve_object, force=True) explicitly
resets them from retained metadata when needed.

Ordinary paths match quaternion-derived frames at the imported control points;
native editable tilt interpolation between those points does not reproduce an
arbitrary quaternion rotation curve exactly. Unmatched rotation keys and
component-to-group transforms that require more than native endpoint tilt are
flagged with ue_spline_tilt_warning. The optional component-frame path supports
saved endpoint roll and full affine transforms exactly without imposing its
curve data modifier on ordinary imports.

**Scale** is an editable XYZ vector on the **Deform Along Curves** modifier.
On import it is initialized from the signed arithmetic average of every
segment's StartScale and EndScale, equally weighted per endpoint. Omitted
endpoints or X/Y fields contribute 1. Mapping into the prepared source axes
uses each segment's ForwardAxis before averaging:

| Unreal forward axis | Modifier Scale X | Modifier Scale Y | Modifier Scale Z |
| --- | --- | --- | --- |
| X, including omitted/native default | abs(mean native width) or 1 | mean width | mean height |
| Y or Z | abs(mean native width) or 1 | mean height | mean width |

The longitudinal magnitude retains the previous width-based convention.
Negative transverse factors preserve their signs. This ordering is determined
by the forward-axis preparation, independently of roll. For example, native
scale `(4, 32)` becomes `(4, 32, 4)` for Z-forward planks, while `(-1, 1)`
becomes `(1, -1, 1)` for X-forward mirrored barriers. A global Y/Z swap cannot
handle both.

The graph scales the prepared source geometry before bending it along each
spline. Thus unequal width and height remain consistent as the path changes
direction. Normalize length still fits the scaled source to the full span;
with normalization disabled, Scale X controls longitudinal size. Source object
scale and shared mesh vertices are not used to store these imported averages.
Normal imports add no segment data modifier to the curve and do not depend on
per-segment attributes. Rerunning the generator preserves manual modifier Scale
edits. An untouched generated value is refreshed from the corrected averages;
reimporting initializes a new source from the retained averages.

Old generated average object scales are reset to `(1, 1, 1)` only when they
still match `ue_spline_average_object_scale`. Manual object-scale edits are
preserved and ambiguous upgrades receive `ue_spline_scale_migration_warning`.
Migration is recorded once so later reruns cannot reset subsequent edits.
`initialize_average_scale` remains a compatibility entry point for this object
scale migration; modifier initialization happens in `attach_modifier`.

The full per-segment implementation remains available in the script as an
explicit fallback: `attach_modifier(mesh, curve, use_segment_profiles=True)` or
`apply_to_imported_sources(use_segment_profiles=True)`. Only that opt-in path
creates the **Spline segment data** modifier, which stores spline-domain
endpoint scales, roll, up vectors and complete component matrices. It supports
independent spans, tapering, signed/zero scales, smooth interpolation and
component-frame deformation under nonuniform/sheared transforms. Its additional
Width scale and Height scale controls default to 1. Scale also starts at 1 to
avoid applying the authored scale twice. Ordinary reruns switch back to the
average Scale input and remove the owned curve data modifier. No automatic
fallback is selected when endpoint values differ; the user can choose when
that complexity is necessary.

**Normalize length** measures longitudinal size as `max X - min X` from the
prepared source mesh's bounding box. It maps `X - min X` onto the curve, so
a centered two-meter cube (`-1..1`) and a two-meter mesh with an offset origin
both fill the complete path. Y/Z cross-section offsets retain their existing
origin-relative interpretation. With normalization disabled, the original X
coordinates are used. A zero X extent uses safe division and remains finite.
Normalized offset's source-length calculation uses the same full bounding span.

The generator can also run directly from Blender's Text Editor after a pooled
spline import. `apply_to_imported_sources()` places meshes at their matching
curve origins and attaches through the stored mesh/curve object references.
This repairs older curve-parented imports while preserving each mesh's own
Euler/quaternion rotation and initializing the editable average Scale input. It also
migrates the old generated average object scale when it is still unedited.
`place_source_at_curve_origin(mesh, curve)`
performs placement for an explicit pair; `attach_modifier(mesh, curve)` adds the
modifier and performs the same average-scale initialization/migration. Existing unrelated modifiers and node groups are
preserved. The typed modifier input API in Blender 5.2 and the earlier 5.x API
are both supported.

On two-point segment splines, the authored graph instances at both control
points, producing two coincident deformed copies per spline. That behavior
remains. No extra undeformed source mesh appears in the output. The two
single-input Join Geometry nodes and subtraction of zero (including its
inactive `Mix` float-output link) are removed. Four multiply/scale-and-add
pairs are combined into Vector Math Multiply Add nodes.

Normal imports use averaged cross-section scales and uniform forward axes.
Per-span up directions and differing/tapered scales are used only by the
explicit segment-profile fallback. Cross-section offsets, explicit Unreal
boundary overrides and mixed forward axes within one group remain outside
this implementation.

`bridge/blender_spline_length_test.py` checks centered, positive/negative offset,
different-length and zero-extent bounds with normalization enabled and disabled.
It checks evaluated extents, unchanged source vertices, UVs/materials and the
absence of the original-mesh passthrough. `bridge/blender_spline_deformation_test.py`
checks standalone generation, modifier values, independent curve inputs,
shared mesh data, independent source rotations, idempotence, upgrading renamed
older modifiers and the Blender 4.x guard.
`bridge/blender_spline_forward_axis_test.py` compares ordered evaluated vertices
for asymmetric X/Y/Z-forward sources, checks both enum encodings and existing
modifier updates, and verifies that roll, scales and source geometry stay intact.
`bridge/blender_spline_average_scale_test.py` checks migration of old generated
scales, preserved manual edits, omitted endpoint defaults, invalid values and
editable average modifier values and evaluated unequal/signed/zero cross-sections
on differently oriented paths, without any curve data modifier.
`bridge/blender_spline_profile_scale_test.py` compares evaluated vertices against
an independent cubic/frame calculation for the opt-in fallback: X/Y/Z-forward meshes, independent
segments, tapering, smooth interpolation, rotated/nonuniform/sheared transforms,
parent and handle edits, modifier reuse, and save/reopen persistence.
`bridge/blender_spline_roll_test.py` compares against the UE 4.27 slice-transform
equations for all forward axes, signed quarter turns, varying/smoothed roll,
rotated/nonuniform roots, path quaternion bank and preserved manual tilt edits.
Its optional --dump argument validates every spline-mesh span in an FModel dump
in local component space, using unit cross-section scale to isolate roll.
The Midnight Motorist dump's 1,223 spans pass, with maximum sampled vertex
error 0.000245 meters. This is an orientation check, not full material/scale
or world-attachment validation of the game level.
The installed Five Laps demo actor retains its two 38/27-spline curves, two
source meshes and seven-object hierarchy, with one modifier on each source.

## Rebirth brush outlines

`EndSplineBrushComponent` imports through **Import splines** on both the Rebirth
title route and the generic route. It creates editable Bezier outlines in the
map's `_Splines` collection, independently of mesh/light import. Authored linear
edges remain straight, including the closing edge. These are outlines for
streaming, location, minimap, water and gameplay volumes; no volume mesh or
rendered water surface is generated.

The brush class defaults to a closed boundary when serialized loop flags are
absent. Explicit `bClosedLoop`/`bIsLooped` values take precedence. Objects record
`ue_spline_closed_loop_inferred` so this class-specific convention is visible
without fabricating a flag in the original `ue_spline_properties` data.
Ordinary spline defaults are unchanged.

Points remain local to the spline component, with their complete brush-parent
attachment chain. This preserves the reciprocal child/parent scales used by
some minimap volumes. Transform-only ancestor Empties are grouped with the
outlines in `_Splines`. `ue_spline_kind` is `VOLUME_OUTLINE`; `ue_volume_type`
identifies the owning class, and `ue_spline_brush_owner` stores its identity
and cooked `Brush` reference as JSON. An outline without points remains an
Empty with the same owner/reference and an explanatory `ue_spline_empty_reason`;
its separate cooked brush can still contain a valid solid volume.

`bridge/blender_rebirth_spline_brush_test.py` exercises installed maps through
the Rebirth title exporter and the shared importer. The SQEX spline fixture
also covers raw/normalized aliases, reciprocal scales, inferred/explicit
closure, empty outlines and the disabled spline option.

Installed-game validation in Blender 5.0.1 covered all 985 components across
110 Rebirth maps: 984 closed curves, one tagged Empty and 10,981 control points.
Maximum measured world-point error was 0.000977 meters; maximum sampled local
linear-edge error was 0.001092 meters. The SQEX fixture passed in Blender 4.5.3.

## Kingdom Hearts SQEX splines

`SQEX_SplineComponent` uses the shared curve converter, including its older
`SplineInfo` position curve. `SQEX_SplineRootComponent` becomes a transform
Empty in the map's `_Splines` collection. Both the explicit KH profile routes
and generic component normalization retain the original `SourceType`.
The spline switch works independently of model and light import on all title
operators, and required attachment ancestors are retained in spline-only mode.
With curves disabled, their transform nodes remain available to other imports.

The inspected KH III rail and KH 0.2 camera paths store their legacy
`SplineInfo` points and tangents in **world space**. Their first points match
their root locations even when those roots have nontrivial rotation and scale.
Applying both raw points and the root matrix would displace/deform the path
twice. The importer converts this legacy geometry into local space after the
complete attachment chain is resolved, preserving its original world shape
and its editable root hierarchy. Modern `SplineCurves.Position` data continues
to follow the ordinary local-space path.

`ue_spline_authored_space` identifies the retained source coordinate space;
`ue_spline_localized` records the completed world-to-local conversion. Original
`SplineInfo`, `SplineReparamTable`, `SplineColor`,
`m_SplineReparamRateToDistance`, `m_qBaseQuat` and `m_qNextQuat` values are retained
when present. Rotation/reparameterization controls are metadata; this does not
execute KH camera, movement or rail-riding logic. A singular attachment matrix
cannot represent a world-space path; that case retains readable geometry
without its parent and records an object warning.

`bridge/blender_sqex_splines_streaming_test.py` checks raw and normalized aliases,
world-space Hermite/Bezier agreement under rotated/nonuniform roots, root edits,
disabled curves, and recursive Kismet-to-spline-only import through a registered
title operator. It passes in Blender 4.5.3 and 5.0.1. Installed-game checks covered
28 curves and 35 roots across KH III/KH 0.2 samples; the largest measured
world-curve discrepancy was approximately 0.000062 meters.


## Forward-axis scale regression

The Midnight Motorist examples bp_splinemesh50 (38 Z-forward spans, native
scale 4/32, roll +90 degrees) and bp_splinemesh45 (35 X-forward spans, native
scale -1/1, zero roll) require different prepared scale ordering. The roll
parity fixture now checks unequal and signed scales on all three forward axes.
Its --actors bp_splinemesh50,bp_splinemesh45 --with-scale dump mode checks these
73 spans against UE equations including their actual saved cross-section scales;
maximum sampled local-space error is approximately 0.000035 meters.
