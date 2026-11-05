"""Check actual normalized mesh extents with centered and offset mesh pivots."""

import importlib.util
from pathlib import Path

import bpy
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spline_generator", ROOT / "addon/formats/ue_map/spline_deformation.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

if generator.available():
    curve_data = bpy.data.curves.new("LengthFixture", "CURVE")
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
    curve = bpy.data.objects.new("LengthFixture", curve_data)
    bpy.context.scene.collection.objects.link(curve)
    material = bpy.data.materials.new("LengthFixtureMaterial")
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    cases = [(-1, 1), (0, 2), (3, 5), (-5, -3), (-2, 2), (5, 5)]
    for low, high in cases:
        coords = np.array([(x, y, z) for x in (low, high) for y in (-1, 1) for z in (-1, 1)], dtype=np.float32)
        mesh = bpy.data.meshes.new("PivotFixture")
        mesh.from_pydata(coords.tolist(), [], faces)
        mesh.materials.append(material)
        uv = mesh.uv_layers.new(name="UV0")
        for index, item in enumerate(uv.data):
            item.uv = (index % 2, (index // 2) % 2)
        source = bpy.data.objects.new("PivotFixture", mesh)
        bpy.context.scene.collection.objects.link(source)
        modifier = generator.attach_modifier(source, curve)
        for normalize in (True, False):
            generator.set_input(modifier, "Normalize length", normalize)
            source.update_tag()
            bpy.context.view_layer.update()
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated = source.evaluated_get(depsgraph)
            output = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
            try:
                positions = np.empty((len(output.vertices), 3), dtype=np.float32)
                output.vertices.foreach_get("co", positions.ravel())
                assert np.isfinite(positions).all(), (low, high, normalize)
                # The authored two copies per two-point spline remain. The
                # original input mesh must no longer be an extra third copy.
                assert len(output.vertices) == len(coords) * 2
                assert len(output.polygons) == len(faces) * 2
                assert len(output.uv_layers) == 1 and len(output.materials) == 1
                actual = (positions[:, 0].min(), positions[:, 0].max())
                expected = (0, 10 if high > low else 0) if normalize else (low, high)
                np.testing.assert_allclose(actual, expected, atol=2e-5,
                    err_msg=f"source bounds={low, high}, normalized={normalize}")
                print("SPLINE_LENGTH_CASE", low, high, normalize, tuple(float(x) for x in actual))
            finally:
                evaluated.to_mesh_clear()
        unchanged = np.empty_like(coords)
        mesh.vertices.foreach_get("co", unchanged.ravel())
        np.testing.assert_array_equal(unchanged, coords)
    print("SPLINE_LENGTH_BOUNDS_OK", bpy.app.version_string, len(cases) * 2)
else:
    print("SPLINE_LENGTH_VERSION_GUARD_OK", bpy.app.version_string)
