# UE4 final tonemapping and LUT source probe

Checked 30 October 2026 against `A:\programs\UE4 source`.

## Main findings

**UE4 normally evaluates the final film/color transform through a generated
LUT.** The tonemap shader samples that LUT after applying scene exposure and
combining scene color with effects such as bloom. The film curve is evaluated
when building the LUT, rather than being evaluated analytically for every
screen pixel in the normal desktop path. [S01] [S02] [S03]

There are two distinct LUT roles:

- **Authored color-grading textures:** stock UE expects a 16 x 16 x 16 cube,
  unwrapped into a 256 x 16 texture. These grade the already film-tonemapped
  image in sRGB transfer-function space.
- **Generated tonemapping LUT:** normally a 32 x 32 x 32 volume texture, or
  a 1024 x 32 unwrapped fallback. This stores the combined color transform,
  including the film curve and output encoding. Its input coordinates encode
  HDR scene values using log for SDR output, or PQ for the HDR/linear output
  modes examined here. [S02] [S03] [S04]

Consequently, **having no authored grading texture does not disable
tonemapping**, and extracting a grading texture does not extract the whole
final display transform. A texture called an HDR LUT in a game's own
properties also cannot be assigned either role solely from its name.

## Scope and source identity

The supplied folder contains these engine baselines:

| Version | Local source | Use in this probe |
| --- | --- | --- |
| 4.27.0 | `UnrealEngine-4.27.0-release/` | Detailed C++ and shader trace |
| 4.26.2 | `4.26/UnrealEngine-4.26.2-release.zip` | Direct ZIP-member comparison of the core LUT/film shaders and supporting C++ |
| 4.18.3 | `4.18/UnrealEngine-4.18.3-release.zip` | Earlier implementation comparison |

Versions were checked against each tree/archive's `Engine/Build/Build.version`.
This is a static source investigation of those local snapshots, principally
the standard desktop renderer. It does not establish the implementation in
FF7 Remake, Rebirth, or another game's modified engine branch.

The subsequent [Rebirth Ghidra investigation](../experiments/rebirth_tonemap/GHIDRA_FINDINGS.md)
traces that game's separate custom LUT selection, packaged ACES engine
assets, exposure fields, and lens-vignette controls. Consult it before
applying the stock-engine findings to the captured Rebirth shader.

[The companion manifest][Manifest] records raw SHA-256 hashes, byte counts,
line counts, and source locations for 26 files/members used in this probe.
ZIP members were read directly without unpacking the source trees. The
manifest fingerprints individual files, not entire archives or engine builds.
No engine source, game assets, generated LUTs, or compiled shaders are embedded
in these documentation artifacts.

## Where the final transform is scheduled

In 4.27's desktop `AddPostProcessingPasses`, the normal path calls
`AddCombineLUTPass`, passes its result as `FTonemapInputs.ColorGradingTexture`,
then calls `AddTonemapPass`. Secondary views can reuse a view/primary-view LUT.
The same section explicitly supports a `BL_ReplacingTonemapper` material:
that branch uses the material instead of this normal LUT/tonemap pair. [S01]

```mermaid
flowchart TD
    A[Final blended post-process settings and authored LUT textures] --> B[Combine LUT pass: bake color transform]
    B --> C[Generated 32-cubed tonemapping LUT]
    D[HDR scene color and bloom] --> E[Undo pre-exposure, combine effects, apply exposure]
    E --> F[Encode RGB as LUT coordinates]
    C --> G[Sample combined LUT]
    F --> G
    G --> H[Output handling and remaining post-processing]
```

The LUT render-target allocation can persist in the view state, but this
does **not** mean an unchanged LUT is automatically cached forever:
`AddCombineLUTPass` schedules a compute or raster fill when called. The
normal primary-view branch calls it during post-processing. [S01] [S04] [S05]

"Final tonemapping" is the scene-to-output color stage, not necessarily the
last draw operation. FXAA and after-tonemapping post-process materials can run
after it, followed by other enabled presentation/debug passes. [S01]

## What gets baked into the generated LUT

For the default film path and SDR sRGB output in 4.27,
`CombineLUTsCommon` performs this sequence for each LUT grid point:

1. Construct a normalized cube coordinate and decode it to linear scene RGB.
   For SDR, this is `LogToLin(coordinate) - LogToLin(0)`.
2. Apply temperature/tint white balance, unless the shader permutation skips
   the default temperature. Convert from linear sRGB primaries/D65 into
   AP1/ACEScg primaries with the D65-to-D60 adaptation.
3. Apply the bright-color gamut expansion, then analytical color correction:
   global and shadows/midtones/highlights saturation, contrast, gamma, gain,
   and offset.
4. Preserve a pre-film `GradedColor` branch. Apply blue correction, evaluate
   `FilmToneMap`, blend the curve using `ToneCurveAmount`, undo the blue
   correction, and convert the result back from AP1 to linear sRGB primaries.
5. If authored LUTs contribute, clamp this film result to [0,1], encode it
   with the sRGB transfer function, sample the 16-cubed textures, and blend
   their results with the neutral contribution. Decode the blended sRGB
   values back to linear.
6. Apply the `r.Color.Min/Mid/Max` remap, view color scale/fade overlay,
   display-gamma adjustment, and selected output encoding.
7. Store output RGB divided by `1.05`. The screen-pixel lookup multiplies
   it by `1.05` again. This is a paired storage scale, not an extra exposure
   adjustment to apply independently. [S02] [S03] [S04]

Steps 1-7 describe the SDR route; the output branches for HDR and linear
captures select different intermediates, as detailed below. In particular,
the authored LDR LUT is not guaranteed to contribute to every output mode.

The stock 4.27 constructor defaults include:

| Control | Default |
| --- | ---: |
| Film slope | 0.88 |
| Film toe | 0.55 |
| Film shoulder | 0.26 |
| Film black clip | 0.0 |
| Film white clip | 0.04 |
| Blue correction | 0.6 |
| Expand gamut | 1.0 |
| Tone curve amount | 1.0 |

These are constructor defaults, not recovered game/view settings. Final
settings can override them. `FilmToneMap` also contains ACES-style glow and
red modification, AP0/AP1 conversions, pre/post desaturation, and a
parameterized log-domain toe/straight/shoulder curve. Replacing it with a
generic scalar "ACES fit" does not reproduce the source implementation.
Use the active code and supplied uniforms; the shader also contains disabled
alternatives and historical parameter examples in comments. [S06] [S07]

## Authored grading LUTs: layout, color space, and blending

The 4.27 shader's authored LUT sampling dimension is explicitly **16**,
independent of the generated LUT's dimension of 32. It samples at
`sRGBColor * (15/16) + (0.5/16)` to address cube texel centers. [S02]

The unwrapped layout places red along each slice's horizontal axis, green
vertically, and blue slices side by side horizontally. With integer cube
indices `(r, g, b)`, the corresponding image location is
`x = b * N + r`, `y = g`, before accounting for the image library's vertical
orientation. `UnwrappedTexture3DSample` performs two bilinear samples in
neighboring blue slices and interpolates between them: trilinear cube
sampling, not tetrahedral interpolation. The engine supplies a bilinear,
clamped sampler rather than trusting an asset's anisotropic sampler. [S08] [S04]

Although the texture contains **sRGB-encoded color values**, UE needs those
values read without an automatic sRGB texture decode. In the editor,
`UTexture2D::PostEditChangeProperty` sets `SRGB = false` and disables mipmaps
for `TEXTUREGROUP_ColorLookupTable`. This distinction between stored color
meaning and hardware texture decoding is essential when exporting/loading
LUT pixels. [S09]

LUT strength is a blend in the post-film **sRGB value domain**. For a single
authored LUT of effective strength `a`, the conceptual operation is:

```text
s = sRGB_encode(clamp(film_result_linear, 0, 1))
s_graded = (1 - a) * s + a * sample_authored_LUT(s)
film_result_linear = sRGB_decode(s_graded)
```

This describes the authored grading stage inside the LUT bake, before the
remaining output operations. It is not a linear-HDR interpolation between
the original scene render and a graded render. With multiple textures, the
shader sums their weighted samples at the same input coordinate; it does
not run them sequentially. [S02]

The CPU-side rules are also relevant to reproducing a view:

- `FSceneView::OverridePostProcessSettings` clamps `ColorGradingIntensity`
  to [0,1] and combines it with the incoming post-process blend weight.
- `FFinalPostProcessSettings::LerpTo` attenuates existing contributors by
  `1 - weight`, then adds/merges the new texture's weight. It switches
  directly to that texture for weight greater than `254/255`, or an empty
  contributor list. Thus successive overrides have order-dependent results.
- `GenerateFinalTable` reserves slot zero for procedural neutral, selects
  at most four distinct texture resources with the strongest weights,
  drops texture contributions below `1/512`, and renormalizes the retained
  weights. A negligible total falls back to neutral at full weight.
- Neutral means **no extra authored grading** at that stage. The generated
  LUT still contains the film/color/output transforms. [S10] [S11] [S04]

The view starts with base/project settings and blends world post-processing
for its location. Therefore a LUT reference and its saved asset intensity
alone are insufficient to recover the active contributor list for a frame.
Camera overrides and game-specific region systems need their own evaluation.
[S10]

## How an HDR scene pixel addresses the generated LUT

`PostProcessTonemap.usf::TonemapCommonPS` undoes `View.PreExposure`, applies
scene tint, combines bloom/dirt where enabled, applies the current exposure,
then applies vignette and multiplicative grain where enabled. It calls
`ColorLookupTable` with that result. Exposure comes from the eye-adaptation
resource, or the fixed-exposure fallback; it is not encoded in an authored
grading texture. Sharpening and chromatic fringe also operate outside the
LUT transform. [S03] [S12]

For the SDR path, the lookup can be summarized componentwise as:

```text
N = 32
black_bias = 0.18 * 2^((-444/1023) * 14)
           ~= 0.0026677191

encoded = clamp(log2((linear_color + black_bias) / 0.18) / 14
                + 444/1023, 0, 1)
uvw = encoded * ((N - 1)/N) + 0.5/N
output = sample_combined_LUT(uvw) * 1.05
```

The inverse used to bake this grid is
`linear_color = 0.18 * 2^((encoded - 444/1023) * 14) - black_bias`.
Its endpoints are zero and approximately **43.70524** in scene-linear units.
These numbers follow directly from the source log equations; they are not
measurements of a game. The transform handles scene values above one by
encoding them, rather than clamping HDR RGB to [0,1] before lookup. The upper
coordinate range is finite. [S03] [S13]

The generated LUT is normally a volume texture; the fallback uses the same
unwrapped sampler with `N = 32`. GPU filtering interpolates its entries.
Reproducing only the analytical math can therefore differ from reproducing
the generated LUT's resolution, quantization, and interpolation. [S03] [S08]

The default runtime texture format is `PF_A2B10G10R10`, with
`PF_R8G8B8A8` fallback if unsupported. The two final-linear scene-capture
modes request `PF_FloatRGBA`. A floating-point texture is an output-storage
choice; it does not by itself specify the input cube's coordinate encoding.
[S05] [S04]

`r.LUT.Size` exists on the C++ side with default 32, but **both examined 4.27
shaders hard-code `LUTSize = 32`**. The earlier snapshots do too. Do not infer
that changing this console variable alone gives a correct arbitrary-sized
LUT pipeline. Some nearby comments still say 16 x 16 / 256 x 16 even where
the executable code allocates the generated 32-cubed LUT. [S02] [S03] [S04]

## HDR output, linear captures, and bypasses

The 4.27 output device determines both the input coordinate encoding and
which color branch reaches the output. `GetTonemapperOutputDeviceParameters`
also accounts for scene-capture mode, HDR state, gamut, and display gamma.
[S12]

| Device | Generated LUT input | Output branch in the inspected implementation |
| --- | --- | --- |
| 0: sRGB | Log | Film result including authored LDR LUT grading, sRGB encoding |
| 1: Rec.709 | Log | Film/LDR-graded result, gamut conversion, Rec.709 encoding |
| 2: explicit gamma | Log | Film/LDR-graded result, gamut conversion, selected power curve |
| 3/4: 1000/2000-nit PQ | PQ | ACES output transform of pre-film `GradedColor`, gamut conversion, PQ |
| 5/6: 1000/2000-nit scRGB | PQ | Same PQ LUT route, then PQ-to-scRGB conversion in the screen shader |
| 7: Linear EXR | PQ | Pre-film `GradedColor`, gamut conversion and PQ intermediate, decoded afterward |
| 8: linear, no tone curve | PQ | Pre-film `GradedColor`, no final device gamma |
| 9: linear, with tone curve | PQ | `FilmColorNoGamma`, including authored LUT grading, gamut conversion, no final device gamma |

For these PQ-addressed modes, `ColorLookupTable` encodes
`linear_color * 100` with ST-2084, and the bake decodes PQ and divides by
100. This is **input addressing**, including for modes whose output is
linear. Output encoding and input addressing are separate decisions. [S02] [S03] [S07]

An important source-level consequence is that devices **3-8 use the saved
pre-film `GradedColor` branch**, rather than the later `FilmColor` modified
by the legacy authored LDR LUT block. That block's result therefore does
not feed those output branches in this implementation. Analytical HDR
grading still precedes `GradedColor`. Device 9 does use the film/LDR-graded
branch. Do not describe every HDR mode as simply the SDR result re-encoded
to PQ. [S02]

Other departures from the default desktop path:

- `USE_GAMMA_ONLY` bypasses the film/LUT lookup. It is selected for explicit
  gamma-only input or disabled tonemapper/post-processing show flags.
- `r.TonemapperFilm = 0` selects the legacy film computation during the
  desktop LUT bake. The LUT infrastructure still exists.
- Mobile's film path can use `AddCombineLUTPass`/`AddTonemapPass`, but the
  legacy mobile path uses `AddMobileTonemapperPass` and analytical
  `FilmPostProcess` instead. Desktop behavior is not universal across mobile.
- A replacing-tonemapper material can replace the standard path; an
  after-tonemapping material can modify its output. [S01] [S03] [S04] [S12] [S14]

## Cross-version comparison

The broad architecture is present in **all three inspected versions**:
32-cubed generated LUT, 16-cubed authored LUTs sampled after the film curve
in sRGB space, neutral plus up to four texture contributors, log SDR
addressing with a black offset, and the paired `/1.05` and `*1.05` scales.

The implementations are not numerically interchangeable:

- **4.26.2 versus 4.27.0:** the complete `PostProcessTonemap.usf` comparison
  differs only in the mobile FXAA/alpha-preservation condition. The
  `FilmToneMap` implementation in `TonemapCommon.ush` is unchanged; 4.27
  moves temperature helpers there and introduces a temperature-direction
  option plus the default-temperature skip in the LUT bake. The core
  authored LUT and output branches described above are shared.
- **4.18.3:** the same authored-versus-generated LUT distinction already
  exists. `ColorGrade` performs the AP1 grading conversion, then
  `FilmToneMap` is called through an earlier color-space arrangement.
  Its combine shader lacks the later `BlueCorrection`, `ExpandGamut`, and
  `ToneCurveAmount` controls and the device 7-9 branches. Its HDR addressing
  uses a different PQ scale convention, without the later explicit factor
  of 100 in `ColorLookupTable`. A newer shader should not be transplanted
  into that pipeline without checking its helpers and units.

Archive evidence, using member paths under each archive's
`UnrealEngine-<version>-release/` prefix:

| Version | Member path below `Engine/` | Relevant 1-based lines |
| --- | --- | --- |
| 4.18.3 | `Shaders/Private/PostProcessCombineLUTs.usf` | 195-218: grading; 233-294: decode/film; 298-409: authored LUT/output |
| 4.18.3 | `Shaders/Private/PostProcessTonemap.usf` | 66-86: runtime lookup; 468: lookup call |
| 4.18.3 | `Source/Runtime/Renderer/Private/PostProcess/PostProcessCombineLUTs.cpp` | 38-68: size/count; 775-863: contributor selection |
| 4.26.2 | `Shaders/Private/PostProcessCombineLUTs.usf` | 260-344: decode/film; 348-482: authored LUT/output |
| 4.26.2 | `Shaders/Private/PostProcessTonemap.usf` | 118-141: runtime lookup; 624: alpha condition |
| 4.26.2 | `Source/Runtime/Renderer/Private/PostProcess/PostProcessCombineLUTs.cpp` | 31-45: size/count; 298 onward: contributor selection |

## Implications for this add-on

The current [post-process importer][AddonPP] constructs a reusable compositor
group for a game-specific `ColorCorrectionLUTHDR`, samples a cube in clamped
normalized RGB, and blends its output with the input. Its own description
already says exposure, tonemapping, and volume blending are not reproduced.
It should continue to be understood as an isolated texture-sampling stage.

This stock-source probe does **not** establish that the game's
`ColorCorrectionLUTHDR` is a stock `ColorGradingLUT`, a generated combined
LUT, or a custom HDR grading cube. A half-float pixel format, cube dimensions,
and an `HDR` property name cannot settle the transfer function, input range,
or stage placement. Applying the stock 16-cubed LDR rules to that asset
without branch-specific evidence would be an inference.

For a future faithful reconstruction, the evidence needed is:

1. Identify the game's actual shader binding, LUT role, input shaper, output
   encoding, cube axes, and interpolation. Check a neutral texture and
   several known RGB/HDR inputs against that shader.
2. Recover the effective camera/volume settings and LUT contributors for the
   target view, including exposure, override flags, region weights, and film
   parameters. Saved map properties alone may not represent runtime state.
3. Reproduce the relevant branch's LUT bake and the exposure/effects outside
   it. Alternatively capture the generated LUT together with its exact
   input/output conventions and active settings.
4. Place the resulting transform correctly relative to Blender's view
   transform. UE's default SDR combined LUT already returns display-encoded
   RGB; passing it through another film/display transform would apply an
   additional transform. Authored-LUT-only handling needs the film and sRGB
   domain transitions shown above. This is a consequence of the source's
   color-space contract, not a validated Blender configuration from this probe.

## Verification and limitations

Verified by following CPU parameter binding and pass scheduling into the
shader's bake and screen-pixel lookup, reading the older ZIP members, and
comparing the complete three core shader files between 4.26.2 and 4.27.0.
The log-domain endpoints above were also evaluated from the inspected
constants. Source fingerprints are in the companion manifest.

No editor, renderer, shader compiler, or game was run. No screenshots were
matched and no GPU frame/LUT was captured. These findings establish the
local stock source behavior and identify what still requires game-specific
verification. This task changes documentation only; it does not modify
the add-on, engine sources, package artifacts, or version metadata.

## 4.27 evidence map

Links point to the installed source files at the first relevant line. Line
ranges are 1-based and refer to the fingerprinted local 4.27.0 snapshot.

| Ref | File / symbol | Lines |
| --- | --- | --- |
| [S01] | `PostProcessing.cpp`: normal/replacing tonemapper, FXAA, after-tonemap materials | 729-806 |
| [S02] | `PostProcessCombineLUTs.usf`: `CombineLUTsCommon` | 167-441; grading helpers at 42-147 |
| [S03] | `PostProcessTonemap.usf`: `ColorLookupTable`, `TonemapCommonPS` | 110-142, 354-658 |
| [S04] | `PostProcessCombineLUTs.cpp`: parameters, contributor selection, `AddCombineLUTPass` | 31-45, 139-230, 301-478 |
| [S05] | `ScenePrivate.h`: `CreateLUTRenderTarget`, `GetTonemappingLUT` | 1265-1313 |
| [S06] | `Scene.cpp`: post-process constructor defaults | 368-419 |
| [S07] | `TonemapCommon.ush`: nit scale, film curve, HDR transforms | 18-19, 126-247, 301-415 |
| [S08] | `PostProcessCommon.ush`: `UnwrappedTexture3DSample` | 167-180 |
| [S09] | `Texture2D.cpp`: LUT texture editor settings | 262-267 |
| [S10] | `SceneView.cpp`: LUT override and final view setup | 1623-1626, 1766-1844 |
| [S11] | `FinalPostProcessSettings.h`: `LerpTo`, contributor management | 99-164 |
| [S12] | `PostProcessTonemap.cpp`: permutations, output mode, resource binding | 157-169, 444-491, 649-707, 750-779 |
| [S13] | `GammaCorrectionCommon.ush`: `LogToLin`, `LinToLog` | 76-105 |
| [S14] | `PostProcessing.cpp`: mobile film versus legacy path | 1523-1524, 2032-2128 |

[Manifest]: UE4_TONEMAPPING_LUT_SOURCE_MANIFEST.json
[AddonPP]: ../addon/formats/ue_map/post_process.py
[S01]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Renderer/Private/PostProcess/PostProcessing.cpp:729>
[S02]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Shaders/Private/PostProcessCombineLUTs.usf:167>
[S03]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Shaders/Private/PostProcessTonemap.usf:120>
[S04]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Renderer/Private/PostProcess/PostProcessCombineLUTs.cpp:301>
[S05]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Renderer/Private/ScenePrivate.h:1265>
[S06]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Engine/Private/Scene.cpp:368>
[S07]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Shaders/Private/TonemapCommon.ush:132>
[S08]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Shaders/Private/PostProcessCommon.ush:167>
[S09]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Engine/Private/Texture2D.cpp:262>
[S10]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Engine/Private/SceneView.cpp:1623>
[S11]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Engine/Public/FinalPostProcessSettings.h:99>
[S12]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Renderer/Private/PostProcess/PostProcessTonemap.cpp:444>
[S13]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Shaders/Private/GammaCorrectionCommon.ush:76>
[S14]: <A:/programs/UE4 source/UnrealEngine-4.27.0-release/Engine/Source/Runtime/Renderer/Private/PostProcess/PostProcessing.cpp:2032>
