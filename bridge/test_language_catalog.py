"""Check language references and edits without requiring Blender or game data."""

import ast
import importlib
import importlib.util
from pathlib import Path
import shutil
import string
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "addon"


def load_language(name, directory):
    spec = importlib.util.spec_from_file_location(
        name, directory / "__init__.py", submodule_search_locations=[str(directory)]
    )
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    spec.loader.exec_module(package)
    return importlib.import_module(name + ".strings")


class LanguageCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_language("talisman_catalog_test", ADDON / "language")

    @classmethod
    def tearDownClass(cls):
        for name in list(sys.modules):
            if name == "talisman_catalog_test" or name.startswith("talisman_catalog_test."):
                del sys.modules[name]

    def test_references_and_named_format_fields_exist(self):
        formatter = string.Formatter()
        for path in ADDON.rglob("*.py"):
            if "language" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id == "strings"):
                    continue
                self.assertTrue(hasattr(self.catalog, node.attr), f"{path}:{node.lineno}: {node.attr}")
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "format" and isinstance(node.func.value, ast.Attribute)
                        and isinstance(node.func.value.value, ast.Name)
                        and node.func.value.value.id == "strings"):
                    continue
                template = getattr(self.catalog, node.func.value.attr)
                fields = {field.split(".")[0].split("[")[0]
                          for _, field, _, _ in formatter.parse(template) if field}
                supplied = {arg.arg for arg in node.keywords}
                if not node.args and None not in supplied:
                    self.assertLessEqual(fields, supplied, f"{path}:{node.lineno}: {template}")

    def test_interface_literals_use_the_catalog(self):
        for path in ADDON.rglob("*.py"):
            if "language" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

            def is_node_class(node):
                while node in parents:
                    node = parents[node]
                    if isinstance(node, ast.ClassDef):
                        bases = [ast.unparse(base) for base in node.bases]
                        return (("Node" in node.name or "Socket" in node.name
                                 or any("Node" in base or "Socket" in base for base in bases))
                                and not any("Operator" in base or "Menu" in base for base in bases))
                return False

            def check(value):
                if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value.strip():
                    self.fail(f"{path}:{value.lineno}: interface text is outside the language catalog")
                if isinstance(value, ast.JoinedStr):
                    self.fail(f"{path}:{value.lineno}: formatted interface text is outside the language catalog")

            for node in ast.walk(tree):
                if isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    if any(isinstance(target, ast.Name) and target.id == "bl_label" for target in targets):
                        if not is_node_class(node):
                            check(node.value)
                if isinstance(node, ast.Call):
                    func = node.func.id if isinstance(node.func, ast.Name) else (
                        node.func.attr if isinstance(node.func, ast.Attribute) else ""
                    )
                    for arg in node.keywords:
                        if ((func.endswith("Property") and arg.arg in {"name", "description"})
                                or (func in {"label", "operator", "menu", "prop", "_button", "_cell"}
                                    and arg.arg == "text")):
                            check(arg.value)
                    if func == "report":
                        index = 1 if isinstance(node.func, ast.Attribute) else 2
                        if len(node.args) > index:
                            check(node.args[index])

    def test_edited_labels_messages_and_bridge_text_reload(self):
        with tempfile.TemporaryDirectory(prefix="talisman-language-test-") as tmp:
            directory = Path(tmp) / "language"
            shutil.copytree(ADDON / "language", directory,
                            ignore=shutil.ignore_patterns("__pycache__"))
            name = "edited_talisman_language"
            try:
                catalog = load_language(name, directory)
                with (directory / "labels.py").open("a", encoding="utf-8") as out:
                    out.write("\nLABEL_IMPORT_MODELS = 'Translated models'\n")
                with (directory / "messages.py").open("a", encoding="utf-8") as out:
                    out.write("\nMESSAGE_INVALID_GEOMETRY_STREAM_DESCRIPTOR = 'Stream: {name}'\n")
                with (directory / "bridge_messages.py").open("a", encoding="utf-8") as out:
                    out.write("\nBRIDGE_EXACT_MESSAGES['ACL clip has no samples or no bones.'] = 'Translated bridge error'\n")
                importlib.invalidate_caches()
                importlib.reload(catalog)
                self.assertEqual(catalog.LABEL_IMPORT_MODELS, "Translated models")
                self.assertEqual(catalog.MESSAGE_INVALID_GEOMETRY_STREAM_DESCRIPTOR.format(name="UV"), "Stream: UV")
                self.assertEqual(catalog.localize_bridge_message("ACL clip has no samples or no bones."),
                                 "Translated bridge error")
            finally:
                for module in list(sys.modules):
                    if module == name or module.startswith(name + "."):
                        del sys.modules[module]

    def test_formatted_bridge_message_and_unknown_error(self):
        bridge = importlib.import_module("talisman_catalog_test.bridge_messages")
        template = "Missing {value1} stream."
        original = bridge.BRIDGE_FORMAT_MESSAGES[template]
        texture_template = "{value1} is generated by the running game and has no stored image pixels to import."
        original_texture = bridge.BRIDGE_FORMAT_MESSAGES[texture_template]
        try:
            bridge.BRIDGE_FORMAT_MESSAGES[template] = "Stream missing: {value1}"
            bridge.BRIDGE_FORMAT_MESSAGES[texture_template] = "Runtime texture: {value1}"
            self.assertEqual(self.catalog.localize_bridge_message("Missing normals stream."),
                             "Stream missing: normals")
            self.assertEqual(self.catalog.localize_bridge_message(
                "TextureRenderTarget2D is generated by the running game and has no stored image pixels to import."),
                "Runtime texture: TextureRenderTarget2D")
            self.assertEqual(self.catalog.localize_bridge_message("An external error"), "An external error")
        finally:
            bridge.BRIDGE_FORMAT_MESSAGES[template] = original
            bridge.BRIDGE_FORMAT_MESSAGES[texture_template] = original_texture

    def test_standalone_spline_fallback_matches_default_catalog(self):
        path = ADDON / "formats" / "ue_map" / "spline_deformation.py"
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        fallback = next(node for node in ast.walk(tree)
                        if isinstance(node, ast.ClassDef) and node.name == "_StandaloneLanguage")
        for node in fallback.body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                self.assertEqual(getattr(self.catalog, node.targets[0].id), ast.literal_eval(node.value))


if __name__ == "__main__":
    unittest.main()
