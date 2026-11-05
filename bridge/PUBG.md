# PUBG: BATTLEGROUNDS

Tested 24 October 2026 in Blender 5.1.2 using
`GAME_PlayerUnknownsBattlegrounds`. Use that CUE4Parse title setting rather
than substituting a stock UE version for this customized fork.

The install root was `A:/SteamLibrary/steamapps/common/PUBG`; game packages
were found under `TslGame/Content/Paks`. The supplied AES key mounted all 411
readers, exposing 518,811 files and 7,876 distinct logical UMAP paths. A keyless
control mounted no readers/files. Private paths and credentials remain in
`.local/pubg-tests/games.private.json` and the main private audit configuration.
The shipped profile template leaves local inputs blank.

## Import checks

| Asset/sample | Result |
|---|---|
| Female base body | 7,817 vertices; 218 bones; every vertex weighted; finite evaluated geometry |
| Male base body | 7,257 vertices; 211 bones; every vertex weighted; finite evaluated geometry |
| Vikendi wooden crate | 548 vertices; 274 polygons; finite geometry |
| Baltic grid tile `Unimportant_Grid-Level_1-2_0-0_1-0_1-1` | 51 mesh placements and 3 custom box probes imported; no missing mesh assets |
| Baltic grid tile `Unimportant_Grid-Level_1-2_1-1_1-0` | 12 mesh placements and 10 custom box probes imported; no missing mesh assets |

Both mesh and map geometry tests also ran without the supplied `TslGame.usmap`.
The three mesh samples worked, but all 13 custom probes were omitted without
mappings. Therefore mappings are optional for those mesh samples, but useful
for establishing native bases of custom component classes. Keep the mapping
selected for broader map coverage.

The existing generic normalizer accepted only the literal native box/sphere
probe names. PUBG's `BoxReflectionCaptureSAComponent` decodes as
`UBoxReflectionCaptureComponent` when its mapping is available. The normalizer
now accepts decoded box/sphere native subclasses, using the existing
approximate Blender probe conversion. It does not infer a probe from an
unverified name. The fixture checks both native subclasses and rejection of an
untyped UObject with the same PUBG name. PUBG-specific lighting masks and
Unreal capture/render parity remain outside that approximation.

## Inventory limits

All 7,876 map headers read successfully: 2,282,722 exports, 1,583 raw class
names, and no unresolved header class references. A further 190 representative
classes were sampled, including 105 names beginning with `*`. None logged a
parser error, but the obfuscated classes returned generic UObject instances;
that does not establish their native format or scene role. Their raw names,
properties, examples and owned children remain in the audit for review.

These checks validate the tested assets and emitted map subset. They do not
establish complete scene rendering or coverage of obfuscated classes, runtime
spawning, effects or game shaders. Material discovery can also report script
default dependencies that are not stored game assets.

The full header inventory and refreshed class-support ratings are included in
`.local/all-umap-audit/report/`. No add-on or release version was bumped.
