"""Headless montage/composite timing, slot, rollback and cache fixtures."""
import copy
import json
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import addon
addon.register()
from addon.core.blender import skeletons
from addon.formats.unreal_mesh import animations
from addon.formats.unreal_mesh.animation_assemblies import import_assembly

SOURCE = "/Game/Assembly/Robot_Skeleton.Robot_Skeleton"
BONES = [{"name": "Root", "parentIndex": -1, "translation": [0, 0, 0],
          "rotation": [0, 0, 0, 1], "scale": [1, 1, 1]}]


class Source:
    calls = []
    def animation_asset(self, path):
        self.calls.append(path)
        return {"name": "TwoSecondClip", "linkedSkeletonPath": SOURCE if "Bad" not in path else "Other",
                "referenceSkeleton": {"bones": BONES}, "numFrames": 41,
                "framesPerSecond": 40, "duration": 1, "sourceDuration": 2, "rateScale": 2,
                "tracks": [{"boneName": "Root", "translations": [[frame*5, 0, 0] for frame in range(41)],
                            "rotations": [[0, 0, 0, 1]]*41, "scales": [[1, 1, 1]]*41}]}


def rig(name):
    result = skeletons.build_armature_from_bones(bpy.context, name, skeletons._bones_from_gargoyle({"bones": BONES}),
        scale_factor=0.01, preserve_ue_axis_order=True, face_y_forward=False, game_features=False)
    result["ue_skeleton_path"], result["ue_import_scale"] = SOURCE, 0.01
    return result


def x(armature, frame):
    bpy.context.scene.frame_set(int(frame), subframe=frame % 1)
    bpy.context.view_layer.update()
    return armature.pose.bones["Root"].matrix.translation.x


bpy.context.scene.render.fps = 24
bpy.context.scene.render.fps_base = 1
assembly = {"kind": "AnimMontage", "name": "FixtureMontage", "segments": [
    {"assetPath": "Clip", "slot": "Body", "start": 0, "sourceStart": .5, "sourceEnd": 1.5, "playRate": 2, "loops": 2},
    {"assetPath": "Clip", "slot": "Face", "start": 0, "sourceStart": 0, "sourceEnd": 2, "playRate": -1, "loops": 1}],
    "sections": [{"name": "Loop", "start": .5, "next": "Loop"}], "duration": 2}
body = rig("BodyFixture")
source = Source()
import_assembly(body, "Montage", assembly, source, start_frame=5)
assert source.calls == ["Clip"]  # Shared source Action within the assembly.
assert body.animation_data.action is None
tracks = list(body.animation_data.nla_tracks)
assert len(tracks) == 2 and not tracks[0].mute and tracks[1].mute
assert abs(tracks[0].strips[0].frame_start-5) < 1e-5
assert abs(tracks[0].strips[0].frame_end-29) < 1e-5
for frame, expected in ((5, .5), (11, 1), (17.001, .500083), (28, 1.4166667)):
    assert abs(x(body, frame)-expected) < .002, (frame, x(body, frame), expected)
metadata = json.loads(body["ue_animation_assemblies"])[0]
assert metadata["sections"][0]["next"] == "Loop" and metadata["playback"] == "authored_linear_layout"
assert any(marker.name.endswith(": Loop") and marker.frame == 17 for marker in bpy.context.scene.timeline_markers)

face = rig("FaceFixture")
import_assembly(face, "Montage", assembly, Source(), start_frame=5, slot_name="face")
assert face.animation_data.nla_tracks[0].mute and not face.animation_data.nla_tracks[1].mute
for frame, expected in ((5, 2), (17, 1.5), (41, .5)):
    assert abs(x(face, frame)-expected) < .002, (frame, x(face, frame), expected)

composite = rig("CompositeFixture")
payload = copy.deepcopy(assembly)
payload["kind"], payload["name"] = "AnimComposite", "FixtureComposite"
payload["segments"] = [dict(payload["segments"][0], slot="DefaultSlot", start=.25, loops=1)]
payload["sections"] = []
import_assembly(composite, "Composite", payload, Source(), start_frame=3)
assert abs(composite.animation_data.nla_tracks[0].strips[0].frame_start-9) < 1e-5
assert abs(x(composite, 15)-1) < .002

# Failure after the first valid segment must restore existing tracks, Actions,
# markers, metadata, active action and pose rotation modes.
old = animations.import_animation_asset(body, "Old", Source().animation_asset("Old"))[0]
body.pose.bones["Root"].rotation_mode = "XYZ"
before = (len(body.animation_data.nla_tracks), len(bpy.data.actions), len(bpy.context.scene.timeline_markers), body["ue_animation_assemblies"])
invalid = copy.deepcopy(assembly)
invalid["segments"][1]["assetPath"] = "BadSkeleton"
try:
    import_assembly(body, "Bad", invalid, Source())
    raise AssertionError("Skeleton mismatch accepted")
except ValueError:
    assert before == (len(body.animation_data.nla_tracks), len(bpy.data.actions), len(bpy.context.scene.timeline_markers), body["ue_animation_assemblies"])
    assert body.animation_data.action == old and body.pose.bones["Root"].rotation_mode == "XYZ"
print("ANIMATION_ASSEMBLY_FIXTURES_OK: trim, rate, loops, reverse, slot muting, section cycles, composite, rollback")
