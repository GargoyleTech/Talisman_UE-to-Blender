"""Blender backend for unsimulated Niagara mesh/material resources only."""

from ...language import strings

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import PurePosixPath

import bpy

from ..unreal_package.mesh_import import import_static_mesh_datablock
from ..unreal_package.paths import _game_asset_path_to_virtual_uasset
from ..unreal_mesh.materials import build_material
from .package_data import object_path


@dataclass
class ResourceImportResult:
    collection: object = None
    objects: tuple = ()
    mesh_count: int = 0
    skipped_renderers: int = 0
    warnings: tuple = ()
    failures: tuple = ()


class _RendererImages:
    """Scope extra image references to a renderer's material variant."""

    def __init__(self, session, references):
        self.session = session
        self.cache_namespace = session.cache_namespace
        self.texture_info = getattr(session, 'texture_info', {})
        self.import_textures = getattr(session, 'import_textures', True)
        self.max_texture_resolution = getattr(session, 'max_texture_resolution', 0)
        self.texture_mip_offset = getattr(session, 'texture_mip_offset', 0)
        identity = sha256(json.dumps(references).encode()).hexdigest()
        self.texture_namespace = f"{session.texture_namespace}:niagara:{identity}"

    def __call__(self, path):
        return self.session(path)


def renderer_material(session, path, texture_overrides=(), **bindings):
    name = path.rsplit('/', 1)[-1].split('.', 1)[0]
    data = session.material_instance(path)
    loader = session
    if texture_overrides:
        extras = [{'path': ref, 'labels': [label]} for label, ref in texture_overrides]
        data = dict(data, textures=[*(data.get('textures') or ()), *extras])
        loader = _RendererImages(session, texture_overrides)
    if (builder := getattr(session, 'build_niagara_material', None)) is not None:
        return builder(name, path, data, loader, texture_overrides=texture_overrides, **bindings)
    return build_material(name, path, data, loader)


def import_mesh_resources(context, package, session, *, profile, scale_factor=0.01,
                          parent_collection=None, select=True):
    """Create one object per mesh/material variant, sharing source geometry.

    The source meshes retain their original transforms and visibility.
    """
    skipped = sum(r.source.type != "NiagaraMeshRendererProperties" for r in package.renderers)
    warnings = list(package.warnings)
    if not package.resources:
        return ResourceImportResult(skipped_renderers=skipped, warnings=tuple(warnings))
    collection = bpy.data.collections.new(PurePosixPath(package.asset_path).stem + " · Niagara meshes")
    (parent_collection if parent_collection is not None else context.collection).children.link(collection)
    meshes, materials, objects, failures = {}, {}, [], []
    material_builder = getattr(session, 'build_niagara_material', build_material)
    try:
        for resource in package.resources:
            obj = None
            try:
                key = resource.mesh_path.casefold()
                if key not in meshes:
                    if getattr(profile, "mounted_content_root", ""):
                        virtual_path = _game_asset_path_to_virtual_uasset(resource.mesh_path, profile=profile)
                    else:
                        virtual_path = object_path(resource.mesh_path)
                    if not virtual_path:
                        raise ValueError(strings.MESSAGE_UNSUPPORTED_MESH_REFERENCE.format(mesh_path=(resource.mesh_path)))
                    mesh = import_static_mesh_datablock(
                        context, session.static_mesh(virtual_path), virtual_path,
                        scale_factor=scale_factor, material_session=session,
                        material_builder=material_builder, game_features=False,
                    )
                    mesh["ue_virtual_path"] = virtual_path
                    mesh["ue_source_id"] = session.cache_namespace
                    meshes[key] = mesh
                mesh = meshes[key]
                # Object-linked overrides preserve a shared mesh's section
                # assignments and default materials across different renderers.
                while len(mesh.materials) < len(resource.material_paths):
                    mesh.materials.append(None)
                obj = bpy.data.objects.new(mesh.name, mesh)
                collection.objects.link(obj)
                paths = dict(enumerate(resource.material_paths))
                if resource.texture_bindings or resource.parameter_bindings or resource.atlas_size:
                    for index, surface in enumerate(mesh.materials):
                        if not paths.get(index) and surface is not None:
                            paths[index] = surface.get('ue_virtual_path')
                for index, path in paths.items():
                    if not path:
                        continue
                    material_key = (path.casefold(), resource.texture_bindings, resource.parameter_bindings,
                                    resource.atlas_size)
                    if material_key not in materials:
                        materials[material_key] = renderer_material(
                            session, path, resource.texture_bindings,
                            parameter_overrides=resource.parameter_bindings, atlas_size=resource.atlas_size,
                        )
                    slot = obj.material_slots[index]
                    slot.link = 'OBJECT'
                    slot.material = materials[material_key]
                obj["ue_niagara_asset"] = package.asset_path
                obj["ue_niagara_mesh_path"] = resource.mesh_path
                obj["ue_niagara_material_overrides"] = json.dumps(resource.material_paths)
                obj["ue_niagara_sources"] = json.dumps([
                    {"emitter": ref.emitter_path, "renderer": ref.renderer_path,
                     "rendererExport": ref.renderer_export, "meshIndex": ref.mesh_index}
                    for ref in resource.references
                ])
                obj["ue_source_id"] = session.cache_namespace
                obj["ue_virtual_path"] = mesh["ue_virtual_path"]
                obj["ue_import_scale"] = scale_factor
                objects.append(obj)
            except Exception as exc:
                if obj is not None:
                    bpy.data.objects.remove(obj, do_unlink=True)
                failure = f"{resource.mesh_path}: {exc}"
                failures.append(failure)
                print(f"[Niagara resource WARNING] {failure}")
        for key, mesh in list(meshes.items()):
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
                del meshes[key]
        if not objects:
            bpy.data.collections.remove(collection)
            return ResourceImportResult(skipped_renderers=skipped, warnings=tuple(warnings), failures=tuple(failures))
        collection["ue_niagara_asset"] = package.asset_path
        collection["ue_source_id"] = session.cache_namespace
        collection["ue_niagara_import_mode"] = "MESH_RESOURCES_ONLY"
        collection["ue_niagara_manifest"] = json.dumps(package.manifest(), ensure_ascii=False)
        collection["ue_niagara_failures"] = json.dumps(failures)
        collection["ue_import_scale"] = scale_factor
        if select:
            for selected in context.selected_objects:
                selected.select_set(False)
            for obj in objects:
                obj.select_set(True)
            context.view_layer.objects.active = objects[0]
        return ResourceImportResult(collection, tuple(objects), len({obj.data.as_pointer() for obj in objects}),
                                    skipped, tuple(warnings), tuple(failures))
    except Exception:
        for obj in objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in meshes.values():
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(collection)
        raise
