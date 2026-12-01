"""Compile cooked UE 4.26-5.7 Niagara systems via Talisman's GenericSession."""

from __future__ import annotations

import base64
from contextlib import ExitStack
import hashlib
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

from ..compact_program import compact_emitter
from ..shader_archive import Archive, lz4 as decompress_lz4
from .buffer_mapping import layout as dataset_layout
from .compile_hogwarts_cpu import compile_cpu_emitter, referenced_cpu_system_outputs, _location_event_layout
from .compile_shader import compile_emitter, pack_system
from .cooked_properties import decode_properties
from .cooked_schedule import extract_script_constants
from .cue4parse_niagara import (
    decode_array_float_dump,
    decode_cpu_script_dump,
    decode_curve_dump,
    decode_emitter_dump,
    decode_parameter_collection_dump,
    decode_renderer_dump,
    decode_system_dump,
    decode_vf_interface_dump,
    local_export_index,
    resolve_schedules_from_dumps,
)
from .curve_resources import resolve_asset_curve
from .dxbc import disassemble, parse_ue_sm5_payload
from .dxbc_program import normalize_cs_5_0_to_5_1, parse_program
from .niagara_shader_map import locate_shader_resources
from .renderer_bind import (
    asset_ref,
    bind_gpu_uniforms,
    renderer_variants,
    resource_name,
    schedule_inputs,
)
from .security_breach_scene_depth import bind as bind_security_breach_scene_depth
from .uniform_bindings import buffer_names, referenced_system_outputs
from .vector_field_bindings import resolve_vector_fields


def _dump_package(session, path: str) -> dict:
    cache = getattr(session, "_niagara_dumps", None)
    key = path.casefold()
    if cache is not None and key in cache:
        return cache[key]
    response = session.request(
        {"action": "niagara_dump", "assetPath": path}, report_errors=False
    )
    dump = response.get("dump")
    if not isinstance(dump, dict) or not isinstance(dump.get("objects"), list):
        raise ValueError("The bundled bridge did not return a cooked Niagara dump")
    if cache is not None:
        cache[key] = dump
    return dump


def _capture_package(session, path: str) -> tuple[dict, dict[int, tuple[bytes, dict]]]:
    cache = getattr(session, "_niagara_captures", None)
    key = path.casefold()
    if cache is not None and key in cache:
        return cache[key]
    response = session.request(
        {"action": "niagara_capture", "assetPath": path}, report_errors=False
    )
    document = response.get("capture")
    if not isinstance(document, dict) or not isinstance(document.get("data"), dict):
        raise ValueError("The bundled bridge did not return a cooked Niagara capture")
    document.setdefault("exportCount", len(document["exports"]))
    common = {k: document[k] for k in ("path", "names", "imports")}
    captures: dict[int, tuple[bytes, dict]] = {}
    for row in document["exports"]:
        index = row["index"]
        if (encoded := document["data"].get(str(index))) is None:
            continue
        data = base64.b64decode(encoded, validate=True)
        if len(data) != row["serialSize"]:
            raise ValueError(f"Truncated cooked Niagara export {index}")
        captures[index] = (
            data,
            {
                **common,
                **row,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            },
        )
    result = (document, captures)
    if cache is not None:
        cache[key] = result
    return result


class _GenericShaderArchives:
    """Lazy, session-cached loader for mounted PCD3D SM5 shader archives."""

    def __init__(self, session, stack: ExitStack, work: Path):
        self.session = session
        self.stack = stack
        self.work = work
        self._loaded: list[Archive] | None = None

    def archives(self) -> list[Archive]:
        if self._loaded is not None:
            return self._loaded
        response = self.session.request(
            {"action": "niagara_shader_archives"}, report_errors=False
        )
        ranges = response.get("storedRanges") or {}
        sm5_paths = [
            path
            for path in (response.get("archives") or ())
            if path.casefold().endswith(".ushaderbytecode")
            and "pcd3d_sm5" in path.casefold()
            and "vulkan" not in path.casefold()
        ]
        loaded: list[Archive] = []
        for idx, path in enumerate(sm5_paths):
            try:
                span = ranges.get(path)
                if span:
                    archive = Archive(
                        span["path"], offset=span["offset"], length=span["size"]
                    )
                else:
                    extracted = self.work / f"generic-sm5-archive-{idx}.ushaderbytecode"
                    self.session.request(
                        {
                            "action": "niagara_shader_archive",
                            "assetPath": path,
                            "archiveOutput": str(extracted),
                        },
                        report_errors=False,
                    )
                    archive = Archive(extracted)
                loaded.append(self.stack.enter_context(archive))
            except (OSError, RuntimeError, ValueError):
                # UE5 IoStore v1 archives are skipped cleanly when not readable by v2 Archive.
                continue
        self._loaded = loaded
        return loaded


def _used_inputs(node) -> set[str]:
    found: set[str] = set()
    stack = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            if "input" in cur and isinstance(cur["input"], str):
                found.add(cur["input"])
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)
    return found


def _parse_sm5_compute_payload(payload: bytes):
    last_err = None
    for extra in (False, True):
        try:
            native, _ = parse_ue_sm5_payload(payload, extra_prefix_u32=extra)
            disasm = normalize_cs_5_0_to_5_1(disassemble(native, hex_literals=True))
            program = parse_program(disasm)
            if program.get("profile") == "cs_5_1":
                return native, program
        except Exception as err:
            last_err = err
    raise ValueError(f"Could not parse SM5 DXBC compute payload: {last_err}")


def _read_gpu_shader(raw_bytes: bytes, meta: dict, archives: list[Archive]):
    is_unversioned = False
    try:
        props = decode_properties(raw_bytes, meta)
        if props.get("usage") != "ENiagaraScriptUsage::ParticleGPUComputeScript":
            raise ValueError(f"{meta['name']} is not a decoded GPU particle script")
        prop_end = props["property_end"]
    except Exception:
        props = None
        prop_end = None
        is_unversioned = True

    try:
        resources = locate_shader_resources(raw_bytes, prop_end)
    except Exception as err:
        raise ValueError(f"Could not locate GPU shader resource table: {err}") from err

    errors = []
    for res in resources:
        if res.get("permutation_count", 1) != 1:
            errors.append("multiple shader permutations")
            continue
        payload = None
        if res.get("mode") == "shared":
            rhash = res["resource_hash"]
            for arc in archives:
                maps = arc.find(rhash)
                if len(maps) != 1:
                    continue
                shaders = arc.shaders(maps[0])
                if len(shaders) != 1 or arc.record(shaders[0])["stage"] != "compute":
                    continue
                payload = arc.data(shaders[0])
                break
            if payload is None:
                errors.append(f"shared hash {rhash[:12]} not found in SM5 archives")
                continue
        elif res.get("mode") == "inline":
            entries = res.get("inline_entries") or []
            comp_entries = [e for e in entries if e.get("frequency") == 5] or entries
            if len(comp_entries) != 1:
                errors.append(
                    f"expected 1 inline compute shader, found {len(comp_entries)}"
                )
                continue
            entry = comp_entries[0]
            chunk = raw_bytes[
                entry["code_offset"] : entry["code_offset"] + entry["code_size"]
            ]
            uncomp = entry["uncompressed_size"]
            if len(chunk) < uncomp:
                try:
                    payload = decompress_lz4(chunk, uncomp)
                except Exception as err:
                    errors.append(f"inline LZ4 decompression failed: {err}")
                    continue
            else:
                payload = chunk
        else:
            continue

        try:
            _, program = _parse_sm5_compute_payload(payload)
        except ValueError as err:
            errors.append(str(err))
            continue

        if not is_unversioned:
            lay = dataset_layout(props, meta)
            if lay["status"] != "inferred":
                raise ValueError("Unresolved GPU particle dataset layout")
        else:
            raise ValueError(
                "Unversioned GPU compute shader requires decoded dataset layout"
            )

        return (
            {
                "program": program,
                "layout": lay,
                "properties": props,
                "metadata": meta,
                "resource": res,
                "frozen": raw_bytes[
                    res["frozen_offset"] : res["frozen_offset"] + res["frozen_bytes"]
                ],
                "payload": payload,
                "source": {
                    "asset": meta["path"],
                    "script": meta["name"],
                    "export_index": meta["index"],
                    "gpu_export_sha256": props["source_sha256"],
                    "shader_map_hash": res["resource_hash"],
                    "shader_sha256": hashlib.sha256(payload).hexdigest(),
                    "shader_storage": res["mode"],
                },
            },
            res["resource_hash"],
        )

    detail = "; ".join(errors) if errors else "no matching SM5 platform resource"
    raise ValueError(f"GPU compute shader could not be resolved ({detail})")


def _resolve_npc_defaults(session, dumped: dict) -> dict:
    npc_namespaces: set[str] = set()
    for obj in dumped["objects"]:
        if obj.get("classPath") != "/Script/Niagara.NiagaraScript":
            continue
        ps = (obj.get("objectData", {}).get("Properties") or {}).get(
            "ScriptExecutionParamStore"
        ) or {}
        for entry in ps.get("SortedParameterOffsets") or []:
            ename = (entry.get("Name") or "").removeprefix("PREV_")
            if ename.startswith("NPC."):
                parts = ename.split(".")
                if len(parts) >= 3 and parts[1]:
                    npc_namespaces.add(parts[1])
    npc_defaults: dict = {}
    for ns in sorted(npc_namespaces):
        try:
            files = (
                session.find_files(contains=f"/{ns}.uasset", suffix=".uasset").get(
                    "files"
                )
                or []
            )
            matches = list(
                dict.fromkeys(
                    p for p in files if p.casefold().endswith(f"/{ns.casefold()}.uasset")
                )
            )
            if len(matches) == 1:
                npc_dump = _dump_package(session, matches[0])
                npc_defaults.update(decode_parameter_collection_dump(npc_dump))
        except Exception:
            continue
    return npc_defaults


def _resolve_vector_field_package(session, object_path: str) -> str:
    base, _, _ = object_path.rpartition(".")
    if not base:
        base = object_path
    path = base.replace("\\", "/").strip()
    if path.casefold().startswith("/niagara/"):
        tail = path[9:]
        tail_uasset = tail if tail.casefold().endswith(".uasset") else tail + ".uasset"
        files = (
            session.find_files(
                contains="Niagara/Content/" + tail_uasset, suffix=".uasset"
            ).get("files")
            or []
        )
        exact = [
            p
            for p in files
            if p.casefold().endswith("niagara/content/" + tail_uasset.casefold())
        ]
        if len(exact) == 1:
            return exact[0]
    if path.casefold().startswith("/engine/"):
        tail = path[8:]
        tail_uasset = tail if tail.casefold().endswith(".uasset") else tail + ".uasset"
        cand = (
            ("Engine/" + tail_uasset)
            if tail_uasset.casefold().startswith("plugins/")
            else ("Engine/Content/" + tail_uasset)
        )
        files = session.find_files(contains=tail_uasset, suffix=".uasset").get("files") or []
        for preferred in (cand, "Engine/Content/" + tail_uasset, "Engine/" + tail_uasset):
            for match in files:
                if match.casefold() == preferred.casefold():
                    return match
        if len(files) == 1:
            return files[0]
        return cand
    return path


def compile_generic_system(asset_path: str, session, *, user_overrides=None) -> dict:
    """Translate a mounted UE 4.26-5.7 NiagaraSystem into a Talisman program."""
    dumped = _dump_package(session, asset_path)
    mounted_path = dumped.get("path") or asset_path
    package_stem = mounted_path.rsplit("/", 1)[-1].removesuffix(".uasset")
    objects_by_idx = {o["index"]: o for o in dumped["objects"]}

    sys_entries = [
        o for o in dumped["objects"] if o["classPath"] == "/Script/Niagara.NiagaraSystem"
    ]
    if len(sys_entries) != 1:
        raise ValueError(
            f"Expected 1 NiagaraSystem export in {mounted_path}, found {len(sys_entries)}"
        )
    sys_entry = sys_entries[0]
    sys_info = decode_system_dump(sys_entry, package_stem)

    is_ue5 = sys_info["is_ue5"] or any(
        isinstance((o["objectData"].get("Properties") or {}).get("VersionData"), list)
        for o in dumped["objects"]
        if o["classPath"] == "/Script/Niagara.NiagaraEmitter"
    )
    owner_block_size = 640 if is_ue5 else 608

    npc_defaults = _resolve_npc_defaults(session, dumped)
    overrides = dict(user_overrides or {})
    defaults = {**npc_defaults, **sys_info["parameters"], **overrides}

    active_handles = [
        h
        for h in sys_info["emitters"]
        if h["enabled"] and h["instance_index"] is not None
    ]
    if not active_handles:
        raise ValueError("The system has no enabled emitters")

    aliases: dict[str, list[str]] = {}
    cpu_pending = []
    gpu_pending = []
    unavailable: dict[str, str] = {}
    omissions: list[str] = []
    emitter_seeds = []

    for h in active_handles:
        em_idx = h["instance_index"]
        em_entry = objects_by_idx.get(em_idx)
        if em_entry is None:
            unavailable[h["name"] or f"emitter_{em_idx}"] = (
                f"Missing dumped emitter export {em_idx}"
            )
            continue
        owner = em_entry["name"]
        try:
            emitter = decode_emitter_dump(
                em_entry, package_stem, version_guid=h.get("version_guid")
            )
            seed_aliases = list(dict.fromkeys([emitter["name"], h["name"], owner]))
            emitter_seeds.append((seed_aliases, emitter["random_seed"]))
            aliases[owner] = seed_aliases
            renderers = [
                decode_renderer_dump(objects_by_idx[r_idx])
                for r_idx in emitter["renderers"]
                if r_idx in objects_by_idx
            ]
            if emitter["sim_target"] == "ENiagaraSimTarget::CPUSim":
                if (
                    emitter["spawn_index"] is None
                    or emitter["update_index"] is None
                    or emitter["spawn_index"] not in objects_by_idx
                    or emitter["update_index"] not in objects_by_idx
                ):
                    raise ValueError("Missing CPU spawn or update script")
                sp_script = decode_cpu_script_dump(
                    objects_by_idx[emitter["spawn_index"]],
                    package_stem,
                    None,
                    interpolated_spawning=emitter["interpolated_spawning"],
                    phase="spawn",
                    owner_block_size=owner_block_size,
                    emitter_dataset_lanes=h.get("dataset_lanes") or None,
                )
                up_script = decode_cpu_script_dump(
                    objects_by_idx[emitter["update_index"]],
                    package_stem,
                    None,
                    interpolated_spawning=emitter["interpolated_spawning"],
                    phase="update",
                    owner_block_size=owner_block_size,
                    emitter_dataset_lanes=h.get("dataset_lanes") or None,
                )
                cpu_pending.append((owner, emitter, sp_script, up_script, renderers))
            else:
                if emitter["gpu_compute_index"] is None:
                    raise ValueError("Missing GPUComputeScript")
                gpu_pending.append(
                    (
                        owner,
                        emitter,
                        emitter["gpu_compute_index"],
                        renderers,
                        h.get("dataset_lanes") or None,
                    )
                )
        except (ValueError, KeyError, TypeError, OSError, RuntimeError, struct.error) as err:
            unavailable[owner] = str(err)

    if not cpu_pending and not gpu_pending:
        detail = " | ".join(f"{k}: {v}" for k, v in unavailable.items())
        raise ValueError(f"No cooked Niagara emitter could be translated. {detail}")

    if (
        sys_info["system_update_index"] is None
        or sys_info["system_update_index"] not in objects_by_idx
    ):
        raise ValueError("Missing SystemUpdateScript in NiagaraSystem")
    sys_update_entry = objects_by_idx[sys_info["system_update_index"]]
    sys_spawn_entry = (
        objects_by_idx[sys_info["system_spawn_index"]]
        if sys_info["system_spawn_index"] in objects_by_idx
        else None
    )

    emitter_seed = 0
    emitter_tick = 0
    engine_time_origin = 0.0

    runtime_defaults = {**defaults, "Engine.Preview.SystemRandomSeed": emitter_seed}
    for seed_aliases, rseed in emitter_seeds:
        for alias in seed_aliases:
            runtime_defaults[f"Engine.{alias}.InstanceSeed"] = emitter_seed
            runtime_defaults[f"Engine.{alias}.RandomSeed"] = rseed
            runtime_defaults[f"Engine.{alias}.SpawnCountScale"] = 1.0

    sys_out_types = {
        name: ("int32" if typ == "int32" else "float")
        for (_, typ, _), name in sys_info["layouts"]["SystemUpdateScript"][1].items()
    }
    shader_outputs: dict[str, list[str]] = {}
    for owner, _, sp_script, up_script, _ in cpu_pending:
        try:
            disc = referenced_cpu_system_outputs(
                sp_script, up_script, sys_out_types, runtime_defaults, aliases[owner]
            )
            if disc:
                shader_outputs[owner] = list(dict.fromkeys(disc))
        except Exception:
            continue

    raw_doc_cache: dict[str, tuple[dict, dict[int, tuple[bytes, dict]]]] = {}

    def capture_raw(idx: int, expected_cls: str | None = None):
        if mounted_path not in raw_doc_cache:
            raw_doc_cache[mounted_path] = _capture_package(session, mounted_path)
        _, captures = raw_doc_cache[mounted_path]
        if idx not in captures:
            raise ValueError(f"Raw export {idx} is unavailable in {mounted_path}")
        raw_bytes, meta = captures[idx]
        if expected_cls and meta.get("classPath") != "/Script/Niagara." + expected_cls:
            raise ValueError(f"Expected {expected_cls} at export {idx}")
        return raw_bytes, meta

    field_captures: dict[str, tuple[bytes, dict]] = {}

    def capture_field(object_path: str):
        if object_path not in field_captures:
            base, _, name = object_path.rpartition(".")
            if not base or not name:
                name = object_path.rsplit("/", 1)[-1]
            resolved = _resolve_vector_field_package(session, object_path)
            doc, captures = _capture_package(session, resolved)
            entries = [
                e
                for e in doc["exports"]
                if e["name"] == name
                and e["classPath"] == "/Script/Engine.VectorFieldStatic"
                and not e.get("outer")
            ]
            if len(entries) != 1:
                raise ValueError(f"Expected one static vector field for {object_path}")
            idx = entries[0]["index"]
            if idx not in captures:
                raise ValueError(f"VectorFieldStatic export {idx} could not be captured")
            field_captures[object_path] = captures[idx]
        return field_captures[object_path]

    def capture_cpu_dump(index: int, expected_class: str | None = None):
        if index not in objects_by_idx:
            raise ValueError(f"Export {index} not present in Niagara dump")
        entry = objects_by_idx[index]
        if (
            expected_class
            and entry.get("classPath") != "/Script/Niagara." + expected_class
        ):
            raise ValueError(
                f"Export {index} is {entry.get('classPath')}, expected {expected_class}"
            )
        return entry, entry

    def _get_shader_archives(local_stack: ExitStack):
        if hasattr(session, "_niagara_shader_archives"):
            if session._niagara_shader_archives is None:
                persistent_stack = ExitStack()
                persistent_dir = persistent_stack.enter_context(
                    TemporaryDirectory(prefix="talisman_niagara_generic_")
                )
                session._niagara_shader_archives_stack = persistent_stack
                session._niagara_shader_archives = _GenericShaderArchives(
                    session, persistent_stack, Path(persistent_dir)
                )
            return session._niagara_shader_archives.archives()
        temp_dir = local_stack.enter_context(
            TemporaryDirectory(prefix="talisman_niagara_generic_")
        )
        return _GenericShaderArchives(session, local_stack, Path(temp_dir)).archives()

    gpu_shaders: dict[str, dict] = {}
    live_gpu_pending = []
    with ExitStack() as local_stack:
        archives = _get_shader_archives(local_stack) if gpu_pending else []
        for item in gpu_pending:
            owner, emitter, gpu_idx, renderers, ds_lanes = item
            try:
                raw_bytes, meta = capture_raw(gpu_idx, "NiagaraScript")
                shader, _ = _read_gpu_shader(raw_bytes, meta, archives)
                gpu_shaders[owner] = shader
                disc = referenced_system_outputs(
                    shader, sys_out_types, runtime_defaults, {}, aliases[owner]
                )
                if disc:
                    shader_outputs[owner] = list(
                        dict.fromkeys([*shader_outputs.get(owner, []), *disc])
                    )
                live_gpu_pending.append(item)
            except (
                ValueError,
                KeyError,
                TypeError,
                OSError,
                RuntimeError,
                struct.error,
            ) as err:
                unavailable[owner] = str(err)

        if not cpu_pending and not live_gpu_pending:
            detail = " | ".join(f"{k}: {v}" for k, v in unavailable.items())
            raise ValueError(f"No cooked Niagara emitter could be translated. {detail}")

        active_aliases = {
            owner: aliases[owner]
            for owner in (
                *(item[0] for item in cpu_pending),
                *(item[0] for item in live_gpu_pending),
            )
        }
        schedules, system_report, merged_defaults = resolve_schedules_from_dumps(
            sys_info,
            sys_spawn_entry,
            sys_update_entry,
            objects_by_idx,
            package_stem,
            None,
            active_aliases,
            runtime_defaults,
            owner_block_size=owner_block_size,
            shader_outputs=shader_outputs,
            schedule_errors=unavailable,
            event_receivers={owner for owner, emitter, *_ in cpu_pending
                             if emitter.get('event_handlers') and all(
                                 h.get('ExecutionMode') in ('EScriptExecutionMode::SpawnedParticles', 'EScriptExecutionMode::EveryParticle')
                                 for h in emitter['event_handlers'])},
        )

        # An explicitly empty cooked spawn list, no event handlers, and no
        # matching system output groups describe a particle emitter that
        # cannot create particles. Record it separately from unsupported work.
        inactive_emitters = []
        handles_by_owner = {objects_by_idx[h['instance_index']]['name']: h for h in active_handles}
        pending_renderers = [(owner, emitter, renderers) for owner, emitter, _, _, renderers in cpu_pending]
        pending_renderers += [(owner, emitter, renderers) for owner, emitter, _, renderers, _ in live_gpu_pending]
        for owner, emitter, renderers in pending_renderers:
            handle = handles_by_owner[owner]
            candidates = {alias for alias in aliases[owner] if alias + '.ExecutionState' in system_report['outputs']}
            has_groups = any(group['name'].startswith(alias + '.') for group in system_report['schedules']
                             for alias in aliases[owner])
            if (owner not in schedules and owner in unavailable and handle.get('spawn_attributes_known')
                    and not handle['spawn_attributes'] and not emitter.get('has_event_handlers')
                    and len(candidates) == 1 and not has_groups
                    and all(r.get('settings', {}).get('SourceMode', '').split('::')[-1] == 'Particles'
                            for r in renderers)):
                unavailable.pop(owner)
                inactive_emitters.append(owner)

        moving = {
            owner
            for owner, sc in schedules.items()
            if sc["kind"] == "distance_spawn" or sc.get("owner_motion")
        }
        owner_motion = bool(moving)
        shared_owner = owner_motion

        resources: dict = {}
        bundled = {"materials": {}, "meshes": {}}

        gpu_results = []
        for owner, emitter, _gpu_idx, renderers, _ in live_gpu_pending:
            if owner not in schedules:
                continue
            try:
                shader = gpu_shaders[owner]
                schedule = schedules[owner]
                layout_lanes = {
                    lane.get("attribute_lane") for lane in shader["layout"]["lanes"]
                }
                has_id_lanes = {"ID.Index", "ID.AcquireTag"} <= layout_lanes
                preview_ids = bool(has_id_lanes)
                if preview_ids:
                    omissions.append(
                        f"{owner}: Persistent particle IDs use monotonic preview IDs without recycling"
                    )
                classes = shader["resource"].get("data_interface_classes") or []
                tables, fields, field_uniforms = {}, {}, {}

                def capture_di_raw(index, expected_class="NiagaraDataInterfaceCurve"):
                    return capture_raw(index, expected_class)

                if any(cls.endswith("Curve") for cls in classes):
                    tables = resolve_asset_curve(shader, capture_di_raw)
                if "Class /Script/Niagara.NiagaraDataInterfaceVectorField" in classes:
                    fields, field_uniforms = resolve_vector_fields(
                        shader, capture_di_raw, capture_field
                    )

                gpu_consts = extract_script_constants(
                    shader["properties"], shader["metadata"]
                )
                emitter_defaults = {**gpu_consts, **merged_defaults}
                resolved_renderers = [
                    variant
                    for r in renderers
                    for variant in renderer_variants(
                        r,
                        layout_lanes,
                        resources,
                        bundled,
                        shader_outputs=schedule.get("shader_output_bindings"),
                        defaults=emitter_defaults,
                        emitter_aliases=aliases[owner],
                    )
                ]
                if not resolved_renderers:
                    resolved_renderers = [({"kind": "none", "position": "Position"}, {}, [])]

                uniforms, global_slot = bind_gpu_uniforms(
                    shader,
                    emitter_defaults,
                    owner_motion=owner_motion and not emitter["local_space"],
                    instance_seed=emitter_seed,
                    random_seed=emitter["random_seed"],
                    shader_outputs=schedule.get("shader_output_bindings"),
                )
                shader_buffers, _ = buffer_names(shader["payload"])
                if "View" in shader_buffers:
                    view_slot = shader_buffers.index("View")
                    uniforms[f"cb{view_slot}[{view_slot}][128].x"] = {
                        "input": "shader_camera_fov"
                    }
                    uniforms[f"cb{view_slot}[{view_slot}][130].x"] = {
                        "input": "shader_view_width"
                    }
                    for reg in (67, 69):
                        for axis in "xyz":
                            uniforms[f"cb{view_slot}[{view_slot}][{reg}].{axis}"] = {
                                "input": "shader_camera_position_" + axis
                            }
                    for axis in "xyz":
                        uniforms[f"cb{view_slot}[{view_slot}][60].{axis}"] = {
                            "input": "shader_camera_forward_" + axis
                        }
                uniforms.update(field_uniforms)
                scene_preview = bind_security_breach_scene_depth(shader, shader_buffers, uniforms)

                compiled = compile_emitter(
                    shader["program"],
                    shader["layout"],
                    {
                        "name": owner,
                        "interpolated_spawning": emitter["interpolated_spawning"],
                        **schedule_inputs(schedule),
                        "preview_emitter_tick": emitter_tick,
                        "preview_particle_ids": preview_ids,
                        "preview_engine_time_origin": engine_time_origin,
                        "uniforms": uniforms,
                        "global_uniform_slot": global_slot,
                        **scene_preview,
                        "tables": tables,
                        "vector_field_samplers": {
                            slot: f["sampler"] for slot, f in fields.items()
                        },
                        "vector_fields": {
                            slot: {
                                "dimensions": f["field"]["dimensions"],
                                "tile": f["interface"]["tile"],
                                "values": base64.b64encode(f["rgba16f"]).decode(
                                    "ascii"
                                ),
                                "payload_sha256": f["field"]["payload_sha256"],
                            }
                            for slot, f in fields.items()
                        },
                        "renderers": [item[0] for item in resolved_renderers],
                    },
                )
                packed = compact_emitter(compiled)
                used = _used_inputs(packed)
                uses_owner = any(
                    name.startswith(
                        (
                            "owner_position_",
                            "previous_owner_position_",
                            "owner_velocity_",
                            "previous_owner_velocity_",
                        )
                    )
                    for name in used
                )
                if uses_owner:
                    packed["owner_motion"] = True
                shader_cam_fov = "shader_camera_fov" in used
                shader_cam_pos = any(
                    f"shader_camera_position_{a}" in used for a in "xyz"
                )
                shader_cam_fwd = any(
                    f"shader_camera_forward_{a}" in used for a in "xyz"
                )
                shader_cam_width = "shader_view_width" in used
                if (
                    shader_cam_fov
                    or shader_cam_pos
                    or shader_cam_fwd
                    or shader_cam_width
                ):
                    packed["shader_camera_view"] = {
                        "fov": shader_cam_fov,
                        "position": shader_cam_pos,
                        "forward": shader_cam_fwd,
                        **({"width": True} if shader_cam_width else {}),
                    }
                if (shared_owner and owner_motion or uses_owner) and emitter[
                    "local_space"
                ]:
                    packed["follow_owner"] = True
                source = {
                    **shader["source"],
                    "emitter": owner,
                    "aliases": aliases[owner],
                    "local_space": emitter["local_space"],
                    "game_version": getattr(session, "game_version", ""),
                    "renderers": [item[1] for item in resolved_renderers],
                }
                omissions.extend(
                    f"{owner}: {note}"
                    for item in resolved_renderers
                    for note in item[2]
                )
                gpu_results.append((packed, source))
            except (
                ValueError,
                KeyError,
                TypeError,
                OSError,
                RuntimeError,
                struct.error,
            ) as err:
                unavailable[owner] = str(err)

        cpu_results = []
        event_requests = {}
        for _, receiver, *_ in cpu_pending:
            for handler in receiver.get('event_handlers', []):
                source_id, event_name = handler.get('SourceEmitterID'), handler.get('SourceEventName')
                if source_id and event_name in ('LocationEvent', 'DeathEvent'):
                    event_requests.setdefault(source_id, set()).add(event_name)
        owner_ids = {objects_by_idx[h['instance_index']]['name']: h.get('id') for h in active_handles}
        # Producers need to be compiled before spawned-particle event receivers.
        for owner, emitter, sp_script, up_script, renderers in sorted(
            cpu_pending, key=lambda item: bool(item[1].get("has_event_handlers"))
        ):
            if owner not in schedules:
                continue
            try:
                schedule = schedules[owner]
                event_binding = None
                if emitter.get("has_event_handlers"):
                    handlers = emitter.get("event_handlers", [])
                    if not handlers:
                        raise ValueError("Expected a CPU event handler")
                    handler = handlers[0]
                    execution_mode = handler.get("ExecutionMode")
                    event_name = handler.get("SourceEventName")
                    if (execution_mode not in ("EScriptExecutionMode::SpawnedParticles", "EScriptExecutionMode::EveryParticle")
                            or event_name not in ("LocationEvent", "DeathEvent")):
                        raise ValueError("Unsupported CPU event-handler mode or event")
                    limit, spawn_number = handler.get("MaxEventsPerFrame", 0), handler.get("SpawnNumber", 1)
                    if (type(limit) is not int or limit < 0 or type(spawn_number) is not int
                            or not 0 <= spawn_number <= 100000):
                        raise ValueError("Invalid LocationEvent spawn settings")
                    if len(handlers) > 1 and limit != 0:
                        raise ValueError("Multiple event handlers with individual limits are not supported")
                    options = ('ExecutionMode', 'SourceEventName', 'MaxEventsPerFrame', 'SpawnNumber',
                               'bRandomSpawnNumber', 'MinSpawnNumber')
                    event_sources, event_script, event_lanes = [], None, None
                    space_mismatch = False
                    for item in handlers:
                        if any(item.get(key) != handler.get(key) for key in options):
                            raise ValueError("Different CPU event handlers cannot be combined")
                        source_id = item.get("SourceEmitterID")
                        sources = [h for h in active_handles if source_id and h.get("id") == source_id]
                        if len(sources) != 1:
                            raise ValueError("Cannot identify particle event source emitter")
                        source_entry = objects_by_idx[sources[0]["instance_index"]]
                        source_owner = source_entry["name"]
                        source_results = [em for em, _ in cpu_results if em['name'] == source_owner]
                        if (len(source_results) != 1 or not source_results[0].get("location_events")
                                or source_results[0]['location_events']['source_event'] != event_name):
                            raise ValueError("Particle event source emitter is unavailable")
                        source_info = decode_emitter_dump(source_entry, package_stem,
                                                          version_guid=sources[0].get("version_guid"))
                        space_mismatch |= source_info["local_space"] != emitter["local_space"]
                        item_lanes, _ = _location_event_layout(source_info.get("update_event_generators", []), event_name)
                        event_index = local_export_index(item.get("Script"), package_stem)
                        if event_index is None or event_index not in objects_by_idx:
                            raise ValueError("Missing CPU particle event handler script")
                        script = decode_cpu_script_dump(
                            objects_by_idx[event_index], package_stem, None, phase="event",
                            owner_block_size=owner_block_size, emitter_dataset_lanes=sp_script['lanes'],
                        )
                        if event_script is not None and (script['sha256'] != event_script['sha256'] or
                                script['param_entries'] != event_script['param_entries'] or
                                script['data_interfaces'] != event_script['data_interfaces'] or item_lanes != event_lanes):
                            raise ValueError("Different CPU event handler scripts cannot be combined")
                        event_script, event_lanes = script, item_lanes
                        event_sources.append(source_owner)
                    if len(set(event_sources)) != len(event_sources):
                        raise ValueError("Duplicate CPU event source emitter")
                    if space_mismatch and not any(
                        inst['op'].startswith('inputdata_') and
                        event_lanes.get((inst['dataset'], inst['op'].removeprefix('inputdata_').removeprefix('noadvance_'),
                                         inst['component'])) == 'Event.LocalSpace'
                        for inst in event_script['instructions']
                    ):
                        raise ValueError('Event handler does not convert its source simulation space')
                    if space_mismatch and emitter['local_space']:
                        raise ValueError('World-space events for a local-space receiver are not supported')
                    event_binding = {"sources": event_sources, "lanes": event_lanes, "script": event_script,
                                     "limit": limit, "spawn_number": spawn_number, "source_event": event_name,
                                     "mode": 'every_particle' if execution_mode.endswith('::EveryParticle') else 'spawned',
                                     "space_mismatch": space_mismatch}
                    if handler.get('bRandomSpawnNumber', False):
                        minimum = handler.get('MinSpawnNumber', 0)
                        if type(minimum) is not int or not 0 <= minimum <= spawn_number:
                            raise ValueError("Invalid random LocationEvent spawn range")
                        event_binding['min_spawn_number'] = minimum
                compiled, source, cpu_notes = compile_cpu_emitter(
                    owner,
                    emitter,
                    sp_script,
                    up_script,
                    renderers,
                    schedule,
                    merged_defaults,
                    capture_export=capture_cpu_dump,
                    capture_field=capture_field,
                    resources=resources,
                    bundled=bundled,
                    aliases=aliases[owner],
                    renderer_variants_fn=renderer_variants,
                    schedule_inputs_fn=schedule_inputs,
                    asset_ref_fn=asset_ref,
                    resource_name_fn=resource_name,
                    instance_seed=emitter_seed,
                    emitter_tick=emitter_tick,
                    engine_time_origin=engine_time_origin,
                    owner_motion=owner_motion or bool(event_binding and event_binding['space_mismatch']),
                    overrides=overrides,
                    decode_curve_fn=decode_curve_dump,
                    decode_vf_interface_fn=decode_vf_interface_dump,
                    decode_array_float_fn=decode_array_float_dump,
                    event_binding=event_binding,
                    event_output_name=(next(iter(requested)) if len(requested := event_requests.get(owner_ids.get(owner), set())) == 1 else None),
                )
                packed = compact_emitter(compiled)
                used = _used_inputs(packed)
                uses_owner = any(
                    name.startswith(
                        (
                            "owner_position_",
                            "previous_owner_position_",
                            "owner_velocity_",
                            "previous_owner_velocity_",
                        )
                    )
                    for name in used
                )
                if uses_owner or event_binding and event_binding['space_mismatch']:
                    packed["owner_motion"] = True
                if any(name.startswith("camera_position_") for name in used):
                    packed["camera_view"] = True
                    source["camera_view"] = "active Blender scene camera"
                shader_cam_fov = "shader_camera_fov" in used
                shader_cam_pos = any(
                    f"shader_camera_position_{a}" in used for a in "xyz"
                )
                shader_cam_fwd = any(
                    f"shader_camera_forward_{a}" in used for a in "xyz"
                )
                shader_cam_width = "shader_view_width" in used
                if (
                    shader_cam_fov
                    or shader_cam_pos
                    or shader_cam_fwd
                    or shader_cam_width
                ):
                    packed["shader_camera_view"] = {
                        "fov": shader_cam_fov,
                        "position": shader_cam_pos,
                        "forward": shader_cam_fwd,
                        **({"width": True} if shader_cam_width else {}),
                    }
                if (shared_owner and owner_motion or uses_owner) and emitter[
                    "local_space"
                ]:
                    packed["follow_owner"] = True
                source["asset"] = mounted_path
                source["game_version"] = getattr(session, "game_version", "")
                omissions.extend(f"{owner}: {note}" for note in cpu_notes)
                cpu_results.append((packed, source))
            except (
                ValueError,
                KeyError,
                TypeError,
                OSError,
                RuntimeError,
                struct.error,
            ) as err:
                unavailable[owner] = str(err)

    if not gpu_results and not cpu_results:
        detail = " | ".join(f"{k}: {v}" for k, v in unavailable.items())
        raise ValueError(f"No cooked Niagara emitter could be translated. {detail}")

    notes = list(dict.fromkeys(omissions))
    title = sys_info["name"] or package_stem
    sprite_resources = {
        name: {"material": asset} for asset, name in bundled["materials"].items()
    }
    mesh_resources = {
        name: {"asset": asset} for asset, name in bundled["meshes"].items()
    }

    if gpu_results:
        document = pack_system(title, gpu_results, notes)
        document["emitters"].extend(em for em, _ in cpu_results)
        source = document["source"]
        if cpu_results:
            source["particle_vm"] = [src for _, src in cpu_results]
    else:
        source = {**cpu_results[0][1], "omissions": notes}
        source["particle_vm"] = [src for _, src in cpu_results]
        document = {
            "schema": "talisman-niagara-program-1",
            "name": title,
            "emitters": [em for em, _ in cpu_results],
            "source": source,
        }

    source["asset"] = mounted_path
    source["sprite_resources"] = sprite_resources
    source["mesh_resources"] = mesh_resources
    source["omitted_emitters"] = list(unavailable)
    source["inactive_emitters"] = inactive_emitters
    source["unsupported_emitters"] = unavailable
    source["game_version"] = getattr(session, "game_version", "")
    source["package_format"] = dumped.get("format", "")
    if overrides:
        source["component_overrides"] = overrides
    return document
