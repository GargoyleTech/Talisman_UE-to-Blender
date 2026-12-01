"""Resolve cooked Niagara renderer dependencies through Talisman's importers."""

import json

import bpy

from ....core.blender.import_cache import live_datablock
from ...unreal_mesh.materials import build_material
from ...unreal_package.mesh_import import import_static_mesh_datablock
from ...unreal_package.paths import _game_asset_path_to_virtual_uasset
from ..package_data import object_path
from ..resources import renderer_material
from .vab_animation import AUTHORED_NORMAL


PROGRAM_SCALE = 0.01


def renderer_specs(emitters):
    for emitter in emitters:
        yield from emitter.get("renderers") or [emitter.get("renderer", {})]


def bind_resources(context, program, collection, session):
    source = program["source"]
    sprite_assets = source.get("sprite_resources", {})
    mesh_assets = source.get("mesh_resources", {})
    surfaces, holders = {}, {}
    geometry = getattr(session, "_niagara_renderer_meshes", None)
    if geometry is None:
        geometry = {}
    mesh_builder = getattr(session, 'build_niagara_material', build_material)

    def material(path, texture_overrides=(), *, uv_map='Coordinate0', independent_parameters=(), parameter_overrides=(),
                 atlas_size=(), atlas_attribute=''):
        ref = object_path(path)
        if ref is None:
            return None
        key = ref.casefold(), texture_overrides, uv_map, independent_parameters, parameter_overrides, atlas_size, atlas_attribute
        if key not in surfaces:
            surfaces[key] = renderer_material(session, ref, texture_overrides, uv_map=uv_map,
                                              independent_parameters=independent_parameters,
                                              parameter_overrides=parameter_overrides,
                                              atlas_size=atlas_size, atlas_attribute=atlas_attribute)
        return surfaces[key]

    def import_mesh(name, descriptor, preserve_normals):
        asset_ref = descriptor.get("asset")
        if getattr(session.profile, "mounted_content_root", ""):
            path = _game_asset_path_to_virtual_uasset(asset_ref, profile=session.profile)
        else:
            path = object_path(asset_ref)
        if not path:
            raise ValueError(f"Niagara mesh renderer source is unreadable: {name}")
        key = path.casefold(), preserve_normals
        mesh = geometry.get(key)
        if not live_datablock("meshes", mesh):
            decoded = session.static_mesh(path)
            mesh = import_static_mesh_datablock(
                context, decoded, path, scale_factor=PROGRAM_SCALE,
                material_session=session, material_builder=mesh_builder, game_features=False,
            )
            mesh["ue_virtual_path"] = path
            mesh["ue_source_id"] = session.cache_namespace
            sections = decoded.get('sections') or []
            index_count = len(decoded['indices']) if decoded.get('indices') is not None else 0
            if all(type(s.get('firstIndex')) is int and s['firstIndex'] >= 0 and s['firstIndex'] % 3 == 0
                   and type(s.get('triangleCount')) is int and s['triangleCount'] > 0
                   and s['firstIndex'] + 3 * s['triangleCount'] <= index_count
                   for s in sections):
                mesh['_niagara_triangle_sections'] = json.dumps(
                    [[s['firstIndex'] // 3, s['triangleCount']] for s in sections])
            if preserve_normals:
                authored = mesh.attributes.new(AUTHORED_NORMAL, "FLOAT_VECTOR", "POINT")
                authored.data.foreach_set("vector", [c for x, y, z in decoded["normals"] for c in (x, -y, z)])
            geometry[key] = mesh
        obj = bpy.data.objects.new(name, mesh)
        obj["ue_virtual_path"] = path
        obj["ue_source_id"] = session.cache_namespace
        obj.hide_render = True
        collection.objects.link(obj)
        return obj

    def texture_refs(descriptor):
        return tuple(sorted((label, ref) for label, path in descriptor.get("textures", {}).items()
                            if (ref := object_path(path))))

    def bind_renderer(renderer):
        kind = renderer.get("kind")
        independent_parameters = tuple((slot, tuple(names)) for slot, names in
                                       sorted(renderer.pop('particle_parameters', {}).items()))
        if kind in {"sprite", "ribbon"}:
            name = renderer.pop("material", None)
            descriptor = sprite_assets.get(name, {})
            path = renderer.pop("material_asset", None) or descriptor.get("material") or name
            if surface := material(path, texture_refs(descriptor), uv_map='UVMap',
                                   independent_parameters=independent_parameters):
                renderer["material"] = surface.name
                if kind == 'sprite' and independent_parameters and surface.get('sqex_rmi_particle_policy'):
                    renderer['realize_instances'] = True
        elif kind == "mesh":
            material_settings = renderer.pop('particle_material', {})
            parameter_overrides = tuple((name, tuple(value)) for name, value in
                                        sorted(material_settings.get('constants', {}).items()))
            atlas_size = tuple(material_settings.get('atlas_size', ()))
            atlas_attribute = material_settings.get('atlas_attribute', '')
            name = renderer.get("object")
            descriptor = mesh_assets.get(name, {})
            animation = renderer.get("vab_animation", {})
            preserve_normals = animation.get("rotate_normals", False)
            if name not in holders:
                holders[name] = import_mesh(name, descriptor, preserve_normals)
            holder = holders[name]
            renderer["object"] = holder.name
            if preserve_normals and not hasattr(bpy.types, "GeometryNodeSetMeshNormal"):
                animation.pop("rotate_normals", None)
                animation.pop("rotate_tangents", None)
            elif animation.get("rotate_tangents") and not holder.data.attributes.get("ff7r_tangent"):
                animation.pop("rotate_tangents", None)
            overrides = descriptor.get("materials", ())
            overrides = overrides.items() if isinstance(overrides, dict) else enumerate(overrides)
            paths = {str(slot): path for slot, path in overrides if path}
            paths.update(renderer.pop("material_overrides", {}))
            textures = texture_refs(descriptor)
            if textures or independent_parameters or parameter_overrides or atlas_size:
                for slot, surface in enumerate(holder.data.materials):
                    if surface is not None and (path := surface.get("ue_virtual_path")):
                        paths.setdefault(str(slot), path)
            resolved = {}
            for slot, key in paths.items():
                path = sprite_assets.get(key, {}).get("material") or key
                if surface := material(path, textures, independent_parameters=independent_parameters,
                                       parameter_overrides=parameter_overrides, atlas_size=atlas_size,
                                       atlas_attribute=atlas_attribute):
                    resolved[slot] = surface.name
            if resolved:
                renderer["material_overrides"] = resolved
                if (independent_parameters or atlas_attribute) and any(
                        bpy.data.materials[name].get('sqex_rmi_particle_policy') for name in resolved.values()):
                    renderer['realize_instances'] = True

    unavailable = {}
    for emitter in program["emitters"]:
        try:
            for renderer in renderer_specs([emitter]):
                bind_renderer(renderer)
            for binding, descriptor in emitter.get('sample_meshes', {}).items():
                holder_key = 'Sample ' + binding
                if holder_key not in holders:
                    holders[holder_key] = import_mesh(holder_key, descriptor, False)
                if descriptor.get('requires_uv') and not holders[holder_key].data.uv_layers.get('Coordinate0'):
                    raise ValueError('Static mesh sampling requires UV channel zero')
                if descriptor.get('requires_tangents') and not all(
                        holders[holder_key].data.attributes.get(name) for name in ('ff7r_tangent', 'ff7r_tangent_sign')):
                    raise ValueError('Static mesh sampling requires tangent data')
                descriptor['object'] = holders[holder_key].name
        except Exception as exc:
            unavailable[emitter["name"]] = str(exc)
    return holders, unavailable
