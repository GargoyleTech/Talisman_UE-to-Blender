"""Build Blender cutscenes from normalized Unreal Sequencer data."""

from ...language import strings

import bpy
import json
import math
import mathutils
import numpy as np
from bisect import bisect_right
from pathlib import Path
from collections import namedtuple
from bpy_extras import anim_utils

from . import lights, timeline_actions
from ...core.blender.animation import _interp_enum_value


# Only used when this module is run directly (Blender Text Editor "Run Script"),
# not during normal addon operation. Point it at your own FModel cutscene export.
FILE_PREFIX: str = (
    r"C:\path\to\FModel\Output\Exports"
    r"\End\Content\Cut\Game\<sequence-folder>\<sequence-name>"
)

CLEAR_EXISTING_CAMERAS: bool  = False
DEFAULT_SENSOR_WIDTH:   float = 36.0
CAMERA_PREFIX:          str   = ""
CREATE_CUT_MARKERS:     bool  = True
BIND_CUT_CAMERAS:       bool  = True
CAMERA_ACTOR_YAW_DEG:   float = -180.0

IMPORT_CHARACTERS: bool = True
FACE_SLOT_KEYWORD: str = "Facial"
CHARACTER_OBJECT_MAP: dict[str, str] = {}
ASSIGN_ACTIONS: bool = True
ACTION_PREFIX:  str  = ""
CLEAR_EXISTING_CHARACTER_ANIMATION: bool = True

IMPORT_LIGHTS: bool = True
ALWAYS_CAST_LIGHT_SHADOWS: bool = False
IMPORT_CAMERAS: bool = True
LIGHT_NAME_PREFIX: str = ""

# None links into the scene master collection; package operators override per cutscene.
TARGET_COLLECTION = None


# scene_fps is Blender's FPS; Sequencer ticks map via TickResolution (tick_num), never DisplayRate.
Timing = namedtuple(
    "Timing",
    ["tick_num", "scene_fps", "start_frame", "end_frame"],
)

INTERP_CONSTANT = 0
INTERP_LINEAR   = 1
INTERP_CUBIC    = 2


_UE_LIGHT_TYPES: dict[str, str] = {
    "SpotLight":            "SPOT",
    "SpotLightComponent":   "SPOT",
    "PointLight":           "POINT",
    "PointLightComponent":  "POINT",
}


def _get_light_type(spawnable: dict) -> str | None:
    """Return the Blender light type for a UE spawnable, or None if not a light."""
    obj_name = spawnable.get("ObjectTemplate", {}).get("ObjectName", "")
    return lights.blender_light_type_from_name(obj_name)


def _guid_is_null(value) -> bool:
    """Accept both FModel's dashed GUIDs and CUE4Parse's compact GUIDs."""
    return str(value or "").replace("-", "") == "0" * 32


def _unwrapped_value(value, default=None):
    """Unwrap CUE4Parse/FModel ``Value`` containers without changing scalars."""
    while isinstance(value, dict) and "Value" in value:
        value = value["Value"]
    return default if value is None else value


def _section_time_bounds(properties: dict) -> tuple[float | None, float | None]:
    """Read UE4 and UE5 section ranges, including Remake's seconds ranges.

    Rebirth serializes a ``TRange<FFrameNumber>`` several ``Value`` wrappers
    deep.  Remake's UE 4.18 LevelSequence exports use plain seconds instead.
    Keeping this normalization here makes the rest of the importer agnostic to
    which generation produced the package.
    """
    section_range = properties.get("SectionRange", properties.get("Range"))
    section_range = _unwrapped_value(section_range)
    if isinstance(section_range, (int, float)):
        return 0.0, float(section_range)
    if not isinstance(section_range, dict):
        return None, None

    def bound(name: str):
        value = section_range.get(name)
        value = _unwrapped_value(value)
        if isinstance(value, dict):
            value = _unwrapped_value(value.get("Value"))
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    return bound("LowerBound"), bound("UpperBound")


def _reference_name(reference) -> str:
    """Return the asset stem from either gargoyle or FModel object references."""
    if isinstance(reference, dict):
        reference = reference.get("ObjectName") or reference.get("ObjectPath") or ""
    name = str(reference or "")
    if "'" in name:
        name = name.split("'", 2)[1]
    name = name.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name


def _interp_mode(value) -> int:
    """Normalize UE enum names emitted by UE4 exports and numeric UE5 values."""
    if isinstance(value, str):
        value = value.rsplit("_", 1)[-1].casefold()
        return {"constant": INTERP_CONSTANT, "linear": INTERP_LINEAR}.get(
            value, INTERP_CUBIC)
    return value if isinstance(value, int) else INTERP_CONSTANT


def _possessed_class_name(possessable: dict) -> str:
    """Read the class identity from either FModel or gargoyle object references."""
    reference = possessable.get("PossessedObjectClass") or {}
    if isinstance(reference, dict):
        reference = reference.get("ObjectName") or reference.get("ObjectPath") or ""
    name = str(reference)
    # FModel uses Class'Character'; the package gargoyle uses Object'Character'.
    # Qualified references can also contain /Script/Engine.Character.
    if "'" in name:
        name = name.split("'", 2)[1]
    return name.rsplit(".", 1)[-1].rsplit("/", 1)[-1]


def _srgb_to_linear(v: float) -> float:
    v = max(0.0, min(1.0, v))
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _extract_default_or_curve(curve_data: dict, tick_num: int, display_rate: int,
                               frame_lo: float = -1e18, frame_hi: float = 1e18) -> list:
    """
    Like extract_curve but falls back to a single key from DefaultValue when
    the curve has no keyframes (common for static light properties).
    """
    keys = extract_curve(curve_data, tick_num, display_rate, frame_lo, frame_hi)
    if keys:
        return keys
    if curve_data.get("bHasDefaultValue", False):
        return [{"frame": max(frame_lo, 0.0) if frame_lo > -1e17 else 0.0,
                 "value": curve_data.get("DefaultValue", 0.0),
                 "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0}]
    return []


def _extract_default_or_bool_curve(curve_data: dict, tick_num: int, display_rate: int,
                                   frame_lo: float = -1e18, frame_hi: float = 1e18) -> list:
    """
    Parse a UE BoolCurve into constant keys, or fall back to DefaultValue.
    """
    # UE5 RichCurve-style arrays (Rebirth) and UE4 keyed structs (Remake).
    raw_keys = curve_data.get("Keys", [])
    if raw_keys:
        keys = []
        for entry in raw_keys:
            try:
                frame = ue_tick_to_frame(float(entry.get("Time", 0.0)), tick_num, display_rate)
            except (TypeError, ValueError):
                continue
            if frame_lo <= frame < frame_hi:
                keys.append(dict(frame=frame, value=bool(entry.get("Value", False)),
                                 interp=INTERP_CONSTANT, arrive=0.0, leave=0.0))
        if keys:
            return keys

    times = curve_data.get("Times", [])
    values = curve_data.get("Values", [])
    cr = curve_data.get("TickResolution", {})
    curve_tick_num = cr.get("Numerator", tick_num)
    keys = []
    for t_entry, v_entry in zip(times, values):
        frame = ue_tick_to_frame(_unwrapped_value(t_entry, 0), curve_tick_num, display_rate)
        if not (frame_lo <= frame < frame_hi):
            continue
        value = v_entry.get("Value") if isinstance(v_entry, dict) else v_entry
        keys.append(dict(
            frame=frame,
            value=bool(value),
            interp=INTERP_CONSTANT,
            arrive=0.0,
            leave=0.0,
        ))
    if keys:
        return keys
    if curve_data.get("bHasDefaultValue", False):
        return [{"frame": max(frame_lo, 0.0) if frame_lo > -1e17 else 0.0,
                 "value": bool(curve_data.get("DefaultValue", False)),
                 "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0}]
    return []


def _find_prop_sections(data: list, track_paths: list, prop_names: set,
                        tick_num: int, display_rate: int,
                        track_types: set[str] | None = None) -> list:
    """
    Walk track_paths and return [(track, section, frame_lo, frame_hi)] for
    matching property-bound tracks.
    """
    out = []
    for tp in track_paths:
        track = item_at_path(data, tp)
        if track is None:
            continue
        if track_types is not None and track.get("Type") not in track_types:
            continue
        prop = (track.get("Properties", {})
                     .get("PropertyBinding", {})
                     .get("PropertyName"))
        if prop not in prop_names:
            continue
        refs = track["Properties"].get("Sections", [])
        if not refs:
            continue
        sec = item_at_path(data, refs[0]["ObjectPath"])
        if sec is None:
            continue
        lo_t, hi_t = _section_time_bounds(sec.get("Properties", {}))
        lo_t = 0 if lo_t is None else lo_t
        hi_t = lo_t if hi_t is None else hi_t
        out.append((track, sec,
                    ue_tick_to_frame(lo_t, tick_num, display_rate),
                    ue_tick_to_frame(hi_t, tick_num, display_rate)))
    return out



def ue_tick_to_frame(tick: int, tick_num: int, scene_fps: float) -> float:
    """Sequencer ticks -> Blender frames.

    ``tick / tick_num`` is a time in seconds, so multiplying by the scene frame
    rate is the whole conversion.  Nothing else may scale the result: applying a
    second source-to-scene ratio on top double-counts the frame rate and makes a
    sequence's wall-clock duration depend on the scene fps.
    """
    return tick * scene_fps / tick_num


def _link_spawned_object(scene, obj) -> None:
    """Link a newly spawned camera/light into the cutscene's collection."""
    (TARGET_COLLECTION or scene.collection).objects.link(obj)


def _scene_fps(scene) -> float:
    fps = float(scene.render.fps)
    fps_base = float(scene.render.fps_base) if scene.render.fps_base else 1.0
    return fps / fps_base


def _set_scene_frame(scene, frame: float) -> None:
    frame_int = math.floor(frame)
    subframe = frame - frame_int
    scene.frame_set(frame_int, subframe=subframe)


def _clear_childof_inverse(obj, constraint_name: str) -> None:
    con = obj.constraints.get(constraint_name)
    if con is None:
        return
    con.inverse_matrix.identity()
    if hasattr(con, "set_inverse_pending"):
        con.set_inverse_pending = False


def ue_loc_to_bl(x: float, y: float, z: float) -> tuple:
    return (x * 0.01, -y * 0.01, z * 0.01)


def ue_actor_rot_to_bl_euler(roll_deg: float, pitch_deg: float, yaw_deg: float
                           ) -> mathutils.Euler:
    """Mirror an Unreal actor rotation into Blender, without camera rest axes."""
    return mathutils.Euler((math.radians(roll_deg), math.radians(-pitch_deg),
                            math.radians(-yaw_deg)), "XYZ")


# Maps Blender camera rest axes to UE camera rest axes.
# Blender rest: forward=-Z, up=+Y  |  UE rest: forward=+X, up=+Z
# Derivation: Rx(+90) @ Ry(-90)
_CAM_FWD_FIX = (
    mathutils.Matrix.Rotation(math.radians( 90.0), 4, "X") @
    mathutils.Matrix.Rotation(math.radians(-90.0), 4, "Y")
)


def ue_rot_to_bl_euler(roll_deg: float, pitch_deg: float, yaw_deg: float
                       ) -> mathutils.Euler:
    """
    UE world-space Euler (Roll/Pitch/Yaw degrees, left-handed ZYX)
    -> Blender XYZ Euler (radians, right-handed).
    """
    yaw   = math.radians(-yaw_deg)
    pitch = math.radians(-pitch_deg)
    roll  = math.radians( roll_deg)
    Rz = mathutils.Matrix.Rotation(yaw,   4, "Z")
    Ry = mathutils.Matrix.Rotation(pitch, 4, "Y")
    Rx = mathutils.Matrix.Rotation(roll,  4, "X")
    return (Rz @ Ry @ Rx @ _CAM_FWD_FIX).to_euler("XYZ")


def combine_ue_transforms(
        atx, aty, atz, arx, ary, arz,
        ctx, cty, ctz, crx, cry, crz,
) -> tuple:
    """Combine UE CameraActor (world) + CameraComponent (local) transforms."""
    def _R(r, p, y):
        return (mathutils.Matrix.Rotation(math.radians(y), 4, "Z") @
                mathutils.Matrix.Rotation(math.radians(p), 4, "Y") @
                mathutils.Matrix.Rotation(math.radians(r), 4, "X"))
    R_a = _R(arx, ary, arz)
    R_c = _R(crx, cry, crz)
    R_w = R_a @ R_c
    pos = mathutils.Vector((atx, aty, atz)) + R_a @ mathutils.Vector((ctx, cty, ctz))
    e   = R_w.to_euler("ZYX")
    return (pos.x, pos.y, pos.z,
            math.degrees(e.x), math.degrees(e.y), math.degrees(e.z))


def _camera_debug_style_transform(
        atx: float, aty: float, atz: float,
        ctx: float, cty: float, ctz: float,
        crx: float, cry: float, crz: float,
) -> tuple[tuple[float, float, float], mathutils.Euler]:
    """
    Temporary camera import mapping.

    Actor rotation is ignored for camera orientation, but the component
    translation is still treated as actor-local and rotated by the fixed actor
    yaw before being added to the actor translation.
    """
    yaw = math.radians(CAMERA_ACTOR_YAW_DEG)
    cos_yaw = math.cos(yaw)
    sin_yaw = math.sin(yaw)
    off_x = (ctx * cos_yaw) - (cty * sin_yaw)
    off_y = (ctx * sin_yaw) + (cty * cos_yaw)
    off_z = ctz

    world_loc = (atx + off_x, aty + off_y, atz + off_z)
    bl_rot = mathutils.Euler((
        math.radians(90.0 + cry),
        math.radians(crx),
        math.radians(90.0 - crz),
    ), "XYZ")
    return world_loc, bl_rot


def _bl_interp(ue_interp: int) -> str:
    if ue_interp == INTERP_CONSTANT: return "CONSTANT"
    if ue_interp == INTERP_LINEAR:   return "LINEAR"
    return "BEZIER"


def extract_curve(curve_data: dict, tick_num: int, display_rate: int,
                  frame_lo: float = -1e18, frame_hi: float = 1e18) -> list:
    """
    Parse a UE RichCurve dict -> list of {frame, value, interp, arrive, leave}.
    Keys outside [frame_lo, frame_hi) are dropped.

    A channel's own ``TickResolution`` is deliberately ignored.  Rebirth's camera
    and character transform channels advertise 60000 while their ``Times`` are
    the very same tick values as the enclosing SectionRange, which is on the
    MovieScene's 24000 clock -- honouring it ran those curves 2.5x fast.
    """
    # UE 4.18 writes each key as {Time, Value, InterpMode, ...}; UE 5 exports
    # Times and Values separately.  Both are normalized to the same record.
    raw_keys = curve_data.get("Keys", [])
    if raw_keys:
        keys = []
        for entry in raw_keys:
            try:
                frame = ue_tick_to_frame(float(entry.get("Time", 0.0)), tick_num, display_rate)
            except (TypeError, ValueError):
                continue
            if not (frame_lo <= frame < frame_hi):
                continue
            keys.append(dict(
                frame=frame,
                value=entry.get("Value", 0.0),
                interp=_interp_mode(entry.get("InterpMode")),
                arrive=float(entry.get("ArriveTangent", 0.0)) * display_rate / tick_num,
                leave=float(entry.get("LeaveTangent", 0.0)) * display_rate / tick_num,
            ))
        return keys

    times  = curve_data.get("Times",  [])
    values = curve_data.get("Values", [])
    tan_scale = display_rate / tick_num
    keys = []
    for t_entry, v_entry in zip(times, values):
        frame = ue_tick_to_frame(t_entry["Value"], tick_num, display_rate)
        if not (frame_lo <= frame < frame_hi):
            continue
        tan = v_entry.get("Tangent", {})
        keys.append(dict(
            frame  = frame,
            value  = v_entry["Value"],
            interp = _interp_mode(v_entry.get("InterpMode", INTERP_CONSTANT)),
            arrive = tan.get("ArriveTangent", 0.0) * tan_scale,
            leave  = tan.get("LeaveTangent",  0.0) * tan_scale,
        ))
    return keys


def val_at(keys: list, frame: float, default: float = 0.0) -> float:
    """Step-sample: value of the last keyframe at or before frame."""
    if not keys:
        return default
    idx = bisect_right(keys, frame + 1e-6, key=lambda k: k["frame"]) - 1
    return keys[0]["value"] if idx < 0 else keys[idx]["value"]


def interp_at(keys: list, frame: float) -> int:
    if not keys:
        return INTERP_CONSTANT
    idx = bisect_right(keys, frame + 1e-6, key=lambda k: k["frame"]) - 1
    return keys[0]["interp"] if idx < 0 else keys[idx]["interp"]


def _setup_action(id_block, id_type: str, action_name: str):
    """
    Create a fresh slotted Action for id_block and return (action, slot, strip).
    Replaces any existing animation_data.action on the id_block.
    """
    action = bpy.data.actions.new(name=action_name)
    slot   = action.slots.new(id_type=id_type, name=id_block.name)
    layer  = action.layers.new(name="Layer")
    strip  = layer.strips.new(type="KEYFRAME")
    ad = id_block.animation_data_create()
    ad.action      = action
    ad.action_slot = slot
    return action, slot, strip


def _constant_curve_keys(keys: list) -> list:
    """Collapse an unchanged channel to one held key.

    RichCurve and ACL-derived values can differ by insignificant floating-point
    noise, hence the small absolute tolerance.
    """
    if len(keys) < 2:
        return keys
    value = keys[0]["value"]
    if not all(math.isclose(key["value"], value, rel_tol=1e-7, abs_tol=1e-6)
               for key in keys[1:]):
        return keys
    return [{**keys[0], "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0}]


def _write_keys(strip, slot, data_path: str, array_index: int, keys: list) -> None:
    keys = _constant_curve_keys(keys)
    if not keys:
        return
    action = strip.id_data
    channelbag = strip.channelbag(slot, ensure=True)
    curve = channelbag.fcurves.find(data_path, index=array_index)
    if curve is None:
        curve = channelbag.fcurves.new(data_path, index=array_index)
    points = curve.keyframe_points
    existing_coordinates = [coordinate for point in points for coordinate in point.co]
    points.add(len(keys))
    points.foreach_set(
        "co",
        existing_coordinates
        + [coordinate for key in keys for coordinate in (key["frame"], key["value"])],
    )


def _apply_interp(strip, slot, data_path: str, array_index: int, keys: list) -> None:
    keys = _constant_curve_keys(keys)
    cb = strip.channelbag(slot, ensure=True)
    fc = cb.fcurves.find(data_path, index=array_index)
    if fc is None:
        return
    pts = fc.keyframe_points
    n = len(pts)
    if n == 0:
        fc.update()
        return
    key_frames = [k["frame"] for k in keys]
    has_cubic = any(k["interp"] == INTERP_CUBIC for k in keys)
    if not has_cubic and len(keys) == 1:
        mode = _bl_interp(keys[0]["interp"])
        enum_val = _interp_enum_value(mode)
        if enum_val is not None:
            pts.foreach_set("interpolation", np.full(n, enum_val, dtype=np.int32))
        else:
            for kfp in pts:
                kfp.interpolation = mode
        fc.update()
        return
    if not has_cubic:
        co = np.empty(n * 2, dtype=np.float32)
        pts.foreach_get("co", co)
        pt_frames = co[0::2].tolist()
        modes = []
        for f in pt_frames:
            if not key_frames:
                imode = INTERP_CONSTANT
            else:
                idx = bisect_right(key_frames, f + 1e-6) - 1
                imode = keys[0]["interp"] if idx < 0 else keys[idx]["interp"]
            modes.append(_bl_interp(imode))
        enum_map = {m: _interp_enum_value(m) for m in ("CONSTANT", "LINEAR", "BEZIER")}
        if all(v is not None for v in enum_map.values()):
            pts.foreach_set("interpolation", np.fromiter((enum_map[m] for m in modes), dtype=np.int32, count=n))
        else:
            for kfp, m in zip(pts, modes):
                kfp.interpolation = m
        fc.update()
        return
    pts_list = list(pts)
    for i, kfp in enumerate(pts_list):
        f = kfp.co[0]
        if not key_frames:
            imode = INTERP_CONSTANT
        else:
            idx = bisect_right(key_frames, f + 1e-6) - 1
            imode = keys[0]["interp"] if idx < 0 else keys[idx]["interp"]
        kfp.interpolation = _bl_interp(imode)
        if imode == INTERP_CUBIC:
            pos = bisect_right(key_frames, f)
            if pos == 0:
                sk = keys[0]
            elif pos >= len(keys):
                sk = keys[-1]
            else:
                before, after = keys[pos - 1], keys[pos]
                sk = before if abs(before["frame"] - f) <= abs(after["frame"] - f) else after
            prev_f = pts_list[i - 1].co[0] if i > 0 else f - 1.0
            next_f = pts_list[i + 1].co[0] if i < n - 1 else f + 1.0
            dt_l = (f - prev_f) / 3.0
            dt_r = (next_f - f) / 3.0
            kfp.handle_left_type = "FREE"
            kfp.handle_right_type = "FREE"
            kfp.handle_left = (f - dt_l, kfp.co[1] - sk["arrive"] * dt_l)
            kfp.handle_right = (f + dt_r, kfp.co[1] + sk["leave"] * dt_r)
    fc.update()


def _force_interp(strip, slot, data_path: str, array_index: int,
                  interp: str, handle_type: str | None = None) -> None:
    """Override all keyframes on one curve with a specific Blender interpolation."""
    cb = strip.channelbag(slot, ensure=True)
    fc = cb.fcurves.find(data_path, index=array_index)
    if fc is None:
        return
    pts = fc.keyframe_points
    n = len(pts)
    enum_val = _interp_enum_value(interp)
    if enum_val is not None and (not handle_type or interp != "BEZIER"):
        if n:
            pts.foreach_set("interpolation", np.full(n, enum_val, dtype=np.int32))
    else:
        for kfp in pts:
            kfp.interpolation = interp
            if handle_type and interp == "BEZIER":
                kfp.handle_left_type = handle_type
                kfp.handle_right_type = handle_type
    fc.update()


def item_at_path(data: list, obj_path: str):
    """Resolve an ObjectPath string to a data-list item using its .N index suffix."""
    try:
        idx = int(obj_path.rsplit(".", 1)[-1])
        return data[idx]
    except (ValueError, IndexError):
        return None


def get_transform_section(data: list, track_path: str):
    track = item_at_path(data, track_path)
    if track is None or track["Type"] != "MovieScene3DTransformTrack":
        return None
    refs = track["Properties"].get("Sections", [])
    return item_at_path(data, refs[0]["ObjectPath"]) if refs else None


def get_float_section(data: list, track_path: str, prop_name: str,
                      tick_num: int, display_rate: int):
    """
    Resolve a FloatTrack -> (section, frame_lo, frame_hi).
    Returns (None, -1e18, 1e18) when not found or property name doesn't match.
    """
    track = item_at_path(data, track_path)
    if track is None or track["Type"] != "MovieSceneFloatTrack":
        return None, -1e18, 1e18
    if track["Properties"].get("PropertyBinding", {}).get("PropertyName") != prop_name:
        return None, -1e18, 1e18
    refs = track["Properties"].get("Sections", [])
    if not refs:
        return None, -1e18, 1e18
    sec = item_at_path(data, refs[0]["ObjectPath"])
    if sec is None:
        return None, -1e18, 1e18
    lo, hi = _section_time_bounds(sec.get("Properties", {}))
    lo = 0 if lo is None else lo
    hi = lo if hi is None else hi
    return sec, lo * display_rate / tick_num, hi * display_rate / tick_num


def _load_json(prefix: str, suffix: str):
    """Load {prefix}{suffix}.json if it exists, else return None."""
    path = Path(prefix + suffix + ".json")
    if not path.exists():
        print(f"[UE Import] Skipping (not found): {path.name}")
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _by_type(data: list) -> dict:
    """Index a flat data list by Type string."""
    out: dict = {}
    for item in data:
        out.setdefault(item["Type"], []).append(item)
    return out


def _actor_name_to_cid(actor_name: str, scene_name: str) -> str:
    """
    Strip the scene prefix from a full UE actor name.
    'EV_GOLDE_4840_PC0000_00'  ->  'PC0000_00'
    Falls back to the original string if the prefix isn't present.
    """
    # UE4 LevelSequence possessables often append a component suffix, e.g.
    # ``PC0000_00_Cloud_Standard:Cloud``.  The level actor is the portion
    # before the colon, which is what imported Remake objects are named after.
    actor_name = str(actor_name).split(":", 1)[0]
    prefix = scene_name + "_"
    return actor_name[len(prefix):] if actor_name.startswith(prefix) else actor_name


def _subpath_to_cid(sub_path: str, scene_name: str) -> str:
    """
    Convert a level SubPathString to a CutsceneID.
    'PersistentLevel.EV_GOLDE_4840_PC0000_00'  ->  'PC0000_00'
    """
    return _actor_name_to_cid(sub_path.split(".")[-1], scene_name)


def _find_obj(cid: str, scene) -> bpy.types.Object | None:
    """Resolve a CutsceneID to the actor that owns its transform and animation."""
    name = CHARACTER_OBJECT_MAP.get(cid, cid)
    obj  = scene.objects.get(name)
    if obj is None:
        print(f"[UE Import]   WARNING: No object '{name}' for CutsceneID '{cid}'")
        return None
    # Package maps name the rig after the level actor and the child after the
    # mesh asset. A cutscene can use that asset name for the same actor.
    parent = obj.parent
    source_name = obj.get("source_name")
    if (obj.type == "MESH" and obj.parent_type == "OBJECT" and parent is not None
            and parent.type == "ARMATURE" and source_name and source_name == parent.get("source_name")
            and any(mod.type == "ARMATURE" and mod.object == parent for mod in obj.modifiers)):
        return parent
    return obj


def _parse_binding_refs(data: list, scene_name: str) -> dict:
    """
    Parse EndCinemaSequence.BindingReferences -> {uuid: cutscene_id}.
    Only returns entries where SubPathString is non-empty (i.e. possessable
    actors that reference an existing level actor).  Spawnable actors (lights,
    some props) have no SubPathString and are handled by _parse_actor_names.
    """
    for item in data:
        if item["Type"] in {"EndCinemaSequence", "LevelSequence"}:
            out: dict = {}
            for entry in (item.get("Properties", {})
                              .get("BindingReferences", {})
                              .get("BindingIdToReferences", [])):
                refs = entry.get("Value", {}).get("References", [{}])
                sub  = refs[0].get("ExternalObjectPath", {}).get("SubPathString", "")
                if sub:
                    out[entry["Key"]] = _subpath_to_cid(sub, scene_name)
            return out
    return {}


def _parse_actor_names(data: list, scene_name: str) -> dict:
    """
    Build UUID -> CutsceneID from all available name sources, in priority order:

    1. EndCinemaSequence.BindingReferences - possessable actors (characters,
       props) whose SubPathString points to an existing level actor.
    2. MovieScene.Spawnables - actors spawned by the sequencer itself (lights,
       some BG assets).  These have no SubPathString; their name comes from
       the Spawnable.Name field.
    3. MovieScene.Possessables - standard UE possessables that may appear in
       Camera-type files.  Fallback for anything not already covered.

    This is used instead of _parse_binding_refs wherever a file can contain
    a mix of possessable and spawnable bindings (e.g. _Light.json).
    """
    result: dict = {}

    # Source 1: BindingReferences (non-empty SubPathString only)
    for item in data:
        if item["Type"] in {"EndCinemaSequence", "LevelSequence"}:
            for entry in (item.get("Properties", {})
                              .get("BindingReferences", {})
                              .get("BindingIdToReferences", [])):
                refs = entry.get("Value", {}).get("References", [{}])
                sub  = refs[0].get("ExternalObjectPath", {}).get("SubPathString", "")
                if sub:
                    result[entry["Key"]] = _subpath_to_cid(sub, scene_name)
            break

    # Source 2 & 3: MovieScene Spawnables / Possessables
    for item in data:
        if item["Type"] == "MovieScene":
            props = item.get("Properties", {})
            for key in ("Spawnables", "Possessables"):
                for entry in props.get(key, []):
                    guid = entry.get("Guid", "")
                    name = entry.get("Name", "")
                    if guid and name and guid not in result:
                        result[guid] = _actor_name_to_cid(name, scene_name)
            break

    return result


def _parse_obj_bindings(data: list) -> dict:
    """
    Parse MovieScene.ObjectBindings -> {uuid: [obj_path, ...]}.
    Maps actor binding GUIDs to the track object paths that belong to them.
    """
    for item in data:
        if item["Type"] == "MovieScene":
            return {
                b["ObjectGuid"]: [t["ObjectPath"] for t in b.get("Tracks", [])]
                for b in item.get("Properties", {}).get("ObjectBindings", [])
            }
    return {}


def _set_constant_interp(obj, data_path: str, array_index: int = 0) -> None:
    """
    Set CONSTANT interpolation on an fcurve, compatible with both
    Blender 5.0 slotted actions and legacy actions.
    """
    ad = getattr(obj, "animation_data", None)
    if not ad or not ad.action:
        return
    fc = None
    slot = getattr(ad, "action_slot", None)
    if slot is not None:
        try:
            cb = anim_utils.action_get_channelbag_for_slot(ad.action, slot)
            fc = cb.fcurves.find(data_path, index=array_index)
        except Exception:
            pass
    if fc is None:
        try:
            fc = ad.action.fcurves.find(data_path, index=array_index)
        except Exception:
            pass
    if fc:
        pts = fc.keyframe_points
        const_val = _interp_enum_value("CONSTANT")
        if const_val is not None and len(pts):
            pts.foreach_set("interpolation", np.full(len(pts), const_val, dtype=np.int32))
        else:
            for kp in pts:
                kp.interpolation = "CONSTANT"
        fc.update()


def _clear_animation_state(id_block) -> None:
    """Clear the active action and all NLA tracks from an ID block."""
    ad = getattr(id_block, "animation_data", None)
    if ad is None:
        return
    if hasattr(ad, "action_slot") and getattr(ad, "action", None) is not None:
        try:
            ad.action_slot = None
        except RuntimeError:
            pass
    ad.action = None
    while ad.nla_tracks:
        ad.nla_tracks.remove(ad.nla_tracks[0])


def _ensure_nla_track(ad, name: str):
    """Return an existing NLA track by name or create it."""
    for track in ad.nla_tracks:
        if track.name == name:
            return track
    track = ad.nla_tracks.new()
    track.name = name
    return track


def _trim_previous_strip_for_overlap(nla_track, new_start: float, epsilon: float = 1e-4) -> None:
    """Trim or remove the preceding NLA strip so it ends one full frame before *new_start*.

    MovieScene ranges are [Inclusive, Exclusive), whereas Blender NLA favors the earlier
    strip on shared boundary frames; action_frame_end is scaled to keep playback rate.
    """
    if not nla_track.strips:
        return

    prev_strip = nla_track.strips[-1]
    prev_start = float(prev_strip.frame_start)
    prev_end = float(prev_strip.frame_end)
    new_end = new_start - 1.0
    if prev_end <= new_end + epsilon:
        return

    if new_end <= prev_start + epsilon:
        nla_track.strips.remove(prev_strip)
        return

    prev_span = prev_end - prev_start
    if prev_span > epsilon and hasattr(prev_strip, "action_frame_end"):
        action_start = float(prev_strip.action_frame_start)
        action_span = float(prev_strip.action_frame_end) - action_start
        prev_strip.action_frame_end = (
            action_start + action_span * (new_end - prev_start) / prev_span
        )
    prev_strip.frame_end = new_end


def _find_loaded_action_by_name(action_name: str):
    """Return the loaded action, including Blender duplicate/truncation fallbacks."""
    return timeline_actions.find_loaded_action_by_name(action_name)


def _build_action_lookup() -> dict[str, bpy.types.Action]:
    """Pre-index bpy.data.actions by virtual path stem and ' | ' suffix in name order."""
    index: dict[str, bpy.types.Action] = {}
    for candidate in sorted(bpy.data.actions, key=lambda action: action.name):
        source_path = str(candidate.get("sqex_animation_virtual_path", ""))
        if source_path:
            base = source_path.rsplit("/", 1)[-1]
            stem = base.rsplit(".", 1)[0].casefold()
            index.setdefault(stem, candidate)
        suffix = candidate.name.rsplit(" | ", 1)[-1].casefold()
        index.setdefault(suffix, candidate)
    return index


def _find_action_by_name(action_name: str, action_index: dict[str, bpy.types.Action] | None = None):
    """Return a currently loaded action by clip name or package source path."""
    action = _find_loaded_action_by_name(action_name)
    if action is not None:
        return action
    target = action_name.casefold()
    if action_index is not None:
        return action_index.get(target)
    matches = []
    for candidate in bpy.data.actions:
        source_path = str(candidate.get("sqex_animation_virtual_path", ""))
        base = source_path.rsplit("/", 1)[-1] if source_path else ""
        source_stem = base.rsplit(".", 1)[0].casefold() if base else ""
        suffix = candidate.name.rsplit(" | ", 1)[-1].casefold()
        if source_stem == target or suffix == target:
            matches.append(candidate)
    return sorted(matches, key=lambda candidate: candidate.name)[0] if matches else None


def _skeletal_sections_for_binding(
        data: list, track_paths: list, tick_num: int, display_rate: int) -> list:
    """
    Collect explicit skeletal animation sections for a single binding.
    Returns records with exact animation names and section timing.
    """
    out: list = []

    for tp in track_paths:
        track = item_at_path(data, tp)
        if track is None or track["Type"] != "MovieSceneSkeletalAnimationTrack":
            continue

        track_name = track.get("Name", "SkeletalAnimationTrack")
        refs = (track.get("Properties", {}).get("AnimationSections")
                or track.get("Properties", {}).get("Sections", []))
        for sec_ref in refs:
            sec = item_at_path(data, sec_ref["ObjectPath"])
            if sec is None or sec["Type"] != "MovieSceneSkeletalAnimationSection":
                continue

            props  = sec.get("Properties", {})
            params = props.get("Params", {})
            anim_name = (_reference_name(params.get("RefOnDisconnected"))
                         or _reference_name(params.get("Animation")))
            if not anim_name:
                continue

            lo_t, hi_t = _section_time_bounds(props)
            if lo_t is None:
                lo_t = 0.0

            start_fr = ue_tick_to_frame(lo_t, tick_num, display_rate)
            end_fr = ue_tick_to_frame(
                hi_t if hi_t is not None else lo_t, tick_num, display_rate)

            out.append({
                "track_name": track_name,
                "slot_name": params.get("SlotName", "DefaultSlot"),
                "anim_name": anim_name,
                "start_frame": start_fr,
                "end_frame": max(start_fr + 1, end_fr),
                "has_explicit_end": hi_t is not None,
            })

    return sorted(
        out,
        key=lambda sec: (sec["start_frame"], sec["track_name"], sec["anim_name"]),
    )


def _extract_timing(data: list, target_frame_rate: float) -> Timing:
    """Extract Timing from a MovieScene data list.

    The MovieScene's own TickResolution is the single clock for this sequence:
    PlaybackRange, every SectionRange and every channel's key Times are all
    expressed in it.  DisplayRate is read only to report the rate the sequence
    was authored at; it takes no part in the conversion.
    """
    bt = _by_type(data)
    ms_props = bt["MovieScene"][0]["Properties"]
    tick_resolution = ms_props.get("TickResolution", {})
    # Remake's UE4 LevelSequence stores its ranges and channel keys directly
    # in seconds. Treating a second as one tick keeps the standard conversion
    # (seconds * Blender fps) intact.
    tick_num = tick_resolution.get("Numerator", 1)
    authored_display_rate = ms_props.get("DisplayRate", {}).get("Numerator")

    start_t, end_t = _section_time_bounds({"SectionRange": ms_props.get("PlaybackRange")})
    start_t = 0 if start_t is None else start_t
    end_t = start_t if end_t is None else end_t

    print(f"[UE Import] {'seconds' if not tick_resolution else f'tick/{tick_num}'} | authored at {authored_display_rate} fps "
          f"| {(end_t - start_t) / tick_num:.2f}s")

    return Timing(
        tick_num    = tick_num,
        scene_fps   = target_frame_rate,
        start_frame = ue_tick_to_frame(start_t, tick_num, target_frame_rate),
        end_frame   = ue_tick_to_frame(end_t,   tick_num, target_frame_rate),
    )


def _build_cut_frames(cam_data: list, tick_num: int, display_rate: int) -> dict:
    """Return {cut_id: start_frame} from CameraCutSections (cut_id = last segment of camera name, e.g. 'C0010')."""
    if cam_data is None:
        return {}

    bt           = _by_type(cam_data)
    ms_props     = bt.get("MovieScene", [{}])[0].get("Properties", {})
    poss_by_guid = {p["Guid"]: p for p in ms_props.get("Possessables", [])}
    cut_frames: dict = {}

    for cut in bt.get("MovieSceneCameraCutSection", []):
        cp       = cut["Properties"]
        cam_guid = cp.get("CameraBindingID", {}).get("Guid", "")
        lo_tick, _ = _section_time_bounds(cp)
        lo_tick = 0 if lo_tick is None else lo_tick
        cam_name = poss_by_guid.get(cam_guid, {}).get("Name", "")
        if cam_name:
            cut_id = cam_name.rsplit("_", 1)[-1]   # "EV_GOLDE_4840_CAM_C0010" -> "C0010"
            cut_frames[cut_id] = ue_tick_to_frame(lo_tick, tick_num, display_rate)

    return cut_frames


def _import_cameras(data: list, t: Timing, scene) -> None:
    tick_num, display_rate = t.tick_num, t.scene_fps
    bt = _by_type(data)

    if CLEAR_EXISTING_CAMERAS:
        removed = timeline_actions.clear_scene_cameras(scene)
        print(f"[UE Import] Cleared {removed} existing camera(s).")

    ms_props     = bt["MovieScene"][0]["Properties"]
    possessables = ms_props.get("Possessables", [])
    camera_guids = [
        p["Guid"] for p in possessables
        if "CameraActor" in str(p.get("PossessedObjectClass", ""))
        and _guid_is_null(p.get("ParentGuid"))
    ]
    print(f"[UE Import] Found {len(camera_guids)} camera actor(s).")

    children_of: dict = {}
    for p in possessables:
        par = p.get("ParentGuid")
        if not _guid_is_null(par):
            children_of.setdefault(par, []).append(p)

    tracks_for: dict = {
        b["ObjectGuid"]: [tr["ObjectPath"] for tr in b.get("Tracks", [])]
        for b in ms_props.get("ObjectBindings", [])
    }

    poss_by_guid = {p["Guid"]: p for p in possessables}

    guid_to_cut: dict = {}
    for cut in bt.get("MovieSceneCameraCutSection", []):
        g = cut["Properties"].get("CameraBindingID", {}).get("Guid", "")
        if g:
            guid_to_cut[g] = cut

    imported_cameras: dict = {}

    for cam_guid in camera_guids:
        cam_name = CAMERA_PREFIX + poss_by_guid[cam_guid]["Name"]
        print(f"[UE Import]   Camera: {cam_name}")

        cam_data = bpy.data.cameras.new(name=cam_name)
        cam_data.lens_unit    = "MILLIMETERS"
        cam_data.sensor_width = DEFAULT_SENSOR_WIDTH
        cam_obj = bpy.data.objects.new(name=cam_name, object_data=cam_data)
        _link_spawned_object(scene, cam_obj)
        cam_obj.rotation_mode = "XYZ"
        imported_cameras[cam_guid] = cam_obj

        actor_xform_sec = None
        for tp in tracks_for.get(cam_guid, []):
            s = get_transform_section(data, tp)
            if s:
                actor_xform_sec = s
                break

        comp_xform_sec = None
        for child in children_of.get(cam_guid, []):
            if "CameraComponent" not in str(child.get("PossessedObjectClass", "")):
                continue
            for tp in tracks_for.get(child["Guid"], []):
                s = get_transform_section(data, tp)
                if s:
                    comp_xform_sec = s
                    break
            if comp_xform_sec:
                break

        if actor_xform_sec or comp_xform_sec:
            cut = guid_to_cut.get(cam_guid)
            if cut:
                lo_t, hi_t = _section_time_bounds(cut.get("Properties", {}))
                lo = ue_tick_to_frame(0 if lo_t is None else lo_t, tick_num, display_rate)
                hi = ue_tick_to_frame(lo_t if hi_t is None else hi_t, tick_num, display_rate)
            else:
                lo, hi = -1e18, 1e18

            def _curve(sec, key):
                return (extract_curve(sec["Properties"].get(key, {}),
                                     tick_num, display_rate)
                        if sec else [])

            atx = _curve(actor_xform_sec, "Translation");   aty = _curve(actor_xform_sec, "Translation[1]")
            atz = _curve(actor_xform_sec, "Translation[2]"); arx = _curve(actor_xform_sec, "Rotation")
            ary = _curve(actor_xform_sec, "Rotation[1]");   arz = _curve(actor_xform_sec, "Rotation[2]")
            ctx = _curve(comp_xform_sec,  "Translation");   cty = _curve(comp_xform_sec,  "Translation[1]")
            ctz = _curve(comp_xform_sec,  "Translation[2]"); crx = _curve(comp_xform_sec,  "Rotation")
            cry = _curve(comp_xform_sec,  "Rotation[1]");   crz = _curve(comp_xform_sec,  "Rotation[2]")

            all_frames = sorted(set(
                k["frame"]
                for kl in (atx, aty, atz, arx, ary, arz, ctx, cty, ctz, crx, cry, crz)
                for k in kl
                if lo <= k["frame"] < hi
            ))

            def _def(keys): return keys[0]["value"] if keys else 0.0
            a_tx_d, a_ty_d, a_tz_d = _def(atx), _def(aty), _def(atz)
            a_rx_d, a_ry_d, a_rz_d = _def(arx), _def(ary), _def(arz)

            loc_keys = [[], [], []]
            rot_keys = [[], [], []]

            for frame in all_frames:
                a_tx = val_at(atx, frame, a_tx_d); a_ty = val_at(aty, frame, a_ty_d)
                a_tz = val_at(atz, frame, a_tz_d); a_rx = val_at(arx, frame, a_rx_d)
                a_ry = val_at(ary, frame, a_ry_d); a_rz = val_at(arz, frame, a_rz_d)
                c_tx = val_at(ctx, frame, 0.0);    c_ty = val_at(cty, frame, 0.0)
                c_tz = val_at(ctz, frame, 0.0);    c_rx = val_at(crx, frame, 0.0)
                c_ry = val_at(cry, frame, 0.0);    c_rz = val_at(crz, frame, 0.0)

                if comp_xform_sec:
                    (wx, wy, wz), bl_rot = _camera_debug_style_transform(
                        a_tx, a_ty, a_tz,
                        c_tx, c_ty, c_tz,
                        c_rx, c_ry, c_rz,
                    )
                else:
                    wx, wy, wz = a_tx, a_ty, a_tz
                    bl_rot = mathutils.Euler((0.0, 0.0, math.radians(90.0)), "XYZ")

                bl_x, bl_y, bl_z = ue_loc_to_bl(wx, wy, wz)

                imode_t = interp_at(ctx if ctx else atx, frame)
                imode_r = interp_at(crz if crz else arz, frame)

                for i, v in enumerate([bl_x, bl_y, bl_z]):
                    loc_keys[i].append(dict(frame=frame, value=v,
                                            interp=imode_t, arrive=0.0, leave=0.0))
                for i, v in enumerate([bl_rot.x, bl_rot.y, bl_rot.z]):
                    rot_keys[i].append(dict(frame=frame, value=v,
                                            interp=imode_r, arrive=0.0, leave=0.0))

            action, slot, strip = _setup_action(cam_obj, "OBJECT", cam_name)
            for i in range(3):
                _write_keys(strip, slot, "location",       i, loc_keys[i])
                _write_keys(strip, slot, "rotation_euler", i, rot_keys[i])
            for i in range(3):
                _force_interp(strip, slot, "location",       i, "BEZIER", "AUTO_CLAMPED")
                _force_interp(strip, slot, "rotation_euler", i, "BEZIER", "AUTO_CLAMPED")

        cam_action = cam_slot = cam_strip = None

        def _ensure_cam_action():
            nonlocal cam_action, cam_slot, cam_strip
            if cam_strip is None:
                cam_action, cam_slot, cam_strip = _setup_action(
                    cam_data, "CAMERA", cam_name + "_cam")

        fl_sec = fov_sec = focus_sec = film_sec = None
        fl_lo, fl_hi     = -1e18, 1e18
        fov_lo, fov_hi   = -1e18, 1e18
        focus_lo, focus_hi = -1e18, 1e18
        film_lo, film_hi = -1e18, 1e18

        for child in children_of.get(cam_guid, []):
            for tp in tracks_for.get(child["Guid"], []):
                if fl_sec    is None: fl_sec,    fl_lo,    fl_hi    = get_float_section(data, tp, "FocalLength",   tick_num, display_rate)
                if fov_sec   is None: fov_sec,   fov_lo,   fov_hi   = get_float_section(data, tp, "FieldOfView",   tick_num, display_rate)
                if focus_sec is None: focus_sec, focus_lo, focus_hi = get_float_section(data, tp, "FocusDistance", tick_num, display_rate)
                if film_sec  is None: film_sec,  film_lo,  film_hi  = get_float_section(data, tp, "FilmWidth",     tick_num, display_rate)

        if fl_sec or fov_sec:
            if fl_sec:
                lens_keys = extract_curve(
                    fl_sec["Properties"]["FloatCurve"], tick_num, display_rate, fl_lo, fl_hi)
            else:
                raw = extract_curve(
                    fov_sec["Properties"]["FloatCurve"], tick_num, display_rate, fov_lo, fov_hi)
                lens_keys = [{**k, "value": DEFAULT_SENSOR_WIDTH /
                              (2.0 * math.tan(math.radians(k["value"]) / 2.0))}
                             for k in raw]
            _ensure_cam_action()
            _write_keys(cam_strip, cam_slot, "lens", 0, lens_keys)
            _apply_interp(cam_strip, cam_slot, "lens", 0, lens_keys)

        if film_sec:
            sw_keys = extract_curve(
                film_sec["Properties"]["FloatCurve"], tick_num, display_rate, film_lo, film_hi)
            _ensure_cam_action()
            _write_keys(cam_strip, cam_slot, "sensor_width", 0, sw_keys)
            _apply_interp(cam_strip, cam_slot, "sensor_width", 0, sw_keys)

        if focus_sec:
            cam_data.dof.use_dof = True
            fd_keys = extract_curve(
                focus_sec["Properties"]["FloatCurve"], tick_num, display_rate, focus_lo, focus_hi)
            fd_m = [{**k, "value": k["value"] * 0.01} for k in fd_keys]
            _ensure_cam_action()
            _write_keys(cam_strip, cam_slot, "dof.focus_distance", 0, fd_m)
            _apply_interp(cam_strip, cam_slot, "dof.focus_distance", 0, fd_m)


    if CREATE_CUT_MARKERS:
        for cut in bt.get("MovieSceneCameraCutSection", []):
            cp = cut["Properties"]
            g  = cp.get("CameraBindingID", {}).get("Guid", "")
            lo, _ = _section_time_bounds(cp)
            lo = 0 if lo is None else lo
            f  = round(ue_tick_to_frame(lo, tick_num, display_rate))
            m  = scene.timeline_markers.new(name=f"CAM_{f:04d}", frame=f)
            if BIND_CUT_CAMERAS and g in imported_cameras:
                m.camera = imported_cameras[g]
        print(f"[UE Import] Cut markers added.")

    print(f"[UE Import] Cameras: {len(imported_cameras)} imported.")


# -----------------------------------------------------------------------------
# LIGHT IMPORT
# -----------------------------------------------------------------------------

def _configure_animated_light(light_obj, data, component_tracks, timing,
                              template_props=None, image_loader=None):
    """Use the same authoring controls for map lights and EndCinema tracks."""
    supported = {
        'Intensity', 'Brightness', 'LightColor', 'AttenuationRadius',
        'LightFalloffExponent', 'bUseInverseSquaredFalloff', 'SourceRadius',
        'SoftSourceRadius', 'SourceLength', 'SourceWidth', 'SourceHeight',
        'BarnDoorAngle', 'BarnDoorLength', 'InnerConeAngle', 'OuterConeAngle',
        'InnerFullConeAngle', 'OuterFullConeAngle', 'Temperature',
        'ColorTemperature', 'bUseTemperature', 'CastShadows',
        lights.VOLUMETRIC_SCATTERING_PROP,
    }
    channels = {}
    for path in component_tracks:
        track = item_at_path(data, path) or {}
        props = track.get('Properties', {})
        binding = props.get('PropertyBinding', {})
        name = str(binding.get('PropertyName') or binding.get('PropertyPath', '')).rsplit('.', 1)[-1]
        if name not in supported or (name == 'CastShadows' and ALWAYS_CAST_LIGHT_SHADOWS):
            continue
        for reference in props.get('Sections', []):
            section = item_at_path(data, reference.get('ObjectPath', '')) or {}
            properties = section.get('Properties', {})
            lo, hi = _section_time_bounds(properties)
            lo = ue_tick_to_frame(lo, timing.tick_num, timing.scene_fps) if lo is not None else -1e18
            hi = ue_tick_to_frame(hi, timing.tick_num, timing.scene_fps) if hi is not None else 1e18
            if name == 'LightColor':
                curves = [properties.get(channel, {}) for channel in ('RedCurve', 'GreenCurve', 'BlueCurve')]
            else:
                curves = [properties.get('BoolCurve' if track.get('Type') == 'MovieSceneBoolTrack' else 'FloatCurve', {})]
            extract = _extract_default_or_bool_curve if track.get('Type') == 'MovieSceneBoolTrack' else _extract_default_or_curve
            for axis, curve in enumerate(curves):
                keys = extract(curve, timing.tick_num, timing.scene_fps, lo, hi)
                channels.setdefault((name, axis), {}).update({key['frame']: key for key in keys})

    initial = {'_ue_light_profile': 'FF7', **(template_props or {})}
    for (name, axis), frames in channels.items():
        if not frames:
            continue
        value = frames[min(frames)]['value']
        if name == 'LightColor':
            # MovieSceneColorTrack is FLinearColor, unlike component FColor.
            initial.setdefault('LinearLightColor', {})['RGB'[axis]] = value
        else:
            initial['Intensity' if name == 'Brightness' else name] = value
    lights.apply_common_static_light_properties(light_obj.data, initial,
                                                always_cast_shadows=ALWAYS_CAST_LIGHT_SHADOWS)
    lights.apply_ue_light_object_properties(light_obj)
    from .light_rig import ensure_source_helpers
    ensure_source_helpers(light_obj, animated_length=('SourceLength', 0) in channels,
                          animated_soft_radius=('SoftSourceRadius', 0) in channels)
    lights.apply_source_texture(light_obj, image_loader)
    lights.apply_component_visibility(light_obj, initial)
    color_tracks = any(name == 'LightColor' and frames for (name, _), frames in channels.items())
    if color_tracks:
        # Animate UE's independent linear RGB curves first. A color-space
        # transform mixes channels, so converting each curve separately loses
        # interpolation and breaks channels with different key times.
        from ...core.blender.colors import ue_linear_to_working
        from .light_rig import driver
        source = lights.photometry.light_color(initial)
        names = ('ue_source_color_r', 'ue_source_color_g', 'ue_source_color_b')
        for prop, value in zip(names, source):
            light_obj[prop] = value
        columns = [ue_linear_to_working(tuple(float(i == j) for i in range(3))) for j in range(3)]
        variables = {name: (light_obj, f'["{prop}"]') for name, prop in zip(('r', 'g', 'b'), names)}
        for axis in range(3):
            expression = '+'.join(f'({columns[j][axis]:.17g})*{name}' for j, name in enumerate(('r', 'g', 'b')))
            driver(light_obj.data, 'color', expression, variables, axis)
    actions = {}
    for (name, axis), frames in channels.items():
        resolved = ((light_obj, f'["{names[axis]}"]', 1) if name == 'LightColor' and color_tracks
                    else lights.animation_property(light_obj, name))
        if not frames or resolved is None:
            continue
        owner, path, factor = resolved
        if owner not in actions:
            actions[owner] = _setup_action(owner, owner.id_type, light_obj.name + '_light_controls')
        _, slot, strip = actions[owner]
        keys = [{**frames[frame], 'value': frames[frame]['value'] * factor,
                 'arrive': frames[frame]['arrive'] * factor,
                 'leave': frames[frame]['leave'] * factor} for frame in sorted(frames)]
        key_axis = 0 if name == 'LightColor' and color_tracks else axis
        _write_keys(strip, slot, path, key_axis, keys)
        _apply_interp(strip, slot, path, key_axis, keys)


def _import_lights(data: list, t: Timing, scene, scene_name: str, image_loader=None) -> None:
    """Phase 1: create/find spawnable lights and key properties. Phase 2: time-ranged Child Of constraints."""
    tick_num, display_rate = t.tick_num, t.scene_fps
    ms_props = next(
        (item.get("Properties", {}) for item in data if item["Type"] == "MovieScene"),
        {},
    )

    spawnables_by_guid: dict = {s["Guid"]: s for s in ms_props.get("Spawnables", [])}

    possessables = ms_props.get("Possessables", [])
    children_of: dict = {}
    for p in possessables:
        par = p.get("ParentGuid")
        if not _guid_is_null(par):
            children_of.setdefault(par, []).append(p)

    tracks_for: dict = {
        b["ObjectGuid"]: [tr["ObjectPath"] for tr in b.get("Tracks", [])]
        for b in ms_props.get("ObjectBindings", [])
    }

    saved_frame = scene.frame_current
    imported_lights: dict = {}

    for spawn_guid, spawnable in spawnables_by_guid.items():
        light_type = _get_light_type(spawnable)
        if light_type is None:
            continue

        light_name = LIGHT_NAME_PREFIX + spawnable["Name"]

        light_obj = scene.objects.get(light_name)
        if light_obj is None:
            bl_light = bpy.data.lights.new(name=light_name, type=light_type)
            light_obj = bpy.data.objects.new(light_name, bl_light)
            _link_spawned_object(scene, light_obj)
            light_obj.rotation_mode = "XYZ"
            print(f"[UE Import]   Light (new):      '{light_name}'")
        else:
            print(f"[UE Import]   Light (existing): '{light_name}'")

        imported_lights[spawn_guid] = light_obj
        bl_light: bpy.types.Light = light_obj.data
        lights.apply_default_light_options(bl_light)
        if ALWAYS_CAST_LIGHT_SHADOWS:
            bl_light.use_shadow = True

        for tp in tracks_for.get(spawn_guid, []):
            xform = get_transform_section(data, tp)
            if xform is None:
                continue
            props = xform["Properties"]
            tx = props.get("Translation",    {}).get("DefaultValue", 0.0)
            ty = props.get("Translation[1]", {}).get("DefaultValue", 0.0)
            tz = props.get("Translation[2]", {}).get("DefaultValue", 0.0)
            rx = props.get("Rotation",       {}).get("DefaultValue", 0.0)
            ry = props.get("Rotation[1]",    {}).get("DefaultValue", 0.0)
            rz = props.get("Rotation[2]",    {}).get("DefaultValue", 0.0)
            light_obj.location      = ue_loc_to_bl(tx, ty, tz)
            light_obj.rotation_euler = ue_rot_to_bl_euler(rx, ry, rz)
            if light_type == 'POINT':
                # Point lights have no forward axis, but SourceLength follows UE Z.
                light_obj.rotation_euler = (light_obj.rotation_euler.to_matrix().to_4x4()
                                            @ _CAM_FWD_FIX.inverted()).to_euler('XYZ')
            break

        component_tracks: list = []
        for child in children_of.get(spawn_guid, []):
            cls = str(child.get("PossessedObjectClass", ""))
            if any(kind in cls for kind in ('SpotLightComponent', 'PointLightComponent', 'RectLightComponent')):
                component_tracks = tracks_for.get(child["Guid"], [])
                break

        template_ref = spawnable.get("ObjectTemplate", {})
        template = item_at_path(data, template_ref.get("ObjectPath", "")) or {}
        template_props = dict(template.get("Properties", {}))
        for field in ("LightComponent", "PointLightComponent", "SpotLightComponent", "RectLightComponent"):
            reference = template_props.get(field)
            if isinstance(reference, dict):
                component = item_at_path(data, reference.get("ObjectPath", "")) or {}
                template_props.update(component.get("Properties", {}))
        _configure_animated_light(light_obj, data, component_tracks, t, template_props, image_loader)

    for spawn_guid, light_obj in imported_lights.items():
        for tp in tracks_for.get(spawn_guid, []):
            track = item_at_path(data, tp)
            if track is None or track["Type"] != "EndCinemaAttachTrack":
                continue

            for sec_ref in track["Properties"].get("ConstraintSections", []):
                sec = item_at_path(data, sec_ref["ObjectPath"])
                if sec is None or sec["Type"] != "EndCinemaAttachSection":
                    continue

                raw_target = sec["Properties"].get("AttachActorName", "")
                target_cid = _actor_name_to_cid(raw_target, scene_name)
                target_obj = _find_obj(target_cid, scene)
                if target_obj is None:
                    continue

                sr   = sec["Properties"].get("SectionRange", {}).get("Value", {})
                lo_t = sr.get("LowerBound", {}).get("Value", {}).get("Value", 0)
                hi_t = sr.get("UpperBound", {}).get("Value", {}).get("Value", 0)
                lo_f = ue_tick_to_frame(lo_t, tick_num, display_rate)
                hi_f = ue_tick_to_frame(hi_t, tick_num, display_rate)

                BONE_NAME = "Trans"
                pose = target_obj.pose
                bone = pose.bones.get(BONE_NAME) if pose else None
                if not bone:
                    print(f"[UE Import]     WARNING: bone '{BONE_NAME}' not found "
                          f"in '{target_obj.name}' - falling back to object origin")
                print(f"[UE Import]     '{light_obj.name}' -> '{target_obj.name}'"
                      f"{':Trans' if bone else ''}  [f{lo_f} - f{hi_f}]")

                con_name = f"Attach_{target_cid}_{round(lo_f):04d}"
                con = light_obj.constraints.new("CHILD_OF")
                con.name       = con_name
                con.target     = target_obj
                con.subtarget  = BONE_NAME if bone else ''
                con.use_scale_x = con.use_scale_y = con.use_scale_z = False
                con.influence   = 0.0
                _clear_childof_inverse(light_obj, con_name)

                for frame, value in (
                    (lo_f - 1, 0.0),
                    (lo_f,     1.0),
                    (hi_f - 1, 1.0),
                    (hi_f,     0.0),
                ):
                    con.influence = value
                    con.keyframe_insert("influence", frame=frame)

                _set_constant_interp(light_obj,
                                     f'constraints["{con_name}"].influence')

    print(f"[UE Import] Lights: {len(imported_lights)} light(s) processed.")



def import_ue_cutscene(
    file_prefix: str,
    import_lights: bool | None = None,
    always_cast_shadows: bool | None = None,
    import_cameras: bool | None = None,
    clear_existing_cameras: bool | None = None,
    import_characters: bool | None = None,
    camera_prefix: str | None = None,
) -> None:
    """Load _Camera, _Character, _Light JSONs from file_prefix and import into the current scene."""
    cam_data = _load_json(file_prefix, "_Camera")
    char_data = _load_json(file_prefix, "_Character")
    light_data = _load_json(file_prefix, "_Light")
    import_ue_cutscene_data(
        cam_data, char_data, light_data, Path(file_prefix).name,
        import_lights=import_lights,
        always_cast_shadows=always_cast_shadows,
        import_cameras=import_cameras,
        clear_existing_cameras=clear_existing_cameras,
        import_characters=import_characters,
        camera_prefix=camera_prefix,
    )


def import_ue_cutscene_data(
    cam_data: list | None,
    char_data: list | None,
    light_data: list | None,
    scene_name: str,
    *,
    import_lights: bool | None = None,
    always_cast_shadows: bool | None = None,
    import_cameras: bool | None = None,
    clear_existing_cameras: bool | None = None,
    import_characters: bool | None = None,
    camera_prefix: str | None = None,
    target_collection=None,
    light_texture_loader=None,
    effect_data=None,
) -> None:
    """Import already-decoded EndCinemaSequence exports from any source."""
    global IMPORT_LIGHTS, ALWAYS_CAST_LIGHT_SHADOWS, IMPORT_CAMERAS, CLEAR_EXISTING_CAMERAS
    global IMPORT_CHARACTERS, CAMERA_PREFIX, TARGET_COLLECTION

    TARGET_COLLECTION = target_collection

    if import_lights is not None:
        IMPORT_LIGHTS = bool(import_lights)
    if always_cast_shadows is not None:
        ALWAYS_CAST_LIGHT_SHADOWS = bool(always_cast_shadows)
    if import_cameras is not None:
        IMPORT_CAMERAS = bool(import_cameras)
    if clear_existing_cameras is not None:
        CLEAR_EXISTING_CAMERAS = bool(clear_existing_cameras)
    if import_characters is not None:
        IMPORT_CHARACTERS = bool(import_characters)
    if camera_prefix is not None:
        CAMERA_PREFIX = camera_prefix

    scene      = bpy.context.scene

    timing_src = cam_data or char_data or light_data or effect_data
    if timing_src is None:
        raise RuntimeError(
            strings.MESSAGE_UE_IMPORT_NO_CAMERA_CHARACTER_LIGHT_JSON_FOUND_AT.format(file_prefix=scene_name)
        )

    target_frame_rate = _scene_fps(scene)
    t = _extract_timing(timing_src, target_frame_rate)
    print(f"[UE Import] -- {scene_name} --------------------------------------")
    print(f"[UE Import] scene {t.scene_fps:g} fps | "
          f"frames {t.start_frame:.3f}-{t.end_frame:.3f}")

    scene_start = t.start_frame
    scene_end = t.end_frame
    scene.frame_start = math.floor(scene_start)
    scene.frame_end = math.ceil(scene_end)
    _set_scene_frame(scene, scene_start)

    if cam_data and IMPORT_CAMERAS:
        print("[UE Import] -- Cameras -----------------------------------------")
        _import_cameras(cam_data, t, scene)

    cut_frames = _build_cut_frames(cam_data, t.tick_num, t.scene_fps)
    if cut_frames:
        print(f"[UE Import] Cut frames: { {k: v for k, v in sorted(cut_frames.items())} }")

    if char_data and IMPORT_CHARACTERS:
        print("[UE Import] -- Characters --------------------------------------")
        _import_characters_explicit_sections(char_data, t, scene, scene_name, cut_frames)

    if light_data and IMPORT_LIGHTS:
        print("[UE Import] -- Lights -------------------------------------------")
        _import_lights(light_data, t, scene, scene_name, light_texture_loader)

    _set_scene_frame(scene, scene_start)
    print("[UE Import] -- Done ---------------------------------------------")


def _import_character_transform(
        data: list, track_paths: list, t: Timing, obj, strip, slot, *, scale_factor: float = 0.01) -> bool:
    """Write an actor's authored world transform into its object action."""
    section = None
    for track_path in track_paths:
        section = get_transform_section(data, track_path)
        if section is not None:
            break
    if section is None:
        return False

    props = section.get("Properties", {})

    def _curve(name: str) -> list:
        return extract_curve(props.get(name, {}), t.tick_num, t.scene_fps)

    def _default(name: str, fallback: float) -> float:
        return props.get(name, {}).get("DefaultValue", fallback)

    channels = {
        "tx": _curve("Translation"),    "ty": _curve("Translation[1]"),
        "tz": _curve("Translation[2]"), "rx": _curve("Rotation"),
        "ry": _curve("Rotation[1]"),    "rz": _curve("Rotation[2]"),
        "sx": _curve("Scale"),          "sy": _curve("Scale[1]"),
        "sz": _curve("Scale[2]"),
    }
    defaults = {
        "tx": _default("Translation", 0.0),    "ty": _default("Translation[1]", 0.0),
        "tz": _default("Translation[2]", 0.0), "rx": _default("Rotation", 0.0),
        "ry": _default("Rotation[1]", 0.0),    "rz": _default("Rotation[2]", 0.0),
        "sx": _default("Scale", 1.0),          "sy": _default("Scale[1]", 1.0),
        "sz": _default("Scale[2]", 1.0),
    }
    def _frames(*names: str) -> list[float]:
        result = sorted({key["frame"] for name in names for key in channels[name]})
        if not result:
            return [t.start_frame]
        if result[0] > t.start_frame:
            result.insert(0, t.start_frame)
        return result

    def _value(name: str, frame: float) -> float:
        curve = channels[name]
        # ``val_at`` deliberately treats a channel's first key as its default.
        # Actor transforms need the serialized DefaultValue before that first key.
        if not curve or frame < curve[0]["frame"] - 1e-6:
            return defaults[name]
        return val_at(curve, frame, defaults[name])

    def _key(value: float, frame: float, *source_curves: list) -> dict:
        interpolation = next(
            (interp_at(curve, frame) for curve in source_curves if curve),
            INTERP_CONSTANT,
        )
        return {"frame": frame, "value": value, "interp": interpolation,
                "arrive": 0.0, "leave": 0.0}

    obj.rotation_mode = "XYZ"

    def _write_transform_group(data_path: str, names: tuple[str, str, str], convert) -> None:
        group_frames = _frames(*names)
        keys = [[], [], []]
        for frame in group_frames:
            value = convert(*(_value(name, frame) for name in names))
            for index in range(3):
                keys[index].append(_key(value[index], frame, *(channels[name] for name in names)))
        for index in range(3):
            _write_keys(strip, slot, data_path, index, keys[index])
            _apply_interp(strip, slot, data_path, index, keys[index])

    # Write each transform family on its own keyframe timeline.
    _write_transform_group("location", ("tx", "ty", "tz"),
                           lambda x, y, z: (x * scale_factor, -y * scale_factor, z * scale_factor))
    _write_transform_group("rotation_euler", ("rx", "ry", "rz"), ue_actor_rot_to_bl_euler)
    _write_transform_group("scale", ("sx", "sy", "sz"), lambda x, y, z: (x, y, z))
    return True


def _import_characters_explicit_sections(
        data: list, t: Timing, scene, scene_name: str,
        cut_frames: dict | None = None) -> None:
    """
    Import character animation from explicit MovieSceneSkeletalAnimationSection
    entries instead of inferring actions from action-name prefixes.
    """
    tick_num, display_rate = t.tick_num, t.scene_fps

    # Prefer EndCinema BindingReferences, falling back to UE4 MovieScene Possessables.
    uuid_to_cid = _parse_actor_names(data, scene_name)
    uuid_to_trks = _parse_obj_bindings(data)
    character_bindings = {
        possessable["Guid"]
        for item in data if item.get("Type") == "MovieScene"
        for possessable in item.get("Properties", {}).get("Possessables", [])
        if _possessed_class_name(possessable) in {"Character", "EndCharacter"}
    }

    action_index = _build_action_lookup() if ASSIGN_ACTIONS else None
    processed = 0
    for uuid, cid in uuid_to_cid.items():
        obj = _find_obj(cid, scene)
        if obj is None:
            continue

        print(f"[UE Import]   '{cid}' -> '{obj.name}'")
        processed += 1

        if CLEAR_EXISTING_CHARACTER_ANIMATION:
            _clear_animation_state(obj)

        ad = obj.animation_data_create()
        ad.use_nla = True

        if ASSIGN_ACTIONS:
            sections = _skeletal_sections_for_binding(
                data, uuid_to_trks.get(uuid, []), tick_num, display_rate)

            if sections:
                body_sections = [s for s in sections
                                 if FACE_SLOT_KEYWORD not in s["slot_name"]]
                face_sections = [s for s in sections
                                 if FACE_SLOT_KEYWORD in s["slot_name"]]

                track_groups = (
                    ("facial", face_sections),
                    ("body", body_sections),
                )

                for group_name, group_sections in track_groups:
                    if not group_sections:
                        continue

                    nla_track = _ensure_nla_track(ad, f"{cid}_{group_name}_animation")

                    for sec in group_sections:
                        action = _find_action_by_name(sec["anim_name"], action_index)
                        if action is None:
                            print(f"[UE Import]     WARNING missing action '{sec['anim_name']}'")
                            continue

                        anim_slot = next(
                            (s for s in action.slots if s.target_id_type == "OBJECT"),
                            action.slots[0] if action.slots else None,
                        )

                        try:
                            action_start, action_end = action.frame_range
                            _trim_previous_strip_for_overlap(nla_track, sec["start_frame"])
                            nla_strip = nla_track.strips.new(
                                action.name, start=math.floor(sec["start_frame"]), action=action)
                            if hasattr(nla_strip, "action_frame_start"):
                                nla_strip.action_frame_start = float(action_start)
                            if hasattr(nla_strip, "action_frame_end"):
                                nla_strip.action_frame_end = float(action_end)
                            nla_strip.frame_start = sec["start_frame"]
                            nla_strip.frame_end = (
                                sec["end_frame"] if sec["has_explicit_end"] else
                                sec["start_frame"] + (float(action_end) - float(action_start))
                            )
                            if hasattr(nla_strip, "blend_type"):
                                nla_strip.blend_type = "REPLACE"
                            if hasattr(nla_strip, "extrapolation"):
                                nla_strip.extrapolation = "HOLD_FORWARD"
                            if anim_slot and hasattr(nla_strip, "action_slot"):
                                nla_strip.action_slot = anim_slot
                            print(
                                f"[UE Import]     '{action.name}' -> {nla_track.name} "
                                f"f{sec['start_frame']:.1f}-{sec['end_frame']:.1f}"
                            )
                        except Exception as exc:
                            print(f"[UE Import]     WARNING '{action.name}': {exc}")
            else:
                print(f"[UE Import]     No skeletal sections for '{cid}' - skipped")

        vis_lo, vis_hi = t.start_frame, t.end_frame
        vis_curve = None

        for tp in uuid_to_trks.get(uuid, []):
            track = item_at_path(data, tp)
            if track is None or track["Type"] not in {
                    "EndCinemaVisibilityTrack", "MovieSceneVisibilityTrack"}:
                continue
            for sec_ref in track["Properties"].get("Sections", []):
                sec = item_at_path(data, sec_ref["ObjectPath"])
                if sec is None or sec["Type"] != "MovieSceneBoolSection":
                    continue
                lo_t, hi_t = _section_time_bounds(sec.get("Properties", {}))
                if lo_t is not None:
                    vis_lo = ue_tick_to_frame(lo_t, tick_num, display_rate)
                if hi_t is not None:
                    vis_hi = ue_tick_to_frame(hi_t, tick_num, display_rate)
                vis_curve = sec["Properties"].get("BoolCurve") or None
                break
            break

        # Mid-scene visibility lives on BoolCurve rather than SectionRange; invert for hide_viewport.
        curve_keys = [
            {**key, "value": 0.0 if bool(key["value"]) else 1.0,
             "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0}
            for key in _extract_default_or_bool_curve(
                vis_curve or {}, tick_num, display_rate)
        ]

        if curve_keys:
            vis_keys = curve_keys
            if vis_keys[0]["frame"] > t.start_frame:
                vis_keys.insert(0, {"frame": t.start_frame, "value": vis_keys[0]["value"],
                                    "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0})
        else:
            vis_keys = [
                {"frame": vis_lo - 1, "value": 1.0, "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0},
                {"frame": vis_lo, "value": 0.0, "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0},
                {"frame": vis_hi - 1, "value": 0.0, "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0},
                {"frame": vis_hi, "value": 1.0, "interp": INTERP_CONSTANT, "arrive": 0.0, "leave": 0.0},
            ]

        _, vis_slot, vis_strip = _setup_action(obj, "OBJECT", cid + "_vis")
        for path in ("hide_viewport", "hide_render"):
            _write_keys(vis_strip, vis_slot, path, 0, vis_keys)
            _apply_interp(vis_strip, vis_slot, path, 0, vis_keys)

        if uuid in character_bindings and obj.type == "ARMATURE":
            # Character clips already place Trans in world space; clear object transform to avoid doubling.
            obj.location = (0.0, 0.0, 0.0)
            obj.rotation_euler = (0.0, 0.0, 0.0)
            obj.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            obj.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
            obj.scale = (1.0, 1.0, 1.0)
            print(f"[UE Import]     world-space skeletal motion -> {obj.name}; object transform reset")
        elif _import_character_transform(
                data, uuid_to_trks.get(uuid, []), t, obj, vis_strip, vis_slot):
            print(f"[UE Import]     authored 3D transform -> {obj.name}")

    print(f"[UE Import] Characters: {processed} actor(s) processed.")


if __name__ == "__main__":
    import_ue_cutscene(FILE_PREFIX)
