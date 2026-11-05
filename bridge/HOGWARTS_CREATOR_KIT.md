# Hogwarts Legacy Creator Kit investigation

Investigated 25 October 2026 against the local kit at
`A:\Games\HogwartsLegacyCreatorKit` and the installed-game UMAP audit.

The kit is a useful reference for the remaining Hogwarts-specific map systems.
The subsequent [Niagara source probe](HOGWARTS_NIAGARA_SOURCE_PROBE.md) confirms
uncooked graphs, script variables and stored generated HLSL, with matching
shipping examples for source-to-compiled research.
It contains the editor project, uncooked content, plugin descriptors, native
editor DLLs, shaders and some plugin documentation. `Engine/Build/Build.version`
identifies a licensee UE 4.27.2 build. The installed `PhoenixGame/Source` contains
only the PhoenixEditor folder, with no `.h` or `.cpp` files; the inspected game
plugin folders also contain no C++ source. Header paths embedded in DLL metadata
are references to the developer's original files, not files supplied by this kit.

## Implemented from this investigation: custom culling lights

The kit's `PhoenixGame/Plugins/LightCulling/Binaries/Win64/UE4Editor-LightCulling.dll`
confirms three ordinary light subclasses. Its exported constructors call the
corresponding engine base constructor:

| Kit class | Constructor / base-call RVA | Shared map route |
|---|---|---|
| `PointLightComponentWithCullingSettings` | `0x12450` / `0x12465` calls `UPointLightComponent` | `PointLightComponent` |
| `SpotLightComponentWithCullingSettings` | `0x12750` / `0x12765` calls `USpotLightComponent` | `SpotLightComponent` |
| `RectLightComponentWithCullingSettings` | `0x124c0` / `0x124d5` calls `URectLightComponent` | `RectLightComponent` |

DLL SHA-256:
`8084f59ca11c91d210380661b7c60d4f9f64ac307d2bd6b68993bc8568769237`.
RVAs are relative virtual addresses, not file offsets. These observations came
from reading PE imports/exports and disassembling constructors without loading
the DLL or starting the editor.

`GenericUnreal.ComponentType` now maps those exact names to the existing light
converters, including template inheritance and attachment ancestors.
`SourceType` is retained by the bridge and `source_type` on the Blender light.
The normal light switches, photometry, color/temperature, cone angles, emitter
shape, visibility and light baking apply.

This implements their static emitter representation. Camera-distance culling,
`WCullingPlanes`, `LightClippingProvider`, specialized shadow features and
runtime lighting controllers are not evaluated. A clipping-dependent light can
therefore illuminate an area that the game excludes. Arbitrary class names
containing a light-related word are not accepted. `AnimatedLightComponent` and
day/night controller classes do not become additional emitters.

The installed-game inventory contains **822 spot components in 79 maps** and
**12 point components in 6 maps**, for **834 components in 80 distinct maps**.
All 834 were exported and imported in both Blender 4.5.3 and 5.1.2. No rectangular
subclass occurs in that inventory; its routing is covered by the native class
test and confirmed constructor, rather than a real-game placement sample.

The live regression compares per-map counts against the independent header
inventory and checks component identities, source classes, light types,
intensity/attenuation controls, spot angles, visibility, finite transforms and
attachment parents/local translations. The first focused map also passes
through the registered UMAP operator, and disabling its light types creates no
lights. These are focused component imports, not full-map render comparisons.

## Useful remaining targets

Counts below come from the installed game's earlier header audit, not the kit's
editor maps. The kit and shipping build can differ; metadata names or tooltips
alone do not establish identical cooked layouts, complete algorithms or Blender
rendering parity.

| System / installed exports | Concrete kit evidence | Next useful conversion and remaining work |
|---|---|---|
| Animated lights: `AnimatedLightComponent` 9,396; `AnimatedLightParametersComponent` 5,646 | AnimatedLights DLL retains `AnimatedLightSettings`, intensity flicker/noise and HSV noise fields, base color/intensity APIs, settings assets and material/Niagara parameter linkage. Its color/intensity curve fields are explicitly deprecated. | Resolve inherited settings and owning lights, then implement a selected deterministic flicker/noise model. Do not create one extra lamp per controller or assume old curve fields describe the current behavior. Attachment transforms already import when referenced. |
| Lakes: `LakeComponent` 44 and `WaterTileMeshComponent` 44, in 23 maps each | Flow DLL constructors call `UActorComponent` and `USceneComponent`, respectively. Metadata retains lake size, coast/flow/depth textures, `LakeRelativeOffsetAndExtents`, `AccelerationStructure`, tile-component arrays and wave/ripple controls. | Reconstruct an explicitly labelled static water surface from the authored footprint/tile data first. Decode adaptive tile layout, shoreline coverage and water materials before claiming visual support. Wave/foam/ripple simulation needs a separate implementation. Neither component is an ordinary `StaticMeshComponent`. |
| Conjuration surfaces: `ConjurationSurfaceMeshComponent` 51 in 7 maps | Phoenix DLL names `ConjurationSurfaceMeshBuildParams`; tooltips describe adding transformed shapes, marking the mesh dirty and rebuilding it. The cooked sample has `BuildParams`, rather than a standard mesh reference. | Decode shape/build inputs and reconstruct the generated surface. A rigid-mesh alias would omit the geometry generation step. |
| Chains: `ChainRenderComponent` 6 in one map | Phoenix metadata describes mesh instancing along points/splines with `InstanceDistance`, `InstanceRotation`, `RotationBetweenInstances`, `InstanceScale` and `DistanceOffset`. | Trace inherited mesh and spline inputs, then instance links at authored spacing. Do not collapse an unparsed instance stream into one rigid mesh. Validate against `FO_AU_Tech.umap`. |
| Seasonal appearance: `SeasonSelectorComponent` 4,270 in 493 maps | Phoenix metadata retains `SeasonMeshes` and separate spring, summer, fall and winter material lists. | Resolve component/template maps and offer an explicit season choice for mesh/material variants. A transform-only helper does not reproduce these appearance changes. |
| Global lighting, fog, weather and clouds | GlobalLightRig, DayNight, RenderSettings, Weather and VolumetricClouds binaries retain preset/override structures, blend domains and controllers. AvaRenderTech includes `VolumetricClouds.usf`. | Choose a reproducible time/weather/position state, resolve its override stack, then translate a bounded static sky/fog/lighting approximation. These are state-driven systems, not a set of independent ordinary lamps. |
| WorldFX: `WorldFXPresetComponent` 11,088; `WorldFXComponent` 2,747 | WorldFX metadata retains preset references, separate Cascade/Niagara systems, material overrides, spawn positions, initializers and culling rules. | Expand resource dependencies and authored placement/parameters before attempting simulation. A large class count includes controllers, presets and audio; it is not a count of missing visible particle systems. |
| SceneRig: `SceneRigActor` 1,193; `SceneRig_Direct` 1,185; `SceneRig_TagLookup` 5,469 | SceneRig metadata distinguishes direct rig providers from Architect tag lookups, with stage parameters, transform providers and playback state. | Resolve explicit rig dependencies and bindings first. Runtime tag lookup and rig evaluation require a separate evaluator; they are not ordinary LevelSequence tracks. |
| Dynamic skinned VFX splines | `PhoenixGame/Plugins/WBDynamicSplines/README.md` describes reference-pose spline points, normals/tangents, bone influences, retargeting, subsystem scheduling and the Niagara data interface. | This supplies a concrete design for a future skinned curve/particle implementation. It does not imply these assets use the existing `PathComponent` importer. |

`PathRuntime.PathComponent` remains on the existing authored-spline route;
all 571 installed instances were already validated in the earlier
[PathComponent investigation](HOGWARTS_PATH_COMPONENT.md). Its movement behavior
and rotation/scale-curve evaluation remain separate work.

## Evidence and reproduction

The local read-only investigation under `.local/hogwarts-creator-kit/` includes:

- `audit-native-classes.json`: 498 non-fully-supported native audit classes after
  excluding the standard engine/landscape/animation/audio namespaces used by
  this investigation. This is a targeted inventory, not all Hogwarts classes.
- `native-evidence.json`: binary paths/hashes and available exported constructor
  calls for 488 class paths across 41 matched game modules. Some classes do not
  export constructors, so an empty constructor list is not evidence of absence.
- `metadata/<module>.json`: retained printable metadata with file offsets.
  Names are leads for schema research, not complete reflection definitions.
- `offline_probe.py`: reruns the binary inspection with the existing local
  inventory; requires Python and Capstone. It never loads kit DLLs.
- `culling-lights-45.json` and `culling-lights-51.json`: per-map live validation.
- `fixture-results.json`: shared map/component regression results.

Useful exact metadata locations in this kit build include:

| DLL | File offsets / observations |
|---|---|
| AnimatedLights | `0x55ad8` onwards: flicker/noise settings; `0x58600` onwards: deprecated curve descriptions |
| Flow | `0x94050`: `LakeSize`; `0x96460`: tile extents; `0x96498`: hierarchical tile components |
| Phoenix | `0x36daaf0`: chain header reference; `0x371c620`: surface build-params type; `0x3d07d88`: seasonal selector header reference |
| WorldFX | `0xb4d90`: Cascade system; `0xb5020`: Niagara system; `0xb5060`: Niagara initializers |
| SceneRig | `0x30c228`: direct-provider header reference; `0x30c678`: tag-lookup provider header reference |

Reproduce the implemented light validation with your own local configuration:

```powershell
python build_bridge.py
dotnet run --project bridge/GeometryTests -c Release -- .local/geometry-tests
blender --background --factory-startup --python-exit-code 2 `
  --python bridge/blender_hogwarts_culling_lights_test.py -- `
  --config <private-games.json> --inventory <hogwarts-maps.jsonl> `
  --report <validation.json>
```

The shared basic-component fixture was updated to compare effective sun power
including native Blender Exposure, matching the current light implementation.
Basic components passed in Blender 4.5/5.1; generic UMAP and import-option
fixtures passed in Blender 5.1. The bridge class/geometry/cache tests passed.
No game/kit files, installed Blender settings or version numbers were changed.
