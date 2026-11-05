"""Verify UE forward-axis initialization and evaluated deformation direction."""

import importlib.util
import json
import math
from pathlib import Path

import bpy
from mathutils import Vector
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spline_generator", ROOT / "addon/formats/ue_map/spline_deformation.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

curve_data = bpy.data.curves.new("ForwardAxisFixture", "CURVE")
curve_data.dimensions = "3D"
curve_data.use_path = False
spline = curve_data.splines.new("BEZIER")
spline.bezier_points.add(1)
a, b = spline.bezier_points
for point in (a, b):
    point.handle_left_type = point.handle_right_type = "FREE"
a.co, b.co = (0, 0, 0), (10, 0, 0)
a.handle_left, a.handle_right = (-10 / 3, 0, 0), (10 / 3, 0, 0)
b.handle_left, b.handle_right = (20 / 3, 0, 0), (40 / 3, 0, 0)
curve = bpy.data.objects.new("ForwardAxisFixture", curve_data)
bpy.context.scene.collection.objects.link(curve)

rotations = {"X": (0, 0, 0), "Y": (0, 0, math.pi / 2), "Z": (0, math.pi / 2, 0)}
for value, axis in [(None, "X"), ("ESplineMeshAxis::X", "X"), ("ESplineMeshAxis::Y", "Y"),
                    ("ESplineMeshAxis::Z", "Z"), (0, "X"), (1, "Y"), (2, "Z"), ("Y", "Y")]:
    props = {} if value is None else {"ForwardAxis": value}
    curve_data["ue_spline_segments"] = json.dumps([{"Properties": props}] * 2)
    assert generator.forward_axis_rotation(curve) == rotations[axis]
    assert "ue_spline_forward_axis_warning" not in curve

# Original single-span imports, missing metadata, and invalid/mixed metadata.
del curve_data["ue_spline_segments"]
curve_data["ue_spline_properties"] = json.dumps({"ForwardAxis": "ESplineMeshAxis::Z"})
assert generator.forward_axis_rotation(curve) == rotations["Z"]
del curve_data["ue_spline_properties"]
assert generator.forward_axis_rotation(curve) == rotations["X"]
for invalid in ('not JSON', '[]', '[7]', '[{"Properties": {"ForwardAxis": "Unknown"}}]',
                '[{"Properties": {"ForwardAxis": "X"}}, {"Properties": {"ForwardAxis": "Y"}}]'):
    curve_data["ue_spline_segments"] = invalid
    assert generator.forward_axis_rotation(curve) == rotations["X"]
    assert curve.get("ue_spline_forward_axis_warning")
curve_data["ue_spline_segments"] = '[{"Properties": {}}]'
assert generator.forward_axis_rotation(curve) == rotations["X"]
assert "ue_spline_forward_axis_warning" not in curve

if not generator.available():
    print("SPLINE_FORWARD_AXIS_METADATA_OK", bpy.app.version_string)
else:
    canonical = [(s, t, u) for s in (3, 5) for t in (.2, .7) for u in (-.4, 1.3)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    baseline = None
    for axis in ("X", "Y", "Z"):
        # Each asymmetric source has its length along Unreal +axis, then the
        # same (X, -Y, Z) conversion used by the actual static-mesh importer.
        ue_coords = [(s, t, u) if axis == "X" else (-t, s, u) if axis == "Y" else (-u, t, s)
                     for s, t, u in canonical]
        coords = np.array([(x, -y, z) for x, y, z in ue_coords], dtype=np.float32)
        mesh = bpy.data.meshes.new("Forward" + axis)
        mesh.from_pydata(coords.tolist(), [], faces)
        mesh.materials.append(bpy.data.materials.new("ForwardAxisMaterial"))
        mesh.uv_layers.new(name="UV0")
        source = bpy.data.objects.new("Forward" + axis, mesh)
        bpy.context.scene.collection.objects.link(source)
        props = {"ForwardAxis": "ESplineMeshAxis::" + axis,
                 "SplineParams": {"StartRoll": -.3, "EndRoll": 1.2,
                                  "StartScale": {"X": -1, "Y": 2}}}
        metadata = json.dumps([{"Properties": props}])
        curve_data["ue_spline_segments"] = metadata
        modifier = generator.attach_modifier(source, curve)
        socket = next(item for item in modifier.node_group.interface.items_tree
                      if item.item_type == "SOCKET" and item.name == "Rotate axis?")
        actual = (getattr(modifier.properties.inputs, socket.identifier).value
                  if hasattr(modifier, "properties") else modifier[socket.identifier])
        np.testing.assert_allclose(actual, rotations[axis], atol=1e-7)
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = source.evaluated_get(depsgraph)
        output = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
        try:
            positions = np.empty((len(output.vertices), 3), dtype=np.float32)
            output.vertices.foreach_get("co", positions.ravel())
            assert len(positions) == len(coords) * 2 and np.isfinite(positions).all()
            np.testing.assert_allclose((positions[:, 0].min(), positions[:, 0].max()), (0, 10), atol=2e-5)
            assert len(output.uv_layers) == 1 and len(output.materials) == 1
            if baseline is None:
                baseline = positions.copy()
            else:
                # Compare ordered vertices, not just bounds: the wrong Y sign
                # reverses travel while still producing a 0..10 bounding box.
                np.testing.assert_allclose(positions, baseline, atol=2e-5)
        finally:
            evaluated.to_mesh_clear()
        unchanged = np.empty_like(coords)
        mesh.vertices.foreach_get("co", unchanged.ravel())
        np.testing.assert_array_equal(unchanged, coords)
        assert curve_data["ue_spline_segments"] == metadata  # Native roll/scale stay metadata.
        source.rotation_euler = (.15, -.2, .3)
        source.scale = (.7, 1.2, 1.1)
        bpy.context.view_layer.update()
        before = source.matrix_world.copy()
        modifier.name = "Renamed axis modifier"
        generator.set_input(modifier, "Rotate axis?", (0, 0, 0))
        assert generator.attach_modifier(source, curve) == modifier
        assert len(source.modifiers) == 1
        bpy.context.view_layer.update()
        assert source.matrix_world == before
        actual = (getattr(modifier.properties.inputs, socket.identifier).value
                  if hasattr(modifier, "properties") else modifier[socket.identifier])
        np.testing.assert_allclose(actual, rotations[axis], atol=1e-7)
        print("SPLINE_FORWARD_AXIS_CASE", axis, [round(math.degrees(x)) for x in actual])
    print("SPLINE_FORWARD_AXIS_DEFORMATION_OK", bpy.app.version_string)
