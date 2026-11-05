# Skeletal mesh morph targets

Package skeletal meshes import readable Unreal morph targets as relative Blender
shape keys automatically. This uses the render LOD selected for the mesh, with
no welding or render-vertex reordering. It applies to standalone imports and
skeletal map source datablocks. Placed objects sharing a mesh also share its
shape keys; make the mesh single-user for independently posed expressions.

The bridge asks CUE4Parse to populate cooked morph data, including GPU-batched
data that the installed reader supports. Each target contains sparse
`SourceIdx` values and position deltas in UE coordinates. Blender mirrors Y,
scales displacement with the mesh, and applies the optional face-forward
rotation. A target is added to the fixed Basis rather than to the previously
imported target. Shape keys therefore evaluate before the armature modifier.
Baked opposite-face offsets on the Basis are preserved.

Source indices and coordinate finiteness are validated. Missing or malformed
targets produce warnings without discarding valid mesh geometry or other
targets. LOD identity is explicit; morph data from a different LOD is not used
as a substitute. `NumBaseMeshVerts` from Unreal's morph model is not assumed to
equal render-buffer length: UE4's `MorphTools.cpp` and CUE4Parse GPU decoding
can populate it with the sparse delta count. Bounds checking uses the actual
render-vertex count instead.

Imported mesh properties include:

- `ue_morph_target_count`, `ue_morph_source_lod`;
- `ue_morph_target_names`, a JSON mapping from source names to Blender key names;
- `ue_morph_warnings`, including upstream decoding failures;
- `ue_morph_normal_delta_targets` and `ue_morph_normal_mode` when authored
  tangent-normal deltas exist.

Only position shape keys are applied. Authored tangent-normal deltas are not
reconstructed as animated custom normals, and animation curves do not yet
automatically drive the shape-key values. The properties make these limitations
explicit. Cooked morph formats unsupported by CUE4Parse remain unsupported.

Validation:

```
dotnet run --project bridge/MorphTests -c Release
```

Run `bridge/blender_morph_target_test.py` in background Blender with an isolated
`BLENDER_USER_CONFIG`. It checks sparse coordinates, axis conversion, independent
Basis-relative targets, LOD/index rejection, map source persistence and armature
evaluation. The optional `--fixture` argument reads an ignored real-game fixture.

The exporter test also accepts `<private-config> <game-id> <paths-file-or-dash>
<summary-output> [first-positive-fixture-output]` for read-only game checks. No
keys are printed or stored in the output. A November 1, 2026 convenience sample
decoded 1,286 morph targets across 14 Hogwarts Legacy head meshes, without morph
warnings. A Centaur head fixture imported all 143 targets into Blender, and its
first sparse displacement was checked against the UE data. Five sampled Tekken
8 face meshes had no morph references and stayed unchanged. This is feature
validation, not a claim that every character or cooked format is supported.
