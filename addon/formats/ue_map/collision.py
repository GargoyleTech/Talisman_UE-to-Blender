"""Cooked collision meshes and optional BodySetup bounds previews for Rebirth."""

import json
import math

import bpy
import numpy as np
from mathutils import Vector

from ...core.blender.mesh_geometry import populate_triangle_mesh


class PackageCollisionResolver:
    """Share decoded mesh datablocks across placements in a package batch."""

    def __init__(self, session, location_scale):
        self.session = session
        self.location_scale = location_scale
        self.meshes = {}

    def __call__(self, object_path):
        from ..unreal_package.paths import _texture_package_path

        key = object_path.casefold()
        if key in self.meshes:
            return self.meshes[key]
        self.meshes[key] = None
        mesh = None
        try:
            path, _name = _texture_package_path(object_path, profile=self.session.profile)
            payload = self.session.collision_mesh(path)
            for warning in payload.get("warnings") or []:
                print(f"[Collision] {object_path}: {warning}")
            if not payload.get("triangleCount"):
                return None
            vertices = np.asarray(payload["positions"], dtype=np.float32) * np.array(
                (self.location_scale, -self.location_scale, self.location_scale), dtype=np.float32)
            triangles = np.asarray(payload["indices"], dtype=np.int32).reshape(-1, 3)[:, (0, 2, 1)]
            mesh = bpy.data.meshes.new((payload.get("name") or "Collision") + " Collision")
            populate_triangle_mesh(mesh, vertices, triangles, smooth=False)
            for field, attribute in (("collisionMaterialIndices", "ue_collision_material_index"),
                                     ("collisionShapeIndices", "ue_collision_shape_index")):
                if field in payload:
                    mesh.attributes.new(attribute, "INT", "FACE").data.foreach_set("value", payload[field])
            mesh["ue_collision_asset_path"] = object_path
            mesh["ue_collision_geometry_source"] = "COOKED_PHYSX"
            mesh["ue_collision_geometry_kinds"] = ", ".join(payload.get("geometryKinds") or [])
            mesh["ue_collision_parts"] = json.dumps(payload.get("parts") or [], separators=(",", ":"))
            mesh["ue_collision_warnings"] = json.dumps(payload.get("warnings") or [])
            mesh["ue_collision_physical_materials"] = json.dumps(payload.get("physicalMaterials") or [])
            self.meshes[key] = mesh
            return mesh
        except (RuntimeError, ValueError, OSError, KeyError) as error:
            if mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
            print(f"[Collision] {object_path}: cooked geometry unavailable: {error}")
            return None


def create_collision_mesh(mesh, name, collection, entry):
    obj = bpy.data.objects.new(name + " Collision", mesh)
    obj.display_type = "WIRE"
    obj.hide_render = True
    obj["source_type"] = "CollisionAsset"
    obj["ue_collision_asset_path"] = mesh["ue_collision_asset_path"]
    obj["ue_collision_geometry_source"] = "COOKED_PHYSX"
    obj["ue_collision_geometry_kinds"] = mesh["ue_collision_geometry_kinds"]
    props = entry.get("Properties") or {}
    obj["ue_collision_body_instance"] = json.dumps(props.get("BodyInstance") or {})
    obj["ue_body_setup_path"] = (entry.get("BodySetup") or {}).get("ObjectPath") or ""
    collection.objects.link(obj)
    return obj


def create_body_setup_empty(metadata, name, collection, location_scale):
    """Create one cube per BodySetup, in its owning component's local space."""
    obj = bpy.data.objects.new(f"{name}.{metadata.get('Name') or 'BodySetup'}", None)
    obj.empty_display_type = "CUBE"
    obj.empty_display_size = 1.0
    obj["source_type"] = "BodySetup"
    obj["ue_collision_geometry_source"] = "BODY_SETUP_BOUNDS_PREVIEW"
    obj["ue_body_setup_path"] = metadata.get("ObjectPath") or ""
    bounds = metadata.get("Bounds") or {}
    try:
        minimum, maximum = Vector(bounds["Min"]), Vector(bounds["Max"])
        valid = len(minimum) == len(maximum) == 3 and all(
            math.isfinite(low) and math.isfinite(high) and low <= high
            for low, high in zip(minimum, maximum)
        )
    except (KeyError, TypeError, ValueError):
        valid = False
    obj["ue_body_setup_has_bounds"] = valid
    if valid:
        center = (minimum + maximum) * (location_scale * 0.5)
        obj.location = (center.x, -center.y, center.z)
        obj.scale = (maximum - minimum) * (location_scale * 0.5)
    else:
        # Some cooked BodySetups have no retained simple geometry. Keep a
        # recognizable marker at the component origin without inventing bounds.
        obj.empty_display_size = abs(location_scale) * 100.0
    collection.objects.link(obj)
    return obj
