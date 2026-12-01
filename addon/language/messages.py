"""Editable English text for the add-on interface."""

# Keep constant names and placeholders unchanged when translating.
MESSAGE_LOADED_STREAMING_MAPS = 'Loaded {count} map(s); {skipped} already loaded; {failed} failed'
MESSAGE_FOUND_COMPATIBLE_UNREAL_ANIMATION_ASSETS = 'Found {count:,} compatible animation assets.'

# Tooltip for each numeric texture-resolution option.
MESSAGE_MAXIMUM_TEXTURE_WIDTH_OR_HEIGHT = 'Maximum texture width or height'
MESSAGE_VIGNETTE_COORDINATE_FALLBACK = 'TEXCOORD1.xyz; normalized-frame fallback is approximate.'
MESSAGE_AN_UNTYPED_ASSET = 'an untyped asset'
MESSAGE_UNKNOWN_FORMAT = 'unknown format'

# Standalone spline-deformation script diagnostics and socket descriptions.
MESSAGE_SPLINE_EXPECTED_SEGMENTS = 'Expected a nonempty segment list'
MESSAGE_SPLINE_EXPECTED_TRANSFORM = 'Expected a 4x4 component transform'
MESSAGE_SPLINE_NONFINITE_PROFILE = 'Nonfinite spline profile settings'
MESSAGE_SPLINE_INVALID_INDEX = 'Invalid spline index'
MESSAGE_SPLINE_INDEX_OUTSIDE = 'Spline index outside curve'
MESSAGE_SPLINE_DUPLICATE_INDEX = 'Duplicate spline index'
MESSAGE_SPLINE_INCOMPLETE_SEGMENTS = 'Segment metadata does not cover every spline'
MESSAGE_SPLINE_MISSING_PROPERTY = '{identifier} has no {name} property'
MESSAGE_SPLINE_REQUIRES_BLENDER_5 = 'The authored spline deformation nodes require Blender 5.0 or newer'
MESSAGE_SPLINE_NONFINITE_SCALE = 'Nonfinite cross-section scale'
MESSAGE_SPLINE_SCALE_SOCKET = "Additional multiplier in the spline's cross-section frame"
MESSAGE_SPLINE_SOURCE_SCALE_SOCKET = 'Source XYZ scale before deformation; Y/Z control the spline cross-section'
MESSAGE_SPLINE_SMOOTH_SOCKET = "Ease endpoint tilt using Unreal's smoothstep interpolation"
MESSAGE_SPLINE_GEOMETRY_SOCKET = 'The geometry to deform'
MESSAGE_SPLINE_GROUP_DESCRIPTION = 'Deform a mesh along curves with array options'
MESSAGE_SPLINE_PROFILE_UNAVAILABLE = 'Spline profile metadata unavailable: {error}'
MESSAGE_SPLINE_FORWARD_UNREADABLE = 'Unreadable forward-axis metadata; Rotate axis? left at zero'
MESSAGE_SPLINE_FORWARD_MIXED = 'Mixed or unknown forward axes; Rotate axis? left at zero'
MESSAGE_SPLINE_SCALE_MIGRATED = 'Object scale differs from the saved average and was preserved; authored endpoint scales are now applied by nodes'
MESSAGE_SPLINE_ORIENTATION_UNREADABLE = 'Unreadable orientation metadata: {error}'
MESSAGE_SPLINE_ENDPOINTS_UNREADABLE = 'Unreadable endpoint scales; modifier scale retained'
MESSAGE_SPLINE_ROLL_MIXED = 'Mixed smooth-roll settings; use segment profiles for exact interpolation'

# Human-readable status and warning values stored on imported assets.
MESSAGE_ASSET_ARROW_STATUS = 'Viewport Empty; color display follows Blender theme; screen/editor scaling retained as metadata'
MESSAGE_ASSET_PREFAB_EMPTY = 'No explicit supported components could be recovered from the prefab template'
MESSAGE_ASSET_SPRITE_MISSING = 'No sprite texture'
MESSAGE_ASSET_TEXTURED = 'Textured'
MESSAGE_ASSET_SPRITE_UNAVAILABLE = 'Sprite texture unavailable or texture import disabled'
MESSAGE_ASSET_SPRITE_ERROR = 'Sprite texture unavailable: {error}'
MESSAGE_ASSET_TEXTURED_NORMAL = 'Textured (normal only)'
MESSAGE_ASSET_TEXTURE_UNIDENTIFIED = 'No identifiable color texture; inspect retained texture inventory'
MESSAGE_ASSET_MATERIAL_EXISTING = 'Existing material'
MESSAGE_ASSET_MATERIAL_UNAVAILABLE = 'Material unavailable'
MESSAGE_ASSET_MATERIAL_ERROR = 'Material unavailable: {error}'
MESSAGE_ASSET_LUT_MISSING = 'No LUT loaded; image passes through'
MESSAGE_ASSET_LUT_LOADED = 'Loaded; trilinear HDR LUT'
MESSAGE_ASSET_CAPTURE_CUSTOM = 'Custom projection retained; standard camera approximation'
MESSAGE_ASSET_CAPTURE_STANDARD = 'Standard camera projection'
MESSAGE_ASSET_CAPTURE_GAME = 'Game projection data retained; standard camera approximation'
MESSAGE_ASSET_CAPTURE_MATERIAL = 'Render-target identity retained; capture rendering and Ray Portal materials are not evaluated'
MESSAGE_ASSET_SKY_CAPTURE_MISSING = 'Uniform sky approximation: captured scene pixels unavailable'
MESSAGE_ASSET_SKY_CUBEMAP = 'Stored cubemap'
MESSAGE_ASSET_SKY_CUBEMAP_MISSING = 'Uniform sky approximation: cubemap pixels unavailable or textures disabled'
MESSAGE_ASSET_SKY_ERROR = 'Uniform sky approximation: {error}'
MESSAGE_ASSET_SPLINE_FRAME = 'Component-to-curve transforms require endpoint tilt compensation; use segment profiles for exact interior frames under arbitrary component transforms'
MESSAGE_ASSET_SPLINE_DEGENERATE = 'Some degenerate frames or unmatched rotation keys require inspection'
MESSAGE_ASSET_SPLINE_ATTACHMENT = 'Singular parent transform; world path retained without parent'
MESSAGE_ASSET_SPLINE_GROUP = 'Singular attachment frame; individual span retained'
MESSAGE_ASSET_SPLINE_DEFORMER = 'Authored deformation nodes require Blender 5.0 or newer'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_ACTIVE_ARMATURE_HAS_DUPLICATE_KINEDRIVER_BONE_INDICES = 'Active armature has duplicate KineDriver bone indices: {preview}'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_ACTIVE_ARMATURE_HAS_NO_KINGDOM_HEARTS_KINEDRIVER_BONE_INDICES = 'Active armature has no Kingdom Hearts KineDriver bone indices. Re-import its SkeletalMesh with Build Linked Skeleton enabled.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_ACTOR_ASSET_S_UNAVAILABLE = '; {count} actor asset(s) unavailable'

# Used by: games/rebirth/importers/packages.py
MESSAGE_ACTOR_LIGHT_OBJECT_S = '; {actor_created_total} actor/light object(s)'

# Used by: ui/operators.py
MESSAGE_ADDED = 'Added '

# Used by: games/rebirth/importers/packages.py
MESSAGE_ADDED_JAW_CONTROL_FOR_MOUTH_BONES = '; added jaw control for {mouth_count} mouth bones'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_ADDITIVE_SECTION_IS_IMPORTED_AS_AN_ABSOLUTE_BAKED_POSE_NOT_A_R = 'Additive section is imported as an absolute baked pose, not a runtime additive layer: {path}'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_ADD_A_CUE4PARSE_GAME_PROFILE_IN_THE_ADD_ON_PREFERENCES = 'Add a CUE4Parse game profile in the add-on preferences.'

# Used by: games/remake/importers/cutscenes.py
MESSAGE_ADOPTED_COLLECTION_S = ', {adopted} adopted collection(s)'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_ALL_SELECTED_CUTSCENES_FAILED_SEE_THE_CONSOLE_FOR_INDIVIDUAL_E = 'All selected cutscenes failed. See the console for individual errors.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_ALSO_IMPORTED_KDI_DRIVERS_FROM = '; also imported KDI drivers from {kdi_virtual_path}'

# Used by: formats/kdi/drivers.py
MESSAGE_ANCHOR_DRIVER_EXPRESSION_EXCEEDS_BLENDER_S_LIMIT_ON_OPERATOR = "Anchor driver expression exceeds Blender's limit on operator {value}"

# Used by: games/rebirth/importers/packages.py
MESSAGE_AND_8_SMOOTH_LIP_HANDLES = ' and 8 smooth lip handles'

# Used by: games/conventional_animation.py
MESSAGE_ANIMATION_IMPORT_FAILED = '{game_name} animation import failed: {exc}'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_ANIMATION_INDEXING_FAILED = 'Animation indexing failed: {exc}'

# Used by: games/conventional_animation.py
MESSAGE_ANIMATION_INDEX_FAILED = '{game_name} animation index failed: {exc}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_ANIMATION_SECTION_TRIMS_AWAY_THE_WHOLE_CLIP = 'Animation section trims away the whole clip.'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_ANIMATION_SECTION_UNAVAILABLE_ON = 'Animation section unavailable ({path}) on {name} [{value}]: {exc}'

# Used by: games/rebirth/importers/animations.py
MESSAGE_ANIMATION_TARGETS_MUST_BE_ARMATURE_OBJECTS = 'Animation targets must be armature objects.'

# Used by: games/rebirth/materials/rmi_surface.py
MESSAGE_AN_RMI_SURFACE_VARIANT_CANNOT_SELECT_BOTH_EYE_AND_HAIR = 'An RMI_Surface variant cannot select both Eye_ and Hair_.'

# Used by: core/blender/z_fighting.py
MESSAGE_APPLIED_OPPOSITE_FACE_FIX_TO_MESH_OBJECT_S = 'Applied opposite-face fix to {processed} mesh object(s)'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_ATTACHMENT_SOCKET_OR_BONE_UNAVAILABLE = 'Attachment socket or bone unavailable: {value} / {socket}'

# Used by: formats/kdi/drivers.py
MESSAGE_AUDIT = '; audit: {text_name}'

# Used by: formats/kdi/drivers.py
MESSAGE_A_GENERATED_KDI_LAYER_ALREADY_EXISTS = 'A generated KDI layer already exists'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_BINDING_INSPECTION_FAILED = 'Binding inspection failed: {exc}'

# Used by: formats/unreal_mesh/sequences.py, games/crisis_core/importers/cutscenes.py
MESSAGE_BINDING_OVERRIDES_MUST_MAP_BINDING_IDS_TO_SCENE_OBJECT_NAMES = 'Binding overrides must map binding IDs to scene object names.'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_BINDING_UNAVAILABLE = 'Binding unavailable ({name}): {exc}'

# Used by: core/blender/material_nodes.py
MESSAGE_BLENDER_COULD_NOT_DECODE_THE_EXTRACTED_TEXTURE = 'Blender could not decode the extracted texture.'

# Used by: formats/mec/texture_hashes.py
MESSAGE_BLENDER_S_USER_DATA_DIRECTORY_IS_UNAVAILABLE = "Blender's user data directory is unavailable."

# Used by: formats/bnm/parser.py
MESSAGE_BNM_ASSET_DOES_NOT_CONTAIN_A_PROPERTIES_OBJECT = 'BNM asset does not contain a Properties object'

# Used by: formats/bnm/parser.py
MESSAGE_BNM_DATA_DOES_NOT_CONTAIN_AN_ASSET_OBJECT = 'BNM data does not contain an asset object'

# Used by: formats/bnm/storage.py
MESSAGE_BNM_PERSISTENCE_REQUIRES_BLENDER_S_BPY_MODULE = "BNM persistence requires Blender's bpy module"

# Used by: games/rebirth/importers/packages.py
MESSAGE_BONAMIK_DATA_ASSET_S_RECORDED = ', {bonamik_asset_count:,} Bonamik data asset(s) recorded'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_BONE_HAS_A_PARENT_ABSENT_FROM_THE_SOURCE_SKELETON = "Bone '{name}' has a parent absent from the source Skeleton."

# Used by: formats/unreal_package/session.py
MESSAGE_BRIDGE_EXITED_WITH_CODE = 'Bridge exited with code {returncode}'

# Used by: ui/lut_node.py
MESSAGE_BROWSE_AND_SAMPLE_A_32_CUBED_UNREAL_ENGINE_VOLUME_LUT = 'Browse and sample a 32-cubed Unreal Engine volume LUT'

# Used by: games/rebirth/importers/packages.py
MESSAGE_BUILDING_THE_ASSOCIATED_SKELETON_FOR_FAILED = "Building the associated Skeleton for '{virtual_path}' failed."

# Used by: games/rebirth/importers/packages.py
MESSAGE_BUILDING_THE_CUTSCENE_ACTOR_S_SKELETON_FAILED = "Building the cutscene actor's skeleton '{skeleton_path}' failed."

# Used by: ui/texture_browser.py
MESSAGE_CANCELLED = ' (cancelled)'

# Used by: formats/ue_map/light_rig.py
MESSAGE_CANNOT_BAKE_INVALID_LIGHT_DRIVER = 'Cannot bake invalid light driver: {name} / {data_path}'

# Used by: core/blender/mouth_rig.py
MESSAGE_CANNOT_ESTIMATE_A_JAW_HINGE_FROM_COINCIDENT_JAW_LANDMARKS = 'Cannot estimate a jaw hinge from coincident jaw landmarks.'

# Used by: core/blender/mouth_rig.py
MESSAGE_CANNOT_ESTIMATE_THE_MOUTH_ORIENTATION_FROM_FACIAL_LANDMARKS = 'Cannot estimate the mouth orientation from facial landmarks.'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_CHOOSE_A_KDI_ASSET_FROM_THE_REMAKE_PACKAGE_SEARCH_RESULTS = 'Choose a KDI asset from the Remake package search results.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_CHOOSE_A_KDI_PATH_FROM_THE_PACKAGE_SEARCH_RESULTS = 'Choose a KDI path from the package search results.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_CHOOSE_A_SKELETON_PATH_FROM_THE_PACKAGE_SEARCH_RESULTS = 'Choose a Skeleton path from the package search results.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_CHOOSE_A_VALID_GAME_OR_PACKAGE_FOLDER = 'Choose a valid game or package folder.'

# Used by: formats/unreal_mesh/profile_test.py
MESSAGE_CHOOSE_A_VALID_GAME_PACKAGE_FOLDER_BEFORE_TESTING_THE_PROFILE = 'Choose a valid Game / Package Folder before testing the profile.'

# Used by: formats/mec/texture_hashes.py
MESSAGE_CHOOSE_A_VALID_REBIRTH_INSTALL_FOLDER_FIRST = 'Choose a valid Rebirth Install Folder first.'

# Used by: ui/operators.py
MESSAGE_CHOOSE_A_VARIANT_FROM_THE_SEARCH_LIST = 'Choose a variant from the search list.'

# Used by: formats/mec/texture_hashes.py
MESSAGE_CHOOSE_THE_REBIRTH_MAPPING_FILE_FIRST = 'Choose the Rebirth Mapping File first.'

# Used by: formats/mec/texture_hashes.py
MESSAGE_CHOOSE_THE_SHARED_OODLE_DLL_FIRST = 'Choose the shared Oodle DLL first.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_COMPLETED_PACKAGE_UMAP_S = 'Completed {completed_map_total}/{count} package UMAP(s)'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_COMPONENT_UNAVAILABLE = 'Component unavailable ({name}.{alias}): {exc}'

# Used by: ui/texture_browser.py
MESSAGE_CONFIGURE_THIS_GAME_S_PACKAGE_FOLDER_IN_THE_ADD_ON_PREFERENCES = "Configure this game's package folder in the add-on preferences."

# Used by: ui/operators.py
MESSAGE_CONNECTED_TO_WITHOUT_MOVING_ITS_HEAD = "Connected '{name}' to '{name_2}' without moving its head"

# Used by: formats/kdi/drivers.py
MESSAGE_CONSTRAINT_ON_BONE_HAS_SOURCE_BONE_S_BUT_WEIGHT_S = 'Constraint {value} on bone {target_name} has {count} source bone(s) but {count_2} weight(s)'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_CONTAINERS_MOUNTED_UNAVAILABLE_PACKAGES_UNREADABLE = '{value:,} containers mounted; {value_2:,} unavailable; {value_3:,} packages unreadable.'

# Used by: formats/kdi/nodetree.py
MESSAGE_COULD_NOT_BUILD_THE_GRAPH_VIEW = 'Could not build the graph view: {exc}'

# Used by: ui/operators.py
MESSAGE_COULD_NOT_CREATE_RMI_SURFACE = 'Could not create RMI surface: '

# Used by: formats/unreal_mesh/materials.py
MESSAGE_COULD_NOT_DECODE_TEXTURE = 'Could not decode texture: {path}'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_COULD_NOT_DETERMINE_THE_CHARACTER_FAMILY_FROM_THE_SELECTED_PAC = 'Could not determine the character family from the selected package armature.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_COULD_NOT_IDENTIFY_THE_BUILT_ARMATURE = 'Could not identify the built armature.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_COULD_NOT_IDENTIFY_THE_BUILT_CUTSCENE_ACTOR_ARMATURE = 'Could not identify the built cutscene actor armature.'

# Used by: games/rebirth/materials/rmi_surface.py
MESSAGE_COULD_NOT_LOAD_RMI_SURFACE_SOURCE_MODULE = "Could not load RMI_Surface source module '{path}'."

# Used by: formats/kdi/nodetree.py
MESSAGE_COULD_NOT_READ_THE_KDI = 'Could not read the KDI: {exc}'

# Used by: formats/kdi/drivers.py
MESSAGE_CREATED_SCALAR_ROTATION_DIRECTION_AND_ANCHOR_DRIVERS_DISABLED = 'Created {value} scalar, {value_2} rotation, {value_3} direction, and {value_4} anchor drivers; disabled inherited scale on {value_5} children; hid {value_6} helper/physics/leaf bones; translate {translation_axis_order}, scale {scale_axis_order}; frame {coordinate_profile}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_CREATED_VARIANT_BONE_COLLECTION_S_WITH_EXCLUSIVE_BONE_S = '; created {count} variant bone collection(s) with {bone_count} exclusive bone(s)'

# Used by: games/conventional_mesh.py
MESSAGE_CREATES_AN_ARMATURE_FROM_THE_LINKED_SKELETON_AND_IMPORTS_SKIN = 'Creates an armature from the linked Skeleton and imports skin weights.'

# Used by: games/crisis_core/importers/cutscenes.py
MESSAGE_CRISIS_CORE_CUTSCENE_IMPORT_FAILED = 'Crisis Core cutscene import failed: {exc}'

# Used by: games/crisis_core/importers/cutscenes.py
MESSAGE_CRISIS_CORE_CUTSCENE_INDEX_FAILED = 'Crisis Core cutscene index failed: {exc}'

# Used by: formats/unreal_package/session.py
MESSAGE_CUE4PARSE_RETURNED_NO_USABLE_IMAGE_PAYLOAD_FOR = 'CUE4Parse returned no usable image payload for {value}'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_CUTSCENE_IMPORT_FAILED = '{game_label} cutscene import failed: {exc}'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_CUTSCENE_INDEX_FAILED = '{game_label} cutscene index failed: {exc}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_CYCLIC_ATTACHMENT_SKIPPED = 'Cyclic attachment skipped: {value}'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_CYCLIC_OBJECT_BINDING = 'Cyclic object binding: {key}'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_CYCLIC_SUBSEQUENCE_SKIPPED = 'Cyclic subsequence skipped: {path}'

# Used by: formats/kdi/drivers.py
MESSAGE_DIRECTION_TARGET_ON_NEEDS_AIM_AND_UP_BONES = 'Direction target {value} on {target_name} needs aim and up bones'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_DOES_NOT_EXIST = '{label} does not exist: {path}'

# Used by: formats/kdi/drivers.py
MESSAGE_EFFECTOREXPR_HAS_AN_INPUT_FOR_SLOT_BUT_ONLY_SLOT_S = 'EffectorExpr {operator_index} has an input for slot {slot} but only {count} slot(s)'

# Used by: formats/kdi/drivers.py
MESSAGE_EFFECTOREXPR_HAS_NO_WIRE_FOR_INPUT_SLOT_S = 'EffectorExpr {operator_index} has no wire for input slot(s) {missing}'

# Used by: formats/kdi/drivers.py
MESSAGE_EFFECTOR_GRAPH_CONTAINS_A_CYCLE_AT_OPERATOR = 'Effector graph contains a cycle at operator {operator_index}'

# Used by: formats/kdi/drivers.py
MESSAGE_EFFECTOR_GRAPH_REFERENCES_MISSING_OPERATOR = 'Effector graph references missing operator {operator_index}'

# Used by: formats/kdi/drivers.py
MESSAGE_EFFECTOR_HAS_INPUTS_EXPECTED_EXACTLY_ONE = 'Effector {operator_index} has {count} inputs; expected exactly one'

# Used by: games/rebirth/importers/packages.py
MESSAGE_ENTER_A_CUTSCENE_ROOT_OR_CAMERA_PACKAGE_PATH = 'Enter a cutscene root or _Camera package path.'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_EVENT_PAWN_COMPONENT_S_BOUND_TO_MATINEE = '; {event_pawns} event-pawn component(s), {bound_event_pawns} bound to Matinee'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_EXISTING_ANIMATION_PRESERVED_SKIPPED_ANIMATION_ON_ENABLE_REPLA = 'Existing animation preserved; skipped animation on {name}. Enable Replace Existing Animation to apply it.'

# Used by: formats/kdi/drivers.py
MESSAGE_EXISTING_DRIVERS_OCCUPY_REQUESTED_KDI_CHANNELS = 'Existing drivers occupy {count} requested KDI channels'

# Used by: core/blender/lip_rig.py
MESSAGE_EXISTING_LIP_CONTROLS_ARE_INCOMPLETE_REMOVE_MOUTH_CONTROLS_BEF = 'Existing lip controls are incomplete; remove mouth controls before rebuilding.'

# Used by: core/blender/mouth_rig.py
MESSAGE_EXISTING_MOUTH_CONTROLS_ARE_INCOMPLETE_REMOVE_THEM_BEFORE_REBU = 'Existing mouth controls are incomplete; remove them before rebuilding.'

# Used by: ui/lut_node.py
MESSAGE_EXPECTED_A_32_PF_FLOATRGBA_VOLUME = 'Expected a 32³ PF_FloatRGBA volume.'

# Used by: formats/bnm/parser.py
MESSAGE_EXPECTED_A_BNM_JSON_ROOT_CONTAINING_EXACTLY_ONE_ASSET = 'Expected a BNM JSON root containing exactly one asset'

# Used by: formats/bnm/parser.py
MESSAGE_EXPECTED_GOT = 'Expected {BNM_ASSET_TYPE}, got {value}'

# Used by: formats/kdi/audit.py
MESSAGE_EXPECTED_THE_KDI_JSON_ROOT_TO_BE_A_ONE_ELEMENT_ARRAY = 'Expected the KDI JSON root to be a one-element array'

# Used by: formats/unreal_mesh/sequences.py, games/crisis_core/importers/cutscenes.py
MESSAGE_EXPLICIT_BINDING_OVERRIDES_REQUIRE_A_SINGLE_SELECTED_LEVELSEQU = 'Explicit binding overrides require a single selected LevelSequence.'

# Used by: ui/texture_browser.py
MESSAGE_FAILED = ' · {count} failed'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_FAST_ANIMATION_LOOPS_RESAMPLED_AT_SCENE_FPS_SEAM_LIMIT_REACHED = 'Fast animation loops resampled at scene FPS (seam limit reached): {path}'

# Used by: games/crisis_core/importers/static_mesh.py, games/remake/importers/static_mesh.py
MESSAGE_FF7R_ADD_ON_PREFERENCES_ARE_UNAVAILABLE = 'FF7R add-on preferences are unavailable.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_FF7R_REBIRTH_ADD_ON_PREFERENCES_ARE_UNAVAILABLE = 'FF7R Rebirth add-on preferences are unavailable.'

# Used by: formats/kdi/audit.py
MESSAGE_FILE = '; File: {name}'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_FOUND_COMPATIBLE_ANIMSEQUENCE_ASSETS = 'Found {count:,} compatible AnimSequence assets.'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_FOUND_LEVELSEQUENCE_ASSETS = 'Found {count:,} LevelSequence assets.'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_FULL_BODY_ACTION_S_CREATED = '; {actions} full-body action(s) created'

# Used by: formats/kdi/drivers.py
MESSAGE_GENERATED_SCALAR_ROTATION_DIRECTION_AND_ANCHOR_LAYERS_REQUEST = 'Generated scalar, rotation, direction, and anchor layers request the same target channel'

# Used by: formats/mec/texture_hashes.py
MESSAGE_GENERATION_FAILED_CHECK_THE_REBIRTH_FOLDER_MAPPINGS_AND_OODLE = 'Generation failed. Check the Rebirth folder, mappings and Oodle DLL. Any previous lookup is unchanged.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_GEOMETRY_CONTAINS_OUT_OF_RANGE_INDICES = 'Geometry contains out-of-range indices.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_GEOMETRY_DIRECTORY_IS_OUTSIDE_THIS_REQUEST_S_OUTPUT_FOLDER = "Geometry directory is outside this request's output folder."

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_GEOMETRY_EXCEEDS_BLENDER_S_MESH_INDEX_LIMITS = "Geometry exceeds Blender's mesh index limits."

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_GEOMETRY_IS_MISSING_REQUIRED_STREAMS = 'Geometry is missing required streams.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_GEOMETRY_UV_CHANNELS_ARE_NOT_CONSECUTIVE = 'Geometry UV channels are not consecutive.'

# Used by: core/blender/lip_rig.py, core/blender/mouth_rig.py
MESSAGE_HAS_ADDITIONAL_CHILDREN_DETACH_THEM_BEFORE_REMOVAL = "'{name}' has additional children; detach them before removal."

# Used by: games/rebirth/importers/packages.py
MESSAGE_HAS_NO_ASSOCIATED_SKELETON_ASSET = "'{virtual_path}' has no associated Skeleton asset."

# Used by: games/rebirth/importers/animations.py
MESSAGE_HAS_NO_REBIRTH_SKELETON_SOURCE = "'{name}' has no Rebirth Skeleton source."

# Used by: games/conventional_mesh.py
MESSAGE_HAS_NO_USABLE_LINKED_OR_INLINE_SKELETON_DATA = "'{virtual_path}' has no usable linked or inline Skeleton data."

# Used by: ui/preferences.py
MESSAGE_HIDE_OBJECTS_WHOSE_UASSET_ACTOR_OR_COMPONENT_NAME_MATCHES_THIS = 'Hide objects whose uasset, actor or component name matches this pattern (case-insensitive; * and ? wildcards supported)'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_HIGHLIGHT_OR_SELECT_AT_LEAST_ONE_CUTSCENE_MAP = 'Highlight or select at least one cutscene map.'

# Used by: games/conventional_map.py, games/rebirth/importers/packages.py
MESSAGE_HIGHLIGHT_OR_SELECT_AT_LEAST_ONE_UMAP_FROM_THE_PACKAGE_BROWSER = 'Highlight or select at least one UMAP from the package browser.'

# Used by: core/blender/mouth_rig.py
MESSAGE_HUMAN_MOUTH_PROFILE_HAS_NO_RECOGNIZED_LOWER_LIP_BONES = 'Human mouth profile has no recognized lower-lip bones.'

# Used by: core/blender/mouth_rig.py
MESSAGE_HUMAN_MOUTH_PROFILE_IS_MISSING = 'Human mouth profile is missing: '

# Used by: formats/unreal_mesh/animations.py
MESSAGE_IMPORTED_ACTIONS_KEYS_FAILURES = 'Imported {count:,} Actions, {value:,} keys; {count_2:,} failures.'

# Used by: games/conventional_animation.py
MESSAGE_IMPORTED_ACTION_S_TO_BONE_S_CHANNEL_KEY_S = "Imported {count} {game_name} action(s) to '{name}': {bones} bone(s), {keys:,} channel key(s)"

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_IMPORTED_CUTSCENES_INTO_SEPARATE_SCENES_FAILED_EACH_CUTSCENE_H = 'Imported {count:,} cutscenes into separate scenes; {count_2:,} failed. Each cutscene has its own UE Sequence Report in the Text Editor.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTED_KDI_DRIVERS_FROM = 'Imported KDI drivers from {virtual_path}'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_IMPORTED_KINEDRIVER_DRIVERS_FROM_NUMERIC_BONE_REFERENCES_RESOL = 'Imported KineDriver drivers from {virtual_path} ({converted_references:,} numeric bone references resolved).'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_IMPORTED_MATINEE_CUTSCENE_S_ACTOR_CAMERA_OBJECT_S = 'Imported {count} {game_label} Matinee cutscene(s): {created} actor/camera object(s){pawn_note}{action_note}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTED_NEARBY_UNTEXTURED_LOWEST_LOD_MEC_TERRAIN_FROM_MAP_S = 'Imported nearby untextured lowest-LoD MEC terrain from {maps_with_geometry} map(s)'

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTED_PACKAGE_CUTSCENE_INTO_COLLECTION_OBJECT_S = "Imported package cutscene '{cutscene_name}' into collection '{name}' ({object_count} object(s)"

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTED_REBIRTH_SKELETALMESH_ASSET_S_VERTICES_TRIANGLES_WEIGH = 'Imported {count:,} Rebirth SkeletalMesh asset(s): {vertex_count:,} vertices, {triangle_count:,} triangles, {weighted_count:,} weighted vertices, {influence_total:,} influences, {material_count:,} material slots, {bound_count:,} bound'

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTED_REBIRTH_STATICMESH_ASSET_S_VERTICES_TRIANGLES_MATERIA = 'Imported {count:,} Rebirth StaticMesh asset(s): {vertex_count:,} vertices, {triangle_count:,} triangles, {material_count:,} material slots'

# Used by: games/remake/importers/cutscenes.py
MESSAGE_IMPORTED_REMAKE_CUTSCENE_INTO_OBJECT_S = "Imported Remake cutscene '{name}' into '{name_2}' ({count} object(s)"

# Used by: games/remake/importers/static_mesh.py
MESSAGE_IMPORTED_REMAKE_KDI_DRIVERS_FROM = 'Imported Remake KDI drivers from {virtual_path}'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_IMPORTED_SEQUENCE_INSTANCES_OBJECTS_ANIMATION_SECTIONS_CAMERA = 'Imported {value:,} sequence instances, {value_2:,} objects, {value_3:,} animation sections, {value_4:,} camera markers; {count:,} unresolved bindings. Details: {value_5} in the Text Editor.'

# Used by: games/conventional_mesh.py
MESSAGE_IMPORTED_SKELETALMESH_ASSET_S_VERTICES_TRIANGLES_WEIGHTED_VERT = 'Imported {count:,} {game_name} SkeletalMesh asset(s): {vertices:,} vertices, {triangles:,} triangles, {weighted:,} weighted vertices, {influences:,} influences, {materials:,} material slots, {bound:,} bound{note}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTED_SKELETON_AS = "Imported skeleton as '{name}'{reduced_bone_note}{collection_note}{kdi_note}{mouth_note}"

# Used by: games/conventional_mesh.py
MESSAGE_IMPORTED_STATICMESH_ASSET_S_VERTICES_TRIANGLES_MATERIAL_SLOTS = 'Imported {count:,} {game_name} StaticMesh asset(s): {vertex_count:,} vertices, {triangle_count:,} triangles, {material_count:,} material slots'

# Used by: games/conventional_map.py
MESSAGE_IMPORTED_UMAP_S_PLACEMENT_S = 'Imported {count} {game_label} UMAP(s): {created:,} placement(s){missing_note}'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_IMPORTED_UNREAL_MESH_ES_ASSET_FAILURES_UNAVAILABLE_TEXTURES_UN = 'Imported {imported:,} Unreal mesh(es); {count:,} asset failures, {texture_failures:,} unavailable textures, {material_failures:,} unreadable materials. {geometry_note} See console for details.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_IMPORTED_UNREAL_UMAP_S_PLACEMENTS_MISSING_MESH_ASSETS_ASSET_FA = 'Imported {imported:,} Unreal UMAP(s), {created_total:,} placements, {count:,} missing mesh assets; {count_2:,} asset failures, {texture_failures:,} unavailable textures, {material_failures:,} unreadable materials. {geometry_note} See console for details.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_IMPORTS_COORDINATE0_COORDINATE3_SKIN_WEIGHTS_AND_RMI_SURFACE_M = 'Imports Coordinate0-Coordinate3, skin weights, and RMI_Surface and RM_Particle materials.'

# Used by: games/conventional_mesh.py
MESSAGE_IMPORTS_MESH_GEOMETRY_UVS_TANGENTS_AND_MATERIAL_SLOTS = 'Imports mesh geometry, UVs, tangents, and material slots.'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_ARROWS_BILLBOARDS_TEXT_LAYOUT_MARKERS_AND_EFFECTS = 'Import arrows, billboards, text, layout markers and effects'

# Used by: formats/unreal_package/importer.py
MESSAGE_IMPORT_ASSETS = 'Import {game_label} {label} assets'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_CAMERAS_AND_SCENE_CAPTURES = 'Import cameras and scene captures'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_COLLISION_FROM_SUPPORTED_REBIRTH_COLLISION_PACKAGES_ENA = 'Import collision from supported Rebirth collision packages; enable collision packages in preferences'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_DECAL_COMPONENTS = 'Import decal components'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_INSTANCED_FOLIAGE_AND_OTHER_INSTANCED_MESHES = 'Import instanced foliage and other instanced meshes'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_SKELETAL_MESH_PLACEMENTS = 'Import skeletal mesh placements'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_SKYLIGHTS_AS_WORLD_ENVIRONMENTS_USE_STORED_CUBEMAPS_WHE = 'Import skylights as world environments; use stored cubemaps when available and a uniform sky approximation for captured scenes'

# Used by: formats/ue_map/package_importer.py
MESSAGE_IMPORT_STATIC_MESH_PLACEMENTS = 'Import static mesh placements'

# Used by: formats/ue_map/package_importer.py
MESSAGE_INCLUDE_COMPONENTS_MARKED_HIDDEN_OR_NOT_VISIBLE_GAME_LOGIC_MAY = 'Include components marked hidden or not visible; game logic may show them later'

# Used by: formats/ue_map/instance_geometry.py
MESSAGE_INCOMPLETE_FOLIAGE_INSTANCE_STREAM_RANGE = 'Incomplete foliage instance stream range.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INCOMPLETE_GEOMETRY_STREAM = 'Incomplete geometry stream: {name}.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INCOMPLETE_SKIN_WEIGHT_STREAMS = 'Incomplete skin-weight streams.'

# Used by: ui/texture_browser.py
MESSAGE_INDEXING_TEXTURES = 'Indexing textures…'

# Used by: games/package_browser.py
MESSAGE_INITIAL_DIRECTORY_MUST_BE_INSIDE_ROOT_DIRECTORY = 'initial_directory must be inside root_directory'

# Used by: formats/ue_map/instance_geometry.py
MESSAGE_INVALID_FOLIAGE_INSTANCE_STREAM_DESCRIPTOR = 'Invalid foliage instance stream descriptor.'

# Used by: formats/ue_map/instance_geometry.py
MESSAGE_INVALID_FOLIAGE_INSTANCE_STREAM_RANGE = 'Invalid foliage instance stream range.'

# Used by: formats/ue_map/instance_geometry.py
MESSAGE_INVALID_FOLIAGE_TRANSFORM_ARRAY = 'Invalid foliage transform array.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INVALID_GEOMETRY_STREAM_DESCRIPTOR = 'Invalid geometry stream descriptor: {name}.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INVALID_GEOMETRY_STREAM_PATH = 'Invalid geometry stream path.'

# Used by: formats/unreal_package/session.py
MESSAGE_INVALID_HDR_LUT_SAMPLE_DATA = 'Invalid HDR LUT sample data'

# Used by: formats/mec/importer.py
MESSAGE_INVALID_IMPORT_TABLE_RANGE_START_END_UMAP_SIZE = 'Invalid import table range: start={export_table_offset} end={import_table_end} umap_size={count}'

# Used by: formats/ue_map/landscapes.py
MESSAGE_INVALID_LANDSCAPE_STREAM_METADATA_REBUILD_THE_MATCHING_BRIDGE = 'Invalid Landscape stream metadata; rebuild the matching bridge.'

# Used by: formats/ue_map/instance_geometry.py
MESSAGE_INVALID_OR_INCOMPLETE_FOLIAGE_INSTANCE_STREAM = 'Invalid or incomplete foliage instance stream.'

# Used by: formats/ue_map/landscapes.py
MESSAGE_INVALID_OR_INCOMPLETE_TERRAIN_STREAM = 'Invalid or incomplete terrain stream: {name}.'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_INVALID_SEQUENCER_RATIONAL_FRAME_RATE = 'Invalid Sequencer rational frame rate.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INVALID_SKIN_INFLUENCES = 'Invalid skin influences.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INVALID_SKIN_INFLUENCE_COUNT = 'Invalid skin influence count.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_INVALID_SKIN_WEIGHT_OFFSETS = 'Invalid skin-weight offsets.'

# Used by: formats/kdi/drivers.py
MESSAGE_INVALID_TARGET_AXIS_ORDER = 'Invalid target axis order: {axis_order!r}'

# Used by: formats/ue_map/landscapes.py
MESSAGE_INVALID_TERRAIN_LOD_OR_VERTEX_BUDGET = 'Invalid terrain LOD or vertex budget.'

# Used by: formats/ue_map/landscapes.py
MESSAGE_INVALID_TERRAIN_STREAM_DESCRIPTOR = 'Invalid terrain stream descriptor: {name}.'

# Used by: formats/kdi/audit.py
MESSAGE_KDI_AUDIT_FAILED = 'KDI audit failed: {exc}'

# Used by: formats/kdi/drivers.py
MESSAGE_KDI_AUDIT_FOUND_BLOCKER_S_SEE_BLENDER_TEXT = 'KDI audit found {blocker_count} blocker(s); see Blender Text {text_name}'

# Used by: formats/kdi/audit.py
MESSAGE_KDI_AUDIT_MISSING_BONES_TEXT = 'KDI audit {status}; {missing_count} missing bones; Text: {text_name}'

# Used by: formats/kdi/drivers.py
MESSAGE_KDI_CLEANUP_FAILED = 'KDI cleanup failed: {exc}'

# Used by: formats/kdi/drivers.py
MESSAGE_KDI_GENERATION_FAILED = 'KDI generation failed: {exc}'

# Used by: formats/kdi/audit.py
MESSAGE_KDI_JSON_DOES_NOT_CONTAIN_AN_OBJECT_WITH_PROPERTIES = 'KDI JSON does not contain an object with Properties'

# Used by: formats/kdi/nodetree.py
MESSAGE_KDI_JSON_NOT_FOUND = 'KDI JSON not found: {path}'

# Used by: ui/textures.py
MESSAGE_KEEP_THE_ORIGINAL_TEXTURE_RESOLUTION = 'Keep the original texture resolution'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_KINEDRIVER_ASSET_HAS_NO_PROPERTIES_OBJECT = 'KineDriver asset has no Properties object.'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_KINEDRIVER_IMPORT_FAILED = '{game_name} KineDriver import failed: {exc}'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_KINEDRIVER_INDEX_FAILED = '{game_name} KineDriver index failed: {exc}'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_KINEDRIVER_REFERENCES_BONE_INDEX_INDICES_NOT_PRESENT_ON_THE_AC = 'KineDriver references bone index/indices not present on the active armature: {preview}. Import the matching full Kingdom Hearts skeleton.'

# Used by: formats/ue_map/landscapes.py
MESSAGE_LANDSCAPE_STREAMS_ARE_INCOMPLETE_OR_UNEXPECTED = 'Landscape streams are incomplete or unexpected.'

# Used by: core/blender/ik_rig.py
MESSAGE_LEAVE_EDIT_MODE_BEFORE_GENERATING_IK_CONTROLS = 'Leave Edit Mode before generating IK controls.'

# Used by: core/blender/mouth_rig.py
MESSAGE_LEAVE_EDIT_MODE_BEFORE_GENERATING_OR_REMOVING_MOUTH_CONTROLS = 'Leave Edit Mode before generating or removing mouth controls.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_LEVEL_COLLECTION_S = ', {adopted} level collection(s)'

# Used by: core/blender/lip_rig.py
MESSAGE_LIP_BONE_IS_NOT_AN_UNCONNECTED_FACE_BASE_CHILD = "Lip bone '{name}' is not an unconnected face-base child."

# Used by: core/blender/lip_rig.py
MESSAGE_LIP_CENTER_IS_OUTSIDE_THE_MOUTH_CORNERS = 'Lip center is outside the mouth corners.'

# Used by: core/blender/lip_rig.py
MESSAGE_LIP_CONTROLS_REQUIRE_A_SUPPORTED_VERSION_AND_SINGLE_USER_ARMAT = 'Lip controls require a supported version and single-user armature data.'

# Used by: core/blender/lip_rig.py
MESSAGE_LIP_CORNERS_ARE_TOO_CLOSE_TO_ESTIMATE_A_LIP_CURVE = 'Lip corners are too close to estimate a lip curve.'

# Used by: core/blender/lip_rig.py
MESSAGE_LIP_SETUP_CHANGED_THE_INCOMING_POSE_OF_SETUP_WAS_REMOVED = "Lip setup changed the incoming pose of '{name}'; setup was removed."

# Used by: ui/texture_browser.py
MESSAGE_LOADED_TEXTURE_S = 'Loaded {loaded} texture(s)'

# Used by: ui/texture_browser.py
MESSAGE_LOADING_PREVIEW = 'Loading preview…'

# Used by: ui/texture_browser.py
MESSAGE_LOADING_TEXTURE = 'Loading texture {value} / {count}…'

# Used by: ui/texture_browser.py
MESSAGE_LOADING_TEXTURE_BROWSER = 'Loading texture browser…'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_LOAD_THE_ASSET_LIST_USING_THE_CURRENT_MOUNT_SETTINGS_FIRST = 'Load the asset list using the current mount settings first.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_LOAD_THE_COMPATIBLE_ANIMATION_LIST_FIRST = 'Load the compatible animation list first.'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_LOAD_THE_SEQUENCE_LIST_FIRST = 'Load the sequence list first.'

# Used by: core/blender/mouth_rig.py
MESSAGE_MAKE_THE_ARMATURE_DATA_SINGLE_USER_BEFORE_REMOVING_MOUTH_CONTR = 'Make the armature data single-user before removing mouth controls.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_MATERIALS_USE_THE_SELECTED_PROFILE_S_TEXTURE_MAPPINGS = "Materials use the selected profile's texture mappings."

# Used by: formats/niagara/package_data.py
MESSAGE_MATERIAL_OVERRIDES_ARE_UNREADABLE_MESH_MATERIALS_ARE_USED = '{name}: material overrides are unreadable; mesh materials are used.'

# Used by: formats/niagara/package_data.py
MESSAGE_MATERIAL_OVERRIDE_MODE_IS_UNREADABLE_MESH_MATERIALS_ARE_USED = '{name}: material override mode is unreadable; mesh materials are used.'

# Used by: formats/unreal_mesh/session.py
MESSAGE_MATERIAL_REFERENCES_COULD_NOT_BE_READ = 'Material references could not be read: {asset_path}: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_MEC_DATASET_S = '; {processed_total} MEC dataset(s)'

# Used by: games/conventional_map.py
MESSAGE_MESH_ASSET_S_MISSING = '; {count} mesh asset(s) missing'

# Used by: games/rebirth/importers/packages.py
MESSAGE_MESH_BONE_USAGE_IS_UNAVAILABLE_CANNOT_MAKE_A_REDUCED_SKELETON = 'Mesh bone usage is unavailable; cannot make a reduced skeleton.'

# Used by: formats/niagara/package_data.py
MESSAGE_MESH_ENTRY_HAS_NO_READABLE_MESH_REFERENCE = '{name}: mesh entry {index} has no readable mesh reference.'

# Used by: formats/unreal_package/importer.py
MESSAGE_MESH_IMPORT_FAILED = '{game_label} mesh import failed: {exc}'

# Used by: formats/unreal_package/importer.py
MESSAGE_MESH_INDEX_FAILED = '{game_label} mesh index failed: {exc}'

# Used by: ui/texture_browser.py
MESSAGE_MOUNTING_GAME_PACKAGES = 'Mounting game packages…'

# Used by: formats/unreal_package/texture_browser.py
MESSAGE_MOUNTING_THE_GAME_PACKAGES_TIMED_OUT_CHECK_THE_GAME_CONFIGURAT = 'Mounting the game packages timed out. Check the game configuration, then refresh.'

# Used by: core/blender/mouth_rig.py
MESSAGE_MOUTH_BONE_MUST_BE_AN_UNCONNECTED_CHILD_OF = "Mouth bone '{name}' must be an unconnected child of {FACE}."

# Used by: ui/mouth_rig.py
MESSAGE_MOUTH_CONTROLS_READY_JAW_DRIVES_BONES_SETTINGS_ARE_ON_THE_CONT = 'Mouth controls ready: jaw drives {count} bones; settings are on the control bones'

# Used by: core/blender/mouth_rig.py
MESSAGE_MOUTH_CONTROLS_REQUIRE_AN_ARMATURE_WITH_SINGLE_USER_DATA = 'Mouth controls require an armature with single-user data.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_MOUTH_CONTROLS_SKIPPED = '; mouth controls skipped'

# Used by: games/rebirth/importers/packages.py
MESSAGE_MOUTH_CONTROLS_SKIPPED_4003C1E3 = 'Mouth controls skipped: {exc}'

# Used by: core/blender/mouth_rig.py
MESSAGE_MOUTH_SETUP_CHANGED_THE_NEUTRAL_POSE_OF_SETUP_WAS_REMOVED = "Mouth setup changed the neutral pose of '{name}'; setup was removed."

# Used by: games/rebirth/importers/packages.py
MESSAGE_NEARBY_MEC_TERRAIN_IMPORT_FAILED = 'Nearby MEC terrain import failed: {exc}'

# Used by: formats/ue_map/assemblies.py
MESSAGE_NESTED_T3D_ACTOR_BLOCK = 'Nested T3D actor block'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_NIAGARA_ASSET_LIST_FAILED = 'Niagara asset list failed: {exc}'
MESSAGE_NIAGARA_IMPORT_FAILED = 'Niagara import failed: {exc}'
MESSAGE_NIAGARA_MAP_IMPORT_COUNT = '. Imported {count} Niagara systems or mesh fallbacks.'
MESSAGE_NO_NIAGARA_SYSTEMS_OR_MESHES_IMPORTED = 'No Niagara systems or referenced meshes could be imported. See the console for details.'
MESSAGE_IMPORTED_NIAGARA_SYSTEMS_AND_MESHES = 'Imported Niagara systems ({systems}) and mesh fallback objects ({meshes}).'
MESSAGE_NIAGARA_OMITTED_EMITTERS = 'Omitted emitters: {emitters}'
MESSAGE_NIAGARA_OMITTED_EVENTS = 'Event output omitted from emitters: {emitters}'
MESSAGE_NIAGARA_OMITTED_COLLISIONS = 'Scene collision is not simulated for emitters: {emitters}'
MESSAGE_NIAGARA_EVENT_SPACE_APPROXIMATION = 'Event space conversion is approximate for differently transformed emitters: {emitters}'
MESSAGE_NIAGARA_DEFAULT_MESH_SAMPLES = 'Static mesh sampling uses cooked default meshes and approximates source motion for emitters: {emitters}'
MESSAGE_NIAGARA_SCENE_COLLISION_PREVIEW = 'GPU scene-depth collision uses preview collection "{collection}"; link collision meshes to it.'
MESSAGE_NIAGARA_PARTIAL_IMPORTS_SEE_CONSOLE = ' {count} system(s) had partial simulations. See the console for details.'

# Used by: formats/unreal_mesh/niagara.py
MESSAGE_LOAD_THE_NIAGARA_LIST_FIRST = 'Load the Niagara list first.'
MESSAGE_REFRESH_THE_NIAGARA_LIST_AFTER_CHANGING_THE_GAME_PROFILE = 'Refresh the Niagara list after changing the game profile or path filter.'
MESSAGE_FOUND_NIAGARA_ASSETS = 'Found {count:,} NiagaraSystem assets.'
MESSAGE_NIAGARA_INDEXING_FAILED = 'Niagara indexing failed: {exc}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_NONPOSITIVE_ANIMATION_PLAYRATE_IS_NOT_SUPPORTED_USE_BREVERSE_F = 'Nonpositive animation PlayRate is not supported; use bReverse for reverse playback.'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_NONPOSITIVE_SUBSEQUENCE_TIME_SCALE_SKIPPED = 'Nonpositive subsequence time scale skipped: {path}'

# Used by: formats/ue_map/instance_geometry.py
MESSAGE_NON_FINITE_FOLIAGE_INSTANCE_TRANSFORM = 'Non-finite foliage instance transform.'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_NON_FINITE_GEOMETRY_STREAM = 'Non-finite geometry stream: {name}.'

# Used by: formats/ue_map/assemblies.py
MESSAGE_NON_FINITE_PREFAB_LIGHT_VALUE = 'Non-finite prefab light value'

# Used by: formats/ue_map/assemblies.py
MESSAGE_NON_FINITE_PREFAB_TRANSFORM = 'Non-finite prefab transform'

# Used by: formats/ue_map/landscapes.py
MESSAGE_NON_FINITE_TERRAIN_STREAM = 'Non-finite terrain stream: {name}.'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_NON_LINEAR_SECTION_EASING_APPROXIMATED_AS_LINEAR = 'Non-linear section easing approximated as linear: {value}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_NON_LOCAL_SEQUENCE_BINDING_ID_IS_NOT_RESOLVED = 'Non-local sequence binding ID is not resolved: {reference}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_NON_RELATIVE_ATTACHMENT_RULES_NOT_IMPORTED = 'Non-relative attachment rules not imported: {value}'

# Used by: formats/kdi/nodetree.py
MESSAGE_NOTHING_TO_SHOW_FOR_NO_OPERATOR_IN_THIS_KDI_DRIVES_THAT_BONE = "Nothing to show for '{target_bone}' -- no operator in this KDI drives that bone."

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_NOT_A_STOCK_LEVELSEQUENCE = 'Not a stock LevelSequence: {path}'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_NO_ANIMATIONS_IMPORTED = 'No animations imported.'

# Used by: games/conventional_animation.py
MESSAGE_NO_ANIMATION_ACTIONS_WERE_IMPORTED_SEE_THE_CONSOLE_FOR_DETAILS = 'No animation actions were imported; see the console for details.'

# Used by: games/rebirth/importers/animations.py
MESSAGE_NO_ANIMATION_TRACKS_MATCHED_BONES_ON_THE_SELECTED_ARMATURE = 'No animation tracks matched bones on the selected armature.'

# Used by: games/conventional_animation.py
MESSAGE_NO_ANIMSEQUENCE_ASSETS_WERE_FOUND_FOR_THIS_RIG = 'No {game_name} AnimSequence assets were found for this rig.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_NO_ASSETS_WERE_IMPORTED = 'No assets were imported.'

# Used by: core/blender/skeletons.py
MESSAGE_NO_BONES_TO_IMPORT = 'No bones to import.'

# Used by: games/crisis_core/importers/cutscenes.py
MESSAGE_NO_CRISIS_CORE_LEVELSEQUENCE_ASSETS_WERE_FOUND = 'No Crisis Core LevelSequence assets were found.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_NO_DECODED_ANIMATION_TRACKS_MATCH_THIS_ARMATURE = 'No decoded animation tracks match this armature.'

# Used by: formats/kdi/nodetree.py
MESSAGE_NO_EMBEDDED_KDI_GRAPH_WAS_FOUND_SELECT_AN_ARMATURE_WITH_IMPORT = 'No embedded KDI graph was found. Select an armature with imported KDI drivers, or choose a KDI JSON file.'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_NO_FINITE_PLAYBACK_RANGE_IN = 'No finite playback range in {path}'

# Used by: formats/ue_map/map_import.py
MESSAGE_NO_GAME_ADAPTER_CONFIGURED_PACKAGE_SKELETALMESH_BINDING = 'No game adapter configured package SkeletalMesh binding.'

# Used by: formats/mec/parser.py
MESSAGE_NO_GROUP_ARRAY_WITHIN_BYTES_OF_THE_COMPONENT_AT = 'no group array within {GROUP_ARRAY_SEARCH_BYTES} bytes of the component at {comp_offset}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_NO_KDI_ASSETS_WERE_FOUND_IN_THE_MOUNTED_GAME_PACKAGES = 'No _KDI assets were found in the mounted game packages.'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_NO_KINEDRIVER_ASSETS_WERE_FOUND_IN_THE_PACKAGES = 'No {game_name} KineDriver assets were found in the packages.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_NO_MAPS_WERE_IMPORTED = 'No maps were imported.'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_NO_MATINEE_CUTSCENE_MAPS_WERE_FOUND = 'No {game_label} Matinee cutscene maps were found.'

# Used by: formats/unreal_package/importer.py
MESSAGE_NO_MESH_ASSETS_WERE_FOUND = 'No {game_label} {value}Mesh assets were found.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_NO_MESH_REFERENCESKELETON_BONES_WERE_FOUND_BESIDE_THIS_SKELETO = 'No mesh ReferenceSkeleton bones were found beside this Skeleton.'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_NO_MOVIESCENE_IN = 'No MovieScene in {path}'

# Used by: core/blender/z_fighting.py
MESSAGE_NO_OPPOSITE_FACING_DUPLICATE_FACES_FOUND_IN_THE_SELECTED_OBJEC = 'No opposite-facing duplicate faces found in the selected objects'

# Used by: formats/unreal_mesh/session.py
MESSAGE_NO_PACKAGE_CONTAINERS_WERE_MOUNTED_CHECK_THE_FOLDER_CUE4PARSE = 'No package containers were mounted. Check the folder, CUE4Parse profile, AES key, and compression library.'

# Used by: formats/niagara/package_data.py
MESSAGE_NO_READABLE_MESH_ENTRIES = '{name}: no readable mesh entries.'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_NO_READABLE_PACKAGE_HEADERS_WERE_FOUND_IN_THIS_FOLDER = 'No readable package headers were found in this folder.'

# Used by: ui/lut_node.py
MESSAGE_NO_READABLE_VOLUME_PIXELS = 'No readable volume pixels.'

# Used by: formats/unreal_mesh/maps.py
MESSAGE_NO_REFERENCE_SKELETON_AVAILABLE_FOR = 'No reference skeleton available for {path}'

# Used by: games/remake/importers/cutscenes.py
MESSAGE_NO_REMAKE_CAMERA_LEVELSEQUENCE_PACKAGES_WERE_FOUND = 'No Remake _Camera LevelSequence packages were found.'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_NO_REMAKE_KDI_ASSETS_WERE_FOUND_IN_THE_MOUNTED_PACKAGES = 'No Remake _KDI assets were found in the mounted packages.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_NO_SELECTED_UMAP_PRODUCED_IMPORTABLE_GEOMETRY_OR_ACTORS = 'No selected UMAP produced importable geometry or actors.{detail}'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_NO_SERIALIZED_SCENE_COMPONENTS_FOR_CREATED_A_TRANSFORM_PLACEHO = 'No serialized scene components for {name}; created a transform placeholder.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_NO_SKELETON_ASSETS_WERE_FOUND_IN_THE_MOUNTED_GAME_PACKAGES = 'No _Skeleton assets were found in the mounted game packages.'

# Used by: ui/texture_browser.py
MESSAGE_NO_STORED_IMAGE_PIXELS = 'No stored image pixels'

# Used by: formats/ue_map/package_importer.py
MESSAGE_NO_UMAP_ASSETS_WERE_FOUND = 'No {game_label} UMAP assets were found.'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_NO_UNIQUE_ARMATURE_FOR_ANIMATION_BINDING = 'No unique armature for animation binding {value}'

# Used by: formats/mec/importer.py
MESSAGE_NO_VALID_MASSIVEENVIRONMENTCOMPONENT0_FOUND_IN_SELECTED_FILES = 'No valid MassiveEnvironmentComponent0 found in selected files.'

# Used by: formats/kdi/nodetree.py
MESSAGE_OPERATORS_CONNECTIONS_OF_OPERATORS_IN_THE_ASSET = "'{name}': {value} operators, {value_2} connections (of {value_3} operators in the asset)"

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_OVERRIDE_OBJECT_DOES_NOT_EXIST = 'Override object does not exist: {override}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_CUTSCENE_IMPORT_FAILED = 'Package cutscene import failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_CUTSCENE_INDEX_FAILED = 'Package cutscene index failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_IMPORT_FAILED = 'Package import failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_KDI_IMPORT_FAILED = 'Package KDI import failed: {exc}'

# Used by: formats/ue_map/map_import.py
MESSAGE_PACKAGE_MAP_ENTRIES_MUST_BE_A_LIST_OF_OBJECTS = 'Package map entries must be a list of objects'

# Used by: formats/unreal_package/session.py
MESSAGE_PACKAGE_MESH_INDEXING_FAILED = 'Package mesh indexing failed'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_SKELETALMESH_IMPORT_FAILED = 'Package SkeletalMesh import failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_SKELETON_IMPORT_FAILED = 'Package Skeleton import failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_STATICMESH_IMPORT_FAILED = 'Package StaticMesh import failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_PACKAGE_S_COULD_NOT_BE_SCANNED = '; {count} package(s) could not be scanned'

# Used by: formats/ue_map/assemblies.py
MESSAGE_PREFAB_COMPONENT_HAS_NO_UNAMBIGUOUS_OWNER_PATH = 'Prefab component has no unambiguous owner path'

# Used by: formats/ue_map/assemblies.py
MESSAGE_PREFAB_CONTENT_IS_MISSING_OR_EXCEEDS_THE_8_MB_LIMIT = 'Prefab content is missing or exceeds the 8 MB limit'

# Used by: formats/ue_map/assemblies.py
MESSAGE_PREFAB_EXCEEDS_THE_10_000_ACTOR_LIMIT = 'Prefab exceeds the 10,000 actor limit'

# Used by: formats/ue_map/assemblies.py
MESSAGE_PREFAB_MATERIAL_SLOT_EXCEEDS_255 = 'Prefab material slot exceeds 255'

# Used by: ui/texture_browser.py
MESSAGE_PREVIEW_UNAVAILABLE = 'Preview unavailable'

# Used by: formats/unreal_mesh/materials.py
MESSAGE_PROFILE_PBR_MAPPING_COULD_NOT_FIND_ANY_TEXTURE_PARAMETER_FOR = 'Profile PBR mapping could not find any texture parameter for {slot}: {names}.'

# Used by: formats/kdi/audit.py
MESSAGE_PROPERTIES_OPERATORS_IS_NOT_AN_ARRAY = 'Properties.Operators is not an array'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_READ_BINDINGS_ACROSS_SEQUENCE_INSTANCES_EMPTY_TARGETS_USE_AUTO = 'Read {count:,} bindings across {count_2:,} sequence instances. Empty targets use automatic resolution.'

# Used by: ui/light_attenuation.py
MESSAGE_REAPPLY_UE_AUTHORING_VALUES_TO_THE_LIGHT_AND_SOURCE_HELPERS_BA = 'Reapply UE authoring values to the light and source helpers; baked lights remain baked'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_REFRESH_THE_SEQUENCE_LIST_AFTER_CHANGING_THE_GAME_PROFILE = 'Refresh the sequence list after changing the game profile.'

# Used by: games/remake/importers/cutscenes.py
MESSAGE_REMAKE_CUTSCENE_IMPORT_FAILED = 'Remake cutscene import failed: {exc}'

# Used by: games/remake/importers/cutscenes.py
MESSAGE_REMAKE_CUTSCENE_INDEX_FAILED = 'Remake cutscene index failed: {exc}'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_REMAKE_KDI_IMPORT_FAILED = 'Remake KDI import failed: {exc}'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_REMAKE_KDI_INDEX_FAILED = 'Remake KDI index failed: {exc}'

# Used by: formats/kdi/drivers.py
MESSAGE_REMOVED_DRIVERS_AND_RESTORED_SCALE_INHERITANCE_SETTINGS = 'Removed {removed} drivers and restored {restored} scale-inheritance settings'

# Used by: ui/mouth_rig.py
MESSAGE_REMOVED_GENERATED_MOUTH_CONTROLS = 'Removed generated mouth controls'

# Used by: core/blender/lip_rig.py
MESSAGE_RESERVED_LIP_BONE_ALREADY_EXISTS = "Reserved lip bone '{name}' already exists."

# Used by: core/blender/lip_rig.py
MESSAGE_RESERVED_LIP_CONSTRAINT_ALREADY_EXISTS_ON = "Reserved lip constraint already exists on '{name}'."

# Used by: core/blender/mouth_rig.py
MESSAGE_RESERVED_MOUTH_BONE_ALREADY_EXISTS = "Reserved mouth bone '{name}' already exists."

# Used by: core/blender/mouth_rig.py
MESSAGE_RESERVED_MOUTH_CONSTRAINT_ALREADY_EXISTS_ON = "Reserved mouth constraint already exists on '{name}'."

# Used by: core/blender/lip_rig.py
MESSAGE_RESERVED_PROPERTY_ALREADY_EXISTS_ON_THE_JAW_CONTROL = "Reserved property '{prop}' already exists on the jaw control."

# Used by: games/rebirth/importers/niagara.py
MESSAGE_RESOURCE_FAILURE_S_SEE_CONSOLE = ' {count} resource failure(s); see console.'

# Used by: games/conventional_animation.py
MESSAGE_REST_POSE_DIFFERS_FROM_THE_ANIMATION_BIND_POSE_BY_IMPORT_THE_P = "'{name}' rest pose differs from the animation bind pose by {error:.3f}. Import the package Skeleton for the expected bone frame."

# Used by: games/rebirth/importers/packages.py
MESSAGE_RETAINED_HIERARCHY_BONE_S_FROM_MESH_REFERENCESKELETON_BONE_S = '; retained {retained_count} hierarchy bone(s) from {referenced_count} mesh ReferenceSkeleton bone(s)'

# Used by: games/rebirth/materials/rmi_surface.py
MESSAGE_RMI_SURFACE_RUNTIME_SOURCES_ARE_MISSING_EXPECTED_PACKAGED_SOUR = "RMI_Surface runtime sources are missing. Expected packaged sources in '{packaged}' or the sibling material-research checkout. See README_ADDON.md."

# Used by: games/rebirth/materials/rmi_surface.py
MESSAGE_RMI_TEXTURE_SLOT_HAS_NO_FALLBACK_MIX = 'RMI texture slot {role!r} has no fallback Mix'

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_HAS_DUPLICATE_INPUT = 'Rotation target {value} has duplicate input {parameter}'

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_HAS_NODE_BASE_SPACE_WITHOUT_A_BASE_BONE = 'Rotation target {value} has NODE base space without a base bone'

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_HAS_UNSUPPORTED_SCALAR_INPUT = 'Rotation target {value} has unsupported scalar input {value_2}'

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_NAMES_BASE_BONE_WHICH_IS_NOT_IN_THIS_ARMATURE = "Rotation target {value} names base bone '{base_name}', which is not in this armature"

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_USES_UNSUPPORTED_ASQUATANGLE = 'Rotation target {value} uses unsupported AsQuatAngle'

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_USES_UNSUPPORTED_BASE_SPACE = 'Rotation target {value} uses unsupported {base_type} base space'

# Used by: formats/kdi/drivers.py
MESSAGE_ROTATION_TARGET_USES_UNSUPPORTED_MIRRORING = 'Rotation target {value} uses unsupported mirroring'

# Used by: formats/kdi/drivers.py
MESSAGE_SCALAR_STAGE_DOES_NOT_YET_SUPPORT_MIRRORED_SOURCE_NODE = 'Scalar stage does not yet support mirrored source node {value}'

# Used by: formats/kdi/drivers.py
MESSAGE_SCALAR_STAGE_DOES_NOT_YET_SUPPORT_REVERSEORDER_SOURCE_NODE = 'Scalar stage does not yet support ReverseOrder source node {value}'

# Used by: games/conventional_animation.py
MESSAGE_SELECTED_ANIMATION_S_FAILED_SEE_THE_CONSOLE_FOR_DETAILS = '{count} selected animation(s) failed; see the console for details.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_SELECT_AN_ARMATURE_IMPORTED_FROM_A_GENERIC_SKELETALMESH_FIRST = 'Select an armature imported from a generic SkeletalMesh first.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_SELECT_AN_ARMATURE_TO_BIND_OR_ENABLE_BUILD_ARMATURE = 'Select an armature to bind, or enable Build Armature.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_SELECT_AT_LEAST_ONE_ANIMATION = 'Select at least one animation.'

# Used by: games/conventional_animation.py
MESSAGE_SELECT_AT_LEAST_ONE_ANIMATION_IN_THE_PACKAGE_BROWSER = 'Select at least one animation in the package browser.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_SELECT_AT_LEAST_ONE_ASSET_IN_THE_PACKAGE_BROWSER = 'Select at least one asset in the package browser.'

# Used by: games/crisis_core/importers/cutscenes.py
MESSAGE_SELECT_AT_LEAST_ONE_CRISIS_CORE_LEVELSEQUENCE = 'Select at least one Crisis Core LevelSequence.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_SELECT_AT_LEAST_ONE_CUTSCENE_IMPORT_TYPE = 'Select at least one cutscene import type.'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_SELECT_AT_LEAST_ONE_LEVELSEQUENCE_ITS_NESTED_SHOTS_ARE_IMPORTE = 'Select at least one LevelSequence. Its nested shots are imported automatically.'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_SELECT_AT_LEAST_ONE_NIAGARA_SYSTEM_IN_THE_PACKAGE_BROWSER = 'Select at least one Niagara system in the package browser.'

# Used by: games/conventional_mesh.py, games/rebirth/importers/packages.py
MESSAGE_SELECT_AT_LEAST_ONE_SKELETALMESH_IN_THE_PACKAGE_BROWSER = 'Select at least one SkeletalMesh in the package browser.'

# Used by: games/conventional_mesh.py, games/rebirth/importers/packages.py
MESSAGE_SELECT_AT_LEAST_ONE_STATICMESH_IN_THE_PACKAGE_BROWSER = 'Select at least one StaticMesh in the package browser.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_SELECT_AT_LEAST_ONE_UMAP_IN_THE_PACKAGE_BROWSER = 'Select at least one UMAP in the package browser.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_SELECT_A_GENERIC_IMPORTED_ARMATURE_FIRST = 'Select a generic imported armature first.'

# Used by: ui/texture_browser.py
MESSAGE_SELECT_A_TEXTURE_TO_PREVIEW = 'Select a texture to preview'

# Used by: games/remake/importers/cutscenes.py
MESSAGE_SELECT_EXACTLY_ONE_CAMERA_PACKAGE = 'Select exactly one _Camera package.'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_SELECT_EXACTLY_ONE_KINEDRIVER_ASSET_IN_THE_PACKAGE_BROWSER = 'Select exactly one KineDriver asset in the package browser.'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_SELECT_EXACTLY_ONE_LEVELSEQUENCE_TO_INSPECT_ACTOR_BINDINGS = 'Select exactly one LevelSequence to inspect actor bindings.'

# Used by: games/conventional_animation.py
MESSAGE_SELECT_THE_ARMATURE_THAT_SHOULD_RECEIVE_THE_ANIMATION = 'Select the armature that should receive the animation.'

# Used by: formats/kdi/drivers.py
MESSAGE_SELECT_THE_GENERATED_ARMATURE_AND_MAKE_IT_ACTIVE = 'Select the generated armature and make it active'

# Used by: formats/kdi/audit.py, formats/kdi/drivers.py
MESSAGE_SELECT_THE_IMPORTED_ARMATURE_AND_MAKE_IT_ACTIVE = 'Select the imported armature and make it active'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_SELECT_THE_IMPORTED_REMAKE_ARMATURE_AND_MAKE_IT_ACTIVE = 'Select the imported Remake armature and make it active'

# Used by: games/rebirth/importers/packages.py
MESSAGE_SELECT_THE_MATCHING_ARMATURE_BEFORE_IMPORTING_OR_DISABLE_BIND = 'Select the matching armature before importing, or disable Bind Active Armature.'

# Used by: games/conventional_mesh.py
MESSAGE_SELECT_THE_MATCHING_ARMATURE_OR_ENABLE_BUILD_SKELETON_FROM_PAC = 'Select the matching armature, or enable Build Skeleton from Package.'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_SELECT_THE_MATCHING_KINGDOM_HEARTS_ARMATURE_AND_MAKE_IT_ACTIVE = 'Select the matching Kingdom Hearts armature and make it active.'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_SEQUENCE_EXCEEDS_THE_SAMPLE_SAFETY_LIMIT = 'Sequence exceeds the {max_samples:,}-sample safety limit.'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_SEQUENCE_INDEXING_FAILED = 'Sequence indexing failed: {exc}'

# Used by: games/crisis_core/importers/static_mesh.py
MESSAGE_SET_A_VALID_CRISIS_CORE_MAPPING_FILE = 'Set a valid Crisis Core mapping file.'

# Used by: games/crisis_core/importers/static_mesh.py
MESSAGE_SET_A_VALID_CRISIS_CORE_REUNION_INSTALL_FOLDER = 'Set a valid CRISIS CORE REUNION install folder.'

# Used by: games/rebirth/importers/niagara.py, games/rebirth/importers/packages.py
MESSAGE_SET_A_VALID_FINAL_FANTASY_VII_REBIRTH_INSTALL_FOLDER = 'Set a valid FINAL FANTASY VII REBIRTH install folder.'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_SET_A_VALID_FINAL_FANTASY_VII_REMAKE_INTERGRADE_INSTALL_FOLDER = 'Set a valid FINAL FANTASY VII REMAKE INTERGRADE install folder.'

# Used by: games/conventional_mesh.py
MESSAGE_SET_A_VALID_INSTALL_FOLDER = 'Set a valid {game_name} install folder.'

# Used by: games/conventional_mesh.py
MESSAGE_SET_A_VALID_MAPPING_FILE = 'Set a valid {game_name} mapping file.'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_SET_A_VALID_REMAKE_MAPPING_FILE_REMAKE_IS_UE_4_18_BUT_ITS_COOK = 'Set a valid Remake mapping file. Remake is UE 4.18, but its cooked packages use unversioned properties and still require mappings.'

# Used by: games/conventional_mesh.py
MESSAGE_SET_THE_AES_KEY_IN_THE_ADD_ON_PREFERENCES = 'Set the {game_name} AES key in the add-on preferences.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_SHARED_SKIN_WEIGHTS_BELONG_TO_A_DIFFERENT_MESH_OR_VERTEX_LAYOU = 'Shared skin weights belong to a different mesh or vertex layout.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_SHARED_SKIN_WEIGHT_VERTEX_GROUP_INDICES_HAVE_CHANGED = 'Shared skin-weight vertex-group indices have changed.'

# Used by: ui/preferences.py
MESSAGE_SHOW_OR_HIDE_THE_AES_KEY_IN_THIS_EDITOR = 'Show or hide the AES key in this editor'

# Used by: formats/kdi/drivers.py
MESSAGE_SINGULAR_PARENT_MATRIX_IN_KDI_ANCHOR = 'Singular parent matrix in KDI anchor'

# Used by: games/conventional_mesh.py
MESSAGE_SKELETALMESH_IMPORT_FAILED = '{game_name} SkeletalMesh import failed: {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_SKIPPED = '; {skipped_total} skipped'

# Used by: formats/kdi/drivers.py
MESSAGE_SKIPPED_ALREADY_DRIVEN_CHANNEL_S = '; skipped {value} already-driven channel(s)'

# Used by: formats/kdi/drivers.py
MESSAGE_SKIPPED_SOURCELESS_TARGETROTATE_S = '; skipped {value} sourceless TargetRotate(s)'

# Used by: formats/kdi/drivers.py
MESSAGE_SKIPPED_SOURCE_LESS_CONSTRAINT_S = '; skipped {value} source-less constraint(s)'

# Used by: games/conventional_animation.py
MESSAGE_SKIPPED_UNAVAILABLE_BONE_S = '; skipped {skipped} unavailable bone(s)'

# Used by: formats/ue_map/skylights.py
MESSAGE_SKYLIGHT_REFERENCE_DID_NOT_DECODE_AS_A_SIX_FACE_CUBEMAP = 'Skylight reference did not decode as a six-face cubemap'

# Used by: formats/ue_map/skylights.py
MESSAGE_SKYLIGHT_REFERENCE_IS_NOT_A_DECODED_SIX_FACE_CUBEMAP = 'Skylight reference is not a decoded six-face cubemap'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_SOCKET_METADATA_UNAVAILABLE = 'Socket metadata unavailable ({name}): {exc}'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_SOME_ASSET_REGISTRIES_WERE_UNREADABLE_SEE_CONSOLE_FOR_DETAILS = 'Some asset registries were unreadable. See console for details.'

# Used by: formats/unreal_package/importer.py
MESSAGE_SOURCE_CONFIGURATION_MUST_NOT_OVERRIDE_SHARED_MESH_OPTIONS = 'Source configuration must not override shared mesh options'

# Used by: formats/kdi/drivers.py
MESSAGE_SOURCE_MODE_DOES_NOT_PRODUCE_A_QUATERNION = 'Source mode {mode} does not produce a quaternion'

# Used by: formats/kdi/drivers.py
MESSAGE_SOURCE_NODE_HAS_NODE_BASE_SPACE_WITHOUT_A_BASE_BONE = 'Source node {value} has NODE base space without a base bone'

# Used by: formats/kdi/drivers.py
MESSAGE_SOURCE_NODE_NAMES_NO_SOURCE_BONE = 'Source node {value} names no source bone'

# Used by: formats/ue_map/splines.py
MESSAGE_SPLINE_COORDINATES_AND_KEYS_MUST_BE_FINITE = 'Spline coordinates and keys must be finite'

# Used by: formats/ue_map/splines.py
MESSAGE_SPLINE_INPUT_KEYS_MUST_BE_STRICTLY_INCREASING = 'Spline input keys must be strictly increasing'

# Used by: formats/ue_map/splines.py
MESSAGE_SPLINE_LOOP_KEY_MUST_FOLLOW_THE_FINAL_INPUT_KEY = 'Spline loop key must follow the final input key'

# Used by: games/rebirth/importers/packages.py
MESSAGE_STAGE_FAILURE_S = '; {count} stage failure(s)'

# Used by: games/conventional_mesh.py
MESSAGE_STATICMESH_IMPORT_FAILED = '{game_name} StaticMesh import failed: {exc}'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_SUBSEQUENCE_INSTANCE_LIMIT_REACHED = 'Subsequence instance limit ({max_instances}) reached.'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_SUBSEQUENCE_LOOP_INSTANCE_LIMIT_REACHED = 'Subsequence loop/instance limit ({max_instances}) reached: {path}'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_SUBSEQUENCE_TRIMS_AWAY_ITS_PLAYBACK_RANGE = 'Subsequence trims away its playback range.'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_SUBSEQUENCE_UNAVAILABLE = 'Subsequence unavailable ({path}): {exc}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_SUPPORTS_UPDATED_FLATTENED_MESHES_AND_EARLIER_CONVENTIONAL_LAY = 'Supports updated flattened meshes and earlier conventional layouts.'

# Used by: core/bridge.py
MESSAGE_TALISMAN_GAME_ASSET_BRIDGE_IS_MISSING_REINSTALL_THE_COMPLETE_A = 'Talisman Game Asset Bridge is missing. Reinstall the complete add-on package.'

# Used by: games/rebirth/importers/niagara.py, ui/preferences.py
MESSAGE_TALISMAN_PREFERENCES_ARE_UNAVAILABLE = 'Talisman preferences are unavailable.'

# Used by: formats/kdi/drivers.py
MESSAGE_TARGETBENDSTROLL_UNEXPECTEDLY_HAS_A_QUATERNION_SOURCE = 'TargetBendSTRoll {value} unexpectedly has a quaternion source'

# Used by: formats/kdi/drivers.py
MESSAGE_TARGETROTATE_HAS_NO_QUATERNION_SOURCE = 'TargetRotate {value} has no quaternion source'

# Used by: formats/kdi/drivers.py
MESSAGE_TARGETSCALE_USES_UNSUPPORTED_INPUTASLOGARITHM = 'TargetScale {value} uses unsupported InputAsLogarithm'

# Used by: formats/ue_map/landscapes.py
MESSAGE_TERRAIN_DIRECTORY_IS_OUTSIDE_THIS_REQUEST_S_OUTPUT_FOLDER = "Terrain directory is outside this request's output folder."

# Used by: formats/ue_map/landscapes.py
MESSAGE_TERRAIN_HOLE_MASK_AND_TRIANGLE_COUNT_DISAGREE = 'Terrain hole mask and triangle count disagree.'

# Used by: formats/ue_map/landscapes.py
MESSAGE_TERRAIN_NEEDS_AT_LEAST_VERTICES_INCREASE_THE_TERRAIN_VERTEX_BU = 'Terrain needs at least {count:,} vertices; increase the terrain vertex budget or set it to zero.'

# Used by: formats/ue_map/map_import.py
MESSAGE_TERRAIN_NEEDS_A_MOUNTED_PACKAGE_SESSION_LOOSE_JSON_ALONE_HAS_N = 'Terrain needs a mounted package session; loose JSON alone has no height pixels.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_TEXT = '{path}: {exc}'

# Used by: ui/texture_browser.py
MESSAGE_TEXTURES = '{count:,} textures'

# Used by: ui/texture_browser.py
MESSAGE_TEXTURES_INDEXING = '{count:,} textures · indexing {value:,} / {value_2:,}…'

# Used by: ui/texture_browser.py
MESSAGE_TEXTURE_EXTRACTION_FAILED = 'Texture extraction failed'

# Used by: formats/mec/texture_hashes.py
MESSAGE_TEXTURE_HASH_GENERATION_IS_ALREADY_RUNNING = 'Texture hash generation is already running.'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_TEXT_7D35CBF2 = '{name}: {warning}'

# Used by: formats/unreal_mesh/materials.py
MESSAGE_TEXT_9C3EAB51 = '{path}: {reason}'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_TEXT_BB983DB7 = '{virtual_path}: {exc}'

# Used by: games/rebirth/importers/packages.py, games/remake/importers/cutscenes.py
MESSAGE_TEXT_D4191940 = ').'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_TEXT_D9621874 = '{asset_path}: {exc}'

# Used by: formats/unreal_mesh/sequence_data.py
MESSAGE_TEXT_DE988FB3 = '{path}: {warning}'

# Used by: formats/kdi/audit.py
MESSAGE_TEXT_REPORT_CREATED_BUT_JSON_FILE_COULD_NOT_BE_WRITTEN = 'Text report created, but JSON file could not be written: {exc}'

# Used by: formats/unreal_mesh/importer.py, games/conventional_mesh.py, games/rebirth/importers/animations.py, ui/texture_browser.py
MESSAGE_THE_ADD_ON_PREFERENCES_ARE_UNAVAILABLE = 'The add-on preferences are unavailable.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_THE_AES_KEY_MUST_CONTAIN_64_HEXADECIMAL_DIGITS_OPTIONALLY_PREF = 'The AES key must contain 64 hexadecimal digits (optionally prefixed with 0x).'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_THE_ANIMATION_SKELETON_IS_NOT_IN_PARENT_FIRST_ORDER = 'The animation Skeleton is not in parent-first order.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_ASSOCIATED_KDI_COULD_NOT_BE_IMPORTED = '; the associated KDI could not be imported'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_ASSOCIATED_KDI_COULD_NOT_BE_IMPORTED_DC4D01E8 = '; the associated KDI could not be imported: {exc}'

# Used by: formats/unreal_package/resolvers.py
MESSAGE_THE_ASSOCIATED_SKELETON_HAS_NO_USABLE_LINKED_OR_INLINE_BONES = 'The associated Skeleton has no usable linked or inline bones.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_BRIDGE_RETURNED_NO_BONES_FOR_THIS_ASSET = 'The bridge returned no bones for this asset.'

# Used by: formats/niagara/package_data.py
MESSAGE_THE_BRIDGE_RETURNED_NO_NIAGARA_PACKAGE_EXPORTS = 'The bridge returned no Niagara package exports.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_THE_BROWSER_SELECTION_NO_LONGER_MATCHES_THE_SELECTED_GAME_AND = 'The browser selection no longer matches the selected game and Skeleton. Refresh the list.'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_THE_BUNDLED_BRIDGE_DOES_NOT_SUPPORT_NIAGARA_INDEXING_REINSTALL = 'The bundled bridge does not support Niagara indexing. Reinstall the matching add-on and bridge.'

# Used by: formats/unreal_mesh/session.py
MESSAGE_THE_BUNDLED_BRIDGE_DOES_NOT_SUPPORT_THE_REQUESTED_NANITE_MODE = 'The bundled bridge does not support the requested Nanite mode. Rebuild or reinstall the matching add-on and bridge.'

# Used by: formats/unreal_mesh/session.py
MESSAGE_THE_BUNDLED_BRIDGE_NEEDS_TO_BE_REBUILT_FOR_GENERIC_IMPORTS = 'The bundled bridge needs to be rebuilt for generic imports.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_THE_CLIP_HAS_AN_INVALID_SAMPLE_RATE = 'The clip has an invalid sample rate.'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_THE_CONFIGURED_DOES_NOT_EXIST = 'The configured {label} does not exist.'

# Used by: ui/texture_browser.py
MESSAGE_THE_CONFIGURED_DOES_NOT_EXIST_CHECK_THE_ADD_ON_PREFERENCES = 'The configured {value} does not exist. Check the add-on preferences.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_CONFIGURED_OODLE_DLL_DOES_NOT_EXIST = 'The configured Oodle DLL does not exist.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_CONFIGURED_REBIRTH_USMAP_FILE_DOES_NOT_EXIST = 'The configured Rebirth .usmap file does not exist.'

# Used by: games/conventional_mesh.py, games/crisis_core/importers/static_mesh.py, games/remake/importers/static_mesh.py
MESSAGE_THE_CONFIGURED_SHARED_OODLE_DLL_DOES_NOT_EXIST = 'The configured shared Oodle DLL does not exist.'

# Used by: games/kingdom_hearts/importers/matinee.py
MESSAGE_THE_CUTSCENE_MAP_CONTAINS_NO_MATINEE_ACTOR_TIMELINE_GROUPS = 'The cutscene map contains no Matinee actor timeline groups.'

# Used by: ui/texture_browser.py
MESSAGE_THE_GAME_CONFIGURATION_CHANGED_REFRESH_THE_TEXTURE_BROWSER_BEF = 'The game configuration changed. Refresh the texture browser before importing.'

# Used by: ui/texture_browser.py
MESSAGE_THE_GAME_PROFILE_WAS_REMOVED_CHOOSE_ANOTHER_GAME = 'The game profile was removed. Choose another game.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_KDI_DRIVER_GENERATOR_COULD_NOT_COMPLETE = 'The KDI driver generator could not complete.'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_THE_KINEDRIVER_DRIVER_GENERATOR_COULD_NOT_COMPLETE = 'The KineDriver driver generator could not complete.'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_THE_MESH_CONTAINS_NO_READABLE_REFERENCE_SKELETON = 'The mesh contains no readable reference skeleton.'

# Used by: formats/unreal_package/skeleton_data.py
MESSAGE_THE_MESH_REFERENCED_BONE_NAMES_DID_NOT_OCCUR_IN_THIS_SKELETON = 'The mesh-referenced bone names did not occur in this Skeleton.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_THE_MODEL_S_IMPORT_SCALE_MUST_BE_POSITIVE = "The model's import scale must be positive."

# Used by: formats/kdi/drivers.py
MESSAGE_THE_NEEDS_A_CHARACTER_DRIVER_EXPRESSION_BLENDER_S_LIMIT_IS = "The {description} needs a {count}-character driver expression; Blender's limit is {EXPRESSION_LIMIT}"

# Used by: formats/unreal_package/session.py
MESSAGE_THE_PACKAGE_BRIDGE_IS_NOT_RUNNING = 'The package bridge is not running.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_AN_INVALID_UV_STREAM = 'The package bridge returned an invalid UV stream.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_AN_OUT_OF_RANGE_MESH_INDEX = 'The package bridge returned an out-of-range mesh index.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_A_MISMATCHED_COLOR_STREAM = 'The package bridge returned a mismatched color stream.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_A_MISMATCHED_NORMAL_STREAM = 'The package bridge returned a mismatched normal stream.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_A_MISMATCHED_SKIN_WEIGHT_STREAM = 'The package bridge returned a mismatched skin-weight stream.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_A_MISMATCHED_TANGENT_STREAM = 'The package bridge returned a mismatched tangent stream.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_A_MISMATCHED_UV_STREAM = 'The package bridge returned a mismatched UV stream.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_INCOMPLETE_STATIC_MESH_GEOMETRY = 'The package bridge returned incomplete static-mesh geometry.'

# Used by: formats/unreal_package/session.py
MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_NO_RESPONSE_WHILE_INDEXING_MESHES = 'The package bridge returned no response while indexing meshes.'

# Used by: formats/unreal_package/session.py
MESSAGE_THE_PACKAGE_BRIDGE_STOPPED_UNEXPECTEDLY = 'The package bridge stopped unexpectedly.'

# Used by: formats/unreal_mesh/profile_test.py
MESSAGE_THE_PROFILE_TEST_COULD_NOT_COMPLETE_CHECK_THAT_THE_BUNDLED_BRI = 'The profile test could not complete. Check that the bundled bridge is up to date and the packages are readable.'

# Used by: games/remake/importers/static_mesh.py
MESSAGE_THE_REMAKE_KDI_DRIVER_GENERATOR_COULD_NOT_COMPLETE = 'The Remake KDI driver generator could not complete.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_SELECTED_ARMATURE_HAS_NO_BONES_MATCHING = "The selected armature has no bones matching '{name}'."

# Used by: games/crisis_core/importers/animations.py
MESSAGE_THE_SELECTED_ARMATURE_HAS_NO_CRISIS_CORE_SKELETON_SOURCE_IMPOR = 'The selected armature has no Crisis Core Skeleton source. Import its SkeletalMesh with Build Skeleton from Package enabled.'

# Used by: games/rebirth/importers/animations.py
MESSAGE_THE_SELECTED_ARMATURE_HAS_NO_PACKAGE_SKELETON_SOURCE_IMPORT_A = 'The selected armature has no package Skeleton source. Import a package Skeleton first.'

# Used by: games/kingdom_hearts/importers/static_mesh.py
MESSAGE_THE_SELECTED_ARMATURE_HAS_NO_PACKAGE_SKELETON_SOURCE_REIMPORT = 'The selected armature has no package Skeleton source. Reimport the SkeletalMesh with Build Linked Skeleton enabled.'

# Used by: games/remake/importers/animations.py
MESSAGE_THE_SELECTED_ARMATURE_HAS_NO_REMAKE_SKELETON_SOURCE_IMPORT_ITS = 'The selected armature has no Remake Skeleton source. Import its package Skeleton first.'

# Used by: formats/unreal_package/mesh_import.py
MESSAGE_THE_SELECTED_BINDING_OBJECT_IS_NOT_AN_ARMATURE = 'The selected binding object is not an armature.'

# Used by: formats/niagara/package_data.py
MESSAGE_THE_SELECTED_PACKAGE_CONTAINS_NO_NIAGARASYSTEM_EXPORT = 'The selected package contains no NiagaraSystem export.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_SELECTED_POINT_DOES_NOT_INTERSECT_A_USABLE_STREAMING_VOLUM = "The selected point does not intersect a usable streaming volume in this continent's map roots."

# Used by: ui/preferences.py
MESSAGE_THE_SELECTED_PROFILE_IS_NO_LONGER_AVAILABLE = 'The selected profile is no longer available.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_SELECTED_STREAMING_LEVELS_CONTAINED_NO_MASSIVE_ENVIRONMENT = 'The selected streaming levels contained no Massive Environment terrain.'

# Used by: games/conventional_map.py
MESSAGE_THE_SELECTED_UMAPS_HAVE_NO_SUPPORTED_MESH_OR_LIGHT_COMPONENTS = 'The selected UMAPs have no supported mesh or light components.'

# Used by: formats/unreal_package/skeleton_data.py
MESSAGE_THE_SKELETALMESH_HAS_NO_REFERENCESKELETON_BONES = 'The SkeletalMesh has no ReferenceSkeleton bones.'

# Used by: games/rebirth/importers/packages.py
MESSAGE_THE_SKELETALMESH_REFERENCESKELETON_BONE_LIST_IS_INVALID = 'The SkeletalMesh ReferenceSkeleton bone list is invalid.'

# Used by: formats/unreal_package/texture_browser.py
MESSAGE_THE_TEXTURE_BRIDGE_IS_BUSY = 'The texture bridge is busy.'

# Used by: formats/unreal_package/texture_browser.py
MESSAGE_THE_TEXTURE_BRIDGE_STOPPED_CHECK_THE_GAME_FOLDER_PROFILE_MAPPI = 'The texture bridge stopped. Check the game folder, profile, mappings, AES key, and compression library, then refresh.'

# Used by: ui/texture_browser.py
MESSAGE_THE_TEXTURE_BRIDGE_STOPPED_DURING_IMPORT_REFRESH_THE_BROWSER_T = 'The texture bridge stopped during import. Refresh the browser to retry.'

# Used by: ui/texture_browser.py
MESSAGE_THE_TEXTURE_BROWSER_REQUEST_FAILED = 'The texture browser request failed.'

# Used by: formats/unreal_package/texture_browser.py
MESSAGE_THE_TEXTURE_REQUEST_TIMED_OUT_REFRESH_TO_RESTART_THE_BROWSER = 'The texture request timed out. Refresh to restart the browser.'

# Used by: ui/lut_node.py
MESSAGE_THE_VOLUME_CONTAINS_NON_FINITE_RGB_VALUES = 'The volume contains non-finite RGB values.'

# Used by: ui/lut_node.py
MESSAGE_THE_VOLUME_PAYLOAD_HAS_AN_UNEXPECTED_SIZE = 'The volume payload has an unexpected size.'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_THIS_ANIMATION_IS_NOT_LINKED_TO_THE_ARMATURE_S_SOURCE_SKELETON = "This animation is not linked to the armature's source Skeleton."

# Used by: ui/texture_browser.py
MESSAGE_THIS_CUSTOM_GAME_PROFILE_NO_LONGER_EXISTS = 'This custom game profile no longer exists.'

# Used by: ui/texture_browser.py
MESSAGE_THIS_GAME_PROFILE_NO_LONGER_EXISTS = 'This game profile no longer exists.'

# Used by: formats/kdi/nodetree.py
MESSAGE_THIS_KDI_LAYER_HAS_NO_EMBEDDED_GRAPH_RE_IMPORT_IT_TO_ENABLE_GR = 'This KDI layer has no embedded graph. Re-import it to enable graph focus.'

# Used by: core/blender/mouth_rig.py
MESSAGE_THIS_MOUTH_RIG_WAS_GENERATED_BY_A_DIFFERENT_VERSION_OF_THE_ADD = 'This mouth rig was generated by a different version of the add-on.'

# Used by: ui/preferences.py
MESSAGE_THIS_PROFILE_HAS_NO_AVAILABLE_SHIPPED_TEMPLATE = 'This profile has no available shipped template.'

# Used by: formats/unreal_mesh/session.py
MESSAGE_THIS_TEXTURE_HAS_NO_STORED_IMAGE_PIXELS = 'This texture has no stored image pixels.'

# Used by: ui/texture_browser.py
MESSAGE_THIS_TEXTURE_HAS_NO_STORED_PIXELS = 'This texture has no stored pixels.'

# Used by: formats/kdi/nodetree.py
MESSAGE_TRUNCATED_AT_THE_NODE_LIMIT = '; truncated at the {max_nodes} node limit'

# Used by: formats/ue_map/cutscene_import.py
MESSAGE_UE_IMPORT_NO_CAMERA_CHARACTER_LIGHT_JSON_FOUND_AT = '[UE Import] No _Camera / _Character / _Light JSON found at:\n  {file_prefix}'

# Used by: formats/ue_map/package_importer.py, games/conventional_map.py
MESSAGE_UMAP_IMPORT_FAILED = '{game_label} UMAP import failed: {exc}'

# Used by: formats/ue_map/package_importer.py
MESSAGE_UMAP_INDEX_FAILED = '{game_label} UMAP index failed: {exc}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_UNAVAILABLE_TEXTURES_UNREADABLE_MATERIALS_EMPTY_LABELLED_NODES = 'Unavailable textures: {value}; unreadable materials: {value_2}. Empty labelled nodes are retained; see console for asset paths.'

# Used by: formats/ue_map/assemblies.py
MESSAGE_UNBALANCED_T3D_ACTOR_BLOCK = 'Unbalanced T3D actor block'

# Used by: formats/ue_map/assemblies.py
MESSAGE_UNBALANCED_T3D_OBJECT_BLOCK = 'Unbalanced T3D object block'

# Used by: formats/unreal_mesh/profile_test.py
MESSAGE_UNEXPECTED_PROFILE_TEST_RESPONSE = 'Unexpected profile test response'

# Used by: formats/unreal_package/importer.py
MESSAGE_UNKNOWN_MESH_KIND = 'Unknown mesh kind: {mesh_kind!r}'

# Used by: formats/unreal_mesh/session.py
MESSAGE_UNKNOWN_NANITE_GEOMETRY_MODE = 'Unknown Nanite geometry mode.'

# Used by: formats/unreal_package/session.py
MESSAGE_UNKNOWN_PACKAGE_BRIDGE_ERROR = 'Unknown package bridge error'

# Used by: formats/mec/importer.py
MESSAGE_UNKNOWN_TEXTURE_HASH_ES_SEE_CONSOLE_FOR_DETAILS = '{unresolved_count} unknown texture hash(es) - see console for details'

# Used by: ui/texture_browser.py
MESSAGE_UNREADABLE_PACKAGES = ' · {skipped:,} unreadable packages'

# Used by: formats/unreal_mesh/animations.py
MESSAGE_UNREAL_ANIMATION_IMPORT_FAILED = 'Unreal animation import failed: {exc}'

# Used by: formats/unreal_mesh/sequences.py
MESSAGE_UNREAL_CUTSCENE_IMPORT_FAILED = 'Unreal cutscene import failed: {exc}'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_UNREAL_IMPORT_FAILED = 'Unreal import failed: {exc}'

# Used by: formats/unreal_mesh/importer.py
MESSAGE_UNREAL_PACKAGE_INDEXING_FAILED = 'Unreal package indexing failed: {exc}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_UNRESOLVED_ATTACHMENT_TARGET = 'Unresolved attachment target: {value}'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_UNRESOLVED_BINDING = 'Unresolved binding: {path} / {name} ({binding_id})'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_UNRESOLVED_CAMERA_CUT = 'Unresolved camera cut: {path} / {value}'

# Used by: games/rebirth/importers/packages.py
MESSAGE_UNRESOLVED_TEXTURE_PATH_S = '; {unresolved_total} unresolved texture path(s)'

# Used by: formats/unreal_package/binary_geometry.py
MESSAGE_UNSUPPORTED_BINARY_GEOMETRY_FORMAT = 'Unsupported binary geometry format.'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_EFFECTOREXPR_INSTRUCTION = 'Unsupported EffectorExpr instruction {value!r}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_EFFECTOREXPR_OPERATOR = 'Unsupported EffectorExpr operator {operator!r}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_EFFECTOR_FEEDING_A_DRIVER = 'Unsupported effector {operator_type} feeding a driver'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_KDI_COORDINATE_PROFILE = 'Unsupported KDI coordinate profile: {profile!r}'

# Used by: formats/ue_map/landscapes.py
MESSAGE_UNSUPPORTED_LANDSCAPE_SUBSECTION_TOPOLOGY = 'Unsupported Landscape subsection topology.'

# Used by: formats/niagara/resources.py
MESSAGE_UNSUPPORTED_MESH_REFERENCE = 'Unsupported mesh reference: {mesh_path}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_ROTATION_TARGET = 'Unsupported rotation target: {rotation_type}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_SCALAR_EFFECTOR = 'Unsupported scalar effector {value}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_SCALAR_EFFECTOR_C93541EA = 'Unsupported scalar effector: {effector_type}'

# Used by: formats/unreal_package/resolvers.py
MESSAGE_UNSUPPORTED_SKELETALMESH_GAME_PATH = 'Unsupported SkeletalMesh game path: {asset_path!r}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_SOURCEROTATE_PARAMETER = 'Unsupported SourceRotate parameter: {parameter}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_SOURCETRANSLATE_PARAMETER = 'Unsupported SourceTranslate parameter: {parameter}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_SOURCE_MODE = 'Unsupported source mode: {mode}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_SOURCE_MODE_099BAC75 = 'Unsupported source mode {mode}'

# Used by: formats/unreal_package/resolvers.py
MESSAGE_UNSUPPORTED_STATICMESH_GAME_PATH = 'Unsupported StaticMesh game path: {asset_path!r}'

# Used by: formats/kdi/drivers.py
MESSAGE_UNSUPPORTED_TARGET_TYPE = 'Unsupported target type: {value}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_UNSUPPORTED_TRACK_IN = 'Unsupported track: {value} / {value_2} in {path}'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_UNSUPPORTED_TRANSFORM_BLEND = 'Unsupported transform blend {blend}: {value}'

# Used by: formats/unreal_package/paths.py
MESSAGE_UNSUPPORTED_UNREAL_TEXTURE_PATH = 'Unsupported Unreal texture path: {game_path}'

# Used by: formats/unreal_mesh/sequence_bindings.py
MESSAGE_UNSUPPORTED_VISUAL_AUDIO_COMPONENT_KEPT_AS_A_TRANSFORM_PLACEHO = 'Unsupported visual/audio component kept as a transform placeholder: {kind} / {actor_name}.{name}'

# Used by: formats/ue_map/assemblies.py
MESSAGE_UNTERMINATED_T3D_BLOCK = 'Unterminated T3D block'

# Used by: ui/ik_rig.py
MESSAGE_UPDATED_STRAIGHT_LIMB_S_WITH_PERSISTENT_IK_BEND_HINTS = 'Updated {count} straight limb(s) with persistent IK bend hints'

# Used by: games/rebirth/importers/niagara.py
MESSAGE_USE_A_MOUNTED_REBIRTH_UASSET_PATH_OR_A_GAME_OBJECT_PATH = 'Use a mounted Rebirth .uasset path or a /Game object path.'

# Used by: formats/unreal_mesh/sequence_import.py
MESSAGE_WEIGHTED_TANGENTS_APPROXIMATED_BY_UNWEIGHTED_CUBIC_SAMPLES = 'Weighted tangents approximated by unweighted cubic samples: {label}'

