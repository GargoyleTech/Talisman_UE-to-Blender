"""Verify the standalone authored spline generator and modifier attachment."""

import importlib.util
from pathlib import Path

import bpy
from mathutils import Euler, Vector
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("spline_generator", ROOT / "addon/formats/ue_map/spline_deformation.py")
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

if not generator.available():
    before = set(bpy.data.node_groups)
    try:
        generator.build_node_group()
    except RuntimeError as exc:
        assert "Blender 5.0" in str(exc)
    else:
        raise AssertionError("Bundle nodes were accepted by an unsupported Blender")
    assert set(bpy.data.node_groups) == before
    print("SPLINE_DEFORMATION_VERSION_GUARD_OK", bpy.app.version_string)
else:
    # A user group with the same display name must remain intact.
    user_group = bpy.data.node_groups.new(generator.GROUP_NAME, "GeometryNodeTree")
    user_group.nodes.new("NodeGroupInput")
    group = generator.build_node_group()
    assert group != user_group and len(user_group.nodes) == 1
    assert generator.build_node_group() == group
    assert group.get(generator._PROFILE_GRAPH) == generator._PROFILE_REVISION
    controls = {s.name: s for s in group.interface.items_tree
                if s.item_type == "SOCKET" and s.in_out == "INPUT"}
    assert tuple(controls["Scale"].default_value) == (1., 1., 1.)
    for node in group.nodes:
        for socket in node.inputs:
            if isinstance(socket, bpy.types.NodeSocketObject):
                assert socket.default_value is None

    mesh = bpy.data.meshes.new("SplineFixture")
    mesh.from_pydata([(0, -.1, 0), (1, -.1, 0), (0, .1, .2), (1, .1, .2)], [],
                     [(0, 1, 2), (1, 3, 2)])
    uv = mesh.uv_layers.new(name="UV0")
    for index, item in enumerate(uv.data):
        item.uv = (index % 2, (index // 2) % 2)
    mesh.materials.append(bpy.data.materials.new("SplineFixtureMaterial"))
    sources, curves, parents = [], [], []
    for index in range(2):
        parent = bpy.data.objects.new("PoolOrigin", None)
        bpy.context.scene.collection.objects.link(parent)
        parent.location = (index * 20 + 3, 7, -2)
        parent.rotation_euler = (.1, .2, .3)
        parent.scale = (1.2, .8, 1.1)
        curve_data = bpy.data.curves.new("NODE_Fixture", "CURVE")
        curve_data.dimensions = "3D"
        curve_data.use_path = False
        for piece in range(2 + index):
            spline = curve_data.splines.new("BEZIER")
            spline.bezier_points.add(1)
            a, b = spline.bezier_points
            for point in spline.bezier_points:
                point.handle_left_type = point.handle_right_type = "FREE"
            a.co = (piece * 3, index, 0)
            b.co = (piece * 3 + 2, index + .5, .2)
            a.handle_left = a.co - Vector((.6, .1, 0))
            a.handle_right = a.co + Vector((.6, .1, 0))
            b.handle_left = b.co - Vector((.5, 0, .1))
            b.handle_right = b.co + Vector((.5, 0, .1))
        curve = bpy.data.objects.new("NODE_Fixture", curve_data)
        source = bpy.data.objects.new("Fixture", mesh)
        bpy.context.scene.collection.objects.link(curve)
        bpy.context.scene.collection.objects.link(source)
        source.parent = curve.parent = parent
        own_rotation = Euler((.15 + index * .1, -.08, .25))
        if index:
            source.rotation_mode = "QUATERNION"
            source.rotation_quaternion = own_rotation.to_quaternion()
        else:
            source.rotation_euler = own_rotation
        source.scale = (.9, 1.1, .8)
        source["ue_spline_source"] = True
        source["ue_spline_curve_object"] = curve
        sources.append(source)
        curves.append(curve)
        parents.append(parent)

    own_poses = [(source.rotation_mode, source.rotation_euler.copy(),
                  source.rotation_quaternion.copy(), source.scale.copy()) for source in sources]
    modifiers = generator.apply_to_imported_sources(sources)
    assert len(modifiers) == 2
    bpy.context.view_layer.update()
    for source, curve, modifier, own_pose in zip(sources, curves, modifiers, own_poses):
        assert source.parent is None
        assert (source.matrix_world.translation - curve.matrix_world.translation).length < 1e-5
        assert (source.rotation_mode, source.rotation_euler, source.rotation_quaternion, source.scale) == own_pose
        assert len(source.modifiers) == 1 and modifier.type == "NODES"
        assert modifier.node_group == group
        expected = {**generator.MODIFIER_SETTINGS, "Curves Object": curve}
        for item in group.interface.items_tree:
            if item.item_type != "SOCKET" or item.name not in expected:
                continue
            actual = (getattr(modifier.properties.inputs, item.identifier).value
                      if hasattr(modifier, "properties") else modifier[item.identifier])
            if item.socket_type == "NodeSocketRotation":
                actual = list(actual)
            assert actual == expected[item.name], (item.name, actual, expected[item.name])
        modifier.name = "User renamed deformation modifier"
        assert generator.attach_modifier(source, curve) == modifier
        assert len(source.modifiers) == 1

    def evaluated_positions(source):
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = source.evaluated_get(depsgraph)
        output = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
        try:
            coords = np.empty((len(output.vertices), 3), dtype=np.float32)
            output.vertices.foreach_get("co", coords.ravel())
            assert len(output.polygons) and len(output.uv_layers) == 1 and len(output.materials) == 1
            assert len(coords) > len(mesh.vertices) and np.isfinite(coords).all()
            return coords, source.matrix_world.copy()
        finally:
            evaluated.to_mesh_clear()

    a, matrix_a = evaluated_positions(sources[0])
    b, _ = evaluated_positions(sources[1])
    assert len(b) > len(a)
    delta = Vector((11, -13, 17))
    parents[0].location += delta
    parents[0].rotation_euler.z += .6
    parents[0].scale *= 1.4
    translated, matrix_b = evaluated_positions(sources[0])
    np.testing.assert_allclose(np.array(matrix_a), np.array(matrix_b), atol=1e-6)
    assert a.shape == translated.shape and np.max(np.abs(a - translated)) > .1
    assert not any(mod.type == "SUBSURF" for source in sources for mod in source.modifiers)
    assert generator.apply_to_imported_sources(sources) == modifiers
    bpy.context.view_layer.update()
    for source, curve, own_pose in zip(sources, curves, own_poses):
        assert (source.matrix_world.translation - curve.matrix_world.translation).length < 1e-5
        assert (source.rotation_mode, source.rotation_euler, source.rotation_quaternion, source.scale) == own_pose
    # Upgrading a saved group must replace a renamed owned modifier instead of
    # stacking a second deformation modifier on top of the previous graph.
    group[generator._GROUP_SOURCE] = "previous-generator"
    modifiers[0].name = "Renamed previous deformation"
    assert generator.apply_to_imported_sources(sources) == modifiers
    assert all(len(source.modifiers) == 1 for source in sources)
    assert all(mod.node_group.get(generator._GROUP_SOURCE) == generator.REFERENCE_SIGNATURE for mod in modifiers)
    assert modifiers[0].node_group == modifiers[1].node_group != group
    print("SPLINE_DEFORMATION_GENERATOR_OK", bpy.app.version_string, len(a), len(b))
