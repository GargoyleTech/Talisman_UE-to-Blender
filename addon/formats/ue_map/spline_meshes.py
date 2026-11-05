"""Collect cooked spline-mesh spans by source mesh, without resampling them."""

from ...language import strings

import json

import bpy
from mathutils import Matrix

from . import spline_deformation, splines


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _owner(entry):
    outer = entry.get("Outer") or {}
    return (outer.get("ObjectPath") or outer.get("ObjectName") or "") if isinstance(outer, dict) else str(outer)


def _mesh_path(entry):
    reference = (entry.get("Properties") or {}).get("StaticMesh") or {}
    if not isinstance(reference, dict):
        return ""
    path = reference.get("ObjectPath") or reference.get("ObjectName") or ""
    if "'" in path:
        path = path.split("'", 1)[1].rstrip("'")
    return path if path.casefold() != "none" else ""


def _frame(span, paths):
    """Prefer an attached path, then an unambiguous sibling/owner path."""
    parent = span.parent
    while parent is not None:
        if parent.get("ue_spline_kind") == "PATH" and parent.type == "CURVE":
            return parent
        parent = parent.parent
    siblings = [path for path in paths if path.parent == span.parent]
    if len(siblings) == 1:
        return siblings[0]
    if len(paths) == 1:
        return paths[0]
    # Some cooked components have no separate authored path. Their attachment
    # frame is still authoritative; do not associate them with an arbitrary path.
    return span.parent


def _append_splines(target, source, transform):
    first = len(target.splines)
    for original in source.splines:
        spline = target.splines.new("BEZIER")
        spline.bezier_points.add(len(original.bezier_points) - 1)
        spline.use_cyclic_u = original.use_cyclic_u
        spline.resolution_u = original.resolution_u
        for point, old in zip(spline.bezier_points, original.bezier_points):
            point.handle_left_type = point.handle_right_type = "FREE"
            point.co = transform @ old.co
            point.handle_left = transform @ old.handle_left
            point.handle_right = transform @ old.handle_right
            point.radius, point.tilt = old.radius, old.tilt
    return list(range(first, len(target.splines)))


def group_mesh_spans(records, objects, mesh_cache, missing_assets, *, import_models,
                     component_initializer=None):
    """Replace per-component curves with one NODE_ curve per owner/frame/mesh.

    Run after every attachment and world-space path conversion is complete.
    Baking the component-to-path matrix into points AND handles preserves the
    original world-space Hermite shape, including nonuniform parent scales.
    Return the change in the number of imported objects.
    """
    paths_by_owner = {}
    for entry, obj in records:
        if obj.type == "CURVE" and obj.get("ue_spline_kind") == "PATH":
            paths_by_owner.setdefault(_owner(entry), []).append(obj)
    groups = {}
    bpy.context.view_layer.update()
    for order, (entry, obj) in enumerate(records):
        path = _mesh_path(entry)
        if obj.type != "CURVE" or obj.get("ue_spline_kind") != "MESH_SPAN" or not path:
            continue
        owner = _owner(entry)
        frame = _frame(obj, paths_by_owner.get(owner, []))
        key = (owner or obj.as_pointer(), frame.as_pointer() if frame else None, path.casefold())
        groups.setdefault(key, (frame, path, []))[2].append((order, entry, obj))

    delta = 0
    consumed = []
    for frame, path, members in groups.values():
        members.sort(key=lambda item: ((item[1].get("Properties") or {}).get("UCSSerializationIndex", item[0]), item[0]))
        first = members[0][2]
        origin = frame.matrix_world.copy() if frame else first.matrix_world.copy()
        try:
            inverse = origin.inverted()
        except ValueError:
            for _, _, obj in members:
                obj["ue_spline_group_warning"] = strings.MESSAGE_ASSET_SPLINE_GROUP
            continue
        mesh_name = path.rsplit("/", 1)[-1].split(".", 1)[0]
        curve = bpy.data.curves.new("NODE_" + mesh_name, "CURVE")
        curve.dimensions = "3D"
        curve.resolution_u = first.data.resolution_u
        curve.twist_mode = first.data.twist_mode
        curve.use_path = False
        grouped = first.copy()
        grouped.data = curve
        grouped.name = "NODE_" + mesh_name
        first.users_collection[0].objects.link(grouped)
        grouped.parent = frame
        grouped.matrix_parent_inverse = Matrix.Identity(4)
        grouped.matrix_basis = Matrix.Identity(4) if frame else origin
        segments = []
        for order, entry, obj in members:
            local = inverse @ obj.matrix_world
            indices = _append_splines(curve, obj.data, local)
            segments.append({
                "Name": entry.get("Name", ""), "Outer": entry.get("Outer"),
                "SourceType": entry.get("SourceType") or entry.get("Type"),
                "Properties": entry.get("Properties") or {},
                "SplineIndices": indices, "ComponentToCurve": [list(row) for row in local],
                "ExportOrder": order,
            })
        # Keep the old single-span properties for consumers that inspect those
        # settings. The per-spline records are authoritative for pooled curves.
        for key in first.data.keys():
            curve[key] = first.data[key]
        curve["ue_spline_schema"] = 2
        curve["ue_spline_segments"] = _json(segments)
        curve["ue_spline_point_indices"] = _json([[0, 1] for _ in curve.splines])
        curve["ue_spline_mesh_path"] = path
        grouped["ue_spline_span_count"] = len(members)
        grouped["ue_spline_point_count"] = sum(len(s.bezier_points) for s in curve.splines)
        grouped["ue_spline_mesh_path"] = path
        grouped["ue_spline_grouped"] = True
        splines.initialize_tilt(grouped, force=True)
        grouped["ue_component_paths"] = _json([
            _owner(entry) + "." + str(entry.get("Name", "")) for _, entry, _ in members
        ])
        if frame is not None and frame.get("ue_spline_kind") == "PATH":
            grouped["ue_spline_parent_curve"] = frame
        objects.append(grouped)
        delta += 1

        mesh = mesh_cache.get(path)
        if import_models and mesh is not None:
            source = bpy.data.objects.new(mesh_name, mesh)
            first.users_collection[0].objects.link(source)
            spline_deformation.place_source_at_curve_origin(source, grouped, location=origin.translation)
            source["source_type"] = "SplineMeshSource"
            source["ue_virtual_path"] = path
            source["ue_spline_source"] = True
            source["ue_spline_curve_object"] = grouped
            grouped["ue_spline_source_object"] = source
            # A single source can take common material overrides. Distinct
            # per-span overrides stay in the metadata for the later node group.
            overrides = [(entry.get("Properties") or {}).get("OverrideMaterials") or []
                         for _, entry, _ in members]
            source_entry = dict(members[0][1])
            if any(value != overrides[0] for value in overrides[1:]):
                source_entry["Properties"] = {**source_entry.get("Properties", {}), "OverrideMaterials": []}
                grouped["ue_spline_material_variants"] = True
            if component_initializer is not None:
                component_initializer(source, source_entry)
            if spline_deformation.available():
                spline_deformation.attach_modifier(source, grouped)
            else:
                source["ue_spline_deformation_warning"] = strings.MESSAGE_ASSET_SPLINE_DEFORMER
            objects.append(source)
            delta += 1
        elif import_models:
            missing_assets.add(path)
            grouped["ue_spline_source_missing"] = path

        consumed.extend(obj for _, _, obj in members)

    # Finish every group before replacing component frames: a later group can
    # still be attached to one of the earlier groups' original components.
    for obj in consumed:
        old_curve = obj.data
        if obj.children:
            # Components with attached lights/models still need their own
            # frame. Preserve only that transform, never another span curve.
            name = obj.name
            attachment = bpy.data.objects.new(name, None)
            obj.users_collection[0].objects.link(attachment)
            attachment.parent = obj.parent
            attachment.parent_type = obj.parent_type
            attachment.parent_bone = obj.parent_bone
            attachment.matrix_parent_inverse = obj.matrix_parent_inverse.copy()
            attachment.matrix_basis = obj.matrix_basis.copy()
            for key in obj.keys():
                attachment[key] = obj[key]
            attachment["ue_spline_kind"] = "SPAN_ATTACHMENT"
            for child in obj.children:
                child.parent = attachment
            objects.append(attachment)
            objects.remove(obj)
            bpy.data.objects.remove(obj, do_unlink=True)
            attachment.name = name
        else:
            objects.remove(obj)
            bpy.data.objects.remove(obj, do_unlink=True)
            delta -= 1
        if old_curve.users == 0:
            bpy.data.curves.remove(old_curve)
    return delta
