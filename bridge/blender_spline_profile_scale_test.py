"""Numeric checks for component-frame scale, taper, transforms and migration."""
import importlib.util
import json
import math
from pathlib import Path
import tempfile

import bpy
import numpy as np
from mathutils import Euler, Matrix, Quaternion, Vector

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spline_generator", ROOT / "addon/formats/ue_map/spline_deformation.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

if not generator.available():
    print("SPLINE_PROFILE_VERSION_GUARD_OK", bpy.app.version_string)
    raise SystemExit


def world_points(source):
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = source.evaluated_get(depsgraph)
    output = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        assert len(output.uv_layers) == 1 and len(output.materials) == 1
        return np.array([tuple(evaluated.matrix_world @ vertex.co) for vertex in output.vertices])
    finally:
        evaluated.to_mesh_clear()


def bezier(controls, t):
    a, b, c, d = controls
    s = 1 - t
    position = a * s**3 + b * (3*s*s*t) + c * (3*s*t*t) + d * t**3
    tangent = ((b-a) * s*s + (c-b) * (2*s*t) + (d-c) * t*t).normalized()
    return position, tangent


canonical = [(x, y, z) for x in (3., 3.5, 4., 4.5, 5.)
             for y, z in ((0., 0.), (1., 0.), (0., 1.))]
controls = [Vector(v) for v in ((0, 0, 0), (1, 4, 1), (8, -2, 2), (10, 3, 4))]
material = bpy.data.materials.new("ProfileMaterial")
parent = bpy.data.objects.new("RotatedNonuniformParent", None)
bpy.context.scene.collection.objects.link(parent)
parent.location = (11, -7, 3)
parent.rotation_euler = (.3, -.4, .7)
parent.scale = (1.7, .6, 2.3)
component = Matrix.LocRotScale(Vector((2, -1, .5)), Euler((.2, -.3, .4)).to_quaternion(), Vector((.8, 2.1, 1.3)))
component[0][1] += .25  # A complete matrix must retain shear as well as scale.

for axis in ("X", "Y", "Z"):
    ue = [(x, y, z) if axis == "X" else (-y, x, z) if axis == "Y" else (-z, y, x)
          for x, y, z in canonical]
    # Canonical prepared Y is -UE Y, matching the established forward-axis setup.
    coords = [(x, -y, z) for x, y, z in ue]
    mesh = bpy.data.meshes.new("Profile" + axis)
    mesh.from_pydata(coords, [], [(i, i+1, i+2) for i in range(0, len(coords), 3)])
    mesh.uv_layers.new(name="UV0")
    mesh.materials.append(material)
    source = bpy.data.objects.new("Profile" + axis, mesh)
    bpy.context.scene.collection.objects.link(source)
    data = bpy.data.curves.new("ProfileCurve" + axis, "CURVE")
    data.dimensions = "3D"
    data.use_path = False
    curve = bpy.data.objects.new("NODE_Profile" + axis, data)
    bpy.context.scene.collection.objects.link(curve)
    curve.parent = parent
    for segment_index in range(2):
        spline = data.splines.new("BEZIER")
        spline.bezier_points.add(1)
        a, d = spline.bezier_points
        for point in (a, d):
            point.handle_left_type = point.handle_right_type = "FREE"
        shifted = [point + Vector((0, segment_index * 9, 0)) for point in controls]
        a.co, a.handle_right = component @ shifted[0], component @ shifted[1]
        d.handle_left, d.co = component @ shifted[2], component @ shifted[3]
        a.handle_left = a.co - (a.handle_right - a.co)
        d.handle_right = d.co + (d.co - d.handle_left)
    params = [((2., .5), (.5, 3.)), ((-1., 2.), (1., 0.))]

    def metadata(smooth=False):
        # Deliberately reverse metadata order: SplineIndices is authoritative.
        return json.dumps([{"SplineIndices": [i], "ComponentToCurve": [list(row) for row in component],
            "Properties": {"ForwardAxis": axis, "bSmoothInterpRollScale": smooth,
                "SplineParams": {"StartRoll": -.2, "EndRoll": .7, "StartScale": dict(zip(("X", "Y"), params[i][0])),
                                 "EndScale": dict(zip(("X", "Y"), params[i][1]))}}}
            for i in (1, 0)])

    data["ue_spline_segments"] = metadata()
    generator.place_source_at_curve_origin(source, curve)
    modifier = generator.attach_modifier(source, curve, use_segment_profiles=True)
    for smooth in (False, True):
        data["ue_spline_segments"] = metadata(smooth)
        generator.attach_modifier(source, curve, use_segment_profiles=True)
        actual = world_points(source)
        expected = []
        for segment_index, (start, end) in enumerate(params):
            piece = []
            for x, y, z in canonical:
                t = (x - 3) / 2
                blend = t*t*(3-2*t) if smooth else t
                width = start[0] + (end[0] - start[0]) * blend
                height = start[1] + (end[1] - start[1]) * blend
                center, tangent = bezier(controls, t)
                side = Vector((0, 0, 1)).cross(tangent).normalized()
                up = tangent.cross(side).normalized()
                angle = -.2 + .9*blend + {"X": 0., "Y": math.pi/2, "Z": -math.pi/2}[axis]
                rotation = Quaternion(tangent, angle)
                side, up = rotation @ side, rotation @ up
                # Imported Y is negated before preparation for all three axes.
                point = center + Vector((0, segment_index * 9, 0)) - side * (y*width) + up * (z*height)
                piece.append(tuple(curve.matrix_world @ component @ point))
            expected.extend(piece * 2)  # Preserve the authored two instances per span.
        assert actual.shape == (len(canonical)*4, 3), actual.shape
        np.testing.assert_allclose(actual, expected, atol=5e-5,
            err_msg=f"axis={axis}, smooth={smooth}")
    unchanged = [tuple(v.co) for v in mesh.vertices]
    np.testing.assert_allclose(unchanged, coords, atol=1e-6)
    assert tuple(source.scale) == (1., 1., 1.)
    assert len(curve.modifiers) == 1 and len(source.modifiers) == 1
    # Per-source profile controls survive a rerun and leave every centerline unchanged.
    generator.set_input(modifier, "Width scale", 1.5)
    before = world_points(source)
    assert generator.attach_modifier(source, curve, use_segment_profiles=True) == modifier
    np.testing.assert_allclose(world_points(source), before, atol=1e-6)
    generator.set_input(modifier, "Width scale", 1.)
    print("SPLINE_PROFILE_AXIS_OK", axis)

# Migration removes only a matching generated scale, including singular old averages.
source[generator._AVERAGE_SCALE_KEY] = (1.5, 1.5, .5)
source.scale = (1.5, 1.5, .5)
generator.attach_modifier(source, curve, use_segment_profiles=True)
assert tuple(source.scale) == (1., 1., 1.)
source.scale = (2., 3., 4.)
generator.apply_to_imported_sources([source], use_segment_profiles=True)  # No source marker yet, so explicit migration below.
generator.initialize_average_scale(source, curve, force=True)
assert tuple(source.scale) == (2., 3., 4.)
del source["ue_spline_object_scale_migration"]
generator.initialize_average_scale(source, curve)
assert tuple(source.scale) == (2., 3., 4.)
assert source.get("ue_spline_scale_migration_warning")

# Invalid metadata disables old profile data rather than leaving stale scales active.
data["ue_spline_segments"] = 'not JSON'
assert not generator.prepare_profile_data(curve)
assert curve.get("ue_spline_profile_warning")
assert not curve.modifiers[0].show_viewport
data["ue_spline_segments"] = metadata()
assert generator.prepare_profile_data(curve)
assert curve.modifiers[0].show_viewport
assert "ue_spline_profile_warning" not in curve

# Parent edits act on the complete deformed geometry, including its profile.
source.scale = (1., 1., 1.)
before = world_points(source)
old_curve_world = curve.matrix_world.copy()
parent.rotation_euler.y += .35
parent.scale = (.9, 2.2, 1.4)
bpy.context.view_layer.update()
delta = curve.matrix_world @ old_curve_world.inverted()
expected = [tuple(delta @ Vector(point)) for point in before]
np.testing.assert_allclose(world_points(source), expected, atol=5e-5)

# Editing handles changes the exact deformation without rebuilding metadata.
before = world_points(source)
data.splines[0].bezier_points[0].handle_right.z += 2.
data.update_tag()
after = world_points(source)
assert np.max(np.abs(before-after)) > .1
np.testing.assert_allclose(before[[0, 12]], after[[0, 12]], atol=1e-5)

# Ordinary reruns disconnect/remove the opt-in curve data modifier. Enabling
# the saved fallback again restores the full result without adding objects.
object_count = len(bpy.data.objects)
generator.attach_modifier(source, curve)
assert not curve.modifiers
generator.attach_modifier(source, curve, use_segment_profiles=True)
assert len(curve.modifiers) == 1 and len(bpy.data.objects) == object_count
np.testing.assert_allclose(world_points(source), after, atol=1e-5)

# Both graphs and their links remain functional after saving/reopening a blend.
source_name = source.name
with tempfile.TemporaryDirectory(prefix="spline_profile_") as directory:
    path = str(Path(directory) / "profile.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    np.testing.assert_allclose(world_points(bpy.data.objects[source_name]), after, atol=1e-6)
print("SPLINE_PROFILE_SCALE_OK", bpy.app.version_string)
