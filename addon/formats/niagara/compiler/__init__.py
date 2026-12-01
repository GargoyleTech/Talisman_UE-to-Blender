"""Translate mounted Rebirth Niagara systems into editable particle programs."""

from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import math
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from .cached_data_interface import read_cached_di_record
from .compile_rebirth_direct_cpu import compile_direct_cpu, cpu_shader_outputs
from .discover_rebirth_gpu_curves import discover_named_curves
from .dxil_curves import find_curve_samples
from .dxil_ir import parse_text
from .dxil_particle_read import recover_indexed_vectors
from .dxil_reflection import parse_reflection
from .gpu_emitter import compile_gpu_emitter, gpu_emitter_requirements
from .rebirth_asset_discovery import discover, discover_components, plan_particle_exports, verify_system_function_library
from .rebirth_cooked_particle_reader import discover_particle_reader
from .rebirth_curve_particle_vm import decode_particle_vm
from .rebirth_dataset import discover_emitter_dataset
from .rebirth_exposed_parameters import exposed_defaults
from .rebirth_generic_dataset import system_datasets
from .rebirth_parent_gpu_script import parent_gpu_script
from .rebirth_renderer_geometry import mesh_preview_binding
from .rebirth_schedule import lift_captured_system, resolve_lifted_schedule
from .rebirth_shader import link_compute
from .rebirth_system_generic_envelope import disassemble_generic
from .shader_archive import Archive
from .vector_field import (
    decode_rebirth_vector_field, discover_rebirth_script_vector_field_key, rebirth_system_vector_field,
)
from .vertex_animation import bind_mesh_renderer_resources

_NIAGARA = "/Script/Niagara."
_MESH = _NIAGARA + "NiagaraMeshRendererProperties"
_SPRITE = _NIAGARA + "NiagaraSpriteRendererProperties"
_RIBBON = _NIAGARA + "NiagaraRibbonRendererProperties"
_READER = _NIAGARA + "NiagaraDataInterfaceParticleRead"


def _mounted_package(path):
    if path.startswith("/Game/"):
        package = path.removeprefix("/Game/").rsplit(".", 1)[0]
        return f"End/Content/{package}.uasset"
    return path


def _capture_package(session, path):
    mounted = _mounted_package(path)
    cache = getattr(session, "_niagara_captures", None)
    cache_key = mounted.casefold()
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    response = session.request({"action": "niagara_capture", "assetPath": mounted}, report_errors=False)
    document = response.get("capture")
    if not isinstance(document, dict) or not isinstance(document.get("data"), dict):
        raise ValueError("The bundled bridge did not return a cooked Niagara capture")
    document.setdefault("exportCount", len(document["exports"]))
    common = {key: document[key] for key in ("path", "names", "imports")}
    captures = {}
    for row in document["exports"]:
        index = row["index"]
        if (encoded := document["data"].get(str(index))) is None:
            continue
        data = b64decode(encoded, validate=True)
        if len(data) != row["serialSize"]:
            raise ValueError(f"Truncated cooked Niagara export {index}")
        captures[index] = data, {**common, **row, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    result = (document, captures)
    if cache is not None:
        cache[cache_key] = result
    return result


class ShaderArchives:
    def __init__(self, session, stack, work):
        self.session = session
        self.stack = stack
        self.work = work
        self.archives = {}
        self.sources = None

    def _sources(self):
        if self.sources is None:
            response = self.session.request({"action": "niagara_shader_archives"}, report_errors=False)
            ranges = response.get("storedRanges", {})
            self.sources = []
            for path in response.get("archives", ()):
                name = path.casefold()
                if "pcd3d" in name and "sm6" in name and name.endswith(".ushaderbytecode"):
                    self.sources.append((path, ranges.get(path)))
        return self.sources

    def link(self, script):
        errors = []
        for index, (path, span) in enumerate(self._sources()):
            if path not in self.archives:
                try:
                    if span:
                        archive = Archive(span["path"], offset=span["offset"], length=span["size"])
                    else:
                        extracted = self.work / f"archive-{index}.ushaderbytecode"
                        self.session.request({
                            "action": "niagara_shader_archive", "assetPath": path, "archiveOutput": str(extracted),
                        }, report_errors=False)
                        archive = Archive(extracted)
                    self.archives[path] = self.stack.enter_context(archive)
                except (OSError, RuntimeError, ValueError) as exc:
                    errors.append(f"{path}: {exc}")
                    self.archives[path] = None
            archive = self.archives[path]
            if archive is None:
                continue
            try:
                return link_compute(*script, archive)
            except ValueError as exc:
                errors.append(f"{path}: {exc}")
        detail = " | ".join(errors) or "No mounted PCD3D SM6 shader archive"
        raise ValueError(detail)


def _parent_capture(session, reference):
    owner, name = reference.rsplit(":", 1)
    document, captures = _capture_package(session, owner)
    matched = [row["index"] for row in document["exports"] if row["name"] == name and row["outer"] == owner
               and row["classPath"] == _NIAGARA + "NiagaraScript"]
    if len(matched) != 1:
        raise ValueError(f"Cannot resolve resident GPU script {reference}")
    return captures[matched[0]]


def _particle_reader(script, native, readers, system, assembly):
    evidence = discover_particle_reader(*script, native, readers, *system)
    source = evidence["source"]
    variables = discover_emitter_dataset(*system, source)["variables"]
    if any(sum(item["name"] == name and len(item["components"]) == 3 and
               all(c["scalar"] == "float" for c in item["components"]) for item in variables) != 1
           for name in ("Position", "Velocity")):
        raise ValueError("Particle reader source attributes do not match its shader")
    reflection = parse_reflection(assembly)
    function = parse_text(assembly, reflection["entry"])
    choices = []
    for item in reflection["resources"]:
        resource = item["name"]
        if not resource.startswith("InputFloatBuffer_"):
            continue
        suffix = resource.removeprefix("InputFloatBuffer_")
        attributes = {1: "Position", 2: "Velocity"}
        try:
            recover_indexed_vectors(function, reflection, attributes, resource, suffix)
        except ValueError:
            continue
        choices.append({"source": source, "attributes": attributes, "resource": resource, "suffix": suffix})
    if len(choices) != 1:
        raise ValueError("Cannot determine an unambiguous particle reader shader binding")
    return choices[0]


_CURVE_TYPES = {"557f8780": 1, "65389bcb": 2, "d132c1a7": 3, "99ab34a6": 4}
_CURVE_SYMBOL_ESCAPES = str.maketrans({".": "_", " ": "", "-": "ASC45"})


def _cached_curves(capture, binding_field):
    data, metadata = capture
    offset = data.find(b"\x80\x0d")
    while offset >= 0:
        try:
            row = read_cached_di_record(data, metadata["names"], offset)
        except ValueError:
            pass
        else:
            if (row[binding_field] and row["reference"] == 0 and row["user_pointer_index"] == -1
                    and row["type_fingerprint"] in _CURVE_TYPES):
                yield row
        offset = data.find(b"\x80\x0d", offset + 2)


def _system_curves(script, assembly, system_spawn):
    reflection = parse_reflection(assembly)
    function = parse_text(assembly, reflection["entry"])
    samples = find_curve_samples(function, reflection)
    required = {row["curve"]: row["channels"] for row in samples.values() if row["curve"].startswith("System_")}
    return _bound_system_curves(script, required, system_spawn, reflected=True)


def _bound_system_curves(script, required, system_spawn, *, reflected=False):
    if not required:
        return {}
    reads = list(_cached_curves(script, "registered_read"))
    writes = list(_cached_curves(system_spawn, "registered_write"))
    names, aliases = {}, {}
    for symbol, channels in required.items():
        pairs = [(read, write) for read in reads for write in writes
                 if (read["registered_read"].translate(_CURVE_SYMBOL_ESCAPES) if reflected
                     else read["registered_read"]) == symbol
                 and read["registered_read"] == write["registered_write"]
                 and read["type_fingerprint"] == write["type_fingerprint"]
                 and _CURVE_TYPES[read["type_fingerprint"]] == channels]
        if len(pairs) != 1:
            raise ValueError(f"Cannot identify the cooked system curve binding for {symbol}")
        read, write = pairs[0]
        names[write["name"]] = channels, symbol
        aliases[write["name"]] = read["registered_read"]
    return discover_named_curves(*system_spawn, names, system_aliases=aliases)

def _schedule(name, layout, graphs, update, defaults, shader_outputs):
    group_prefix = f"{name}.FX_R_NM_SpawnPerUnit."
    moving_owner = any(key.startswith(group_prefix) and key.endswith(".SpawnGroup") for key in graphs[1]["output_types"])
    seed_lanes = {lane["name"] for stage in ("spawn", "update")
                  for lane in layout.get(f"{stage}_instance_parameter_lanes", ())
                  if lane["scalar"] == "int" and lane["name"].startswith("Engine.")
                  and lane["name"].endswith(".InstanceSeed")}
    values = {**defaults, **dict.fromkeys(seed_lanes, 0),
              f"Engine.{name}.SpawnCountScale": 1.0, "Engine.Preview.SystemRandomSeed": 0}
    if not moving_owner:
        for axis in "XYZ":
            values.update({
                f"Engine.Owner.Velocity.{axis}": 0.0,
                f"Engine.Owner.Position.{axis}": 0.0,
                f"Engine.Owner.Rotation.{axis}": 0.0,
                f"Engine.Owner.Scale.{axis}": 1.0,
            })
            for basis in "XYZ":
                values[f"Engine.Owner.System{basis}Axis.{axis}"] = float(basis == axis)
        values["Engine.Owner.Rotation.W"] = 1.0
        matrices = ("SystemLocalToWorld", "SystemWorldToLocal", "SystemLocalToWorldNoScale",
                    "SystemWorldToLocalNoScale", "SystemLocalToWorldTransposed", "SystemWorldToLocalTransposed")
        for matrix in matrices:
            for row in range(4):
                for column in range(4):
                    values[f"Engine.Owner.{matrix}.M{row}{column}"] = float(row == column)
    user_inputs = {key: {"input": "user_param:" + key}
                   for key in defaults if isinstance(key, str) and key.casefold().startswith("user.")}
    schedule = resolve_lifted_schedule(
        *graphs, update, name, {"values": values, "inputs": user_inputs},
        groups=layout.get("spawn_attribute_order", {}).get(name),
        shader_outputs=shader_outputs,
    )
    if schedule["status"] != "resolved" or schedule["kind"] != "stateful_spawn":
        raise ValueError(schedule.get("reason", "Unsupported cooked particle schedule"))
    return schedule, moving_owner


def _select_emitters(inventory, components):
    emitters = {item["export"]["index"]: item for item in inventory["emitters"]}
    layouts = {(row["binding_name"].casefold(), row["particle_dataset"]["dataset_id"]): row["binding_name"]
               for row in components["binding_candidates"] if "particle_dataset" in row}
    bindings, unsupported = {}, {}
    for handle in components["handles"]:
        name = handle["name"]
        if not handle["enabled"]:
            continue
        binding = layouts.get((name.casefold(), handle["id"]))
        if binding is None:
            unsupported[name] = "No cooked particle dataset with a matching emitter handle"
            continue
        entry = emitters[handle["export_index"]]
        roles = {row["role"] for row in entry["scripts"]}
        renderers = {row["classPath"] for row in entry["renderers"]}
        if "gpu_compute" in roles:
            if renderers in (set(), {_SPRITE}, {_MESH}):
                bindings[name] = binding
                continue
        elif {"particle_spawn", "particle_update"} <= roles and renderers and renderers <= {_SPRITE, _MESH, _RIBBON}:
            bindings[name] = binding
            continue
        unsupported[name] = "Unsupported cooked particle scripts or renderer types"
    return bindings, unsupported


def compile_system(asset_path, session, *, dxc_path, user_overrides=None):
    """Compile readable emitters and describe renderer assets for Talisman's importers."""
    document, captures = _capture_package(session, asset_path)
    inventory = discover(document)
    system = captures[inventory["system"]["index"]]
    components = discover_components(inventory, *system)
    bindings_by_handle, unavailable = _select_emitters(inventory, components)
    plan = plan_particle_exports(inventory, components, bindings_by_handle, binding_names=bindings_by_handle)
    candidates = plan["emitters"]
    handles_by_name = {name.casefold(): name for name in bindings_by_handle}
    if not any(entry["renderers"] for entry in candidates.values()):
        detail = " | ".join(f"{name}: {reason}" for name, reason in unavailable.items())
        raise ValueError(f"No enabled emitters with supported cooked renderers. {detail}")
    layout = system_datasets(*system)
    if session.oodle_dll:
        oodle = Path(session.oodle_dll)
    else:
        oodle = next((Path(session.game_root) / "End/Binaries/Win64").glob("oo2core_*_win64.dll"), None)
    scripts = []
    for role in ("system_spawn", "system_update"):
        row = plan[role]
        vm = disassemble_generic(*captures[row["index"]], oodle)
        verify_system_function_library(vm, row)
        scripts.append(vm)
    spawn, update = scripts
    graphs = lift_captured_system(layout, spawn, update)
    try:
        defaults = exposed_defaults(system[0], system[1]["names"], layout, components["handles"])
    except ValueError:
        defaults = {}
    canonical_names = {key.casefold(): key for key in defaults}
    overrides = {canonical_names.get(key.casefold(), key): value
                 for key, value in (user_overrides or {}).items()}
    defaults.update(overrides)

    title = Path(document["path"]).stem
    compiled, sprite_resources, mesh_resources = {}, {}, {}
    fields, kernels, vertex_buffers, exports = {}, {}, {}, {}
    baked_user_params = set()
    mesh_bounds_cache = getattr(session, "_niagara_mesh_bounds", None)
    if mesh_bounds_cache is None:
        mesh_bounds_cache = {}

    def mesh_bounds_max(mesh_asset, mesh_object):
        key = mesh_asset.casefold()
        if key in mesh_bounds_cache:
            return mesh_bounds_cache[key]
        bounds_max = None
        if mesh_object:
            try:
                reply = session.request({
                    "action": "generic_actor_template",
                    "assetPath": mesh_asset,
                    "objectPath": mesh_object,
                }, report_errors=False)
            except Exception:
                reply = None
            props = (((reply or {}).get("template") or {}).get("actor") or {}).get("Properties") or {}
            extended = props.get("ExtendedBounds")
            if isinstance(extended, dict):
                origin = extended.get("Origin") or {}
                extent = extended.get("BoxExtent") or {}
                if isinstance(origin, dict) and isinstance(extent, dict) and extent:
                    candidate = tuple(
                        float(origin.get(axis, 0.0)) + float(extent.get(axis, 0.0))
                        for axis in "XYZ"
                    )
                    if all(math.isfinite(value) for value in candidate):
                        bounds_max = candidate
        if bounds_max is None and hasattr(session, "static_mesh"):
            decoded = session.static_mesh(mesh_asset)
            positions = decoded.get("positions")
            if positions is not None and len(positions):
                if hasattr(positions, "max"):
                    candidate = tuple(float(value) for value in positions.max(axis=0))
                else:
                    candidate = tuple(max(float(point[axis]) for point in positions) for axis in range(3))
                if len(candidate) == 3 and all(math.isfinite(value) for value in candidate):
                    bounds_max = candidate
        if bounds_max is None:
            raise ValueError(f"Could not determine mesh bounds for {mesh_asset}")
        mesh_bounds_cache[key] = bounds_max
        return bounds_max

    def capture_exports(path):
        if path not in exports:
            _, exports[path] = _capture_package(session, path)
        return exports[path]

    def vector_field_for(key):
        if key not in fields:
            reference = rebirth_system_vector_field(*system, key=key)
            field_exports = capture_exports(reference["package"])
            object_name = reference["object_path"].rsplit(".", 1)[-1]
            matches = [value for value in field_exports.values()
                       if value[1]["classPath"] == "/Script/Engine.VectorFieldStatic"
                       and value[1]["name"] == object_name]
            if len(matches) != 1:
                raise ValueError(f"Cannot identify the cooked vector field {object_name}")
            fields[key] = decode_rebirth_vector_field(*matches[0])
        return fields[key]

    def translate(name, dependencies=()):
        if name in compiled:
            return
        if name in dependencies:
            raise ValueError(f"Cyclic Niagara particle-reader dependency on {name}")
        if name in unavailable:
            raise ValueError(unavailable[name])
        if name not in candidates:
            raise ValueError(f"Particle-reader producer {name} has no supported emitter")
        entry = candidates[name]
        binding_name = bindings_by_handle[name]
        material = f"{title} {name} Material"
        renderer_captures = [captures[row["index"]] for row in entry["renderers"]]
        if "gpu_compute" not in entry["scripts"]:
            particle_scripts = [captures[entry["scripts"][role]["index"]]
                                for role in ("particle_spawn", "particle_update")]
            vms = [decode_particle_vm(*script, oodle) for script in particle_scripts]
            phase_curves, vector_fields, vector_keys = [], {}, {}
            for script, vm in zip(particle_scripts, vms, strict=True):
                required_curves = {}
                for instruction in vm["instructions"]:
                    if instruction["op"] != "external_func_call":
                        continue
                    owner = instruction.get("owner") or ""
                    function = instruction["functionName"]
                    if owner.startswith("System.") and function in {
                        "SampleCurve", "SampleVector2DCurve", "SampleVectorCurve", "SampleColorCurve",
                    }:
                        required_curves[owner] = len(instruction["outputs"])
                    if function == "SampleField" and owner.startswith("Emitter."):
                        parameter = binding_name + owner.removeprefix("Emitter")
                        key = discover_rebirth_script_vector_field_key(*script, parameter)
                        if vector_keys.setdefault(owner, key) != key:
                            raise ValueError(f"CPU vector field differs between particle scripts for {owner}")
                        vector_fields[owner] = vector_field_for(key)
                phase_curves.append(_bound_system_curves(
                    script, required_curves, captures[plan["system_spawn"]["index"]],
                ))
            outputs = cpu_shader_outputs(binding_name, vms, graphs[1]["output_types"])
            schedule, moving_owner = _schedule(binding_name, layout, graphs, update, defaults, outputs)
            emitter, report, sprites, meshes = compile_direct_cpu(
                binding_name, vms, entry, schedule, renderer_captures, label=title, seed=0,
                material=material, moving_owner=moving_owner, user_defaults=defaults,
                user_overrides=overrides, phase_curves=phase_curves, vector_fields=vector_fields,
                mesh_bounds_max=mesh_bounds_max,
            )
        else:
            gpu_idx = entry["scripts"]["gpu_compute"]["index"]
            script = captures[gpu_idx]
            parent = None
            cached_link = linked_gpu_scripts.get(gpu_idx)
            if cached_link is not None:
                native, info = cached_link
            else:
                try:
                    native, info = archives.link(script)
                except ValueError as link_error:
                    try:
                        reference = parent_gpu_script(*script)["path"]
                    except ValueError:
                        raise link_error from None
                    if reference not in kernels:
                        parent = _parent_capture(session, reference)
                        kernels[reference] = parent, *archives.link(parent)
                    parent, native, info = kernels[reference]
            shader_key = info.get("shader_sha256") or hashlib.sha256(native).hexdigest()
            assembly = disasm_cache.get(shader_key)
            if assembly is None:
                shader = work / "shader.dxil"
                shader.write_bytes(native)
                result = subprocess.run([str(dxc_path), "-dumpbin", str(shader)], check=False,
                                        capture_output=True, encoding="utf-8", errors="replace",
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode:
                    raise ValueError(result.stderr.strip() or "DXC could not disassemble the Niagara compute shader")
                assembly = result.stdout
                disasm_cache[shader_key] = assembly
            readers = [captures[row["index"]] for row in entry["data_interfaces"] if row["classPath"] == _READER]
            reader = None
            if readers:
                if parent is not None:
                    raise ValueError("Inherited Niagara particle readers require a verified binding")
                reader = _particle_reader(script, native, readers, system, assembly)
                source_name = handles_by_name.get(reader["source"].casefold(), reader["source"])
                translate(source_name, (*dependencies, name))
                reader["source"] = compiled[source_name][0]["name"]
            field_key, outputs, uniforms = gpu_emitter_requirements(binding_name, assembly, script, graphs[1]["output_types"], reader)
            vector_field = vector_field_for(field_key) if field_key else None
            schedule, moving_owner = _schedule(binding_name, layout, graphs, update, defaults, outputs)
            bindings, meshes = [], {}
            sprite = None
            for index, capture in enumerate(renderer_captures):
                if capture[1]["classPath"] == _SPRITE:
                    if sprite is not None:
                        raise ValueError("Multiple GPU sprite renderers are unsupported")
                    sprite = capture
                else:
                    available_lanes = {row["attribute_lane"].casefold() for row in entry["layout"]["lanes"]}
                    binding, _, resources = mesh_preview_binding(
                        capture, f"{title} {name} Mesh {index + 1}", available_lanes=available_lanes,
                        mesh_bounds_max=mesh_bounds_max,
                    )
                    bindings.append(binding)
                    meshes.update(resources)
            emitter, report, cooked = compile_gpu_emitter(
                binding_name, assembly, info, entry, script, sprite, schedule, label=title, seed=0,
                material=material, vector_field=vector_field, moving_owner=moving_owner,
                reader=reader, preview_uniforms=uniforms, additional_bindings=bindings,
                parent=parent, oodle=oodle, user_defaults=defaults,
                user_overrides=overrides,
                system_curves=_system_curves(script, assembly, captures[plan["system_spawn"]["index"]]),
            )
            sprites = [(cooked, material)] if cooked else []
        for cooked, material_name in sprites:
            if material_name and cooked.get("material"):
                sprite_resources[material_name] = {key: cooked[key] for key in ("material", "textures") if key in cooked}
        if meshes:
            warnings = bind_mesh_renderer_resources(
                emitter, renderer_captures, capture_exports, meshes, vertex_buffers,
            )
            if warnings:
                report["renderer_warnings"] = warnings
        mesh_resources.update(meshes)
        from ..runtime.user_parameters import referenced_inputs
        used_user_params = referenced_inputs(emitter)
        if used_user_params:
            declared = dict(emitter.get("user_parameters") or {})
            for param in sorted(used_user_params):
                if param not in declared and param in defaults:
                    default_val = defaults[param]
                    declared[param] = {
                        "type": "INT" if type(default_val) is int else "FLOAT",
                        "default": int(default_val) if type(default_val) is int else float(default_val),
                    }
            if declared:
                emitter["user_parameters"] = declared
        baked_for_emitter = set(schedule.get("baked_user_params", ()))
        baked_for_emitter.update(emitter.pop("_baked_user_params", ()))
        if baked_for_emitter:
            baked_user_params.update(baked_for_emitter)
        emitter["name"] = f"{title} {name}"
        compiled[name] = emitter, report

    disasm_cache = getattr(session, "_niagara_disassembly", None)
    if disasm_cache is None:
        disasm_cache = {}
    linked_gpu_scripts = {}

    def _pre_disassemble_gpu_shaders():
        pending = {}
        for entry in candidates.values():
            if "gpu_compute" not in entry["scripts"]:
                continue
            gpu_idx = entry["scripts"]["gpu_compute"]["index"]
            if gpu_idx in linked_gpu_scripts:
                continue
            script = captures[gpu_idx]
            try:
                native, info = archives.link(script)
            except Exception:
                continue
            linked_gpu_scripts[gpu_idx] = (native, info)
            shader_key = info.get("shader_sha256") or hashlib.sha256(native).hexdigest()
            if shader_key not in disasm_cache and shader_key not in pending:
                pending[shader_key] = native
        if len(pending) < 2:
            return

        def _run_dxc(item):
            s_key, s_bytes = item
            shader_file = work / f"shader_{s_key[:16]}.dxil"
            shader_file.write_bytes(s_bytes)
            try:
                res = subprocess.run(
                    [str(dxc_path), "-dumpbin", str(shader_file)], check=False,
                    capture_output=True, encoding="utf-8", errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            finally:
                try:
                    shader_file.unlink()
                except OSError:
                    pass
            return s_key, res.returncode, res.stdout

        max_workers = min(8, os.cpu_count() or 4, len(pending))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for s_key, rc, stdout in pool.map(_run_dxc, pending.items()):
                if rc == 0:
                    disasm_cache[s_key] = stdout

    if hasattr(session, "_niagara_shader_archives"):
        if session._niagara_shader_archives is None:
            persistent_stack = ExitStack()
            persistent_dir = persistent_stack.enter_context(TemporaryDirectory(prefix="talisman_niagara_"))
            session._niagara_shader_archives_stack = persistent_stack
            session._niagara_shader_archives = ShaderArchives(session, persistent_stack, Path(persistent_dir))
        archives = session._niagara_shader_archives
        work = archives.work
        _pre_disassemble_gpu_shaders()
        for name, entry in candidates.items():
            if not entry["renderers"]:
                continue
            try:
                translate(name)
            except (ValueError, OSError, RuntimeError, KeyError, TypeError, struct.error) as exc:
                unavailable[name] = str(exc)
    else:
        with TemporaryDirectory(prefix="talisman_niagara_") as directory, ExitStack() as stack:
            work = Path(directory)
            archives = ShaderArchives(session, stack, work)
            _pre_disassemble_gpu_shaders()
            for name, entry in candidates.items():
                if not entry["renderers"]:
                    continue
                try:
                    translate(name)
                except (ValueError, OSError, RuntimeError, KeyError, TypeError, struct.error) as exc:
                    unavailable[name] = str(exc)

    if not any(candidates[name]["renderers"] for name in compiled):
        detail = " | ".join(f"{name}: {reason}" for name, reason in unavailable.items())
        raise ValueError(f"No cooked Niagara emitter could be translated. {detail}")
    reports = [report for _, report in compiled.values()]
    shader = next((report for report in reports if report.get("shader_sha256")), None)
    if shader:
        provenance = {"kind": "cooked_dxil", "shader_map_hash": shader["shader_map_hash"],
                      "shader_sha256": shader["shader_sha256"]}
    else:
        provenance = {"kind": "cooked_vm", "spawn_vm_sha256": spawn["bytecode_sha256"],
                      "update_vm_sha256": update["bytecode_sha256"]}
    source = {**provenance, "asset": document["path"], "sprite_resources": sprite_resources,
              "mesh_resources": mesh_resources, "emitters": reports, "omitted_emitters": list(unavailable),
              "unsupported_emitters": unavailable}
    if overrides:
        source["component_overrides"] = overrides
    if baked_user_params:
        source["baked_user_params"] = sorted(baked_user_params)
    return {"schema": "talisman-niagara-program-1", "name": title,
            "emitters": [emitter for emitter, _ in compiled.values()], "source": source,
            "vab_buffers": vertex_buffers}
