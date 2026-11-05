"""Regression checks for retiring averaged object scale and straight profiles."""
import importlib.util
import json
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spline_generator", ROOT / "addon/formats/ue_map/spline_deformation.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

data = bpy.data.curves.new("ScaleFixture", "CURVE")
data.dimensions = "3D"
data.use_path = False
spline = data.splines.new("BEZIER")
spline.bezier_points.add(1)
curve = bpy.data.objects.new("NODE_ScaleFixture", data)
bpy.context.scene.collection.objects.link(curve)
mesh = bpy.data.meshes.new("ScaleFixture")
coords = [(x, y, z) for x in (0, 1, 2) for y, z in ((0, 0), (1, 0), (0, 1))]
mesh.from_pydata(coords, [], [(0, 1, 2), (3, 4, 5), (6, 7, 8)])
mesh.uv_layers.new(name="UV0")
source = bpy.data.objects.new("ScaleFixture", mesh)
bpy.context.scene.collection.objects.link(source)
source["ue_spline_source"] = True
source["ue_spline_curve_object"] = curve


def metadata(params):
    data["ue_spline_segments"] = json.dumps([{"Properties": {"SplineParams": params}}])


if generator.available():
    # Cooked settings from the two reported Midnight Motorist actors. Enum
    # strings and numeric encodings must produce the same prepared XYZ scale.
    for axis, native, expected in (("X", (-1., 1.), (1., -1., 1.)),
                                  ("Y", (4., 32.), (4., 32., 4.)),
                                  ("Z", (4., 32.), (4., 32., 4.)),
                                  (0, (-1., 1.), (1., -1., 1.)),
                                  (1, (4., 32.), (4., 32., 4.)),
                                  (2, (4., 32.), (4., 32., 4.))):
        data["ue_spline_segments"] = json.dumps([{"Properties": {"ForwardAxis": axis,
            "SplineParams": {"StartScale": dict(zip(("X", "Y"), native)),
                             "EndScale": dict(zip(("X", "Y"), native))}}}])
        assert generator.average_profile_scale(curve) == expected
    metadata({"StartScale": {"X": 2, "Y": .5}, "EndScale": {"X": 2, "Y": .5}})
    modifier = generator.attach_modifier(source, curve)
    scale_socket = next(s for s in modifier.node_group.interface.items_tree
                        if s.item_type == "SOCKET" and s.in_out == "INPUT" and s.name == "Scale")
    actual_scale = (getattr(modifier.properties.inputs, scale_socket.identifier).value
                    if hasattr(modifier, "properties") else modifier[scale_socket.identifier])
    np.testing.assert_allclose(actual_scale, (2., 2., .5))
    assert not curve.modifiers
    metadata({"StartScale": {"X": 4, "Y": 32}, "EndScale": {"X": 4, "Y": 32}})
    generator.set_input(modifier, "Scale", (4., 32., 4.))
    source[generator._AVERAGE_INPUT_KEY] = (4., 32., 4.)
    generator.attach_modifier(source, curve)
    actual_scale = (getattr(modifier.properties.inputs, scale_socket.identifier).value
                    if hasattr(modifier, "properties") else modifier[scale_socket.identifier])
    np.testing.assert_allclose(actual_scale, (4., 4., 32.))
    generator.set_input(modifier, "Scale", (4., 9., 8.))
    generator.attach_modifier(source, curve)
    actual_scale = (getattr(modifier.properties.inputs, scale_socket.identifier).value
                    if hasattr(modifier, "properties") else modifier[scale_socket.identifier])
    np.testing.assert_allclose(actual_scale, (4., 9., 8.))
    data["ue_spline_segments"] = json.dumps([
        {"Properties": {"SplineParams": {"StartScale": {"X": -1, "Y": 2},
                                        "EndScale": {"X": -3, "Y": 4}}}},
        {"Properties": {}}])
    assert generator.average_profile_scale(curve) == (.5, -.5, 2.)
    for direction in (Vector((1, 0, 0)), Vector((1, 1, 0)).normalized(), Vector((0, 1, 0))):
        for point, distance in zip(spline.bezier_points, (0, 10)):
            point.co = direction * distance
            point.handle_left_type = point.handle_right_type = "FREE"
            point.handle_left = point.co - direction * (10 / 3)
            point.handle_right = point.co + direction * (10 / 3)
        data.update_tag()
        for start, end in (((2, .5), (2, .5)), ((-1, 1), (-1, 1)),
                           ((1.5, 1.5), (1.5, 1.5)), ((0, 1), (0, 1)),
                           ((-1, 2), (1, 0)), ((1, 1), (1, 1))):
            metadata({"StartScale": dict(zip(("X", "Y"), start)),
                      "EndScale": dict(zip(("X", "Y"), end))})
            modifier = generator.attach_modifier(source, curve)
            # Simulate a fresh import for each metadata case.
            generator.set_input(modifier, "Scale", generator.average_profile_scale(curve))
            assert not curve.modifiers
            assert tuple(source.scale) == (1, 1, 1)
            bpy.context.view_layer.update()
            evaluated = source.evaluated_get(bpy.context.evaluated_depsgraph_get())
            output = evaluated.to_mesh()
            try:
                points = np.array([tuple(evaluated.matrix_world @ v.co) for v in output.vertices])
                wanted = []
                for x, y, z in coords:
                    width, height = ((start[j] + end[j]) / 2 for j in (0, 1))
                    wanted.append(tuple(direction * (5*x) + Vector((-direction.y, direction.x, 0)) * (y*width)
                                        + Vector((0, 0, z*height))))
                np.testing.assert_allclose(points, wanted * 2, atol=1e-5)
                assert len(output.uv_layers) == 1
            finally:
                evaluated.to_mesh_clear()
    # Missing fields use one; a zero endpoint remains finite inside the graph.
    metadata({"StartScale": {"X": 0}, "EndScale": {"Y": 3}})
    records = generator._profile_records(curve)
    assert records[0]["start"] == (0, 1, 0) and records[0]["end"] == (1, 3, 0)
    generator.attach_modifier(source, curve)
    # Hand-made curves use the profile controls on the original sampling path.
    del data["ue_spline_segments"]
    generator.attach_modifier(source, curve)
    generator.set_input(modifier, "Scale", (3., 2., .5))
    assert generator.attach_modifier(source, curve) == modifier
    bpy.context.view_layer.update()
    evaluated = source.evaluated_get(bpy.context.evaluated_depsgraph_get())
    output = evaluated.to_mesh()
    try:
        points = [tuple(evaluated.matrix_world @ v.co) for v in output.vertices]
        wanted = [tuple(direction * (5*x) + Vector((-direction.y, direction.x, 0)) * (2*y)
                        + Vector((0, 0, .5*z))) for x, y, z in coords]
        np.testing.assert_allclose(points, wanted * 2, atol=1e-5)
    finally:
        evaluated.to_mesh_clear()
    generator.set_input(modifier, "Scale", (1., 1., 1.))
    metadata({"StartScale": {"X": 0}, "EndScale": {"Y": 3}})
    source[generator._AVERAGE_SCALE_KEY] = (1, 0, 2)
    source.scale = (1, 0, 2)
    assert generator.initialize_average_scale(source, curve) == (1, 1, 1)
    assert generator.apply_to_imported_sources([source]) == [modifier]
    # An unrelated/manual object scale is preserved, including explicit force reruns.
    del source["ue_spline_object_scale_migration"]
    source.scale = (3, 4, 5)
    generator.initialize_average_scale(source, curve, force=True)
    assert tuple(source.scale) == (3, 4, 5)
    assert source.get("ue_spline_scale_migration_warning")
    # Invalid values never replace channels or manually edited modifier inputs.
    for bad in (float("inf"), float("nan"), "invalid"):
        metadata({"StartScale": {"X": bad}})
        before = tuple(source.scale)
        generator.attach_modifier(source, curve)
        assert tuple(source.scale) == before
        assert source.get("ue_spline_average_scale_warning")
        assert not curve.modifiers
    assert [tuple(v.co) for v in mesh.vertices] == coords
    print("SPLINE_AVERAGE_SCALE_MIGRATION_OK", bpy.app.version_string)
else:
    metadata({"StartScale": {"X": 2, "Y": .5}})
    assert generator.initialize_average_scale(source, curve) == (1, 1, 1)
    assert not curve.modifiers
    print("SPLINE_SCALE_VERSION_GUARD_OK", bpy.app.version_string)
