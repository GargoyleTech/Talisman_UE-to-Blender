"""Verify pooled spline segments, source meshes, origins and attachment frames."""

from collections import Counter
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon
from addon.core.blender import preferences_storage

_preferences = Path(tempfile.mkdtemp(prefix="talisman-spline-pool-test-")) / "preferences.json"
patch.object(preferences_storage, "_backup_path", lambda **_options: _preferences).start()
addon.register()
from addon.formats.ue_map import map_import
from addon.formats.ue_map import spline_deformation
from addon.formats.unreal_mesh import maps


def ref(path):
    return {"ObjectPath": path, "ObjectName": f"Object'{path}'"}


def xyz(x=0, y=0, z=0):
    return dict(X=x, Y=y, Z=z)


def identity(actor, name):
    return f"/Game/Map.Map:PersistentLevel.{actor}.{name}"


def entry(kind, name, actor, **props):
    return dict(Type=kind, Name=name, Outer=ref(identity(actor, "").rstrip(".")), Properties=props)


mesh_paths = ["/Game/Pool/Barrier_A.Barrier_A", "/Game/Pool/Barrier_B.Barrier_B"]
entries = []
for actor, choices in (("PoolA", [0, 1, 0, 1, 0]), ("PoolB", [0])):
    for index, choice in enumerate(choices):
        entries.append(entry("SplineMeshComponent", f"NODE_Segment_{index}", actor,
            StaticMesh=ref(mesh_paths[choice]), UCSSerializationIndex=index,
            AttachParent=ref(identity(actor, "Path" if index % 2 else "Root")),
            RelativeLocation=xyz(index * 50, index * -20, 12),
            RelativeRotation={"Pitch": index * 3, "Yaw": index * -11},
            RelativeScale3D=xyz(1 + index * .1, .7, 1.3),
            SplineParams={"StartPos": xyz(index * 100, 20, 30),
                          "EndPos": xyz(index * 100 + 200, 100, -40),
                          "StartTangent": xyz(140, -15, 30), "EndTangent": xyz(80, 20, -50),
                          "StartRoll": index * .1},
            OverrideMaterials=[ref("/Game/Override.Override")]))
    entries.append(entry("SplineComponent", "Path", actor,
        AttachParent=ref(identity(actor, "Root")),
        RelativeLocation=xyz(120, 70, -40), RelativeRotation={"Yaw": 31},
        RelativeScale3D=xyz(1.2, .8, 1.1),
        SplineCurves={"Position": {"Points": [
            {"InVal": 0, "OutVal": xyz(), "LeaveTangent": xyz(1000)},
            {"InVal": 1, "OutVal": xyz(1000), "ArriveTangent": xyz(1000)},
        ]}}))
    entries.append(entry("SceneComponent", "Root", actor,
        RelativeLocation=xyz(1000 if actor == "PoolA" else 3000, 2200, -500),
        RelativeRotation={"Yaw": 67, "Pitch": 13, "Roll": -5}, RelativeScale3D=xyz(2, 3, .6)))
entries.insert(0, entry("PointLightComponent", "Attached", "PoolA", Intensity=100,
                      AttachParent=ref(identity("PoolA", "NODE_Segment_3")), RelativeLocation=xyz(25, 40, 60)))
# An export table is not in construction order. Pool order must be deterministic.
entries.reverse()
source_entries = {identity(e["Outer"]["ObjectPath"].rsplit(".", 1)[-1], e["Name"]): e for e in entries}


class Session:
    cache_namespace = "spline-pool-fixture"

    def __init__(self):
        self.calls = Counter()

    def static_mesh(self, path):
        self.calls[path] += 1
        return dict(name=path.rsplit("/", 1)[-1].split(".")[0],
            positions=[[0, 0, 0], [300 if path == mesh_paths[0] else 500, 0, 0], [0, 30, 70]],
            normals=[[0, 1, 0]] * 3, indices=[0, 1, 2], uvChannels=[[[0, 0], [1, 0], [0, 1]]],
            sections=[dict(materialIndex=0, firstIndex=0, triangleCount=1,
                           materialName="Base", materialPath="/Game/Base.Base")])

    def material_instance(self, path): return {"textures": []}
    def material_asset_path(self, path): return path


def matrix(props):
    return Matrix.LocRotScale(map_import.location_from_relative(props.get("RelativeLocation", {})),
        map_import.rotation_from_relative(props.get("RelativeRotation", {})).to_quaternion(),
        map_import.scale_from_entry(props))


def world(entry):
    props = entry["Properties"]
    parent = (props.get("AttachParent") or {}).get("ObjectPath")
    return world(source_entries[parent]) @ matrix(props) if parent in source_entries else matrix(props)


def converted(value):
    return Vector((value.get("X", 0), -value.get("Y", 0), value.get("Z", 0))) * .01


def near_matrix(left, right):
    assert max(abs(a - b) for row_a, row_b in zip(left, right) for a, b in zip(row_a, row_b)) < .00003


for import_models in (True, False):
    before = set(bpy.data.objects)
    session = Session()
    assets = maps.MapAssets(bpy.context, session, .01)
    count, missing = maps.import_map(bpy.context, session, assets, "/Game/Pooled.umap",
        actor_payload={"actors": entries}, import_models=import_models, import_lights=True)
    assert not missing, missing
    objects = set(bpy.data.objects) - before
    assert count == len(objects) - 1, (count, len(objects))  # The map origin is not counted.
    groups = [o for o in objects if o.get("ue_spline_grouped")]
    sources = [o for o in objects if o.get("ue_spline_source")]
    assert len(groups) == 3 and len(sources) == (3 if import_models else 0)
    assert sorted(len(o.data.splines) for o in groups) == [1, 2, 3]
    assert len([o for o in objects if o.type == "CURVE"]) == 5, [(o.name, o.type, o.data, o.get("ue_spline_kind")) for o in objects]
    bpy.context.view_layer.update()
    for group in groups:
        assert group.type == "CURVE" and group.name.startswith("NODE_")
        assert not group.modifiers
        assert group.parent.get("ue_spline_kind") == "PATH"
        assert group["ue_spline_parent_curve"] == group.parent
        near_matrix(group.matrix_world, group.parent.matrix_world)
        assert group.matrix_basis == Matrix.Identity(4)
        assert not group.data.use_path and group.data["ue_spline_schema"] == 2
        segments = json.loads(group.data["ue_spline_segments"])
        assert len(segments) == group["ue_spline_span_count"] == len(group.data.splines)
        indices = [record["Properties"]["UCSSerializationIndex"] for record in segments]
        assert indices == sorted(indices), indices
        for record in segments:
            original = source_entries[record["Outer"]["ObjectPath"] + "." + record["Name"]]
            assert record["Properties"] == original["Properties"]
            spline = group.data.splines[record["SplineIndices"][0]]
            assert len(spline.bezier_points) == 2 and not spline.use_cyclic_u
            a, b = spline.bezier_points
            params = original["Properties"]["SplineParams"]
            for step in range(21):
                t = step / 20
                expected = ((2*t**3-3*t*t+1)*converted(params["StartPos"]) +
                    (-2*t**3+3*t*t)*converted(params["EndPos"]) +
                    (t**3-2*t*t+t)*converted(params["StartTangent"]) +
                    (t**3-t*t)*converted(params["EndTangent"]))
                actual = (1-t)**3*a.co + 3*(1-t)**2*t*a.handle_right + 3*(1-t)*t*t*b.handle_left + t**3*b.co
                assert ((group.matrix_world @ actual) - (world(original) @ expected)).length < .00003
        if import_models:
            source = group["ue_spline_source_object"]
            assert source["ue_spline_curve_object"] == group and source.type == "MESH"
            assert source.data == assets.static_cache[group["ue_spline_mesh_path"].casefold()]
            assert source.parent.get("sqex_map_import_root")
            assert source.parent != group.parent and source.parent.type == "EMPTY"
            assert (source.matrix_world.translation - group.matrix_world.translation).length < .00003
            assert source.rotation_euler.to_quaternion().angle < 1e-6
            assert (source.scale - Vector((1, 1, 1))).length < 1e-6
            near_matrix(source.matrix_world.to_3x3().to_4x4(), Matrix.Identity(4))
            assert source.material_slots[0].link == "OBJECT"
            assert source.material_slots[0].material.get("ue_virtual_path") == "/Game/Override.Override"
            assert len(source.modifiers) == int(spline_deformation.available())
            if spline_deformation.available():
                modifier = source.modifiers[0]
                assert modifier.type == "NODES" and modifier.node_group.get(spline_deformation._PROFILE_GRAPH)
                socket = next(item for item in modifier.node_group.interface.items_tree
                              if item.item_type == "SOCKET" and item.name == "Curves Object")
                target = (getattr(modifier.properties.inputs, socket.identifier).value
                          if hasattr(modifier, "properties") else modifier[socket.identifier])
                assert target == group
    light = next(o for o in objects if o.type == "LIGHT")
    assert light.parent.type == "EMPTY" and light.parent["ue_spline_kind"] == "SPAN_ATTACHMENT"
    near_matrix(light.matrix_world, world(source_entries[identity("PoolA", "Attached")]))
    # Curve/actor rotations affect the editable paths without changing a source
    # mesh's own pose. The source is only placed at that path origin on import.
    parent = groups[0].parent
    children = [o for o in groups if o.parent == parent]
    positions = [(o, o.matrix_world.translation.copy()) for o in children]
    independent = [(o, o.matrix_world.copy()) for o in sources]
    parent.rotation_euler.z += .8
    parent.scale *= 1.7
    parent.parent.rotation_euler.x += .35
    delta = Vector((1, 2, 3))
    bpy.context.view_layer.update()
    for obj, before_pose in independent:
        near_matrix(obj.matrix_world, before_pose)
    # The map origin still moves the entire imported map as a single unit.
    map_root = parent.parent.parent
    assert map_root.get("sqex_map_import_root")
    positions = [(o, o.matrix_world.translation.copy()) for o in children]
    map_root.location += delta
    bpy.context.view_layer.update()
    for obj, position in positions:
        assert (obj.matrix_world.translation - position - delta).length < .00003
    for obj, before_pose in independent:
        assert (obj.matrix_world.translation - before_pose.translation - delta).length < .00003
    assert session.calls == (Counter({path: 1 for path in mesh_paths}) if import_models else Counter())

# The spline switch must also suppress the newly introduced mesh prototypes.
session = Session()
before = set(bpy.data.objects)
maps.import_map(bpy.context, session, maps.MapAssets(bpy.context, session, .01), "/Game/Disabled.umap",
    actor_payload={"actors": entries}, import_models=True, import_splines=False, import_lights=False)
assert not session.calls
assert not any(o.type == "CURVE" or o.get("ue_spline_source") for o in set(bpy.data.objects) - before)

# An unavailable prototype must leave all readable span geometry available.
class MissingSession(Session):
    def static_mesh(self, path): raise ValueError("Fixture mesh unavailable")

session = MissingSession()
before = set(bpy.data.objects)
_, missing = maps.import_map(bpy.context, session, maps.MapAssets(bpy.context, session, .01), "/Game/Missing.umap",
    actor_payload={"actors": entries}, import_models=True, import_lights=False)
assert missing == set(mesh_paths)
assert len([o for o in set(bpy.data.objects) - before if o.get("ue_spline_source_missing")]) == 3

# Different per-span material overrides must not split a source-mesh group or
# apply one arbitrary override to every segment.
variant_entries = [entry("SplineMeshComponent", "A", "Variants", StaticMesh=ref(mesh_paths[0]),
    SplineParams={"EndPos": xyz(100), "StartScale": {"X": -3}, "EndScale": {"X": -1}},
    OverrideMaterials=[ref("/Game/Override.Override")]),
    entry("SplineMeshComponent", "B", "Variants", StaticMesh=ref(mesh_paths[0]),
    SplineParams={"StartPos": xyz(200), "EndPos": xyz(300)})]
session = Session()
before = set(bpy.data.objects)
maps.import_map(bpy.context, session, maps.MapAssets(bpy.context, session, .01), "/Game/Variants.umap",
    actor_payload={"actors": variant_entries}, import_models=True, import_lights=False)
variant = next(o for o in set(bpy.data.objects) - before if o.get("ue_spline_grouped"))
assert variant["ue_spline_span_count"] == 2 and variant["ue_spline_material_variants"]
assert variant["ue_spline_source_object"].material_slots[0].link == "DATA"
assert (variant["ue_spline_source_object"].scale - Vector((1, 1, 1))).length < 1e-6
if spline_deformation.available():
    assert not variant.modifiers
    assert spline_deformation.average_profile_scale(variant) == (.5, -.5, 1.)

# An attachment frame may itself be another span. Create all groups before
# replacing either component so a later group's parent remains valid.
nested = [entry("SceneComponent", "Root", "Nested", RelativeLocation=xyz(200, 300, 400)),
    entry("SplineMeshComponent", "ParentSpan", "Nested", StaticMesh=ref(mesh_paths[0]),
          AttachParent=ref(identity("Nested", "Root")), RelativeLocation=xyz(20, 40, 60),
          SplineParams={"EndPos": xyz(100)}),
    entry("SplineMeshComponent", "ChildSpan", "Nested", StaticMesh=ref(mesh_paths[1]),
          AttachParent=ref(identity("Nested", "ParentSpan")), RelativeLocation=xyz(50, 70, 90),
          SplineParams={"EndPos": xyz(200)})]
session = Session()
before = set(bpy.data.objects)
maps.import_map(bpy.context, session, maps.MapAssets(bpy.context, session, .01), "/Game/Nested.umap",
    actor_payload={"actors": nested}, import_models=True, import_lights=False)
bpy.context.view_layer.update()
nested_objects = set(bpy.data.objects) - before
assert len([o for o in nested_objects if o.type == "CURVE"]) == 2
child_group = next(o for o in nested_objects if o.get("ue_spline_grouped") and o["ue_spline_mesh_path"] == mesh_paths[1])
assert child_group.parent.type == "EMPTY" and child_group.parent["ue_spline_kind"] == "SPAN_ATTACHMENT"
assert (child_group.matrix_world.translation - Vector((2.2, -3.4, 4.6))).length < .00001

# Blender 5.0 raised ID names to 255 UTF-8 bytes. Do not impose Blender 4.x's
# 63-byte limit on the NODE_ object, Curve datablock or source mesh names.
# Also verify that old Blender's automatic truncation cannot mix up sources.
long_names = ["Barrier_" + "shared_prefix_" * 8 + suffix for suffix in ("A", "B")]
long_names += ["Barrier_" + "\u8def" * 70, "Boundary_" + "x" * 300]
long_entries = [entry("SplineMeshComponent", f"Span{index}", "LongNames",
    StaticMesh=ref(f"/Game/LongNames/{name}.{name}"), SplineParams={"EndPos": xyz(100)})
    for index, name in enumerate(long_names)]
session = Session()
before = set(bpy.data.objects)
maps.import_map(bpy.context, session, maps.MapAssets(bpy.context, session, .01), "/Game/LongNames.umap",
    actor_payload={"actors": long_entries}, import_models=True, import_lights=False)
long_groups = [o for o in set(bpy.data.objects) - before if o.get("ue_spline_grouped")]
assert len(long_groups) == 4 and len({o["ue_spline_source_object"] for o in long_groups}) == 4
name_limit = 255 if bpy.app.version >= (5, 0, 0) else 63
for group in long_groups:
    full_name = group["ue_spline_mesh_path"].rsplit("/", 1)[-1].split(".", 1)[0]
    source = group["ue_spline_source_object"]
    assert source["ue_spline_curve_object"] == group
    for actual, requested in ((group.name, "NODE_" + full_name),
                              (group.data.name, "NODE_" + full_name), (source.name, full_name)):
        assert len(actual.encode("utf-8")) <= name_limit
        if len(requested.encode("utf-8")) <= name_limit:
            assert actual == requested, (bpy.app.version_string, actual, requested)
    if full_name.startswith("Boundary_"):
        assert len(group.name.encode("utf-8")) == name_limit
print("SPLINE_POOL_NAME_LIMIT_OK", bpy.app.version_string, name_limit)

addon.unregister()
print("SPLINE_MESH_POOL_OK", bpy.app.version_string)
