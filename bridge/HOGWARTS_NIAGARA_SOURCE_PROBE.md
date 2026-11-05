# Hogwarts Niagara authoring-source probe

Checked 25 October 2026 against the installed Creator Kit and shipping game.
This extends the [general kit investigation](HOGWARTS_CREATOR_KIT.md).

## Confirmed findings

All **11 inspected kit packages** have package flags `0x00040000`
(`PKG_RequiresLocalizationGather`), without `PKG_Cooked`,
`PKG_FilterEditorOnly` or `PKG_UnversionedProperties`. This sample includes
systems, an emitter, game module scripts and engine module scripts. The game
assets report UE4 file version 524; the sampled engine modules report 522.
This is not an exhaustive flag audit of every asset in the kit.

The packages retain actual editor exports: `NiagaraGraph`, `NiagaraScriptSource`,
function-call/input/output/parameter-map nodes, script variables, stack editor
data and system/emitter editor data. These are authoring assets, not just
runtime resources carrying familiar filenames. Even
`VFX_NS_DarkAuraCook.uasset` is uncooked in this installation.

Several script exports also retain complete generated HLSL strings. The probe
accepts a string only when its preceding serialized length, null terminator and
owning export bounds agree. This establishes a stored intermediate translation;
it does not yet establish that the translation is current with every graph edit.

## Matching kit and shipping examples

These three systems exist at corresponding `/Game/VFX/Niagara/AmbientFX/`
`AmbientVolumeEffects/` paths in both installations:

| System | Kit exports | Shipping exports | Kit Niagara graphs | Kit script-variable exports | Stored GPU HLSL |
|---|---:|---:|---:|---:|---|
| `VFX_NS_AMB_Bees` | 562 | 32 | 3 | 437 | 113,042 bytes |
| `VFX_NS_AMB_Butterflies_Blue` | 975 | 20 | 6 | 712 | 122,376 and 127,508 bytes |
| `VFX_NS_AMB_Butterflies_Mix` | 1,053 | 39 | 7 | 763 | 140,033 and 127,508 bytes |

The shipping IoStore headers retain runtime Niagara classes and report
editor-data filtering; none of these three export tables contains the kit's
`NiagaraEditor` graph/node classes. Graph and variable counts above are export
counts, not particle counts or counts of independent exposed UI controls.

For Bees, the shipping package retains the same named emitter,
`VFX_NE_M_Ambient_Creatures`, and the matching `GPUComputeScript_4`,
`SpawnScript_0` and `UpdateScript_1` objects. Its kit GPU translation retains
named lifetime-min/max inputs, their randomized assignment to particle lifetime,
and the game-specific wind-map lookup. This is concrete material for a
source/compiled comparison. The numeric parameter values, constant-buffer
offsets and shipping GPU instructions have not yet been correlated by this probe.

There are also matched module examples:

- `NMS_ApplyWindMap`: 22 kit exports versus two shipping exports, with 5,926
  bytes of stored kit HLSL and a `/Script/Wind.NiagaraDataInterfaceWindMap`.
- `VFX_NMS_AddVelocityInCone`: 58 kit exports versus one shipping script export.
  No generated HLSL string passed this probe's checks in the module package.

`Chaos_Vase` separately retains a 116,187-byte GPU translation, but that exact
system path was absent from the mounted shipping file index. Several other
initial examples were absent too. A source asset's presence in the kit does not
guarantee that the corresponding asset ships in this game build.

## What this enables

A useful next probe can connect:

1. Authored module inputs, graph/default data, rapid-iteration parameters,
   emitter handles, data interfaces and usage identities.
2. Named variables, generated functions and constants in the saved HLSL.
3. Cooked script parameter layouts, bindings, compile identities and shader
   resource references.
4. The corresponding platform shader and GPU disassembly, with resource and
   constant-buffer bindings validated independently.

One-parameter experiments on scratch asset copies can then test where a value
becomes a runtime uniform, a baked literal, a static-switch permutation, a curve
LUT, or optimized-away code. The kit's own compiler would make these controlled
experiments particularly useful for its Niagara branch. No kit assets were
modified, compiled, cooked or opened in the editor during this initial probe.

Matching must go beyond filenames: check emitter/usage identities, graph/script
compile hashes, enabled/disabled emitters, quality/platform choices, data
interfaces and shader hashes. For example, the sampled Butterflies editor
packages retain more emitter/script material than the shipped packages.
The cause of each difference has not yet been established. Saved HLSL can be
stale, the kit can differ from the shipping revision, and component/user/global
parameters can override authoring defaults at runtime.

Epic's current [UNiagaraScript API](https://dev.epicgames.com/documentation/en-us/unreal-engine/API/Plugins/Niagara/UNiagaraScript)
also distinguishes rapid-iteration inputs from compiled data. That current API
is conceptual context, not proof of this UE4 licensee branch's binary layout.
The supplied kit shader files and local stock-engine baselines remain the
appropriate sources for validating the observed implementation.

## Local evidence

Ignored investigation outputs live under `.local/hogwarts-niagara/`:

- `kit-packages.json`: package flags, fingerprints, class tables and export spans.
- `shipping-packages.json`: matching shipping class tables and object identities.
- `hlsl-strings.json`: validated string locations, lengths, owning exports and hashes.
- `*-hlsl-*.usf`: extracted cached translations for local inspection.
- `Probe.csproj`, `Program.cs`: read-only package-header comparison tool.

Only observations and probe code are documented here. No game source assets,
cached translations or extracted game binaries are distributed with the add-on.
