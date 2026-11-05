"""Material previews and bounded projection onto imported receiver surfaces."""

from ...language import strings

import json
import re
import math

import bpy
import numpy as np
from mathutils import Vector

from ...core.blender.import_cache import find_datablock, remember_datablock
from .lights import apply_component_visibility, float_or_default


def reference_path(reference):
    if isinstance(reference, dict):
        reference = reference.get("ObjectPath") or reference.get("ObjectName") or ""
    path = str(reference or "")
    if "'" in path:
        path = path.split("'", 2)[1]
    return "" if path.casefold() == "none" else path


def _material(path, session):
    if not path:
        return None
    source = getattr(session, "cache_namespace", "loaded-images")
    texture_source = getattr(session, "texture_namespace", source)
    key = (source, texture_source, path.casefold(), True)
    material = find_datablock("materials", "decal-plane-material", key,
        lambda m: (m.get("ue_source_id"), m.get("ue_texture_namespace"), m.get("ue_decal_material", "").casefold(),
                   m.get("ue_decal_box_projection", False)), session)
    if material is not None:
        return material
    if session is None or not hasattr(session, "material_instance"):
        return next((m for m in bpy.data.materials if m.get("ue_virtual_path", "").casefold() == path.casefold()), None)
    from ..unreal_mesh.materials import build_material
    request_path = path
    profile = getattr(session, "profile", None)
    if profile is not None and not profile.gargoyle_profile.startswith("generic:"):
        from ..unreal_package.paths import _game_asset_path_to_virtual_uasset
        request_path = _game_asset_path_to_virtual_uasset(path, profile=profile) or path
        # The title material action returns raw parameter properties. The
        # shared inventory follows effective textures through parent materials.
        inventory = session.request({"action": "generic_material", "assetPath": request_path, "objectPath": path}).get("material") or {}
    else:
        inventory = session.material_instance(request_path)
    base = build_material(path.rsplit("/", 1)[-1].split(".")[0], path, inventory, session)
    # Keep the ordinary surface material and user PBR mappings intact.
    material = base.copy()
    material.name = base.name + "_DecalPlane"
    material["ue_decal_material"] = path
    material["ue_decal_box_projection"] = True
    # The ordinary material cache must never return this approximated decal
    # surface when a mesh requests the original UE material.
    if "ue_virtual_path" in material:
        del material["ue_virtual_path"]
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    textures = [n for n in nodes if n.type == "TEX_IMAGE" and n.image is not None]
    if not shader.inputs["Base Color"].is_linked:
        def score(node):
            name = (node.label + " " + node.get("ue_texture_path", "")).casefold()
            if re.search(r"normal|rough|metal|mask|opacity|occlusion|height|_orm|_n(?:\W|$)", name):
                return -1
            return 1 if re.search(r"albedo|base.?colou?r|diffuse|decal.?colou?r|colou?r|_bc(?:\W|$)|_d(?:\W|$)", name) else 0
        candidates = [n for n in textures if score(n) > 0 or (len(textures) == 1 and score(n) >= 0)]
        if candidates:
            texture = max(candidates, key=score)
            links.new(texture.outputs["Color"], shader.inputs["Base Color"])
            if not shader.inputs["Alpha"].is_linked:
                links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])
            material["ue_decal_texture_inference"] = texture.get("ue_texture_path", "")
    if shader.inputs["Base Color"].is_linked and not shader.inputs["Alpha"].is_linked:
        color_source = shader.inputs["Base Color"].links[0].from_node
        if color_source.type == "TEX_IMAGE":
            links.new(color_source.outputs["Alpha"], shader.inputs["Alpha"])
    if not shader.inputs["Normal"].is_linked:
        normal = next((n for n in textures if re.search(r"normal|_n(?:\W|$)", n.label + " " + n.get("ue_texture_path", ""), re.I)), None)
        if normal is not None:
            from ...core.blender.material_nodes import make_normal_map
            mapped = make_normal_map(material.node_tree, links, normal.outputs["Color"], (-160, -220), directx=False)
            links.new(mapped.outputs["Normal"], shader.inputs["Normal"])
    fade = nodes.new("ShaderNodeAttribute")
    fade.attribute_name = "ue_decal_depth"
    fade.label = "UE decal box depth fade"
    absolute = nodes.new("ShaderNodeMath")
    absolute.operation = "ABSOLUTE"
    links.new(fade.outputs["Fac"], absolute.inputs[0])
    depth_fade = nodes.new("ShaderNodeMath")
    depth_fade.operation = "MULTIPLY_ADD"
    depth_fade.use_clamp = True
    depth_fade.inputs[1].default_value = -4.
    depth_fade.inputs[2].default_value = 4.
    links.new(absolute.outputs[0], depth_fade.inputs[0])
    multiply = nodes.new("ShaderNodeMath")
    multiply.operation = "MULTIPLY"
    if shader.inputs["Alpha"].is_linked:
        links.new(shader.inputs["Alpha"].links[0].from_socket, multiply.inputs[0])
    else:
        multiply.inputs[0].default_value = shader.inputs["Alpha"].default_value
    links.new(depth_fade.outputs[0], multiply.inputs[1])
    links.new(multiply.outputs[0], shader.inputs["Alpha"])
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = "DITHERED"
    elif hasattr(material, "blend_method"):
        material.blend_method = "HASHED"
    material.use_backface_culling = False
    material["ue_decal_texture_status"] = strings.MESSAGE_ASSET_TEXTURED if shader.inputs["Base Color"].is_linked else (
        strings.MESSAGE_ASSET_TEXTURED_NORMAL if shader.inputs["Normal"].is_linked else strings.MESSAGE_ASSET_TEXTURE_UNIDENTIFIED)
    remember_datablock("materials", material, session)
    return material


def create_decal_object(name, props, collection, location_scale=0.01, material_session=None):
    size = props.get("DecalSize") or {}
    # UE's box spans +/- DecalSize in the component's Y/Z plane. X is depth.
    width = abs(float_or_default(size.get("Y"), 256.0) * location_scale)
    height = abs(float_or_default(size.get("Z"), 256.0) * location_scale)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0, width, -height), (0, -width, -height),
                      (0, -width, height), (0, width, height)], [], [(0, 3, 2, 1)])
    uv = mesh.uv_layers.new(name="UVMap")
    # DeferredDecal.usf uses local (Z,Y) for (U,V), followed by the same
    # image-space V flip used by imported meshes.
    coords = [(0, 1), (0, 0), (1, 0), (1, 1)]
    for loop in mesh.loops:
        uv.data[loop.index].uv = coords[loop.vertex_index]
    mesh.attributes.new("ue_decal_depth", "FLOAT", "POINT")
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj["ue_decal_plane"] = True
    obj["ue_decal_projection"] = "Flat plane at component origin"
    obj["ue_decal_size"] = [float_or_default(size.get(k), default) for k, default in zip("XYZ", (128.0, 256.0, 256.0))]
    path = reference_path(props.get("DecalMaterial"))
    obj["ue_decal_material"] = path
    try:
        material = _material(path, material_session)
        if material is not None:
            mesh.materials.append(material)
            obj["ue_decal_texture_status"] = material.get("ue_decal_texture_status", strings.MESSAGE_ASSET_MATERIAL_EXISTING)
        else:
            obj["ue_decal_texture_status"] = strings.MESSAGE_ASSET_MATERIAL_UNAVAILABLE
    except Exception as exc:
        obj["ue_decal_texture_status"] = strings.MESSAGE_ASSET_MATERIAL_ERROR.format(error=exc)
        print(f"[Talisman Decal] {name}: {exc}")
    obj["ue_decal_settings"] = json.dumps({k: props[k] for k in (
        "DecalColor", "SortOrder", "FadeScreenSize", "FadeStartDelay", "FadeDuration",
        "FadeInStartDelay", "FadeInDuration") if k in props})
    obj["ue_decal_sort_order"] = int(float_or_default(props.get("SortOrder"), 0))
    obj["ue_decal_import_scale"] = location_scale
    if hasattr(obj, "visible_shadow"):
        obj.visible_shadow = False
    apply_component_visibility(obj, props)
    return obj


def _clip_polygon(polygon, extents):
    """Clip positions and interpolated receiver normals against six box planes."""
    for axis in range(3):
        for sign in (-1, 1):
            output = []
            if not polygon:
                return []
            previous = polygon[-1]
            distance = extents[axis] - sign * previous[0][axis]
            for current in polygon:
                next_distance = extents[axis] - sign * current[0][axis]
                if (distance >= 0) != (next_distance >= 0):
                    t = distance / (distance - next_distance)
                    output.append((previous[0].lerp(current[0], t), previous[1].lerp(current[1], t)))
                if next_distance >= 0:
                    output.append(current)
                previous, distance = current, next_distance
            polygon = output
    return polygon


def _candidate_triangles(positions, triangles, extents):
    # Terrain and Nanite receivers can contain millions of triangles. Bound
    # temporary arrays while rejecting triangles outside this small projector.
    extents = np.asarray(extents)
    for start in range(0, len(triangles), 65_536):
        points = positions[triangles[start:start + 65_536]]
        candidates = np.all((points.min(axis=1) <= extents) &
                            (points.max(axis=1) >= -extents), axis=1)
        yield from start + np.flatnonzero(candidates)


def project_decals(objects, *, max_triangles=250_000):
    """Snapshot evaluated receivers after placement, including collection/GN instances.

    Receiver triangles are clipped in decal space rather than shrinkwrapping a
    grid. This preserves holes, separate surfaces and the authored depth bounds.
    Existing materials, UVs and receiver meshes are never modified.
    """
    objects = [obj for obj in objects if obj.get("ue_decal_plane")]
    if not objects:
        return 0
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    receivers = []
    for instance in depsgraph.object_instances:
        obj = instance.object
        owner = (instance.parent if instance.is_instance else obj)
        original = obj.original
        owner = owner.original if owner else None
        source_hidden = obj.hide_render and not (instance.is_instance and (original.get("ue_foliage_source") or original.get("sqex_foliage_source")))
        if obj.type != "MESH" or not instance.show_self or source_hidden or (owner is not None and owner.hide_render):
            continue
        if not obj.data.polygons:
            continue
        if any(item is not None and (item.get("ue_decal_plane") or item.get("ue_collision_preview")
                                     or not item.get("ue_receives_decals", True)) for item in (original, owner)):
            continue
        if not instance.is_instance and (obj.hide_get() or (obj.get("ue_foliage_source") or obj.get("sqex_foliage_source"))):
            continue
        receivers.append((obj, instance.matrix_world.copy()))
    if not receivers:
        for decal in objects:
            decal["ue_decal_projection"] = "Flat preview: no eligible receiver in projection box"
        return 0
    bounds = np.asarray([[world @ Vector(corner) for corner in receiver.bound_box]
                         for receiver, world in receivers])
    receiver_min, receiver_max = bounds.min(axis=1), bounds.max(axis=1)
    cache = {}
    cache_bytes = 0
    projected = 0
    for rank, decal in enumerate(sorted(objects, key=lambda obj: obj.get("ue_decal_sort_order", 0))):
        scale = abs(decal.get("ue_decal_import_scale", .01))
        extents = [abs(value * scale) for value in decal["ue_decal_size"]]
        if not all(math.isfinite(value) and value > 1e-10 for value in extents) or abs(decal.matrix_world.determinant()) < 1e-12:
            decal["ue_decal_projection"] = "Flat preview: degenerate projection box"
            continue
        inverse = decal.matrix_world.inverted()
        corners = np.asarray([decal.matrix_world @ Vector((x, y, z))
                              for x in (-extents[0], extents[0]) for y in (-extents[1], extents[1])
                              for z in (-extents[2], extents[2])])
        nearby = np.all((receiver_min <= corners.max(axis=0)) & (receiver_max >= corners.min(axis=0)), axis=1)
        vertices, faces, normals, uvs, depths = [], [], [], [], []
        receiver_count = 0
        offset = .0001 * scale / .01 * (1 + min(rank, 100) * .05)
        normal_to_local = decal.matrix_world.to_3x3().transposed()
        offset_to_local = inverse.to_3x3()
        budget_exceeded = False
        for receiver_index in np.flatnonzero(nearby):
            receiver, world = receivers[receiver_index]
            transform = inverse @ world
            bounds = [transform @ Vector(corner) for corner in receiver.bound_box]
            if any(min(point[axis] for point in bounds) > extents[axis] or
                   max(point[axis] for point in bounds) < -extents[axis] for axis in range(3)):
                continue
            mesh = receiver.data
            key = mesh.as_pointer()
            if key not in cache:
                mesh.calc_loop_triangles()
                positions = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
                mesh.vertices.foreach_get("co", positions)
                triangles = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
                mesh.loop_triangles.foreach_get("vertices", triangles)
                size = positions.nbytes + triangles.nbytes
                if cache_bytes + size > 128 * 1024 * 1024:
                    cache.clear()
                    cache_bytes = 0
                cache[key] = positions.reshape(-1, 3), triangles.reshape(-1, 3)
                cache_bytes += size
            positions, triangles = cache[key]
            local = positions @ np.asarray(transform.to_3x3()).T + np.asarray(transform.translation)
            normal_matrix = world.to_3x3().inverted_safe().transposed()
            before = len(faces)
            for triangle_index in _candidate_triangles(local, triangles, extents):
                indices = triangles[triangle_index]
                triangle = mesh.loop_triangles[triangle_index]
                points = [Vector(local[index]) for index in indices]
                world_points = [world @ mesh.vertices[index].co for index in indices]
                face_normal = (world_points[1] - world_points[0]).cross(world_points[2] - world_points[0]).normalized()
                # Preserve smooth receiver normals; hard faces retain their face normal.
                polygon = _clip_polygon([(point, (normal_matrix @ mesh.corner_normals[loop].vector).normalized())
                                         for point, loop in zip(points, triangle.loops)], extents)
                if len(polygon) < 3 or face_normal.length_squared < .5:
                    continue
                if len(faces) + len(polygon) - 2 > max_triangles:
                    budget_exceeded = True
                    break
                start = len(vertices)
                for point, normal in polygon:
                    if normal.length_squared < .5:
                        normal = face_normal
                    vertices.append(point + offset_to_local @ (normal.normalized() * offset))
                    normals.append((normal_to_local @ normal).normalized())
                    uvs.append((point.z / extents[2] * .5 + .5, point.y / extents[1] * .5 + .5))
                    depths.append(point.x / extents[0])
                faces.extend((start, start + i, start + i + 1) for i in range(1, len(polygon) - 1))
            receiver_count += len(faces) > before
            if budget_exceeded:
                break
        if budget_exceeded:
            decal["ue_decal_projection"] = "Flat preview: projection triangle budget exceeded"
            continue
        if not faces:
            decal["ue_decal_projection"] = "Flat preview: no eligible receiver in projection box"
            continue
        mesh = bpy.data.meshes.new(decal.name + "_Projected")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        uv = mesh.uv_layers.new(name="UVMap")
        for loop in mesh.loops:
            uv.data[loop.index].uv = uvs[loop.vertex_index]
        depth = mesh.attributes.new("ue_decal_depth", "FLOAT", "POINT")
        depth.data.foreach_set("value", depths)
        mesh.normals_split_custom_set_from_vertices(normals)
        for polygon in mesh.polygons:
            polygon.use_smooth = True
        old = decal.data
        for material in old.materials:
            mesh.materials.append(material)
        decal.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
        decal["ue_decal_projection"] = "Receiver surfaces clipped to authored box (static snapshot)"
        decal["ue_decal_receiver_count"] = receiver_count
        decal["ue_decal_projected_triangles"] = len(faces)
        projected += 1
    return projected
