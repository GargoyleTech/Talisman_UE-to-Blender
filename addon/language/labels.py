"""Editable English text for the add-on interface."""

# Keep constant names and placeholders unchanged when translating.
LABEL_COMPATIBLE_UNREAL_ANIMATION_ASSETS = 'compatible Unreal sequences, montages and composites'
LABEL_MONTAGE_SLOT = 'Montage Slot'
LABEL_ANIMATION_ASSEMBLY_LIMITS = 'Montages use editable linear NLA layout; no gameplay slot blending, morph curves, notifies or Blueprint logic.'
LABEL_PRUNE_MATERIAL_TEXTURES = 'Prune inactive material textures (experimental)'
LABEL_DEFER_STREAMING_MAPS = 'Create loading cells (load maps on demand)'
LABEL_LOAD_STREAMING_MAPS = 'Load Selected Map Regions'
LABEL_RELOAD_STREAMING_MAPS = 'Reload already loaded maps'
LABEL_IMPORT_HEIGHT_FOG = 'Height Fog'

# Index source descriptions displayed in asset browsers.
LABEL_INDEX_SOURCE_MEMORY = 'memory'
LABEL_INDEX_SOURCE_MOUNTED_PACKAGES = 'mounted packages'
LABEL_INDEX_SOURCE_DISK_CACHE = 'disk cache'
LABEL_MESH_KIND_STATIC = 'Static'
LABEL_MESH_KIND_SKELETAL = 'Skeletal'

# Light units and the status of an imported source texture.
LABEL_LIGHT_UNIT_UNITLESS = 'Unitless'
LABEL_LIGHT_UNIT_CANDELAS = 'Candelas'
LABEL_LIGHT_UNIT_LUMENS = 'Lumens'
LABEL_LIGHT_UNIT_NITS = 'Nits'
LABEL_LIGHT_TEXTURE_LOADED = 'Loaded'
LABEL_LIGHT_TEXTURE_UNAVAILABLE = 'Texture unavailable; neutral emission'

# Used by: ui/preferences.py
LABEL_ADD_A_PROFILE_TO_BEGIN = 'Add a profile to begin.'

# Used by: ui/preferences.py
LABEL_ADD_CUE4PARSE_PROFILE = 'Add CUE4Parse Profile'

# Used by: ui/preferences.py
LABEL_ADD_PBR_SLOT_MATCH = 'Add PBR Slot Match'

# Used by: ui/lut_node.py
LABEL_ADD_REBIRTH_COMPOSITOR_GROUP = 'Add Rebirth Compositor Group'

# Used by: ui/operators.py
LABEL_ADD_SQUARE_ENIX_RMI_SURFACE_MATERIAL = 'Add Square Enix RMI Surface Material'

# Used by: formats/kdi/drivers.py
LABEL_ADD_TO_THE_EXISTING_KDI_LAYER = 'Add to the existing KDI layer'

# Used by: ui/preferences.py
LABEL_AES_KEY = 'AES Key'

# Used by: ui/preferences.py
LABEL_ALBEDO = 'Albedo'

# Used by: formats/mec/importer.py, formats/ue_map/package_importer.py
LABEL_ALL_LODS = 'All LoDs'

# Used by: ui/preferences.py
LABEL_ALPHA = 'Alpha'

# Used by: ui/mesh_importer.py
LABEL_ALSO_IMPORT_KDI = 'Also import KDI'

# Used by: games/rebirth/importers/packages.py
LABEL_ALSO_IMPORT_SECONDARY_KDI_PASSES = 'Also import secondary KDI passes'

# Used by: formats/ue_map/package_importer.py
LABEL_ALWAYS_CAST_SHADOWS = 'Always cast shadows'

# Used by: games/rebirth/importers/packages.py, games/remake/importers/cutscenes.py
LABEL_ALWAYS_CAST_SHADOWS_BC1060D9 = 'Always Cast Shadows'

# Used by: ui/preferences.py
LABEL_ALWAYS_IMPORT_ALL_MATERIAL_SWITCHES = 'Always Import All Material Switches'

# Used by: ui/menus.py
LABEL_ANIMATION = 'Animation'

# Used by: formats/unreal_mesh/animations.py
LABEL_ANIMATION_PACKAGE = 'Animation Package'

# Used by: games/conventional_animation.py
LABEL_ANIMATION_PATH = 'Animation Path'

# Used by: games/conventional_mesh.py
LABEL_ANIMSEQUENCE_ASSETS = '{game_name} AnimSequence assets'

# Used by: games/remake/importers/cutscenes.py
LABEL_APPLY_CHARACTER_SEQUENCING = 'Apply Character Sequencing'

# Used by: ui/light_attenuation.py
LABEL_APPLY_UE_CONTROLS = 'Apply UE Controls'

# Used by: games/rebirth/importers/packages.py
LABEL_ARMATURE_NAME = 'Armature Name'

# Used by: games/rebirth/importers/niagara.py
LABEL_ASSET_FOLDER = 'Asset Folder'

# Used by: formats/unreal_package/importer.py, games/rebirth/importers/niagara.py
LABEL_ASSET_PATH = 'Asset Path'

# Used by: formats/unreal_mesh/importer.py
LABEL_ASSET_TYPE = 'Asset Type'

# Used by: games/rebirth/importers/packages.py, ui/mesh_importer.py
LABEL_ATTACHMENT_SOCKETS = 'Attachment Sockets'

# Used by: ui/light_attenuation.py
LABEL_ATTENUATION_RADIUS = 'Attenuation Radius'

# Used by: formats/ue_map/package_importer.py
LABEL_ATTENUATION_RADIUS_MULTIPLIER = 'Attenuation Radius Multiplier'

# Used by: ui/nanite.py
LABEL_AUTO = 'Auto'

# Used by: games/package_browser.py
LABEL_AVAILABLE_SELECTED = '{count:,} {value} available — {count_2:,} selected'

# Used by: formats/unreal_package/options.py
LABEL_BAKED = 'Baked'

# Used by: ui/light_attenuation.py
LABEL_BAKED_NATIVE_LIGHT_PROPERTIES_ARE_EDITABLE = 'Baked: native light properties are editable.'

# Used by: formats/ue_map/package_importer.py
LABEL_BAKE_LIGHT_PARAMETERS = 'Bake light parameters'

# Used by: ui/light_attenuation.py
LABEL_BARN_DOOR_ANGLE = 'Barn Door Angle'

# Used by: ui/light_attenuation.py
LABEL_BARN_DOOR_LENGTH = 'Barn Door Length'

# Used by: ui/light_attenuation.py
LABEL_BARN_MASK_HEIGHT = 'Barn Mask Height'

# Used by: ui/light_attenuation.py
LABEL_BARN_MASK_WIDTH = 'Barn Mask Width'

# Used by: formats/unreal_mesh/sequences.py
LABEL_BINDING_OVERRIDES = 'Binding Overrides'

# Used by: formats/unreal_package/importer.py
LABEL_BIND_ACTIVE_ARMATURE = 'Bind Active Armature'

# Used by: ui/preferences.py
LABEL_BLUE = 'Blue'

# Used by: formats/unreal_mesh/sequences.py
LABEL_BLUEPRINT_LOGIC_WWISE_AND_UNSUPPORTED_EFFECTS_BECOME_REPORT_EN = 'Blueprint logic, Wwise and unsupported effects become report entries/markers.'

# Used by: formats/unreal_package/options.py
LABEL_BONES = 'Bones'

# Used by: formats/unreal_mesh/animations.py
LABEL_BONE_ANIMATION_ONLY_NO_MONTAGES_MORPH_CURVES_NOTIFIES_OR_BLUEP = 'Bone animation only; no montages, morph curves, notifies or Blueprint logic.'

# Used by: ui/lut_node.py
LABEL_BROWSE_LUTS = 'Browse LUTs'

# Used by: ui/texture_node.py
LABEL_BROWSE_TEXTURES = 'Browse Textures'

# Used by: formats/unreal_package/importer.py
LABEL_BUILD_SKELETON_FROM_PACKAGE = 'Build Skeleton from Package'

# Used by: formats/ue_map/package_importer.py
LABEL_CAMERAS = 'Cameras'

# Used by: games/kingdom_hearts/importers/matinee.py
LABEL_CAMERA_CUTSCENE_MAPS_INDEXED = '{count:,} {game_label} camera cutscene maps indexed ({value})'

# Used by: games/rebirth/importers/packages.py
LABEL_CAMERA_SEQUENCE_PACKAGES_INDEXED = '{count:,} Camera sequence packages indexed'

# Used by: ui/preferences.py
LABEL_CANCEL_HASH_GENERATION = 'Cancel Hash Generation'

# Used by: ui/preferences.py
LABEL_CANCEL_PROFILE_TEST = 'Cancel Profile Test'

# Used by: ui/preferences.py
LABEL_CASE_INSENSITIVE_APPLIED_ON_IMPORT_TO_VIEWPORT_AND_RENDER = 'Case-insensitive. Applied on import to viewport and render.'

# Used by: games/package_browser.py
LABEL_CHANGE_PACKAGE_ASSET_SELECTION = 'Change Package Asset Selection'

# Used by: ui/texture_browser.py
LABEL_CHANGE_TEXTURE_BROWSER_PAGE = 'Change Texture Browser Page'

# Used by: ui/texture_browser.py
LABEL_CHANGE_TEXTURE_SELECTION = 'Change Texture Selection'

# Used by: ui/preferences.py
LABEL_CHANNEL = 'Channel'

# Used by: games/remake/importers/cutscenes.py
LABEL_CHARACTER_ACTIONS_MUST_BE_IMPORTED_FIRST_AND_RETAIN_THEIR_PACK = 'Character actions must be imported first and retain their package source paths.'

# Used by: ui/texture_browser.py
LABEL_CHECKED = '{count:,} checked'

# Used by: formats/unreal_mesh/importer.py
LABEL_CHOOSE_A_GAME_PROFILE = 'Choose a game profile'

# Used by: ui/texture_browser.py
LABEL_CLEAR = 'Clear'

# Used by: games/package_browser.py
LABEL_CLEAR_ALL = 'Clear All'

# Used by: ui/texture_node.py
LABEL_CLIP = 'Clip'

# Used by: ui/texture_node.py
LABEL_CLOSEST = 'Closest'

# Used by: formats/kdi/nodetree.py
LABEL_COEF = 'Coef'

# Used by: formats/ue_map/package_importer.py
LABEL_COLLISION = 'Collision'

# Used by: ui/texture_node.py
LABEL_COLOR_SPACE = 'Color Space'

# Used by: games/rebirth/importers/animations.py
LABEL_COMPATIBLE_ANIMSEQUENCE_ASSETS = 'compatible AnimSequence assets'

# Used by: games/crisis_core/importers/animations.py
LABEL_COMPATIBLE_CRISIS_CORE_ANIMSEQUENCE_ASSETS = 'compatible Crisis Core AnimSequence assets'

# Used by: games/remake/importers/animations.py
LABEL_COMPATIBLE_REMAKE_ANIMSEQUENCE_ASSETS = 'compatible Remake AnimSequence assets'

# Used by: formats/unreal_mesh/animations.py
LABEL_COMPATIBLE_UNREAL_ANIMSEQUENCE_ASSETS = 'compatible Unreal AnimSequence assets'

# Used by: formats/ue_map/package_importer.py, ui/map_importer.py
LABEL_COMPONENT_TYPES = 'Component types'

# Used by: games/rebirth/importers/packages.py, ui/mesh_importer.py
LABEL_CONNECT_BONES_TO_PARENT = 'Connect bones to parent'

# Used by: games/rebirth/importers/packages.py
LABEL_CONTINENT = 'Continent'

# Used by: games/rebirth/importers/packages.py
LABEL_CONTINENT_LOCAL_BLENDER_LOCATION = 'Continent-local Blender location'

# Used by: games/rebirth/importers/packages.py
LABEL_COORDINATES_ARE_LOCAL_TO_THE_SELECTED_CONTINENT = 'Coordinates are local to the selected continent.'

# Used by: games/rebirth/importers/packages.py, ui/mesh_importer.py
LABEL_CREATE_C_LIMBAL_EYE_CONTROLLER = 'Create C_Limbal eye controller'

# Used by: games/rebirth/importers/packages.py, ui/mesh_importer.py
LABEL_CREATE_LIMB_IK_CONTROLS = 'Create limb IK controls'

# Used by: formats/mec/importer.py
LABEL_CREATE_MAP_ORIGIN = 'Create map origin'

# Used by: games/rebirth/importers/packages.py, ui/mesh_importer.py
LABEL_CREATE_VARIANT_BONE_COLLECTIONS = 'Create variant bone collections'

# Used by: games/crisis_core/importers/animations.py, games/crisis_core/importers/static_mesh.py, ui/menus.py
LABEL_CRISIS_CORE = 'Crisis Core'

# Used by: games/crisis_core/profile.py
LABEL_CRISIS_CORE_FINAL_FANTASY_VII_REUNION = 'CRISIS CORE -FINAL FANTASY VII- REUNION'

# Used by: games/crisis_core/importers/cutscenes.py
LABEL_CRISIS_CORE_LEVELSEQUENCE_ASSETS = 'Crisis Core LevelSequence assets'

# Used by: ui/preferences.py
LABEL_CRISIS_CORE_MAPPING_FILE = 'Crisis Core Mapping File'

# Used by: ui/preferences.py
LABEL_CRISIS_CORE_REUNION_INSTALL_FOLDER = 'Crisis Core Reunion Install Folder'

# Used by: games/crisis_core/importers/cutscenes.py
LABEL_CRISIS_CORE_SEQUENCES_INDEXED = '{count:,} Crisis Core sequences indexed'

# Used by: ui/texture_node.py
LABEL_CUBIC = 'Cubic'

# Used by: ui/preferences.py
LABEL_CUE4PARSE_GAME_VERSION = 'CUE4Parse Game Version'

# Used by: formats/unreal_mesh/importer.py
LABEL_CUE4PARSE_PROFILE = 'CUE4Parse Profile'

# Used by: games/remake/importers/cutscenes.py, ui/menus.py
LABEL_CUTSCENE = 'Cutscene'

# Used by: games/crisis_core/importers/cutscenes.py
LABEL_CUTSCENE_FROM_CRISIS_CORE_PACKAGES = 'Cutscene from Crisis Core Packages'

# Used by: games/kingdom_hearts/importers/matinee.py
LABEL_CUTSCENE_FROM_PACKAGES = 'Cutscene from {game_label} Packages'

# Used by: games/rebirth/importers/packages.py
LABEL_CUTSCENE_FROM_REBIRTH_PACKAGES = 'Cutscene from Rebirth Packages'

# Used by: games/remake/importers/cutscenes.py
LABEL_CUTSCENE_FROM_REMAKE_PACKAGES = 'Cutscene from Remake Packages'

# Used by: ui/menus.py
LABEL_CUTSCENE_LEVELSEQUENCE = 'Cutscene (LevelSequence)'

# Used by: games/kingdom_hearts/importers/matinee.py
LABEL_CUTSCENE_MAP = 'Cutscene Map'

# Used by: games/kingdom_hearts/importers/matinee.py
LABEL_CUTSCENE_MAPS = '{game_label} Cutscene Maps'

# Used by: ui/menus.py
LABEL_CUTSCENE_MATINEE = 'Cutscene (Matinee)'

# Used by: games/rebirth/importers/packages.py
LABEL_CUTSCENE_PATH = 'Cutscene Path'

# Used by: formats/ue_map/package_importer.py
LABEL_DECALS = 'Decals'

# Used by: ui/light_attenuation.py
LABEL_DISTANCES_USE_BLENDER_UNITS = 'Distances use Blender units.'

# Used by: ui/preferences.py
LABEL_EDIT_DEFAULT_HIDE_PATTERNS = 'Edit Default Hide Patterns'

# Used by: formats/unreal_mesh/importer.py
LABEL_EDIT_GAME_PATHS_MAPPINGS_AES_KEYS_AND_THE_SHARED_OODLE_DLL_IN = 'Edit game paths, mappings, AES keys, and the shared Oodle DLL in Add-on Preferences.'

# Used by: ui/preferences.py
LABEL_EDIT_GENERIC_UNREAL_CUE4PARSE_PROFILES = 'Edit Generic Unreal CUE4Parse Profiles'

# Used by: formats/kdi/nodetree.py
LABEL_EFFECTOR = 'Effector'

# Used by: ui/preferences.py
LABEL_EMISSION_COLOR = 'Emission Color'

# Used by: formats/unreal_package/options.py
LABEL_EMPTIES = 'Empties'

# Used by: games/rebirth/importers/packages.py
LABEL_EXPERIMENTAL_NEARBY_MEC_TERRAIN = 'Experimental Nearby MEC Terrain'

# Used by: formats/kdi/drivers.py, games/kingdom_hearts/importers/static_mesh.py, games/rebirth/importers/packages.py
LABEL_EXPERIMENTAL_TARGET_AXIS_MAPPING = 'Experimental target-axis mapping'

# Used by: ui/light_attenuation.py
LABEL_EXPOSURE_MULTIPLIER = 'Exposure Multiplier'

# Used by: ui/texture_node.py
LABEL_EXTEND = 'Extend'

# Used by: formats/mec/importer.py, ui/preferences.py
LABEL_EXTENSION = 'Extension:'

# Used by: ui/texture_node.py
LABEL_EXTENSION_659087D3 = 'Extension'

# Used by: formats/unreal_package/importer.py, games/rebirth/importers/packages.py
LABEL_FACE_FORWARD = 'Face Forward'

# Used by: games/conventional_animation.py
LABEL_FAKE_USER = 'Fake User'

# Used by: ui/nanite.py
LABEL_FALLBACK = 'Fallback'

# Used by: ui/light_attenuation.py
LABEL_FALLOFF_EXPONENT = 'Falloff Exponent'

# Used by: ui/menus.py
LABEL_FF7R = 'FF7R'

# Used by: formats/mec/importer.py
LABEL_FF7R_MASSIVE_ENVIRONMENT_UMAP = 'FF7R Massive Environment UMAP'

# Used by: formats/mec/importer.py
LABEL_FF7R_MASSIVE_ENVIRONMENT_UMAP_UMAP = 'FF7R Massive Environment UMAP (.umap)'

# Used by: formats/mec/importer.py
LABEL_FILE_LIST = 'File List'

# Used by: games/rebirth/profile.py
LABEL_FINAL_FANTASY_VII_REBIRTH = 'FINAL FANTASY VII REBIRTH'

# Used by: games/remake/profile.py
LABEL_FINAL_FANTASY_VII_REMAKE_INTERGRADE = 'FINAL FANTASY VII REMAKE INTERGRADE'

# Used by: core/blender/z_fighting.py
LABEL_FIND_OPPOSITE_FACES = 'Find Opposite Faces'

# Used by: formats/ue_map/package_importer.py
LABEL_FOLIAGE = 'Foliage'

# Used by: formats/unreal_package/importer.py
LABEL_FROM_PACKAGES = '{label} from {game_label} Packages'

# Used by: ui/lut_node.py, ui/texture_browser.py, ui/texture_node.py
LABEL_GAME = 'Game'

# Used by: ui/preferences.py
LABEL_GAME_PACKAGE_FOLDER = 'Game / Package Folder'

# Used by: formats/unreal_mesh/animations.py
LABEL_GAME_PATHS_MAPPINGS_AND_KEYS_ARE_SHARED_WITH_THE_GENERIC_MODEL = 'Game paths, mappings and keys are shared with the generic model importer.'

# Used by: ui/preferences.py
LABEL_GENERATED_TEXTURE_LOOKUP_IS_AVAILABLE = 'Generated texture lookup is available.'

# Used by: formats/ue_map/package_importer.py
LABEL_GENERATE_LIGHT_PROBES = 'Generate light probes'

# Used by: ui/mesh_importer.py
LABEL_GENERATE_MOUTH_CONTROLS = 'Generate Mouth Controls'

# Used by: games/rebirth/importers/packages.py, ui/mouth_rig.py
LABEL_GENERATE_MOUTH_CONTROLS_EXPERIMENTAL = 'Generate Mouth Controls (experimental)'

# Used by: ui/preferences.py
LABEL_GENERATE_TEXTURE_HASH_LOOKUP = 'Generate Texture Hash Lookup'

# Used by: ui/menus.py
LABEL_GENERIC_UE4 = 'Generic UE4'

# Used by: formats/unreal_mesh/session.py
LABEL_GENERIC_UNREAL = 'Generic Unreal'

# Used by: ui/preferences.py
LABEL_GENERIC_UNREAL_CUE4PARSE_PROFILES = 'Generic Unreal CUE4Parse Profiles'

# Used by: formats/unreal_mesh/importer.py
LABEL_GENERIC_UNREAL_IMPORT_LEGACY = 'Generic Unreal Import (Legacy)'

# Used by: ui/preferences.py
LABEL_GREEN = 'Green'

# Used by: formats/kdi/audit.py
LABEL_HAS_BLOCKERS = 'has blockers'

# Used by: formats/ue_map/package_importer.py
LABEL_HELPERS_AND_MARKERS = 'Helpers and markers'

# Used by: ui/preferences.py
LABEL_HIDE_OBJECTS_BY_DEFAULT = 'Hide Objects by Default'

# Used by: games/kingdom_hearts/importers/matinee.py
LABEL_IMPORTS_MATINEE_CAMERA_ACTOR_TRANSFORMS_AND_FIELD_OF_VIEW_CURV = 'Imports Matinee camera/actor transforms and field-of-view curves.'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_AND_PACK_DDS_TEXTURES = 'Import and pack DDS textures'

# Used by: games/conventional_animation.py
LABEL_IMPORT_ANIMATIONS = 'Import {game_name} Animations'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_AREA_LIGHTS = 'Import area lights'

# Used by: games/rebirth/importers/packages.py
LABEL_IMPORT_ASSOCIATED_KDI = 'Import associated KDI'

# Used by: ui/preferences.py
LABEL_IMPORT_AUTOGENCOLLISION_MAPS = 'Import AutoGenCollision Maps'

# Used by: games/rebirth/importers/packages.py, games/remake/importers/cutscenes.py
LABEL_IMPORT_CAMERAS = 'Import Cameras'

# Used by: formats/unreal_mesh/sequences.py
LABEL_IMPORT_CAMERAS_AND_CUTS = 'Import Cameras and Cuts'

# Used by: games/rebirth/importers/packages.py
LABEL_IMPORT_CHARACTERS = 'Import Characters'

# Used by: ui/preferences.py
LABEL_IMPORT_COOKED_COLLISION_GEOMETRY = 'Import Cooked Collision Geometry'

# Used by: formats/unreal_mesh/animations.py
LABEL_IMPORT_GENERIC_UNREAL_ANIMATIONS = 'Import Generic Unreal Animations'

# Used by: formats/unreal_mesh/sequences.py
LABEL_IMPORT_GENERIC_UNREAL_CUTSCENE = 'Import Generic Unreal Cutscene'

# Used by: formats/ue_map/package_importer.py, formats/unreal_mesh/importer.py, formats/unreal_mesh/sequences.py, games/rebirth/importers/packages.py, games/remake/importers/cutscenes.py
LABEL_IMPORT_LIGHTS = 'Import Lights'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_MODELS = 'Import models'

# Used by: formats/unreal_mesh/sequences.py
LABEL_IMPORT_MODELS_52730172 = 'Import Models'

# Used by: formats/mec/importer.py, formats/ue_map/package_importer.py
LABEL_IMPORT_ORIGINALS_AT_ORIGIN = 'Import originals at origin'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_POINT_LIGHTS = 'Import point lights'

# Used by: formats/unreal_mesh/sequences.py
LABEL_IMPORT_SCALE = 'Import Scale'

# Used by: formats/unreal_mesh/sequences.py
LABEL_IMPORT_SKELETAL_ANIMATION = 'Import Skeletal Animation'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_SKYLIGHTS = 'Import skylights'

# Used by: formats/ue_map/package_importer.py, formats/unreal_mesh/importer.py
LABEL_IMPORT_SPLINES = 'Import splines'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_SPOT_LIGHTS = 'Import spot lights'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_SUN_LIGHTS = 'Import sun lights'

# Used by: formats/ue_map/package_importer.py
LABEL_IMPORT_TERRAIN = 'Import terrain'

# Used by: games/rebirth/importers/niagara.py
LABEL_IMPORT_TEXTURES = 'Import Textures'

# Used by: formats/mec/importer.py
LABEL_IMPORT_WIND_SWAY_AS_SHAPE_KEYS = 'Import wind sway as shape keys'

# Used by: formats/ue_map/package_importer.py
LABEL_INCLUDE_HIDDEN_OBJECTS = 'Include hidden objects'

# Used by: formats/kdi/nodetree.py
LABEL_INDEX = 'Index'

# Used by: formats/unreal_mesh/importer.py
LABEL_INDEX_PATH_FILTER = 'Index Path Filter'

# Used by: ui/light_attenuation.py
LABEL_INNER_HALF_ANGLE = 'Inner Half Angle'

# Used by: formats/unreal_mesh/sequences.py
LABEL_INSPECT_ACTOR_BINDINGS = 'Inspect Actor Bindings'

# Used by: ui/light_attenuation.py
LABEL_INTENSITY = 'Intensity ({units})'

# Used by: ui/texture_node.py
LABEL_INTERPOLATION = 'Interpolation'

# Used by: ui/texture_browser.py
LABEL_INVERT = 'Invert'

# Used by: games/package_browser.py
LABEL_INVERT_VISIBLE = 'Invert Visible'

# Used by: games/rebirth/importers/packages.py
LABEL_KDI_ASSETS_MOUNTED = '{count:,} KDI assets mounted'

# Used by: formats/kdi/drivers.py
LABEL_KDI_DRIVERS = 'KDI Drivers'

# Used by: formats/kdi/nodetree.py
LABEL_KDI_FOCUS_SELECTED_BONE_IN_GRAPH = 'KDI: Focus Selected Bone in Graph'

# Used by: formats/kdi/nodetree.py
LABEL_KDI_JSON = 'KDI JSON'

# Used by: games/rebirth/importers/packages.py
LABEL_KDI_PATH_OVERRIDE = 'KDI Path Override'

# Used by: formats/kdi/drivers.py
LABEL_KDI_REMOVE_GENERATED_DRIVER_LAYER = 'KDI: Remove Generated Driver Layer'

# Used by: formats/kdi/audit.py
LABEL_KDI_STEP_1_AUDIT_ACTIVE_ARMATURE = 'KDI Step 1: Audit Active Armature'

# Used by: formats/kdi/nodetree.py
LABEL_KDI_VISUALIZE_DRIVER_GRAPH = 'KDI: Visualize Driver Graph'

# Used by: games/rebirth/importers/packages.py, ui/mesh_importer.py
LABEL_KEEP_ORIGINAL_UE_AXIS_ORDERING = 'Keep original UE axis ordering'

# Used by: formats/unreal_mesh/animations.py
LABEL_KEEP_UNUSED_ACTIONS = 'Keep Unused Actions'

# Used by: ui/menus.py
LABEL_KINEDRIVER = 'KineDriver'

# Used by: games/conventional_mesh.py
LABEL_KINEDRIVER_ASSETS = '{game_name} KineDriver assets'

# Used by: games/kingdom_hearts/importers/static_mesh.py
LABEL_KINEDRIVER_ASSETS_INDEXED = '{count:,} {game_name} KineDriver assets indexed'

# Used by: games/kingdom_hearts/importers/static_mesh.py
LABEL_KINEDRIVER_FROM_PACKAGES = 'KineDriver from {game_name} Packages'

# Used by: games/remake/importers/static_mesh.py
LABEL_KINEDRIVER_FROM_REMAKE_PACKAGES = 'KineDriver from Remake Packages'

# Used by: games/rebirth/importers/packages.py
LABEL_KINEDRIVER_JSON_FROM_REBIRTH_PACKAGES = 'KineDriver JSON from Rebirth Packages'

# Used by: ui/menus.py
LABEL_KINEDRIVER_JSON_LOOSE_FILES = 'KineDriver JSON (Loose files)'

# Used by: ui/menus.py
LABEL_KINGDOM_HEARTS = 'Kingdom Hearts'

# Used by: games/kingdom_hearts_0_2/importers/static_mesh.py, ui/menus.py
LABEL_KINGDOM_HEARTS_0_2 = 'Kingdom Hearts 0.2'

# Used by: games/kingdom_hearts_0_2/profile.py
LABEL_KINGDOM_HEARTS_0_2_BIRTH_BY_SLEEP_A_FRAGMENTARY_PASSAGE = 'KINGDOM HEARTS 0.2 Birth by Sleep -A fragmentary passage-'

# Used by: ui/preferences.py
LABEL_KINGDOM_HEARTS_0_2_GAME_FOLDER = 'Kingdom Hearts 0.2 Game Folder'

# Used by: games/kingdom_hearts_iii/importers/static_mesh.py, ui/menus.py
LABEL_KINGDOM_HEARTS_III = 'Kingdom Hearts III'

# Used by: games/kingdom_hearts_iii/profile.py
LABEL_KINGDOM_HEARTS_III_27DD6CEF = 'KINGDOM HEARTS III'

# Used by: ui/preferences.py
LABEL_KINGDOM_HEARTS_III_GAME_FOLDER = 'Kingdom Hearts III Game Folder'

# Used by: formats/kdi/nodetree.py
LABEL_LABEL = 'Label'

# Used by: ui/preferences.py
LABEL_LAST_IMPORT_SETTINGS = 'Last Import Settings'

# Used by: ui/light_attenuation.py
LABEL_LENGTH_SOFT_RADIUS_EDITS_REQUIRE_APPLY_UE_CONTROLS = 'Length/soft radius edits require Apply UE Controls.'

# Used by: formats/mec/importer.py, formats/ue_map/package_importer.py
LABEL_LEVEL = 'Level'

# Used by: formats/ue_map/package_importer.py
LABEL_LIGHT_EXPOSURE = 'Light exposure'

# Used by: ui/texture_node.py
LABEL_LINEAR = 'Linear'

# Used by: ui/texture_browser.py
LABEL_LOAD = 'Load {count} {item_type}'

# Used by: games/kingdom_hearts/importers/matinee.py
LABEL_LOAD_FULL_BODY_MATINEE_ACTIONS = 'Load Full-Body Matinee Actions'

# Used by: formats/unreal_mesh/sequences.py
LABEL_LOAD_MISSING_BOUND_ACTORS = 'Load Missing Bound Actors'

# Used by: formats/unreal_mesh/importer.py
LABEL_LOAD_REFRESH_ASSET_LIST = 'Load / Refresh Asset List'

# Used by: formats/unreal_mesh/animations.py
LABEL_LOAD_REFRESH_COMPATIBLE_ANIMATIONS = 'Load / Refresh Compatible Animations'

# Used by: formats/unreal_mesh/sequences.py
LABEL_LOAD_REFRESH_SEQUENCE_LIST = 'Load / Refresh Sequence List'

# Used by: formats/ue_map/package_importer.py, formats/unreal_package/importer.py
LABEL_LOAD_THE_ASSET_LIST_AFTER_CHOOSING_OR_CHANGING_MOUNT_SETTINGS = 'Load the asset list after choosing or changing mount settings.'

# Used by: ui/texture_browser.py
LABEL_LOAD_UNREAL_ENGINE_TEXTURES = 'Load Unreal Engine Textures'

# Used by: formats/mec/importer.py, formats/ue_map/package_importer.py
LABEL_LOD_LEVEL = 'LoD level'

# Used by: formats/mec/importer.py
LABEL_LOD_LEVEL_844116FD = 'LOD Level'

# Used by: ui/light_attenuation.py
LABEL_LUMENS_PER_WATT = 'Lumens per Watt'

# Used by: ui/texture_browser.py
LABEL_LUT_S = 'LUT(s)'

# Used by: formats/unreal_mesh/importer.py, ui/texture_browser.py
LABEL_MAPPINGS_FILE = 'Mappings file'

# Used by: ui/preferences.py
LABEL_MAPPINGS_USMAP = 'Mappings (.usmap)'

# Used by: ui/preferences.py
LABEL_MAP_SCALE = 'Map Scale'

# Used by: ui/map_importer.py
LABEL_MASSIVE_ENVIRONMENT = 'Massive Environment'

# Used by: ui/menus.py
LABEL_MASSIVE_ENVIRONMENT_UMAP_LOOSE_FILES = 'Massive Environment UMAP (Loose files)'

# Used by: ui/preferences.py
LABEL_MATCHES = '{value} Matches'

# Used by: ui/preferences.py
LABEL_MATCH_TEXTURES_BY_FILENAME_ONLY = 'Match Textures by Filename Only'

# Used by: ui/preferences.py
LABEL_MATCH_UASSET_ACTOR_OR_COMPONENT_NAMES_AND_WILDCARDS = 'Match uasset, actor or component names; * and ? wildcards.'

# Used by: ui/nanite.py
LABEL_MAX_NATIVE_TRIANGLES_MESH = 'Max Native Triangles / Mesh'

# Used by: ui/textures.py
LABEL_MAX_TEXTURE_RESOLUTION = 'Max Texture Resolution'

# Used by: formats/unreal_package/importer.py
LABEL_MESH_ASSETS_INDEXED = '{count:,} {game_label} {value}Mesh assets indexed ({source})'

# Used by: ui/mesh_importer.py
LABEL_MESH_ASSETS_INDEXED_C74F1A85 = '{asset_count:,} {game_label} {value}Mesh assets indexed ({value_2})'

# Used by: games/rebirth/importers/packages.py
LABEL_MESH_REFERENCESKELETON_BONES = 'Mesh ReferenceSkeleton Bones'

# Used by: ui/preferences.py
LABEL_METALNESS = 'Metalness'

# Used by: ui/texture_node.py
LABEL_MIRROR = 'Mirror'

# Used by: formats/unreal_mesh/animations.py
LABEL_MODEL_IMPORT_SCALE = 'Model Import Scale'

# Used by: formats/unreal_package/options.py
LABEL_MODIFIER = 'Modifier'

# Used by: ui/operators.py
LABEL_MOVE_PARENT_TAIL_HERE_AND_CONNECT = 'Move Parent Tail Here and Connect'

# Used by: ui/preferences.py
LABEL_MOVE_PBR_SLOT_MATCH = 'Move PBR Slot Match'

# Used by: formats/unreal_mesh/sequences.py
LABEL_MULTIPLE_SELECTIONS_IMPORT_INTO_SEPARATE_SCENES_NESTED_SHOTS_S = 'Multiple selections import into separate scenes; nested shots stay together.'

# Used by: ui/preferences.py
LABEL_NAME_PATTERN = 'Name Pattern'

# Used by: ui/nanite.py
LABEL_NANITE = 'Nanite'

# Used by: ui/nanite.py
LABEL_NANITE_GEOMETRY = 'Nanite Geometry'

# Used by: ui/nanite.py
LABEL_NANITE_PAGE_CACHE_MIB = 'Nanite Page Cache (MiB)'

# Used by: ui/nanite.py
LABEL_NATIVE = 'Native'

# Used by: ui/menus.py
LABEL_NEARBY_UMAP_TERRAIN_EXPERIMENTAL = 'Nearby UMAP terrain (Experimental)'

# Used by: games/rebirth/importers/niagara.py
LABEL_NIAGARA_FROM_REBIRTH_PACKAGES = 'Niagara from Rebirth Packages'

# Used by: ui/menus.py
LABEL_NIAGARA = 'Niagara'

# Used by: games/rebirth/importers/niagara.py
LABEL_NIAGARA_SYSTEMS = 'Niagara systems'

# Used by: formats/unreal_mesh/niagara.py
LABEL_UNREAL_NIAGARA_ASSETS = 'Unreal NiagaraSystem Assets'

# Used by: formats/unreal_mesh/niagara.py
LABEL_LOAD_REFRESH_NIAGARA_LIST = 'Load / Refresh Niagara List'

# Used by: formats/unreal_mesh/niagara.py
LABEL_IMPORT_GENERIC_UNREAL_NIAGARA = 'Import Generic Unreal Niagara'

# Used by: formats/unreal_mesh/niagara.py
LABEL_NIAGARA_PACKAGE = 'Niagara Package'

# Used by: formats/kdi/nodetree.py
LABEL_NODE_LIMIT = 'Node limit'

# Used by: formats/unreal_package/options.py
LABEL_NONE = 'None'

# Used by: ui/preferences.py
LABEL_NORMAL = 'Normal'

# Used by: formats/unreal_mesh/importer.py
LABEL_NO_CUE4PARSE_PROFILES = 'No CUE4Parse Profiles'

# Used by: ui/preferences.py
LABEL_NO_GENERATED_LOOKUP_DIRECT_PACKAGE_IMPORTS_DO_NOT_NEED_ONE = 'No generated lookup. Direct package imports do not need one.'

# Used by: ui/preferences.py
LABEL_NO_PARAMETER_NAMES_CONFIGURED = 'No parameter names configured.'

# Used by: ui/preferences.py
LABEL_NO_PROFILES = 'No Profiles'

# Used by: formats/unreal_package/importer.py
LABEL_OFFSET_FACES = 'Offset Faces'

# Used by: ui/preferences.py
LABEL_OFFSET_MEC_OPPOSITE_FACES = 'Offset MEC Opposite Faces'

# Used by: formats/mec/importer.py
LABEL_OFFSET_OPPOSITE_OVERLAPPING_FACES = 'Offset opposite overlapping faces'

# Used by: formats/ue_map/package_importer.py
LABEL_OFFSET_OVERLAPPING_FACES = 'Offset overlapping faces'

# Used by: formats/kdi/nodetree.py
LABEL_ONLY_BONES_DRIVING = 'Only bones driving'

# Used by: games/rebirth/importers/packages.py
LABEL_ONLY_IMPORT_BONES_USED_BY_MESHES_IN_THIS_FOLDER = 'Only import bones used by meshes in this folder'

# Used by: ui/mesh_importer.py
LABEL_ONLY_IMPORT_BONES_USED_BY_THIS_SKELETALMESH = 'Only import bones used by this SkeletalMesh'

# Used by: ui/preferences.py
LABEL_OODLE_DLL = 'Oodle DLL'

# Used by: formats/unreal_mesh/importer.py, ui/texture_browser.py
LABEL_OODLE_LIBRARY = 'Oodle library'

# Used by: formats/kdi/nodetree.py
LABEL_OPEN_A_NODE_EDITOR_AND_PICK_THE_SQUARE_ENIX_KINEDRIVER_TREE_TY = "Open a Node Editor and pick the 'Square Enix KineDriver' tree type."

# Used by: games/package_browser.py
LABEL_OPEN_PACKAGE_FOLDER = 'Open Package Folder'

# Used by: ui/texture_browser.py
LABEL_OPEN_TEXTURE_FOLDER = 'Open Texture Folder'

# Used by: formats/kdi/nodetree.py
LABEL_OPERATOR = 'Operator'

# Used by: formats/unreal_mesh/sequences.py
LABEL_OPTIONAL_SCENE_OBJECT_OVERRIDES_EMPTY_TARGETS_ARE_RESOLVED_AUT = 'Optional scene-object overrides. Empty targets are resolved automatically.'

# Used by: ui/preferences.py
LABEL_OPTIONAL_USES_THE_REBIRTH_GAME_FOLDER_MAPPINGS_AND_SHARED_OODL = 'Optional: uses the Rebirth game folder, mappings and shared Oodle DLL above.'

# Used by: ui/mesh_importer.py
LABEL_OPTIONS = '{game_label} options'

# Used by: ui/light_attenuation.py
LABEL_OUTER_HALF_ANGLE = 'Outer Half Angle'

# Used by: games/package_browser.py
LABEL_PACKAGE_ASSET_DIALOG_SHORTCUTS = 'Package Asset Dialog Shortcuts'

# Used by: games/rebirth/importers/packages.py, games/remake/importers/static_mesh.py
LABEL_PACKAGE_KDI = 'Package KDI'

# Used by: games/kingdom_hearts/importers/static_mesh.py
LABEL_PACKAGE_KINEDRIVER = 'Package KineDriver'

# Used by: games/package_browser.py, ui/texture_browser.py
LABEL_PACKAGE_ROOT = 'Package root'

# Used by: games/rebirth/importers/packages.py
LABEL_PACKAGE_SKELETON = 'Package Skeleton'

# Used by: ui/texture_browser.py
LABEL_PAGE = 'Page {value} / {value_2}'

# Used by: games/package_browser.py
LABEL_PARENT_FOLDER = 'Parent Folder'

# Used by: ui/preferences.py
LABEL_PBR_SLOT_MAPPING = 'PBR Slot Mapping'

# Used by: games/rebirth/importers/packages.py
LABEL_PLACE_AT_CONTINENT_WORLD_ORIGIN = 'Place at continent world origin'

# Used by: ui/light_attenuation.py
LABEL_POWER = 'Power'

# Used by: ui/lut_node.py, ui/texture_browser.py, ui/texture_node.py
LABEL_PREVIEW = 'Preview'

# Used by: formats/ue_map/package_importer.py
LABEL_PREVIEW_PAINTED_LAYERS = 'Preview painted layers'

# Used by: ui/preferences.py
LABEL_PROFILE = 'Profile'

# Used by: ui/preferences.py
LABEL_PROFILE_NAME = 'Profile Name'

# Used by: ui/preferences.py
LABEL_PROFILE_SETTINGS_CHANGED_RUN_THE_TEST_AGAIN = 'Profile settings changed. Run the test again.'

# Used by: formats/mec/importer.py, formats/ue_map/package_importer.py
LABEL_QUALITY = 'Quality'

# Used by: formats/kdi/audit.py
LABEL_READY = 'ready'

# Used by: games/rebirth/importers/animations.py, ui/menus.py
LABEL_REBIRTH = 'Rebirth'

# Used by: ui/lut_node.py
LABEL_REBIRTH_BLENDER_OUTPUT = 'Rebirth Blender Output'

# Used by: ui/lut_node.py
LABEL_REBIRTH_BRIGHTNESS_AND_OUTPUT_LUT = 'Rebirth Brightness and Output LUT'

# Used by: ui/lut_node.py
LABEL_REBIRTH_FIRST_LUT_SAMPLING = 'Rebirth First LUT Sampling'

# Used by: ui/lut_node.py
LABEL_REBIRTH_INPUT_EXPOSURE = 'Rebirth Input Exposure'

# Used by: ui/preferences.py
LABEL_REBIRTH_INSTALL_FOLDER = 'Rebirth Install Folder'

# Used by: ui/preferences.py
LABEL_REBIRTH_MAPPING_FILE = 'Rebirth Mapping File'

# Used by: ui/preferences.py
LABEL_REBIRTH_MASSIVE_ENVIRONMENT_TEXTURES_LOOSE_FILES_ONLY_IGNORE_F = 'Rebirth Massive Environment Textures (Loose files only. Ignore for package imports.)'

# Used by: games/rebirth/importers/packages.py
LABEL_REBIRTH_UMAP_ASSETS = 'Rebirth UMAP assets'

# Used by: ui/lut_node.py
LABEL_REBIRTH_VIGNETTE_AND_PQ = 'Rebirth Vignette and PQ'

# Used by: formats/ue_map/package_importer.py
LABEL_RECURSIVELY_IMPORT_STREAMING_LEVELS = 'Recursively import streaming levels'

# Used by: ui/preferences.py
LABEL_RED = 'Red'

# Used by: ui/light_attenuation.py
LABEL_REFRESH_AFTER_ENABLING_LENGTH_OR_SOFT_RADIUS = 'Refresh after enabling length or soft radius.'

# Used by: games/rebirth/importers/niagara.py
LABEL_REFRESH_ASSETS = 'Refresh Assets'

# Used by: games/rebirth/importers/niagara.py
LABEL_REFRESH_NIAGARA_ASSETS = 'Refresh Niagara Assets'

# Used by: ui/light_attenuation.py
LABEL_REFRESH_SOURCE_SHAPE = 'Refresh Source Shape'

# Used by: ui/texture_browser.py
LABEL_REFRESH_TEXTURE_INDEX = 'Refresh Texture Index'

# Used by: games/remake/importers/animations.py, games/remake/importers/static_mesh.py, ui/menus.py
LABEL_REMAKE = 'Remake'

# Used by: ui/preferences.py
LABEL_REMAKE_AES_KEY = 'Remake AES Key'

# Used by: games/remake/importers/cutscenes.py
LABEL_REMAKE_CAMERA_SEQUENCES_INDEXED = '{count:,} Remake camera sequences indexed'

# Used by: ui/preferences.py
LABEL_REMAKE_INTERGRADE_INSTALL_FOLDER = 'Remake Intergrade Install Folder'

# Used by: games/remake/importers/static_mesh.py
LABEL_REMAKE_KDI_ASSETS_INDEXED = '{count:,} Remake KDI assets indexed'

# Used by: games/remake/importers/cutscenes.py
LABEL_REMAKE_LEVELSEQUENCE_CAMERA_PACKAGES = 'Remake LevelSequence camera packages'

# Used by: ui/preferences.py
LABEL_REMAKE_MAPPING_FILE = 'Remake Mapping File'

# Used by: ui/preferences.py
LABEL_REMOVE_CUE4PARSE_PROFILE = 'Remove CUE4Parse Profile'

# Used by: ui/mouth_rig.py
LABEL_REMOVE_GENERATED_MOUTH_CONTROLS = 'Remove Generated Mouth Controls'

# Used by: ui/preferences.py
LABEL_REMOVE_PBR_SLOT_MATCH = 'Remove PBR Slot Match'

# Used by: ui/ik_rig.py
LABEL_REPAIR_GENERATED_LIMB_IK = 'Repair Generated Limb IK'

# Used by: ui/texture_node.py
LABEL_REPEAT = 'Repeat'

# Used by: ui/preferences.py
LABEL_REPLACE_EMPTY_IMAGE_TEXTURES_WITH_COLOR_CONSTANTS = 'Replace Empty Image Textures with Color Constants'

# Used by: formats/unreal_mesh/sequences.py
LABEL_REPLACE_EXISTING_ANIMATION = 'Replace Existing Animation'

# Used by: formats/kdi/drivers.py, games/kingdom_hearts/importers/static_mesh.py, games/rebirth/importers/packages.py, games/remake/importers/static_mesh.py
LABEL_REPLACE_PREVIOUS_GENERATED_KDI_LAYER = 'Replace previous generated KDI layer'

# Used by: ui/preferences.py
LABEL_RESET_PROFILE_TO_TEMPLATE = 'Reset Profile to Template'

# Used by: ui/preferences.py
LABEL_RESET_TO_TEMPLATE = 'Reset to Template'

# Used by: ui/preferences.py
LABEL_REVEAL_AES_KEY = 'Reveal AES Key'

# Used by: ui/preferences.py
LABEL_ROUGHNESS = 'Roughness'

# Used by: formats/mec/importer.py, formats/ue_map/package_importer.py, formats/unreal_package/importer.py, games/kingdom_hearts/importers/matinee.py, games/rebirth/importers/niagara.py, games/rebirth/importers/packages.py
LABEL_SCALE = 'Scale'

# Used by: formats/kdi/drivers.py, games/kingdom_hearts/importers/static_mesh.py, games/rebirth/importers/packages.py
LABEL_SCALE_AXIS_MAPPING = 'Scale axis mapping'

# Used by: formats/unreal_mesh/sequences.py
LABEL_SCENE_OBJECT = 'Scene Object'

# Used by: games/package_browser.py, games/rebirth/importers/packages.py, ui/lut_node.py, ui/texture_node.py
LABEL_SEARCH = 'Search'

# Used by: ui/preferences.py
LABEL_SEARCHING_PACKAGES_FOR_A_READABLE_SKELETAL_MESH = 'Searching packages for a readable skeletal mesh...'

# Used by: games/package_browser.py
LABEL_SELECT_ALL_VISIBLE_PACKAGE_ASSETS = 'Select All Visible Package Assets'

# Used by: games/crisis_core/importers/cutscenes.py
LABEL_SELECT_A_MASTER_SEQUENCE_TO_INCLUDE_NESTED_SHOTS_MULTIPLE_SELE = 'Select a master sequence to include nested shots. Multiple selections create separate scenes.'

# Used by: ui/preferences.py
LABEL_SELECT_MAPPINGS_USMAP = 'Select Mappings (.usmap)'

# Used by: games/package_browser.py, ui/texture_browser.py
LABEL_SELECT_VISIBLE = 'Select Visible'

# Used by: formats/unreal_mesh/sequences.py
LABEL_SEQUENCE_PACKAGE = 'Sequence Package'

# Used by: formats/unreal_mesh/animations.py, games/conventional_animation.py
LABEL_SET_AS_ACTIVE_ACTION = 'Set as Active Action'

# Used by: formats/unreal_mesh/sequences.py
LABEL_SET_SCENE_PLAYBACK_RANGE = 'Set Scene Playback Range'

# Used by: ui/preferences.py
LABEL_SHOW_CRISIS_CORE_REUNION_SETTINGS = 'Show Crisis Core Reunion Settings'

# Used by: ui/preferences.py
LABEL_SHOW_KINGDOM_HEARTS_0_2_SETTINGS = 'Show Kingdom Hearts 0.2 Settings'

# Used by: ui/preferences.py
LABEL_SHOW_KINGDOM_HEARTS_III_SETTINGS = 'Show Kingdom Hearts III Settings'

# Used by: ui/preferences.py
LABEL_SHOW_REBIRTH_SETTINGS = 'Show Rebirth Settings'

# Used by: ui/preferences.py
LABEL_SHOW_REMAKE_INTERGRADE_SETTINGS = 'Show Remake Intergrade Settings'

# Used by: formats/unreal_mesh/importer.py, formats/unreal_package/importer.py
LABEL_SKELETALMESH = 'SkeletalMesh'

# Used by: games/conventional_mesh.py
LABEL_SKELETALMESH_ASSETS = '{game_name} SkeletalMesh assets'

# Used by: games/rebirth/importers/packages.py
LABEL_SKELETALMESH_ASSETS_9B06C3A2 = 'SkeletalMesh assets'

# Used by: ui/menus.py
LABEL_SKELETAL_MESH = 'Skeletal Mesh'

# Used by: formats/ue_map/package_importer.py
LABEL_SKELETAL_MESHES = 'Skeletal meshes'

# Used by: games/rebirth/importers/packages.py
LABEL_SKELETON_ASSETS_MOUNTED = '{count:,} Skeleton assets mounted'

# Used by: games/rebirth/importers/packages.py
LABEL_SKELETON_FROM_REBIRTH_PACKAGES = 'Skeleton from Rebirth Packages'

# Used by: ui/menus.py
LABEL_SKELETON_ONLY = 'Skeleton only'

# Used by: ui/texture_node.py
LABEL_SMART = 'Smart'

# Used by: ui/light_attenuation.py
LABEL_SOFT_SOURCE_RADIUS = 'Soft Source Radius'

# Used by: formats/kdi/nodetree.py
LABEL_SOURCE = 'Source'

# Used by: ui/light_attenuation.py
LABEL_SOURCE_HEIGHT = 'Source Height'

# Used by: ui/light_attenuation.py
LABEL_SOURCE_LENGTH = 'Source Length'

# Used by: ui/light_attenuation.py
LABEL_SOURCE_RADIUS = 'Source Radius'

# Used by: ui/light_attenuation.py
LABEL_SOURCE_SAMPLE_EDIT_ITS_PARENT_LIGHT = 'Source sample; edit its parent light.'

# Used by: ui/light_attenuation.py
LABEL_SOURCE_TEXTURE = 'Source texture: '

# Used by: ui/light_attenuation.py
LABEL_SOURCE_WIDTH = 'Source Width'

# Used by: formats/kdi/drivers.py
LABEL_SQUARE_ENIX_KINEDRIVER_JSON = 'Square Enix KineDriver JSON'

# Used by: formats/unreal_mesh/animations.py, formats/unreal_mesh/sequences.py, games/conventional_animation.py, games/kingdom_hearts/importers/matinee.py
LABEL_START_FRAME = 'Start Frame'

# Used by: formats/unreal_mesh/importer.py, formats/unreal_package/importer.py
LABEL_STATICMESH = 'StaticMesh'

# Used by: games/conventional_mesh.py
LABEL_STATICMESH_ASSETS = '{game_name} StaticMesh assets'

# Used by: games/rebirth/importers/packages.py
LABEL_STATICMESH_ASSETS_C42540B4 = 'StaticMesh assets'

# Used by: ui/menus.py
LABEL_STATIC_MESH = 'Static Mesh'

# Used by: formats/ue_map/package_importer.py
LABEL_STATIC_MESHES = 'Static meshes'

# Used by: core/blender/z_fighting.py
LABEL_SUBSURFACE_WEIGHT = 'Subsurface Weight'

# Used by: formats/kdi/nodetree.py
LABEL_SUMMARY = 'Summary'

# Used by: ui/menus.py
LABEL_TALISMAN = 'Talisman'

# Used by: ui/light_attenuation.py
LABEL_TALISMAN_UE4_LIGHT = 'Talisman UE4 Light'

# Used by: ui/menus.py
LABEL_TALISMAN_UNREAL_ENGINE = 'Talisman (Unreal Engine)'

# Used by: formats/kdi/nodetree.py
LABEL_TARGET = 'Target'

# Used by: ui/light_attenuation.py
LABEL_TEMPERATURE_K = 'Temperature (K)'

# Used by: formats/ue_map/package_importer.py
LABEL_TERRAIN_LOD = 'Terrain LOD'

# Used by: formats/ue_map/package_importer.py
LABEL_TERRAIN_VERTEX_BUDGET = 'Terrain vertex budget'

# Used by: ui/preferences.py
LABEL_TEST_PROFILE = 'Test Profile'

# Used by: ui/preferences.py
LABEL_TEST_PROFILE_SKELETAL_MESH = 'Test Profile (Skeletal Mesh)'

# Used by: ui/preferences.py
LABEL_TEXT = '{value}.'

# Used by: ui/preferences.py
LABEL_TEXTURE_CONTENT_ROOT = 'Texture Content Root'

# Used by: formats/mec/importer.py
LABEL_TEXTURE_EXTENSION = 'Texture extension'

# Used by: ui/preferences.py
LABEL_TEXTURE_EXTENSION_9FC2115F = 'Texture Extension'

# Used by: formats/mec/importer.py
LABEL_TEXTURE_LOOKUP = 'Texture Lookup'

# Used by: formats/mec/importer.py
LABEL_TEXTURE_LOOKUP_PREFERENCES_UNAVAILABLE = 'Texture Lookup (Preferences unavailable)'

# Used by: ui/textures.py
LABEL_TEXTURE_MEMORY = 'Texture Memory'

# Used by: ui/textures.py
LABEL_TEXTURE_MIP_OFFSET = 'Texture Mip Offset'

# Used by: ui/preferences.py
LABEL_TEXTURE_PARAMETER = 'Texture Parameter'

# Used by: formats/mec/importer.py
LABEL_TEXTURE_ROOT = 'Texture Root'

# Used by: ui/texture_browser.py
LABEL_TEXTURE_S = 'Texture(s)'

# Used by: ui/textures.py
LABEL_TEXT_0_UNLIMITED = '0 (Unlimited)'

# Used by: ui/nanite.py
LABEL_TEXT_0_UNLIMITED_LIMITS_APPLY_TO_EACH_SOURCE_MESH = '0 = unlimited. Limits apply to each source mesh.'

# Used by: ui/preferences.py
LABEL_THE_FIRST_CONFIGURED_NAME_FOUND_IN_A_MATERIAL_WINS_USE_ARROWS = 'The first configured name found in a material wins. Use arrows to set its priority.'

# Used by: ui/light_attenuation.py
LABEL_THE_UE_CONE_MASK_ALSO_LIMITS_THE_BEAM = 'The UE cone mask also limits the beam.'

# Used by: games/package_browser.py
LABEL_TOGGLE_HIGHLIGHTED_PACKAGE_ASSET = 'Toggle Highlighted Package Asset'

# Used by: formats/kdi/drivers.py, games/kingdom_hearts/importers/static_mesh.py, games/rebirth/importers/packages.py
LABEL_TRANSLATION_AXIS_MAPPING = 'Translation axis mapping'

# Used by: ui/mesh_importer.py
LABEL_UE4_OPTIONS = 'UE4 options'

# Used by: ui/light_attenuation.py
LABEL_UE_ATTENUATION_MASKS_REQUIRE_CYCLES = 'UE attenuation masks require Cycles.'

# Used by: formats/unreal_mesh/importer.py, ui/menus.py
LABEL_UMAP = 'UMAP'

# Used by: games/conventional_map.py
LABEL_UMAP_ASSETS = 'UMAP assets'

# Used by: formats/ue_map/package_importer.py
LABEL_UMAP_ASSETS_INDEXED = '{count:,} {game_label} UMAP assets indexed ({source})'

# Used by: formats/ue_map/package_importer.py
LABEL_UMAP_FROM_PACKAGES = 'UMAP from {game_label} Packages'

# Used by: ui/menus.py
LABEL_UMAP_GEOMETRY = 'UMAP (Geometry)'

# Used by: formats/ue_map/package_importer.py
LABEL_UMAP_PATH = 'UMAP Path'

# Used by: formats/unreal_mesh/importer.py, ui/preferences.py
LABEL_UNNAMED_CUE4PARSE_PROFILE = 'Unnamed CUE4Parse Profile'

# Used by: ui/texture_browser.py
LABEL_UNNAMED_PROFILE = 'Unnamed Profile'

# Used by: ui/lut_node.py
LABEL_UNREAL_ENGINE = 'Unreal Engine'

# Used by: ui/texture_browser.py
LABEL_UNREAL_ENGINE_TEXTURE = 'Unreal Engine Texture'

# Used by: ui/texture_browser.py
LABEL_UNREAL_ENGINE_TEXTURE_BROWSER = 'Unreal Engine Texture Browser'

# Used by: formats/unreal_mesh/sequences.py
LABEL_UNREAL_LEVELSEQUENCE_ASSETS = 'Unreal LevelSequence assets'

# Used by: formats/unreal_mesh/importer.py
LABEL_UNREAL_SKELETALMESH_ASSETS = 'Unreal SkeletalMesh assets'

# Used by: formats/unreal_mesh/importer.py
LABEL_UNREAL_STATICMESH_ASSETS = 'Unreal StaticMesh assets'

# Used by: formats/unreal_mesh/importer.py
LABEL_UNREAL_UMAP_ASSETS = 'Unreal UMAP assets'

# Used by: games/crisis_core/importers/cutscenes.py
LABEL_UNSUPPORTED_EVENTS_AUDIO_AND_EFFECTS_ARE_RECORDED_IN_THE_SEQUE = 'Unsupported events, audio and effects are recorded in the sequence report.'

# Used by: games/remake/importers/static_mesh.py
LABEL_USES_REMAKE_S_LEGACY_GRAPH_AND_THE_SELECTED_ARMATURE_S_KDI_AXE = "Uses Remake's legacy graph and the selected armature's KDI axes."

# Used by: games/kingdom_hearts/importers/static_mesh.py
LABEL_USES_SQEX_KDI_OBJECT_INDEX_PROPERTIES_FROM_A_KINGDOM_HEARTS_SK = 'Uses sqex_kdi_object_index properties from a Kingdom Hearts skeletal import.'

# Used by: ui/preferences.py
LABEL_USES_THE_BUILT_IN_PROFILE_NO_USMAP_IS_USED = 'Uses the built-in {engine_label} profile; no .usmap is used.'

# Used by: games/rebirth/importers/packages.py
LABEL_USES_THE_GAME_S_STREAMING_VOLUMES_THEN_IMPORTS_COARSEST_LOD_WI = "Uses the game's streaming volumes, then imports coarsest LoD without textures."

# Used by: formats/unreal_mesh/sequences.py
LABEL_USES_THE_SAME_GAME_PATHS_MAPPINGS_KEY_AND_OODLE_SETTINGS_AS_GE = 'Uses the same game paths, mappings, key and Oodle settings as generic models.'

# Used by: games/conventional_animation.py
LABEL_USES_THE_SCENE_FRAME_RATE_AND_THE_RIG_S_RECORDED_BONE_CONVENTI = "Uses the scene frame rate and the rig's recorded bone convention."

# Used by: ui/lut_node.py
LABEL_USE_A_RAW_1024_32_NON_COLOR_LUT_ATLAS = 'Use a raw 1024 × 32 Non-Color LUT atlas'

# Used by: ui/light_attenuation.py
LABEL_USE_BLENDER_NATIVE_ATTENUATION = 'Use Blender Native Attenuation'

# Used by: ui/preferences.py
LABEL_USE_FOR_ANY_CHARACTERS_E_G_BASECOLOR_OR_NORMAL_CASE_INSENSITIV = 'Use * for any characters, e.g. BaseColor* or *Normal* (case-insensitive).'

# Used by: ui/light_attenuation.py
LABEL_USE_INVERSE_SQUARED_FALLOFF = 'Use Inverse-Squared Falloff'

# Used by: ui/light_attenuation.py
LABEL_USE_TEMPERATURE = 'Use Temperature'

# Used by: ui/operators.py
LABEL_VARIANT = 'Variant'

# Used by: games/rebirth/importers/packages.py
LABEL_VIEW_DISTANCE = 'View distance'

# Used by: ui/lut_node.py
LABEL_VOLUME_LUT = 'Volume LUT'

# Used by: formats/ue_map/package_importer.py, ui/map_importer.py
LABEL_WIND_SWAY_AS_SHAPE_KEYS = 'Wind sway as shape keys'

# Used by: formats/kdi/audit.py
LABEL_WRITE_JSON_REPORT_BESIDE_KDI = 'Write JSON report beside KDI'

# Used by: formats/kdi/nodetree.py
LABEL_X = '{text}  x{coefficient:g}'

# Used by: formats/unreal_package/options.py
LABEL_X_UNREAL = '+X (Unreal)'

# Used by: formats/kdi/drivers.py
LABEL_X_X_Y_Y_Z_Z = 'X → X, Y → Y, Z → Z'

# Used by: formats/kdi/drivers.py
LABEL_X_X_Y_Z_Z_Y_UNREAL = 'X → X, Y → Z, Z → Y (Unreal)'

# Used by: formats/kdi/drivers.py
LABEL_X_Y_Y_X_Z_Z = 'X → Y, Y → X, Z → Z'

# Used by: formats/kdi/drivers.py
LABEL_X_Y_Y_Z_Z_X_BLENDER = 'X → Y, Y → Z, Z → X (Blender)'

# Used by: formats/kdi/drivers.py
LABEL_X_Z_Y_X_Z_Y = 'X → Z, Y → X, Z → Y'

# Used by: formats/kdi/drivers.py
LABEL_X_Z_Y_Y_Z_X = 'X → Z, Y → Y, Z → X'

# Used by: formats/unreal_package/options.py
LABEL_Y_BLENDER = '-Y (Blender)'


# Initial names for shipped profiles; existing user-edited names are retained.
LABEL_PROFILE_AMID_EVIL = 'AMID EVIL'
LABEL_PROFILE_ANOMALOUS = 'Anomalous'
LABEL_PROFILE_COSMIC_SHAKE = 'SpongeBob SquarePants: The Cosmic Shake'
LABEL_PROFILE_DISPATCH = 'Dispatch'
LABEL_PROFILE_DRAGON_QUEST_XI_S = 'DRAGON QUEST XI S'
LABEL_PROFILE_FIVE_LAPS = "Five Laps at Freddy's"
LABEL_PROFILE_FNAF_SECRET_OF_THE_MIMIC = "Five Nights at Freddy's: Secret of the Mimic"
LABEL_PROFILE_FNAF_SECURITY_BREACH = "Five Nights at Freddy's: Security Breach"
LABEL_PROFILE_GHOSTRUNNER = 'Ghostrunner'
LABEL_PROFILE_HI_FI_RUSH = 'Hi-Fi RUSH'
LABEL_PROFILE_HOGWARTS_LEGACY = 'Hogwarts Legacy'
LABEL_PROFILE_LAST_FLAG = 'Last Flag'
LABEL_PROFILE_LITTLE_NIGHTMARES_II = 'Little Nightmares II'
LABEL_PROFILE_MARVEL_RIVALS = 'Marvel Rivals'
LABEL_PROFILE_MOSS = 'Moss'
LABEL_PROFILE_OCTOPATH_0 = 'OCTOPATH TRAVELER 0'
LABEL_PROFILE_OCTOPATH_2 = 'OCTOPATH TRAVELER II'
LABEL_PROFILE_PERSONA_3_RELOAD = 'Persona 3 Reload'
LABEL_PROFILE_PUBG = 'PUBG: BATTLEGROUNDS'
LABEL_PROFILE_SCARLET_NEXUS = 'SCARLET NEXUS'
LABEL_PROFILE_SMITE_2 = 'SMITE 2'
LABEL_PROFILE_STELLAR_BLADE = 'Stellar Blade'
LABEL_PROFILE_SYSTEM_SHOCK = 'System Shock'
LABEL_PROFILE_TALES_ARISE = 'Tales of Arise'
LABEL_PROFILE_TEKKEN_8 = 'TEKKEN 8'
LABEL_PROFILE_TERRIBLE_LIZARDS = 'Terrible Lizards'
LABEL_PROFILE_THE_FINALS = 'THE FINALS'

LABEL_MAP_MODEL_TYPES = 'Model Types'
LABEL_MAP_LIGHTS = 'Lights'
LABEL_TEXTURES = 'Textures'

LABEL_GENERIC_PBR_FALLBACK = 'Shared Generic Material Fallback'
LABEL_GENERIC_PBR_FALLBACK_HELP = 'Used for every generic title when its profile has no matching slot.'
LABEL_GENERIC_PBR_FALLBACK_NAMES = 'Matches parameter or texture asset names; * matches any characters.'
