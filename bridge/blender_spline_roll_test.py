"""Compare editable tilt deformation to UE 4.27's slice-transform equations."""
import importlib.util
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Matrix, Quaternion, Vector

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"addon/formats/ue_map/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


splines, generator = load("splines"), load("spline_deformation")


def xyz(v):
    return dict(zip(("X", "Y", "Z"), v))


def reflected(v):
    return Vector((v[0], -v[1], v[2]))


def positions(source):
    bpy.context.view_layer.update()
    evaluated = source.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        assert len(mesh.uv_layers) == 1
        return np.array([tuple(evaluated.matrix_world @ v.co) for v in mesh.vertices])
    finally:
        evaluated.to_mesh_clear()


def oracle(params, axis, t, transverse, smooth=False):
    def v(key):
        value = params.get(key) or {}
        return Vector(tuple(value.get(axis, 0.) for axis in ("X", "Y", "Z")))
    a, b, ta, tb = (v(key) for key in ("StartPos", "EndPos", "StartTangent", "EndTangent"))
    c = (2*t**3-3*t*t+1)*a + (t**3-2*t*t+t)*ta + (-2*t**3+3*t*t)*b + (t**3-t*t)*tb
    tangent = ((6*t*t-6*t)*a + (3*t*t-4*t+1)*ta + (-6*t*t+6*t)*b + (3*t*t-2*t)*tb).normalized()
    bx = Vector((0, 0, 1)).cross(tangent).normalized()
    by = tangent.cross(bx).normalized()
    blend = t*t*(3-2*t) if smooth else t
    roll = params.get("StartRoll", 0.)*(1-blend) + params.get("EndRoll", 0.)*blend
    x = math.cos(roll)*bx - math.sin(roll)*by
    y = math.cos(roll)*by + math.sin(roll)*bx
    u, v = transverse
    scale0, scale1 = params.get("StartScale") or {}, params.get("EndScale") or {}
    w, h = ((1-blend)*scale0.get(key, 1.) + blend*scale1.get(key, 1.) for key in ("X", "Y"))
    u, v = (u*h, v*w) if axis == "Y" else (u*w, v*h)
    return reflected(c + (u*x+v*y if axis == "X" else u*y+v*x if axis == "Y" else u*x+v*y))


parent = bpy.data.objects.new("RotatedStretchedRoot", None)
bpy.context.scene.collection.objects.link(parent)
parent.location = (5, -7, 3)
parent.rotation_euler = (.3, -.4, .6)
parent.scale = (1.7, .6, 2.1)
cases = 0
for axis in ("X", "Y", "Z"):
    for start, end in ((0., 0.), (math.pi/2, math.pi/2), (-math.pi/2, -math.pi/2), (-.3, .8)):
        params = {"StartPos": xyz((0, 0, 0)), "EndPos": xyz((10, 4, 3)),
                  "StartTangent": xyz((3, 9, 2)), "EndTangent": xyz((8, -4, 1)),
                  "StartRoll": start, "EndRoll": end}
        # Unequal scale on EVERY forward axis catches incorrect global swaps.
        params["StartScale"] = params["EndScale"] = {"X": -1. if start < 0 else 2., "Y": .5}
        smooth = start != end
        curve = splines.create_spline({"Type": "SplineMeshComponent", "Properties": {
            "SplineParams": params, "ForwardAxis": axis, "bSmoothInterpRollScale": smooth}}, "RollFixture", bpy.context.scene.collection, 1.)
        assert curve.data.twist_mode == "Z_UP"
        curve.parent = parent
        transverse = ((0., 0.), (.2, 0.), (0., .3))
        coordinates = [reflected((2*t, u, v) if axis == "X" else (u, 2*t, v) if axis == "Y" else (u, v, 2*t))
                       for t in (0., .25, .5, .75, 1.) for u, v in transverse]
        mesh = bpy.data.meshes.new("RollFixture")
        mesh.from_pydata(coordinates, [], [(i, i+1, i+2) for i in range(0, 15, 3)])
        mesh.uv_layers.new(name="UV0")
        source = bpy.data.objects.new("RollFixture", mesh)
        bpy.context.scene.collection.objects.link(source)
        if generator.available():
            generator.place_source_at_curve_origin(source, curve)
            modifier = generator.attach_modifier(source, curve)
            expected = [tuple(curve.matrix_world @ oracle(params, axis, t, uv, smooth))
                        for t in (0., .25, .5, .75, 1.) for uv in transverse]
            np.testing.assert_allclose(positions(source), expected*2, atol=3e-5,
                                       err_msg=f"axis={axis} roll={start,end}")
            assert not curve.modifiers
            point = curve.data.splines[0].bezier_points[0]
            point.tilt += .2
            edited = point.tilt
            generator.attach_modifier(source, curve)
            assert point.tilt == edited
        cases += 1

# A path quaternion's rotated up direction supplies bank, independently of yaw.
q = Quaternion(Vector((1, 0, 0)), -.4)
points = [{"InVal": i, "OutVal": xyz((10*i, 0, 0)), "ArriveTangent": xyz((10, 0, 0)),
           "LeaveTangent": xyz((10, 0, 0))} for i in (0, 1)]
props = {"SplineCurves": {"Position": {"Points": points}, "Rotation": {"Points": [
    {"InVal": i, "OutVal": {"W": q.w, "X": q.x, "Y": q.y, "Z": q.z}} for i in (0, 1)]}}}
path = splines.create_spline({"Type": "SplineComponent", "Properties": props}, "BankedPath", bpy.context.scene.collection, 1.)
np.testing.assert_allclose([p.tilt for p in path.data.splines[0].bezier_points], (.4, .4), atol=1e-6)
print("SPLINE_ROLL_UE_PARITY_OK", bpy.app.version_string, cases)

if "--dump" in sys.argv and generator.available():
    dump = Path(sys.argv[sys.argv.index("--dump")+1])
    exports = json.loads(dump.read_text(encoding="utf-8-sig"))
    if "--actors" in sys.argv:
        actors = sys.argv[sys.argv.index("--actors")+1].split(",")
        exports = [e for e in exports if any(("."+name+"'") in (e.get("Outer") or {}).get("ObjectName", "") for name in actors)]
    with_scale = "--with-scale" in sys.argv
    report = {"blender": bpy.app.version_string, "spans": 0, "max_vertex_error_meters": 0., "axes": {}}
    report["with_scale"] = with_scale
    for axis in ("X", "Y", "Z"):
        entries = [e for e in exports if e.get("Type") == "SplineMeshComponent"
                   and generator._forward_axis(e.get("Properties", {}).get("ForwardAxis")) == axis]
        if not entries:
            continue
        data = bpy.data.curves.new("DumpRoll"+axis, "CURVE")
        data.dimensions = "3D"
        data.use_path = False
        curve = bpy.data.objects.new("DumpRoll"+axis, data)
        bpy.context.scene.collection.objects.link(curve)
        curve["ue_spline_kind"] = "MESH_SPAN"
        records, expected = [], []
        for i, entry in enumerate(entries):
            original = splines.create_spline(entry, "TemporarySpan", bpy.context.scene.collection, .01)
            target = data.splines.new("BEZIER")
            target.bezier_points.add(1)
            for point, old in zip(target.bezier_points, original.data.splines[0].bezier_points):
                point.handle_left_type = point.handle_right_type = "FREE"
                point.co, point.handle_left, point.handle_right = old.co, old.handle_left, old.handle_right
            old_data = original.data
            bpy.data.objects.remove(original, do_unlink=True)
            bpy.data.curves.remove(old_data)
            props = entry.get("Properties") or {}
            records.append({"Properties": props, "SplineIndices": [i]})
            params = dict(props.get("SplineParams") or {})
            if not with_scale:
                params.pop("StartScale", None)
                params.pop("EndScale", None)
            for key in ("StartPos", "EndPos", "StartTangent", "EndTangent"):
                params[key] = {k: value*.01 for k, value in params.get(key, {}).items()}
            piece = [tuple(oracle(params, axis, t, uv, props.get("bSmoothInterpRollScale", False)))
                     for t in (0., .25, .5, .75, 1.) for uv in ((0., 0.), (.2, 0.), (0., .3))]
            expected.extend(piece*2)
        data["ue_spline_segments"] = json.dumps(records)
        splines.initialize_tilt(curve, force=True)
        coordinates = [reflected((2*t, u, v) if axis == "X" else (u, 2*t, v) if axis == "Y" else (u, v, 2*t))
                       for t in (0., .25, .5, .75, 1.) for u, v in ((0., 0.), (.2, 0.), (0., .3))]
        mesh = bpy.data.meshes.new("DumpProfile"+axis)
        mesh.from_pydata(coordinates, [], [(i, i+1, i+2) for i in range(0, 15, 3)])
        mesh.uv_layers.new(name="UV0")
        source = bpy.data.objects.new("DumpProfile"+axis, mesh)
        bpy.context.scene.collection.objects.link(source)
        modifier = generator.attach_modifier(source, curve)
        if not with_scale:
            generator.set_input(modifier, "Scale", (1., 1., 1.))  # Isolate roll from averaged scale.
        actual = positions(source)
        assert actual.shape == np.asarray(expected).shape
        error = float(np.max(np.linalg.norm(actual - expected, axis=1)))
        report["axes"][axis] = {"spans": len(entries), "max_vertex_error_meters": error}
        report["spans"] += len(entries)
        report["max_vertex_error_meters"] = max(report["max_vertex_error_meters"], error)
    print("DUMP_ROLL_PARITY", json.dumps(report))
    if "--report" in sys.argv:
        Path(sys.argv[sys.argv.index("--report")+1]).write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert report["max_vertex_error_meters"] < .003, report
