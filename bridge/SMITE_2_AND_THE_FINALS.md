# SMITE 2 and THE FINALS

## THE FINALS mapping follow-up, 29 October 2026

`5.7.4-1432394+discovery_12.00.x-Discovery.usmap` was tested against the same
installed game with `GAME_TheFinals`. All 236 original component/structural
samples decoded without logged parser errors or sample-read failures, compared
with 18 error-producing samples using the previously selected August mapping.
The supplied mapping remains a user input; it is not bundled with the add-on.

The new mapping recovered all 263 fractured-component mesh references in
`MP_LTM_HeavyHitters_01_Temp.umap`. Blender 5.1.2 imported all 353 static-mesh
placements in that map, including those 263 fractured components, and all 33
in `MainMenu_ClubScene.umap`. Another 26 selected placements across four maps
covered Discovery, Embark fractured, Cosmetic destructible and raytraced-light
mesh subclasses. All 412 placements had nonempty, finite geometry, no missing
mesh assets and matching world matrices. These are authored intact mesh
placements; game fracture/damage simulation is not reproduced.

The bridge probe covered six maps with the new mapping. Three still contained
46 components without mesh references in total (42 Discovery static, three
Cosmetic destructible and one native static component); no geometry is claimed
for those rows. The first five maps were also re-exported using the old mapping,
confirming the reduction from 656 reference-less components to 29 on those
five maps. The old-mapping run on the sixth, large arena tile was stopped after
it exceeded 16 GiB of memory; it is excluded from the paired comparison.

Blender geometry validation disabled textures. Generic material inventories
were built for THE FINALS, but texture appearance and complete-scene visual
parity were not validated. Existing stored test inputs were preserved; the new
mapping was selected in the separate `.local/mesh-gaps-2026-10-29/` test config.
The audit report folder contains a dated follow-up with machine-readable
results; its original October 26 catalogue remains a historical snapshot.

## Original validation, 24 October 2026

Tested 24 October 2026 with Blender 5.1.2 and the current workspace bridge.
The profile templates leave installation paths, AES keys and mappings blank.
Private test inputs remain under `.local/title-expansion-2026-10-24/` and
`.local/all-umap-audit/games.private.json`; credentials are excluded from reports.
No add-on or package version was changed.

| Title | CUE4Parse profile | AES | Mappings used | Map headers read |
|---|---|---|---|---:|
| SMITE 2 | `GAME_UE5_5` | Required | `5.5.4-1598479-Hemingway.usmap` | 210 |
| THE FINALS | `GAME_TheFinals` | Required | `507_TheFinals_21_08_26.usmap` | 1,268 |

The supplied SMITE 2 mapping is stored one level above the `Windows` install
root. All headers read, and Aladdin, Genie and a pillar imported with finite
geometry; both characters had armatures and every vertex was weighted.
Some hair/overlay textures were unavailable. The Aladdin test map imported
geometry but retained five empty HWSkeletalMeshComponent placements. Parser
logging found errors in 6 of 83 sampled component/structural classes. Thus this
mapping is usable for tested assets, with incomplete custom-class decoding.

THE FINALS skeletal clothing and character samples and a static helmet passed
geometry/rig assertions. The ClubScene menu sample imported its mesh
placements. A HeavyHitters scene imported ordinary meshes but retained **263
empty fractured-component placements**. Its zero missing-assets counter does
not establish complete scene coverage. The supplied mappings were compared
against the same 236 class samples:

| Mapping | Samples logging parser errors |
|---|---:|
| `5.7.4-1371191+discovery_11.09.x_ue57-Discovery.usmap` | 27 |
| `5.7.4-1418508+pioneer_2.00.x-PioneerGame.usmap` (ARC Raiders) | 47 |
| `507_TheFinals_21_08_26.usmap` | 18 |

The final file was selected for stored test inputs and rechecked in Blender.
It improves coverage but does not repair the remaining fractured-mesh,
Discovery/Embark component layouts or missing schemas. A parser can log a
deserialization error and still return a partial UObject, so throwing no
exception is insufficient validation.

HW/Discovery/Embark mesh subclasses already use the generic mesh handler
through their decoded native base types. Adding another class-name alias does
not recover unread properties or missing geometry. Runtime destruction,
listener systems, outlines and effects remain separately assessed.

The updated audit retains the original 16 inventories, includes every map
header from these two titles, and refreshes source-based ratings to the current
implementation. It distinguishes the new Rebirth collision and Niagara
resource workflows and spline-brush outline support from their remaining gaps.
The HTML document, CSVs, parser diagnostics and representative Blender results
are under `.local/all-umap-audit/report/`.
