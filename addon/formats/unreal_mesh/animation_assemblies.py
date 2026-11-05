"""Editable, finite AnimMontage/AnimComposite layouts on generic package rigs."""

import json
import math

import bpy


def _number(value, name):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"Non-finite animation assembly {name}")
    return value


def _source_clip(animation):
    """Actions use authored sequence seconds; segment rates are applied by NLA.

    The normal standalone exporter has already incorporated RateScale into
    its sample rate and duration. Undo that timing here to avoid applying the
    source sequence rate twice through FAnimSegment.GetValidPlayRate.
    """
    clip = dict(animation)
    rate = abs(float(clip.get("rateScale") or 1))
    duration = float(clip.get("sourceDuration") or float(clip.get("duration") or 0) * rate)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Assembly source sequence has no positive authored duration")
    count = max(1, int(clip.get("numFrames") or 1))
    clip["framesPerSecond"] = (count - 1) / duration if count > 1 else 30.0
    clip["duration"] = duration
    return clip


def import_assembly(armature, virtual_path, assembly, mounted, *, scene=None,
                    start_frame=1, scale_factor=None, replace_current_action=True,
                    use_fake_user=True, slot_name=""):
    """Import authored linear layout once; preserve section links as metadata.

    Unreal slots require an animation graph to blend. Only the requested slot
    (or first authored slot) plays initially; the other slot tracks are muted.
    No montage section graph is followed, so section cycles cannot hang import.
    """
    from . import animations

    scene = scene or bpy.context.scene
    if armature is None or armature.type != "ARMATURE":
        raise ValueError("Select an imported armature for the animation assembly")
    segments = list(assembly.get("segments") or [])
    if not segments or len(segments) > 10000:
        raise ValueError("Animation assembly must contain between 1 and 10,000 segments")
    slots = list(dict.fromkeys(str(segment.get("slot") or "DefaultSlot") for segment in segments))
    selected = next((slot for slot in slots if slot.casefold() == slot_name.strip().casefold()), None) if slot_name.strip() else slots[0]
    if selected is None:
        raise ValueError("Montage slot was not found: " + slot_name + "; available: " + ", ".join(slots))
    fps = scene.render.fps / scene.render.fps_base
    data = armature.animation_data_create()
    old_action = data.action
    old_slot = getattr(data, "action_slot", None)
    old_rotation_modes = {bone.name: bone.rotation_mode for bone in armature.pose.bones}
    added_tracks, added_actions, added_markers = [], [], []
    cache = {}
    warnings = list(assembly.get("warnings") or [])
    if len(slots) > 1:
        warnings.append("Only slot '" + selected + "' is enabled; other slots need an authored animation graph blend.")
    if any(not track.mute for track in data.nla_tracks):
        warnings.append("Existing unmuted NLA tracks were retained and can affect assembly playback.")
    if old_action is not None and not replace_current_action:
        warnings.append("The active Action was retained and can override NLA playback.")
    metadata_before = armature.get("ue_animation_assemblies")
    try:
        for index, segment in enumerate(segments):
            path = str(segment.get("assetPath") or "")
            if not path:
                raise ValueError("Animation assembly segment has no source asset")
            if path.casefold() not in cache:
                animation = _source_clip(mounted.animation_asset(path))
                result = animations.import_animation_asset(armature, path, animation, start_frame=0,
                    replace_current_action=False, use_fake_user=use_fake_user, scene=scene, scale_factor=scale_factor)
                cache[path.casefold()] = (result, animation)
                added_actions.append(result[0])
            result, animation = cache[path.casefold()]
            action = result[0]
            lo = _number(segment.get("sourceStart", 0), "source start")
            hi = _number(segment.get("sourceEnd"), "source end")
            rate = _number(segment.get("playRate", 1), "play rate")
            position = _number(segment.get("start", 0), "start")
            loops = int(segment.get("loops") or 1)
            if lo < 0 or hi <= lo or hi > animation["duration"] + 0.001 or abs(rate) < 1e-8 or position < -0.001 or not 1 <= loops <= 10000:
                raise ValueError("Invalid animation assembly trim, rate, start or loop count")
            slot = str(segment.get("slot") or "DefaultSlot")
            track = data.nla_tracks.new()
            added_tracks.append(track)
            track.name = f"UE {assembly.get('name') or 'Assembly'} | {slot} [{index+1}]"
            track.mute = slot != selected
            start = start_frame + max(0, position) * fps
            strip = track.strips.new(action.name, math.floor(start), action)
            if hasattr(strip, "action_slot") and len(action.slots):
                strip.action_slot = action.slots[0]
            strip.extrapolation, strip.blend_type = "NOTHING", "REPLACE"
            strip.use_auto_blend = False
            strip.blend_in = strip.blend_out = 0
            strip.action_frame_start, strip.action_frame_end = lo * fps, hi * fps
            strip.repeat = loops
            strip.scale = 1 / abs(rate)
            if abs(strip.repeat-loops) > 1e-5 or abs(strip.scale * abs(rate)-1) > 1e-4:
                raise ValueError("Animation assembly loop count or rate exceeds Blender's NLA limits")
            strip.use_reverse = rate < 0
            strip.frame_start = start
            # Set the final endpoint explicitly: Blender property update order
            # can otherwise retain a stale strip length after trim/repeat edits.
            strip.frame_end = start + (hi - lo) * loops / abs(rate) * fps
        for section in assembly.get("sections") or []:
            time = _number(section.get("start", 0), "section time")
            marker = scene.timeline_markers.new(
                f"UE {assembly.get('name') or 'Assembly'}: {section.get('name') or 'Section'}",
                frame=round(start_frame + time * fps))
            added_markers.append(marker)
        if replace_current_action:
            data.action = None
        records = json.loads(metadata_before or "[]")
        records.append({"path": virtual_path, "kind": assembly.get("kind"), "selectedSlot": selected,
                        "slots": slots, "sections": assembly.get("sections") or [],
                        "tracks": [track.name for track in added_tracks], "warnings": warnings,
                        "playback": "authored_linear_layout", "startFrame": start_frame})
        armature["ue_animation_assemblies"] = json.dumps(records, ensure_ascii=False)
        for warning in warnings:
            print(f"[Unreal animation WARNING] {virtual_path}: {warning}")
        results = [result for result, _ in cache.values()]
        return results[0][0], sum(r[1] for r in results), sum(r[2] for r in results), sum(r[3] for r in results)
    except Exception:
        for marker in added_markers:
            scene.timeline_markers.remove(marker)
        for track in reversed(added_tracks):
            data.nla_tracks.remove(track)
        for action in added_actions:
            bpy.data.actions.remove(action)
        data.action = old_action
        if old_action is not None and old_slot is not None:
            data.action_slot = old_slot
        for name, mode in old_rotation_modes.items():
            armature.pose.bones[name].rotation_mode = mode
        if metadata_before is None:
            if "ue_animation_assemblies" in armature:
                del armature["ue_animation_assemblies"]
        else:
            armature["ue_animation_assemblies"] = metadata_before
        raise
