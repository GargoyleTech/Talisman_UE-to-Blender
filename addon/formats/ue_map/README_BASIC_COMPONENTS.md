# Basic map component conversions

The package map importer accepts these components on both generic and explicit
SQEX profile routes. The bridge preserves `SourceType` while normalizing the
title aliases to their shared Blender handlers. Raw JSON entries with the
original alias names are accepted too.

| Unreal component | Blender result | Current limits |
|---|---|---|
| `ArrowComponent` | A component Empty and a child Single Arrow Empty with authored size/length and a corrected display axis | Viewport helpers only. Color is retained as object color/metadata; Unreal screen/editor scaling and sprite-category filters remain metadata. |
| `BillboardComponent` | Attachment helper and an unlit, alpha-masked textured sprite with a camera-ready Copy Rotation constraint | Assign the camera manually. Screen-size scaling remains metadata; material billboards and game-specific subclasses are separate. |
| `DecalComponent`, `HbkDecalComponent` | Textured receiver geometry clipped to the authored projection box, with local UVs and box-depth fading | Static snapshot; no runtime receiver deformation, screen/time fading or UE deferred-material blending. A labeled quad preview remains when no eligible receiver is available. |
| `DirectionalLightComponent` | Sun light with authored rotation, color, intensity, source angle, shadows and visibility | No atmosphere, cascaded-shadow settings or renderer parity. |
| `SkyLightComponent` | Selectable world environment with stored HDR cubemap, source rotation, tint, intensity and lower hemisphere color | Captured/realtime skies use an explicitly labeled uniform approximation. One world is active; alternate skies remain available. |
| `CameraComponent` | Perspective or orthographic camera with the serialized viewpoint and field of view/width | No game camera controllers, runtime view switching or post-process simulation. |
| `CineCameraComponent` | Camera with filmback, focal length, aperture and supported static manual-focus settings | No automatic tracking or animated cinematic evaluation. Dedicated cinematic import remains a separate workflow. |
| `SceneCaptureComponent2D`, `SBSceneCaptureComponent2D`, `RSSceneCaptureComponent2D` | Static camera with capture optics, render-target identity/dimensions and source metadata | No render-to-texture evaluation or Ray Portal shader generation. Custom projections and capture filters remain metadata. |
| `TresStaticMeshComponent` | The existing shared static-mesh placement path, including inherited mesh references | Existing geometry/material decoder limits still apply. |
| `EndStaticMeshComponent` | Shared static-mesh placement with inherited mesh/material references, component attachments and authored visibility | Static authored state only; minigame movement and runtime visibility changes are not executed. |
| `EndTextRenderComponent` | Editable text through the existing text renderer | Uses Blender's font approximation. Construction scripts that generate text are not executed. |

## Controls and transforms

Arrows, billboards, decals, cameras and text follow **Import models**. Directional lights have a
separate **Import sun lights** checkbox in every package UMAP dialog and follow
the master light switch for scripted imports. **Import skylights** independently
controls world environments; texture controls remain available for sky-only
imports. Camera import preserves the
scene's active camera and render resolution. Per-camera aspect ratios are
stored as custom properties because Blender uses a scene-wide render aspect.

The bridge resolves the new components' authored properties through template
chains and retains required local attachment ancestors. The shared map code
handles deferred parents and sockets. Camera and sun local axes are corrected
from Unreal +X forward/+Z up to Blender -Z forward/+Y up.

## Scene capture cameras

2D captures import beside ordinary cameras into `_Cameras`, following **Import
models**. `FOVAngle` supplies horizontal field of view; `ProjectionType` and
`OrthoWidth` select perspective/orthographic optics. The normal Unreal +X
forward/+Z up to Blender -Z forward/+Y up camera correction applies, including
deferred/socket parenting. Scene camera selection and render resolution remain
unchanged. Render-target pixel dimensions supply stored per-camera aspect;
missing dimensions use a marked square fallback. Blender's actual render aspect
continues to follow its scene-wide resolution.

Each camera retains `ue_capture_texture_target` (the full Unreal render-target
object path), `ue_capture_source_id` (the import-session source namespace),
`ue_capture_component_path` and `ue_capture_map`. Match render targets within
their source namespace when adding future material links. Multiple cameras may
write the same target; both camera identities remain available. An absent/null
target stays unassigned, without inferring a connection from names.

The camera object itself is the live future anchor: its evaluated world matrix
provides position and basis vectors after edits, parenting and animation. Its
optics and stored target aspect support future ray-direction calculations.
Position alone does not reproduce the capture's projection. This conversion
does not modify materials, generate Ray Portal nodes or bake a captured image.

`ue_capture_settings` retains effective serialized capture properties, including
capture source/compositing, update cadence, activation, show-only/hidden lists,
show flags, post-processing, distance/LOD settings, clip planes, custom/game
projection matrices and orthographic tiling. Template values are retained on
both package routes; explicit overrides/null targets win. Arbitrary clip planes,
custom projections, renderer filtering and runtime capture behavior remain
metadata; custom projections are labeled as standard-camera approximations.
`SceneCaptureComponentCube` remains a separate conversion problem.

## Arrows

Stock `ArrowComponent` objects import into `_Arrows`. The component Empty keeps
the original Unreal frame, including deferred/socket attachments. Its Single
Arrow display child turns Blender's +Z arrow toward Unreal's +X direction;
display correction never rotates attached components. Both objects remain
editable viewport helpers and do not produce render geometry.
Light-only and spline-only imports retain required helper frames without
creating arrow displays when **Import models** is disabled.

| Property | Conversion |
|---|---|
| `ArrowSize`, `ArrowLength` | Display length = size × length × import unit scale; omitted values default to 1 and 80 cm. Zero values hide the display; signed lengths reverse its direction. |
| `ArrowColor` | RGBA retained on both objects and in metadata, defaulting to red. Blender's Empty drawing uses theme/selection colors, so exact on-screen color is not reproduced. |
| Relative location/rotation/scale, attachment parent/socket | Applied to the component frame; the arrow child inherits ordinary component scale. |
| `bVisible`, `bHiddenInGame` | Authored visibility retained; invisible components hide their display. Hidden-in-game defaults to true, while viewport helpers remain inspectable. All Empties stay non-rendering even if false. |
| `bLightAttachment` | The display follows position/rotation without component scale; the component's attachments retain their frame. |
| `bIsScreenSizeScaled`, `ScreenSize`, `bTreatAsASprite`, `bUseInEditorScaling`, `SpriteInfo`, deprecated category | Preserved; no viewport-dependent size cap, global UE editor scale or Unreal sprite-category filtering is executed. |
| `CreationMethod`, `bNetAddressable`, `UCSSerializationIndex`, `UCSModifiedProperties`, other serialized properties | Retained in `ue_arrow_properties`; construction/network/gameplay logic is not executed. |

The audit records `ArrowColor`, `ArrowSize`, `ArrowLength` as parser-native
fields as well as the shared transform/attachment fields. Both package routes
now export those native values and resolve template properties first; explicit
zero/false overrides win. Raw JSON gets the same converter and omitted defaults.
Unverified `TresDebugArrowComponent`/`ExtendableArrowComponent` classes remain
outside this stock-component conversion. The engine's
[ArrowComponent API](https://dev.epicgames.com/documentation/en-us/unreal-engine/API/Runtime/Engine/UArrowComponent)
describes its arrow/display settings.

## Billboards

Billboards import into `_Billboards`. Select the object ending in `Sprite`,
then set the target of **Billboard — assign camera** in its Copy Rotation
constraint. World-space replacement follows the camera's image plane and roll,
including orthographic cameras. The target starts empty; the importer leaves
the active scene camera unchanged. With no target, a separate constraint follows
the component's initial orientation. Orbiting an ordinary viewport does not
update the sprite orientation automatically.

The component Empty retains its authored attachment hierarchy. The separate
sprite follows its position through a constraint, rather than object parenting,
so rotated/nonuniform parents cannot shear the quad. Uniform scale drivers use
the maximum absolute axis scale, following Unreal's sprite sizing. The native
`bAbsoluteScale=true` default excludes parent scaling; explicit false uses world
scale. Attached components follow the Empty and do not rotate with the sprite.

`U`, `V`, `UL`, `VL` use source texture pixels, independent of texture import
resolution. Zero crop spans mean the full corresponding texture dimension.
Quad half extents are one quarter of the crop spans in Unreal units. The bridge
retains native texture dimensions, with loaded-image source metadata as a
fallback. These sizing/default rules follow Unreal's
[BillboardComponent implementation](https://raw.githubusercontent.com/folgerwang/UnrealEngine/release/Engine/Source/Runtime/Engine/Private/Components/BillboardComponent.cpp).
The sprite uses an unlit emission/transparent material with an explicit alpha
cutoff. Texture import and packing follow the active package session.

Missing/disabled textures leave a labeled Empty and texture-path/status metadata.
Omitted `bHiddenInGame` defaults to true, preserving stock editor icons as
viewport helpers without adding them to renders. Explicit visibility wins.
Screen-size scaling, sprite categories and editor scaling settings are retained
as metadata; no viewport-dependent scaling or editor icon substitution runs.
`MaterialBillboardComponent` and unverified game-specific subclasses remain
outside this converter.

## Decal projection

`DecalSize` is an unscaled box extent. Quad spans are twice its Y and Z values;
`RelativeScale3D` is applied separately. Missing stock UE4 sizes use extents
(128, 256, 256) cm; explicitly serialized zero sizes remain zero. UVs follow the
engine's local (Z,Y) swizzle and the importer's usual image-space V flip.
These details were checked against the provided UE 4.27 engine source:
`DecalComponent.cpp` and `DeferredDecal.usf`.

The material inventory follows parent materials and resolves textures through
the active import session, including explicit SQEX profiles. Profile texture
mappings take precedence. Otherwise, identifiable color and normal textures
receive a small surface preview graph; a single unambiguously color-like
texture is also accepted. Color texture alpha supplies transparency when no
explicit alpha mapping exists. Other discovered textures remain available in
the material inventory. Missing/ambiguous textures are recorded on the object.
Preview materials have a separate cache identity and do not alter the original
mesh material. Their textures follow the importer's texture loading/packing
options.

After the selected/recursive map batch finishes, evaluated receiver triangles
are clipped against all six planes of the decal box. This follows curved or
disconnected surfaces without bridging holes and includes collection and native
ISM/HISM Geometry Nodes instances. Hidden receivers, other decals and components
with `bReceivesDecals=false` are excluded. Receiver meshes and their materials are
not changed. Custom split normals are interpolated across clipped edges; the
signed local X coordinate supplies the engine's per-pixel box-depth fade.
A small surface offset reduces overlap artifacts, ordered by `SortOrder`.

Projection is a static snapshot at import, including the current evaluated
receiver modifiers. Moving/deforming receivers afterward does not update the
snapshot. `FadeScreenSize` and time-based fading remain metadata. Complex DBuffer,
normal-only and material-layer blending still differ from Unreal's renderer.
No eligible receiver, a degenerate box or exceeding 250,000 projected triangles
leaves a labeled quad preview. Receiver bounds and chunked triangle rejection
limit work; the source-array cache is bounded to approximately 128 MiB.

## Light and camera defaults

Directional intensity uses the existing scene calibration of 683 lm/W:
Blender sun energy = Unreal lux / 683, multiplied by import exposure. Distance
scaling does not change sun irradiance. The stock UE4 default is 10 lux and a
0.5357-degree source angle. Local-light attenuation nodes are not used.

Ordinary camera field of view is horizontal. A 36 mm sensor supplies an
equivalent Blender focal length. Cine cameras prefer authored filmback and
focal length; where filmback is omitted but field of view is retained, the
effective sensor width is derived from those values. If both are missing, the
UE 4.27 default digital-film width (23.76 mm) and 35 mm focal length are used
and the fallback is marked on the object. A game's unexported configuration
can override that engine default. Manual depth of field requires an authored
focus distance; disabled and tracking modes are retained without executing
tracking logic.

## Validation

- `bridge/blender_scene_capture_test.py`: Blender 4.5.3/5.1.2 perspective and
  orthographic optics, world direction/position, deferred parents, source/target
  identities, shared targets, missing targets, custom-projection metadata,
  visibility, save/reload, scene-camera/resolution preservation and model/light
  switches. `GeometryTests` validates both package exporters, template/instance
  precedence, explicit null targets, aliases and target dimensions.
- `bridge/blender_scene_capture_game_test.py`: 20 capture cameras across audited
  Security Breach, Hi-Fi RUSH and TEKKEN 8 samples passed on Blender 5.1.2. The
  TEKKEN target retained its full path and 1578 × 2160 dimensions. The other
  sampled captures have no serialized target assignment; those links stay empty.
- 29 October 2026: `blender_skylight_decal_test.py` checks clipped/depth-bounded
  receivers, UVs, normals, exclusions, mirrored/nonuniform parent transforms,
  collection and native Geometry Nodes instances, deferred batch receivers,
  triangle-budget fallbacks and real Cycles cubemap renders on Blender 4.5/5.1.
- `blender_skylight_decal_game_test.py`: two Hi-Fi RUSH lighting maps imported
  all 44 sampled custom lights (6 point, 22 spot, 16 rect). Three textured
  `HbkDecalComponent` samples projected onto real installed-game meshes with
  12, 49 and 38 triangles, without missing mesh assets. Security Breach and
  KH 0.2 sample skies loaded HDR cubemaps through generic and title workflows.
  These are representative checks, not complete-scene parity claims.
- Rebirth `EndStaticMeshComponent`, 29 October 2026, Blender 5.1.2: all 1,157
  components across the 25 installed maps imported as real geometry using 17
  shared mesh assets. Every component world matrix and hidden flag passed;
  1,069 are authored hidden in game and remain hidden in viewport/renders.
  Geometry checks disabled materials/textures. This validates these components
  and their parent chains, not every object in each full map.
- `bridge/blender_rebirth_static_mesh_component_test.py`: raw and normalized
  class names, dependency discovery, source identity, shared geometry,
  nonuniform/negative scale, deferred parents, visibility and model switch.
- `bridge/blender_basic_map_components_test.py`: real Blender objects, quad
  extents and UVs, texture/alpha links, material-cache isolation, camera optics
  and direction, sun calibration/direction, late attachment, title aliases,
  visibility and import switches. Passed in Blender 4.5.3 and 5.0.1.
- Existing rectangular-light/text, generic map and shared UMAP option tests
  passed in Blender 5.0.1.
- Installed-game component samples passed across 12 map/class cases from
  Hogwarts Legacy, Marvel Rivals, Rebirth, Remake, Crisis Core, KH III and
  KH 0.2. These checks export the real maps and import selected components
  and their attachment transforms; they do not validate every complete map.
- KH 0.2's sampled collision mesh retains an existing warning for a plain
  master material that is not a MaterialInstance. Geometry imports successfully.

The earlier exhaustive class audit is a frozen assessment of the importer
before these conversions. This note records the subsequent implementation;
the old report's hashes and categories have not been rewritten.
- `bridge/blender_billboard_test.py`: Blender 4.5.3/5.1.2 geometry, pixel crops,
  source dimensions versus reduced image resolution, real Cycles alpha-cutout
  renders, native hidden defaults, missing/disabled textures, deferred parents,
  mirrored/nonuniform scale, zero scale, camera roll, orthographic orientation,
  attachment isolation and model switch. `GeometryTests` also checks both map
  export routes and template/instance precedence, including explicit false/zero.
- `bridge/blender_arrow_test.py`: Blender 4.5.3/5.1.2 arrow type, axis, length,
  mirrored/nonuniform parent transforms, unchanged attached children, light
  scale handling, metadata/color retention, visibility, zero/signed lengths,
  map-root parenting and model switch. `GeometryTests` exercises stock routes,
  audit-native size/color fields, template inheritance and zero/false overrides
  through both actual package exporters. `blender_arrow_game_test.py` samples
  installed-game maps selected from the audit; it checks component counts,
  native fields and imported display dimensions/direction. Five arrows across
  Hi-Fi RUSH, Hogwarts Legacy and TEKKEN 8 sample maps passed on Blender 5.1.2.
