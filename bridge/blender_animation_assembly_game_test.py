"""Read-only game smoke; configuration paths/keys stay in an ignored JSON file."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
addon.register()
from addon.core.profiles import GamePaths
from addon.core.blender import skeletons
from addon.formats.unreal_mesh.session import GenericSession
from addon.formats.unreal_mesh.animation_assemblies import import_assembly

parser = argparse.ArgumentParser()
parser.add_argument("--config", required=True)
parser.add_argument("--game", required=True)
parser.add_argument("--class", dest="asset_class", default="AnimMontage", choices=("AnimMontage", "AnimComposite"))
parser.add_argument("--asset")
parser.add_argument("--output")
args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
config = json.loads(Path(args.config).read_text())[args.game]
paths = GamePaths(config["root"], config.get("oodle", ""), config.get("usmap", ""), config.get("key", ""))
with GenericSession(paths, config["version"]) as mounted:
    assets = mounted.request({"action": "generic_asset_index", "assetClass": args.asset_class})["index"]["assets"] if not args.asset else [{"path": args.asset}]
    failures = []
    for item in assets[:30]:
        path = item["path"]
        try:
            payload = mounted.animation_asset(path)
            skeleton = mounted.skeleton_asset(payload["skeletonPath"])
            armature = skeletons.build_armature_from_bones(bpy.context, "AssemblyGameFixture", skeletons._bones_from_gargoyle(skeleton),
                scale_factor=.01, preserve_ue_axis_order=True, face_y_forward=False, game_features=False)
            armature["ue_skeleton_path"], armature["ue_import_scale"] = payload["skeletonPath"], .01
            result = import_assembly(armature, path, payload, mounted, scene=bpy.context.scene, start_frame=1)
            assert result[2] > 0
            assert len(armature.animation_data.nla_tracks) == len(payload["segments"])
            samples = []
            for seconds in (0, float(payload["duration"])/2, max(0,float(payload["duration"])-.01)):
                frame = 1 + seconds * bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
                bpy.context.scene.frame_set(int(frame), subframe=frame % 1)
                bpy.context.view_layer.update()
                positions = [tuple(bone.head) for bone in armature.pose.bones]
                assert all(math.isfinite(x) for position in positions for x in position)
                samples.append(positions)
            motion = max(math.dist(first, later) for first, later in zip(samples[0], samples[1]))
            assert motion > 1e-7, "Selected smoke fixture has no evaluated midpoint motion"
            index = mounted.request({"action": "generic_animation_index", "skeletonAssetPath": payload["skeletonPath"]})["index"]
            assert path in index["paths"] and index["assetTypes"][path] == args.asset_class
            report = {"game":args.game,"path":path,"kind":payload["kind"],"segments":len(payload["segments"]),
                      "sections":len(payload["sections"]),"sourceActions":len({s["assetPath"] for s in payload["segments"]}),
                      "keys":result[2],"bones":len(armature.pose.bones),"indexAssets":len(index["paths"]),
                      "midpointBoneMotion":motion,"warnings":payload["warnings"],"priorFailures":failures}
            if args.output:
                Path(args.output).write_text(json.dumps(report,indent=2))
            print("ANIMATION_ASSEMBLY_GAME_OK", json.dumps(report), flush=True)
            break
        except Exception as exc:
            failures.append({"path":path,"error":str(exc)})
    else:
        raise AssertionError("No usable assembly: " + json.dumps(failures or {"assets":len(assets)}))
