# Listed game profiles and demo map components

Tested 26 October 2026. Profile labels omit “Demo”; every audit entry below identifies the demo build actually inspected. Per the requested compatibility assumption, the tested CUE4Parse versions and observed texture-parameter conventions are used for the release-named profiles. Release executables, packages and AES keys were not tested here.

The templates leave machine-specific paths and required keys/mappings blank. Inputs proven unnecessary show `n/a`. Keys and game mapping files are not distributed. Existing profile edits and deliberate deletions survive template upgrades; Reset to Template restores these defaults.

## Profile settings

| Listed profile | CUE4Parse setting | AES | .usmap |
|---|---|---|---|
| DRAGON QUEST XI S | `GAME_DragonQuestXI` | n/a | n/a |
| Little Nightmares II | `GAME_UE4_24` | Supply a build-matched key | n/a |
| OCTOPATH TRAVELER II | `GAME_UE4_27` | n/a | n/a |
| Tales of Arise | `GAME_UE4_20` | Supply a build-matched key | n/a |
| Stellar Blade | `GAME_StellarBlade` | n/a | Supply compatible mappings |
| OCTOPATH TRAVELER 0 | `GAME_OctopathTraveler0` | Supply a build-matched key | Supply compatible mappings |
| Five Laps at Freddy's | `GAME_UE4_27` | Supply a build-matched key | n/a |
| TEKKEN 8 | `GAME_UE5_2` | n/a | Supply compatible mappings |

The Octopath Traveler 0 demo entry uses a different AES key from the saved release entry. Tekken's selected file was `5.2.1-0+UE5-Polaris.usmap`; `Mappings.usmap` also decoded the earlier samples, while `Mappings (1).usmap` failed. Stellar Blade used `4.26.2-0+++UE4+Release-4.26-SB.usmap`; Octopath 0 used `5.4.2-0+UE5-Octopath_Traveler0.usmap`.

## Texture defaults

These are observed Unreal **parameter labels**, not filename guesses. Only unambiguous base-color and main-normal labels are seeded. Packed-map channels, toon layers, VAT, layered masks, material functions and direct unlabeled texture references retain the existing generic inventory behavior; the presets do not claim to reconstruct the original shaders.

| Profile | Albedo alternatives, in priority order | Main normal alternatives |
|---|---|---|
| DRAGON QUEST XI S | `DiffuseMap` | `NormalMap` |
| Little Nightmares II | No labeled match in samples | No labeled match in samples |
| OCTOPATH TRAVELER II | `ColorMap` | `NormalMap` |
| Tales of Arise | `Albedo_Map`, `DiffuseTexture`, `BaseColor` | `Normal_Map`, `NormalMapTexture` |
| Stellar Blade | `Basecolor_Texture` | `Normal_Texture` |
| OCTOPATH TRAVELER 0 | `ColorMap`, `Diffuse` | `NormalMap` |
| Five Laps at Freddy's | `Color` | `Normal` |
| TEKKEN 8 | `BaseColor_A`, `tx01_BaseColor` | `BaseNormal_A`, `tx04_Normal` |

## Inventory and interpretation

All **2,046 UMAPs** were read, covering **1,106,261 export records** and **445 game/component rows**. The **486 representative component/structural samples** produced 6 error-logging sample classes, retained below. Unknown game classes can deserialize as a generic UObject; absence of an exception does not establish native layout support.

“Full core role” means the implemented serialized placement/data role, not complete Unreal rendering or runtime behavior. “Partial” includes approximations, actor subsets and parser-incomplete samples. “Candidate” includes confirmed visual gaps and explicitly provisional custom classes. “Outside scope” means no independent visual object is required; parser, default and attachment metadata can still be necessary.

Counts are raw exports and map appearances, not extra rendered meshes. Owned actor/component and backing-asset counts overlap. Each component table includes every class classified as a component for that game; other object/actor/metadata classes remain in the full UMAP Object Class Support Audit.

## DRAGON QUEST XI S Demo

907 maps; 479,454 exports; 95 component classes. 0 of 100 representative component/structural samples logged parser errors.

Native static/skeletal placement, lights and text are readable. Jack-prefixed Matinee, interaction, camera and gameplay helpers are assessed individually; importing render children does not execute those systems.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 96 | 54 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 389 | 66 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `HierarchicalInstancedStaticMeshComponent` | 111 | 3 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `InstancedStaticMeshComponent` | 92 | 9 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 3,773 | 175 | Full core role | `PointLightComponent` |
| `SkeletalMeshComponent` | 17,033 | 312 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 323 | 80 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 59,770 | 432 | Full core role | `StaticMeshComponent` |
| `ArrowComponent` | 4,366 | 248 | Partial | Transform and helper components |
| `BillboardComponent` | 1,155 | 56 | Partial | Transform and helper components |
| `BoxComponent` | 1,830 | 186 | Partial | Transform and helper components |
| `BoxReflectionCaptureComponent` | 289 | 52 | Partial | `BoxReflectionCaptureComponent` |
| `BrushComponent` | 15,176 | 576 | Partial | Transform and helper components |
| `CameraComponent` | 1,954 | 187 | Partial | `CameraComponent` |
| `CapsuleComponent` | 2,130 | 203 | Partial | Transform and helper components |
| `ChildActorComponent` | 238 | 54 | Partial | Transform and helper components |
| `DecalComponent` | 221 | 11 | Partial | `DecalComponent` |
| `DrawSphereComponent` | 798 | 54 | Partial | Transform and helper components |
| `LandscapeComponent` | 934 | 36 | Partial | `LandscapeComponent` |
| `MaterialAccessComponent` | 51 | 41 | Partial | Materials and texture data |
| `MaterialBillboardComponent` | 150 | 33 | Partial | Materials and texture data |
| `SceneComponent` | 8,456 | 513 | Partial | Transform and helper components |
| `SphereComponent` | 2,280 | 229 | Partial | Transform and helper components |
| `SphereReflectionCaptureComponent` | 399 | 54 | Partial | `SphereReflectionCaptureComponent` |
| `SplineComponent` | 1,008 | 57 | Partial | `SplineComponent` |
| `SplineMeshComponent` | 1,297 | 11 | Partial | `SplineMeshComponent` |
| `TextRenderComponent` | 2,727 | 284 | Partial | `TextRenderComponent` |
| `AtmosphericFogComponent` | 53 | 53 | Candidate | World lighting and atmosphere |
| `CableComponent` | 14 | 4 | Candidate | Cables and ropes |
| `DestructibleComponent` | 450 | 41 | Candidate | Destruction and collections |
| `ExponentialHeightFogComponent` | 52 | 52 | Candidate | World lighting and atmosphere |
| `JackAnimMontageWaiterComponent` | 93 | 90 | Candidate | Game specific exports needing review; provisional review |
| `JackAnimNotifyComponent` | 1,892 | 288 | Candidate | Game specific exports needing review; provisional review |
| `JackArmIKComponent` | 7 | 5 | Candidate | Game specific exports needing review; provisional review |
| `JackAttitudeControlComponent` | 33 | 20 | Candidate | Game specific exports needing review; provisional review |
| `JackBattleAIComponent` | 136 | 96 | Candidate | Game specific exports needing review; provisional review |
| `JackBoxComponent` | 4 | 1 | Candidate | Game specific exports needing review; provisional review |
| `JackCapsuleComponent` | 21 | 16 | Candidate | Game specific exports needing review; provisional review |
| `JackCharacterCapsuleComponent` | 1,809 | 287 | Candidate | Game specific exports needing review; provisional review |
| `JackCharacterMeshComponent` | 1,892 | 288 | Candidate | Game specific mesh components |
| `JackCharacterUIComponent` | 138 | 98 | Candidate | Game specific exports needing review; provisional review |
| `JackDitherHideComponent` | 16 | 5 | Candidate | Game specific exports needing review; provisional review |
| `JackEquipmentControlComponent` | 340 | 127 | Candidate | Game specific exports needing review; provisional review |
| `JackFootIKComponent` | 1,777 | 277 | Candidate | Game specific exports needing review; provisional review |
| `JackFriendAnimationSMComponent` | 93 | 90 | Candidate | Game specific exports needing review; provisional review |
| `JackFukidasiComponent` | 1,742 | 282 | Candidate | Game specific exports needing review; provisional review |
| `JackGroundAffectComponent` | 94 | 91 | Candidate | Game specific exports needing review; provisional review |
| `JackInteractiveActorComponent` | 2,565 | 336 | Candidate | Game specific exports needing review; provisional review |
| `JackInteractorComponent` | 1,836 | 283 | Candidate | Game specific exports needing review; provisional review |
| `JackLoadReductionComponent` | 1,742 | 282 | Candidate | Game specific exports needing review; provisional review |
| `JackLocatorAccessComponent` | 11 | 11 | Candidate | Game specific exports needing review; provisional review |
| `JackMaterialCoordinatorComponent` | 1,892 | 288 | Candidate | Game specific exports needing review; provisional review |
| `JackMatineeControlComponent` | 3,236 | 289 | Candidate | Game specific exports needing review; provisional review |
| `JackMiniMapCameraComponent` | 40 | 17 | Candidate | Cameras and cinematic data |
| `JackMiniMapTargetComponent` | 278 | 90 | Candidate | Game specific exports needing review; provisional review |
| `JackMonsterAnimationSMComponent` | 43 | 17 | Candidate | Game specific exports needing review; provisional review |
| `JackMonsterGeneratorComponent` | 592 | 24 | Candidate | Game specific exports needing review; provisional review |
| `JackMonsterPartyLotteryComponent` | 43 | 17 | Candidate | Game specific exports needing review; provisional review |
| `JackPlayableCharacterCapsuleComponent` | 94 | 91 | Candidate | Game specific exports needing review; provisional review |
| `JackPlayableMovementComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `JackPlayerCameraComponent` | 94 | 91 | Candidate | Cameras and cinematic data |
| `JackPlayerMovementComponent` | 93 | 90 | Candidate | Game specific exports needing review; provisional review |
| `JackPropsComponent` | 1,704 | 273 | Candidate | Game specific exports needing review; provisional review |
| `JackReservedEffectComponent` | 1,892 | 288 | Candidate | Effect presets and authored scene rigs |
| `JackSphereComponent` | 89 | 10 | Candidate | Game specific exports needing review; provisional review |
| `JackTalkComponent` | 1,892 | 288 | Candidate | Game specific exports needing review; provisional review |
| `JackTextureFolderComponent` | 25 | 23 | Candidate | Game specific exports needing review; provisional review |
| `JackTimeComponent` | 1,892 | 288 | Candidate | Game specific exports needing review; provisional review |
| `JackVehicleRiderComponent` | 1,892 | 288 | Candidate | Game specific exports needing review; provisional review |
| `LandscapeSplinesComponent` | 4 | 4 | Candidate | Terrain |
| `LightingRootComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `LightmassPortalComponent` | 10 | 3 | Candidate | Lighting guidance and animation |
| `ManaComponent` | 7 | 6 | Candidate | Game specific exports needing review; provisional review |
| `ModelComponent` | 14 | 6 | Candidate | BSP and model geometry |
| `ParticleSystemComponent` | 4,942 | 247 | Candidate | Visual effects |
| `PostProcessComponent` | 1 | 1 | Candidate | Post processing and baked lighting |
| `SceneCaptureComponent2D` | 2 | 2 | Candidate | Cameras and captures |
| `SceneCaptureComponentCube` | 5 | 3 | Candidate | Cameras and captures |
| `SkyLightComponent` | 18 | 18 | Candidate | World lighting and atmosphere |
| `TimelineComponent` | 57 | 10 | Candidate | Authored animation curves |
| `WindDirectionalSourceComponent` | 80 | 80 | Candidate | World lighting and atmosphere |
| `AudioComponent` | 2 | 2 | Outside scope | Audio and middleware runtime |
| `CharacterMovementComponent` | 1,225 | 74 | Outside scope | Gameplay and service runtime |
| `JackAutoLookAtComponent` | 94 | 91 | Outside scope | Gameplay and service runtime |
| `JackCharacterMovementComponent` | 1,798 | 287 | Outside scope | Gameplay and service runtime |
| `JackEncountTriggerCapsuleComponent` | 93 | 90 | Outside scope | Gameplay and service runtime |
| `JackLookAtComponent` | 1,783 | 285 | Outside scope | Gameplay and service runtime |
| `JackNavModifierComponent` | 188 | 31 | Outside scope | AI and navigation runtime |
| `JackOverlappedActorComponent` | 103 | 22 | Outside scope | Gameplay and service runtime |
| `LandscapeHeightfieldCollisionComponent` | 934 | 36 | Outside scope | Collision and physics internals |
| `NavModifierComponent` | 84 | 9 | Outside scope | AI and navigation runtime |
| `RotatingMovementComponent` | 46 | 3 | Outside scope | Gameplay and service runtime |
| `SQEXSEADAutoSeComponent` | 1,835 | 283 | Outside scope | Audio and middleware runtime |
| `SQEXSEADLayoutComponent` | 179 | 17 | Outside scope | Audio and middleware runtime |
| `SQEXSEADVolumeComponent` | 371 | 19 | Outside scope | Audio and middleware runtime |

## Little Nightmares II Demo

82 maps; 51,016 exports; 66 component classes. 0 of 72 representative component/structural samples logged parser errors.

Native meshes, foliage, lights, decals and authored splines use existing handlers. Dollhouse camera/control and Tar volume helpers do not inherit native support just from their names. Sampled materials expose direct texture references without parameter labels, so this profile leaves PBR matches empty.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `FoliageInstancedStaticMeshComponent` | 260 | 35 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `HierarchicalInstancedStaticMeshComponent` | 9 | 3 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `InstancedStaticMeshComponent` | 22 | 6 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 90 | 29 | Full core role | `PointLightComponent` |
| `SkeletalMeshComponent` | 159 | 35 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 762 | 55 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 13,457 | 75 | Full core role | `StaticMeshComponent` |
| `ArrowComponent` | 21 | 13 | Partial | Transform and helper components |
| `BillboardComponent` | 111 | 41 | Partial | Transform and helper components |
| `BoxComponent` | 1,076 | 58 | Partial | Transform and helper components |
| `BoxReflectionCaptureComponent` | 1 | 1 | Partial | `BoxReflectionCaptureComponent` |
| `BrushComponent` | 643 | 59 | Partial | Transform and helper components |
| `CameraComponent` | 6 | 5 | Partial | `CameraComponent` |
| `CapsuleComponent` | 102 | 49 | Partial | Transform and helper components |
| `ChildActorComponent` | 1 | 1 | Partial | Transform and helper components |
| `CineCameraComponent` | 1 | 1 | Partial | `CineCameraComponent` |
| `DecalComponent` | 556 | 41 | Partial | `DecalComponent` |
| `DrawSphereComponent` | 20 | 6 | Partial | Transform and helper components |
| `SceneComponent` | 1,650 | 70 | Partial | Transform and helper components |
| `SphereComponent` | 194 | 32 | Partial | Transform and helper components |
| `SphereReflectionCaptureComponent` | 10 | 6 | Partial | `SphereReflectionCaptureComponent` |
| `SplineComponent` | 236 | 50 | Partial | `SplineComponent` |
| `SplineMeshComponent` | 175 | 9 | Partial | `SplineMeshComponent` |
| `TextRenderComponent` | 36 | 24 | Partial | `TextRenderComponent` |
| `ActorSequenceComponent` | 3 | 3 | Candidate | Game specific exports needing review; provisional review |
| `BalanceBeamComponent` | 13 | 6 | Candidate | Visual effects |
| `CableComponent` | 2 | 1 | Candidate | Cables and ropes |
| `CameraBlockingComponent` | 144 | 43 | Candidate | Cameras and cinematic data |
| `ClimbableComponent` | 20 | 13 | Candidate | Game specific exports needing review; provisional review |
| `CollectibleComponent` | 7 | 7 | Candidate | Game specific exports needing review; provisional review |
| `DestructibleComponent` | 2 | 2 | Candidate | Destruction and collections |
| `DollhouseCameraComponent` | 192 | 52 | Candidate | Cameras and cinematic data |
| `GrabbableLedgeComponent` | 245 | 42 | Candidate | Game specific exports needing review; provisional review |
| `HangableComponent` | 11 | 10 | Candidate | Game specific exports needing review; provisional review |
| `MajorCrossLevelObjectComponent` | 27 | 3 | Candidate | Game specific exports needing review; provisional review |
| `ModelComponent` | 105 | 24 | Candidate | BSP and model geometry |
| `NiagaraComponent` | 3 | 2 | Candidate | Visual effects |
| `ObjectPropertiesComponent` | 408 | 49 | Candidate | Game specific exports needing review; provisional review |
| `ParticleSystemComponent` | 290 | 43 | Candidate | Visual effects |
| `PhysicsConstraintComponent` | 12 | 10 | Candidate | Physics constraints |
| `ProceduralMeshComponent` | 158 | 46 | Candidate | Procedural and cached geometry |
| `PuzzleSlotablePositionComponent` | 2 | 2 | Candidate | Game specific exports needing review; provisional review |
| `PuzzleSlotReceiverComponent` | 3 | 2 | Candidate | Game specific exports needing review; provisional review |
| `SavableChalkboardComponent` | 152 | 36 | Candidate | Game specific exports needing review; provisional review |
| `SavableChalkboardComponentContext` | 2 | 2 | Candidate | Game specific exports needing review; provisional review |
| `SceneCaptureComponent2D` | 2 | 2 | Candidate | Cameras and captures |
| `SplineMovablePPComponent` | 1 | 1 | Candidate | Spline related game systems |
| `StaticMovablePPComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `TarAnimationListenerComponent` | 23 | 11 | Candidate | Game specific exports needing review; provisional review |
| `TarEditableVolumeComponent` | 725 | 58 | Candidate | Game specific exports needing review; provisional review |
| `TargetComponent` | 79 | 23 | Candidate | Game specific exports needing review; provisional review |
| `TarSelectionVisibilityComponent` | 55 | 36 | Candidate | Game specific exports needing review; provisional review |
| `TimelineComponent` | 48 | 25 | Candidate | Authored animation curves |
| `VectorFieldComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `WeaponComponentCode` | 6 | 3 | Candidate | Game specific exports needing review; provisional review |
| `WeaponHitComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `WindDirectionalSourceComponent` | 1 | 1 | Candidate | World lighting and atmosphere |
| `AkComponent` | 118 | 42 | Outside scope | Audio and middleware runtime |
| `HealthAndDamageComponent` | 1 | 1 | Outside scope | Gameplay and service runtime |
| `HeliosNavlinkComponent` | 59 | 15 | Outside scope | AI and navigation runtime |
| `NavLinkComponent` | 8 | 3 | Outside scope | AI and navigation runtime |
| `NavModifierComponent` | 1 | 1 | Outside scope | AI and navigation runtime |
| `PhysicsAudioComponent` | 182 | 39 | Outside scope | Audio and middleware runtime |
| `PickupComponent` | 89 | 20 | Outside scope | Gameplay and service runtime |
| `PickupShapeLineComponent` | 6 | 3 | Outside scope | Gameplay and service runtime |
| `PointOfInterestComponent` | 10 | 5 | Outside scope | Gameplay and service runtime |

## OCTOPATH TRAVELER II Demo

454 maps; 293,468 exports; 40 component classes. 0 of 46 representative component/structural samples logged parser errors.

PaperFlipbookComponent is still an unsupported visual candidate; most character presentation uses sprites. Landscapes are partial heightfield conversions and SplineMeshComponent uses grouped curves and, on Blender 5.x, the authored deformation modifier described in README_SPLINES.md; native per-span settings remain partial. TimeZoneLightComponent is separate from native local lights.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 116 | 115 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 649 | 133 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 1,036 | 96 | Full core role | `PointLightComponent` |
| `SkeletalMeshComponent` | 27 | 6 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 560 | 110 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 86,736 | 247 | Full core role | `StaticMeshComponent` |
| `BillboardComponent` | 948 | 140 | Partial | Transform and helper components |
| `BoxComponent` | 3,173 | 141 | Partial | Transform and helper components |
| `BrushComponent` | 4,612 | 176 | Partial | Transform and helper components |
| `CameraComponent` | 1 | 1 | Partial | `CameraComponent` |
| `CapsuleComponent` | 97 | 97 | Partial | Transform and helper components |
| `ChildActorComponent` | 279 | 34 | Partial | Transform and helper components |
| `DecalComponent` | 7,104 | 155 | Partial | `DecalComponent` |
| `DrawSphereComponent` | 12 | 6 | Partial | Transform and helper components |
| `LandscapeComponent` | 5,506 | 112 | Partial | `LandscapeComponent` |
| `PathSplineComponent` | 102 | 25 | Partial | `SplineComponent` |
| `SceneComponent` | 10,945 | 273 | Partial | Transform and helper components |
| `SphereComponent` | 24 | 7 | Partial | Transform and helper components |
| `SphereReflectionCaptureComponent` | 6 | 6 | Partial | `SphereReflectionCaptureComponent` |
| `SplineComponent` | 2,294 | 144 | Partial | `SplineComponent` |
| `SplineMeshComponent` | 3,679 | 123 | Partial | `SplineMeshComponent` |
| `TextRenderComponent` | 212 | 50 | Partial | `TextRenderComponent` |
| `AISACControlComponent` | 186 | 34 | Candidate | Game specific exports needing review; provisional review |
| `AtomComponent` | 1,660 | 212 | Candidate | Game specific exports needing review; provisional review |
| `BP_MJBillboardComponent_C` | 685 | 48 | Candidate | Game specific exports needing review; provisional review |
| `ExponentialHeightFogComponent` | 153 | 153 | Candidate | World lighting and atmosphere |
| `MJBillboardComponent` | 2,889 | 77 | Candidate | Game specific exports needing review; provisional review |
| `ModelComponent` | 24 | 5 | Candidate | BSP and model geometry |
| `PaperFlipbookComponent` | 7,104 | 107 | Candidate | Sprites and flipbooks |
| `PaperSpriteComponent` | 18 | 5 | Candidate | Sprites and flipbooks |
| `ParticleSystemComponent` | 2,471 | 180 | Candidate | Visual effects |
| `SkyLightComponent` | 153 | 153 | Candidate | World lighting and atmosphere |
| `SwitchOverride_PointLightComponent` | 871 | 104 | Candidate | Lights and light modifiers |
| `TimelineComponent` | 911 | 95 | Candidate | Authored animation curves |
| `TimeZoneEmitterComponent` | 1,504 | 133 | Candidate | Game specific exports needing review; provisional review |
| `TimeZoneLightComponent` | 2,408 | 183 | Candidate | Lights and light modifiers |
| `TimeZoneSoundComponent` | 821 | 111 | Candidate | Game specific exports needing review; provisional review |
| `WindDirectionalSourceComponent` | 5 | 5 | Candidate | World lighting and atmosphere |
| `LandscapeHeightfieldCollisionComponent` | 5,506 | 112 | Outside scope | Collision and physics internals |
| `SpawnPointBillboardComponent` | 217 | 79 | Outside scope | Gameplay and service runtime |

## Tales of Arise Demo

96 maps; 17,167 exports; 44 component classes. 0 of 46 representative component/structural samples logged parser errors.

Native mesh, text and landscape paths work within their existing core limits. LandscapeWallComponent, area/camera-fade and Blueprint alpha-mask helpers need separate review rather than automatic native aliases. Toon shading is not reproduced by the simple PBR defaults.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 6 | 6 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 118 | 11 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 78 | 9 | Full core role | `PointLightComponent` |
| `SkeletalMeshComponent` | 9 | 1 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 4 | 2 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 5,269 | 48 | Full core role | `StaticMeshComponent` |
| `ArrowComponent` | 251 | 26 | Partial | Transform and helper components |
| `BillboardComponent` | 100 | 6 | Partial | Transform and helper components |
| `BoxComponent` | 248 | 27 | Partial | Transform and helper components |
| `BrushComponent` | 40 | 19 | Partial | Transform and helper components |
| `CameraComponent` | 2 | 2 | Partial | `CameraComponent` |
| `CapsuleComponent` | 4 | 4 | Partial | Transform and helper components |
| `ChildActorComponent` | 117 | 10 | Partial | Transform and helper components |
| `DecalComponent` | 71 | 4 | Partial | `DecalComponent` |
| `LandscapeComponent` | 228 | 5 | Partial | `LandscapeComponent` |
| `LandscapeWallSplineComponent` | 72 | 8 | Partial | `SplineComponent` |
| `SceneComponent` | 928 | 67 | Partial | Transform and helper components |
| `SphereComponent` | 7 | 1 | Partial | Transform and helper components |
| `SplineComponent` | 12 | 2 | Partial | `SplineComponent` |
| `TextRenderComponent` | 387 | 32 | Partial | `TextRenderComponent` |
| `AreaComponent` | 153 | 3 | Candidate | Game specific exports needing review; provisional review |
| `AreaPriorityComponent` | 21 | 13 | Candidate | Game specific exports needing review; provisional review |
| `ArisePostProcessComponent` | 3 | 3 | Candidate | Post processing and baked lighting |
| `BP_AlphaMaskComponent_C` | 139 | 10 | Candidate | Game specific exports needing review; provisional review |
| `BtlFloorComponent` | 4 | 4 | Candidate | Game specific exports needing review; provisional review |
| `CameraFadeComponent` | 305 | 7 | Candidate | Cameras and cinematic data |
| `EventComponent` | 16 | 10 | Candidate | Game specific exports needing review; provisional review |
| `ExponentialHeightFogComponent` | 3 | 3 | Candidate | World lighting and atmosphere |
| `FishingSettingComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `LandscapeSplinesComponent` | 5 | 5 | Candidate | Terrain |
| `LandscapeWallComponent` | 101 | 8 | Candidate | Terrain |
| `ManaComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `ModelComponent` | 4 | 1 | Candidate | BSP and model geometry |
| `ParticleSystemComponent` | 115 | 20 | Candidate | Visual effects |
| `ProceduralMeshComponent` | 51 | 13 | Candidate | Procedural and cached geometry |
| `ShortChatComponent` | 8 | 4 | Candidate | Game specific exports needing review; provisional review |
| `SkyLightComponent` | 6 | 6 | Candidate | World lighting and atmosphere |
| `WidgetComponent` | 2 | 2 | Candidate | World text and widgets |
| `WindDirectionalSourceComponent` | 3 | 3 | Candidate | World lighting and atmosphere |
| `AriseWidgetInteractionComponent` | 2 | 2 | Outside scope | Gameplay and service runtime |
| `BP_QuestComponent_C` | 19 | 11 | Outside scope | Gameplay and service runtime |
| `LandscapeHeightfieldCollisionComponent` | 228 | 5 | Outside scope | Collision and physics internals |
| `PFInteractionActorComponent` | 64 | 6 | Outside scope | Gameplay and service runtime |
| `PFInteractionModelComponent` | 60 | 3 | Outside scope | Gameplay and service runtime |

## Stellar Blade Demo

170 maps; 48,253 exports; 66 component classes. 1 of 72 representative component/structural samples logged parser errors.

SBSkeletalMeshComponent reaches the skeletal placement path. ProceduralMeshComponent logged an error in its representative sample and is not treated as decoded native procedural geometry. Niagara, vibration and force-feedback exports do not become simulated effects.

Error-logging samples: `ProceduralMeshComponent`.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 15 | 6 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 1,339 | 45 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 552 | 14 | Full core role | `PointLightComponent` |
| `RectLightComponent` | 217 | 14 | Full core role | `RectLightComponent` |
| `SBDestructibleComponent` | 6 | 1 | Full core role | `SkeletalMeshComponent` |
| `SBSkeletalMeshComponent` | 76 | 8 | Full core role | `SkeletalMeshComponent` |
| `SkeletalMeshComponent` | 58 | 14 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 352 | 16 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 12,776 | 92 | Full core role | `StaticMeshComponent` |
| `ArrowComponent` | 207 | 6 | Partial | Transform and helper components |
| `BillboardComponent` | 205 | 10 | Partial | Transform and helper components |
| `BoxComponent` | 761 | 35 | Partial | Transform and helper components |
| `BoxReflectionCaptureComponent` | 1 | 1 | Partial | `BoxReflectionCaptureComponent` |
| `BrushComponent` | 1,671 | 48 | Partial | Transform and helper components |
| `CameraComponent` | 15 | 7 | Partial | `CameraComponent` |
| `CapsuleComponent` | 510 | 18 | Partial | Transform and helper components |
| `ChildActorComponent` | 11 | 2 | Partial | Transform and helper components |
| `CineCameraComponent` | 15 | 7 | Partial | `CineCameraComponent` |
| `DecalComponent` | 351 | 28 | Partial | `DecalComponent` |
| `DrawSphereComponent` | 238 | 7 | Partial | Transform and helper components |
| `LandscapeComponent` | 70 | 1 | Partial | `LandscapeComponent` |
| `MaterialBillboardComponent` | 62 | 5 | Partial | Materials and texture data |
| `SBCineCameraSplineComponent` | 15 | 3 | Partial | `SplineComponent` |
| `SceneComponent` | 1,086 | 82 | Partial | Transform and helper components |
| `SphereComponent` | 26 | 1 | Partial | Transform and helper components |
| `SphereReflectionCaptureComponent` | 119 | 7 | Partial | `SphereReflectionCaptureComponent` |
| `SplineComponent` | 79 | 9 | Partial | `SplineComponent` |
| `TextRenderComponent` | 78 | 5 | Partial | `TextRenderComponent` |
| `AtmosphericFogComponent` | 1 | 1 | Candidate | World lighting and atmosphere |
| `BP_FluxDataComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `BP_FluxModifierWaveComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `BP_FluxSolverRippleComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `CurveFloatComponent_C` | 2 | 2 | Candidate | Authored animation curves |
| `DitherActorComponent_C` | 936 | 27 | Candidate | Game specific exports needing review; provisional review |
| `ExponentialHeightFogComponent` | 6 | 5 | Candidate | World lighting and atmosphere |
| `ForceFeedbackComponent` | 768 | 8 | Candidate | Game specific exports needing review; provisional review |
| `MediaSoundComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `NiagaraComponent` | 513 | 17 | Candidate | Visual effects |
| `ParticleSystemComponent` | 2 | 2 | Candidate | Visual effects |
| `PhysicsConstraintComponent` | 21 | 2 | Candidate | Physics constraints |
| `PostProcessComponent` | 14 | 6 | Candidate | Post processing and baked lighting |
| `ProceduralMeshComponent` | 308 | 7 | Candidate | Procedural and cached geometry; parser error recorded |
| `RuntimeVirtualTextureComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `SBCameraBasedUpdateComponent` | 1 | 1 | Candidate | Cameras and cinematic data |
| `SBCharacterFactorSetComponent` | 2 | 2 | Candidate | Game specific exports needing review; provisional review |
| `SBCollisionGroupComponent` | 170 | 7 | Candidate | Game specific exports needing review; provisional review |
| `SBDeactiveMovingComponent` | 5 | 3 | Candidate | Game specific exports needing review; provisional review |
| `SBEventMoveDataComponent` | 266 | 2 | Candidate | Game specific exports needing review; provisional review |
| `SBFootStepPhySurfaceComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `SBResourceCacheActorCapsuleComponent` | 21 | 3 | Candidate | Game specific exports needing review; provisional review |
| `SBSceneCaptureComponent2D` | 1 | 1 | Candidate | Cameras and captures |
| `SBSingleSoundComponent` | 12 | 2 | Candidate | Game specific exports needing review; provisional review |
| `SBSplineCameraComponent` | 5 | 3 | Candidate | Cameras and cinematic data |
| `SBSpringArmComponent` | 2 | 2 | Candidate | Cameras and cinematic data |
| `SBVibrationComponent` | 768 | 8 | Candidate | Game specific exports needing review; provisional review |
| `SceneCaptureComponent2D` | 3 | 3 | Candidate | Cameras and captures |
| `SkyAtmosphereComponent` | 6 | 5 | Candidate | World lighting and atmosphere |
| `SkyLightComponent` | 7 | 6 | Candidate | World lighting and atmosphere |
| `SpringArmComponent` | 1 | 1 | Candidate | Cameras and cinematic data |
| `TimelineComponent` | 32 | 4 | Candidate | Authored animation curves |
| `VolumetricCloudComponent` | 3 | 3 | Candidate | World lighting and atmosphere |
| `AudioComponent` | 1,312 | 13 | Outside scope | Audio and middleware runtime |
| `BP_FluxDataAudioComponent_C` | 1 | 1 | Outside scope | Audio and middleware runtime |
| `LandscapeHeightfieldCollisionComponent` | 70 | 1 | Outside scope | Collision and physics internals |
| `NavModifierComponent` | 1 | 1 | Outside scope | AI and navigation runtime |
| `SBCharacterMovementComponent` | 2 | 2 | Outside scope | Gameplay and service runtime |

## OCTOPATH TRAVELER 0 Demo

194 maps; 132,572 exports; 36 component classes. 0 of 41 representative component/structural samples logged parser errors.

Native HISM/foliage and heightfield data use existing handlers. PaperFlipbookComponent remains unsupported; NPC talk widgets and far-clip controls are separate from scene geometry. The demo requires its own saved AES entry; the full-release entry did not unlock this build.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 98 | 65 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 808 | 46 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `HierarchicalInstancedStaticMeshComponent` | 18,321 | 63 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 1,069 | 56 | Full core role | `PointLightComponent` |
| `SkeletalMeshComponent` | 1 | 1 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 400 | 47 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 25,285 | 94 | Full core role | `StaticMeshComponent` |
| `ArrowComponent` | 2,198 | 60 | Partial | Transform and helper components |
| `BillboardComponent` | 1,902 | 65 | Partial | Transform and helper components |
| `BoxComponent` | 9,852 | 59 | Partial | Transform and helper components |
| `BrushComponent` | 408 | 107 | Partial | Transform and helper components |
| `CapsuleComponent` | 1 | 1 | Partial | Transform and helper components |
| `ChildActorComponent` | 134 | 15 | Partial | Transform and helper components |
| `CineCameraComponent` | 26 | 21 | Partial | `CineCameraComponent` |
| `DecalComponent` | 243 | 44 | Partial | `DecalComponent` |
| `LandscapeComponent` | 3,405 | 44 | Partial | `LandscapeComponent` |
| `SceneComponent` | 14,191 | 110 | Partial | Transform and helper components |
| `SplineComponent` | 7 | 6 | Partial | `SplineComponent` |
| `SplineMeshComponent` | 115 | 10 | Partial | `SplineMeshComponent` |
| `TextRenderComponent` | 312 | 24 | Partial | `TextRenderComponent` |
| `AtomComponent` | 374 | 72 | Candidate | Game specific exports needing review; provisional review |
| `ConditionsComponent` | 115 | 32 | Candidate | Game specific exports needing review; provisional review |
| `ExponentialHeightFogComponent` | 80 | 65 | Candidate | World lighting and atmosphere |
| `MapObjectFarClipComponent` | 525 | 38 | Candidate | Game specific exports needing review; provisional review |
| `ModelComponent` | 4 | 1 | Candidate | BSP and model geometry |
| `NiagaraComponent` | 1,630 | 106 | Candidate | Visual effects |
| `NpcTalkWidgetComponent` | 1,960 | 42 | Candidate | World text and widgets |
| `PaperFlipbookComponent` | 1,359 | 30 | Candidate | Sprites and flipbooks |
| `PlanarReflectionComponent` | 1 | 1 | Candidate | Cameras and captures |
| `QPCameraComponent` | 4 | 4 | Candidate | Cameras and cinematic data |
| `SkyLightComponent` | 51 | 42 | Candidate | World lighting and atmosphere |
| `SpringArmComponent` | 30 | 25 | Candidate | Cameras and cinematic data |
| `TimelineComponent` | 364 | 32 | Candidate | Authored animation curves |
| `AreaTriggerPrimitiveComponent` | 211 | 53 | Outside scope | Gameplay and service runtime |
| `LandscapeHeightfieldCollisionComponent` | 3,400 | 44 | Outside scope | Collision and physics internals |
| `LandscapeMeshCollisionComponent` | 5 | 2 | Outside scope | Collision and physics internals |

## Five Laps at Freddy's Demo

6 maps; 17,675 exports; 32 component classes. 0 of 37 representative component/structural samples logged parser errors.

SplineMeshComponent is the dominant special render class. It preserves the authored centerline and metadata, groups segments by source mesh, and on Blender 5.x adds the authored deformation modifier described in README_SPLINES.md. MaterialBillboardComponent and particles remain visual candidates; ordinary native mesh/light placement is separate.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 4 | 3 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 24 | 3 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `InstancedStaticMeshComponent` | 5 | 1 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 113 | 3 | Full core role | `PointLightComponent` |
| `RectLightComponent` | 4 | 1 | Full core role | `RectLightComponent` |
| `SkeletalMeshComponent` | 91 | 3 | Full core role | `SkeletalMeshComponent` |
| `SpotLightComponent` | 79 | 3 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 3,590 | 4 | Full core role | `StaticMeshComponent` |
| `BoxComponent` | 195 | 3 | Partial | Transform and helper components |
| `BrushComponent` | 8 | 4 | Partial | Transform and helper components |
| `CameraComponent` | 4 | 2 | Partial | `CameraComponent` |
| `CapsuleComponent` | 5 | 5 | Partial | Transform and helper components |
| `DecalComponent` | 242 | 4 | Partial | `DecalComponent` |
| `DrawSphereComponent` | 8 | 2 | Partial | Transform and helper components |
| `LandscapeComponent` | 373 | 3 | Partial | `LandscapeComponent` |
| `MaterialBillboardComponent` | 123 | 4 | Partial | Materials and texture data |
| `SceneComponent` | 520 | 5 | Partial | Transform and helper components |
| `SphereReflectionCaptureComponent` | 4 | 2 | Partial | `SphereReflectionCaptureComponent` |
| `SplineComponent` | 262 | 4 | Partial | `SplineComponent` |
| `SplineMeshComponent` | 4,022 | 4 | Partial | `SplineMeshComponent` |
| `AtmosphericFogComponent` | 2 | 2 | Candidate | World lighting and atmosphere |
| `ExponentialHeightFogComponent` | 2 | 2 | Candidate | World lighting and atmosphere |
| `ModelComponent` | 4 | 1 | Candidate | BSP and model geometry |
| `ParticleSystemComponent` | 33 | 3 | Candidate | Visual effects |
| `SkyAtmosphereComponent` | 1 | 1 | Candidate | World lighting and atmosphere |
| `SkyLightComponent` | 5 | 4 | Candidate | World lighting and atmosphere |
| `TimelineComponent` | 6 | 2 | Candidate | Authored animation curves |
| `VolumetricCloudComponent` | 1 | 1 | Candidate | World lighting and atmosphere |
| `WidgetComponent` | 2 | 1 | Candidate | World text and widgets |
| `AudioComponent` | 97 | 3 | Outside scope | Audio and middleware runtime |
| `LandscapeHeightfieldCollisionComponent` | 373 | 3 | Outside scope | Collision and physics internals |
| `RotatingMovementComponent` | 1 | 1 | Outside scope | Gameplay and service runtime |

## TEKKEN 8 Demo

137 maps; 66,656 exports; 66 component classes. 5 of 72 representative component/structural samples logged parser errors.

The selected Polaris mapping supports tested asset geometry but five representative map component classes logged parser errors, including native/custom skeletal placements. Those rows remain partial or provisional. Polaris mesh deformation, color blending and stage-attack/runtime helpers require their own support review. Mappings (1).usmap failed the earlier compatibility comparison.

Error-logging samples: `SkeletalMeshComponent`, `BP_MissileManagerComponent_C`, `PolarisMasterSkeletalMeshComponent`, `BP_LobbySkeletalMeshComponent_Onl_C`, `BP_NpcAvatarSkeletalMeshComponent_C`.

| Component class | Exports | Maps | Support | Normalized handler / evidence |
|---|---:|---:|---|---|
| `DirectionalLightComponent` | 18 | 18 | Full core role | `DirectionalLightComponent` |
| `FoliageInstancedStaticMeshComponent` | 147 | 4 | Full core role | `FoliageInstancedStaticMeshComponent` |
| `PointLightComponent` | 1,981 | 28 | Full core role | `PointLightComponent` |
| `RectLightComponent` | 603 | 10 | Full core role | `RectLightComponent` |
| `SpotLightComponent` | 1,328 | 30 | Full core role | `SpotLightComponent` |
| `StaticMeshComponent` | 20,626 | 68 | Full core role | `StaticMeshComponent` |
| `ArrowComponent` | 15 | 4 | Partial | Transform and helper components |
| `BillboardComponent` | 121 | 28 | Partial | Transform and helper components |
| `BoxComponent` | 1,077 | 20 | Partial | Transform and helper components |
| `BoxReflectionCaptureComponent` | 2 | 2 | Partial | `BoxReflectionCaptureComponent` |
| `BP_LobbySkeletalMeshComponent_Onl_C` | 48 | 1 | Partial | `SkeletalMeshComponent`; parser error recorded |
| `BP_NpcAvatarSkeletalMeshComponent_C` | 215 | 3 | Partial | `SkeletalMeshComponent`; parser error recorded |
| `BrushComponent` | 169 | 39 | Partial | Transform and helper components |
| `CameraComponent` | 1 | 1 | Partial | `CameraComponent` |
| `CapsuleComponent` | 282 | 19 | Partial | Transform and helper components |
| `ChildActorComponent` | 4 | 3 | Partial | Transform and helper components |
| `CineCameraComponent` | 17 | 3 | Partial | `CineCameraComponent` |
| `DecalComponent` | 1,556 | 12 | Partial | `DecalComponent` |
| `DrawSphereComponent` | 558 | 21 | Partial | Transform and helper components |
| `MaterialBillboardComponent` | 4 | 2 | Partial | Materials and texture data |
| `PolarisMasterSkeletalMeshComponent` | 1 | 1 | Partial | `SkeletalMeshComponent`; parser error recorded |
| `SceneComponent` | 2,832 | 84 | Partial | Transform and helper components |
| `SkeletalMeshComponent` | 2,236 | 19 | Partial | `SkeletalMeshComponent`; parser error recorded |
| `SphereComponent` | 224 | 7 | Partial | Transform and helper components |
| `SphereReflectionCaptureComponent` | 279 | 21 | Partial | `SphereReflectionCaptureComponent` |
| `SplineComponent` | 16 | 6 | Partial | `SplineComponent` |
| `AtmosphericFogComponent` | 1 | 1 | Candidate | World lighting and atmosphere |
| `BP_AvatarHeadComponent_Onl_C` | 221 | 4 | Candidate | Game specific exports needing review; provisional review |
| `BP_Character_GRF_Component_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `BP_KawaiiPhysics_Component_Onl_C` | 215 | 3 | Candidate | Game specific exports needing review; provisional review |
| `BP_MissileManagerComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; parser error recorded; provisional review |
| `BP_ShopNpcComponent_Onl_C` | 6 | 1 | Candidate | Game specific exports needing review; provisional review |
| `BP_TAM_Player_Component_C` | 215 | 3 | Candidate | Game specific exports needing review; provisional review |
| `BP_TAM_Sound_Component_C` | 215 | 3 | Candidate | Game specific exports needing review; provisional review |
| `BP_TAM_TextID_Component_C` | 215 | 3 | Candidate | Game specific exports needing review; provisional review |
| `BP_WazaManagerComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `ExponentialHeightFogComponent` | 18 | 18 | Candidate | World lighting and atmosphere |
| `ImpacterComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `ManaComponent` | 11 | 4 | Candidate | Game specific exports needing review; provisional review |
| `NiagaraComponent` | 695 | 22 | Candidate | Visual effects |
| `NinjaLiveComponent_C` | 2 | 2 | Candidate | Game specific exports needing review; provisional review |
| `PolarisCameraDispatcherComponent` | 16 | 16 | Candidate | Cameras and cinematic data |
| `PolarisColorBlendComponent` | 517 | 8 | Candidate | Game specific exports needing review; provisional review |
| `PolarisDrawDummyComponent` | 35 | 21 | Candidate | Game specific exports needing review; provisional review |
| `PolarisGraphicsDispatcherComponent` | 25 | 23 | Candidate | Game specific exports needing review; provisional review |
| `PolarisLightScenarioUpdateComponent` | 9 | 9 | Candidate | Game specific exports needing review; provisional review |
| `PolarisMeshDeformComponent` | 382 | 8 | Candidate | Game specific exports needing review; provisional review |
| `PolarisReductionComponent` | 106 | 5 | Candidate | Game specific exports needing review; provisional review |
| `PolarisSceneColorCaptureComponent` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `PolarisStageAttackSphereComponent` | 405 | 6 | Candidate | Game specific exports needing review; provisional review |
| `PostProcessComponent` | 32 | 11 | Candidate | Post processing and baked lighting |
| `SceneCaptureComponent2D` | 8 | 5 | Candidate | Cameras and captures |
| `SceneCaptureComponentCube` | 10 | 4 | Candidate | Cameras and captures |
| `SkyAtmosphereComponent` | 9 | 9 | Candidate | World lighting and atmosphere |
| `SkyLightComponent` | 18 | 18 | Candidate | World lighting and atmosphere |
| `TimelineComponent` | 88 | 8 | Candidate | Authored animation curves |
| `VolumeSmokeComponent_C` | 1 | 1 | Candidate | Game specific exports needing review; provisional review |
| `WidgetComponent` | 225 | 5 | Candidate | World text and widgets |
| `WindDirectionalSourceComponent` | 15 | 15 | Candidate | World lighting and atmosphere |
| `AkComponent` | 55 | 11 | Outside scope | Audio and middleware runtime |
| `AkGeometryComponent` | 12 | 4 | Outside scope | Audio and middleware runtime |
| `AkLateReverbComponent` | 9 | 6 | Outside scope | Audio and middleware runtime |
| `AkRoomComponent` | 1 | 1 | Outside scope | Audio and middleware runtime |
| `AkSurfaceReflectorSetComponent` | 1 | 1 | Outside scope | Audio and middleware runtime |
| `PolarisRadialForceComponent` | 1 | 1 | Outside scope | Gameplay and service runtime |
| `RadialForceComponent` | 4 | 4 | Outside scope | Gameplay and service runtime |

The refreshed interactive audit and complete class/map CSVs retain per-game schema diagnostics, class paths, map examples, support reasons and source identities. The dedicated new-demo validation file records all eight inventories and the 24 representative native export checks.
