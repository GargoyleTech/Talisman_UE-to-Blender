# Prefab assembly and static destruction geometry

Updated 29 October 2026. These paths use the existing **Import models** switch;
there is no additional operator or physics simulation.

## Assembly ownership and prefab recovery

`PrefabComponent` imports as an attachment/transform node. Its `ue_prefab`
metadata records the referenced serialized members and any recovery warning.
An explicit `PrefabInstancesMap`, including an empty map, is authoritative:
the importer never expands a complete template over those authored choices.
Actor `Children` and component attachments also identify materialized prefab
members. This preserves existing transforms and avoids duplicate geometry.

When no serialized members exist, a readable `PrefabAsset.PrefabContent` T3D
template can recover explicitly authored static meshes, skeletal meshes,
ordinary local lights, material overrides and scene-component hierarchy.
Recovered actor roots attach beneath the placed prefab component. Recovery
uses a bounded text parser; it does not evaluate code. Unknown roots, generated
Blueprint components, nested prefab templates and construction scripts need
separate handling. Malformed templates retain the prefab node and a warning.
Structured Prefabricator assets without serialized children remain a reported
gap, rather than silently being treated as fully reconstructed.

`EndAssetActor` and `TresInstanceActor` are exported as `SceneAssembly` records.
The map root's `ue_scene_assemblies` metadata retains their resource references,
root components and instance-component references. Sampled Rebirth/Remake
`EndAssetActor` instances hold resource packs rather than prefab placements.
Sampled KH3 `TresInstanceActor` instances own already supported ISM/HISM
placements. These records do not create another copy of the referenced assets.
General repeated level packages and arbitrary `LevelTransform` handling remain
outside this change.

## Destruction previews

Exact `GeometryCollectionComponent` and `DestructibleComponent` classes route
through shared static-mesh placement, with their original `SourceType` retained.
Existing mesh caching, placement, attachments, visibility and material overrides
remain applicable. Blender objects retain `ue_destruction_preview` to distinguish
these surfaces from ordinary static meshes.

- **Chaos geometry collections:** conventional vertex/index resources or managed
  arrays are assembled using each vertex's rigid-piece bone mapping and the
  asset's complete rest-transform hierarchy. UVs, material sections, vertex
  colors and tangent frames are retained. Mirrored piece transforms adjust
  handedness/winding; malformed indices, streams or cyclic hierarchies fail
  with a diagnostic. Marvel's primary conventional resource is selected,
  matching the bundled conversion library's resource selection.
- **Apex destructible meshes:** only triangles belonging to the intact root
  chunk (Apex chunk zero, skeletal bone one) are retained. Unused vertices are
  compacted and sections rebuilt. This avoids overlaying the intact surface
  with all fractured child chunks; the resulting object requires no armature.

These are static asset rest/intact previews. Damage states, fracture simulation,
Chaos fields, runtime removal and component-specific rest-transform overrides
are not evaluated. Serialized `RestTransforms` remain available on the placed
object as `ue_rest_transforms`. Nanite-only geometry collections need another
decoder; Auto can use readable conventional surfaces, while an unsupported
native-only request reports an error.

## Validation

- `bridge/GeometryTests`: rest hierarchy composition with rotation and nonuniform
  scale, cycle/invalid-parent rejection, root-chunk selection and vertex
  compaction, exact class routing and existing binary-transport checks.
- `bridge/blender_scene_assemblies_test.py`: transformed prefab recovery,
  material override parsing, malformed/non-finite text rejection, serialized
  member duplicate guard, shared source geometry, UVs/material slots and
  preview tags. Passed in Blender 4.5.3 LTS and 5.1.2 with 13 real decoded
  destruction assets from eight games.
- Those assets comprise four Chaos collections (Marvel Rivals and Hogwarts
  Legacy) and nine Apex assets (AMID EVIL, Anomalous, Dragon Quest XI S Demo,
  Little Nightmares II Demo, Moss and PUBG). This is representative validation,
  not an exhaustive scan of every destruction asset or complete scene.
- Mounted end-to-end sessions also validate binary geometry transport and real
  component placement. Sampled Moss instances explicitly clear their mesh in an
  intermediate template; that empty override is respected even though the
  deeper base template's destructible asset is independently readable.
- The sampled map payloads contain 117 Cosmic Shake, nine Anomalous and 53 PUBG
  prefab components. Their serialized members are preserved without template
  duplication. The T3D fallback is fixture-tested against the same explicit
  component/property schema; it is not evidence that these existing maps
  required additional geometry.

Game-authored meshes, templates, paths and local validation reports remain in
the ignored `.local/assembly-destruction/` folder. No version metadata is changed.
