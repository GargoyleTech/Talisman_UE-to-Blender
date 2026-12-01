"""Compile Rebirth CPU sprite and mesh emitters generically from cooked VM captures."""


from base64 import b64encode
import math
import struct
from . import rebirth_fog_probe
from .compact_program import compact_emitter
from .particle_vm import compile_particle_profile, curve_expression
from .gpu_emitter import (
    _renderer_material_resources, _renderer, apply_sprite_geometry_binding, verify_particle_layout,
)
from .emitter import build_emitter
from .renderer_fields import _renderer_fields
from .particle_vm_lower import VectorVMLoweringError
from .rebirth_particle_program import particle_slots
from .rebirth_renderer_geometry import mesh_preview_binding
from .rebirth_schedule import matrix_output_names, schedule_matrix_rows


_CURVE_OP = {
    1: "SampleCurve",
    2: "SampleVector2DCurve",
    3: "SampleVectorCurve",
    4: "SampleColorCurve",
}


_SPRITE_CLASS = "/Script/Niagara.NiagaraSpriteRendererProperties"


_MESH_CLASS = "/Script/Niagara.NiagaraMeshRendererProperties"


_RIBBON_CLASS = "/Script/Niagara.NiagaraRibbonRendererProperties"


def _field_callback(field, slot):
    def sample(args, component):
        coordinates = [{"op": "div", "args": [{"op": "sub", "args": [value, lo]}, hi - lo]}
                       for value, lo, hi in zip(args, field["bounds_min"], field["bounds_max"], strict=True)]
        vector = {"op": "sample_vector_field", "field": slot, "args": coordinates}
        return {"op": "xyz"[component], "args": [vector]}

    return sample


def _identity_owner_block(base):
    """Return stationary identity UE 4.27 + Rebirth LWC owner parameters starting at base."""
    values = {}
    for matrix_index in range(6):
        origin = base + matrix_index * 64
        for row in range(4):
            for col in range(4):
                values[(origin + row * 16 + col * 4, "float")] = float(row == col)
    vectors = (
        (0.0, 0.0, 0.0, 1.0),  # Rotation
        (0.0, 0.0, 0.0, 0.0),  # Position
        (0.0, 0.0, 0.0, 0.0),  # Velocity
        (1.0, 0.0, 0.0, 0.0),  # SystemXAxis
        (0.0, 1.0, 0.0, 0.0),  # SystemYAxis
        (0.0, 0.0, 1.0, 0.0),  # SystemZAxis
        (1.0, 1.0, 1.0, 0.0),  # Scale
        (0.0, 0.0, 0.0, 0.0),  # LWCTile
    )
    for vec_index, vec in enumerate(vectors):
        origin = base + 384 + vec_index * 16
        for lane, val in enumerate(vec):
            values[(origin + lane * 4, "float")] = val
    return values


def cpu_shader_outputs(name, scripts, system_outputs):
    """Return system VM float/matrix outputs consumed by the CPU spawn or update store."""
    outputs = {}
    for vm in scripts:
        for var in vm.get("store", {}).get("variables", ()):
            if var.get("offset_kind") != "parameter_data_byte_offset":
                continue
            raw_name = var["name"].removeprefix("PREV_")
            if raw_name == name + ".DistanceTraveled" and system_outputs.get(raw_name) == "float":
                outputs[raw_name] = None
            elif raw_name == name + ".Vfx.Component World Matrix" and var["type"] == "float32x4x4":
                lanes = tuple(lane for row in matrix_output_names(raw_name) for lane in row)
                if all(system_outputs.get(lane) == "float" for lane in lanes):
                    for lane in lanes:
                        outputs[lane] = None
            elif raw_name.startswith(name + ".") and var["type"] == "float32" and system_outputs.get(raw_name) == "float":
                outputs[raw_name] = None
    return tuple(outputs)


def _runtime_parameters(name, vm, *, is_spawn, seed, schedule, moving_owner=False, user_defaults=None,
                        user_overrides=None, live_user_params=None):
    """Build the runtime parameter map for one CPU particle VM phase."""
    def inp(key):
        return {"input": key}

    store = vm.get("store", {})
    literal_base = store.get("literal_base")
    external_size = store.get("external_size", 0)
    bank = bytes.fromhex(store.get("initial_parameter_data_hex", ""))
    if not isinstance(literal_base, int) or literal_base < 624:
        raise VectorVMLoweringError(f"{name}: unsupported CPU particle VM literal base")

    age_state = schedule.get("stateful_spawn", {}).get("state", {}).get(name + ".Age")
    emitter_age = age_state["next"] if isinstance(age_state, dict) and "next" in age_state else {
        "op": "add", "args": [inp("elapsed"), inp("delta_time")],
    }
    owner_cur = _identity_owner_block(80)
    if moving_owner:
        for i, axis in enumerate("xyz"):
            owner_cur[(80 + 48 + i * 4, "float")] = inp("owner_position_" + axis)
            owner_cur[(80 + 384 + 16 + i * 4, "float")] = inp("owner_position_" + axis)
            owner_cur[(80 + 384 + 32 + i * 4, "float")] = {
                "op": "div", "args": [{"op": "sub", "args": [inp("owner_position_" + axis), inp("previous_owner_position_" + axis)]}, inp("delta_time")],
            }
    system_age = {"op": "add", "args": [inp("elapsed"), inp("delta_time")]}
    runtime = {
        (0, "float"): inp("delta_time"),
        (4, "float"): {"op": "div", "args": [1.0, inp("delta_time")]},
        (8, "float"): emitter_age,
        (12, "float"): inp("elapsed"),
        (16, "int"): 3,
        (20, "int"): inp("dispatch_tick"),
        (32, "float"): 0.0,
        (36, "float"): 0.0,
        (40, "float"): 0.0,
        (44, "float"): system_age,
        (48, "int"): 0,
        (52, "int"): inp("dispatch_tick"),
        (56, "int"): 1,
        (60, "int"): 1,
        (64, "int"): 0,
        (592, "int"): inp("existing_count"),
        (596, "int"): inp("total_spawned"),
        (600, "float"): 1.0,
        (604, "float"): emitter_age,
        (608, "int"): seed,
        (612, "int"): seed,
        (616, "int"): seed,
        **owner_cur,
    }
    has_prev_block = is_spawn and literal_base == 1248 + len(bank)
    if has_prev_block:
        prev_fixed = 624 + external_size
        runtime[(prev_fixed + 0, "float")] = inp("delta_time")
        runtime[(prev_fixed + 4, "float")] = {"op": "div", "args": [1.0, inp("delta_time")]}
        runtime[(prev_fixed + 8, "float")] = inp("elapsed")
        runtime[(prev_fixed + 12, "float")] = inp("spawn_interval")
        runtime[(prev_fixed + 16, "float")] = inp("spawn_start_dt")
        runtime[(prev_fixed + 32, "float")] = 0.0
        runtime[(prev_fixed + 36, "float")] = 0.0
        runtime[(prev_fixed + 40, "float")] = 0.0
        runtime[(prev_fixed + 44, "float")] = inp("elapsed")
        runtime[(prev_fixed + 48, "int")] = 0
        runtime[(prev_fixed + 52, "int")] = inp("dispatch_tick")
        runtime[(prev_fixed + 56, "int")] = 1
        runtime[(prev_fixed + 60, "int")] = 1
        runtime[(prev_fixed + 64, "int")] = 0
        runtime[(prev_fixed + 600, "float")] = 1.0
        runtime[(prev_fixed + 604, "float")] = inp("elapsed")
        owner_prev = _identity_owner_block(prev_fixed + 80)
        if moving_owner:
            for i, axis in enumerate("xyz"):
                owner_prev[(prev_fixed + 80 + 48 + i * 4, "float")] = inp("previous_owner_position_" + axis)
                owner_prev[(prev_fixed + 80 + 384 + 16 + i * 4, "float")] = inp("previous_owner_position_" + axis)
        runtime.update(owner_prev)
    elif literal_base != 624 + len(bank):
        raise VectorVMLoweringError(f"{name}: unexpected CPU particle VM literal base {literal_base}")

    sys_outputs = schedule.get("shader_output_bindings", {})
    default_names = {key.casefold(): key for key in (user_defaults or {})}
    overrides = {key.casefold(): value for key, value in (user_overrides or {}).items()}
    for var in store.get("variables", ()):
        if var.get("offset_kind") != "parameter_data_byte_offset":
            continue
        vname = var["name"]
        is_prev = vname.startswith("PREV_")
        phase = "previous" if is_prev else "current"
        bare = vname.removeprefix("PREV_")
        vtype = var["type"]
        offset = var["offset"]
        abs_offset = (1248 + offset) if (has_prev_block and is_prev) else (624 + offset)

        if bare == name + ".SpawnInterval" and vtype == "float32":
            runtime[(abs_offset, "float")] = inp("spawn_interval")
            continue
        if bare == name + ".InterpSpawnStartDt" and vtype == "float32":
            runtime[(abs_offset, "float")] = inp("spawn_start_dt")
            continue
        if bare == name + ".SpawnGroup" and vtype == "int32":
            runtime[(abs_offset, "int")] = inp("spawn_group")
            continue
        if bare == "Engine.ExecutionCount" and vtype == "int32":
            runtime[(abs_offset, "int")] = inp("total_spawned") if is_spawn else inp("existing_count")
            continue
        if bare in sys_outputs and vtype == "float32":
            runtime[(abs_offset, "float")] = sys_outputs[bare][phase]
            continue
        if bare == name + ".Vfx.Component World Matrix" and vtype == "float32x4x4":
            lanes = tuple(lane for row in matrix_output_names(bare) for lane in row)
            if all(lane in sys_outputs for lane in lanes):
                rows = schedule_matrix_rows(schedule, bare, phase)
                for r in range(4):
                    for c in range(4):
                        runtime[(abs_offset + r * 16 + c * 4, "float")] = rows[r][c]
                continue

        # Fall back to the cooked default stored in initial_parameter_data_hex.
        is_user = live_user_params is not None and bare.casefold().startswith("user.")
        if vtype == "float32":
            val = overrides.get(bare.casefold())
            if type(val) is not float:
                val, = struct.unpack_from("<f", bank, offset)
            if not math.isfinite(val):
                raise VectorVMLoweringError(f"{name}: non-finite CPU store default for {vname}")
            if is_user:
                canon = default_names.get(bare.casefold(), bare)
                live_user_params.setdefault(canon, {"type": "FLOAT", "default": float(val)})
                runtime[(abs_offset, "float")] = inp("user_param:" + canon)
            else:
                runtime[(abs_offset, "float")] = val
        elif vtype in ("int32", "execution_state"):
            val = overrides.get(bare.casefold())
            if type(val) is not int:
                val, = struct.unpack_from("<i", bank, offset)
            if is_user:
                canon = default_names.get(bare.casefold(), bare)
                live_user_params.setdefault(canon, {"type": "INT", "default": int(val)})
                runtime[(abs_offset, "int")] = inp("user_param:" + canon)
            else:
                runtime[(abs_offset, "int")] = val
        elif vtype in ("float32x2", "float32x3", "float32x4", "float32x4x4"):
            count = {"float32x2": 2, "float32x3": 3, "float32x4": 4, "float32x4x4": 16}[vtype]
            vals = struct.unpack_from(f"<{count}f", bank, offset)
            matched_axes = None
            if count <= 4:
                for axes in ("xyzw", "rgba"):
                    components = [overrides.get(bare.casefold() + "." + axis) for axis in axes[:count]]
                    if all(type(value) is float for value in components):
                        vals = components
                        matched_axes = axes[:count].upper()
                        break
                if matched_axes is None:
                    for axes in ("rgba", "xyzw"):
                        if all((bare.casefold() + "." + axis) in default_names for axis in axes[:count]):
                            matched_axes = axes[:count].upper()
                            break
                    if matched_axes is None:
                        matched_axes = "XYZW"[:count]
            if not all(math.isfinite(v) for v in vals):
                raise VectorVMLoweringError(f"{name}: non-finite CPU store vector default for {vname}")
            for i, val in enumerate(vals):
                if is_user and count <= 4:
                    lane_key = f"{bare}.{matched_axes[i]}"
                    canon = default_names.get(lane_key.casefold(), lane_key)
                    live_user_params.setdefault(canon, {"type": "FLOAT", "default": float(val)})
                    runtime[(abs_offset + i * 4, "float")] = inp("user_param:" + canon)
                else:
                    runtime[(abs_offset + i * 4, "float")] = val
        else:
            raise VectorVMLoweringError(f"{name}: unsupported CPU store parameter type {vtype} for {vname}")
    return runtime


def _fast_matrix_to_quaternion(args, component):
    """Exact Shepperd's method converting a 4x4 row-major matrix (16 floats) to quaternion (x,y,z,w)."""
    def op(name, *a):
        return {"op": name, "args": list(a)}

    m00, m01, m02 = args[0], args[1], args[2]
    m10, m11, m12 = args[4], args[5], args[6]
    m20, m21, m22 = args[8], args[9], args[10]
    tr = op("add", op("add", m00, m11), m22)
    s0 = op("mul", op("sqrt", op("max", op("add", tr, 1.0), 1e-12)), 2.0)
    inv0 = op("div", 1.0, s0)
    q0 = (op("mul", op("sub", m12, m21), inv0), op("mul", op("sub", m20, m02), inv0),
          op("mul", op("sub", m01, m10), inv0), op("mul", 0.25, s0))
    s1 = op("mul", op("sqrt", op("max", op("sub", op("sub", op("add", 1.0, m00), m11), m22), 1e-12)), 2.0)
    inv1 = op("div", 1.0, s1)
    q1 = (op("mul", 0.25, s1), op("mul", op("add", m01, m10), inv1),
          op("mul", op("add", m20, m02), inv1), op("mul", op("sub", m12, m21), inv1))
    s2 = op("mul", op("sqrt", op("max", op("sub", op("sub", op("add", 1.0, m11), m00), m22), 1e-12)), 2.0)
    inv2 = op("div", 1.0, s2)
    q2 = (op("mul", op("add", m01, m10), inv2), op("mul", 0.25, s2),
          op("mul", op("add", m12, m21), inv2), op("mul", op("sub", m20, m02), inv2))
    s3 = op("mul", op("sqrt", op("max", op("sub", op("sub", op("add", 1.0, m22), m00), m11), 1e-12)), 2.0)
    inv3 = op("div", 1.0, s3)
    q3 = (op("mul", op("add", m20, m02), inv3), op("mul", op("add", m12, m21), inv3),
          op("mul", 0.25, s3), op("mul", op("sub", m01, m10), inv3))

    c0 = op("gt", tr, 0.0)
    c1 = op("bool_and", op("gt", m00, m11), op("gt", m00, m22))
    c2 = op("gt", m11, m22)
    return op("select", c0, q0[component],
              op("select", c1, q1[component],
                 op("select", c2, q2[component], q3[component])))


def compile_direct_cpu(name, scripts, entry, schedule, renderer_captures, *, label, seed, material=None,
                       moving_owner=False, user_defaults=None, user_overrides=None, phase_curves=(),
                       vector_fields=None, mesh_bounds_max=None):
    """Compile a Rebirth CPU particle emitter."""
    layout = entry["layout"]
    verify_particle_layout(name, entry["handle"], layout)
    if (len(scripts) != 2 or type(seed) is not int or not -(2**31) <= seed < 2**31
            or schedule.get("status") != "resolved" or schedule.get("kind") != "stateful_spawn"
            or not schedule.get("output_groups")):
        raise VectorVMLoweringError(f"{name}: unexpected CPU dataset or schedule")
    if not renderer_captures:
        raise VectorVMLoweringError(f"{name}: CPU emitter has no supported renderers")

    slots = particle_slots(layout)
    vector_fields = vector_fields or {}
    lanes = {(0, "float" if kind == "float" else "int32", idx): attr for (kind, idx), attr in slots.items()}

    local_index = {"op": "int_add", "args": [
        {"input": "spawn_index"}, {"op": "int_mul", "args": [{"input": "spawn_group_offset"}, -1]},
    ]}
    persistent_ids = ({"op": "int_add", "args": [{"input": "total_spawned"}, {"input": "spawn_index"}]}, 0)
    fog_probe = rebirth_fog_probe.uses_fog_probe(entry, scripts)

    program = {}
    live_user_params = {}
    for phase, vm, curves, is_spawn, execution in zip(
        ("spawn", "existing"), scripts, phase_curves or ({}, {}), (True, False),
        (local_index, {"input": "existing_index"}), strict=True,
    ):
        runtime = _runtime_parameters(name, vm, is_spawn=is_spawn, seed=seed, schedule=schedule,
                                      moving_owner=moving_owner, user_defaults=user_defaults,
                                      user_overrides=user_overrides, live_user_params=live_user_params)
        raw_len = len(bytes.fromhex(vm["literal_bytes_hex"]))
        profile = (vm["capture_sha256"], vm["bytecode_sha256"], vm["store"]["literal_base"], raw_len)

        def make_sample(curve):
            return lambda args, component: curve_expression(curve, args[0], component)

        callbacks = {
            ("FastMatrixToQuaternion", "FastPathLibrary"): (
                _fast_matrix_to_quaternion, ("float",) * 16, ("float",) * 4,
            ),
        }
        fog_fields = {}
        if fog_probe:
            callbacks.update(rebirth_fog_probe.callbacks(persistent_ids[0], fog_fields))
        for owner, curve in {**vm.get("curves", {}), **curves}.items():
            ch = curve.get("channels")
            if ch not in _CURVE_OP:
                raise VectorVMLoweringError(f"{name}: unsupported curve channels {ch}")
            callbacks[(_CURVE_OP[ch], owner)] = (make_sample(curve), ("float",), ("float",) * ch)
        for owner, (field, _) in vector_fields.items():
            callbacks[("SampleField", owner)] = (_field_callback(field, owner), ("float",) * 3, ("float",) * 3)

        def make_random(offset, exec_idx=execution):
            return {"op": "preview_random", "args": [1.0, exec_idx, (seed + offset + 2**31) % 2**32 - 2**31]}

        out = compile_particle_profile(
            vm, lanes, runtime, profile, execution_index=execution, random_value=make_random,
            math_mode="safe", persistent_ids=persistent_ids, external_functions=callbacks,
        )
        if fog_probe and not fog_fields:
            raise VectorVMLoweringError(f"{name}: no reachable volumetric fog update")
        program[phase] = {**out["outputs"], **fog_fields, "niagara__alive": out["alive"]}

    attributes = {attr: "FLOAT" if kind == "float" else "INT" for (kind, _), attr in slots.items()}
    attributes["niagara__alive"] = "BOOLEAN"
    aliases = {attr.removeprefix("Niagara.").lower(): attr for attr in slots.values()}
    if "color.x" in aliases:
        aliases.update({f"color.{c}": aliases[f"color.{axis}"] for c, axis in zip("rgba", "xyzw", strict=True)})

    bindings = []
    mesh_resources = {}
    cooked_sprites = []
    cooked_meshes = []
    has_sprite = False
    for idx, capture in enumerate(renderer_captures):
        _, meta = capture
        cls = meta.get("classPath")
        if cls == _MESH_CLASS:
            suffix = "" if len(renderer_captures) == 1 else f" {idx}"
            obj_name = f"{label} {name} Mesh{suffix}"
            binding, geom, res = mesh_preview_binding(
                capture, obj_name, available_lanes=aliases, mesh_bounds_max=mesh_bounds_max,
            )
            if (fog_probe and geom["meshes"][0]["mesh"]
                    == "/Game/Effect/Resident/Model/FX_R_Sphere_01_M.FX_R_Sphere_01_M"):
                # This emitter's renderer mesh is a WorldGrid placeholder for
                # the game fog probe. Use the VM's volume instead.
                continue
            bindings.append(binding)
            mesh_resources.update(res)
            cooked_meshes.append(geom)
        elif cls == _SPRITE_CLASS:
            has_sprite = True
            cooked = _renderer(capture)
            mat = material if len(cooked_sprites) == 0 else (f"{material} {len(cooked_sprites)}" if material else None)
            try:
                cooked.update(_renderer_material_resources(capture))
            except ValueError:
                mat = None
            params = "fx_gen_sprite_0_setparticlematerialparameter.independentparameter"
            binding = {
                "kind": "sprite", "size": "spritesize", "uv_scale": "uvscale",
                "facing": "camera_position",
                "material_parameters": {str(slot): params + str(slot) for slot in range(6)
                                        if params + str(slot) + ".x" in aliases},
            }
            if "position.x" in aliases:
                binding["position"] = "position"
            else:
                binding["default_position"] = [0.0, 0.0, 0.0]
            for option, attribute in (("rotation", "spriterotation"), ("camera_offset", "cameraoffset")):
                if attribute in aliases:
                    binding[option] = attribute
            if "subimage_size" in cooked and "subimageindex" in aliases:
                binding.update(subimage="subimageindex", subimage_size=cooked["subimage_size"])
            if "color.x" in aliases:
                binding["color"] = "color"
            apply_sprite_geometry_binding(binding, cooked, aliases)
            if mat:
                binding["material"] = mat
            bindings.append(binding)
            cooked_sprites.append((cooked, mat))
        elif cls == _RIBBON_CLASS:
            binding = {"kind": "ribbon", "uv_mode": "length"}
            if "position.x" in aliases:
                binding["position"] = "position"
            else:
                binding["default_position"] = [0.0, 0.0, 0.0]
            if "color.x" in aliases:
                binding["color"] = "color"
            if "ribbonwidth" in aliases:
                binding["width_attribute"] = aliases["ribbonwidth"]
            if sort_attribute := aliases.get("ribbonlinkorder", aliases.get("normalizedage")):
                binding["sort_attribute"] = sort_attribute
            if "ribbonid.index" in aliases:
                binding["group_attribute"] = aliases["ribbonid.index"]
            if "ribbonid.acquiretag" in aliases:
                binding["group_acquire_tag_attribute"] = aliases["ribbonid.acquiretag"]
            mat = material if not cooked_sprites else (f"{material} {len(cooked_sprites)}" if material else None)
            if mat:
                try:
                    resources = _renderer_material_resources(capture)
                except ValueError:
                    pass
                else:
                    binding["material"] = mat
                    cooked_sprites.append((resources, mat))
            bindings.append(binding)
        else:
            raise VectorVMLoweringError(f"{name}: unsupported CPU renderer class {cls}")

    renderers, extra, derived = _renderer_fields(bindings, aliases, sprite_rotation_degrees=has_sprite)
    attributes.update(extra)
    if fog_probe:
        attributes.update({rebirth_fog_probe.ATTRIBUTES[name]: kind for name, kind in rebirth_fog_probe.TYPES.items()})
        renderers.append(rebirth_fog_probe.preview_renderer())
    emitter = compact_emitter(build_emitter(f"{label} {name}", attributes, program, renderers, derived, schedule))
    if vector_fields:
        emitter["vector_fields"] = {
            owner: {"dimensions": field["dimensions"], "tile": [False] * 3,
                    "values": b64encode(payload).decode("ascii"), "payload_sha256": field["payload_sha256"]}
            for owner, (field, payload) in vector_fields.items()
        }
    if moving_owner:
        emitter["owner_motion"] = True
    if live_user_params:
        from ..runtime.user_parameters import referenced_inputs
        used = referenced_inputs(emitter)
        active = {k: v for k, v in live_user_params.items() if k in used}
        if active:
            emitter["user_parameters"] = active
    report = {
        "kind": "cooked_cpu_vm",
        "asset": scripts[0]["store"]["asset"],
        "emitter": name,
        "system_export_sha256": layout["capture_sha256"],
        "script_export_sha256": [vm["capture_sha256"] for vm in scripts],
        "dataset_id": layout["dataset_id"],
        "particle_lanes": layout["counts"],
        "spawn_groups": schedule["output_groups"],
        "preview": {
            "owner_transform": "stationary identity",
            "random": "deterministic approximation",
            "persistent_ids": "preview approximation",
            "material": "approximate",
        },
    }
    if cooked_sprites:
        report["cooked_sprite_renderers"] = [c for c, _ in cooked_sprites]
    if cooked_meshes:
        report["cooked_mesh_renderers"] = cooked_meshes
    if fog_probe:
        report["preview"]["fog_probe"] = rebirth_fog_probe.LIMITATION
    return emitter, report, cooked_sprites, mesh_resources
