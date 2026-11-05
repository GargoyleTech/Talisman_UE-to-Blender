# Unreal spline roll versus Blender tilt

Investigation date: 2026-10-29. The investigation below records the original behavior;
the implementation update at the end describes the subsequent fix.

## Inputs inspected

- `O:/Games/Rebirth Tools/FModel/UpdateOutput/Exports/flaf/Content/Maps/Level_MidnightMotorist.json`
- Local UE 4.27.0 release source under `A:/programs/UE4 source/UnrealEngine-4.27.0-release`.
- Current `splines.py`, `spline_meshes.py` and `spline_deformation.py`.
- Blender 5.0.1 evaluated Geometry Nodes normals on six imported spans from the dump.

The source inspected is the stock local UE 4.27 branch, not Five Laps game source.
Blueprint inherited defaults were not resolved from the dump.

## Current importer

`addon/formats/ue_map/splines.py:108` selects `MINIMUM` twist. It never assigns
Bezier-point tilt. Lines 135 onward explicitly retain quaternion rotations and
roll settings as JSON rather than converting them into Blender radius/tilt.
Grouped spans retain that curve twist mode and copy the original points' default
tilt. Neither the ordinary deformation graph nor the optional component-frame
profile implementation currently consumes StartRoll/EndRoll.

The ordinary graph reads Sample Curve's normal. Consequently the displayed
orientation currently comes from Blender's calculated frame, with zero imported
tilt. This is not a value-accurate transfer of Unreal roll.

## Two distinct Unreal systems

### Spline meshes

`Engine/Source/Runtime/Engine/Private/Components/SplineMeshComponent.cpp:739`
normalizes the vertex's forward-axis coordinate against mesh bounds or explicit
boundaries to obtain Alpha. Alpha is the Hermite parameter, not arc-length fraction.

`CalcSliceTransformAtSplineOffset`, beginning at line 762, then:

1. Evaluates Hermite position and tangent using Alpha.
2. Constructs `BaseX = normalize(Up cross Tangent)` and
   `BaseY = normalize(Tangent cross BaseX)` in component space.
3. Interpolates StartRoll/EndRoll using Alpha, or smoothstep(Alpha) if
   `bSmoothInterpRollScale` is enabled.
4. Rotates the transverse frame using
   `X = cos(r)*BaseX - sin(r)*BaseY` and
   `Y = cos(r)*BaseY + sin(r)*BaseX`.
5. Maps those axes to the source mesh according to ForwardAxis, and applies
   cross-section scale. Component/parent transforms come afterwards.

The trigonometric use confirms spline-mesh roll is in radians. This is separate
from the degrees returned by SplineComponent's GetRoll APIs.

`Engine/Shaders/Private/LocalVertexFactory.ush:594` implements the same frame and
roll calculations for rendered geometry, confirming this is not just collision
or editor behavior. Native constructor defaults in SplineMeshComponent.cpp:172
are smooth interpolation disabled and SplineUpDir +Z.

### Authored spline paths

`Engine/Source/Runtime/Engine/Private/Components/SplineComponent.cpp:393`
evaluates and normalizes the quaternion rotation curve, rotates DefaultUpVector
by that quaternion, and constructs an orientation using the position-curve
tangent and that rotated up direction (`MakeFromXZ`).

At line 457, GetRollAtSplineInputKey returns the Roll component of the resulting
Rotator. Extracting an Euler component from a saved quaternion alone would not
reproduce this procedure. Generated SplineMeshComponents already carry their
own cooked endpoint roll, which is authoritative for their deformed mesh.

## Findings in the supplied dump

There are 8,073 exports: 1,223 SplineMeshComponents and 79 SplineComponents.
Of the paths, 74 contain serialized quaternion rotation points.

Of the mesh spans:

- 436 serialize at least one roll endpoint.
- 417 have a nonzero endpoint roll (tolerance 1e-6 radians).
- 39 have different start/end rolls at that tolerance.
- Endpoint rolls range from -1.5707964 to 1.5969124 radians, about -90 to +91.496 degrees.
- ForwardAxis is Y for 678 spans, Z for 110, and omitted for 435.
- Every span omits SplineUpDir and bSmoothInterpRollScale; native defaults are
  +Z and false, subject to any inherited defaults not present in this dump.

Among the rolled spans, 292 use Y-forward, 38 use Z-forward and 87 omit the axis.
Many contain an approximately +/-90-degree cross-section rotation. These rolls
must not be confused with selecting the longitudinal forward axis.
`bp_splinemesh47` and `bp_splinemesh48` each contain 38 rolled spans: roll is
constant within each span, but values differ across spans (roughly 88.5 to
91.5 degrees). Equal endpoint roll does not imply equal roll for the whole group.

## Blender comparison

Blender documents tilt as an adjustment to its calculated normal, with Minimum
Twist and Z-Up supplying different base frames:
https://docs.blender.org/manual/en/4.2/modeling/geometry_nodes/curve/write/set_curve_normal.html

A local-space probe selected six spans by endpoint tangent Z change, imported
their actual handles, and sampled 41 evaluated normals/tangents per span.
It compared Blender's zero-tilt normal against the reflected Unreal unrolled
BaseX vector at the same sampled tangent. It deliberately isolated baseline
orientation, excluding endpoint roll, parent transforms and parameterization error.

All imported endpoint tilts were zero. With Minimum Twist, maximum angular
differences for the six samples were approximately 0.264, 0.028, 0.287, 13.997,
13.997 and 0.898 degrees. With Z-Up, all six matched the unrolled reference to
the probe's angular precision. This supports Z-Up as the appropriate baseline
for these local +Z-up samples, not a universal world-space fix under arbitrary
component transforms or custom up directions.

## Recommended next change

Keep the current editable average XYZ Scale input. Roll needs independent handling:

1. Use cooked StartRoll/EndRoll for grouped mesh spans and quaternion-derived
   target up vectors for ordinary authored paths.
2. Establish the Unreal reference frame in the original component space, then
   account for the `(X, -Y, Z)` coordinate conversion, ForwardAxis mapping and
   complete component/group transforms.
3. Convert that target frame to signed Blender tilt relative to the chosen
   Blender baseline. Preserve endpoint values as ordinary editable curve tilt
   wherever this represents the target correctly, avoiding a new curve-data
   modifier for the ordinary path.
4. Check interior orientation as well as endpoints. A direct angle copy cannot
   compensate for Minimum Twist drift; neither does matching endpoint tilt alone
   prove matching interpolation. The ordinary graph's arc-length sampling also
   differs from Unreal's Hermite-parameter sampling on curved spans.
5. Validate explicit +/-90-degree examples, the 39 varying-roll spans, all
   forward axes, and transformed roots against the engine equations. Use the
   optional component-frame path only where exact orientation cannot be retained
   by the editable native curve representation.

No release version or ZIP was changed for this investigation.


## Implemented update

The importer now initializes editable Z-Up control-point tilt from mesh roll or
path quaternion-derived up vectors. Grouping recalculates endpoint compensation
in curve space. The ordinary shared graph samples two-point cubic position,
tangent and native tilt at the same Hermite parameter, then transforms the
assembled frame into the source object. Smooth tilt is initialized from the
serialized smooth-roll setting. Average XYZ Scale stays editable, and no curve
data modifier is added on the ordinary path. The opt-in segment-profile graph
also consumes endpoint roll and forward-axis transverse compensation.

The new blender_spline_roll_test.py compares against independently transcribed
UE slice equations, including positive/negative quarter turns, varying and
smooth roll, all three forward axes, and rotated/nonuniform roots. Its dump
mode checks five longitudinal positions and three transverse
vertices per span, with two retained authored instances. For all 1,223 spans
in Level_MidnightMotorist.json, the maximum vertex error is 0.000244208 meters
in local component space with unit cross-section scale. X/Y/Z span counts are
435/678/110. This isolates orientation from averaged scale and level attachment.

Endpoint tilt edits survive reruns. Arbitrary quaternion interpolation between
path control points, nonconformal component-to-group frames and mixed smooth
settings cannot always be expressed by native endpoint tilt; those cases retain
metadata and emit a warning for inspection or the explicit segment fallback.


## Follow-up: transverse scale ordering depends on ForwardAxis

A global swap was incorrect in either direction. Unreal's CalcSliceTransform
assigns source XYZ scale as `(1,w,h)` for X-forward, `(h,1,w)` for Y-forward,
and `(w,h,1)` for Z-forward. With this generator's Rotate axis? preparation,
the corresponding modifier vectors are `(abs(w) or 1,w,h)` for X and
`(abs(w) or 1,h,w)` for Y/Z. Roll rotates that frame afterwards and does not
choose which source transverse coordinate receives each scale.

The dump contains 38 bp_splinemesh50 spans, all Z-forward with scale 4/32 and
roll +90 degrees. They need modifier Scale `(4,32,4)`. Its 35 bp_splinemesh45
spans all omit ForwardAxis (native X), use scale -1/1 and zero roll, and need
`(1,-1,1)`. The generator now maps each span's scale according to its forward
axis before averaging, retaining the editable modifier input.

The former checks isolated roll with unit scale or exercised unequal scale
only on X-forward fixtures. Unequal/signed scale is now checked on every
forward axis. All 73 spans from these two actors pass the local-space UE
comparison with their saved scales included: maximum sampled error
0.000034963 meters in Blender 5.0.1. Manual modifier edits remain preserved;
untouched generated values refresh when rerunning the generator.
