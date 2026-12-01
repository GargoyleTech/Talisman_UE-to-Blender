"""Persistent Blender preferences for all supported game profiles."""

from __future__ import annotations

from ..language import strings

from pathlib import Path
import textwrap

import bpy

from bpy.props import BoolProperty, CollectionProperty, FloatProperty, StringProperty
from bpy.types import AddonPreferences, Operator, PropertyGroup
from bpy_extras.io_utils import ImportHelper

from ..core import profiles as game_profiles
from ..core.package_utils import addon_package_name
from ..games.crisis_core import profile as crisis_core_profile
from ..games.kingdom_hearts_0_2 import profile as kingdom_hearts_0_2_profile
from ..games.kingdom_hearts_iii import profile as kingdom_hearts_iii_profile
from ..games.rebirth import profile as rebirth_profile
from ..games.remake import profile as remake_profile


_detected_remake_usmap = Path.home() / "Downloads" / "Mappings.usmap"
_detected_crisis_core_usmap = Path.home() / "Downloads" / "Crisis Core.usmap"


_DEFAULT_GENERIC_UNREAL_PROFILES = (
    # Stable ID, label, CUE4Parse profile, mappings default, AES default.
    ("fnaf_security_breach", strings.LABEL_PROFILE_FNAF_SECURITY_BREACH, "GAME_UE4_27", "n/a", ""),
    ("fnaf_secret_of_the_mimic", strings.LABEL_PROFILE_FNAF_SECRET_OF_THE_MIMIC, "GAME_UE4_27", "n/a", ""),
    ("amid_evil", strings.LABEL_PROFILE_AMID_EVIL, "GAME_UE4_27", "n/a", "n/a"),
    ("anomalous", strings.LABEL_PROFILE_ANOMALOUS, "GAME_UE4_27", "n/a", "n/a"),
    ("hi_fi_rush", strings.LABEL_PROFILE_HI_FI_RUSH, "GAME_UE4_27", "n/a", ""),
    ("hogwarts_legacy", strings.LABEL_PROFILE_HOGWARTS_LEGACY, "GAME_HogwartsLegacy", "n/a", "n/a"),
    ("moss", strings.LABEL_PROFILE_MOSS, "GAME_UE4_27", "n/a", "n/a"),
    ("cosmic_shake", strings.LABEL_PROFILE_COSMIC_SHAKE, "GAME_UE4_27", "n/a", "n/a"),
    ("ghostrunner", strings.LABEL_PROFILE_GHOSTRUNNER, "GAME_UE4_26", "n/a", ""),
    ("last_flag", strings.LABEL_PROFILE_LAST_FLAG, "GAME_UE5_5", "", "n/a"),
    ("marvel_rivals", strings.LABEL_PROFILE_MARVEL_RIVALS, "GAME_MarvelRivals", "", ""),
    ("smite_2", strings.LABEL_PROFILE_SMITE_2, "GAME_UE5_5", "", ""),
    ("the_finals", strings.LABEL_PROFILE_THE_FINALS, "GAME_TheFinals", "", ""),
    ("pubg", strings.LABEL_PROFILE_PUBG, "GAME_PlayerUnknownsBattlegrounds", "", ""),
    ("dragon_quest_xi_s", strings.LABEL_PROFILE_DRAGON_QUEST_XI_S, "GAME_DragonQuestXI", "n/a", "n/a"),
    ("little_nightmares_ii", strings.LABEL_PROFILE_LITTLE_NIGHTMARES_II, "GAME_UE4_24", "n/a", ""),
    ("octopath_2", strings.LABEL_PROFILE_OCTOPATH_2, "GAME_UE4_27", "n/a", "n/a"),
    ("tales_arise", strings.LABEL_PROFILE_TALES_ARISE, "GAME_UE4_20", "n/a", ""),
    ("stellar_blade", strings.LABEL_PROFILE_STELLAR_BLADE, "GAME_StellarBlade", "", "n/a"),
    ("octopath_0", strings.LABEL_PROFILE_OCTOPATH_0, "GAME_OctopathTraveler0", "", ""),
    ("five_laps", strings.LABEL_PROFILE_FIVE_LAPS, "GAME_UE4_27", "n/a", ""),
    ("tekken_8", strings.LABEL_PROFILE_TEKKEN_8, "GAME_UE5_2", "", "n/a"),
    ("dispatch", strings.LABEL_PROFILE_DISPATCH, "GAME_UE4_27", "n/a", ""),
    ("persona_3_reload", strings.LABEL_PROFILE_PERSONA_3_RELOAD, "GAME_UE4_27", "n/a", ""),
    ("scarlet_nexus", strings.LABEL_PROFILE_SCARLET_NEXUS, "GAME_UE4_25_Plus", "", ""),
    ("system_shock", strings.LABEL_PROFILE_SYSTEM_SHOCK, "GAME_UE4_27", "n/a", "n/a"),
    ("terrible_lizards", strings.LABEL_PROFILE_TERRIBLE_LIZARDS, "GAME_UE5_4", "", ""),
)
_DEFAULT_FNAF_PROFILE_IDS = frozenset(("fnaf_security_breach", "fnaf_secret_of_the_mimic"))
_DEFAULT_FNAF_PBR_SLOT_MATCHES = (
    ("albedo", "Base_Color", "R"),
    ("albedo", "BaseColor01", "R"),
    ("albedo", "Diffuse", "R"),
    ("albedo", "Albedo_1", "R"),
    ("normal", "Normal", "R"),
    ("normal", "Normals", "R"),
    ("normal", "Normal01", "R"),
    ("normal", "Normal_1", "R"),
    ("metalness", "AO_Rough_Metal", "B"),
    ("metalness", "ORM01", "B"),
    ("metalness", "ORM", "B"),
    ("metalness", "ORM_1", "B"),
    ("roughness", "AO_Rough_Metal", "G"),
    ("roughness", "ORM01", "G"),
    ("roughness", "ORM", "G"),
    ("roughness", "ORM_1", "G"),
)
_DEFAULT_GENERIC_PBR_SLOT_MATCHES = {
    **dict.fromkeys(_DEFAULT_FNAF_PROFILE_IDS, _DEFAULT_FNAF_PBR_SLOT_MATCHES),
    "last_flag": (
        ("albedo", "Base Color Texture", "R"),
        ("albedo", "Base Color", "R"),
        ("normal", "Normal Texture", "R"),
        ("normal", "Normal", "R"),
        ("metalness", "ORM Texture", "B"),
        ("roughness", "ORM Texture", "G"),
    ),
    "dragon_quest_xi_s": (
        ("albedo", "DiffuseMap", "R"),
        ("normal", "NormalMap", "R"),
    ),
    "octopath_2": (
        ("albedo", "ColorMap", "R"),
        ("normal", "NormalMap", "R"),
    ),
    "tales_arise": (
        ("albedo", "Albedo_Map", "R"),
        ("albedo", "DiffuseTexture", "R"),
        ("albedo", "BaseColor", "R"),
        ("normal", "Normal_Map", "R"),
        ("normal", "NormalMapTexture", "R"),
    ),
    "stellar_blade": (
        ("albedo", "Basecolor_Texture", "R"),
        ("normal", "Normal_Texture", "R"),
    ),
    "octopath_0": (
        ("albedo", "ColorMap", "R"),
        ("albedo", "Diffuse", "R"),
        ("normal", "NormalMap", "R"),
    ),
    "five_laps": (
        ("albedo", "Color", "R"),
        ("normal", "Normal", "R"),
    ),
    "tekken_8": (
        ("albedo", "BaseColor_A", "R"),
        ("albedo", "tx01_BaseColor", "R"),
        ("normal", "BaseNormal_A", "R"),
        ("normal", "tx04_Normal", "R"),
    ),
}
_LEGACY_OODLE_PROPERTIES = (
    "remake_oodle_dll",
    "rebirth_oodle_dll",
    "crisis_core_oodle_dll",
    "kingdom_hearts_iii_oodle_dll",
    "kingdom_hearts_0_2_oodle_dll",
)
_CHANNEL_ITEMS = (
    ("R", strings.LABEL_RED, strings.PREFERENCES_CHANNEL_R),
    ("G", strings.LABEL_GREEN, strings.PREFERENCES_CHANNEL_G),
    ("B", strings.LABEL_BLUE, strings.PREFERENCES_CHANNEL_B),
    ("A", strings.LABEL_ALPHA, strings.PREFERENCES_CHANNEL_A),
)
_PBR_SLOT_ITEMS = (
    ("albedo", strings.LABEL_ALBEDO, strings.PREFERENCES_PBR_SLOT_ALBEDO),
    ("normal", strings.LABEL_NORMAL, strings.PREFERENCES_PBR_SLOT_NORMAL),
    ("metalness", strings.LABEL_METALNESS, strings.PREFERENCES_PBR_SLOT_METALNESS),
    ("roughness", strings.LABEL_ROUGHNESS, strings.PREFERENCES_PBR_SLOT_ROUGHNESS),
    ("alpha", strings.LABEL_ALPHA, strings.PREFERENCES_PBR_SLOT_ALPHA),
    ("emission", strings.LABEL_EMISSION_COLOR, strings.PREFERENCES_PBR_SLOT_EMISSION),
)
_PBR_SLOT_LABELS = {slot: label for slot, label, _description in _PBR_SLOT_ITEMS}
_PBR_SCALAR_SLOTS = frozenset(("metalness", "roughness", "alpha"))
_PBR_SLOT_LEGACY_PROPERTIES = (
    ("albedo", "pbr_albedo_parameter"),
    ("normal", "pbr_normal_parameter"),
    ("metalness", "pbr_metalness_parameter"),
    ("roughness", "pbr_roughness_parameter"),
    ("alpha", "pbr_alpha_parameter"),
)
_PBR_SLOT_LEGACY_CHANNEL_PROPERTIES = {
    "metalness": "pbr_metalness_channel",
    "roughness": "pbr_roughness_channel",
    "alpha": "pbr_alpha_channel",
}
_GENERIC_PROFILE_EDITOR_ITEMS = []


def _generic_profile_game_version_items(_profile, _context):
    """Expose the gargoyle's version list without duplicating it in preferences."""
    from ..formats.unreal_mesh import importer as generic_unreal_importer

    return generic_unreal_importer._version_items(None, None)


def _addon_preferences():
    addon_name = addon_package_name(__package__)
    addon = bpy.context.preferences.addons.get(addon_name)
    return addon.preferences if addon else None


class SQEX_OT_select_usmap(Operator, ImportHelper):
    bl_idname = "preferences.sqex_select_usmap"
    bl_label = strings.LABEL_SELECT_MAPPINGS_USMAP
    bl_options = {"INTERNAL"}

    filename_ext = ".usmap"
    filter_glob: StringProperty(default="*.usmap", options={"HIDDEN"})
    property_name: StringProperty(options={"HIDDEN"})
    profile_id: StringProperty(options={"HIDDEN"})

    def _target(self):
        preferences = _addon_preferences()
        if preferences is None:
            return None
        if self.profile_id:
            if self.property_name == "usmap_path":
                return next(
                    (profile for profile in preferences.generic_unreal_profiles
                     if profile.profile_id == self.profile_id),
                    None,
                )
        elif self.property_name in {
            "remake_usmap_path", "rebirth_usmap_path", "crisis_core_usmap_path",
        }:
            return preferences
        return None

    def invoke(self, context, event):
        target = self._target()
        if target is None:
            return {"CANCELLED"}
        value = game_profiles.normalize_optional_input(getattr(target, self.property_name))
        self.filepath = bpy.path.abspath(value) if value else ""
        self.filter_glob = "*.usmap"
        return ImportHelper.invoke(self, context, event)

    def execute(self, _context):
        target = self._target()
        if target is None:
            return {"CANCELLED"}
        setattr(target, self.property_name, self.filepath)
        return {"FINISHED"}


class SQEX_OT_generate_rebirth_texture_hashes(Operator):
    bl_idname = "preferences.sqex_generate_rebirth_texture_hashes"
    bl_label = strings.LABEL_GENERATE_TEXTURE_HASH_LOOKUP
    bl_description = strings.PREFERENCES_GENERATE_REBIRTH_TEXTURE_HASHES
    bl_options = {"INTERNAL"}

    def execute(self, _context):
        from ..formats.mec import texture_hashes
        if texture_hashes.running():
            texture_hashes.cancel()
            return {"FINISHED"}
        preferences = _addon_preferences()
        if preferences is None:
            self.report({"ERROR"}, strings.MESSAGE_TALISMAN_PREFERENCES_ARE_UNAVAILABLE)
            return {"CANCELLED"}
        try:
            texture_hashes.start(preferences)
        except (OSError, RuntimeError, ValueError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


def _draw_usmap_path(layout, target, property_name, *, profile_id=""):
    row = layout.row(align=True)
    row.prop(target, property_name)
    row.operator_context = "INVOKE_DEFAULT"
    picker = row.operator(SQEX_OT_select_usmap.bl_idname, text="", icon="FILE_FOLDER")
    picker.property_name = property_name
    picker.profile_id = profile_id


def _new_generic_profile_id(profiles) -> str:
    used_ids = {profile.profile_id for profile in profiles}
    number = 1
    while f"custom_{number}" in used_ids:
        number += 1
    return f"custom_{number}"


def _ensure_pbr_slot_matches(profile):
    """Move a pre-list PBR mapping into the ordered match collection once."""
    matches = profile.pbr_slot_matches
    if not profile.pbr_slot_matches_initialized:
        if not matches:
            for slot, property_name in _PBR_SLOT_LEGACY_PROPERTIES:
                parameter = getattr(profile, property_name).strip()
                if parameter:
                    match = matches.add()
                    match.slot = slot
                    match.parameter = parameter
                    match.priority = 0
        profile.pbr_slot_matches_initialized = True
    if not profile.pbr_slot_match_channels_initialized:
        for match in matches:
            channel_property = _PBR_SLOT_LEGACY_CHANNEL_PROPERTIES.get(match.slot)
            if channel_property:
                match.channel = getattr(profile, channel_property)
        profile.pbr_slot_match_channels_initialized = True


def _seed_default_pbr_slot_matches(profile):
    """Add a preset's verified mappings only when no user mapping exists."""
    defaults = _DEFAULT_GENERIC_PBR_SLOT_MATCHES.get(profile.profile_id, ())
    if not defaults or profile.pbr_slot_matches:
        return
    for priority, (slot, parameter, channel) in enumerate(defaults):
        match = profile.pbr_slot_matches.add()
        match.slot = slot
        match.parameter = parameter
        match.channel = channel
        # Priority is only compared within the same slot, so use a single
        # increasing sequence and preserve the order visible in the editor.
        match.priority = priority


def _apply_generic_profile_template(profile, template):
    """Restore a profile's editable fields from the current shipped template."""
    profile_id, name, version, usmap, aes = template
    profile.profile_id = profile_id
    profile.name = name
    profile.game_path = ""
    profile.game_version = version
    profile.usmap_path = usmap
    profile.aes_key = aes
    profile.property_unset("prune_material_textures")
    profile.hidden_object_patterns.clear()
    profile.pbr_slot_matches.clear()
    for _slot, property_name in _PBR_SLOT_LEGACY_PROPERTIES:
        profile.property_unset(property_name)
    for property_name in _PBR_SLOT_LEGACY_CHANNEL_PROPERTIES.values():
        profile.property_unset(property_name)
    profile.pbr_slot_matches_initialized = False
    profile.pbr_slot_match_channels_initialized = False
    _ensure_pbr_slot_matches(profile)
    _seed_default_pbr_slot_matches(profile)


def _slot_match_indexes(profile, slot):
    """Return one slot's matches in user-visible priority order."""
    return [
        index
        for index, _match in sorted(
            (
                (index, match)
                for index, match in enumerate(profile.pbr_slot_matches)
                if match.slot == slot
            ),
            key=lambda item: (item[1].priority, item[0]),
        )
    ]


def ensure_generic_unreal_profiles(preferences=None):
    """Add newly shipped templates once, preserving edits and deleted presets."""
    preferences = preferences or _addon_preferences()
    if preferences is None:
        return ()
    # Preserve existing Oodle settings by migrating per-title fields.
    if not preferences.oodle_dll:
        for property_name in _LEGACY_OODLE_PROPERTIES:
            try:
                legacy_value = preferences.get(property_name, "")
            except TypeError:
                legacy_value = getattr(preferences, property_name, "")
            if legacy_value:
                preferences.oodle_dll = legacy_value
                break
    profiles = preferences.generic_unreal_profiles
    used_ids = set()
    for number, profile in enumerate(profiles, start=1):
        if not profile.profile_id or profile.profile_id in used_ids:
            profile.profile_id = f"custom_{number}"
        used_ids.add(profile.profile_id)
    seen = set(filter(None, preferences.generic_unreal_profile_templates_seen.split(",")))
    seeded = seen.copy()
    if preferences.generic_unreal_profiles_initialized:
        # Older preferences only recorded the initial FNaF template batch.
        seeded.update(_DEFAULT_FNAF_PROFILE_IDS)
    by_id = {profile.profile_id: profile for profile in profiles}
    for template in _DEFAULT_GENERIC_UNREAL_PROFILES:
        profile_id, _name, _version, usmap, aes = template
        profile = by_id.get(profile_id)
        if profile is None and profile_id not in seeded:
            profile = profiles.add()
            _apply_generic_profile_template(profile, template)
        if profile is not None and profile_id not in seen:
            # Mark only empty, known-unneeded inputs; never replace user data.
            if usmap == "n/a" and not profile.usmap_path.strip():
                profile.usmap_path = usmap
            if aes == "n/a" and not profile.aes_key.strip():
                profile.aes_key = aes
        seen.add(profile_id)
    history = ",".join(sorted(seen))
    if preferences.generic_unreal_profile_templates_seen != history:
        preferences.generic_unreal_profile_templates_seen = history
    if not preferences.generic_unreal_profiles_initialized:
        preferences.generic_unreal_profiles_initialized = True
    for profile in profiles:
        _ensure_pbr_slot_matches(profile)
        _seed_default_pbr_slot_matches(profile)
    return profiles


def _generic_profile_editor_items(_operator, _context):
    """Return profile labels without mutating preferences during a UI draw."""
    global _GENERIC_PROFILE_EDITOR_ITEMS
    preferences = _addon_preferences()
    if preferences is None:
        _GENERIC_PROFILE_EDITOR_ITEMS = [
            ("fnaf_security_breach", "Five Nights at Freddy's: Security Breach", "", 0),
        ]
        return _GENERIC_PROFILE_EDITOR_ITEMS
    # Blender can ask an EnumProperty for its items while it is drawing a
    # popup.  Do not run the migration/default-profile helper here: it writes
    # preferences, and Blender rejects writes from that context.  ``invoke``
    # prepares the profiles before this menu is shown.
    profiles = preferences.generic_unreal_profiles
    _GENERIC_PROFILE_EDITOR_ITEMS = [
        (profile.profile_id, profile.name or strings.LABEL_UNNAMED_CUE4PARSE_PROFILE, "", index)
        for index, profile in enumerate(profiles)
    ] or [("", strings.LABEL_NO_PROFILES, strings.PREFERENCES_GENERIC_PROFILE_EDITOR_ITEMS, 0)]
    # Sort display labels without reordering profiles or their enum numbers.
    _GENERIC_PROFILE_EDITOR_ITEMS.sort(key=lambda item: (item[1].casefold(), item[0]))
    return _GENERIC_PROFILE_EDITOR_ITEMS


class SQEX_PG_generic_unreal_slot_match(PropertyGroup):
    """One potential Unreal texture parameter for a PBR slot."""

    slot: bpy.props.EnumProperty(items=_PBR_SLOT_ITEMS, options={"HIDDEN"})
    parameter: StringProperty(
        name=strings.LABEL_TEXTURE_PARAMETER,
        description=strings.PREFERENCES_SLOT_MATCH_PARAMETER,
        default="",
    )
    channel: bpy.props.EnumProperty(
        name=strings.LABEL_CHANNEL,
        items=_CHANNEL_ITEMS,
        default="R",
    )
    priority: bpy.props.IntProperty(default=0, options={"HIDDEN"})


class SQEX_PG_generic_unreal_hide_pattern(PropertyGroup):
    pattern: StringProperty(
        name=strings.LABEL_NAME_PATTERN,
        description=strings.MESSAGE_HIDE_OBJECTS_WHOSE_UASSET_ACTOR_OR_COMPONENT_NAME_MATCHES_THIS,
    )


class SQEX_PG_generic_unreal_profile(PropertyGroup):
    """A reusable CUE4Parse mount configuration for generic UE4 importers."""

    profile_id: StringProperty(options={"HIDDEN"})
    prune_material_textures: BoolProperty(
        name=strings.LABEL_PRUNE_MATERIAL_TEXTURES,
        description=strings.PREFERENCES_PRUNE_MATERIAL_TEXTURES,
        default=False,
    )
    name: StringProperty(
        name=strings.LABEL_PROFILE_NAME,
        description=strings.PREFERENCES_PROFILE_NAME,
        default="New CUE4Parse Profile",
    )
    game_path: StringProperty(
        name=strings.LABEL_GAME_PACKAGE_FOLDER,
        description=strings.PREFERENCES_PROFILE_GAME_PATH,
        subtype="DIR_PATH",
        default="",
    )
    game_version: bpy.props.EnumProperty(
        name=strings.LABEL_CUE4PARSE_GAME_VERSION,
        items=_generic_profile_game_version_items,
        default=0x041B0000,
        description=strings.PREFERENCES_PROFILE_GAME_VERSION,
    )
    usmap_path: StringProperty(
        name=strings.LABEL_MAPPINGS_USMAP,
        description=strings.PREFERENCES_PROFILE_USMAP_PATH,
        default="",
    )
    aes_key: StringProperty(
        name=strings.LABEL_AES_KEY,
        description=strings.PREFERENCES_PROFILE_AES_KEY,
        subtype="PASSWORD",
        default="",
    )
    aes_key_unmasked: StringProperty(
        name=strings.LABEL_AES_KEY,
        description=strings.PREFERENCES_PROFILE_AES_KEY,
        get=lambda self: self.aes_key,
        set=lambda self, value: setattr(self, "aes_key", value),
        options={"SKIP_SAVE"},
    )
    pbr_albedo_parameter: StringProperty(
        name=strings.LABEL_ALBEDO,
        description=strings.PREFERENCES_PROFILE_PBR_ALBEDO_PARAMETER,
        default="",
    )
    pbr_normal_parameter: StringProperty(
        name=strings.LABEL_NORMAL,
        description=strings.PREFERENCES_PROFILE_PBR_NORMAL_PARAMETER,
        default="",
    )
    pbr_metalness_parameter: StringProperty(
        name=strings.LABEL_METALNESS,
        description=strings.PREFERENCES_PROFILE_PBR_METALNESS_PARAMETER,
        default="",
    )
    pbr_metalness_channel: bpy.props.EnumProperty(
        name=strings.LABEL_CHANNEL,
        items=_CHANNEL_ITEMS,
        default="R",
    )
    pbr_roughness_parameter: StringProperty(
        name=strings.LABEL_ROUGHNESS,
        description=strings.PREFERENCES_PROFILE_PBR_ROUGHNESS_PARAMETER,
        default="",
    )
    pbr_roughness_channel: bpy.props.EnumProperty(
        name=strings.LABEL_CHANNEL,
        items=_CHANNEL_ITEMS,
        default="R",
    )
    pbr_alpha_parameter: StringProperty(
        name=strings.LABEL_ALPHA,
        description=strings.PREFERENCES_PROFILE_PBR_ALPHA_PARAMETER,
        default="",
    )
    pbr_alpha_channel: bpy.props.EnumProperty(
        name=strings.LABEL_CHANNEL,
        items=_CHANNEL_ITEMS,
        default="A",
    )
    hidden_object_patterns: CollectionProperty(type=SQEX_PG_generic_unreal_hide_pattern)

    pbr_slot_matches: CollectionProperty(type=SQEX_PG_generic_unreal_slot_match)
    pbr_slot_matches_initialized: BoolProperty(default=False, options={"HIDDEN"})
    pbr_slot_match_channels_initialized: BoolProperty(default=False, options={"HIDDEN"})


class SQEX_OT_add_generic_unreal_profile(Operator):
    bl_idname = "preferences.sqex_add_generic_unreal_profile"
    bl_label = strings.LABEL_ADD_CUE4PARSE_PROFILE
    bl_options = {"INTERNAL"}

    def execute(self, _context):
        preferences = _addon_preferences()
        if preferences is None:
            return {"CANCELLED"}
        profiles = ensure_generic_unreal_profiles(preferences)
        profile = profiles.add()
        profile.profile_id = _new_generic_profile_id(profiles)
        profile.name = "New CUE4Parse Profile"
        profile.game_version = "GAME_UE4_27"
        preferences.generic_unreal_active_profile = profile.profile_id
        return {"FINISHED"}


class SQEX_OT_remove_generic_unreal_profile(Operator):
    bl_idname = "preferences.sqex_remove_generic_unreal_profile"
    bl_label = strings.LABEL_REMOVE_CUE4PARSE_PROFILE
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})

    def execute(self, _context):
        preferences = _addon_preferences()
        if preferences is None:
            return {"CANCELLED"}
        profiles = ensure_generic_unreal_profiles(preferences)
        for index, profile in enumerate(profiles):
            if profile.profile_id == self.profile_id:
                from ..formats.unreal_mesh import profile_test
                profile_test.cancel(self.profile_id)
                profiles.remove(index)
                preferences.generic_unreal_active_profile = (
                    profiles[min(index, len(profiles) - 1)].profile_id if profiles else ""
                )
                return {"FINISHED"}
        return {"CANCELLED"}


def _generic_profile_by_id(preferences, profile_id):
    profiles = ensure_generic_unreal_profiles(preferences)
    return next((profile for profile in profiles if profile.profile_id == profile_id), None)


class SQEX_OT_reset_generic_unreal_profile(Operator):
    bl_idname = "preferences.sqex_reset_generic_unreal_profile"
    bl_label = strings.LABEL_RESET_PROFILE_TO_TEMPLATE
    bl_description = strings.PREFERENCES_RESET_GENERIC_PROFILE
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})

    def execute(self, _context):
        template = next((item for item in _DEFAULT_GENERIC_UNREAL_PROFILES if item[0] == self.profile_id), None)
        preferences = _addon_preferences()
        profile = _generic_profile_by_id(preferences, self.profile_id) if preferences else None
        if template is None or profile is None:
            self.report({"WARNING"}, strings.MESSAGE_THIS_PROFILE_HAS_NO_AVAILABLE_SHIPPED_TEMPLATE)
            return {"CANCELLED"}
        from ..formats.unreal_mesh import profile_test

        profile_test.cancel(self.profile_id)
        _apply_generic_profile_template(profile, template)
        return {"FINISHED"}


class SQEX_OT_edit_generic_unreal_hide_pattern(Operator):
    bl_idname = "preferences.sqex_edit_generic_unreal_hide_pattern"
    bl_label = strings.LABEL_EDIT_DEFAULT_HIDE_PATTERNS
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})
    pattern_index: bpy.props.IntProperty(default=-1, options={"HIDDEN"})

    def execute(self, _context):
        preferences = _addon_preferences()
        profile = _generic_profile_by_id(preferences, self.profile_id) if preferences else None
        if profile is None:
            return {"CANCELLED"}
        if self.pattern_index == -1:
            profile.hidden_object_patterns.add()
        elif 0 <= self.pattern_index < len(profile.hidden_object_patterns):
            profile.hidden_object_patterns.remove(self.pattern_index)
        else:
            return {"CANCELLED"}
        return {"FINISHED"}


class SQEX_OT_add_generic_unreal_pbr_slot_match(Operator):
    bl_idname = "preferences.sqex_add_generic_unreal_pbr_slot_match"
    bl_label = strings.LABEL_ADD_PBR_SLOT_MATCH
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})
    slot: bpy.props.EnumProperty(items=_PBR_SLOT_ITEMS, options={"HIDDEN"})

    def execute(self, _context):
        preferences = _addon_preferences()
        if preferences is None:
            return {"CANCELLED"}
        profile = _generic_profile_by_id(preferences, self.profile_id) if self.profile_id else preferences
        if profile is None:
            return {"CANCELLED"}
        priority = max(
            (match.priority for match in profile.pbr_slot_matches if match.slot == self.slot),
            default=-1,
        )
        match = profile.pbr_slot_matches.add()
        match.slot = self.slot
        match.channel = "A" if self.slot == "alpha" else "R"
        match.priority = priority + 1
        return {"FINISHED"}


class SQEX_OT_remove_generic_unreal_pbr_slot_match(Operator):
    bl_idname = "preferences.sqex_remove_generic_unreal_pbr_slot_match"
    bl_label = strings.LABEL_REMOVE_PBR_SLOT_MATCH
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})
    slot: bpy.props.EnumProperty(items=_PBR_SLOT_ITEMS, options={"HIDDEN"})
    match_index: bpy.props.IntProperty(options={"HIDDEN"})

    def execute(self, _context):
        preferences = _addon_preferences()
        if preferences is None:
            return {"CANCELLED"}
        profile = _generic_profile_by_id(preferences, self.profile_id) if self.profile_id else preferences
        if (
            profile is None
            or not 0 <= self.match_index < len(profile.pbr_slot_matches)
            or profile.pbr_slot_matches[self.match_index].slot != self.slot
        ):
            return {"CANCELLED"}
        profile.pbr_slot_matches.remove(self.match_index)
        return {"FINISHED"}


class SQEX_OT_move_generic_unreal_pbr_slot_match(Operator):
    bl_idname = "preferences.sqex_move_generic_unreal_pbr_slot_match"
    bl_label = strings.LABEL_MOVE_PBR_SLOT_MATCH
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})
    slot: bpy.props.EnumProperty(items=_PBR_SLOT_ITEMS, options={"HIDDEN"})
    match_index: bpy.props.IntProperty(options={"HIDDEN"})
    direction: bpy.props.IntProperty(options={"HIDDEN"})

    def execute(self, _context):
        preferences = _addon_preferences()
        if preferences is None:
            return {"CANCELLED"}
        profile = _generic_profile_by_id(preferences, self.profile_id) if self.profile_id else preferences
        if profile is None:
            return {"CANCELLED"}
        indexes = _slot_match_indexes(profile, self.slot)
        if self.match_index not in indexes:
            return {"CANCELLED"}
        position = indexes.index(self.match_index)
        destination = position + self.direction
        if not 0 <= destination < len(indexes):
            return {"CANCELLED"}
        current = profile.pbr_slot_matches[indexes[position]]
        other = profile.pbr_slot_matches[indexes[destination]]
        current.priority, other.priority = other.priority, current.priority
        return {"FINISHED"}


def _draw_pbr_channel_buttons(layout, match):
    """Draw compact, explicitly labelled R/G/B/A enum buttons."""
    row = layout.row(align=True)
    for channel in ("R", "G", "B", "A"):
        row.prop_enum(match, "channel", channel, text=channel)


def _draw_pbr_slot_matches(layout, profile, slot, *, profile_id=None):
    """Draw an ordered, editable match list for one conventional PBR slot."""
    profile_id = profile.profile_id if profile_id is None else profile_id
    slot_box = layout.box()
    header = slot_box.row(align=True)
    header.label(text=strings.LABEL_MATCHES.format(value=(_PBR_SLOT_LABELS[slot])))
    add = header.operator(
        SQEX_OT_add_generic_unreal_pbr_slot_match.bl_idname,
        text="",
        icon="ADD",
    )
    add.profile_id = profile_id
    add.slot = slot

    indexes = _slot_match_indexes(profile, slot)
    if not indexes:
        slot_box.label(text=strings.LABEL_NO_PARAMETER_NAMES_CONFIGURED, icon="INFO")
    for position, match_index in enumerate(indexes):
        match = profile.pbr_slot_matches[match_index]
        row = slot_box.row(align=True)
        row.label(text=strings.LABEL_TEXT.format(value=(position + 1)))
        row.prop(match, "parameter", text="")
        if slot in _PBR_SCALAR_SLOTS:
            _draw_pbr_channel_buttons(row, match)
        move_up_row = row.row(align=True)
        move_up_row.enabled = position > 0
        move_up = move_up_row.operator(
            SQEX_OT_move_generic_unreal_pbr_slot_match.bl_idname,
            text="",
            icon="TRIA_UP",
        )
        move_up.direction = -1
        move_up.profile_id = profile_id
        move_up.slot = slot
        move_up.match_index = match_index
        move_down_row = row.row(align=True)
        move_down_row.enabled = position < len(indexes) - 1
        move_down = move_down_row.operator(
            SQEX_OT_move_generic_unreal_pbr_slot_match.bl_idname,
            text="",
            icon="TRIA_DOWN",
        )
        move_down.direction = 1
        move_down.profile_id = profile_id
        move_down.slot = slot
        move_down.match_index = match_index
        remove = row.operator(
            SQEX_OT_remove_generic_unreal_pbr_slot_match.bl_idname,
            text="",
            icon="X",
        )
        remove.profile_id = profile_id
        remove.slot = slot
        remove.match_index = match_index


class SQEX_OT_test_generic_unreal_profile(Operator):
    bl_idname = "preferences.sqex_test_generic_unreal_profile"
    bl_label = strings.LABEL_TEST_PROFILE
    bl_description = strings.PREFERENCES_TEST_GENERIC_PROFILE
    bl_options = {"INTERNAL"}

    profile_id: StringProperty(options={"HIDDEN"})

    def execute(self, _context):
        from ..formats.unreal_mesh import profile_test

        if profile_test.running(self.profile_id):
            profile_test.cancel(self.profile_id)
            return {"FINISHED"}
        preferences = _addon_preferences()
        profile = _generic_profile_by_id(preferences, self.profile_id) if preferences else None
        if profile is None:
            self.report({"ERROR"}, strings.MESSAGE_THE_SELECTED_PROFILE_IS_NO_LONGER_AVAILABLE)
            return {"CANCELLED"}
        try:
            profile_test.start(preferences, profile)
        except (ValueError, OSError) as error:
            self.report({"ERROR"}, str(error))
            return {"CANCELLED"}
        return {"FINISHED"}


class SQEX_OT_edit_generic_unreal_profiles(Operator):
    """Edit one reusable generic Unreal CUE4Parse profile at a time."""

    bl_idname = "preferences.sqex_edit_generic_unreal_profiles"
    bl_label = strings.LABEL_GENERIC_UNREAL_CUE4PARSE_PROFILES

    profile_id: bpy.props.EnumProperty(
        name=strings.LABEL_PROFILE,
        items=_generic_profile_editor_items,
        default=0,
    )
    show_aes_key: BoolProperty(
        name=strings.LABEL_REVEAL_AES_KEY,
        description=strings.MESSAGE_SHOW_OR_HIDE_THE_AES_KEY_IN_THIS_EDITOR,
        default=False,
        options={"SKIP_SAVE"},
    )

    def invoke(self, context, _event):
        self.show_aes_key = False
        preferences = _addon_preferences()
        profiles = ensure_generic_unreal_profiles(preferences)
        if not profiles:
            return {"CANCELLED"}
        active_profile = preferences.generic_unreal_active_profile
        self.profile_id = next(
            (profile.profile_id for profile in profiles if profile.profile_id == active_profile),
            profiles[0].profile_id,
        )
        return context.window_manager.invoke_props_dialog(self, width=760)

    def draw(self, _context):
        layout = self.layout
        preferences = _addon_preferences()
        # Keep this method read-only. Blender suppresses the rest of a
        # dialog's layout if an operator mutates preferences while drawing.
        profiles = preferences.generic_unreal_profiles if preferences else ()
        if not profiles:
            layout.label(text=strings.LABEL_ADD_A_PROFILE_TO_BEGIN, icon="INFO")
            return
        profile = next(
            (item for item in profiles if item.profile_id == self.profile_id),
            profiles[0],
        )
        selector = layout.row(align=True)
        selector.prop(self, "profile_id", text="")
        selector.operator(SQEX_OT_add_generic_unreal_profile.bl_idname, text="", icon="ADD")
        remove = selector.operator(
            SQEX_OT_remove_generic_unreal_profile.bl_idname,
            text="",
            icon="REMOVE",
        )
        remove.profile_id = profile.profile_id

        if any(item[0] == profile.profile_id for item in _DEFAULT_GENERIC_UNREAL_PROFILES):
            reset = layout.operator(SQEX_OT_reset_generic_unreal_profile.bl_idname,
                                    text=strings.LABEL_RESET_TO_TEMPLATE, icon="LOOP_BACK")
            reset.profile_id = profile.profile_id

        layout.prop(profile, "name")
        layout.prop(profile, "game_path")
        layout.prop(profile, "game_version")
        _draw_usmap_path(layout, profile, "usmap_path", profile_id=profile.profile_id)
        # Keep the not-applicable marker readable and editable.
        aes_row = layout.row(align=True)
        aes_row.prop(profile, "aes_key_unmasked" if self.show_aes_key or profile.aes_key.strip().casefold() == "n/a" else "aes_key")
        aes_row.prop(self, "show_aes_key", text="", icon="HIDE_OFF" if self.show_aes_key else "HIDE_ON", toggle=True)

        from ..formats.unreal_mesh import profile_test

        testing = profile_test.running(profile.profile_id)
        test = layout.operator(
            SQEX_OT_test_generic_unreal_profile.bl_idname,
            text=strings.LABEL_CANCEL_PROFILE_TEST if testing else strings.LABEL_TEST_PROFILE_SKELETAL_MESH,
            icon="CANCEL" if testing else "VIEWZOOM",
        )
        test.profile_id = profile.profile_id
        if testing:
            layout.label(text=strings.LABEL_SEARCHING_PACKAGES_FOR_A_READABLE_SKELETAL_MESH, icon="TIME")
        previous = profile_test.RESULTS.get(profile.profile_id)
        if previous:
            if previous[0] == profile_test.configuration(preferences, profile)[2]:
                profile_test.draw_result(layout, previous[1])
            else:
                layout.label(text=strings.LABEL_PROFILE_SETTINGS_CHANGED_RUN_THE_TEST_AGAIN, icon="INFO")

        filtering = layout.box()
        header = filtering.row(align=True)
        header.label(text=strings.LABEL_HIDE_OBJECTS_BY_DEFAULT, icon="HIDE_ON")
        add = header.operator(SQEX_OT_edit_generic_unreal_hide_pattern.bl_idname, text="", icon="ADD")
        add.profile_id = profile.profile_id
        filtering.label(text=strings.LABEL_MATCH_UASSET_ACTOR_OR_COMPONENT_NAMES_AND_WILDCARDS)
        filtering.label(text=strings.LABEL_CASE_INSENSITIVE_APPLIED_ON_IMPORT_TO_VIEWPORT_AND_RENDER)
        for index, item in enumerate(profile.hidden_object_patterns):
            row = filtering.row(align=True)
            row.prop(item, "pattern", text="")
            remove = row.operator(SQEX_OT_edit_generic_unreal_hide_pattern.bl_idname, text="", icon="X")
            remove.profile_id = profile.profile_id
            remove.pattern_index = index

        mapping_box = layout.box()
        mapping_box.label(text=strings.LABEL_PBR_SLOT_MAPPING)
        mapping_box.label(
            text=strings.LABEL_THE_FIRST_CONFIGURED_NAME_FOUND_IN_A_MATERIAL_WINS_USE_ARROWS,
            icon="INFO",
        )
        mapping_box.label(text=strings.LABEL_USE_FOR_ANY_CHARACTERS_E_G_BASECOLOR_OR_NORMAL_CASE_INSENSITIV)
        mapping_box.prop(profile, "prune_material_textures")
        _draw_pbr_slot_matches(mapping_box, profile, "albedo")
        _draw_pbr_slot_matches(mapping_box, profile, "normal")
        _draw_pbr_slot_matches(mapping_box, profile, "metalness")
        _draw_pbr_slot_matches(mapping_box, profile, "roughness")
        _draw_pbr_slot_matches(mapping_box, profile, "alpha")
        _draw_pbr_slot_matches(mapping_box, profile, "emission")

        fallback_box = layout.box()
        fallback_box.prop(preferences, "show_generic_pbr_fallback", text=strings.LABEL_GENERIC_PBR_FALLBACK,
                          icon="TRIA_DOWN" if preferences.show_generic_pbr_fallback else "TRIA_RIGHT", emboss=False)
        if preferences.show_generic_pbr_fallback:
            fallback_box.label(text=strings.LABEL_GENERIC_PBR_FALLBACK_HELP, icon="INFO")
            fallback_box.label(text=strings.LABEL_GENERIC_PBR_FALLBACK_NAMES)
            for slot in ("albedo", "normal", "metalness", "roughness", "alpha", "emission"):
                _draw_pbr_slot_matches(fallback_box, preferences, slot, profile_id="")

    def execute(self, _context):
        """Remember the selected profile only after the dialog is confirmed."""
        preferences = _addon_preferences()
        if preferences is not None:
            preferences.generic_unreal_active_profile = self.profile_id
        return {"FINISHED"}


def _draw_game_path_settings(
    layout,
    preferences,
    profile: game_profiles.GameProfile,
    expanded_property: str,
):
    box = layout.box()
    header = box.row()
    expanded = getattr(preferences, expanded_property)
    header.prop(
        preferences,
        expanded_property,
        text=profile.label,
        icon="TRIA_DOWN" if expanded else "TRIA_RIGHT",
        emboss=False,
    )
    header.label(text=profile.engine_label, icon="PACKAGE")
    if not expanded:
        return box

    box.prop(preferences, profile.install_root_property)
    if profile.usmap_property:
        _draw_usmap_path(box, preferences, profile.usmap_property)
    else:
        box.label(
            text=strings.LABEL_USES_THE_BUILT_IN_PROFILE_NO_USMAP_IS_USED.format(engine_label=(profile.engine_label)),
            icon="INFO",
        )
    if profile.aes_key_property:
        box.prop(preferences, profile.aes_key_property)
    return box


class SQEX_ImportPreferences(AddonPreferences):
    """Persistent settings shared by all Square Enix game importers."""

    bl_idname = addon_package_name(__package__)

    show_remake_settings: BoolProperty(
        name=strings.LABEL_SHOW_REMAKE_INTERGRADE_SETTINGS,
        description=strings.PREFERENCES_SHOW_REMAKE_SETTINGS,
        default=False,
    )
    show_rebirth_settings: BoolProperty(
        name=strings.LABEL_SHOW_REBIRTH_SETTINGS,
        description=strings.PREFERENCES_SHOW_REBIRTH_SETTINGS,
        default=False,
    )
    show_crisis_core_settings: BoolProperty(
        name=strings.LABEL_SHOW_CRISIS_CORE_REUNION_SETTINGS,
        description=strings.PREFERENCES_SHOW_CRISIS_CORE_SETTINGS,
        default=False,
    )
    show_kingdom_hearts_iii_settings: BoolProperty(
        name=strings.LABEL_SHOW_KINGDOM_HEARTS_III_SETTINGS,
        description=strings.PREFERENCES_SHOW_KINGDOM_HEARTS_III_SETTINGS,
        default=False,
    )
    show_kingdom_hearts_0_2_settings: BoolProperty(
        name=strings.LABEL_SHOW_KINGDOM_HEARTS_0_2_SETTINGS,
        description=(
            strings.PREFERENCES_SHOW_KINGDOM_HEARTS_0_2_SETTINGS
        ),
        default=False,
    )
    oodle_dll: StringProperty(
        name=strings.LABEL_OODLE_DLL,
        description=strings.PREFERENCES_OODLE_DLL,
        subtype="FILE_PATH",
        default="",
    )
    pbr_slot_matches: CollectionProperty(type=SQEX_PG_generic_unreal_slot_match)
    show_generic_pbr_fallback: BoolProperty(default=False)
    generic_unreal_profiles: CollectionProperty(type=SQEX_PG_generic_unreal_profile)
    generic_unreal_profiles_initialized: BoolProperty(default=False, options={"HIDDEN"})
    generic_unreal_profile_templates_seen: StringProperty(default="", options={"HIDDEN"})
    generic_unreal_active_profile: StringProperty(default="", options={"HIDDEN"})
    texture_browser_last_game: StringProperty(default="NONE", options={"HIDDEN"})

    remake_install_root: StringProperty(
        name=strings.LABEL_REMAKE_INTERGRADE_INSTALL_FOLDER,
        description=strings.PREFERENCES_REMAKE_INSTALL_ROOT,
        subtype="DIR_PATH",
        default="",
    )
    remake_usmap_path: StringProperty(
        name=strings.LABEL_REMAKE_MAPPING_FILE,
        description=(
            strings.PREFERENCES_REMAKE_USMAP_PATH
        ),
        default=str(_detected_remake_usmap) if _detected_remake_usmap.is_file() else "",
    )
    remake_aes_key: StringProperty(
        name=strings.LABEL_REMAKE_AES_KEY,
        description=strings.PREFERENCES_REMAKE_AES_KEY,
        subtype="PASSWORD",
        default="",
    )
    rebirth_install_root: StringProperty(
        name=strings.LABEL_REBIRTH_INSTALL_FOLDER,
        description=strings.PREFERENCES_REBIRTH_INSTALL_ROOT,
        subtype="DIR_PATH",
        default="",
    )
    rebirth_usmap_path: StringProperty(
        name=strings.LABEL_REBIRTH_MAPPING_FILE,
        description=strings.PREFERENCES_REBIRTH_USMAP_PATH,
        default="",
    )
    rebirth_import_auto_gen_collision: BoolProperty(
        name=strings.LABEL_IMPORT_AUTOGENCOLLISION_MAPS,
        description=strings.PREFERENCES_REBIRTH_IMPORT_AUTO_GEN_COLLISION,
        default=False,
    )
    rebirth_import_collision_geometry: BoolProperty(
        name=strings.LABEL_IMPORT_COOKED_COLLISION_GEOMETRY,
        description=strings.PREFERENCES_REBIRTH_IMPORT_COLLISION_GEOMETRY,
        default=True,
    )
    rebirth_import_all_material_switches: BoolProperty(
        name=strings.LABEL_ALWAYS_IMPORT_ALL_MATERIAL_SWITCHES,
        description=strings.PREFERENCES_REBIRTH_IMPORT_ALL_MATERIAL_SWITCHES,
        default=False,
    )
    rebirth_replace_empty_image_textures: BoolProperty(
        name=strings.LABEL_REPLACE_EMPTY_IMAGE_TEXTURES_WITH_COLOR_CONSTANTS,
        description=strings.PREFERENCES_REBIRTH_REPLACE_EMPTY_IMAGE_TEXTURES,
        default=False,
    )
    crisis_core_install_root: StringProperty(
        name=strings.LABEL_CRISIS_CORE_REUNION_INSTALL_FOLDER,
        description=strings.PREFERENCES_CRISIS_CORE_INSTALL_ROOT,
        subtype="DIR_PATH",
        default="",
    )
    crisis_core_usmap_path: StringProperty(
        name=strings.LABEL_CRISIS_CORE_MAPPING_FILE,
        description=strings.PREFERENCES_CRISIS_CORE_USMAP_PATH,
        default=(
            str(_detected_crisis_core_usmap)
            if _detected_crisis_core_usmap.is_file()
            else ""
        ),
    )
    kingdom_hearts_iii_install_root: StringProperty(
        name=strings.LABEL_KINGDOM_HEARTS_III_GAME_FOLDER,
        description=strings.PREFERENCES_KINGDOM_HEARTS_III_INSTALL_ROOT,
        subtype="DIR_PATH",
        default="",
    )
    kingdom_hearts_iii_aes_key: StringProperty(
        name=strings.LABEL_AES_KEY,
        description=strings.PREFERENCES_KINGDOM_HEARTS_III_AES_KEY,
        subtype="PASSWORD",
        default="",
    )
    kingdom_hearts_0_2_install_root: StringProperty(
        name=strings.LABEL_KINGDOM_HEARTS_0_2_GAME_FOLDER,
        description=strings.PREFERENCES_KINGDOM_HEARTS_0_2_INSTALL_ROOT,
        subtype="DIR_PATH",
        default="",
    )
    kingdom_hearts_0_2_aes_key: StringProperty(
        name=strings.LABEL_AES_KEY,
        description=strings.PREFERENCES_KINGDOM_HEARTS_0_2_AES_KEY,
        subtype="PASSWORD",
        default="",
    )
    map_scale_factor: FloatProperty(
        name=strings.LABEL_MAP_SCALE,
        description=strings.PREFERENCES_MAP_SCALE_FACTOR,
        default=0.01,
        min=0.0001,
        max=100.0,
        soft_min=0.001,
        soft_max=10.0,
    )
    offset_mec_opposite_faces: BoolProperty(
        name=strings.LABEL_OFFSET_MEC_OPPOSITE_FACES,
        description=(
            strings.PREFERENCES_OFFSET_MEC_OPPOSITE_FACES
        ),
        default=True,
    )
    game_texture_root: StringProperty(
        name=strings.LABEL_TEXTURE_CONTENT_ROOT,
        description=strings.PREFERENCES_GAME_TEXTURE_ROOT,
        default="",
        subtype="DIR_PATH",
    )
    texture_extension: StringProperty(
        name=strings.LABEL_TEXTURE_EXTENSION_9FC2115F,
        description=strings.PREFERENCES_TEXTURE_EXTENSION,
        default="dds",
    )
    texture_match_by_filename: BoolProperty(
        name=strings.LABEL_MATCH_TEXTURES_BY_FILENAME_ONLY,
        description=(
            strings.PREFERENCES_TEXTURE_MATCH_BY_FILENAME
        ),
        default=False,
    )
    last_import_settings_json: StringProperty(
        name=strings.LABEL_LAST_IMPORT_SETTINGS,
        description=strings.PREFERENCES_LAST_IMPORT_SETTINGS_JSON,
        default="{}",
        options={"HIDDEN"},
    )

    def draw(self, _context):
        layout = self.layout
        # Default profiles and legacy settings are prepared when the add-on
        # registers.  Keep this draw method read-only so Blender can always
        # render its preference page and popup editor.
        layout.prop(self, "oodle_dll")

        _draw_game_path_settings(
            layout, self, remake_profile.PROFILE, "show_remake_settings"
        )
        rebirth_box = _draw_game_path_settings(
            layout, self, rebirth_profile.PROFILE, "show_rebirth_settings"
        )
        if self.show_rebirth_settings:
            rebirth_box.prop(self, "map_scale_factor")
            rebirth_box.prop(self, "offset_mec_opposite_faces")
            rebirth_box.prop(self, "rebirth_import_auto_gen_collision")
            collision_row = rebirth_box.row()
            collision_row.enabled = self.rebirth_import_auto_gen_collision
            collision_row.prop(self, "rebirth_import_collision_geometry")
            rebirth_box.prop(self, "rebirth_import_all_material_switches")
            rebirth_box.prop(self, "rebirth_replace_empty_image_textures")
        _draw_game_path_settings(
            layout, self, crisis_core_profile.PROFILE, "show_crisis_core_settings"
        )
        _draw_game_path_settings(
            layout,
            self,
            kingdom_hearts_iii_profile.PROFILE,
            "show_kingdom_hearts_iii_settings",
        )
        _draw_game_path_settings(
            layout,
            self,
            kingdom_hearts_0_2_profile.PROFILE,
            "show_kingdom_hearts_0_2_settings",
        )

        texture_box = layout.box()
        texture_box.label(text=strings.LABEL_REBIRTH_MASSIVE_ENVIRONMENT_TEXTURES_LOOSE_FILES_ONLY_IGNORE_F)
        texture_box.prop(self, "game_texture_root")
        row = texture_box.row()
        row.label(text=strings.LABEL_EXTENSION)
        row.prop(self, "texture_extension", text="")
        texture_box.prop(self, "texture_match_by_filename")
        from ..formats.mec import texture_hashes
        generating = texture_hashes.running()
        texture_box.operator(
            SQEX_OT_generate_rebirth_texture_hashes.bl_idname,
            text=strings.LABEL_CANCEL_HASH_GENERATION if generating else strings.LABEL_GENERATE_TEXTURE_HASH_LOOKUP,
            icon="CANCEL" if generating else "FILE_REFRESH",
        )
        texture_box.label(text=strings.LABEL_OPTIONAL_USES_THE_REBIRTH_GAME_FOLDER_MAPPINGS_AND_SHARED_OODL)
        if texture_hashes.STATUS:
            for line in textwrap.wrap(texture_hashes.STATUS, width=85):
                texture_box.label(text=line)
        elif texture_hashes.cache_path().is_file():
            texture_box.label(text=strings.LABEL_GENERATED_TEXTURE_LOOKUP_IS_AVAILABLE, icon="CHECKMARK")
        else:
            texture_box.label(text=strings.LABEL_NO_GENERATED_LOOKUP_DIRECT_PACKAGE_IMPORTS_DO_NOT_NEED_ONE, icon="INFO")

        layout.operator(
            SQEX_OT_edit_generic_unreal_profiles.bl_idname,
            text=strings.LABEL_EDIT_GENERIC_UNREAL_CUE4PARSE_PROFILES,
            icon="PREFERENCES",
        )


CLASSES = (
    SQEX_OT_select_usmap,
    SQEX_OT_generate_rebirth_texture_hashes,
    SQEX_PG_generic_unreal_slot_match,
    SQEX_PG_generic_unreal_hide_pattern,
    SQEX_PG_generic_unreal_profile,
    SQEX_OT_edit_generic_unreal_hide_pattern,
    SQEX_OT_add_generic_unreal_profile,
    SQEX_OT_remove_generic_unreal_profile,
    SQEX_OT_reset_generic_unreal_profile,
    SQEX_OT_add_generic_unreal_pbr_slot_match,
    SQEX_OT_remove_generic_unreal_pbr_slot_match,
    SQEX_OT_move_generic_unreal_pbr_slot_match,
    SQEX_OT_test_generic_unreal_profile,
    SQEX_OT_edit_generic_unreal_profiles,
    SQEX_ImportPreferences,
)
