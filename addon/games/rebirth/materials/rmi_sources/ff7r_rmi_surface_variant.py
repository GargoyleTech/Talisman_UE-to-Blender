"""
FF7 Rebirth RMI_Surface -> per-variant Blender material.

Trims a master RMI_Surface material down to a single RMI_Surface_<variant>:
retires unused switch/enum/float controls, sets Shading Model, mutes unused
texture/UV sources and unreachable ladder rungs, or initializes switches in
place when keep_all_switches=True.

Important Blender bypass semantics for ShaderNodeMix:
- A linked -> A passes through; A unlinked, B linked -> B passes through.
- Therefore USE_<role> texture bypasses are never muted (their SW_ Value is
  zeroed instead), and _mute_ladder_mix() only mutes Mix nodes with both A
  and B linked. Selector comparator Math nodes stay unmuted so they don't pass
  raw selector values to Mix Factor.

Run: blender --background --factory-startup --python ff7r_rmi_surface_variant.py
(Set VARIANT, TARGET_MATERIAL, and MASTER_SCRIPT_PATH if running from a Text block.)
"""

import bpy
import difflib
import importlib.util
import json
import os
import re

# ---------------------------------------------------------------------------
# Edit these for your run.
# ---------------------------------------------------------------------------
VARIANT = "RMI_Surface_Standard_Coverage_Wide_Detail"

# None trims the active object's active material slot in place; set a material name to override.
TARGET_MATERIAL = None

# False trims TARGET_MATERIAL in place; True rebuilds the master and duplicates a new variant copy.
MAKE_COPY_FROM_MASTER = False

# Non-empty overrides __file__ (unreliable in Blender Text Editor buffers).
MASTER_SCRIPT_PATH = ""


def _script_dir():
    # Prefer MASTER_SCRIPT_PATH because Blender Text Editor resolves __file__ relative to the .blend.
    if MASTER_SCRIPT_PATH:
        return os.path.dirname(os.path.abspath(MASTER_SCRIPT_PATH))
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        pass
    raise RuntimeError(
        "Cannot locate this script's own directory (no __file__ -- likely "
        "running from an unsaved Blender Text Editor buffer). Set "
        "MASTER_SCRIPT_PATH at the top of ff7r_rmi_surface_variant.py to the "
        "full path of the matching surface, eye, or hair profile and re-run.")


def _master_source_name(switches):
    """Return the one profile capable of building this exact variant."""
    if "Eye_" in switches and "Hair_" in switches:
        raise ValueError("An RMI_Surface variant cannot enable both Eye_ and Hair_.")
    if "Eye_" in switches:
        return "ff7r_rmi_surface_eye.py"
    if "Hair_" in switches:
        return "ff7r_rmi_surface_hair.py"
    return "ff7r_rmi_surface.py"


def _load_master_module(script_dir, switches):
    """Import the matching profile builder for its tables only.

    The guarded sources never call build() during import, so loading them does
    not modify an existing material or any shared node group.  A manually set
    MASTER_SCRIPT_PATH remains an explicit override for research checkouts.
    """
    filename = _master_source_name(switches)
    path = MASTER_SCRIPT_PATH or os.path.join(script_dir, filename)
    if not os.path.isfile(path):
        raise RuntimeError("RMI profile source %r not found at %r" % (filename, path))
    spec = importlib.util.spec_from_file_location("ff7r_rmi_" + filename[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    unsupported = (set(switches) - set(getattr(mod, "ENGINE_ONLY_SWITCHES", ()))
                   - set(mod.KNOWN_SWITCHES))
    if unsupported:
        raise RuntimeError(
            "Profile %r cannot build this variant; unsupported switch(es): %s"
            % (getattr(mod, "PROFILE_NAME", filename), ", ".join(sorted(unsupported))))
    return mod


def _load_ground_truth(script_dir):
    candidates = [
        os.path.join(script_dir, "renderer_ground_truth.json"),
        os.path.normpath(os.path.join(script_dir, "..", "scripts",
                                      "renderer_ground_truth.json")),
    ]
    path = next((candidate for candidate in candidates
                 if os.path.isfile(candidate)), None)
    if path is None:
        raise RuntimeError(
            "Ground-truth switch table not found. Tried %s. This is the exact, "
            "current-build StaticSwitchParameters dump for all 104 "
            "RMI_Surface_* MaterialInstanceConstants -- see "
            "RMI_SURFACE_VARIANTS.md's opening section for where it comes "
            "from." % ", ".join(repr(candidate) for candidate in candidates))
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve_variant(name, table):
    full = name if name.startswith("RMI_Surface_") else "RMI_Surface_" + name
    if full in table:
        return full, set(table[full])
    close = difflib.get_close_matches(full, table.keys(), n=5)
    raise KeyError("Unknown RMI_Surface variant %r.%s"
                   % (full, ("\n  Closest matches:\n    " +
                             "\n    ".join(close)) if close else ""))


def shading_model_for(switches):
    """Mirrors ENUM_PROPS's "Shading Model" description in ff7r_rmi_surface.py:
    0 Standard | 1 Skin | 2 Subsurface Profile | 3 Hair | 4 Cloth | 5 Eye |
    6 Unlit. Priority order matches how the 104 variants are actually
    partitioned -- Eye_/Hair_/Skin_/Subsurface_/Fabric_/Unlit_ never combine
    with each other in the ground-truth table, so order only matters for the
    handful of variants (e.g. Ghost/Phantom, which also carry Standard_) that
    layer an unlit-family flag on top."""
    if "Eye_" in switches:
        return 5
    if "Hair_" in switches:
        return 3
    if "Skin_" in switches:
        return 1
    if "Subsurface_" in switches:
        return 2
    if "Fabric_" in switches:
        return 4
    if "Unlit_" in switches or "Ghost_" in switches or "Hologram_" in switches \
            or "Phantom_" in switches:
        return 6
    return 0


# ---------------------------------------------------------------------------
# Hand-mapped requirements -- see the module docstring for how these were
# derived from build().  `None` = core / always required, never muted, never
# removed.  A tuple = kept when ANY of those raw switch flags is in the
# variant's set.
# ---------------------------------------------------------------------------

DETAIL_FLAGS = ("Detail_", "DetailColor_", "DetailMetallic_", "DetailNormal_",
                "DetailRoughness_", "DetailOcclusion_", "Isotropy_")
# Surface connects Detail_ directly to the group's Enable. Keep the broad
# requirements here for shared eye/hair builders and role-specific controls;
# _mute() never bypasses these processing groups or their enable connections.

ENUM_REQUIRES = {
    "Shading Model": None,                                  # core selector
    "Coverage Mode": ("Coverage_",),                         # feeds cov "Mode"
    "Detail Blend": DETAIL_FLAGS,                            # feeds detail_mode
    "Vertex Expression Source": ("PositiveTransitionNormal_", "VertexExpressionBone_"),
    # build(): only consumer is trans "Source", and trans's own Enable is
    # PositiveTransitionNormal_ (cooccurs with VertexExpressionBone_).
}

FLOAT_REQUIRES = {
    "Object Fade": None,          # cov "Object Fade" -- always wired
    "Opacity Clip": None,         # cov "Clip" -- always wired
    "GBufferA.a": None,           # f0 "GBufferA.a" -- always wired
    "Eye Cornea Slope": ("Eye_",), "Eye Eta": ("Eye_",),
    "Eye Depth Const": ("Eye_",), "Eye Depth Falloff": ("Eye_",),
    "Eye Depth Scale": ("Eye_",), "Eye Mask Inner": ("Eye_",),
    "Eye Mask Outer": ("Eye_",), "Eye Limbal Offset": ("Eye_",),
    "Eye Limbal Softness": ("Eye_",), "Eye Limbal Aperture": ("Eye_",),
    "Eye Limbal Amount": ("Eye_",), "Pupil Dilation": ("Eye_",),
    "Hair Min VdotT": ("Hair_",), "Hair Dither Sign": ("Hair_",),
    "Hair Roughness Curvature": ("Hair_",), "Hair Anisotropic": ("Hair_",),
    "Hair Flow Influence": ("Hair_",), "Hair Specular F0": ("Hair_",),
    "Detail Normal Strength": DETAIL_FLAGS,  # feeds DetailLayer "Normal Strength"
    "Subsurface Scale": ("Subsurface_",),   # feeds smodel's SSS radius calc
    "Thickness": ("Subsurface_",),          # same calc, paired with the above
    "Sheen Roughness": ("Fabric_",),        # only meaningful when Cloth's
    "Sheen": ("Fabric_",),                  # Sheen Weight is nonzero (SM 4)
    "Isotropy": ("Isotropy_",),
    "Wetness": ("Wetness_", "WetnessTrickle_"),
    "DetailWetness": ("Wetness_", "WetnessTrickle_"),
    "Visibility": None,                     # global object-level fade concept
    "FilmStructure": ("Film_",),            # feeds film "Structure"
    "FilmThickness": ("Film_",),            # feeds film "Thickness"
    "ExtraColor": ("ExtraColor_",),
    "OxygenSaturation": ("Blood_",),        # feeds blood "Oxygen Saturation"
    "DetailMetallic": ("DetailColor_", "DetailMetallic_", "LayeredColor_"),
}

# node name (as created in build()) -> switches that keep it unmuted.
FEATURE_NODE_REQUIRES = {
    "Coverage": ("Coverage_",),
    "SegmentLayers": ("Segmented_",),
    "LayerBlend": ("Layered_",),
    "TransitionNormal": ("PositiveTransitionNormal_", "VertexExpressionBone_"),
    "N_Transition": ("PositiveTransitionNormal_", "VertexExpressionBone_"),
    "Film": ("Film_",),
    "DetailLayer": DETAIL_FLAGS,
    "N_Detail": DETAIL_FLAGS,
    "RNMWhenIsotropy": DETAIL_FLAGS,
    "EffectiveDetailBlend": DETAIL_FLAGS,
    "Blood": ("Blood_", "OxygenSaturation_"),
    "Emissive": ("Emissive_", "ExtraEmissive_", "ExternalEmissive_"),
}

FRAME_REQUIRES = {
    "FRAME_EyePath": ("Eye_",),
    "FRAME_HairPath": ("Hair_",),
}


def _is_active(flags, switches):
    return flags is None or any(f in switches for f in flags)


def _mute(node, muted):
    """Mute only source nodes that are provably unused.

    Blender's mute implementation is a bypass, not an "off" switch.  In
    particular, muting a Value/Math/Mix/group node that feeds a live graph can
    substitute a socket default and turn a downstream Mix factor on.  Variant
    switches are already made safe by their zero-valued Value nodes, so retain
    those processing nodes and only hide unused texture/UV sources.
    """
    if node is None:
        return False
    if node.bl_idname not in {"ShaderNodeTexImage", "ShaderNodeUVMap"}:
        return False
    try:
        node.mute = muted
        return bool(muted)
    except Exception:
        return False


# Mix nodes wired as a ladder rung: None = never muted; tuple = live when any flag is set.
LADDER_MIX_REQUIRES = {
    "BloodOverride": ("Blood_", "OxygenSaturation_"),
    "EmissionSum": ("Eye_", "IrisEmissive_"),
}

# ShaderNodeMix exposes per-data-type A/B sockets with the same UI name; resolve by identifier.
_MIX_AB = {
    "FLOAT": ("A_Float", "B_Float"),
    "VECTOR": ("A_Vector", "B_Vector"),
    "RGBA": ("A_Color", "B_Color"),
    "ROTATION": ("A_Rotation", "B_Rotation"),
}


def _mix_ab(node):
    """Return the active (A, B) input sockets for a Mix node's data_type."""
    ids = _MIX_AB.get(getattr(node, "data_type", ""))
    if ids is None:
        return None, None
    by_id = {s.identifier: s for s in node.inputs}
    return by_id.get(ids[0]), by_id.get(ids[1])


def _mute_ladder_mix(node, why):
    """Mute a ladder Mix rung only when both A and B are linked (so A passes through)."""
    if node is None or node.bl_idname != "ShaderNodeMix":
        return False
    a, b = _mix_ab(node)
    if a is None or b is None or not a.is_linked or not b.is_linked:
        return False
    try:
        node.mute = True
    except Exception:
        return False
    node.label = "%s  [bypassed: %s]" % (node.label or node.name, why)
    return True


def _menu_ladders(tree):
    """Group the nodes of each _menu() compare+Mix ladder by its menu name.

    _menu() emits "<menu>_selector", "<menu>_val<i>", "<menu>_eq<i>" and
    "<menu>_mix<i>" -- derived from the master's own naming rather than a
    hardcoded list of the three SM_* menus, so a menu added later is picked
    up without editing this file."""
    ladders = {}
    for node in tree.nodes:
        match = re.match(r"^(.*)_(val|mix|eq)(\d+)$", node.name)
        if match is None:
            continue
        ladders.setdefault(match.group(1), {}).setdefault(
            match.group(2), {})[int(match.group(3))] = node
    return {name: parts for name, parts in ladders.items()
            if "mix" in parts and "val" in parts}


def _selector_property(tree, menu_name):
    """Which material custom property drives this ladder's selector Value node.

    Read off the driver the master put there rather than assumed, so a menu
    keyed on something other than "Shading Model" is not mis-trimmed."""
    node = tree.nodes.get(menu_name + "_selector")
    anim = getattr(tree, "animation_data", None)
    if node is None or anim is None:
        return None
    path = 'nodes["%s"].outputs[0].default_value' % node.name
    for curve in anim.drivers:
        if curve.data_path != path:
            continue
        for var in curve.driver.variables:
            match = re.match(r'^\["(.+)"\]$', var.targets[0].data_path or "")
            if match:
                return match.group(1)
    return None


def _retire_property(mat, node, prop_name, stats):
    """Zero a retired control without muting the Value node that feeds it.

    A muted Value node can bypass its zero output and make a linked Mix factor
    evaluate as one.  Keeping the node live at zero is both the correct shader
    result and a reusable rule for every unavailable switch/enum/float.
    """
    if node is not None:
        try:
            node.outputs[0].driver_remove("default_value")
        except Exception:
            pass
        try:
            node.outputs[0].default_value = 0.0
        except Exception:
            pass
        if getattr(node, "bl_idname", "") == "ShaderNodeValue":
            node.label = (node.label or prop_name) + "  [disabled: 0]"
    if prop_name in mat:
        del mat[prop_name]
        stats["removed"].append(prop_name)


def get_target_material(target_name):
    if target_name:
        mat = bpy.data.materials.get(target_name)
        if mat is None:
            raise RuntimeError("TARGET_MATERIAL %r not found." % target_name)
        return mat
    obj = bpy.context.object
    if obj is None or obj.active_material is None:
        raise RuntimeError(
            "No TARGET_MATERIAL set and no active object/material slot to "
            "trim -- select the object (and material slot, in the "
            "Properties panel) you want to trim first, or set "
            "TARGET_MATERIAL at the top of this script.")
    return obj.active_material


def get_or_copy_master(master_mat_name, variant_full_name):
    master = bpy.data.materials.get(master_mat_name)
    if master is None:
        raise RuntimeError(
            "Master material %r not found even after (re)running "
            "the selected RMI profile builder -- something upstream failed."
            % master_mat_name)
    existing = bpy.data.materials.get(variant_full_name)
    if existing is not None:
        bpy.data.materials.remove(existing)   # always start from a clean copy
    variant_mat = master.copy()
    variant_mat.name = variant_full_name
    return variant_mat


def apply_variant(mat, master_mod, variant_full_name, switches, *, keep_all_switches=False):
    t = mat.node_tree
    stats = {"removed": [], "muted": 0, "kept_switches": 0, "ladder": 0}

    # 1. switch checkboxes ---------------------------------------------------
    for control, members, _default in master_mod.SWITCH_CONTROLS:
        node = t.nodes.get("SW_" + members[0])
        active = any(m in switches for m in members)
        if active or keep_all_switches:
            if control in mat:
                mat[control] = active
            _mute(node, False)
            if active:
                stats["kept_switches"] += 1
        else:
            _retire_property(mat, node, control, stats)

    # 2. enum selectors -------------------------------------------------
    for name, _d, _mn, _mx, _desc in master_mod.ENUM_PROPS:
        req = ENUM_REQUIRES.get(name)
        node = t.nodes.get("E_" + name.replace(" ", "_"))
        if not keep_all_switches and not _is_active(req, switches):
            _retire_property(mat, node, name, stats)
        elif name == "Shading Model" and name in mat:
            mat[name] = shading_model_for(switches)

    # Blender 5.2's Constant Menu cannot have a driver, but Python can set its
    # value.  It is the single source feeding every top-level routing switch
    # and the FF7R Shading Model group, so one dropdown remains in sync.
    model = shading_model_for(switches)
    model_name = master_mod.SHADING_MODELS[model]
    model_constant = t.nodes.get("E_Shading_Model")
    if model_constant is not None and model_constant.bl_idname == "FunctionNodeInputMenu":
        try:
            model_constant.value = model_name
        except (AttributeError, TypeError, ValueError):
            pass
    else:
        # Compatibility with materials generated by the brief intermediate
        # implementation that stored an independent default on each menu.
        for menu_name in ("SM_BaseColor", "SM_Normal", "SM_Roughness"):
            menu = t.nodes.get(menu_name)
            if menu is None or menu.bl_idname != master_mod.MENU_SWITCH_IDNAME:
                continue
            try:
                menu.inputs[0].default_value = model_name
            except (AttributeError, TypeError, ValueError):
                pass

    # 3. float parameters -------------------------------------------------
    for name, _d, _mn, _mx, _desc in master_mod.FLOAT_PROPS:
        req = FLOAT_REQUIRES.get(name)
        node = t.nodes.get("P_" + name.replace(" ", "_"))
        if not keep_all_switches and not _is_active(req, switches):
            _retire_property(mat, node, name, stats)

    mat["_RMI_Variant"] = variant_full_name
    mat["_RMI_Variant_Switches"] = sorted(switches)
    # Pick renderer settings once from the imported variant. Live checkbox
    # edits deliberately do not change the material's render method.
    refresh_alpha = getattr(master_mod, "refresh_hologram_alpha", None)
    if refresh_alpha is not None and refresh_alpha(mat):
        master_mod.configure_surface_render_settings(mat)
    if keep_all_switches:
        # Retaining checkboxes alone is insufficient: muted texture/UV
        # sources and bypassed feature rungs would still disable their paths.
        return stats

    # 4. texture roles: TEX_<role> / USE_<role> pairs ------------------------
    for role, sw in master_mod.SWITCH_FOR_ROLE.items():
        active = sw in switches
        # The texture image may be hidden when unused, but USE_<role> is the
        # live neutral/texture Mix. Muting it would bypass its neutral A input.
        for prefix in ("TEX_",):
            node = t.nodes.get(prefix + role)
            if node is not None:
                if _mute(node, not active):
                    stats["muted"] += 1

    # 5. named feature-group instances + their helper math nodes -------------
    for name, req in FEATURE_NODE_REQUIRES.items():
        node = t.nodes.get(name)
        if node is not None:
            active = _is_active(req, switches)
            if _mute(node, not active):
                stats["muted"] += 1
    for node in list(t.nodes):
        if node.name.startswith("DetailEnable"):
            active = _is_active(DETAIL_FLAGS, switches)
            if _mute(node, not active):
                stats["muted"] += 1

    # 6. whole alternate-shading-model frames (Eye / Hair) -------------------
    for node in list(t.nodes):
        parent = node.parent
        if parent is not None and parent.name in FRAME_REQUIRES:
            active = _is_active(FRAME_REQUIRES[parent.name], switches)
            if _mute(node, not active):
                stats["muted"] += 1

    # 7. UV coordinate sets: keep only the ones this variant actually reads.
    # CoordinateN_ is an engine-routing declaration, deliberately not a
    # Blender material control; ROLE_UV is the material's sole UV usage map.
    used_uv = set()
    for role, sw in master_mod.SWITCH_FOR_ROLE.items():
        if sw in switches:
            used_uv.add(master_mod.ROLE_UV.get(role, 0))
    for i in range(4):
        node = t.nodes.get("UV%d" % i)
        if node is not None:
            active = i in used_uv
            if _mute(node, not active):
                stats["muted"] += 1

    # 8. ladder rungs whose B input is unreachable -------------------------
    for name, req in LADDER_MIX_REQUIRES.items():
        if _is_active(req, switches):
            continue
        why = "no " + "/".join(req)
        if _mute_ladder_mix(t.nodes.get(name), why):
            stats["ladder"] += 1

    for menu, rungs in _menu_ladders(t).items():
        prop = _selector_property(t, menu)
        if prop == "Shading Model":
            reachable = model
        elif prop is None or prop not in mat:
            # Retired selector defaults to 0.
            reachable = 0
        else:
            continue
        for index, node in sorted(rungs.get("mix", {}).items()):
            if index == reachable:
                continue
            if _mute_ladder_mix(node, "selector is fixed at %d" % reachable):
                stats["ladder"] += 1
        # Keep _eq<i> unmuted (muting a Math node passes input 0 to Factor); _val<i> has B unlinked.

    return stats


def _out_of_scope_hit(item, switches):
    """OUT_OF_SCOPE entries are either an exact flag ("Deform_"), a family
    wildcard ("Gradient*_" meaning "any switch starting with Gradient"), or a
    plain descriptive string ("SM1 default") that isn't a flag at all."""
    if item.endswith("*_"):
        prefix = item[:-2]
        return sorted(s for s in switches if s.startswith(prefix))
    if item.endswith("_") and item in switches:
        return [item]
    return []


def report(mat, variant_full_name, switches, stats, master_mod):
    print("=" * 72)
    print("Trimmed %r for variant %r" % (mat.name, variant_full_name))
    print("  %d switches on, %d properties removed, %d nodes muted, "
          "%d ladder rung(s) bypassed"
          % (stats["kept_switches"], len(stats["removed"]), stats["muted"],
             stats["ladder"]))
    print("  Shading Model -> %d" % shading_model_for(switches))
    inert = {}
    for why, items in master_mod.OUT_OF_SCOPE.items():
        hit = []
        for item in items:
            hit.extend(_out_of_scope_hit(item, switches))
        if hit:
            inert[why] = sorted(set(hit))
    if inert:
        print("  This variant's own switches include flags not wired in this "
              "Blender port (harmless -- they were already inert on the "
              "master material too):")
        for why, items in inert.items():
            print("     %s: %s" % (why, ", ".join(items)))


def build_variant(variant_name):
    script_dir = _script_dir()
    table = _load_ground_truth(script_dir)
    full_name, switches = resolve_variant(variant_name, table)
    master_mod = _load_master_module(script_dir, switches)

    if MAKE_COPY_FROM_MASTER:
        master_mod.build()
        mat = get_or_copy_master(master_mod.MAT_NAME, full_name)
    else:
        mat = get_target_material(TARGET_MATERIAL)

    stats = apply_variant(mat, master_mod, full_name, switches)
    report(mat, full_name, switches, stats, master_mod)
    return mat


if __name__ == "__main__":
    build_variant(VARIANT)
