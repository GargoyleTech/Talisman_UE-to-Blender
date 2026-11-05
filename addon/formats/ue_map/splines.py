"""Editable Unreal path splines, with cooked Hermite tangents preserved."""

if __package__:
    from ...language import strings
else:
    import sys as _language_sys
    from pathlib import Path as _LanguagePath
    _language_root = str(_LanguagePath(__file__).resolve().parents[2])
    _language_sys.path.insert(0, _language_root)
    try:
        from language import strings
    finally:
        _language_sys.path.remove(_language_root)

import json
import math

import bpy
from mathutils import Matrix, Quaternion, Vector


_SPLINE_PROPERTIES = (
    "SplineCurves", "SplineInfo", "SplineRotInfo", "SplineScaleInfo",
    "bClosedLoop", "bLoopPositionOverride", "LoopPosition", "DefaultUpVector",
    "Duration", "ReparamStepsPerSegment", "bStationaryEndpoints", "bAllowDiscontinuousSpline",
    "SplineParams", "SplineUpDir", "ForwardAxis", "SplineBoundaryMin", "SplineBoundaryMax",
    "bSmoothInterpRollScale", "StaticMesh", "OverrideMaterials",
    "SplineReparamTable", "SplineColor", "m_SplineReparamRateToDistance", "m_qBaseQuat", "m_qNextQuat",
    "LinearizedPath", "UUID",
)


def _number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(strings.MESSAGE_SPLINE_COORDINATES_AND_KEYS_MUST_BE_FINITE)
    return result


def _vector(value, scale):
    value = value if isinstance(value, dict) else {}
    return Vector((_number(value.get("X", 0)), -_number(value.get("Y", 0)),
                   _number(value.get("Z", 0)))) * scale


def _mode(point):
    mode = point.get("InterpMode", "CIM_CurveAuto")
    if isinstance(mode, int):
        return {0: "CIM_Linear", 2: "CIM_Constant"}.get(mode, "CIM_CurveUser")
    return str(mode).rsplit("::", 1)[-1]


def _point_direction(spline, index):
    point = spline.bezier_points[index]
    tangent = (point.handle_right - point.co if spline.use_cyclic_u or index < len(spline.bezier_points) - 1
               else point.co - point.handle_left)
    if tangent.length_squared < 1e-16:
        tangent = (spline.bezier_points[min(index + 1, len(spline.bezier_points)-1)].co
                   - spline.bezier_points[max(0, index-1)].co)
    return tangent.normalized()


def _z_up_normal(tangent):
    normal = tangent.cross(Vector((0, 0, 1)))
    return normal.normalized() if normal.length_squared > 1e-12 else Vector((1, 0, 0))


def initialize_tilt(obj, *, force=False, authored_to_curve=None):
    """Convert UE target frames to editable Z-Up tilt; preserve subsequent edits.

    Mesh roll is radians. A path's quaternion defines its desired up direction,
    not an Euler roll channel. Work in the original component frame before
    projecting the target normal into the grouped curve's tangent plane.
    """
    curve = obj.data
    if not force and curve.get("ue_spline_tilt_initialized"):
        return
    props = json.loads(curve.get("ue_spline_properties", "{}"))
    raw = curve.get("ue_spline_segments")
    records = json.loads(raw) if raw else [{"Properties": props,
        "SplineIndices": list(range(len(curve.splines))),
        "ComponentToCurve": [list(row) for row in (authored_to_curve or Matrix.Identity(4))]}]
    curve.twist_mode = "Z_UP"
    mapping = json.loads(curve.get("ue_spline_point_indices", "[]"))
    warning = False
    transformed_frame = False
    for record_index, record in enumerate(records):
        settings = record.get("Properties") or {}
        params = settings.get("SplineParams") or {}
        mesh_span = obj.get("ue_spline_kind") == "MESH_SPAN" or raw is not None
        matrix = Matrix(record.get("ComponentToCurve", Matrix.Identity(4))).to_3x3()
        columns = [matrix.col[i] for i in range(3)]
        lengths = [column.length for column in columns]
        conformal = (all(math.isclose(length, lengths[0], rel_tol=1e-5, abs_tol=1e-7) for length in lengths)
                     and all(abs(columns[i].dot(columns[j])) < 1e-6*max(1., lengths[i]*lengths[j])
                             for i, j in ((0, 1), (0, 2), (1, 2))))
        up_in_curve = (matrix @ _vector(settings.get("SplineUpDir", {"Z": 1}), 1.)).normalized()
        transformed_frame |= (not conformal or abs(up_in_curve.z) < 1.-1e-6)
        try:
            inverse = matrix.inverted()
        except ValueError:
            warning = True
            continue
        axis = str(settings.get("ForwardAxis", "X")).rsplit("::", 1)[-1]
        offset = {"Y": math.pi/2, "1": math.pi/2, "Z": -math.pi/2, "2": -math.pi/2}.get(axis, 0.)
        rotation = (settings.get("SplineCurves") or {}).get("Rotation") or settings.get("SplineRotInfo") or {}
        rotations = rotation.get("Points") or []
        positions = ((settings.get("SplineCurves") or {}).get("Position") or settings.get("SplineInfo") or {}).get("Points") or []
        for spline_index in record.get("SplineIndices", [record_index]):
            if spline_index >= len(curve.splines):
                continue
            spline = curve.splines[spline_index]
            if spline.type != "BEZIER":
                continue
            previous = None
            previous_roll = 0.
            for index, point in enumerate(spline.bezier_points):
                tangent = _point_direction(spline, index)
                source_tangent = (inverse @ tangent).normalized()
                roll = 0.
                if mesh_span:
                    roll = _number(params.get("StartRoll" if index == 0 else "EndRoll", 0.)) + offset
                    up = _vector(settings.get("SplineUpDir", {"Z": 1}), 1.)
                    normal = source_tangent.cross(up).normalized()
                    if normal.length_squared < 1e-12:
                        normal = _z_up_normal(source_tangent)
                    normal = Quaternion(source_tangent, roll) @ normal
                else:
                    original = mapping[spline_index][index] if spline_index < len(mapping) else index
                    key = positions[original].get("InVal", original) if original < len(positions) else original
                    match = next((item for item in rotations if abs(item.get("InVal", 0.)-key) < 1e-6), None)
                    if match is None and rotations:
                        match = min(rotations, key=lambda item: abs(item.get("InVal", 0.)-key))
                        warning = True  # Do not silently claim exact quaternion interpolation.
                    value = (match or {}).get("OutVal") or {}
                    q = Quaternion((value.get("W", 1.), value.get("X", 0.), value.get("Y", 0.), value.get("Z", 0.)))
                    q.normalize()
                    ue_up = settings.get("DefaultUpVector", {"Z": 1})
                    up = q @ Vector((ue_up.get("X", 0.), ue_up.get("Y", 0.), ue_up.get("Z", 0.)))
                    up.y = -up.y
                    normal = source_tangent.cross(up).normalized()
                target = matrix @ normal
                target -= tangent * target.dot(tangent)
                if tangent.length_squared < .5 or target.length_squared < 1e-12:
                    warning = True
                    continue
                target.normalize()
                baseline = _z_up_normal(tangent)
                angle = math.atan2(tangent.dot(baseline.cross(target)), baseline.dot(target))
                reference = roll if previous is None else previous + roll - previous_roll
                angle += math.tau * round((reference-angle)/math.tau)
                point.tilt = angle
                previous, previous_roll = angle, roll
            spline.tilt_interpolation = "EASE" if mesh_span and settings.get("bSmoothInterpRollScale") else "LINEAR"
    curve["ue_spline_tilt_initialized"] = True
    if transformed_frame and obj.get("ue_spline_kind") == "MESH_SPAN":
        obj["ue_spline_tilt_warning"] = strings.MESSAGE_ASSET_SPLINE_FRAME
    elif warning:
        obj["ue_spline_tilt_warning"] = strings.MESSAGE_ASSET_SPLINE_DEGENERATE
    elif "ue_spline_tilt_warning" in obj:
        del obj["ue_spline_tilt_warning"]
    curve.update_tag()


def _point_runs(points, closed):
    """Split constant-interpolation jumps instead of drawing false connectors."""
    count = len(points)
    edge_count = count if closed else count - 1
    breaks = {i for i in range(edge_count) if _mode(points[i]) == "CIM_Constant"}
    if not breaks:
        return [(list(range(count)), closed)]
    start = (min(breaks) + 1) % count if closed else 0
    indices = [(start + i) % count for i in range(count)]
    runs, run = [], []
    for index in indices:
        run.append(index)
        if index in breaks:
            runs.append((run, False))
            run = []
    if run:
        runs.append((run, False))
    return runs


def create_spline(entry, name, collection, location_scale):
    """Return a local-space Curve; the map importer applies component transforms.

    Unreal tangents are derivatives with respect to the input key. Multiplying
    each by its segment's key interval / 3 gives exact cubic Bezier handles,
    including broken tangents and nonuniform input keys. Cooked auto tangents
    stay FREE so Blender cannot recalculate a different path.
    """
    props = entry.get("Properties") or {}
    curves = props.get("SplineCurves") or {}
    position = curves.get("Position") or props.get("SplineInfo") or {}
    source_type = entry.get("SourceType") or entry.get("Type")
    is_brush = source_type == "EndSplineBrushComponent"
    is_mesh_span = entry.get("Type") == "SplineMeshComponent"
    if is_mesh_span:
        params = props.get("SplineParams") or {}
        if not params:
            return None
        position = {"Points": [
            {"InVal": 0, "OutVal": params.get("StartPos", {}),
             "LeaveTangent": params.get("StartTangent", {}), "InterpMode": "CIM_CurveUser"},
            {"InVal": 1, "OutVal": params.get("EndPos", {}),
             "ArriveTangent": params.get("EndTangent", {}), "InterpMode": "CIM_CurveUser"},
        ]}
    points = position.get("Points") or []
    if not points:
        return None
    keys = [_number(point.get("InVal", i)) for i, point in enumerate(points)]
    if any(right <= left for left, right in zip(keys, keys[1:])):
        raise ValueError(strings.MESSAGE_SPLINE_INPUT_KEYS_MUST_BE_STRICTLY_INCREASING)
    coords = [_vector(point.get("OutVal"), location_scale) for point in points]
    # Rebirth's brush-authoring outlines bound closed volumes, but their cooked
    # instances omit bClosedLoop. Apply that class-specific boundary convention
    # without changing ordinary paths or overriding explicit serialized flags.
    closed = not is_mesh_span and bool(props.get("bClosedLoop", position.get("bIsLooped", is_brush)))
    loop_interval = _number(position.get("LoopKeyOffset", 1))
    if props.get("bLoopPositionOverride") and "LoopPosition" in props:
        loop_interval = _number(props["LoopPosition"]) - keys[-1]
    if closed and loop_interval <= 0:
        raise ValueError(strings.MESSAGE_SPLINE_LOOP_KEY_MUST_FOLLOW_THE_FINAL_INPUT_KEY)
    runs = _point_runs(points, closed)

    curve = bpy.data.curves.new(name, "CURVE")
    obj = None
    try:
        curve.dimensions = "3D"
        curve.resolution_u = 12
        curve.twist_mode = "MINIMUM"
        # UE attachment to a spline uses the component transform. Blender's
        # path animation would additionally move children along the curve.
        curve.use_path = False
        for indices, cyclic in runs:
            spline = curve.splines.new("BEZIER")
            spline.bezier_points.add(len(indices) - 1)
            spline.use_cyclic_u = cyclic
            for point, index in zip(spline.bezier_points, indices):
                point.handle_left_type = point.handle_right_type = "FREE"
                point.co = coords[index]
                point.handle_left = point.handle_right = coords[index]
            pairs = list(zip(range(len(indices) - 1), range(1, len(indices))))
            if cyclic:
                pairs.append((len(indices) - 1, 0))
            for left, right in pairs:
                i, j = indices[left], indices[right]
                interval = keys[j] - keys[i] if j > i else loop_interval
                if _mode(points[i]) == "CIM_Linear":
                    tangent = (coords[j] - coords[i]) / 3
                    leave, arrive = tangent, tangent
                else:
                    leave = _vector(points[i].get("LeaveTangent"), location_scale) * (interval / 3)
                    arrive = _vector(points[j].get("ArriveTangent"), location_scale) * (interval / 3)
                spline.bezier_points[left].handle_right = coords[i] + leave
                spline.bezier_points[right].handle_left = coords[j] - arrive

        # Preserve full rotation/scale metadata as well as the editable tilt
        # initialized below. Scalar radius cannot encode Unreal's XYZ scale.
        curve["ue_spline_properties"] = json.dumps(
            {key: props[key] for key in _SPLINE_PROPERTIES if key in props},
            ensure_ascii=False, separators=(",", ":"),
        )
        curve["ue_spline_point_indices"] = json.dumps([indices for indices, _ in runs])
        curve["ue_spline_coordinate_scale"] = location_scale
        curve["ue_spline_schema"] = 1
        world_space = ((entry.get("SourceType") or entry.get("Type")) == "SQEX_SplineComponent"
                       and bool(props.get("SplineInfo")) and not curves.get("Position"))
        curve["ue_spline_authored_space"] = "WORLD" if world_space else "LOCAL"
        obj = bpy.data.objects.new(name, curve)
        obj["source_type"] = entry.get("SourceType") or entry.get("Type") or "SplineComponent"
        obj["ue_spline_closed_loop"] = closed
        obj["ue_spline_point_count"] = len(points)
        obj["ue_spline_kind"] = "MESH_SPAN" if is_mesh_span else "PATH"
        if is_brush:
            obj["ue_spline_closed_loop_inferred"] = "bClosedLoop" not in props and "bIsLooped" not in position
            tag_brush_outline(obj, entry)
        collection.objects.link(obj)
        initialize_tilt(obj)
        return obj
    except Exception:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.curves.remove(curve)
        raise


def tag_brush_outline(obj, entry):
    """Keep volume identity on both editable curves and empty-outline helpers."""
    if (entry.get("SourceType") or entry.get("Type")) != "EndSplineBrushComponent":
        return
    owner = entry.get("SplineBrushOwner") or {}
    obj["ue_spline_kind"] = "VOLUME_OUTLINE"
    obj["ue_spline_brush_owner"] = json.dumps(owner, ensure_ascii=False, separators=(",", ":"))
    obj["ue_volume_type"] = owner.get("Type") or ""
    if obj.type == "EMPTY":
        obj["ue_spline_point_count"] = 0
        obj["ue_spline_empty_reason"] = "No serialized outline points; cooked brush may still contain a volume"


def finalize_world_space_paths(objects):
    """Localize legacy SQEX points/handles while keeping their root hierarchy."""
    paths = [obj for obj in objects if obj.type == "CURVE"
             and obj.data.get("ue_spline_authored_space") == "WORLD"
             and not obj.data.get("ue_spline_localized")]
    if not paths:
        return
    bpy.context.view_layer.update()
    for obj in paths:
        try:
            inverse = obj.matrix_world.inverted()
        except ValueError:
            # A zero-scale parent cannot represent a world-space path. Keep
            # readable geometry and record why this one could not be attached.
            obj["ue_spline_attachment_warning"] = strings.MESSAGE_ASSET_SPLINE_ATTACHMENT
            obj.parent = None
            obj.matrix_world = Matrix.Identity(4)
            inverse = Matrix.Identity(4)
        obj.data.transform(inverse)
        initialize_tilt(obj, force=True, authored_to_curve=inverse)
        obj.data["ue_spline_localized"] = True
