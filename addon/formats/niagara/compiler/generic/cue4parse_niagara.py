"""Universal CUE4Parse JSON decoder for cooked UE 4.20-5.7 Niagara systems.

Normalizes CUE4Parse `dump-all` / `dump-batch` JSON outputs from both Pak and
IoStore packages, both tagged and unversioned (.usmap) assets, and both UE4
flat emitters and UE5 VersionData emitters into the uniform dictionaries
consumed by Talisman Niagara Lab's schedule, CPU VM, and GPU compilers.
"""
import base64
import hashlib
import math
import re
import struct

from .cooked_schedule import _always_active_window
from .system_schedule import (
    lift,
    resolve_continuous_rate,
    resolve_distance_spawn,
    resolve_initial_burst,
    resolve_rate_window,
    resolve_stateful_spawn,
)
from ..system_vm import decode_bytecode, opcode_profile

_TYPE_SPECS = {
    "/Script/Niagara.NiagaraFloat": ("float", "f", 1, ("",)),
    "/Script/Niagara.NiagaraInt32": ("int", "i", 1, ("",)),
    "/Script/Niagara.NiagaraBool": ("int", "i", 1, ("",)),
    "/Script/Niagara.ENiagaraExecutionState": ("int", "i", 1, ("",)),
    "/Script/Niagara.ENiagaraExecutionStateSource": ("int", "i", 1, ("",)),
    "/Script/Niagara.NiagaraID": ("int", "i", 2, ("Index", "AcquireTag")),
    "/Script/Niagara.NiagaraRandInfo": ("int", "i", 3, ("Seed1", "Seed2", "Seed3")),
    "/Script/CoreUObject.Vector2D": ("float", "f", 2, ("x", "y")),
    "/Script/CoreUObject.Vector2f": ("float", "f", 2, ("x", "y")),
    "/Script/CoreUObject.Vector": ("float", "f", 3, ("x", "y", "z")),
    "/Script/CoreUObject.Vector3f": ("float", "f", 3, ("x", "y", "z")),
    "/Script/Niagara.NiagaraPosition": ("float", "f", 3, ("x", "y", "z")),
    "/Script/CoreUObject.Vector4": ("float", "f", 4, ("x", "y", "z", "w")),
    "/Script/CoreUObject.Vector4f": ("float", "f", 4, ("x", "y", "z", "w")),
    "/Script/CoreUObject.Quat": ("float", "f", 4, ("x", "y", "z", "w")),
    "/Script/CoreUObject.Quat4f": ("float", "f", 4, ("x", "y", "z", "w")),
    "/Script/CoreUObject.LinearColor": ("float", "f", 4, ("r", "g", "b", "a")),
    "/Script/Niagara.NiagaraMatrix": ("float", "f", 16, tuple(
        f"Row{r}.{a}" for r in range(4) for a in "xyzw")),
    "/Script/CoreUObject.Matrix44f": ("float", "f", 16, tuple(
        f"Row{r}.{a}" for r in range(4) for a in "xyzw")),
}

_DATASET_FIELDS = {
    "/Script/Niagara.NiagaraSpawnInfo": {
        "int32": {0: "Count", 12: "SpawnGroup"},
        "float": {4: "InterpStartDt", 8: "IntervalDt"},
    },
    "/Script/Niagara.NiagaraMatrix": {
        "float": {16 * r + 4 * c: f"Row{r}.{a}" for r in range(4) for c, a in enumerate("xyzw")},
    },
    "/Script/CoreUObject.Matrix44f": {
        "float": {16 * r + 4 * c: f"Row{r}.{a}" for r in range(4) for c, a in enumerate("xyzw")},
    },
    "/Script/CoreUObject.Vector": {"float": {0: "x", 4: "y", 8: "z"}},
    "/Script/CoreUObject.Vector3f": {"float": {0: "x", 4: "y", 8: "z"}},
    "/Script/Niagara.NiagaraPosition": {"float": {0: "x", 4: "y", 8: "z"}},
    "/Script/CoreUObject.Vector2D": {"float": {0: "x", 4: "y"}},
    "/Script/CoreUObject.Vector2f": {"float": {0: "x", 4: "y"}},
    "/Script/CoreUObject.Vector4": {"float": {0: "x", 4: "y", 8: "z", 12: "w"}},
    "/Script/CoreUObject.Vector4f": {"float": {0: "x", 4: "y", 8: "z", 12: "w"}},
    "/Script/CoreUObject.Quat": {"float": {0: "x", 4: "y", 8: "z", 12: "w"}},
    "/Script/CoreUObject.Quat4f": {"float": {0: "x", 4: "y", 8: "z", 12: "w"}},
    "/Script/CoreUObject.LinearColor": {"float": {0: "r", 4: "g", 8: "b", 12: "a"}},
    "/Script/Niagara.NiagaraID": {"int32": {0: "Index", 4: "AcquireTag"}},
    "/Script/Niagara.NiagaraRandInfo": {"int32": {0: "Seed1", 4: "Seed2", 8: "Seed3"}},
    "/Script/Niagara.MeshTriCoordinate": {
        "int32": {0: "Tri"}, "float": {4: "BaryCoord.x", 8: "BaryCoord.y", 12: "BaryCoord.z"},
    },
}

_DATASET_SCALARS = {
    "/Script/Niagara.NiagaraFloat": "float",
    "/Script/Niagara.NiagaraInt32": "int32",
    "/Script/Niagara.NiagaraBool": "int32",
    "/Script/Niagara.ENiagaraExecutionState": "int32",
    "/Script/Niagara.ENiagaraExecutionStateSource": "int32",
}

_CURVE_CHANNELS = {
    "/Script/Niagara.NiagaraDataInterfaceCurve": 1,
    "/Script/Niagara.NiagaraDataInterfaceVector2DCurve": 2,
    "/Script/Niagara.NiagaraDataInterfaceVectorCurve": 3,
    "/Script/Niagara.NiagaraDataInterfaceVector4Curve": 4,
    "/Script/Niagara.NiagaraDataInterfaceColorCurve": 4,
}


def as_bytes(value):
    """Convert CUE4Parse JSON byte array (list[int] or base64 str) to bytes."""
    if value is None:
        return b""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, list):
        return bytes(value)
    if isinstance(value, str):
        if not value:
            return b""
        return base64.b64decode(value)
    raise ValueError(f"Unsupported CUE4Parse byte sequence: {type(value).__name__}")


def type_path_from_typedef(type_def):
    """Extract canonical /Script/... type path from CUE4Parse FNiagaraTypeDefinition."""
    if not isinstance(type_def, dict):
        return None
    ref = type_def.get("ClassStructOrEnum")
    if not isinstance(ref, dict):
        return None
    obj_name = ref.get("ObjectName") or ""
    obj_path = ref.get("ObjectPath") or ""
    m = re.search(r"'([^']+)'", obj_name)
    short = m.group(1) if m else obj_name
    if "." in short:
        short = short.rsplit(".", 1)[-1]
    if not short:
        return None
    pkg = obj_path.split(".", 1)[0] if obj_path else ""
    if pkg.startswith("/Script/"):
        return f"{pkg}.{short}"
    # Fallback for common UE Niagara/CoreUObject types
    if short in ("Vector", "Vector3f", "Vector2D", "Vector2f", "Vector4", "Vector4f",
                 "Quat", "Quat4f", "LinearColor", "Matrix44f"):
        return f"/Script/CoreUObject.{short}"
    return f"/Script/Niagara.{short}"


def local_export_index(ref, package_stem=None):
    """Return 0-based local export index from a CUE4Parse object reference dict, or None."""
    if not isinstance(ref, dict):
        return None
    obj_path = ref.get("ObjectPath") or ""
    if not obj_path or "." not in obj_path:
        return None
    base, tail = obj_path.rsplit(".", 1)
    if not tail.isdigit():
        return None
    idx = int(tail)
    if package_stem is not None:
        ref_stem = base.replace("\\", "/").rsplit("/", 1)[-1]
        if ref_stem.casefold() != package_stem.casefold():
            return None
    return idx


def asset_path_from_ref(ref):
    """Return /Game/... or /Engine/... asset object path from an external CUE4Parse reference."""
    if not isinstance(ref, dict):
        return None
    obj_path = ref.get("ObjectPath") or ""
    obj_name = ref.get("ObjectName") or ""
    if not obj_path:
        return None
    base = obj_path.rsplit(".", 1)[0] if "." in obj_path else obj_path
    m = re.search(r"'([^']+)'", obj_name)
    short = m.group(1) if m else base.rsplit("/", 1)[-1]
    if ":" in short:
        short = short.split(":", 1)[0]
    if base.startswith("/"):
        return f"{base}.{short}"
    # Normalize "GameName/Content/..." -> "/Game/..."
    norm = base.replace("\\", "/")
    parts = norm.split("/")
    if len(parts) >= 2 and parts[1].casefold() == "content":
        return "/Game/" + "/".join(parts[2:]) + "." + short
    return "/" + norm + "." + short


def _unpack_param_data(raw, offset, fmt, count):
    end = offset + count * 4
    if offset < 0 or end > len(raw):
        return None
    vals = list(struct.unpack_from("<" + fmt * count, raw, offset))
    if fmt == "f" and not all(math.isfinite(v) for v in vals):
        return None
    return vals[0] if count == 1 else vals


def decode_dataset_compiled_data(compiled, dataset_id):
    """Decode UE4 or UE5 FNiagaraDataSetCompiledData JSON into {(dataset, typ, reg): name}."""
    if not isinstance(compiled, dict):
        return {}
    variables = compiled.get("Variables") or []
    layouts = compiled.get("VariableLayouts") or []
    if len(variables) != len(layouts):
        raise ValueError("DataSetCompiledData variable and layout counts differ")
    result = {}
    for var, lay in zip(variables, layouts, strict=True):
        name = var.get("Name")
        if not isinstance(name, str) or not name:
            continue
        tpath = type_path_from_typedef(var.get("TypeDef"))
        info = lay.get("LayoutInfo") or {}
        components = []
        if "ComponentsOffsets" in info:
            # UE 5.4+ packed ComponentsOffsets: [f_bytes, f_regs, i_bytes, i_regs, h_bytes, h_regs]
            co = info.get("ComponentsOffsets") or []
            pos = 0
            for typ, prefix in (("float", "Float"), ("int32", "Int32"), ("half", "Half")):
                start = lay.get(prefix + "ComponentStart", 0)
                n = info.get(f"Num{prefix}Components", 0)
                b_offs = co[pos : pos + n]
                pos += n
                r_offs = co[pos : pos + n]
                pos += n
                for byte, reg in zip(b_offs, r_offs, strict=True):
                    components.append((typ, byte, start + reg))
        else:
            for typ, prefix in (("float", "Float"), ("int32", "Int32"), ("half", "Half")):
                start = lay.get(prefix + "ComponentStart", 0)
                b_offs = info.get(prefix + "ComponentByteOffsets") or []
                r_offs = info.get(prefix + "ComponentRegisterOffsets") or []
                for byte, reg in zip(b_offs, r_offs, strict=True):
                    components.append((typ, byte, start + reg))

        if not components:
            continue
        if tpath in _DATASET_SCALARS:
            labels = {(components[0][0], components[0][1]): name}
        elif tpath in _DATASET_FIELDS:
            labels = {(t, b): f"{name}.{lbl}" for t, fields in _DATASET_FIELDS[tpath].items() for b, lbl in fields.items()}
        else:
            # Generic fallback for unknown enums or 1-component int/float structs.
            if len(components) == 1:
                labels = {(components[0][0], components[0][1]): name}
            else:
                raise ValueError(f"Unsupported Niagara dataset variable type {tpath} for {name}")
        for typ, byte, comp in components:
            if (typ, byte) in labels:
                result[(dataset_id, typ, comp)] = labels[(typ, byte)]
    return result


def decode_system_dump(sys_entry, package_stem):
    """Decode a CUE4Parse NiagaraSystem dump."""
    obj = sys_entry["objectData"]
    props = obj.get("Properties") or {}
    handles_raw = props.get("EmitterHandles") or []
    compiled_structs = obj.get("EmitterCompiledStructs") or []

    emitters = []
    for i, h in enumerate(handles_raw):
        enabled = h.get("bIsEnabled", True)
        name = h.get("Name") or ""
        # UE4: Instance; UE5: VersionedInstance.Emitter
        inst_ref = h.get("Instance")
        version_guid = None
        if inst_ref is None and isinstance(h.get("VersionedInstance"), dict):
            inst_ref = h["VersionedInstance"].get("Emitter")
            version_guid = h["VersionedInstance"].get("Version")
        idx = local_export_index(inst_ref, package_stem) if inst_ref else None
        spawn_attrs = []
        spawn_attrs_known = False
        emitter_dataset = {}
        if i < len(compiled_structs) and isinstance(compiled_structs[i], dict):
            spawn_attrs_known = isinstance(compiled_structs[i].get('SpawnAttributes'), list)
            spawn_attrs = compiled_structs[i].get("SpawnAttributes") or []
            ds = compiled_structs[i].get("DataSetCompiledData")
            if ds:
                emitter_dataset = decode_dataset_compiled_data(ds, 0)
        emitters.append({
            "name": name,
            "id": h.get("Id"),
            "enabled": bool(enabled),
            "instance_index": idx,
            "version_guid": version_guid,
            "spawn_attributes": spawn_attrs,
            "spawn_attributes_known": spawn_attrs_known,
            "dataset_lanes": {k: "Niagara." + v for k, v in emitter_dataset.items()},
        })

    # ExposedParameters -> user parameter defaults
    exposed = props.get("ExposedParameters") or {}
    raw_exp = as_bytes(exposed.get("ParameterData"))
    params = {}
    for entry in exposed.get("SortedParameterOffsets") or []:
        pname = entry.get("Name")
        poff = entry.get("Offset")
        tdef = entry.get("TypeDef") or {}
        if not isinstance(pname, str) or type(poff) is not int:
            continue
        if tdef.get("UnderlyingType") == 1:
            continue
        tpath = type_path_from_typedef(tdef)
        spec = _TYPE_SPECS.get(tpath)
        if spec is None:
            continue
        val = _unpack_param_data(raw_exp, poff, spec[1], spec[2])
        if val is not None:
            params[pname] = val

    # SystemCompiledData -> exact SystemSpawnScript / SystemUpdateScript layouts
    scd = props.get("SystemCompiledData") or {}
    sys_ds = decode_dataset_compiled_data(scd.get("DataSetCompiledData"), 0)
    spawn_inst = decode_dataset_compiled_data(scd.get("SpawnInstanceParamsDataSetCompiledData"), 1)
    update_inst = decode_dataset_compiled_data(scd.get("UpdateInstanceParamsDataSetCompiledData"), 1)
    layouts = {
        "SystemSpawnScript": (dict(spawn_inst), dict(sys_ds)),
        "SystemUpdateScript": ({**update_inst, **sys_ds}, dict(sys_ds)),
    }

    return {
        "name": sys_entry["name"],
        "emitters": emitters,
        "system_spawn_index": local_export_index(props.get("SystemSpawnScript"), package_stem),
        "system_update_index": local_export_index(props.get("SystemUpdateScript"), package_stem),
        "parameters": params,
        "layouts": layouts,
        "is_ue5": any("VersionedInstance" in h for h in handles_raw),
    }


def decode_emitter_dump(em_entry, package_stem, *, version_guid=None):
    """Decode UE4 flat or UE5 VersionData NiagaraEmitter dump."""
    obj = em_entry["objectData"]
    props = obj.get("Properties") or {}
    vd = props.get("VersionData")
    is_ue5 = isinstance(vd, list) and len(vd) > 0
    if is_ue5:
        selected = None
        if version_guid:
            for item in vd:
                if isinstance(item, dict) and item.get("Version") == version_guid:
                    selected = item
                    break
        ed = selected or vd[-1]
    else:
        ed = props

    sim_target = ed.get("SimTarget") or "ENiagaraSimTarget::CPUSim"
    if sim_target not in ("ENiagaraSimTarget::CPUSim", "ENiagaraSimTarget::GPUComputeSim"):
        raise ValueError(f"Unsupported simulation target {sim_target}")

    def script_idx(prop_name):
        sp = ed.get(prop_name)
        if isinstance(sp, dict):
            return local_export_index(sp.get("Script"), package_stem)
        return None

    renderers = []
    for r in ed.get("RendererProperties") or []:
        if r is None:
            continue
        idx = local_export_index(r, package_stem)
        if idx is not None:
            renderers.append(idx)

    event_handlers = ed.get("EventHandlerScriptProps") or []
    return {
        "name": props.get("UniqueEmitterName") or em_entry["name"],
        "sim_target": sim_target,
        "local_space": bool(ed.get("bLocalSpace", False)),
        "random_seed": int(ed.get("RandomSeed", 0)),
        "interpolated_spawning": bool(ed.get("bInterpolatedSpawning", False)),
        "has_event_handlers": bool(event_handlers),
        "event_handlers": event_handlers,
        "spawn_event_generators": (ed.get("SpawnScriptProps") or {}).get("EventGenerators") or [],
        "update_event_generators": (ed.get("UpdateScriptProps") or {}).get("EventGenerators") or [],
        "renderers": renderers,
        "gpu_compute_index": local_export_index(ed.get("GPUComputeScript"), package_stem),
        "spawn_index": script_idx("SpawnScriptProps"),
        "update_index": script_idx("UpdateScriptProps"),
        "is_ue5": is_ue5,
    }


def _decode_vm_from_props(props, engine_source):
    """Decode CachedScriptVM into system_vm.decode_report-compatible dict."""
    vm = props.get("CachedScriptVM") or {}
    bc_obj = vm.get("ByteCode")
    raw_bc = as_bytes(bc_obj["Data"] if isinstance(bc_obj, dict) else bc_obj)
    literals = as_bytes(vm.get("ScriptLiterals"))
    nregs = int(vm.get("NumTempRegisters") or 64)
    funcs_raw = vm.get("CalledVMExternalFunctions") or []
    conv_funcs = []
    for f in funcs_raw:
        conv_funcs.append([
            {"name": "Name", "value": f.get("Name", "")},
            {"name": "OwnerName", "value": f.get("OwnerName", "")},
            {"name": "NumInputs", "value": f.get("NumInputs", 0)},
            {"name": "NumOutputs", "value": f.get("NumOutputs", 0)},
            {"name": "InputParamLocations", "value": f.get("InputParamLocations") or []},
        ])
    names, arities = opcode_profile()
    try:
        instructions = decode_bytecode(raw_bc, conv_funcs, nregs, names, arities, ext_fn_idx_size=1)
    except ValueError:
        # UE 5.7+ widened external_func_call function index from uint8 to uint16.
        instructions = decode_bytecode(raw_bc, conv_funcs, nregs, names, arities, ext_fn_idx_size=2)
    # Match system_vm.decode_report() schema for system_schedule.lift()
    return {
        "instructions": instructions,
        "bytecode": raw_bc,
        "literals": literals,
        "num_temp_registers": nregs,
        "vm_sha256": hashlib.sha256(raw_bc).hexdigest(),
        "external_functions": [
            {
                "name": f.get("Name", ""),
                "owner": f.get("OwnerName", ""),
                "inputs": f.get("NumInputs", 0),
                "outputs": f.get("NumOutputs", 0),
            }
            for f in funcs_raw
        ],
    }


def _execution_constants_from_json(props, vm_report, *, owner_block_size):
    """Build {vm_constant_offset: name} and literal-annotated VM report for System scripts."""
    store = props.get("ScriptExecutionParamStore") or {}
    psize = int(store.get("ParameterSize") or 0)
    raw_pd = as_bytes(store.get("ParameterData"))
    offsets = store.get("SortedParameterOffsets") or []
    literals = vm_report["literals"]

    # System Spawn/Update scripts bind GlobalParameters (32B) + ExternalParameterStore + ScriptLiterals.
    base = 32 + psize

    if owner_block_size == 640:
        names = {
            0: "Engine.WorldDeltaTime", 4: "Engine.DeltaTime", 8: "Engine.InverseDeltaTime",
            12: "Engine.Time", 16: "Engine.RealTime", 20: "Engine.QualityLevel",
        }
    else:
        names = {
            0: "Engine.DeltaTime", 4: "Engine.InverseDeltaTime",
            8: "Engine.Time", 12: "Engine.RealTime", 16: "Engine.QualityLevel",
        }

    defaults = {}
    for entry in offsets:
        ename = entry.get("Name")
        off = entry.get("Offset")
        tdef = entry.get("TypeDef") or {}
        if not isinstance(ename, str) or type(off) is not int or tdef.get("UnderlyingType") == 1:
            continue
        tpath = type_path_from_typedef(tdef)
        spec = _TYPE_SPECS.get(tpath)
        if spec is None:
            continue
        _, fmt, count, suffixes = spec
        vm_off = 32 + off
        for i, suf in enumerate(suffixes):
            full = f"{ename}.{suf}" if suf else ename
            names[vm_off + i * 4] = full
        val = _unpack_param_data(raw_pd, off, fmt, count)
        if val is not None:
            defaults.setdefault(ename.removeprefix("PREV_"), val)

    # Annotate literals on instruction operands (exact match with system_vm.decode_report).
    rows = vm_report["instructions"]
    external_constant_operands = {}
    for row in rows:
        operands = row.get("sources", []) + ([row["source"]] if "source" in row else [])
        for operand in operands:
            if "constant" not in operand:
                continue
            offset = operand["constant"]
            if offset % 4:
                raise ValueError(f"Unaligned system constant offset {offset} at {row['offset']}")
            if offset >= base:
                local = offset - base
                if local + 4 > len(literals):
                    raise ValueError(f"System literal offset {local} out of bounds at {row['offset']}")
                val = struct.unpack_from("<f", literals, local)[0]
                operand.update(
                    literal=local,
                    i32=struct.unpack_from("<i", literals, local)[0],
                    f32=val if math.isfinite(val) else None,
                )
        if row["op"] == "external_func_call":
            for raw_in in row.get("inputs", []):
                if raw_in & 0x8000 or raw_in < base:
                    continue
                if raw_in % 4:
                    raise ValueError(f"Unaligned external literal offset {raw_in} at {row['offset']}")
                local = raw_in - base
                if local + 4 > len(literals):
                    raise ValueError(f"External literal offset {local} out of bounds at {row['offset']}")
                val = struct.unpack_from("<f", literals, local)[0]
                external_constant_operands[raw_in] = {
                    "constant": raw_in, "literal": local,
                    "i32": struct.unpack_from("<i", literals, local)[0],
                    "f32": val if math.isfinite(val) else None,
                }

    vm_report_with_lit = {
        "usage": props.get("Usage", ""),
        "bytecodeBytes": len(vm_report["bytecode"]),
        "literalBytes": len(literals),
        "registerCount": vm_report["num_temp_registers"],
        "externalParameterSize": psize,
        "literalBase": base,
        "instructions": rows,
    }
    if external_constant_operands:
        vm_report_with_lit["external_constant_operands"] = external_constant_operands
    return names, defaults, vm_report_with_lit, base, len(literals)


def decode_cpu_script_dump(sc_entry, package_stem, engine_source, *,
                           interpolated_spawning=False, phase="update",
                           owner_block_size=608, emitter_dataset_lanes=None):
    """Decode one CUE4Parse ParticleSpawnScript or ParticleUpdateScript for compile_hogwarts_cpu."""
    obj = sc_entry["objectData"]
    props = obj.get("Properties") or {}
    vm_rep = _decode_vm_from_props(props, engine_source)
    instructions = vm_rep["instructions"]
    literals = vm_rep["literals"]

    # Particle dataset lanes: prefer EmitterCompiledStructs.DataSetCompiledData (exact in UE4 & UE5),
    # fall back to CachedScriptVM.Attributes sequential layout.
    if emitter_dataset_lanes:
        lanes = dict(emitter_dataset_lanes)
    else:
        lanes = {}
        counters = {"float": 0, "int32": 0}
        for attr in (props.get("CachedScriptVM") or {}).get("Attributes") or []:
            aname = attr.get("Name")
            tpath = type_path_from_typedef(attr.get("TypeDef"))
            spec = _TYPE_SPECS.get(tpath)
            if spec is None:
                raise ValueError(f"Unsupported particle attribute type {tpath} for {aname}")
            scalar_kind = "float" if spec[0] == "float" else "int32"
            for suf in spec[3]:
                full = f"{aname}.{suf}" if suf else aname
                lanes[(0, scalar_kind, counters[scalar_kind])] = "Niagara." + full
                counters[scalar_kind] += 1
    lane_names = {v.removeprefix("Niagara."): v for v in lanes.values()}

    store = props.get("ScriptExecutionParamStore") or {}
    parameter_size = int(store.get("ParameterSize") or 0)
    raw_pd = as_bytes(store.get("ParameterData"))
    offsets_arr = store.get("SortedParameterOffsets") or []

    has_prev = any((e.get("Name") or "").startswith("PREV_") for e in offsets_arr)
    interpolated = (
        (phase == "spawn" and bool(interpolated_spawning))
        or has_prev
        or (parameter_size > 0 and len(raw_pd) == 2 * parameter_size)
    )
    block_stride = owner_block_size + parameter_size
    literal_base = 2 * block_stride if interpolated else block_stride

    param_entries = []
    di_by_store_name = {}
    store_dis = store.get("DataInterfaces") or []
    for entry in offsets_arr:
        name = entry.get("Name")
        offset = entry.get("Offset")
        tdef = entry.get("TypeDef") or {}
        tpath = type_path_from_typedef(tdef)
        if tdef.get("UnderlyingType") == 1 or (tpath and "NiagaraDataInterface" in tpath):
            if isinstance(name, str) and type(offset) is int and 0 <= offset < len(store_dis):
                idx = local_export_index(store_dis[offset], package_stem)
                if idx is not None:
                    di_by_store_name[name] = idx
            continue
        if not isinstance(name, str) or type(offset) is not int or offset < 0:
            continue
        is_prev = name.startswith("PREV_") or (interpolated and offset >= parameter_size)
        if is_prev:
            vm_offset = block_stride + owner_block_size + (offset - parameter_size)
        else:
            vm_offset = owner_block_size + offset
        spec = _TYPE_SPECS.get(tpath)
        cooked_value = _unpack_param_data(raw_pd, offset, spec[1], spec[2]) if spec else None
        param_entries.append({
            "name": name,
            "base_name": name.removeprefix("PREV_"),
            "offset": offset,
            "vm_offset": vm_offset,
            "is_prev": is_prev,
            "type_path": tpath,
            "cooked_value": cooked_value,
        })

    # Map DataInterfaceInfo owners -> local export index (supports both UE4 CachedDefaultDataInterfaces
    # and UE5 ScriptExecutionParamStore.DataInterfaces).
    vm = props.get("CachedScriptVM") or {}
    defaults_di = props.get("CachedDefaultDataInterfaces") or []
    infos_di = vm.get("DataInterfaceInfo") or []
    data_interfaces = {}
    if len(defaults_di) == len(infos_di) and defaults_di:
        for default_item, info_item in zip(defaults_di, infos_di, strict=True):
            owner_name = info_item.get("Name")
            idx = local_export_index(default_item.get("DataInterface"), package_stem)
            if isinstance(owner_name, str) and idx is not None:
                data_interfaces[owner_name] = {"export_ref": idx + 1, "export_index": idx}
    else:
        for info_item in infos_di:
            owner_name = info_item.get("Name")
            if not isinstance(owner_name, str):
                continue
            src_em = info_item.get("SourceEmitterName") or ""
            tail = owner_name.removeprefix("Emitter.")
            matched_idx = None
            for cand in (
                f"__INTERNAL__.{src_em}.{tail}",
                f"__INTERNAL__.{owner_name}",
                owner_name,
            ):
                if cand in di_by_store_name:
                    matched_idx = di_by_store_name[cand]
                    break
            if matched_idx is None:
                # Suffix match on unique tail
                hits = [idx for sname, idx in di_by_store_name.items() if sname.endswith("." + tail)]
                if len(set(hits)) == 1:
                    matched_idx = hits[0]
            if matched_idx is not None:
                data_interfaces[owner_name] = {"export_ref": matched_idx + 1, "export_index": matched_idx}

    has_persistent_ids = any(r["op"] in ("acquire_id", "update_id") for r in instructions)
    has_event_writes = any(
        (r["op"] == "acquireindex" or r["op"].startswith("outputdata_")) and r.get("dataset", 0) != 0
        for r in instructions
    )
    return {
        "phase": phase,
        "index": sc_entry["index"],
        "sha256": hashlib.sha256(vm_rep["bytecode"] + literals).hexdigest(),
        "vm_sha256": vm_rep["vm_sha256"],
        "lanes": lanes,
        "lane_names": lane_names,
        "instructions": instructions,
        "literals": literals,
        "literal_base": literal_base,
        "block_stride": block_stride,
        "owner_block_size": owner_block_size,
        "interpolated": interpolated,
        "parameter_size": parameter_size,
        "param_entries": param_entries,
        "data_interfaces": data_interfaces,
        "has_persistent_ids": has_persistent_ids,
        "has_event_writes": has_event_writes,
        "event_write_datasets": [(item.get('ID') or {}).get('Name') for item in vm.get('WriteDataSets') or []],
    }


def _vec_list(val, default):
    if isinstance(val, dict):
        if "R" in val:
            return [float(val.get(k, d)) for k, d in zip(("R", "G", "B", "A")[:len(default)], default, strict=True)]
        if "X" in val:
            return [float(val.get(k, d)) for k, d in zip(("X", "Y", "Z", "W")[:len(default)], default, strict=True)]
    if isinstance(val, (list, tuple)) and len(val) == len(default):
        return [float(x) for x in val]
    return list(default)


def _decode_binding_json(raw, default_attr):
    result = {"attribute": "Particles." + default_attr, "exists_on_source": None, "source": "stock_default"}
    if not isinstance(raw, dict):
        return result
    if "bBindingExistsOnSource" in raw:
        result["exists_on_source"] = raw["bBindingExistsOnSource"]
    if "bIsCachedParticleValue" in raw:
        result["particle_value"] = raw["bIsCachedParticleValue"]
    if "BindingSourceMode" in raw:
        result["binding_source_mode"] = raw["BindingSourceMode"]
    sv = {}
    for key in ("DataSetVariable", "ParamMapVariable", "RootVariable"):
        v = raw.get(key)
        if isinstance(v, dict) and isinstance(v.get("Name"), str):
            sv[key] = v["Name"]
    if sv:
        result["serialized_variables"] = sv
        selected = sv.get("DataSetVariable") or sv.get("ParamMapVariable")
        if selected:
            result["attribute"] = selected if "." in selected else "Particles." + selected
            result["source"] = "serialized"
    return result


def decode_renderer_dump(rd_entry):
    """Decode UE4 or UE5 Niagara*RendererProperties JSON into renderer_asset.extract_renderer schema."""
    from .renderer_asset import _SUPPORTED_CLASSES

    cls_name = (rd_entry.get("classPath") or "").rsplit(".", 1)[-1]
    if cls_name not in _SUPPORTED_CLASSES:
        raise ValueError(f"Unsupported renderer class {cls_name}")
    kind, binding_table = _SUPPORTED_CLASSES[cls_name]
    props = (rd_entry["objectData"].get("Properties") or {})

    if kind in ("sprite", "mesh"):
        settings = {
            "SourceMode": props.get("SourceMode", "ENiagaraRendererSourceDataMode::Particles"),
            "SortMode": props.get("SortMode", "ENiagaraSortMode::None"),
            "bSortOnlyWhenTranslucent": bool(props.get("bSortOnlyWhenTranslucent", True)),
            "SubImageSize": _vec_list(props.get("SubImageSize"), [1.0, 1.0]),
            "bSubImageBlend": bool(props.get("bSubImageBlend", False)),
            "SortOrderHint": int(props.get("SortOrderHint", 0)),
        }
        if kind == "sprite":
            settings.update(
                Alignment=props.get("Alignment", "ENiagaraSpriteAlignment::Unaligned"),
                FacingMode=props.get("FacingMode", "ENiagaraSpriteFacingMode::FaceCamera"),
                PivotInUVSpace=_vec_list(props.get("PivotInUVSpace"), [0.5, 0.5]),
            )
        else:
            settings.update(
                FacingMode=props.get("FacingMode", "ENiagaraMeshFacingMode::Default"),
                bOverrideMaterials=bool(props.get("bOverrideMaterials", False)),
                bLockedAxisEnable=bool(props.get("bLockedAxisEnable", False)),
                LockedAxis=_vec_list(props.get("LockedAxis"), [0.0, 0.0, 1.0]),
                LockedAxisSpace=props.get("LockedAxisSpace", "ENiagaraMeshLockedAxisSpace::Simulation"),
            )
    elif kind == "light":
        settings = {
            "SourceMode": props.get("SourceMode", "ENiagaraRendererSourceDataMode::Particles"),
            "bUseInverseSquaredFalloff": bool(props.get("bUseInverseSquaredFalloff", True)),
            "bAffectsTranslucency": bool(props.get("bAffectsTranslucency", False)),
            "bAlphaScalesBrightness": bool(props.get("bAlphaScalesBrightness", False)),
            "bAffectsVolumetricLighting": bool(props.get("bAffectsVolumetricLighting", False)),
            "RadiusScale": float(props.get("RadiusScale", 1.0)),
            "DefaultExponent": float(props.get("DefaultExponent", 1.0)),
            "ColorAdd": _vec_list(props.get("ColorAdd"), [0.0, 0.0, 0.0]),
            "SortOrderHint": int(props.get("SortOrderHint", 0)),
        }
    else:  # ribbon
        settings = {
            "SourceMode": props.get("SourceMode", "ENiagaraRendererSourceDataMode::Particles"),
            "FacingMode": props.get("FacingMode", "ENiagaraRibbonFacingMode::Screen"),
            "Shape": props.get("Shape", "ENiagaraRibbonShapeMode::Plane"),
            "WidthSegmentationCount": int(props.get("WidthSegmentationCount", 1)),
            "TubeSubdivisions": int(props.get("TubeSubdivisions", 3)),
            "UV0Settings": props.get("UV0Settings"),
            "UV1Settings": props.get("UV1Settings"),
            "SortOrderHint": int(props.get("SortOrderHint", 0)),
        }

    bindings = {
        name: _decode_binding_json(props.get(name + "Binding") or (props.get(name) if name == "RibbonUVDistance" else None), default)
        for name, default in binding_table.items()
    }
    if "RendererVisibility" in props or "RendererVisibilityTagBinding" in props:
        settings["RendererVisibility"] = int(props.get("RendererVisibility", 0))
        bindings["RendererVisibilityTag"] = _decode_binding_json(props.get("RendererVisibilityTagBinding"), "VisibilityTag")

    unsupported = []
    if kind == "ribbon":
        if settings["FacingMode"].split("::")[-1] != "Screen":
            unsupported.append("unsupported ribbon facing mode: " + str(settings["FacingMode"]))
        shape = settings["Shape"].split("::")[-1]
        if shape not in {"Plane", "Tube"}:
            unsupported.append("unsupported ribbon shape: " + str(settings["Shape"]))
        if shape == "Plane" and not 1 <= settings["WidthSegmentationCount"] <= 16:
            unsupported.append("unsupported ribbon width segmentation count: " + str(settings["WidthSegmentationCount"]))
        if shape == "Tube" and not 3 <= settings["TubeSubdivisions"] <= 16:
            unsupported.append("unsupported ribbon tube subdivisions: " + str(settings["TubeSubdivisions"]))

    references = {}
    for ref_key in ("Material", "ParticleMesh"):
        if ref_key in props and props[ref_key]:
            path = asset_path_from_ref(props[ref_key])
            references[ref_key] = {"path": path, "status": "import"} if path else None
    if "Meshes" in props and isinstance(props["Meshes"], list):
        entries = []
        for item in props["Meshes"]:
            if not isinstance(item, dict):
                continue
            entry = {}
            if item.get("Mesh"):
                path = asset_path_from_ref(item["Mesh"])
                entry["Mesh"] = {"path": path, "status": "import"} if path else None
            if "Scale" in item:
                entry["Scale"] = _vec_list(item["Scale"], [1.0, 1.0, 1.0])
            if "Rotation" in item and isinstance(item["Rotation"], dict):
                rot = item["Rotation"]
                entry["Rotation"] = [float(rot.get("Pitch", 0.0)), float(rot.get("Yaw", 0.0)), float(rot.get("Roll", 0.0))]
            if "PivotOffset" in item:
                entry["PivotOffset"] = _vec_list(item["PivotOffset"], [0.0, 0.0, 0.0])
            if "PivotOffsetSpace" in item:
                entry["PivotOffsetSpace"] = item["PivotOffsetSpace"]
            entries.append(entry)
        references["Meshes"] = entries
    if "OverrideMaterials" in props and isinstance(props["OverrideMaterials"], list):
        ov_list = []
        for item in props["OverrideMaterials"]:
            if not isinstance(item, dict):
                continue
            ov = {}
            if item.get("ExplicitMat"):
                path = asset_path_from_ref(item["ExplicitMat"])
                ov["ExplicitMat"] = {"path": path, "status": "import"} if path else None
            ov_list.append(ov)
        references["OverrideMaterials"] = ov_list

    digest = hashlib.sha256(str(sorted(props.keys())).encode("utf-8")).hexdigest()
    return {
        "kind": kind,
        "name": rd_entry["name"],
        "source_sha256": digest,
        "settings": settings,
        "bindings": bindings,
        "material_bindings": [],
        "references": references,
        "unsupported": sorted(unsupported),
    }


def decode_curve_dump(cv_entry, _meta=None):
    """Decode a CUE4Parse NiagaraDataInterface*Curve dump into curve_data.decode_curve schema."""
    cls_path = cv_entry.get("classPath")
    channels = _CURVE_CHANNELS.get(cls_path)
    if channels is None:
        raise ValueError(f"Unsupported curve class {cls_path}")
    props = (cv_entry["objectData"].get("Properties") or {})
    lut = props.get("ShaderLUT")
    if not props or lut is None:
        # Default-constructed empty CDO curve -> 0.0 constant
        lut = [0.0] * channels
        minimum, maximum, inverse, count_minus_one = 0.0, 1.0, 1.0, 0.0
    else:
        lut = [float(x) for x in lut]
        minimum = float(props.get("LUTMinTime", 0.0))
        maximum = float(props.get("LUTMaxTime", 1.0))
        inverse = float(props.get("LUTInvTimeRange", 1.0))
        count_minus_one = float(props.get("LUTNumSamplesMinusOne", len(lut) // channels - 1))
    if not lut or len(lut) % channels:
        raise ValueError("Invalid ShaderLUT size in curve dump")
    if count_minus_one == 0 and minimum == maximum and math.isfinite(minimum) and not math.isfinite(inverse):
        inverse = 0.0
    if not all(math.isfinite(x) for x in [minimum, maximum, inverse, count_minus_one, *lut]):
        raise ValueError("Non-finite curve data")
    lut_sha = hashlib.sha256(struct.pack(f"<{len(lut)}f", *lut)).hexdigest()
    result = {
        "export_index": cv_entry["index"],
        "export_name": cv_entry["name"],
        "source_sha256": lut_sha,
        "min_time": minimum,
        "max_time": maximum,
        "inv_time_range": inverse,
        "num_samples_minus_one": count_minus_one,
        "samples": lut,
    }
    if channels != 1:
        result["channels"] = channels
    return result


def decode_vf_interface_dump(vf_entry, _meta=None):
    """Decode a CUE4Parse NiagaraDataInterfaceVectorField dump."""
    props = (vf_entry["objectData"].get("Properties") or {})
    return {
        "field": asset_path_from_ref(props.get("Field")),
        "tile": [bool(props.get("bTileX", False)), bool(props.get("bTileY", False)), bool(props.get("bTileZ", False))],
        "export_index": vf_entry["index"],
    }


def decode_array_float_dump(arr_entry, _meta=None):
    props = (arr_entry["objectData"].get("Properties") or {})
    return props.get("FloatData") or []


def decode_parameter_collection_dump(dumped):
    """Extract {param_name: value} from a CUE4Parse dump-all of a NiagaraParameterCollection."""
    values = {}
    for obj in dumped.get("objects") or []:
        if obj.get("classPath") != "/Script/Niagara.NiagaraParameterCollectionInstance":
            continue
        props = obj.get("objectData", {}).get("Properties") or {}
        store = props.get("ParameterStorage") or {}
        raw_pd = as_bytes(store.get("ParameterData"))
        for entry in store.get("SortedParameterOffsets") or []:
            ename = entry.get("Name")
            off = entry.get("Offset")
            tdef = entry.get("TypeDef") or {}
            if not isinstance(ename, str) or type(off) is not int or tdef.get("UnderlyingType") == 1:
                continue
            spec = _TYPE_SPECS.get(type_path_from_typedef(tdef))
            if spec is None:
                continue
            val = _unpack_param_data(raw_pd, off, spec[1], spec[2])
            if val is not None:
                values[ename] = val
    return values


def resolve_schedules_from_dumps(
    sys_info, spawn_entry, update_entry, objects_by_idx, package_stem, engine_source,
    aliases, defaults, *, owner_block_size=608, shader_outputs=None, runtime_inputs=None,
    schedule_errors=None, event_receivers=(),
):
    """Resolve per-emitter schedules directly from CUE4Parse SystemSpawn/Update dumps."""
    up_props = (update_entry["objectData"].get("Properties") or {})
    up_vm = _decode_vm_from_props(up_props, engine_source)
    up_consts, up_defaults, up_vm_lift, _, _ = _execution_constants_from_json(
        up_props, up_vm, owner_block_size=owner_block_size)

    merged_defaults = {**up_defaults, **defaults}

    # Build system curve loader for SystemUpdateScript
    up_di_map = {}
    up_store_dis = (up_props.get("ScriptExecutionParamStore") or {}).get("DataInterfaces") or []
    up_defaults_di = up_props.get("CachedDefaultDataInterfaces") or []
    up_infos_di = (up_props.get("CachedScriptVM") or {}).get("DataInterfaceInfo") or []
    if len(up_defaults_di) == len(up_infos_di) and up_defaults_di:
        for d_item, i_item in zip(up_defaults_di, up_infos_di, strict=True):
            idx = local_export_index(d_item.get("DataInterface"), package_stem)
            if isinstance(i_item.get("Name"), str) and idx is not None:
                up_di_map[i_item["Name"]] = idx
    else:
        store_by_name = {}
        for entry in (up_props.get("ScriptExecutionParamStore") or {}).get("SortedParameterOffsets") or []:
            tdef = entry.get("TypeDef") or {}
            off = entry.get("Offset")
            if tdef.get("UnderlyingType") == 1 and type(off) is int and 0 <= off < len(up_store_dis):
                idx = local_export_index(up_store_dis[off], package_stem)
                if idx is not None:
                    store_by_name[entry.get("Name", "")] = idx
        for i_item in up_infos_di:
            oname = i_item.get("Name")
            if not isinstance(oname, str):
                continue
            tail = oname.removeprefix("Emitter.").removeprefix("System.")
            hits = [idx for sn, idx in store_by_name.items() if sn.endswith("." + tail) or sn == oname]
            if len(set(hits)) == 1:
                up_di_map[oname] = hits[0]

    sys_curves = {}
    for oname, idx in up_di_map.items():
        if idx in objects_by_idx and objects_by_idx[idx]["classPath"] in _CURVE_CHANNELS:
            sys_curves[oname] = decode_curve_dump(objects_by_idx[idx])

    # Lift SystemUpdateScript and SystemSpawnScript
    up_report = lift(up_vm_lift, sys_info["layouts"]["SystemUpdateScript"], up_consts)
    sp_report = None
    if spawn_entry is not None:
        sp_props = (spawn_entry["objectData"].get("Properties") or {})
        sp_vm = _decode_vm_from_props(sp_props, engine_source)
        sp_consts, sp_defaults, sp_vm_lift, _, _ = _execution_constants_from_json(
            sp_props, sp_vm, owner_block_size=owner_block_size)
        for k, v in sp_defaults.items():
            merged_defaults.setdefault(k, v)
        sp_report = lift(sp_vm_lift, sys_info["layouts"]["SystemSpawnScript"], sp_consts)

    spawn_order_map = {}
    for h in sys_info["emitters"]:
        if h["enabled"] and h["instance_index"] is not None:
            em_name = objects_by_idx[h["instance_index"]]["name"]
            spawn_order_map[em_name] = h["spawn_attributes"]

    schedules = {}
    for owner, alias_list in aliases.items():
        try:
            matches = [(g, alias) for g in up_report["schedules"] for alias in set(alias_list)
                       if g["name"].startswith(alias + ".")]
            matched_aliases = {alias for _, alias in matches}
            if not matches and owner in event_receivers:
                matched_aliases = {alias for alias in alias_list if alias + '.ExecutionState' in up_report['outputs']}
            if len(matched_aliases) != 1:
                found_desc = ", ".join(g["name"] + " (" + a + ")" for g, a in matches)
                raise ValueError(f"{owner}: expected one emitter alias with output groups; found {found_desc}")
            alias = next(iter(matched_aliases))
            owner_bindings = {
                "constants": up_consts,
                "values": merged_defaults,
                "system_curves": sys_curves,
                "inputs": (runtime_inputs or {}).get(owner, {}),
            }
            names = [g["name"] for g, _ in matches]
            if len(names) > 1:
                ordered = spawn_order_map.get(owner)
                if not isinstance(ordered, (list, tuple)) or len(ordered) != len(names) or set(ordered) != set(names):
                    # Fall back to stable order when SpawnAttributes is empty/partial in UE5
                    names = list(dict.fromkeys([*(ordered or []), *names]))
                else:
                    names = list(ordered)
            name = names[0] if names else None
            requested_outputs = (shader_outputs or {}).get(owner, [])
            result = None
            if len(names) == 1 and not requested_outputs and owner not in event_receivers:
                burst = resolve_initial_burst(up_report, name, owner_bindings)
                rate = resolve_continuous_rate(up_report, name, owner_bindings)
                successes = [r for r in (burst, rate) if r["status"] == "resolved"]
                if len(successes) == 1:
                    result = successes[0]
                    if result["kind"] == "continuous_rate":
                        window = resolve_rate_window(up_report, result)
                        if window["status"] != "resolved":
                            window = _always_active_window(up_report, result, alias)
                        if window is None or window["status"] != "resolved":
                            result = None
                        else:
                            result["window"] = window
            if result is None:
                if sp_report is None:
                    raise ValueError(f"{owner}: cooked SystemSpawnScript required for state initialization")
                if len(names) == 1 and ".SpawnPerUnit." in name and not requested_outputs and owner not in event_receivers:
                    result = resolve_distance_spawn(up_report, sp_report, name, owner_bindings, alias)
                    if result["status"] != "resolved":
                        result = resolve_stateful_spawn(
                            up_report, sp_report, names, owner_bindings, alias,
                            shader_outputs=requested_outputs,
                        )
                else:
                    result = resolve_stateful_spawn(
                        up_report, sp_report, names, owner_bindings, alias,
                        shader_outputs=requested_outputs, event_receiver=owner in event_receivers,
                    )
                if result["status"] != "resolved":
                    raise ValueError(f"{owner}: {names}: {result.get('reason') or 'unresolved schedule'}")
            result["emitter_alias"] = alias
            result.setdefault("output_groups", names)
            schedules[owner] = result
        except ValueError as err:
            if schedule_errors is None:
                raise
            schedule_errors[owner] = str(err)
    return schedules, up_report, merged_defaults
