# Snooper insights for a Blender implementation

Investigation date: November 1, 2026. Reviewed local Snooper source at `9d44219c9faaac86dc9a0fba66c854ccfefa59cb` and the current add-on worktree. This is source comparison, not new game/render validation. No product code or version changes were made for this investigation.

Priority: material behavior and parameter defaults first; World Partition for large-map coverage; morph targets and montages for character workflows; generic fog next; Blueprint identity as a smaller correctness audit. Effort is not estimated in days because title-specific serialization coverage has not been probed for these features.

## 1. Material behavior and inheritance — highest immediate value

A texture inventory does not say whether a surface is masked, translucent, additive, unlit, or two-sided. Snooper resolves base material properties through the instance hierarchy and honors each BasePropertyOverrides enable flag. It also reads CachedExpressionData property connectivity, treating a missing or zero mask as unknown rather than disconnected.

Our generic inventory currently exports texture paths/labels and pruning diagnostics. Its Blender builder makes a Principled surface from profile texture mappings; alpha mapping enables dithered rendering, but it does not resolve Unreal blend modes, clip thresholds, material domains or shading models. Specialized title builders are a separate case.

Proposed Blender implementation: export effective properties plus their source material, preserve unknown values, and use a small material behavior group. Masked materials can compare an explicitly mapped mask against the authored threshold; translucent materials need different handling; unlit materials can use emission. Keep unsupported domains/shading models visible in diagnostics. Two-sided lighting and backface behavior need a deliberate Blender approximation rather than a blanket checkbox translation.

Important limit: Snooper reading a property does not mean it faithfully renders it. TwoSided is exposed in MaterialNode, for example, while its simplified surface shader implements only a subset of UE material behavior. Finding the blend mode does not establish which texture channel actually drives opacity.

Evidence: [Snooper property overrides](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Cache/MaterialNode.cs#L83); [Connectivity fallback](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Cache/MaterialNode.cs#L313); [Simplified surface behavior](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Shaders/Buffers/CommonMesh.frag#L65); [Current generic Blender builder](<C:/Users/Ghouls/Proton Drive/GhoulCulture/My files/TheBeastintheTable/Blender/Unreal/Talisman_UE-to-Blender/addon/formats/unreal_mesh/materials.py:99>).

## 2. Scalar/vector defaults and packed-mask semantics — next material improvement

Snooper combines inherited scalar/vector parameters, cached defaults, static switches and texture layout conventions. It tracks which channels a packed texture does NOT carry, replacing those channels with material scalars. Roughness can be remapped between authored minimum and maximum values. A SwizzleRoughnessToGreen switch can alter channel interpretation.

Our profiles already offer ordered parameter-name matches and explicit channel selection. The missing opportunity is to extend those mappings to inherited constant values, tint colors, roughness remapping, specular defaults and optional per-title layout presets. This avoids creating a metal or gloss channel from an unrelated mask just because a texture exists.

Use explicit profile mappings ahead of suffix inference. Snooper's project-name and suffix table is a heuristic, not UE metadata. It also brightens tint colors with AsTint, so its displayed tint should not be treated as authored ground truth. Preserve AO as a distinct semantic: Blender Principled has no direct AO input, and simply wiring it into an unrelated socket would be wrong.

Evidence: [Roughness and scalar fallback](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Cache/MaterialCache.cs#L196); [Per-project mask conventions](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Extensions/TextureExtensions.cs#L15).

## 3. World Partition cells, Data Layers and HLOD — largest map capability gap

Snooper traverses both runtime SpatialHash and HashSet representations, obtains streaming cell bounds and referenced worlds, tracks Data Layers and persistent cells, and applies distance bands for successive HLOD grids. The cell bounds center is a loading/culling aid; Snooper cancels that transform on the loaded world rather than offsetting its contents twice.

The add-on currently has a recursive sublevel queue with mounted-path resolution. I did not find explicit WorldPartition runtime-hash/Data Layer/HLOD selection in the reviewed bridge/importer code. Recursing all discovered maps is not equivalent to choosing the correct cells and detail level.

Proposed Blender implementation: first export a cell manifest without loading geometry. Expose a region/radius, Data Layer selection and HLOD policy, then import only the chosen worlds into cell collections. Keep persistent cells and avoid importing detailed cells and their HLOD proxies together by default. This could reduce large-map import scope substantially, but no performance gain was measured in this investigation.

Snooper itself leaves the streaming LevelTransform as a TODO in CellActor. We should verify and preserve transforms rather than assume its behavior is complete. Its Data Layer toggling is also a viewer policy, not a complete Unreal runtime activation model.

Evidence: [Runtime hash traversal](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Actors/PartitionActor.cs#L13); [Distance bands](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Actors/HierarchicalActor.cs#L60); [Cell-center transform handling](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Actors/CellActor.cs#L115); [Current sublevel queue](<C:/Users/Ghouls/Proton Drive/GhoulCulture/My files/TheBeastintheTable/Blender/Unreal/Talisman_UE-to-Blender/addon/formats/ue_map/streaming.py:6>).

## 4. Generic morph targets as Blender shape keys — substantial character feature

Snooper reads UMorphTarget sparse vertex deltas, selects each imported LOD by SourceLodIndex, bounds-checks SourceIdx, and retains both position and tangent-normal deltas. Its shader deformation order applies morphs in the bind pose before skeletal skinning.

I did not find generic morph-target export/import in the reviewed generic mesh pipeline. A Blender implementation can add sparse position deltas to the Basis shape and place shape-key deformation before the armature. The crucial dependency is preserving the original UE vertex indices: rebuilding, welding or selecting a different LOD without remapping invalidates the deltas. Normal/tangent deltas need their own rendering decision; shape-key positions alone do not promise identical UE shading.

Animation curves are a later step. Snooper reads named compressed float curves but explicitly leaves using them with morph targets as a TODO. It is evidence for access to curve data, not an existing finished automatic facial-animation system.

Evidence: [Morph LOD/index handling](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Components/Descriptors/MorphDescriptor.cs#L20); [Deformation order](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Shaders/Buffers/MeshHooks.glsl#L73); [Curve limitation](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Components/Descriptors/Animations/SequenceDescriptor.cs#L26).

## 5. Animation montages and composites as editable NLA — useful extension

Snooper models montage slots, source sequence trims, loop counts, effective play rates, timeline positions, named sections and next-section links. These are data-driven assembly rules that can be exported without evaluating an animation Blueprint.

Our generic standalone animation path currently accepts AnimSequence and explicitly excludes montages/composites. The existing Blender sequence/NLA infrastructure provides a starting point. Export the montage structure, reuse imported sequence Actions, and build NLA strips plus section markers. Require a finite playback/section selection when links can loop. Multiple slots do not establish their final gameplay blend: animation Blueprint masks, state and slot routing remain separate.

Snooper's segment code takes the absolute play rate, so reverse playback needs independent validation. Its sequence sampler applies root-lock modes; exporting those modes would also allow an explicit authored-motion/in-place choice. Do not infer a full root-motion trajectory from Snooper's root lock alone.

Already handled here: our generic exporter uses (frames - 1) / duration and RateScale, matching the endpoint-timing insight in Snooper. That should not be presented as a new generic timing bug.

Evidence: [Montage slots and sections](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Components/Descriptors/Animations/MontageDescriptor.cs#L11); [Trim/rate/loop mapping](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Components/Descriptors/Animations/SegmentDescriptor.cs#L24); [Root locking](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Components/Descriptors/Animations/SequenceDescriptor.cs#L71); [Current generic clip boundary](<C:/Users/Ghouls/Proton Drive/GhoulCulture/My files/TheBeastintheTable/Blender/Unreal/Talisman_UE-to-Blender/bridge/Program.cs:4721>).

## 6. Generic exponential height fog — visible map improvement

Snooper reads ordinary FogDensity, FogHeightFalloff, StartDistance, MaxOpacity and directional inscattering fields, converts their scale, and integrates an exponential density profile along each viewing ray. Its shader handles each translucent surface at its own distance, instead of fogging only a flattened image.

Our existing finite fog volume is primarily built from title-specific ContextA data and uses a constant density in its volume shader; DensityFalloff is retained as metadata rather than driving a height field there. Snooper provides a useful reference for a separate stock UE height-fog path.

A Blender implementation could export the generic fog fields and construct a finite volume whose density varies with world height, with scale-correct coefficients and an editable approximation. Start distance, maximum opacity and directional inscattering will not all match a simple physical volume. A compositor-only implementation also has transparency/depth limitations. Validate using camera/height sweeps rather than one attractive screenshot. Snooper's gamma conversion and below-base clamp are viewer choices, not proof of exact engine equivalence.

Evidence: [Property/scale conversion](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Components/Skybox/ExponentialHeightFogComponent.cs#L31); [Ray integration](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Shaders/Lighting/fog.glsl#L19); [Current finite fog approximation](<C:/Users/Ghouls/Proton Drive/GhoulCulture/My files/TheBeastintheTable/Blender/Unreal/Talisman_UE-to-Blender/addon/formats/ue_map/worlds.py:739>).

## 7. Blueprint component identity — targeted robustness work

We already reconstruct class defaults, inherited component templates and SimpleConstructionScript nodes. Snooper is still useful as a comparison because it resolves inherited overrides by GUID and by owner-class-plus-variable, and scopes parent lookups by owner class. The reviewed add-on export code keys inherited overrides by variable name alone.

That suggests a concrete collision audit: two components from different class scopes with the same variable name, inherited attachment parents, and child-actor recursion/cycles. Preserve stable component identity across the bridge, rather than relying on a display name. This is a focused correctness improvement to existing assembly support.

Despite its ExecuteConstructionScripts method name, the reviewed Snooper code walks SCS component nodes; this is not general Blueprint VM execution. Runtime-spawned actors, gameplay state and procedural generation still require other data or title-specific support.

Evidence: [Override identity](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Actors/BlueprintActor.cs#L155); [Scoped attachment lookup](https://github.com/FModel/Snooper/blob/9d44219c9faaac86dc9a0fba66c854ccfefa59cb/Snooper/Rendering/Actors/BlueprintActor.cs#L270); [Current override keys](<C:/Users/Ghouls/Proton Drive/GhoulCulture/My files/TheBeastintheTable/Blender/Unreal/Talisman_UE-to-Blender/bridge/Program.cs:3482>).

## Useful limits and existing coverage

- Landscape paint weights, holes and geometry are already supported here. Snooper’s terrain fragment shader uses diagnostic layer colors, slope/height/tile modes and layer isolation; it is not a ready-made translator for UE Landscape material graphs. Layer isolation and seam/weight diagnostics are useful smaller additions.
- The generic pipeline already imports multiple UV streams and vertex colors. Snooper’s extra-UV integer selector chooses among at most four material layers; it is a convention-specific clue, not a general implementation of UE material layers or vertex-paint blending. Apply it only to verified families.
- Skylights, splines, sockets, light units and ordinary component overrides already have add-on implementations. Snooper’s skylight uses averaged cubemap faces; our existing cubemap world path should not be replaced by that approximation.
- I did not find a general material-graph-to-Blender translator, Lumen reconstruction, or cooked lightmap rebuilder in the reviewed Snooper renderer. Shader maps do not supply those features automatically.

Recommended first validation: collect a small material fixture set spanning masked foliage, unlit signage, a scalar-only surface and a packed mask with missing channels; export effective values and their provenance before adding automatic node behavior. Then probe one partitioned UE5 map and one morph/montage character independently.
