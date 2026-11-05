# Unreal Engine compositor nodes

In Blender 5.0 or later, open the Compositor and choose **Add → Unreal Engine**.
The menu contains **Volume LUT** and the individual Rebirth SDR compositor
groups. Configure the game's paths, mappings and Oodle library in the add-on
preferences, as for the shader texture browser.

The Volume LUT node uses the same game selector, folder/search browser,
selection controls and asynchronous package bridge as Unreal Engine Texture.
It lists `VolumeTexture` assets. Search by package or object name, highlight
or check LUTs, and press **Load LUT(s)**. Multiple checked entries create
additional nodes. Initial indexing can continue in the background, and names
containing `Volume` or `LUT` are scanned first. Refresh rebuilds the index.

The loader currently accepts readable **32 × 32 × 32 `PF_FloatRGBA`** volumes;
other listed formats and sizes report an explicit unsupported-format error.
RGB half-floats are preserved in a packed 1024 × 32 Non-Color atlas. LUT alpha
is ignored and atlas alpha is set to one, because the game LUTs use zero alpha.
The packed image survives save/reopen; browsing again requires the add-on and
configured game packages. Volume thumbnails are currently unavailable.

Connect the input color coordinates to **Coordinates**. **Color** returns the
sampled RGB with the input alpha carried separately. For the Rebirth first LUT,
the coordinates and output use PQ encoding; a different LUT may use another
color space. **Atlas** exposes the packed image for the Rebirth stage groups
that take a LUT atlas.
Sampling is clamped and trilinear. The node does not implicitly apply exposure,
PQ encoding, tone mapping, or a display transform.

The Rebirth menu entries expose the individual experimental stages: input
exposure, vignette/PQ, first-LUT sampling, brightness/output-LUT sampling, and
Blender output. Their socket names identify how they connect. The first-LUT
stage and brightness/output stage accept the Volume LUT node's **Atlas** output;
the Volume LUT node can also perform the first lookup directly. The first LUT
may be a per-view override; the output LUT can be selected by its engine asset
name. No game asset is included in the add-on.

The vignette needs `TEXCOORD1`-equivalent XYZ data, which has not been recovered
from the original vertex shader; vignette defaults to zero. The stage groups omit
glare, HUD, blue-noise dither and shared 2×2 sampling. See the workspace's
`experiments/rebirth_tonemap/README.md` for the color-domain assumptions and
evidence behind the captured path.
