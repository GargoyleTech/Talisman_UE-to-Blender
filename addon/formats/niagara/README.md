# Rebirth Niagara import

In **File > Import > Talisman > FF7R**, choose **Niagara** under Rebirth.
Configure the Rebirth installation, Oodle and mapping in Talisman's preferences.
The browser starts in `End/Content/Effect`. Change **Asset Folder** and choose
**Refresh Assets** to scan elsewhere.

Rebirth's skeletal mesh importer reads resident effects from the character
Blueprint. It derives the attachment socket and relative transform from the
cooked record. The standard Red XIII character uses this path for his tail fire.
The cutscene importer's **Niagara systems** option is enabled by default. It
reads the companion effect sequence and uses the actor's transform and
activation tracks to place and start supported Niagara systems.

In Rebirth's **UMAP** importer, turn on **Niagara systems** to import placed map
effects. It is off by default. You can select an effect level directly or use
the map's streaming options to include effect sublevels. Deferred loading
regions remember the setting. Map effects use their cooked component
transforms. Repeated unreadable systems produce one set of fallback meshes
per map.

Map placements also read numeric values from uncompressed Niagara
`OverrideParameters` stores. Each placement supplies these values to its
system's matching parameter bindings. Imported simulations record the
decoded values in their Niagara manifest. Unsupported stores use cooked
system defaults.

On a readable system, the importer builds a Geometry Nodes simulation from the
cooked particle programs. Start playback from the beginning of the scene or
sequence so Blender can evaluate the simulation. The add-on includes DXC for
reading Rebirth's cooked DXIL shaders. Blender builds that lack a required
Geometry Nodes feature use the mesh fallback.

Supported Rebirth CPU fog probes, including the Fog emitter of
`FX_EV_GOLDE_4885_FireWorkA_04`, use Blender volume grids. The preview reads
the cooked probe's animated position, radius, density and color. Blender
approximates Unreal's volumetric lighting and overlapping probes.

When the simulation cannot be built, Talisman imports the system's readable
mesh references at the origin. Objects with different renderer materials can
share the same mesh datablock. The console shows the reason for the fallback.

## RM_Particle materials

Rebirth imports build an editable Blender shader for `RM_Particle` and
its `RMI_Particle_*` variants. This applies to direct static and skeletal mesh
imports, package-backed map meshes, and Niagara mesh, sprite and ribbon
renderers. Niagara uses the renderer's cooked texture overrides and recovered
constants. Simulated meshes and sprites also drive the material from their
readable independent parameter lanes. The mesh fallback uses cooked material
defaults for those lanes. Texture import packs the authored images. Other
Niagara shader families use the generic material inventory.

**Preferences > Add-ons > Talisman > Rebirth > Always Import All Material
Switches** keeps the supported shader branches available for editing. With
the preference off, the importer builds the active branches. The material
keeps the cooked variant name, switch set, and blend and pass settings in its
custom properties.

The variant catalog comes from the 259 cooked assets under
`End/Content/Renderer/MaterialInstance/Particle/`. The `RM_Particle` master
supplied the defaults for 53 scalar, 23 vector, nine texture and three
deformation-buffer parameters.
The material resource hashes resolve to 260 maps in
`ShaderArchive-End-PCD3D_SM6.ushaderbytecode`. DXC disassembly of representative
mesh shaders and their uniform expressions established the following inputs.

| Cooked input | Blender use |
| --- | --- |
| Independent parameter `0.y` and `0.z` | Particle coverage and the seed for UV offset variation |
| `1.rgb`, `1.w`, `2.rgb` | Emissive top tint, luminance, and bottom tint |
| `3.rgba` | Lit tint and opacity |
| `4.xyzw` | Emissive, opacity, visibility, and distortion-distance tone offsets |
| `5.x` | UV offset scale |
| `Diffuse`, `Normal`, `Occlusion`, `Opacity` | Diffuse color, reconstructed BC5 detail normal, occlusion, and red-channel opacity |
| `Emissive`, `Visibility0`, `Visibility1`, `Distance`, `Transmittance` | Additive radiance, paired red-channel visibility masks, UV distortion, and transmission tint |
| `DeformContext0`–`DeformContext2` | Cooked geometry-stage resource bindings. Supported `DeformContext0` vertex animation is imported by Geometry Nodes. |

The `Emit` mesh, sprite and ribbon pixel shaders (archive entries `4366`,
`4364` and `4363`) sample emissive radiance and write zero alpha.
`FX_EV_GOLDE_4885_FireWorkC_Far_01` uses this variant on its sprite trails
with `FX_R_Spark_05E_T` as the `Emissive` override. The `Emit_Visibility` shader (`4381`)
multiplies the two mask channels before applying its tone curve. The `Lit_None`
shader (`2948`) samples red for opacity. The `Detail_Emit_Distortion` shader
(`12207`) reads normal RG, reconstructs Z and uses the Distance sample for
coordinate displacement. The mesh stage paired with `Emit` (`2862`) supplies
the coverage and identifier context from independent parameter `0`.

Blender approximates Rebirth's lighting modes and screen-space effects. The
port uses surface UV displacement for distortion and a nearest frame for
flipbooks. Scene-depth soft intersections, custom depth and blur passes,
emitter-variable material bindings, and the game's exposure compensation
remain outside the material preview. Deformation is handled by the existing
Niagara geometry import when its cooked binding is supported.

## Scripted import

```python
bpy.ops.import_scene.ff7r_rebirth_niagara_game_packages(
    virtual_path="End/Content/Effect/Character/Player/PC0004_RedXIII_Body/Particle/FX_PC0004_TailFire_01.uasset",
    scale_factor=0.01,
    max_texture_resolution=1024,
)
```

An explicit mounted path or `/Game/...Asset.Asset` object path bypasses the
browser. Use the skeletal mesh importer to attach the effect to its character.
