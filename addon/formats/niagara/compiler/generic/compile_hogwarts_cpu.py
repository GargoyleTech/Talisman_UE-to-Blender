"""Generic cooked UE 4.27 CPU Niagara particle emitter compiler for Hogwarts Legacy.

Decodes ParticleSpawnScript and ParticleUpdateScript VectorVM bytecode, builds
the exact UE 4.27 FNiagaraEmitterInstance::BuildConstantBufferTable layout
(Global/System/Owner/Emitter/ExternalParameterStore + optional PREV_ block +
ScriptLiterals), binds cooked curves, vector fields, float arrays, and dynamic
system VM outputs, and lowers Sprite, Mesh, Light, and Ribbon renderers.

Fails closed on unsupported external functions, event handlers/writers, unknown
renderer properties, or unbound runtime constants.
"""
import base64
import hashlib
import math
import struct

from .buffer_mapping import layout as dataset_layout
from .compile_line001_vm import curve_expression
from .compile_shader import _renderer_fields
from .cooked_properties import decode_properties
from .curve_data import decode_curve
from .field_particle_vm_lower import VectorVMLoweringError, dependencies, lower
from .gpu_recipe import assign, attribute
from .lower_float import operation
from ..system_vm import decode_bytecode, properties as vm_properties, opcode_profile
from .vector_field import decode_vector_field, decode_vector_field_interface

_PARAM_TYPES = {
    "/Script/Niagara.NiagaraFloat": ("f", 1, "float", ("",)),
    "/Script/Niagara.NiagaraInt32": ("i", 1, "int", ("",)),
    "/Script/Niagara.NiagaraBool": ("i", 1, "bool", ("",)),
    "/Script/Niagara.ENiagaraExecutionState": ("i", 1, "int", ("",)),
    "/Script/Niagara.ENiagaraExecutionStateSource": ("i", 1, "int", ("",)),
    "/Script/CoreUObject.Vector2D": ("f", 2, "float", ("x", "y")),
    "/Script/CoreUObject.Vector2f": ("f", 2, "float", ("x", "y")),
    "/Script/CoreUObject.Vector": ("f", 3, "float", ("x", "y", "z")),
    "/Script/CoreUObject.Vector3f": ("f", 3, "float", ("x", "y", "z")),
    "/Script/Niagara.NiagaraPosition": ("f", 3, "float", ("x", "y", "z")),
    "/Script/CoreUObject.Vector4": ("f", 4, "float", ("x", "y", "z", "w")),
    "/Script/CoreUObject.Vector4f": ("f", 4, "float", ("x", "y", "z", "w")),
    "/Script/CoreUObject.Quat": ("f", 4, "float", ("x", "y", "z", "w")),
    "/Script/CoreUObject.Quat4f": ("f", 4, "float", ("x", "y", "z", "w")),
    "/Script/CoreUObject.LinearColor": ("f", 4, "float", ("r", "g", "b", "a")),
    "/Script/Niagara.NiagaraMatrix": ("f", 16, "float", tuple(
        f"Row{r}.{a}" for r in range(4) for a in "xyzw")),
    "/Script/CoreUObject.Matrix44f": ("f", 16, "float", tuple(
        f"Row{r}.{a}" for r in range(4) for a in "xyzw")),
}

_CURVE_FUNCTIONS = {
    "SampleCurve": ("NiagaraDataInterfaceCurve", 1),
    "SampleVector2DCurve": ("NiagaraDataInterfaceVector2DCurve", 2),
    "SampleVectorCurve": ("NiagaraDataInterfaceVectorCurve", 3),
    "SampleVector4Curve": ("NiagaraDataInterfaceVector4Curve", 4),
    "SampleColorCurve": ("NiagaraDataInterfaceColorCurve", 4),
}

_OWNER_BLOCK_SIZE = 608


def _unpack_cooked_param(raw, offset, fmt, count):
    end = offset + count * 4
    if offset < 0 or end > len(raw):
        return None
    values = list(struct.unpack_from("<" + fmt * count, raw, offset))
    if fmt == "f" and not all(math.isfinite(v) for v in values):
        return None
    return values[0] if count == 1 else values


def decode_cpu_script(capture, engine_source, *, interpolated_spawning=False, phase="update"):
    """Decode one cooked CPU ParticleSpawnScript or ParticleUpdateScript."""
    data, meta = capture
    if meta.get("classPath") != "/Script/Niagara.NiagaraScript":
        raise ValueError(f"Expected NiagaraScript export, got {meta.get('classPath')}")
    decoded = decode_properties(data, meta)
    tags = vm_properties(decoded["properties"])
    vm = vm_properties(tags["CachedScriptVM"])
    code = bytes.fromhex(vm["ByteCode"]["hex"])
    literals = bytes.fromhex(vm["ScriptLiterals"]["hex"]) if "ScriptLiterals" in vm else b""
    funcs = vm.get("CalledVMExternalFunctions", {}).get("values", [])
    names, arities = opcode_profile()
    instructions = decode_bytecode(code, funcs, vm["NumTempRegisters"], names, arities)

    mapped = dataset_layout(decoded, meta)
    if mapped["status"] != "inferred":
        unresolved = ", ".join(str(x.get("type_path") or x.get("attribute")) for x in mapped.get("unresolved_types", []))
        raise ValueError(f"Unresolved CPU particle dataset layout: {unresolved}")
    lanes = {}
    lane_names = {}
    for row in mapped["lanes"]:
        scalar = "float" if row["scalar"] == "float" else "int32"
        key = (0, scalar, row["physical_ordinal_hypothesis"])
        full = "Niagara." + row["attribute_lane"]
        lanes[key] = full
        lane_names[row["attribute_lane"]] = full

    store = vm_properties(tags.get("ScriptExecutionParamStore", []))
    parameter_size = store.get("ParameterSize", 0)
    if type(parameter_size) is not int or parameter_size < 0:
        raise ValueError("Invalid CPU ScriptExecutionParamStore.ParameterSize")
    raw_param_data = bytes.fromhex(store["ParameterData"]["hex"]) if "ParameterData" in store else b""
    offsets_arr = store.get("SortedParameterOffsets", {}).get("values", [])
    imports = {entry["packageIndex"]: entry.get("path") for entry in meta.get("imports", [])}

    has_prev = any(entry.get("name", "").startswith("PREV_") for entry in offsets_arr)
    interpolated = (
        (phase == "spawn" and bool(interpolated_spawning))
        or has_prev
        or (parameter_size > 0 and len(raw_param_data) == 2 * parameter_size)
    )
    block_stride = _OWNER_BLOCK_SIZE + parameter_size
    literal_base = 2 * block_stride if interpolated else block_stride

    param_entries = []
    for entry in offsets_arr:
        name = entry.get("name")
        offset = entry.get("offset")
        tdef = vm_properties(entry.get("typeDefinition", []))
        underlying = tdef.get("UnderlyingType")
        type_path = imports.get(tdef.get("ClassStructOrEnum"))
        if underlying == 1 or (type_path and "NiagaraDataInterface" in type_path):
            continue
        if not isinstance(name, str) or type(offset) is not int or offset < 0:
            continue
        is_prev = name.startswith("PREV_") or (interpolated and offset >= parameter_size)
        if is_prev:
            vm_offset = block_stride + _OWNER_BLOCK_SIZE + (offset - parameter_size)
        else:
            vm_offset = _OWNER_BLOCK_SIZE + offset
        spec = _PARAM_TYPES.get(type_path)
        cooked_value = _unpack_cooked_param(raw_param_data, offset, spec[0], spec[1]) if spec else None
        param_entries.append({
            "name": name,
            "base_name": name.removeprefix("PREV_"),
            "offset": offset,
            "vm_offset": vm_offset,
            "is_prev": is_prev,
            "type_path": type_path,
            "cooked_value": cooked_value,
        })

    # Map DataInterfaceInfo owners to their CachedDefaultDataInterfaces export refs.
    defaults_di = tags.get("CachedDefaultDataInterfaces", {}).get("values", [])
    infos_di = vm.get("DataInterfaceInfo", {}).get("values", [])
    data_interfaces = {}
    if len(defaults_di) == len(infos_di):
        for default_item, info_item in zip(defaults_di, infos_di, strict=True):
            d_props = vm_properties(default_item)
            i_props = vm_properties(info_item)
            owner_name = i_props.get("Name")
            ref = d_props.get("DataInterface", 0)
            if isinstance(owner_name, str) and type(ref) is int and ref > 0:
                data_interfaces[owner_name] = {
                    "export_ref": ref,
                    "export_index": ref - 1,
                    "default_name": d_props.get("Name"),
                }

    has_persistent_ids = any(r["op"] in ("acquire_id", "update_id") for r in instructions)
    has_event_writes = any(
        (r["op"] == "acquireindex" or r["op"].startswith("outputdata_")) and r.get("dataset", 0) != 0
        for r in instructions
    )
    return {
        "phase": phase,
        "index": meta.get("index"),
        "sha256": meta.get("sha256") or hashlib.sha256(data).hexdigest(),
        "vm_sha256": hashlib.sha256(code).hexdigest(),
        "lanes": lanes,
        "lane_names": lane_names,
        "instructions": instructions,
        "literals": literals,
        "literal_base": literal_base,
        "block_stride": block_stride,
        "interpolated": interpolated,
        "parameter_size": parameter_size,
        "param_entries": param_entries,
        "data_interfaces": data_interfaces,
        "has_persistent_ids": has_persistent_ids,
        "has_event_writes": has_event_writes,
    }


def referenced_cpu_collections(spawn_script, update_script):
    """Return parameter names from CPU script parameter stores for collection lookup."""
    names = set()
    for script in (spawn_script, update_script):
        for entry in script["param_entries"]:
            base = entry["base_name"]
            spec = _PARAM_TYPES.get(entry["type_path"])
            if spec and spec[1] > 1:
                for suffix in spec[3]:
                    names.add(f"{base}.{suffix}")
            else:
                names.add(base)
    return names


def referenced_cpu_system_outputs(spawn_script, update_script, vm_output_types, defaults, aliases):
    """Return System VM outputs referenced by CPU particle script parameter stores."""
    discovered = []
    seen = set()
    for script in (spawn_script, update_script):
        for entry in script["param_entries"]:
            base = entry["base_name"]
            if base in defaults:
                continue
            spec = _PARAM_TYPES.get(entry["type_path"])
            if spec is None:
                continue
            keys = [f"{base}.{s}" for s in spec[3]] if spec[1] > 1 else [base]
            for key in keys:
                if key in seen or key in defaults:
                    continue
                if key in vm_output_types:
                    seen.add(key)
                    discovered.append(key)
    return discovered


def _identity_matrix_constants(base_offset, pos):
    """Build row-major UE4 FMatrix constants for translation-only identity transform."""
    ox, oy, oz = pos
    rows = [
        (1.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (ox, oy, oz, 1.0),
    ]
    out = {}
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            out[(base_offset + r * 16 + c * 4, "float")] = val
    return out


def _transposed_matrix_constants(base_offset, pos):
    ox, oy, oz = pos
    rows = [
        (1.0, 0.0, 0.0, ox),
        (0.0, 1.0, 0.0, oy),
        (0.0, 0.0, 1.0, oz),
        (0.0, 0.0, 0.0, 1.0),
    ]
    out = {}
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            out[(base_offset + r * 16 + c * 4, "float")] = val
    return out


def _oriented_owner_matrices(base, owner_pos):
    """Build current UE owner matrices from the live Blender owner basis."""
    def inp(prefix, row, col):
        return {'input': f'{prefix}{row}{col}'}

    def make_pair(prefix, scaled):
        basis = [[inp(prefix, r, c) for c in range(3)] for r in range(3)]
        lengths = [operation('max', 1e-12, operation('add', operation('add',
                   operation('mul', row[0], row[0]), operation('mul', row[1], row[1])),
                   operation('mul', row[2], row[2]))) for row in basis]
        inverse = [[operation('div', basis[col][row], lengths[col]) if scaled else basis[col][row]
                    for col in range(3)] for row in range(3)]
        translation = [operation('mul', -1.0, operation('add', operation('add',
                       operation('mul', owner_pos[0], inverse[0][col]),
                       operation('mul', owner_pos[1], inverse[1][col])),
                       operation('mul', owner_pos[2], inverse[2][col]))) for col in range(3)]
        return ([row + [0.0] for row in basis] + [list(owner_pos) + [1.0]],
                [row + [0.0] for row in inverse] + [translation + [1.0]])

    local, inverse = make_pair('owner_basis_', True)
    local_no_scale, inverse_no_scale = make_pair('owner_basis_no_scale_', False)
    transpose = lambda matrix: [[matrix[col][row] for col in range(4)] for row in range(4)]
    matrices = (local, inverse, transpose(local), transpose(inverse), local_no_scale, inverse_no_scale)
    return {(base + 64 * i + 16 * row + 4 * col, 'float'): matrix[row][col]
            for i, matrix in enumerate(matrices) for row in range(4) for col in range(4)}


def _owner_block(base, *, delta, inv_delta, eng_time, sys_age, emitter_age,
                 owner_pos, owner_vel, existing_count, total_spawned,
                 random_seed, instance_seed, tick_count, time_since_rendered,
                 lod_distance, lod_fraction):
    """Populate UE 4.27 buffers 0..3 (offsets base+0 .. base+607)."""
    ox, oy, oz = owner_pos
    neg_pos = [operation("mul", -1.0, p) if isinstance(p, dict) else -float(p) for p in owner_pos]
    vx, vy, vz = owner_vel
    c = {}
    # Buffer 0: GlobalParameters (0..31)
    c[(base + 0, "float")] = delta
    c[(base + 4, "float")] = inv_delta
    c[(base + 8, "float")] = eng_time
    c[(base + 12, "float")] = eng_time
    c[(base + 16, "int")] = 3  # QualityLevel = Cinematic/High
    # Buffer 1: SystemParameters (32..79)
    c[(base + 32, "float")] = time_since_rendered
    c[(base + 36, "float")] = lod_distance
    c[(base + 40, "float")] = lod_fraction
    c[(base + 44, "float")] = sys_age
    c[(base + 48, "int")] = 0  # Owner.ExecutionState = Active
    c[(base + 52, "int")] = tick_count
    c[(base + 56, "int")] = 1  # NumEmitters
    c[(base + 60, "int")] = 1  # NumEmittersAlive
    c[(base + 64, "int")] = 0  # SignificanceIndex
    # Buffer 2: OwnerParameters (80..575)
    c.update(_identity_matrix_constants(base + 80, owner_pos))      # SystemLocalToWorld
    c.update(_identity_matrix_constants(base + 144, neg_pos))       # SystemWorldToLocal
    c.update(_transposed_matrix_constants(base + 208, owner_pos))   # SystemLocalToWorldTransposed
    c.update(_transposed_matrix_constants(base + 272, neg_pos))     # SystemWorldToLocalTransposed
    c.update(_identity_matrix_constants(base + 336, owner_pos))     # SystemLocalToWorldNoScale
    c.update(_identity_matrix_constants(base + 400, neg_pos))       # SystemWorldToLocalNoScale
    # Rotation quaternion [0, 0, 0, 1] at 464..479
    for i, val in enumerate((0.0, 0.0, 0.0, 1.0)):
        c[(base + 464 + i * 4, "float")] = val
    # Position at 480..491
    for i, val in enumerate((ox, oy, oz)):
        c[(base + 480 + i * 4, "float")] = val
    # Velocity at 496..507
    for i, val in enumerate((vx, vy, vz)):
        c[(base + 496 + i * 4, "float")] = val
    # XAxis @512, YAxis @528, ZAxis @544, Scale @560
    for i, val in enumerate((1.0, 0.0, 0.0)):
        c[(base + 512 + i * 4, "float")] = val
    for i, val in enumerate((0.0, 1.0, 0.0)):
        c[(base + 528 + i * 4, "float")] = val
    for i, val in enumerate((0.0, 0.0, 1.0)):
        c[(base + 544 + i * 4, "float")] = val
    for i, val in enumerate((1.0, 1.0, 1.0)):
        c[(base + 560 + i * 4, "float")] = val
    # Buffer 3: EmitterParameters (576..607)
    c[(base + 576, "int")] = existing_count
    c[(base + 580, "int")] = total_spawned
    c[(base + 584, "float")] = 1.0  # SpawnCountScale
    c[(base + 588, "float")] = emitter_age
    c[(base + 592, "int")] = random_seed
    c[(base + 596, "int")] = instance_seed
    return c


def _owner_block_ue5(base, *, delta, inv_delta, eng_time, sys_age, emitter_age,
                     owner_pos, owner_vel, existing_count, total_spawned,
                     random_seed, instance_seed, tick_count, time_since_rendered,
                     lod_distance, lod_fraction):
    """Populate UE 5.2-5.5 buffers 0..3 (offsets base+0 .. base+639, verified against UE5 titles)."""
    ox, oy, oz = owner_pos
    neg_pos = [operation("mul", -1.0, p) if isinstance(p, dict) else -float(p) for p in owner_pos]
    vx, vy, vz = owner_vel
    c = {}
    # Buffer 0: GlobalParameters (0..31)
    c[(base + 0, "float")] = delta      # WorldDeltaTime
    c[(base + 4, "float")] = delta      # EngineDeltaTime
    c[(base + 8, "float")] = inv_delta  # EngineInvDeltaTime
    c[(base + 12, "float")] = eng_time  # EngineTime
    c[(base + 16, "float")] = eng_time  # EngineRealTime
    c[(base + 20, "int")] = 3           # QualityLevel = Cinematic/High
    # Buffer 1: SystemParameters (32..95, 64 bytes)
    c[(base + 32, "float")] = time_since_rendered
    c[(base + 36, "float")] = lod_distance
    c[(base + 40, "float")] = lod_fraction
    c[(base + 44, "float")] = sys_age
    c[(base + 48, "int")] = 0           # EngineExecutionState = Active
    c[(base + 52, "int")] = tick_count
    c[(base + 56, "int")] = 1           # EngineEmitterCount
    c[(base + 60, "int")] = 1           # EngineAliveEmitterCount
    c[(base + 64, "int")] = 0           # SignificanceIndex
    c[(base + 68, "int")] = random_seed # System RandomSeed
    c[(base + 72, "int")] = 0           # CurrentTimeStep
    c[(base + 76, "int")] = 1           # NumTimeSteps
    c[(base + 80, "float")] = 1.0       # TimeStepFraction
    c[(base + 84, "int")] = 0           # NumParticles / FixedTickDelta
    # Buffer 2: OwnerParameters (96..607, 512 bytes)
    c.update(_identity_matrix_constants(base + 96, owner_pos))      # SystemLocalToWorld
    c.update(_identity_matrix_constants(base + 160, neg_pos))       # SystemWorldToLocal
    c.update(_transposed_matrix_constants(base + 224, owner_pos))   # SystemLocalToWorldTransposed
    c.update(_transposed_matrix_constants(base + 288, neg_pos))     # SystemWorldToLocalTransposed
    c.update(_identity_matrix_constants(base + 352, owner_pos))     # SystemLocalToWorldNoScale
    c.update(_identity_matrix_constants(base + 416, neg_pos))       # SystemWorldToLocalNoScale
    for i, val in enumerate((0.0, 0.0, 0.0, 1.0)):
        c[(base + 480 + i * 4, "float")] = val  # Rotation
    for i, val in enumerate((ox, oy, oz)):
        c[(base + 496 + i * 4, "float")] = val  # Position
    for i, val in enumerate((vx, vy, vz)):
        c[(base + 512 + i * 4, "float")] = val  # Velocity
    for i, val in enumerate((1.0, 0.0, 0.0)):
        c[(base + 528 + i * 4, "float")] = val  # XAxis
    for i, val in enumerate((0.0, 1.0, 0.0)):
        c[(base + 544 + i * 4, "float")] = val  # YAxis
    for i, val in enumerate((0.0, 0.0, 1.0)):
        c[(base + 560 + i * 4, "float")] = val  # ZAxis
    for i, val in enumerate((1.0, 1.0, 1.0)):
        c[(base + 576 + i * 4, "float")] = val  # Scale
    for i in range(4):
        c[(base + 592 + i * 4, "float")] = 0.0  # EngineLWCTile (origin)
    # Buffer 3: EmitterParameters (608..639, 32 bytes)
    c[(base + 608, "int")] = existing_count
    c[(base + 612, "int")] = total_spawned
    c[(base + 616, "float")] = 1.0      # SpawnCountScale
    c[(base + 620, "float")] = emitter_age
    c[(base + 624, "int")] = random_seed
    c[(base + 628, "int")] = instance_seed
    return c


def _store_value(constants, vm_offset, type_path, value):
    """Write a scalar or vector value into the typed VM constant table."""
    spec = _PARAM_TYPES.get(type_path)
    if spec is None:
        return
    fmt, count, ir_type, _ = spec
    if count == 1:
        if ir_type == "bool":
            if isinstance(value, dict):
                constants[(vm_offset, "bool")] = operation("int_nonzero", value)
                constants[(vm_offset, "int")] = value
            else:
                constants[(vm_offset, "bool")] = bool(value)
                constants[(vm_offset, "int")] = -1 if value else 0
        elif ir_type == "int":
            constants[(vm_offset, "int")] = value if isinstance(value, dict) else int(value)
        else:
            constants[(vm_offset, "float")] = value if isinstance(value, dict) else float(value)
    else:
        if not isinstance(value, (list, tuple)) or len(value) != count:
            return
        for i, comp in enumerate(value):
            constants[(vm_offset + i * 4, "float")] = comp if isinstance(comp, dict) else float(comp)


def _build_constants(script, *, emitter, schedule, defaults, aliases, is_spawn,
                     instance_seed, emitter_tick, engine_time_origin,
                     owner_motion, lod_inputs, overrides, full_owner_transform=False):
    def inp(name):
        return {"input": name}
    delta = inp("delta_time")
    inv_delta = operation("div", 1.0, delta)
    elapsed = inp("elapsed")
    sys_age = operation("add", elapsed, delta)
    eng_time = operation("add", float(engine_time_origin), sys_age)
    prev_eng_time = operation("add", float(engine_time_origin), elapsed)

    moving = bool(owner_motion and not emitter["local_space"])
    cur_pos = [inp(f"owner_position_{a}") if moving else 0.0 for a in "xyz"]
    prev_pos = [inp(f"previous_owner_position_{a}") if moving else 0.0 for a in "xyz"]
    cur_vel = ([operation("div", operation("sub", c, p), delta) for c, p in zip(cur_pos, prev_pos, strict=True)]
               if moving else [0.0, 0.0, 0.0])

    shader_outputs = schedule.get("shader_output_bindings") or {}
    alias = schedule.get("emitter_alias")
    emitter_age_cur = sys_age
    emitter_age_prev = elapsed
    if alias and f"{alias}.Age" in shader_outputs:
        emitter_age_cur = shader_outputs[f"{alias}.Age"]["current"]
        emitter_age_prev = shader_outputs[f"{alias}.Age"]["previous"]

    tick_count = operation("int_add", int(emitter_tick), inp("dispatch_tick"))
    tsr = float(defaults.get("Engine.Owner.TimeSinceRendered", 0.0))
    lod_dist = (lod_inputs or {}).get("Engine.Owner.LODDistance", 0.0)
    lod_frac = (lod_inputs or {}).get("Engine.Owner.LODDistanceFraction", 0.0)

    block_fn = _owner_block_ue5 if script.get("owner_block_size", _OWNER_BLOCK_SIZE) == 640 else _owner_block
    constants = block_fn(
        0, delta=delta, inv_delta=inv_delta, eng_time=eng_time, sys_age=sys_age,
        emitter_age=emitter_age_cur, owner_pos=cur_pos, owner_vel=cur_vel,
        existing_count=inp("existing_count"), total_spawned=inp("total_spawned"),
        random_seed=int(emitter["random_seed"]), instance_seed=int(instance_seed),
        tick_count=tick_count, time_since_rendered=tsr,
        lod_distance=lod_dist, lod_fraction=lod_frac,
    )
    if full_owner_transform:
        if not moving or script['interpolated']:
            raise ValueError('Event space conversion requires a current world-space owner transform')
        owner_offset = 96 if script.get('owner_block_size', _OWNER_BLOCK_SIZE) == 640 else 80
        constants.update(_oriented_owner_matrices(owner_offset, cur_pos))
    if script["interpolated"]:
        constants.update(block_fn(
            script["block_stride"], delta=delta, inv_delta=inv_delta, eng_time=prev_eng_time,
            sys_age=elapsed, emitter_age=emitter_age_prev, owner_pos=prev_pos, owner_vel=cur_vel,
            existing_count=inp("existing_count"), total_spawned=inp("total_spawned"),
            random_seed=int(emitter["random_seed"]), instance_seed=int(instance_seed),
            tick_count=tick_count, time_since_rendered=tsr,
            lod_distance=lod_dist, lod_fraction=lod_frac,
        ))

    alias_set = set(aliases)
    if alias:
        alias_set.add(alias)
    cam_param = "NPC.NPC_EnvironmentalGlobals.CameraPosition"
    spawn_group_expr = inp("spawn_group") if schedule["kind"] in ("stateful_spawn", "distance_spawn") else 0

    for entry in script["param_entries"]:
        base = entry["base_name"]
        vm_off = entry["vm_offset"]
        tpath = entry["type_path"]
        is_prev = entry["is_prev"]
        timing = "previous" if is_prev else "current"
        spec = _PARAM_TYPES.get(tpath)
        if spec is None:
            continue
        _, count, _, suffixes = spec

        # 1. Built-in Niagara runtime parameters placed in ExternalParameterStore
        if base == "Engine.ExecutionCount":
            _store_value(constants, vm_off, tpath, inp("spawned_count") if is_spawn else inp("existing_count"))
            continue
        if base == "Engine.Emitter.TotalSpawnedParticles":
            _store_value(constants, vm_off, tpath, inp("total_spawned"))
            continue
        if base == "Engine.Emitter.InstanceSeed":
            _store_value(constants, vm_off, tpath, int(instance_seed))
            continue
        if base == "Engine.Emitter.RandomSeed":
            _store_value(constants, vm_off, tpath, int(emitter["random_seed"]))
            continue
        if base == "Engine.Emitter.SpawnCountScale":
            _store_value(constants, vm_off, tpath, 1.0)
            continue
        if base == "Engine.Owner.ExecutionState":
            _store_value(constants, vm_off, tpath, 0)
            continue
        if base == "Engine.Owner.Position":
            _store_value(constants, vm_off, tpath, prev_pos if is_prev else cur_pos)
            continue
        if base == "Engine.Owner.Velocity":
            _store_value(constants, vm_off, tpath, cur_vel)
            continue
        if base == "Engine.Time":
            _store_value(constants, vm_off, tpath, prev_eng_time if is_prev else eng_time)
            continue
        if base == "Engine.DeltaTime":
            _store_value(constants, vm_off, tpath, delta)
            continue
        if base == "Engine.InverseDeltaTime":
            _store_value(constants, vm_off, tpath, inv_delta)
            continue
        if base in ("Engine.Owner.LODDistance", "Engine.Owner.LODDistanceFraction", "Engine.Owner.TimeSinceRendered"):
            _store_value(constants, vm_off, tpath, 0.0)
            continue
        if base == "Engine.System.Age":
            _store_value(constants, vm_off, tpath, elapsed if is_prev else sys_age)
            continue

        # Emitter spawn-info parameters
        head, _, tail = base.partition(".")
        if head in alias_set:
            if tail == "SpawnInterval":
                _store_value(constants, vm_off, tpath, inp("spawn_interval") if is_spawn else 0.0)
                continue
            if tail == "InterpSpawnStartDt":
                _store_value(constants, vm_off, tpath, inp("spawn_start_dt") if is_spawn else 0.0)
                continue
            if tail == "SpawnGroup":
                _store_value(constants, vm_off, tpath, spawn_group_expr if is_spawn else 0)
                continue
            if tail == "SpawnCountScale":
                _store_value(constants, vm_off, tpath, 1.0)
                continue
            if tail == "InstanceSeed":
                _store_value(constants, vm_off, tpath, int(instance_seed))
                continue
            if tail == "RandomSeed":
                _store_value(constants, vm_off, tpath, int(emitter["random_seed"]))
                continue

        # 2. Live camera position collection parameter (unless explicitly overridden)
        if base == cam_param and cam_param not in (overrides or {}):
            _store_value(constants, vm_off, tpath, [inp(f"camera_position_{a}") for a in "xyz"])
            continue

        # 3. Dynamic System VM outputs (exact current & previous values)
        if count == 1:
            if base in shader_outputs:
                _store_value(constants, vm_off, tpath, shader_outputs[base][timing])
                continue
        else:
            lanes = [f"{base}.{s}" for s in suffixes]
            if any(lane in shader_outputs for lane in lanes):
                vals = []
                complete = True
                for i, lane in enumerate(lanes):
                    if lane in shader_outputs:
                        vals.append(shader_outputs[lane][timing])
                    elif lane in defaults:
                        vals.append(defaults[lane])
                    elif base in defaults and isinstance(defaults[base], (list, tuple)) and i < len(defaults[base]):
                        vals.append(defaults[base][i])
                    elif isinstance(entry["cooked_value"], list) and i < len(entry["cooked_value"]):
                        vals.append(entry["cooked_value"][i])
                    else:
                        complete = False
                        break
                if complete:
                    _store_value(constants, vm_off, tpath, vals)
                    continue

        # 4. System defaults / ExposedParameters / NPC collections / overrides
        if base in defaults:
            _store_value(constants, vm_off, tpath, defaults[base])
            continue
        if count > 1:
            lanes = [f"{base}.{s}" for s in suffixes]
            if all(lane in defaults for lane in lanes):
                _store_value(constants, vm_off, tpath, [defaults[lane] for lane in lanes])
                continue

        # 5. Cooked default bytes in ScriptExecutionParamStore.ParameterData
        # (rapid-iteration Constants.*, Local.*, and default emitter module params).
        if entry["cooked_value"] is not None:
            _store_value(constants, vm_off, tpath, entry["cooked_value"])

    return constants


def _resolve_external_interfaces(script, *, capture_export, capture_field, vector_fields_out,
                                 curves_source, fields_source, static_meshes_out,
                                 decode_curve_fn=decode_curve,
                                 decode_vf_interface_fn=decode_vector_field_interface,
                                 decode_array_float_fn=None):
    """Resolve only the data interfaces actually called by the script bytecode."""
    called = []
    seen = set()
    for inst in script["instructions"]:
        if inst["op"] == "external_func_call":
            key = (inst["functionName"], inst["owner"])
            if key not in seen:
                seen.add(key)
                called.append((inst["functionName"], inst["owner"], len(inst["inputs"]), len(inst["outputs"])))

    curves = {}
    ext_funcs = {}
    ext_sigs = {}

    for fn, owner, n_in, n_out in called:
        di_info = script["data_interfaces"].get(owner)
        static_functions = {'RandomTriCoord', 'GetTriPosition', 'GetTriNormal', 'GetTriTangents',
                            'GetTriColor', 'GetTriUV', 'GetTriPositionAndVelocityWS'}
        if fn in static_functions and di_info is not None:
            raw, meta = capture_export(di_info['export_index'])
            if meta.get('classPath') == '/Script/Niagara.NiagaraDataInterfaceStaticMesh':
                from .cue4parse_niagara import asset_path_from_ref
                if not isinstance(raw, dict):
                    raise ValueError('Static mesh sampling requires a decoded interface')
                props = raw.get('objectData', {}).get('Properties') or {}
                source_mode = str(props.get('SourceMode', 'Default')).split('::')[-1]
                section_filter = props.get('SectionFilter') or {}
                if (source_mode not in ('Default', 'DefaultMeshOnly') or props.get('Source') or
                        props.get('SourceComponent') or section_filter.get('AllowedMaterialSlots')):
                    raise ValueError('Unsupported static mesh sampling source or section filter')
                mesh = asset_path_from_ref(props.get('DefaultMesh'))
                if not mesh:
                    raise ValueError('Static mesh interface has no cooked default mesh')
                binding = 'static_' + hashlib.sha256(mesh.encode('utf-8')).hexdigest()[:12]
                static_meshes_out.setdefault(binding, {'asset': mesh})
                if fn == 'GetTriUV':
                    static_meshes_out[binding]['requires_uv'] = True
                if fn == 'GetTriTangents':
                    static_meshes_out[binding]['requires_tangents'] = True
                input_types = ['unused', 'int', 'float', 'float', 'float']
                if fn == 'RandomTriCoord' and (n_in, n_out) == (1, 4):
                    seed = int.from_bytes(hashlib.blake2s(owner.encode('utf-8'), digest_size=4).digest(), 'little') & 0x7fffffff
                    index = operation('int_add', {'input': 'id'}, operation('int_mul', {'input': 'dispatch_tick'}, 1000003))
                    random_args = [operation('preview_random', 1.0, index, (seed + i) & 0x7fffffff) for i in range(4)]
                    def random_tri(_args, component, slot=binding, random_args=random_args):
                        return {'op': 'static_random_tri', 'binding': slot, 'component': component, 'args': random_args}
                    ext_funcs[(fn, owner)] = (random_tri, ['unused'], ['int', 'float', 'float', 'float'])
                    ext_sigs[(fn, owner)] = (['unused'], ['int', 'float', 'float', 'float'])
                    continue
                lengths = {'GetTriPosition': 3, 'GetTriNormal': 3, 'GetTriTangents': 9,
                           'GetTriColor': 4, 'GetTriUV': 2, 'GetTriPositionAndVelocityWS': 6}
                expected_inputs = 6 if fn == 'GetTriUV' else 5
                if n_in != expected_inputs or n_out != lengths.get(fn):
                    raise ValueError(f'Unsupported static mesh {fn} signature')
                if fn == 'GetTriUV':
                    input_types.append('int')
                def mesh_sample(args, component, slot=binding, function=fn):
                    coords = args[1:5]
                    if function == 'GetTriColor':
                        return {'op': 'static_mesh_color', 'binding': slot, 'component': component, 'args': coords}
                    if function == 'GetTriUV' and args[5] != 0:
                        raise ValueError('Static mesh sampling currently supports UV channel zero')
                    if function == 'GetTriPositionAndVelocityWS':
                        if component < 3:
                            raise ValueError('World-space static mesh position requires a component transform')
                        return {'input': 'owner_velocity_' + 'xyz'[component - 3]}
                    fields = {'GetTriPosition': 'position', 'GetTriNormal': 'normal', 'GetTriUV': 'uv'}
                    if function == 'GetTriTangents':
                        field = ('tangent', 'binormal', 'normal')[component // 3]
                        axis = component % 3
                    else:
                        field, axis = fields[function], component
                    sample = {'op': 'skeletal_sample', 'binding': slot, 'field': field,
                              'component': 'xyz'[axis], 'args': [*coords, {'input': 'delta_time'}]}
                    if field == 'position':
                        return operation('mul', sample, (100.0, -100.0, 100.0)[axis])
                    if field == 'uv':
                        return operation('sub', 1.0, sample) if axis == 1 else sample
                    return operation('mul', sample, -1.0) if axis == 1 else sample
                ext_funcs[(fn, owner)] = (mesh_sample, input_types, ['float'] * n_out)
                ext_sigs[(fn, owner)] = (input_types, ['float'] * n_out)
                continue
        if fn in ('PerformCollisionQueryAsyncCPU', 'PerformCollisionQuerySyncCPU'):
            expected = (10, 12) if fn.endswith('AsyncCPU') else (9, 11)
            if di_info is None or (n_in, n_out) != expected:
                raise ValueError(f"Unsupported CPU collision query signature on {owner}")
            capture_export(di_info['export_index'], 'NiagaraDataInterfaceCollisionQuery')
            # Until a scene collision binding is available, preserve the
            # engine's no-hit result and explicitly report the approximation.
            values = ([-1] if fn.endswith('AsyncCPU') else []) + [False, False] + [0.0] * 8 + [0]
            output_types = (['int'] if fn.endswith('AsyncCPU') else []) + ['bool', 'bool'] + ['float'] * 8 + ['int']
            input_types = ['unused'] * n_in
            ext_funcs[(fn, owner)] = (lambda args, comp, result=values: result[comp], input_types, output_types)
            ext_sigs[(fn, owner)] = (input_types, output_types)
            continue
        if fn in _CURVE_FUNCTIONS:
            expected_cls, expected_ch = _CURVE_FUNCTIONS[fn]
            if di_info is None:
                raise ValueError(f"Unbound CPU curve interface {owner} for {fn}")
            raw, meta = capture_export(di_info["export_index"], expected_cls)
            table = decode_curve_fn(raw, meta)
            if table.get("channels", 1) != expected_ch:
                raise ValueError(f"CPU curve {owner} channel mismatch: expected {expected_ch}, got {table.get('channels')}")
            curves_source[f"{script['phase']}:{owner}"] = {
                "index": di_info["export_index"],
                "sha256": meta.get("sha256") if isinstance(meta, dict) else None,
                "channels": expected_ch,
            }
            if fn == "SampleCurve" and expected_ch == 1:
                curves[owner] = lambda arg, table=table: curve_expression(table, arg)
            else:
                def sample_multi(args, component, table=table, channels=expected_ch):
                    channel = {**table, "channels": 1, "samples": table["samples"][component::channels]}
                    return curve_expression(channel, args[0])
                ext_funcs[(fn, owner)] = (sample_multi, ["float"], ["float"] * expected_ch)
                ext_sigs[(fn, owner)] = (["float"], ["float"] * expected_ch)
            continue

        if fn in ("SampleField", "SampleVectorField", "GetVectorFieldTilingAxes",
                  "GetVectorFieldDimensions", "GetVectorFieldBounds"):
            if di_info is None:
                raise ValueError(f"Unbound CPU vector field interface {owner} for {fn}")
            raw, meta = capture_export(di_info["export_index"], "NiagaraDataInterfaceVectorField")
            interface = decode_vf_interface_fn(raw, meta)
            if not interface.get("field"):
                raise ValueError(f"CPU vector field interface {owner} has no static field asset")
            field, payload = decode_vector_field(*capture_field(interface["field"]))
            minimum, maximum = field["bounds_min"], field["bounds_max"]
            if len(minimum) != 3 or len(maximum) != 3 or any(b <= a for a, b in zip(minimum, maximum, strict=True)):
                raise ValueError(f"Invalid CPU vector field bounds for {owner}")
            field_slot = f"vf_{di_info['export_index']}"
            if field_slot not in vector_fields_out:
                vector_fields_out[field_slot] = {
                    "dimensions": field["dimensions"],
                    "tile": interface["tile"],
                    "values": base64.b64encode(payload).decode("ascii"),
                    "payload_sha256": field["payload_sha256"],
                }
                fields_source[field_slot] = {"field": field, "interface": interface}
            if fn in ("SampleField", "SampleVectorField"):
                def sample_vf(args, component, slot=field_slot, lo=minimum, hi=maximum):
                    coords = [operation("div", operation("sub", x, a), b - a)
                              for x, a, b in zip(args, lo, hi, strict=True)]
                    return {"op": "xyz"[component], "args": [{"op": "sample_vector_field", "field": slot, "args": coords}]}
                ext_funcs[(fn, owner)] = (sample_vf, ["float"] * 3, ["float"] * 3)
                ext_sigs[(fn, owner)] = (["float"] * 3, ["float"] * 3)
            elif fn == "GetVectorFieldTilingAxes":
                tile = [float(1.0 if t else 0.0) for t in interface["tile"]]
                ext_funcs[(fn, owner)] = (lambda args, comp, t=tile: t[comp], [], ["float"] * 3)
                ext_sigs[(fn, owner)] = ([], ["float"] * 3)
            elif fn == "GetVectorFieldDimensions":
                dims = [float(d) for d in field["dimensions"]]
                ext_funcs[(fn, owner)] = (lambda args, comp, d=dims: d[comp], [], ["float"] * 3)
                ext_sigs[(fn, owner)] = ([], ["float"] * 3)
            else:  # GetVectorFieldBounds
                bounds = [float(v) for v in (*minimum, *maximum)]
                ext_funcs[(fn, owner)] = (lambda args, comp, b=bounds: b[comp], [], ["float"] * 6)
                ext_sigs[(fn, owner)] = ([], ["float"] * 6)
            continue

        if fn in ("Get", "Length", "LastIndex") and di_info is not None:
            raw, meta = capture_export(di_info["export_index"])
            if meta.get("classPath") == "/Script/Niagara.NiagaraDataInterfaceArrayColor" and isinstance(raw, dict):
                colors = (raw.get('objectData', {}).get('Properties') or {}).get('ColorData') or []
                if (not isinstance(colors, list) or not colors or any(
                        not isinstance(color, dict) or any(
                            type(color.get(c)) not in (int, float) or not math.isfinite(color[c]) for c in 'RGBA')
                        for color in colors)):
                    raise ValueError(f"Unsupported or empty CPU color array {owner}")
                if fn == 'Get' and (n_in, n_out) == (1, 4):
                    def get_color(args, component, values=colors):
                        index = operation('int_max', 0, operation('int_min', args[0], len(values) - 1))
                        return {'op': 'lut_lookup', 'values': [float(v['RGBA'[component]]) for v in values], 'args': [index]}
                    ext_funcs[(fn, owner)] = (get_color, ['int'], ['float'] * 4)
                    ext_sigs[(fn, owner)] = (['int'], ['float'] * 4)
                elif fn in ('Length', 'LastIndex') and (n_in, n_out) == (0, 1):
                    value = len(colors) - (1 if fn == 'LastIndex' else 0)
                    ext_funcs[(fn, owner)] = (lambda args, comp, value=value: value, [], ['int'])
                    ext_sigs[(fn, owner)] = ([], ['int'])
                else:
                    raise ValueError(f"Unsupported CPU color array function signature for {fn}")
                continue
            if meta.get("classPath") == "/Script/Niagara.NiagaraDataInterfaceArrayFloat":
                if decode_array_float_fn is not None:
                    arr = decode_array_float_fn(raw, meta)
                else:
                    props = vm_properties(decode_properties(raw, meta)["properties"])
                    arr = props.get("FloatData", [])
                if not isinstance(arr, list) or not arr or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in arr):
                    raise ValueError(f"Unsupported or empty CPU float array {owner}")
                samples = [float(v) for v in arr]
                if fn == "Get":
                    def get_arr(args, comp, vals=samples):
                        clamped = operation("int_max", 0, operation("int_min", args[0], len(vals) - 1))
                        return {"op": "lut_lookup", "values": vals, "args": [clamped]}
                    ext_funcs[(fn, owner)] = (get_arr, ["int"], ["float"])
                    ext_sigs[(fn, owner)] = (["int"], ["float"])
                elif fn == "Length":
                    ext_funcs[(fn, owner)] = (lambda args, comp, n=len(samples): n, [], ["int"])
                    ext_sigs[(fn, owner)] = ([], ["int"])
                else:
                    ext_funcs[(fn, owner)] = (lambda args, comp, n=len(samples) - 1: n, [], ["int"])
                    ext_sigs[(fn, owner)] = ([], ["int"])
                continue

        if fn == "FastMatrixToQuaternion" and n_in == 16 and n_out == 4:
            def fast_mat_to_quat(args, comp):
                m00, m01, m02 = args[0], args[1], args[2]
                m10, m11, m12 = args[4], args[5], args[6]
                m20, m21, m22 = args[8], args[9], args[10]
                tr = operation("add", operation("add", m00, m11), m22)
                sq0 = operation("sqrt", operation("max", operation("add", tr, 1.0), 1e-12))
                s0 = operation("div", 0.5, sq0)
                q0 = (
                    operation("mul", operation("sub", m12, m21), s0),
                    operation("mul", operation("sub", m20, m02), s0),
                    operation("mul", operation("sub", m01, m10), s0),
                    operation("mul", 0.5, sq0),
                )
                sq1 = operation("sqrt", operation("max", operation("add", operation("sub", operation("sub", m00, m11), m22), 1.0), 1e-12))
                s1 = operation("div", 0.5, sq1)
                q1 = (
                    operation("mul", 0.5, sq1),
                    operation("mul", operation("add", m01, m10), s1),
                    operation("mul", operation("add", m02, m20), s1),
                    operation("mul", operation("sub", m12, m21), s1),
                )
                sq2 = operation("sqrt", operation("max", operation("add", operation("sub", operation("sub", m11, m22), m00), 1.0), 1e-12))
                s2 = operation("div", 0.5, sq2)
                q2 = (
                    operation("mul", operation("add", m10, m01), s2),
                    operation("mul", 0.5, sq2),
                    operation("mul", operation("add", m12, m21), s2),
                    operation("mul", operation("sub", m20, m02), s2),
                )
                sq3 = operation("sqrt", operation("max", operation("add", operation("sub", operation("sub", m22, m00), m11), 1.0), 1e-12))
                s3 = operation("div", 0.5, sq3)
                q3 = (
                    operation("mul", operation("add", m20, m02), s3),
                    operation("mul", operation("add", m21, m12), s3),
                    operation("mul", 0.5, sq3),
                    operation("mul", operation("sub", m01, m10), s3),
                )
                c0 = operation("gt", tr, 0.0)
                c1 = operation("bool_and", operation("gt", m00, m11), operation("gt", m00, m22))
                c2 = operation("gt", m11, m22)
                return operation(
                    "select", c0, q0[comp],
                    operation("select", c1, q1[comp], operation("select", c2, q2[comp], q3[comp])),
                )
            ext_funcs[(fn, owner)] = (fast_mat_to_quat, ["float"] * 16, ["float"] * 4)
            ext_sigs[(fn, owner)] = (["float"] * 16, ["float"] * 4)
            continue

        if fn == "FastPathDot4" and n_in == 8 and n_out == 1:
            def fast_dot4(args, _comp):
                terms = [operation("mul", args[i], args[i + 4]) for i in range(4)]
                return operation("add", operation("add", terms[0], terms[1]), operation("add", terms[2], terms[3]))
            ext_funcs[(fn, owner)] = (fast_dot4, ["float"] * 8, ["float"])
            ext_sigs[(fn, owner)] = (["float"] * 8, ["float"])
            continue

        if fn in ("GetCameraPropertiesCPU/GPU", "GetCameraProperties") and n_in == 0 and n_out == 12:
            def get_cam_props(_args, comp):
                if 0 <= comp < 3:
                    return {"input": "shader_camera_position_" + "xyz"[comp]}
                if 3 <= comp < 6:
                    return {"input": "shader_camera_forward_" + "xyz"[comp - 3]}
                fx, fy, fz = ({"input": "shader_camera_forward_" + a} for a in "xyz")
                rlen = operation("sqrt", operation("max", operation("add", operation("mul", fx, fx), operation("mul", fy, fy)), 1e-12))
                rx = operation("div", operation("sub", 0.0, fy), rlen)
                ry = operation("div", fx, rlen)
                if 9 <= comp < 12:
                    return (rx, ry, 0.0)[comp - 9]
                ux = operation("sub", 0.0, operation("mul", fz, ry))
                uy = operation("mul", fz, rx)
                uz = operation("sub", operation("mul", fx, ry), operation("mul", fy, rx))
                return (ux, uy, uz)[comp - 6]
            ext_funcs[(fn, owner)] = (get_cam_props, [], ["float"] * 12)
            ext_sigs[(fn, owner)] = ([], ["float"] * 12)
            continue

        raise ValueError(f"Unsupported CPU external function {fn} on {owner}")

    return curves, ext_funcs, ext_sigs


def _lower_phase(script, lanes, runtime_constants, curves, ext_funcs, ext_sigs, *,
                 schedule, is_spawn, instance_seed, event_write_lanes=None):
    def inp(name):
        return {"input": name}
    if is_spawn:
        if schedule["kind"] in ("stateful_spawn", "distance_spawn"):
            execution = operation("int_add", inp("spawn_index"), operation("int_mul", inp("spawn_group_offset"), -1))
        else:
            execution = inp("spawn_index")
    else:
        execution = inp("existing_index")

    seed_base = int(instance_seed)
    idx_expr = inp("spawn_index") if is_spawn else inp("existing_index")
    def random_value(offset):
        return operation("preview_random", 1.0, idx_expr, (seed_base + int(offset)) & 0x7fffffff)

    ids = (operation("int_add", inp("total_spawned"), inp("spawn_index")), 0) if script["has_persistent_ids"] else None

    report = dependencies(script, lanes, external_signatures=ext_sigs, persistent_ids=ids,
                          omit_event_writes=script["has_event_writes"],
                          event_write_lanes=event_write_lanes)
    required = {tuple(item[1:]) for entries in report.values() for item in entries if item[0] == "constant"}

    constants = dict(runtime_constants)
    raw_lit, lit_base = script["literals"], script["literal_base"]
    for offset, typ in sorted(required):
        if lit_base <= offset < lit_base + len(raw_lit):
            local = offset - lit_base
            if local % 4 or local + 4 > len(raw_lit):
                raise ValueError(f"Invalid CPU script literal address {offset}")
            word = struct.unpack_from("<i", raw_lit, local)[0]
            if typ == "float":
                val = struct.unpack_from("<f", raw_lit, local)[0]
                if not math.isfinite(val):
                    raise ValueError(f"Non-finite CPU script literal at {offset}")
            elif typ == "int":
                val = word
            elif typ == "bool":
                if word not in (0, -1):
                    raise ValueError(f"Invalid CPU script boolean literal {word} at {offset}")
                val = word != 0
            else:
                raise ValueError(f"Unsupported CPU script literal type {typ}")
            constants[(offset, typ)] = val
        elif (offset, typ) not in constants:
            # Fail closed with diagnostic context about which parameter/offset is missing.
            matching = [e["name"] for e in script["param_entries"] if e["vm_offset"] <= offset < e["vm_offset"] + 16]
            hint = f" ({', '.join(matching)})" if matching else ""
            raise VectorVMLoweringError(f"Missing CPU {script['phase']} runtime constant {(offset, typ)}{hint}")

    return lower(
        script, lanes, constants, curves,
        execution_index=execution, random_value=random_value,
        math_mode="safe", external_functions=ext_funcs, persistent_ids=ids,
        omit_event_writes=script["has_event_writes"],
        event_write_lanes=event_write_lanes,
    )


def _location_event_layout(generators, event_name=None, dataset=1):
    """Verify the cooked standard location-event layout before capturing it."""
    from .cue4parse_niagara import decode_dataset_compiled_data

    matches = [item for item in generators if item.get('ID') == event_name] if event_name else generators
    if len(matches) != 1 or matches[0].get("ID") not in {"LocationEvent", "DeathEvent"}:
        raise ValueError("Expected one supported particle event generator")
    generator = matches[0]
    compiled = decode_dataset_compiled_data(generator.get("DataSetCompiledData"), dataset)
    prefixes = {
        "Vector1Position": "Event.Position", "Vector2Velocity": "Event.Velocity",
        "Vector3Acceleration": "Event.Acceleration", "NiagaraIDParticleID": "Event.ParticleID",
        "Float1NormalizedAge": "Event.NormalizedAge", "Float2RandomNormalizedFloat": "Event.Random",
        "Float3DistanceTraveled": "Event.DistanceTraveled", "LinearColorParticleColor": "Event.Color",
        "BooleanLocalSpace": "Event.LocalSpace",
    }
    lanes = {}
    for key, name in compiled.items():
        head, dot, component = name.partition('.')
        prefix = head.split('_', 1)[0]
        if prefix not in prefixes:
            raise ValueError("Unsupported LocationEvent field " + name)
        base = prefixes[prefix]
        suffix = ('.' + component.upper() if base in ('Event.Position', 'Event.Velocity', 'Event.Acceleration', 'Event.Color')
                  else '.' + component if dot else '')
        lanes[key] = base + suffix
    expected_floats = {f'Event.{name}.{axis}' for name in ('Position', 'Velocity', 'Acceleration') for axis in 'XYZ'}
    expected_floats |= {'Event.NormalizedAge', 'Event.Random', 'Event.DistanceTraveled'}
    expected_floats |= {f'Event.Color.{axis}' for axis in 'RGBA'}
    expected_ints = {'Event.ParticleID.Index', 'Event.ParticleID.AcquireTag', 'Event.LocalSpace'}
    if ({name for key, name in lanes.items() if key[1] == 'float'} != expected_floats or
        {name for key, name in lanes.items() if key[1] == 'int32'} != expected_ints or
        len(lanes) != len(expected_floats) + len(expected_ints)):
        raise ValueError("Unsupported LocationEvent payload layout")
    limit = generator.get("MaxEventsPerFrame", 64)
    if type(limit) is not int or limit < 1:
        raise ValueError("Unsupported LocationEvent generator limit")
    return lanes, limit


def _binding_name(decoded, key):
    binding = decoded["bindings"][key]
    if binding["exists_on_source"] is False:
        return None
    name = binding["attribute"]
    if not name.startswith(("Particles.", "Initial.")):
        raise ValueError(f"{key} uses an unsupported namespace: {name}")
    return name.removeprefix("Particles.")


def _has_attr(lane_names, name):
    return bool(name and (name in lane_names or f"{name}.x" in lane_names or f"{name}.r" in lane_names))


def _lower_light_renderer(decoded, lane_names, prefix, attrs, derived):
    if decoded["unsupported"]:
        raise ValueError("Light renderer requires further decoding: " + ", ".join(decoded["unsupported"]))
    settings = decoded["settings"]
    omissions = []
    original = {}

    def write(name, kind, value):
        if name not in attrs:
            attrs[name] = kind
            derived.append(assign(name, value))

    pos_name = _binding_name(decoded, "Position")
    if pos_name and all(f"{pos_name}.{a}" in lane_names for a in "xyz"):
        pos = operation("combine", *(operation("mul", attribute(lane_names[f"{pos_name}.{a}"]), f)
                                     for a, f in zip("xyz", (0.01, -0.01, 0.01), strict=True)))
    else:
        pos = [0.0, 0.0, 0.0]
    write("position", "FLOAT_VECTOR", pos)

    col_name = _binding_name(decoded, "Color")
    if col_name and all(f"{col_name}.{c}" in lane_names for c in "rgba"):
        rgba = [attribute(lane_names[f"{col_name}.{c}"]) for c in "rgba"]
    else:
        rgba = [1.0, 1.0, 1.0, 1.0]
    if settings.get("bAlphaScalesBrightness"):
        rgba[:3] = [operation("mul", c, rgba[3]) for c in rgba[:3]]
    color_add = settings.get("ColorAdd", [0.0, 0.0, 0.0])
    if any(color_add):
        rgba[:3] = [operation("add", c, float(add_c)) for c, add_c in zip(rgba[:3], color_add, strict=True)]
    color_attr = prefix + "light_color"
    write(color_attr, "FLOAT_COLOR", operation("combine_color", *rgba))

    radius_scale = float(settings.get("RadiusScale", 1.0))
    rad_name = _binding_name(decoded, "Radius")
    if rad_name and rad_name in lane_names:
        radius_expr = operation("mul", attribute(lane_names[rad_name]), 0.01 * radius_scale)
    else:
        # Stock UE 4.27 default Particles.LightRadius = 100 cm = 1.0 m.
        radius_expr = radius_scale

    enabled_name = _binding_name(decoded, "LightRenderingEnabled")
    if enabled_name and enabled_name in lane_names:
        radius_expr = operation("select", operation("int_nonzero", attribute(lane_names[enabled_name])), radius_expr, 0.0)
    if "RendererVisibilityTag" in decoded["bindings"]:
        vis_name = _binding_name(decoded, "RendererVisibilityTag")
        if vis_name and vis_name in lane_names:
            radius_expr = operation(
                "select",
                operation("int_eq", attribute(lane_names[vis_name]), int(settings["RendererVisibility"])),
                radius_expr, 0.0,
            )

    radius_attr = prefix + "light_radius"
    write(radius_attr, "FLOAT", radius_expr)

    inverse_squared = bool(settings.get("bUseInverseSquaredFalloff", True))
    exponent = float(settings.get("DefaultExponent", 1.0))
    if not math.isfinite(exponent) or exponent <= 0:
        exponent = 1.0
    exp_name = _binding_name(decoded, "LightExponent")
    if not inverse_squared and exp_name and exp_name in lane_names:
        omissions.append("Per-particle LightExponent uses DefaultExponent in Cycles point light preview")
    if settings.get("bAffectsVolumetricLighting"):
        omissions.append("Niagara volumetric lighting flag is omitted in Cycles point light preview")
    if settings.get("bAffectsTranslucency"):
        omissions.append("Niagara light translucency flag is omitted")
    omissions.append("Cycles point lights use a preview power scale and Niagara radial falloff")

    original.update(radius_scale=radius_scale, inverse_squared=inverse_squared, falloff_exponent=exponent)
    descriptor = {
        "kind": "light",
        "color_attribute": color_attr,
        "radius_attribute": radius_attr,
        "inverse_squared": inverse_squared,
        "falloff_exponent": exponent,
    }
    return descriptor, original, omissions


def _lower_ribbon_renderer(decoded, lane_names, prefix, attrs, derived, *, resources, bundled, asset_ref, resource_name):
    if decoded["unsupported"]:
        raise ValueError("Ribbon renderer requires further decoding: " + ", ".join(decoded["unsupported"]))
    settings = decoded["settings"]
    omissions = [
        "Ribbon smooth-transition UV edges and Unreal automatic tessellation are approximated",
    ]
    original = {}

    def write(name, kind, value):
        if name not in attrs:
            attrs[name] = kind
            derived.append(assign(name, value))

    pos_name = _binding_name(decoded, "Position")
    if pos_name and all(f"{pos_name}.{a}" in lane_names for a in "xyz"):
        pos = operation("combine", *(operation("mul", attribute(lane_names[f"{pos_name}.{a}"]), f)
                                     for a, f in zip("xyz", (0.01, -0.01, 0.01), strict=True)))
    else:
        pos = [0.0, 0.0, 0.0]
    write("position", "FLOAT_VECTOR", pos)

    col_name = _binding_name(decoded, "Color")
    if col_name and all(f"{col_name}.{c}" in lane_names for c in "rgba"):
        rgba = [attribute(lane_names[f"{col_name}.{c}"]) for c in "rgba"]
    else:
        rgba = [1.0, 1.0, 1.0, 1.0]
    color_attr = prefix + "ribbon_color"
    write(color_attr, "FLOAT_COLOR", operation("combine_color", *rgba))

    width_name = _binding_name(decoded, "RibbonWidth")
    if width_name and width_name in lane_names:
        width_expr = operation("mul", attribute(lane_names[width_name]), 0.01)
    else:
        width_expr = 0.01  # Stock UE 4.27 default Particles.RibbonWidth = 1 cm = 0.01 m.
    width_attr = prefix + "ribbon_width"
    write(width_attr, "FLOAT", width_expr)

    link_name = _binding_name(decoded, "RibbonLinkOrder")
    age_name = _binding_name(decoded, "NormalizedAge")
    if link_name and link_name in lane_names:
        sort_attr = lane_names[link_name]
    elif age_name and age_name in lane_names:
        sort_attr = lane_names[age_name]
    else:
        raise ValueError("Ribbon renderer requires a cooked RibbonLinkOrder or NormalizedAge attribute")

    descriptor = {
        "kind": "ribbon",
        "color_attribute": color_attr,
        "width_attribute": width_attr,
        "sort_attribute": sort_attr,
    }
    if settings["Shape"].split("::")[-1] == "Tube":
        descriptor.update(shape="tube", tube_subdivisions=settings["TubeSubdivisions"])
    else:
        descriptor["width_segments"] = settings["WidthSegmentationCount"]

    rid_name = _binding_name(decoded, "RibbonId")
    if rid_name:
        if f"{rid_name}.Index" in lane_names and f"{rid_name}.AcquireTag" in lane_names:
            descriptor["group_attribute"] = lane_names[f"{rid_name}.Index"]
            descriptor["group_acquire_tag_attribute"] = lane_names[f"{rid_name}.AcquireTag"]
        elif rid_name in lane_names:
            descriptor["group_attribute"] = lane_names[rid_name]

    twist_name = _binding_name(decoded, "RibbonTwist")
    if twist_name and twist_name in lane_names:
        twist_attr = prefix + "ribbon_twist"
        write(twist_attr, "FLOAT", operation("mul", attribute(lane_names[twist_name]), -1.0))
        descriptor["twist_attribute"] = twist_attr

    uv0 = settings.get("UV0Settings") or {}
    dist_mode = (uv0.get("DistributionMode") or "").split("::")[-1]
    if dist_mode == "TiledOverRibbonLength":
        tiling = float(uv0.get("TilingLength", 100.0)) * 0.01
        if math.isfinite(tiling) and tiling > 0:
            descriptor["uv_mode"] = "tiled"
            descriptor["uv_tiling_distance"] = tiling
        else:
            descriptor["uv_mode"] = "segments"
    elif dist_mode == "ScaledUsingRibbonLength":
        descriptor["uv_mode"] = "length"
    else:
        descriptor["uv_mode"] = "segments"

    mat_path = asset_ref(decoded["references"].get("Material"))
    if mat_path:
        original["material"] = mat_path
        mapped = resource_name(resources, bundled, "materials", mat_path)
        if mapped:
            descriptor["material"] = mapped
        else:
            omissions.append(f"Unreal material {mat_path}")

    return descriptor, original, omissions


def compile_cpu_emitter(
    owner, emitter, spawn_script, update_script, decoded_renderers, schedule, defaults, *,
    capture_export, capture_field, resources, bundled, aliases,
    renderer_variants_fn, schedule_inputs_fn, asset_ref_fn, resource_name_fn,
    instance_seed=0, emitter_tick=0, engine_time_origin=0.0,
    owner_motion=False, lod_inputs=None, overrides=None,
    decode_curve_fn=decode_curve,
    decode_vf_interface_fn=decode_vector_field_interface,
    decode_array_float_fn=None,
    event_binding=None, event_output_name=None,
):
    """Compile a generic cooked UE 4.26-5.5 CPU Niagara emitter."""
    if emitter.get("has_event_handlers") and event_binding is None:
        raise ValueError("CPU event-handler emitters are not supported")
    if spawn_script["lanes"] != update_script["lanes"]:
        raise ValueError("CPU spawn and update particle dataset layouts differ")

    lanes = spawn_script["lanes"]
    lane_names = spawn_script["lane_names"]
    vector_fields = {}
    static_meshes = {}
    curves_source, fields_source = {}, {}

    spawn_curves, spawn_ext, spawn_sigs = _resolve_external_interfaces(
        spawn_script, capture_export=capture_export, capture_field=capture_field,
        vector_fields_out=vector_fields, curves_source=curves_source, fields_source=fields_source,
        static_meshes_out=static_meshes,
        decode_curve_fn=decode_curve_fn, decode_vf_interface_fn=decode_vf_interface_fn,
        decode_array_float_fn=decode_array_float_fn,
    )
    update_curves, update_ext, update_sigs = _resolve_external_interfaces(
        update_script, capture_export=capture_export, capture_field=capture_field,
        vector_fields_out=vector_fields, curves_source=curves_source, fields_source=fields_source,
        static_meshes_out=static_meshes,
        decode_curve_fn=decode_curve_fn, decode_vf_interface_fn=decode_vf_interface_fn,
        decode_array_float_fn=decode_array_float_fn,
    )

    spawn_consts = _build_constants(
        spawn_script, emitter=emitter, schedule=schedule, defaults=defaults, aliases=aliases,
        is_spawn=True, instance_seed=instance_seed, emitter_tick=emitter_tick,
        engine_time_origin=engine_time_origin, owner_motion=owner_motion,
        lod_inputs=lod_inputs, overrides=overrides,
    )
    update_consts = _build_constants(
        update_script, emitter=emitter, schedule=schedule, defaults=defaults, aliases=aliases,
        is_spawn=False, instance_seed=instance_seed, emitter_tick=emitter_tick,
        engine_time_origin=engine_time_origin, owner_motion=owner_motion,
        lod_inputs=lod_inputs, overrides=overrides,
    )

    event_layouts = None
    if spawn_script["has_event_writes"] and update_script["has_event_writes"]:
        try:
            if event_output_name is None:
                generators = emitter.get("spawn_event_generators", [])
                if len(generators) != 1:
                    raise ValueError("Multiple event generators require a selected event")
                event_output_name = generators[0]['ID']
            datasets = []
            for script in (spawn_script, update_script):
                names = script.get('event_write_datasets', [])
                if names.count(event_output_name) != 1:
                    raise ValueError("Cannot identify event dataset index")
                datasets.append(names.index(event_output_name) + 1)
            spawn_event_layout, spawn_limit = _location_event_layout(emitter.get("spawn_event_generators", []), event_output_name, datasets[0])
            update_event_layout, update_limit = _location_event_layout(emitter.get("update_event_generators", []), event_output_name, datasets[1])
            if (set(spawn_event_layout.values()) != set(update_event_layout.values()) or spawn_limit != update_limit):
                raise ValueError("LocationEvent generator layouts differ between phases")
            event_layouts = (spawn_event_layout, update_event_layout, spawn_limit)
        except (ValueError, KeyError, TypeError):
            pass

    def lower_phases(layouts):
        return (
            _lower_phase(spawn_script, lanes, spawn_consts, spawn_curves, spawn_ext, spawn_sigs,
                         schedule=schedule, is_spawn=True, instance_seed=instance_seed,
                         event_write_lanes=layouts[0] if layouts else None),
            _lower_phase(update_script, lanes, update_consts, update_curves, update_ext, update_sigs,
                         schedule=schedule, is_spawn=False, instance_seed=instance_seed,
                         event_write_lanes=layouts[1] if layouts else None),
        )
    if event_layouts:
        try:
            spawn_lowered, update_lowered = lower_phases(event_layouts)
        except (ValueError, KeyError, TypeError):
            event_layouts = None
            spawn_lowered, update_lowered = lower_phases(None)
    else:
        spawn_lowered, update_lowered = lower_phases(None)

    event_lowered = None
    every_particle_lowered = None
    if event_binding is not None:
        event_script = event_binding['script']
        event_lanes = {**lanes, **event_binding['lanes']}
        event_curves, event_ext, event_sigs = _resolve_external_interfaces(
            event_script, capture_export=capture_export, capture_field=capture_field,
            vector_fields_out=vector_fields, curves_source=curves_source, fields_source=fields_source,
            static_meshes_out=static_meshes,
            decode_curve_fn=decode_curve_fn, decode_vf_interface_fn=decode_vf_interface_fn,
            decode_array_float_fn=decode_array_float_fn,
        )
        event_consts = _build_constants(
            event_script, emitter=emitter, schedule=schedule, defaults=defaults, aliases=aliases,
            is_spawn=True, instance_seed=instance_seed, emitter_tick=emitter_tick,
            engine_time_origin=engine_time_origin, owner_motion=owner_motion,
            lod_inputs=lod_inputs, overrides=overrides,
            full_owner_transform=event_binding.get('space_mismatch', False),
        )
        event_lowered = _lower_phase(
            event_script, event_lanes, event_consts, event_curves, event_ext, event_sigs,
            schedule=schedule, is_spawn=True, instance_seed=instance_seed,
        )
        if event_binding['mode'] == 'every_particle':
            update_event_consts = _build_constants(
                event_script, emitter=emitter, schedule=schedule, defaults=defaults, aliases=aliases,
                is_spawn=False, instance_seed=instance_seed, emitter_tick=emitter_tick,
                engine_time_origin=engine_time_origin, owner_motion=owner_motion,
                lod_inputs=lod_inputs, overrides=overrides,
                full_owner_transform=event_binding.get('space_mismatch', False),
            )
            every_particle_lowered = _lower_phase(
                event_script, event_lanes, update_event_consts, event_curves, event_ext, event_sigs,
                schedule=schedule, is_spawn=False, instance_seed=instance_seed,
            )

    attrs = {name: ("FLOAT" if key[1] == "float" else "INT") for key, name in lanes.items()}
    attrs["niagara__alive"] = "BOOLEAN"

    sprite_mesh_variants = []
    light_ribbon_renderers = []
    renderer_originals = []
    omissions = ["CPU particle VM uses preview randomness"]
    if ((spawn_script["has_event_writes"] or update_script["has_event_writes"]) and
            (not event_layouts or len(spawn_script.get('event_write_datasets', [])) > 1 or
             len(update_script.get('event_write_datasets', [])) > 1)):
        omissions.append("CPU particle event output omitted")
    if event_binding is not None and 'min_spawn_number' in event_binding:
        omissions.append("CPU event spawn counts use preview randomness")
    if static_meshes:
        omissions.append("Static mesh sampling uses the cooked default mesh and approximates source motion")
    if event_binding is not None and event_binding.get('space_mismatch'):
        omissions.append('Event space conversion is approximate for differently transformed emitters')
    if any(inst['op'] == 'external_func_call' and inst['functionName'] in
           ('PerformCollisionQueryAsyncCPU', 'PerformCollisionQuerySyncCPU')
           for script in (spawn_script, update_script) for inst in script['instructions']):
        omissions.append("CPU scene collision queries omitted")
    if spawn_script["has_persistent_ids"] or update_script["has_persistent_ids"]:
        omissions.append("Persistent IDs use monotonic preview values; Unreal ID recycling is omitted")

    dataset_names = set(lane_names.keys())
    for renderer in decoded_renderers:
        if renderer["kind"] in ("sprite", "mesh"):
            variants = renderer_variants_fn(
                renderer, dataset_names, resources, bundled,
                shader_outputs=schedule.get("shader_output_bindings"),
                defaults=defaults, emitter_aliases=aliases,
            )
            sprite_mesh_variants.extend(variants)
        elif renderer["kind"] in ("light", "ribbon"):
            light_ribbon_renderers.append(renderer)
        else:
            raise ValueError(f"Unsupported CPU renderer kind: {renderer['kind']}")

    normalized_renderers = []
    derived = []
    if sprite_mesh_variants:
        sm_specs = [item[0] for item in sprite_mesh_variants]
        sm_norm, sm_attrs, sm_derived = _renderer_fields(sm_specs, lane_names, sprite_rotation_degrees=True)
        normalized_renderers.extend(sm_norm)
        attrs.update(sm_attrs)
        derived.extend(sm_derived)
        renderer_originals.extend(item[1] for item in sprite_mesh_variants)
        omissions.extend(note for item in sprite_mesh_variants for note in item[2])

    total_renderers = len(normalized_renderers) + len(light_ribbon_renderers)
    for idx, renderer in enumerate(light_ribbon_renderers):
        prefix = f"niagara_r{len(normalized_renderers) + idx}_" if total_renderers > 1 else "niagara_"
        if renderer["kind"] == "light":
            desc, orig, notes = _lower_light_renderer(renderer, lane_names, prefix, attrs, derived)
        else:
            desc, orig, notes = _lower_ribbon_renderer(
                renderer, lane_names, prefix, attrs, derived,
                resources=resources, bundled=bundled, asset_ref=asset_ref_fn, resource_name=resource_name_fn,
            )
        normalized_renderers.append(desc)
        renderer_originals.append(orig)
        omissions.extend(notes)

    if not normalized_renderers:
        pos_expr = (
            operation("combine", *(operation("mul", attribute(lane_names[f"Position.{a}"]), f)
                                   for a, f in zip("xyz", (0.01, -0.01, 0.01), strict=True)))
            if all(f"Position.{a}" in lane_names for a in "xyz") else [0.0, 0.0, 0.0]
        )
        attrs["position"] = "FLOAT_VECTOR"
        derived.append(assign("position", pos_expr))
        normalized_renderers.append({"kind": "none"})

    # Ensure every particle attribute written in spawn or read in update exists.
    born = [assign(k, v) for k, v in spawn_lowered["outputs"].items()] + [assign("niagara__alive", spawn_lowered["alive"])]
    changed = [(k, v) for k, v in update_lowered["outputs"].items() if v != attribute(k)] + [
        ("niagara__alive", update_lowered["alive"]),
    ]
    pending_map = {name: "niagara_pending." + name for name, _ in changed}
    attrs.update({pending_map[name]: attrs[name] for name, _ in changed})
    step = [assign(pending_map[name], val) for name, val in changed]
    step.extend(assign(name, attribute(pending_map[name])) for name, _ in changed)

    sched = schedule_inputs_fn(schedule)
    count = sched.get("burst_count", 0)
    rate = sched.get("spawn_rate", 0.0)
    distance = sched.get("distance_spawn")
    stateful = sched.get("stateful_spawn")
    interpolated = bool(emitter["interpolated_spawning"])

    renderer_fields = (
        {"renderer": normalized_renderers[0]} if len(normalized_renderers) == 1
        else {"renderers": normalized_renderers}
    )
    compiled = {
        "name": owner,
        "burst_count": count,
        "burst_time": sched.get("burst_time", 0.0),
        "spawn_rate": rate,
        "spawn_rate_start": sched.get("spawn_rate_start", 0.0),
        "spawn_rate_stop": sched.get("spawn_rate_stop"),
        "attributes": attrs,
        "spawn": born + derived,
        "update": step + derived,
        "alive_attribute": "niagara__alive",
        "update_existing_only": True,
        "dispatch_inputs": True,
        "interpolated_burst_spawn": interpolated and bool(count),
        "interpolated_rate_spawn": interpolated and bool(rate),
        "advance_emitter_tick": True,
        **({"stateful_spawn": stateful} if stateful is not None else {}),
        **({"owner_motion": True} if sched.get("owner_motion") is True else {}),
        **({"distance_spawn": distance} if distance is not None else {}),
        **({"vector_fields": vector_fields} if vector_fields else {}),
        **({"sample_meshes": static_meshes} if static_meshes else {}),
        **({"location_events": {"source_event": event_output_name, "spawn": spawn_lowered['event'],
                                 "existing": update_lowered['event'], "max_events_per_tick": event_layouts[2]}}
           if event_layouts else {}),
        **({**({'location_event_source': event_binding['sources'][0]} if len(event_binding['sources']) == 1
               else {'location_event_sources': event_binding['sources']}),
            "location_event_handler": {"source_event": event_binding['source_event'],
                                       "max_events_per_tick": event_binding['limit'],
                                       "spawn_per_event": event_binding['spawn_number'],
                                       **({'min_spawn_per_event': event_binding['min_spawn_number']}
                                          if 'min_spawn_number' in event_binding else {}),
                                       "assignments": event_lowered['outputs'],
                                       "alive": event_lowered['alive'], "post_assignments": derived,
                                       **({'every_particle_assignments': every_particle_lowered['outputs'],
                                           'every_particle_alive': every_particle_lowered['alive']}
                                          if every_particle_lowered is not None else {})}}
           if event_lowered is not None else {}),
        **renderer_fields,
    }
    schedule_source = {k: v for k, v in schedule.items() if k not in {"stateful_spawn", "distance_spawn"}}
    source = {
        "kind": "cooked_vm",
        "emitter": owner,
        "aliases": aliases,
        "local_space": emitter["local_space"],
        "interpolated_spawning": interpolated,
        "schedule": schedule_source,
        "spawn_export_sha256": spawn_script["sha256"],
        "update_export_sha256": update_script["sha256"],
        "spawn_vm_sha256": spawn_script["vm_sha256"],
        "update_vm_sha256": update_script["vm_sha256"],
        "renderers": renderer_originals,
        "curves": curves_source,
    }
    if fields_source:
        source["vector_fields"] = fields_source
    return compiled, source, omissions
