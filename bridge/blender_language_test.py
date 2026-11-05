"""Run with Blender --background --factory-startup --python this_file.

Checks real RNA labels and descriptions, dynamic operators, generated
material/rig properties, and edited catalog reloads without game data.
"""

import importlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
from addon.language import strings


def check_registered_descriptions():
    # Registration needs no game or bridge process for this tooltip fixture.
    addon.generic_unreal_importer._VERSION_ITEMS[:] = [
        ("GAME_UE4_26", "UE4_26", "GAME_UE4_26", 0x041A0000),
        ("GAME_UE4_27", "UE4_27", "GAME_UE4_27", 0x041B0000),
        ("GAME_HogwartsLegacy", "HogwartsLegacy", "GAME_HogwartsLegacy", 0x041B0003),
    ]
    addon.generic_unreal_importer._VERSIONS_LOADED = True
    addon.register()
    rebirth = addon.game_packages
    def rna(cls):
        category, name = cls.bl_idname.split(".")
        return getattr(getattr(bpy.ops, category), name).get_rna_type()

    static = rna(rebirth.FF7R_REBIRTH_OT_import_static_mesh_game_packages)
    skeletal = rna(rebirth.FF7R_REBIRTH_OT_import_skeletal_mesh_game_packages)
    skeleton = rna(rebirth.FF7R_REBIRTH_OT_import_skeleton_game_packages)
    assert static.description == strings.REBIRTH_STATIC_MESH_DESCRIPTION
    assert static.properties["scale_factor"].name == strings.LABEL_SCALE
    assert static.properties["scale_factor"].description == strings.SHARED_SCALE_FACTOR
    for cls in (static, skeletal):
        prop = cls.properties["offset_opposite_faces"]
        assert prop.description == strings.SHARED_OFFSET_OPPOSITE_FACES
        assert prop.enum_items["BAKED"].description == strings.SHARED_OFFSET_FACES_BAKED
        assert prop.enum_items["BAKED"].name == strings.LABEL_BAKED
        assert prop.enum_items["BAKED"].identifier == "BAKED"
    assert skeletal.properties["attachment_sockets"].description == strings.SHARED_SKELETAL_ATTACHMENT_SOCKETS
    assert skeletal.properties["attachment_sockets"].name == strings.LABEL_ATTACHMENT_SOCKETS
    assert skeleton.properties["attachment_sockets"].description == strings.REBIRTH_SKELETAL_MESH_ATTACHMENT_SOCKETS
    remake = rna(addon.remake_static_mesh.FF7R_REMAKE_OT_import_static_mesh_game_packages)
    assert "Remake" in remake.description
    assert "{definition_" not in remake.description

    # Inapplicable legacy properties stay hidden; shared UE4 properties have
    # the same tooltip in the generic importer and every title.
    generic = rna(addon.generic_unreal_importer.SQEX_OT_import_generic_unreal_skeletal_mesh)
    assert generic.properties["import_kdi"].is_hidden
    assert generic.properties["attachment_sockets"].description == strings.SHARED_SKELETAL_ATTACHMENT_SOCKETS
    assert rna(addon.ui_preferences.SQEX_OT_reset_generic_unreal_profile).description == strings.PREFERENCES_RESET_GENERIC_PROFILE

    # Labels edited in the catalog flow into properties made by the shared
    # factory, without changing the stable property identifier.
    from addon.formats.ue_map import package_importer
    original = strings.LABEL_IMPORT_MODELS
    try:
        strings.LABEL_IMPORT_MODELS = "Translated model option"
        prop = package_importer.map_properties()["import_models"]
        assert prop.keywords["name"] == "Translated model option"
    finally:
        strings.LABEL_IMPORT_MODELS = original


def check_generated_properties():
    # Material builders are loaded by file path, rather than normal imports.
    masters, _variant, _truth = addon.rmi_surface._module_set()
    for profile, builder in masters.items():
        material = bpy.data.materials.new("TooltipFixture_" + profile)
        builder._ensure_props(material)
        assert material.id_properties_ui("Shading Model").as_dict()["description"] == (
            strings.MATERIALS_SHADING_MODEL
        )
        name, members, _default = builder.SWITCH_CONTROLS[0]
        expected = (strings.MATERIALS_STATIC_SWITCH if len(members) == 1 else
                    strings.MATERIALS_GROUPED_STATIC_SWITCH_PREFIX + " + ".join(members))
        assert material.id_properties_ui(name).as_dict()["description"] == expected
        bpy.data.materials.remove(material)

    obj = bpy.data.objects.new("TooltipRigFixture", None)
    addon.mouth_rig._property(obj, "influence", 1.0, strings.SCENE_TOOLS_INFLUENCE)
    assert obj.id_properties_ui("influence").as_dict()["description"] == (
        strings.SCENE_TOOLS_INFLUENCE
    )
    bpy.data.objects.remove(obj)


def check_translated_browser_preview():
    # The preview state is both displayed and checked before a request. A
    # translated value must still let the asynchronous preview proceed.
    browser = addon.ui_texture_browser
    requests = []
    session = SimpleNamespace(pending=None, ready=True, poll=lambda: None,
                              send=lambda *args, **kwargs: requests.append((args, kwargs)))
    entry = SimpleNamespace(object_path="/Game/Texture", virtual_path="Game/Texture.uasset")
    node = SimpleNamespace(game_key="fixture", show_preview=True, browser_entries=[entry])
    state = browser.BrowserState(node, game_key="fixture", session=session, indexed=True,
                                 displayed_revision=0, browse_revision=0,
                                 preview_key=entry.object_path, preview_due=0, touched=time.monotonic())
    old_text, old_choices = strings.MESSAGE_LOADING_PREVIEW, browser.game_choices
    try:
        strings.MESSAGE_LOADING_PREVIEW = "Translated preview status"
        state.preview_message = strings.MESSAGE_LOADING_PREVIEW
        browser.game_choices = lambda *_args: [("fixture", "Fixture")]
        browser._advance(state)
        assert requests and requests[0][1]["action"] == "preview"
    finally:
        strings.MESSAGE_LOADING_PREVIEW = old_text
        browser.game_choices = old_choices


def check_translated_bridge_error():
    from addon.formats.unreal_package.session import BridgeRequestError, PackageAssetSession

    bridge = importlib.import_module("addon.language.bridge_messages")
    original_message = "SkeletalMesh has no importable conventional LOD."
    original_translation = bridge.BRIDGE_EXACT_MESSAGES[original_message]
    old_objects, old_collections = set(bpy.data.objects), set(bpy.data.collections)
    try:
        bridge.BRIDGE_EXACT_MESSAGES[original_message] = "Translated missing geometry"
        session = object.__new__(PackageAssetSession)
        session.process = SimpleNamespace(
            poll=lambda: None, stdin=io.StringIO(),
            stdout=io.StringIO(json.dumps({"ok": False, "error": original_message}) + "\n"),
        )
        try:
            session._request({"action": "fixture"}, report_errors=False)
        except BridgeRequestError as caught:
            error = caught
        else:
            raise AssertionError("Bridge failure did not raise a BridgeRequestError")
        assert str(error) == "Translated missing geometry"
        assert error.bridge_message == original_message

        def unavailable(_path):
            raise error

        entry = {
            "Type": "SkeletalMeshComponent", "Name": "LanguageFixture",
            "Properties": {"SkeletalMesh": {"ObjectPath": "/Game/Test/NoLod.NoLod"}},
        }
        _created, missing = addon.map_import.import_map_entries(
            [entry], "LanguageFixture.umap", 1.0, 1.0, skeletal_mesh_resolver=unavailable,
            game_features=False, import_lights=False, import_landscapes=False,
        )
        assert not missing, "A translated bridge error changed how the missing LOD was classified"
    finally:
        bridge.BRIDGE_EXACT_MESSAGES[original_message] = original_translation
        for obj in set(bpy.data.objects) - old_objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for collection in set(bpy.data.collections) - old_collections:
            bpy.data.collections.remove(collection)


def check_translated_asset_status():
    from addon.formats.ue_map import arrows

    original = strings.MESSAGE_ASSET_ARROW_STATUS
    root = display = None
    try:
        strings.MESSAGE_ASSET_ARROW_STATUS = "Translated arrow status"
        root, display = arrows.create_arrow("LanguageArrow", {}, bpy.context.scene.collection)
        assert root.name == "LanguageArrow"
        assert root["ue_arrow_display_status"] == "Translated arrow status"
    finally:
        strings.MESSAGE_ASSET_ARROW_STATUS = original
        for obj in (display, root):
            if obj is not None:
                bpy.data.objects.remove(obj, do_unlink=True)


def check_catalog_reload():
    # A different package name models installed extensions without importing bpy.
    # Work on a temporary copy so this never edits the user's language files.
    package = "tooltip_fixture_language"
    with tempfile.TemporaryDirectory(prefix="talisman-language-") as directory:
        destination = Path(directory) / package
        shutil.copytree(ROOT / "addon" / "language", destination,
                        ignore=shutil.ignore_patterns("__pycache__"))
        spec = importlib.util.spec_from_file_location(package, destination / "__init__.py")
        language = importlib.util.module_from_spec(spec)
        sys.modules[package] = language
        spec.loader.exec_module(language)
        master = importlib.import_module(package + ".strings")
        consumer = master
        category = destination / "tooltip_import.py"
        with category.open("a", encoding="utf-8") as output:
            output.write('\nSHARED_SCALE_FACTOR = "Edited translation fixture"\n')
        importlib.invalidate_caches()
        importlib.reload(master)
        assert consumer.SHARED_SCALE_FACTOR == "Edited translation fixture"
    for name in list(sys.modules):
        if name == package or name.startswith(package + "."):
            del sys.modules[name]


try:
    check_registered_descriptions()
    check_generated_properties()
    check_translated_browser_preview()
    check_translated_bridge_error()
    check_translated_asset_status()
    check_catalog_reload()
    importlib.reload(addon)
    check_registered_descriptions()
    check_generated_properties()
    print("LANGUAGE_PASS: labels, RNA, shared choices, materials, reload")
finally:
    addon.unregister()
