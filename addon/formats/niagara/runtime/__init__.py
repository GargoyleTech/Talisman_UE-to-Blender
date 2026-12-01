"""Build editable Geometry Nodes simulations from mounted Niagara systems."""

from bisect import bisect_left
from contextlib import contextmanager
from copy import deepcopy
import json
import math
from pathlib import Path

import bpy
from mathutils import Vector

from ....core.blender.import_cache import live_datablock
from ..scene_bindings import SCENE_GEOMETRY_PLACEHOLDER
from . import attachment_mesh, owner_control, point_light, renderer_resources, user_parameters, vab_resources
from .geometry import build_emitter, pending_particle_sources
from .node_groups import remove_new_node_groups
from .particle_read import emitter_order


_SCHEMA = "talisman-niagara-program-1"
_DXC = Path(__file__).resolve().parents[1] / "dxc" / "dxc.exe"


def _check_program(program):
    if not isinstance(program, dict) or program.get("schema") != _SCHEMA:
        raise ValueError(f"Expected a {_SCHEMA} program")
    if not isinstance(program.get("name"), str) or not program["name"].strip():
        raise ValueError("The Niagara program has no name")
    source = program.get("source")
    fields = {
        "cooked_dxbc": ("asset", "shader_map_hash", "shader_sha256"),
        "cooked_dxil": ("asset", "shader_map_hash", "shader_sha256"),
        "cooked_vm": ("asset", "spawn_vm_sha256", "update_vm_sha256"),
    }
    if not isinstance(source, dict) or source.get("kind") not in fields:
        raise ValueError("The Niagara program has no cooked provenance")
    if any(not isinstance(source.get(key), str) or not source[key] for key in fields[source["kind"]]):
        raise ValueError("The Niagara program has incomplete cooked provenance")
    emitters = program.get("emitters")
    if not isinstance(emitters, list) or not emitters:
        raise ValueError("The Niagara program has no readable emitters")
    if program.get("unsupported") or any(emitter.get("unsupported") for emitter in emitters):
        raise ValueError("The Niagara program contains unsupported expressions")


def _windows(scene, source, activation_frames, deactivation_frames):
    def frames(values, default=()):
        if values is None:
            return default
        if isinstance(values, (int, float)):
            values = (values,)
        if any(not math.isfinite(value) for value in values):
            raise ValueError("Niagara activation and deactivation frames must be finite")
        return sorted(set(values))

    first = scene.frame_start
    starts = frames(activation_frames, (first,))
    stops = frames(deactivation_frames)
    duration = owner_control.deactivation_time(source)
    if duration is not None:
        duration *= scene.render.fps / scene.render.fps_base
    windows = []
    for start in starts:
        pos = bisect_left(stops, start)
        stop = stops[pos] if pos < len(stops) else None
        if duration is not None:
            end = start + duration
            stop = min(stop, end) if stop is not None else end
        if start != stop:
            windows.append((start if start > first or stop is not None else None, stop))
    if not windows:
        raise ValueError("The Niagara system has no active frame range")
    return windows


def _camera(context, emitters, parent):
    if context.scene.camera is not None:
        return context.scene.camera, False
    needs_camera = any(
        emitter.get("camera_view") or emitter.get("shader_camera_view") or emitter.get("scene_view")
        for emitter in emitters
    ) or any(
        not renderer.get("camera") and (
            renderer.get("kind") in {"sprite", "ribbon"} or renderer.get("camera_offset_attribute")
            or renderer.get("facing") in {"camera_position", "camera_plane"}
        )
        for renderer in renderer_resources.renderer_specs(emitters)
    )
    if not needs_camera:
        return None, False
    scene_objects = context.scene.collection.objects
    for camera in scene_objects:
        if camera.type == "CAMERA" and camera.get("_niagara_preview_camera"):
            return camera, False
    data = bpy.data.cameras.new("Niagara Preview Camera")
    camera = bpy.data.objects.new(data.name, data)
    camera["_niagara_preview_camera"] = True
    scene_objects.link(camera)
    center = parent.matrix_world.translation if parent is not None else Vector((0, 0, 0))
    screen = getattr(context, "screen", None)
    view = next((area.spaces.active.region_3d for area in screen.areas if area.type == "VIEW_3D"), None) if screen else None
    direction = view.view_rotation @ Vector((0, 0, 1)) if view is not None else Vector((0, -1, 0.5)).normalized()
    camera.location = center + direction * (view.view_distance if view is not None else 3.0)
    camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    camera.hide_render = True
    return camera, True


def _clear_failed_import(collection, prior_datablocks, light_templates):
    for obj in tuple(collection.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.collections.remove(collection)
    remove_new_node_groups(prior_datablocks["node_groups"])
    point_light.remove_unused(light_templates)
    for kind, before in prior_datablocks.items():
        if kind == "node_groups":
            continue
        datablocks = getattr(bpy.data, kind)
        for item in set(datablocks) - before:
            if item.users == 0:
                datablocks.remove(item)


def _hide_holders(view_layer, holders):
    holders = [obj for obj in holders if live_datablock("objects", obj)]
    if not holders:
        return
    view_layer.update()
    for obj in holders:
        if obj.name in view_layer.objects:
            obj.hide_set(True, view_layer=view_layer)


@contextmanager
def batch_visibility(context, session):
    """Hide Niagara support objects after the whole map or cutscene is linked."""
    if getattr(session, "_niagara_visibility_queue", None) is not None:
        yield
        return
    queue = []
    session._niagara_visibility_queue = queue
    view_layer = context.view_layer
    try:
        yield
    finally:
        session._niagara_visibility_queue = None
        _hide_holders(view_layer, queue)


def _build_window(context, emitters, exported, collection, parent, attachment, camera, scale,
                  window, light_templates, sampled_pending, unavailable, bindings, templates,
                  user_overrides=None):
    owner = None
    start, stop = window
    has_user_params = any(emitter.get("user_parameters") for emitter in emitters)
    if parent is not None or start is not None or has_user_params or any(
        emitter.get("distance_spawn") is not None or emitter.get("owner_motion") or emitter.get("follow_owner")
        for emitter in emitters
    ):
        owner = bpy.data.objects.new(collection.name + " Owner", None)
        owner["_niagara_owner"] = True
        owner.empty_display_type = "PLAIN_AXES"
        owner.parent = parent
        collection.objects.link(owner)
        if start is not None:
            owner_control.animate(owner, context.scene, start, stop)
        if has_user_params:
            combined_specs = {}
            for emitter in emitters:
                for param_name, spec in (emitter.get("user_parameters") or {}).items():
                    combined_specs.setdefault(param_name, spec)
            if combined_specs:
                user_parameters.populate_owner(owner, user_parameters.validate(combined_specs), user_overrides)
    particles, objects = {}, {}
    visible = False
    for index, spec in enumerate(emitters):
        name = spec["name"]
        if name in unavailable:
            continue
        emitter = spec
        if parent is not None and "follow_owner" not in spec and not spec.get("owner_motion"):
            emitter = dict(spec, follow_owner=True)
        try:
            producers = emitter.get("reads_particles_from", ())
            event_producers = emitter.get('location_event_sources') or ([emitter['location_event_source']]
                               if emitter.get('location_event_source') else [])
            missing = [producer for producer in producers if producer not in particles]
            missing.extend(producer for producer in event_producers if producer not in objects)
            if missing:
                raise ValueError("Niagara producer was unavailable: " + ", ".join(missing))
            obj = build_emitter(
                context, emitter, collection, owner, attachment=attachment,
                particle_sources={producer: particles[producer] for producer in producers},
                export_particles=name in exported, activation_frame=start, light_templates=light_templates,
                preserve_pending=name in sampled_pending,
                event_source=([objects[producer] for producer in event_producers] if event_producers else None),
                scene_camera=camera, scale=scale, bindings=bindings,
                templates=templates.setdefault(index, {}) if templates is not None else None,
                user_overrides=user_overrides,
            )
        except Exception as exc:
            unavailable[name] = str(exc)
            continue
        obj["ue_niagara_asset"] = collection["ue_niagara_asset"]
        objects[name] = obj
        visible |= any(renderer.get("kind", "points") != "none"
                       for renderer in renderer_resources.renderer_specs([emitter]))
        if name in exported:
            particles[name] = obj, emitter.get("attributes", {})
    return visible


def _clone_renderer_spec(renderer):
    if not isinstance(renderer, dict):
        return renderer
    copied = dict(renderer)
    if isinstance(copied.get("vab_animation"), dict):
        copied["vab_animation"] = dict(copied["vab_animation"])
    if isinstance(copied.get("material_overrides"), dict):
        copied["material_overrides"] = dict(copied["material_overrides"])
    return copied


def _clone_program_for_binding(compiled):
    """Shallow-copy only the small renderer specs mutated by resource binding."""
    emitters = []
    for emitter in compiled["emitters"]:
        copied = dict(emitter)
        if "renderers" in copied and isinstance(copied["renderers"], list):
            copied["renderers"] = [_clone_renderer_spec(r) for r in copied["renderers"]]
        if "renderer" in copied and isinstance(copied["renderer"], dict):
            copied["renderer"] = _clone_renderer_spec(copied["renderer"])
        if "sample_meshes" in copied:
            copied["sample_meshes"] = {name: dict(spec) for name, spec in copied['sample_meshes'].items()}
        emitters.append(copied)
    return {**compiled, "emitters": emitters}


def _compile_for_session(asset_path, session, *, user_overrides=None):
    profile = getattr(session, "profile", None)
    if profile is not None and getattr(profile, "key", "") == "generic_unreal":
        from ..compiler.generic import compile_generic_system

        return compile_generic_system(asset_path, session, user_overrides=user_overrides)
    from ..compiler import compile_system

    return compile_system(asset_path, session, dxc_path=_DXC, user_overrides=user_overrides)


def import_simulation(context, asset_path, session, *, collection=None, parent=None, scale_factor=0.01,
                      activation_frames=None, deactivation_frames=None, user_overrides=None):
    """Translate a mounted Niagara system and link its emitters to the destination scene."""
    if not math.isfinite(scale_factor) or scale_factor <= 0:
        raise ValueError("The Niagara import scale must be finite and positive")
    cache = getattr(session, "_niagara_programs", None)
    base_key = (asset_path.casefold(), ())
    compiled = cache.get(base_key) if cache is not None else None
    if compiled is None:
        compiled = _compile_for_session(asset_path, session)
        _check_program(compiled)
        if cache is not None:
            cache[base_key] = compiled
    key = base_key
    baked_params = {p.casefold() for p in compiled["source"].get("baked_user_params", ())}
    if user_overrides and baked_params:
        baked_overrides = {
            k: v for k, v in user_overrides.items()
            if isinstance(k, str) and (
                k.casefold() in baked_params
                or any(p.startswith(k.casefold() + ".") for p in baked_params)
            )
        }
        if baked_overrides:
            key = (asset_path.casefold(), tuple(sorted(baked_overrides.items())))
            compiled = cache.get(key) if cache is not None else None
            if compiled is None:
                compiled = _compile_for_session(asset_path, session, user_overrides=baked_overrides)
                _check_program(compiled)
                if cache is not None:
                    cache[key] = compiled
    template_cache = getattr(session, "_niagara_emitter_templates", None)
    # New templates can serve later windows immediately. Publish them to the
    # session only after the system succeeds and its datablocks will survive.
    templates = ({index: variants.copy() for index, variants in template_cache.get(key, {}).items()}
                 if template_cache is not None else None)
    program = _clone_program_for_binding(compiled)
    scene = context.scene
    target = collection if collection is not None else context.collection or scene.collection
    source = program["source"]
    windows = _windows(scene, source, activation_frames, deactivation_frames)
    meta_cache = getattr(session, "_niagara_program_meta", None)
    meta = meta_cache.get(key) if meta_cache is not None else None
    if meta is None:
        ordered_compiled, exported = emitter_order(compiled["emitters"])
        order_indices = [compiled["emitters"].index(e) for e in ordered_compiled]
        sampled_pending = pending_particle_sources(ordered_compiled)
        meta = (order_indices, exported, sampled_pending)
        if meta_cache is not None:
            meta_cache[key] = meta
    order_indices, exported, sampled_pending = meta
    emitters = [program["emitters"][i] for i in order_indices]
    for emitter in emitters:
        for name in (emitter.get("scene_view") or {}).values():
            if name is not None:
                viewed = bpy.data.collections.get(name)
                if viewed is not None and (target == viewed or target in viewed.children_recursive):
                    target = scene.collection

    system = bpy.data.collections.new(program["name"])
    kinds = ("node_groups", "actions", "cameras", "lights", "meshes", "materials", "images")
    prior_datablocks = {kind: set(getattr(bpy.data, kind)) for kind in kinds}
    light_templates = []
    new_camera = None
    collision_collection = None
    try:
        target.children.link(system)
        system["ue_niagara_asset"] = asset_path
        system["ue_source_id"] = session.cache_namespace
        system["ue_niagara_import_mode"] = "SIMULATION"
        system["ue_import_scale"] = scale_factor
        if any((emitter.get("scene_view") or {}).get("geometry") == SCENE_GEOMETRY_PLACEHOLDER
               for emitter in emitters):
            collision_collection = bpy.data.collections.new(program["name"] + " Collision Geometry")
            system.children.link(collision_collection)
            for emitter in emitters:
                view = emitter.get("scene_view") or {}
                if view.get("geometry") == SCENE_GEOMETRY_PLACEHOLDER:
                    emitter["scene_view"] = {**view, "geometry": collision_collection.name}
            system["ue_niagara_scene_collision_preview"] = collision_collection.name
        renderer_holders, unavailable = renderer_resources.bind_resources(context, program, system, session)
        bindings = {"Renderer Mesh: " + name: obj for name, obj in renderer_holders.items()}
        holders = list(renderer_holders.values())
        buffers = {}
        vab_meshes = getattr(session, "_niagara_vab_meshes", None)
        for emitter in emitters:
            name = emitter["name"]
            if name in unavailable:
                continue
            try:
                vab_resources.bind_buffers(program.get("vab_buffers", {}), [emitter], system,
                                           created=buffers, mesh_cache=vab_meshes)
            except Exception as exc:
                unavailable[name] = str(exc)
        holders.extend(buffers.values())
        bindings.update({"Vertex Animation: " + name: obj for name, obj in buffers.items()})
        attachment = None
        if "attachment_mesh" in program:
            attachment = attachment_mesh.create(program["attachment_mesh"], system, program["name"])
            holders.append(attachment)
            bindings["Attachment Mesh"] = attachment
        camera, created_camera = _camera(context, emitters, parent)
        if created_camera:
            new_camera = camera
            holders.append(camera)
        visible = False
        for window in windows:
            visible |= _build_window(context, emitters, exported, system, parent, attachment, camera,
                                     scale_factor / renderer_resources.PROGRAM_SCALE, window, light_templates,
                                     sampled_pending, unavailable, bindings, templates,
                                     user_overrides=user_overrides)
        if not visible:
            reasons = "; ".join(f"{name}: {reason}" for name, reason in unavailable.items())
            raise ValueError(f"No Niagara renderer could be built. {reasons}".rstrip())
        omitted = list(dict.fromkeys([*source.get("omitted_emitters", ()), *unavailable]))
        system["ue_niagara_omitted_emitters"] = json.dumps(omitted, ensure_ascii=False)
        omitted_events = [note.split(": ", 1)[0] for note in source.get("omissions", ())
                          if note.endswith(": CPU particle event output omitted")]
        system["ue_niagara_omitted_events"] = json.dumps(omitted_events, ensure_ascii=False)
        omitted_collisions = [note.split(": ", 1)[0] for note in source.get("omissions", ())
                              if note.endswith(": CPU scene collision queries omitted")]
        system["ue_niagara_omitted_collisions"] = json.dumps(omitted_collisions, ensure_ascii=False)
        event_space_previews = [note.split(": ", 1)[0] for note in source.get("omissions", ())
                                if note.endswith(": Event space conversion is approximate for differently transformed emitters")]
        system["ue_niagara_event_space_previews"] = json.dumps(event_space_previews, ensure_ascii=False)
        sampled_defaults = [note.split(": ", 1)[0] for note in source.get("omissions", ())
                            if note.endswith(": Static mesh sampling uses the cooked default mesh and approximates source motion")]
        system["ue_niagara_default_mesh_samples"] = json.dumps(sampled_defaults, ensure_ascii=False)
        fog_previews = {report["emitter"]: limitation for report in source.get("emitters", ())
                        if (limitation := report.get("preview", {}).get("fog_probe"))}
        system["ue_niagara_manifest"] = json.dumps({
            **{key: source[key] for key in ("asset", "kind", "shader_map_hash", "shader_sha256",
                                          "spawn_vm_sha256", "update_vm_sha256", "component_overrides") if key in source},
            **({"component_overrides": user_overrides} if user_overrides else {}),
            "omitted_emitters": omitted,
            "inactive_emitters": source.get("inactive_emitters", []),
            "omitted_event_outputs": omitted_events,
            "omitted_collision_queries": omitted_collisions,
            "approximate_event_spaces": event_space_previews,
            "default_mesh_samples": sampled_defaults,
            **({"scene_collision_preview_collection": collision_collection.name}
               if collision_collection is not None else {}),
            "unsupported_emitters": {**source.get("unsupported_emitters", {}), **unavailable},
            **({"fog_previews": fog_previews} if fog_previews else {}),
        }, ensure_ascii=False)
        holders.extend(obj for obj in system.objects if "niagara_vector_field_lattice" in obj)
        pending = getattr(session, "_niagara_visibility_queue", None)
        if pending is None:
            _hide_holders(context.view_layer, holders)
        else:
            pending.extend(holders)
    except Exception:
        if new_camera is not None:
            bpy.data.objects.remove(new_camera, do_unlink=True)
        if collision_collection is not None:
            bpy.data.collections.remove(collision_collection)
        _clear_failed_import(system, prior_datablocks, light_templates)
        raise
    if template_cache is not None:
        template_cache[key] = templates
    return system
