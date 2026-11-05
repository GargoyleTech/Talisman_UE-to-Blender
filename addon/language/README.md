# Editing Talisman's language

This folder contains the add-on's editable English interface text. A fork can
translate the values here without changing operator IDs, enum IDs, package paths,
or game data. There is no language selector yet: each fork supplies its own
edited catalog.

| File | Contents |
| --- | --- |
| `labels.py` | Menu items, property names, dropdown choices, and other interface labels |
| `messages.py` | Reports, validation errors, progress messages, and other interface text |
| `bridge_messages.py` | Display translations for known messages returned by the bundled game-asset bridge |
| `tooltip_import.py` | Mesh, skeleton, map, animation, sequence, terrain, and package import tooltips |
| `tooltip_preferences.py` | Preferences, game paths, profiles, and material mapping tooltips |
| `tooltip_kinedriver.py` | KineDriver import, graph, and viewport tooltips |
| `tooltip_scene_tools.py` | Object, Pose, Armature, and mouth control tooltips |
| `tooltip_texture_browser.py` | Texture browser and texture node tooltips |
| `tooltip_materials.py` | Generated RMI material property descriptions |
| `strings.py` | Catalog entry point used by the add-on; it reloads the files above |

## How to translate

1. Save a backup of this folder, then edit the quoted **values** in the relevant
   Python files using a UTF-8 text editor. Comments above catalog entries show
   where the text is used. The same entry may be shared by several controls.
2. Keep constant names, punctuation used by Python, and placeholders such as
   `{game_label}`, `{count:,}`, and `{value1}` intact. Placeholders may be
   reordered, but must retain their names and formatting. Keep any intentional
   leading or trailing spaces in message fragments.
3. In `bridge_messages.py`, the left-hand strings identify messages produced by
   the bridge; edit the right-hand strings only. Keep `{value1}`, `{value2}`,
   and `{detail}` placeholders when present. Unknown errors supplied by Blender,
   Windows, or third-party libraries are displayed as received.
4. Reload or restart the add-on after editing. Registered Blender properties are
   rebuilt on reload; descriptions stored in a `.blend` update when their
   material or rig setup runs again.

Some text is supplied by the user's game assets or their own profile names and
cannot be translated here. Node labels and datablock names intentionally remain
where they are. Blender reads extension listing metadata directly from
`blender_manifest.toml` (and legacy add-on metadata from `__init__.py`), so a
fork should edit those static metadata fields separately if desired. Do not
change the add-on version unless intentionally making a versioned release.
The standalone spline-deformation script includes English fallback text when
run outside the add-on; its installed version uses the catalog above.

When adding interface text, define it in this folder and access it through
`from ...language import strings` at the appropriate package depth. Keep enum
identifiers, saved-property keys, and bridge response keys separate from display
labels. The master catalog and its definitions can be imported without Blender.
