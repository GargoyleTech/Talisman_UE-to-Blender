"""Read a shipping GPU script, particle layout, and shader-map payload together."""

import hashlib

from .buffer_mapping import layout
from .cooked_properties import decode_properties
from .dxbc import disassemble, parse_ue_sm5_payload
from .dxbc_program import parse_program
from .lower_float import operation
from .niagara_shader_map import locate_shared_resource
from .uniform_bindings import buffer_names, inspect as inspect_uniforms


def read_compute(data, metadata, archive):
    properties = decode_properties(data, metadata)
    if properties["usage"] != "ENiagaraScriptUsage::ParticleGPUComputeScript":
        raise ValueError("Export is not a decoded Niagara particle GPU script")
    resource = locate_shared_resource(data, properties["property_end"])
    if resource["permutation_count"] != 1:
        raise ValueError("The shader stage has multiple platform permutations")
    maps = archive.find(resource["resource_hash"])
    if len(maps) != 1:
        raise ValueError("Expected exactly one matching Niagara shader map")
    shaders = archive.shaders(maps[0])
    if len(shaders) != 1 or archive.record(shaders[0])["stage"] != "compute":
        raise ValueError("Expected a single compute shader in the Niagara shader map")
    payload = archive.data(shaders[0])
    native, _ = parse_ue_sm5_payload(payload, extra_prefix_u32=True)
    program = parse_program(disassemble(native, hex_literals=True))
    return {
        "program": program,
        "layout": layout(properties, metadata),
        "properties": properties,
        "metadata": metadata,
        "resource": resource,
        "frozen": data[resource["frozen_offset"]:resource["frozen_offset"] + resource["frozen_bytes"]],
        "payload": payload,
        "source": {
            "asset": metadata["path"],
            "script": metadata["name"],
            "export_index": metadata["index"],
            "gpu_export_sha256": properties["source_sha256"],
            "shader_map_hash": resource["resource_hash"],
            "shader_sha256": hashlib.sha256(payload).hexdigest(),
        },
    }


def bind_dispatch(asset, parameters=None, owner_motion=False, instance_seed=None, random_seed=None):
    """Bind stationary owner constants and explicitly supplied external values."""
    parameters = parameters or {}
    names, _ = buffer_names(asset["payload"])
    globals_ = [i for i, name in enumerate(names) if name == "FNiagaraGlobalParameters"]
    if not names or names[0] != "" or len(globals_) > 1 or (globals_ and globals_[0] == 0):
        raise ValueError("The dispatch or global uniform buffer is missing or ambiguous")
    matches = [i for i, name in enumerate(names) if name == "FNiagaraEmitterParameters"]
    if len(matches) > 1:
        raise ValueError("The shader's emitter parameter buffer is ambiguous")
    bindings = {}
    if matches:
        slot = matches[0]
        bindings.update({
            f"cb{slot}[{slot}][0].x": {"input": "existing_count"},
            f"cb{slot}[{slot}][0].y": {"input": "total_spawned"},
            f"cb{slot}[{slot}][0].z": 1.0,
            f"cb{slot}[{slot}][0].w": operation(
                "add", {"input": "elapsed"}, {"input": "delta_time"}),
        })
        if instance_seed is not None:
            if type(instance_seed) is not int or not 0 <= instance_seed < 2**31:
                raise ValueError("The preview emitter instance seed must be a nonnegative i32")
            bindings[f"cb{slot}[{slot}][1].y"] = instance_seed
        if random_seed is not None:
            if type(random_seed) is not int or not -2**31 <= random_seed < 2**31:
                raise ValueError("The emitter random seed must fit signed i32")
            bindings[f"cb{slot}[{slot}][1].x"] = random_seed

    prev_emitters = [i for i, name in enumerate(names) if name == "PREV_FNiagaraEmitterParameters"]
    if len(prev_emitters) > 1:
        raise ValueError("Ambiguous previous emitter parameter buffer")
    if prev_emitters:
        pslot = prev_emitters[0]
        bindings.update({
            f"cb{pslot}[{pslot}][0].x": {"input": "existing_count"},
            f"cb{pslot}[{pslot}][0].y": {"input": "total_spawned"},
            f"cb{pslot}[{pslot}][0].z": 1.0,
            f"cb{pslot}[{pslot}][0].w": {"input": "elapsed"},
        })
        if instance_seed is not None:
            bindings[f"cb{pslot}[{pslot}][1].y"] = instance_seed
        if random_seed is not None:
            bindings[f"cb{pslot}[{pslot}][1].x"] = random_seed

    prev_globals = [i for i, name in enumerate(names) if name == "PREV_FNiagaraGlobalParameters"]
    if len(prev_globals) > 1:
        raise ValueError("Ambiguous previous global parameter buffer")
    if prev_globals:
        pgslot = prev_globals[0]
        bindings[f"cb{pgslot}[{pgslot}][0].x"] = {"input": "delta_time"}
        bindings[f"cb{pgslot}[{pgslot}][0].y"] = operation("div", 1.0, {"input": "delta_time"})

    system_slots = [i for i, name in enumerate(names) if name == "FNiagaraSystemParameters"]
    if len(system_slots) > 1:
        raise ValueError("Ambiguous Niagara system parameter buffer")
    if system_slots:
        system_slot = system_slots[0]
        bindings[f"cb{system_slot}[{system_slot}][0].w"] = {"input": "elapsed"}
        bindings[f"cb{system_slot}[{system_slot}][1].y"] = {"input": "dispatch_tick"}

    owner_vectors = [(0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 0.0),
                     (0.0, 0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0),
                     (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0),
                     (1.0, 1.0, 1.0, 0.0)]
    identity = [tuple(float(row == col) for col in range(4)) for row in range(4)]
    for owner_name in ("FNiagaraOwnerParameters", "PREV_FNiagaraOwnerParameters"):
        slots = [i for i, name in enumerate(names) if name == owner_name]
        if len(slots) > 1:
            raise ValueError(f"Ambiguous uniform buffer {owner_name}")
        if slots:
            owner_slot = slots[0]
            if owner_motion:
                supported = {f"[{owner_slot}][{i}]" for i in range(31)}
                for inst in asset["program"]["instructions"]:
                    if inst["opcode"].lower().startswith("dcl_"):
                        continue
                    for operand in inst["operands"]:
                        if operand.get("register", "").lower() != f"cb{owner_slot}":
                            continue
                        components = operand.get("components")
                        if (operand.get("index") not in supported or not components
                                or any(c not in "xyzw" for c in components.lower())):
                            raise ValueError(f"Moving owner uses unsupported transform at line {inst['line']}")
            for register, vector in enumerate(identity * 6 + owner_vectors):
                for component, value in zip("xyzw", vector):
                    bindings[f"cb{owner_slot}[{owner_slot}][{register}].{component}"] = value
            if owner_motion:
                prefix = "previous_owner_position" if owner_name.startswith("PREV_") else "owner_position"
                velocity_prefix = "previous_owner_velocity" if owner_name.startswith("PREV_") else "owner_velocity"
                for axis, component in enumerate("xyz"):
                    position = {"input": f"{prefix}_{component}"}
                    inverse = operation("sub", 0.0, position)
                    for row in (3, 19, 25):
                        bindings[f"cb{owner_slot}[{owner_slot}][{row}].{component}"] = position
                    for row in (7, 23):
                        bindings[f"cb{owner_slot}[{owner_slot}][{row}].{component}"] = inverse
                    bindings[f"cb{owner_slot}[{owner_slot}][{8 + axis}].w"] = position
                    bindings[f"cb{owner_slot}[{owner_slot}][{12 + axis}].w"] = inverse
                    bindings[f"cb{owner_slot}[{owner_slot}][26].{component}"] = {"input": f"{velocity_prefix}_{component}"}

    if parameters:
        info = inspect_uniforms(asset["payload"], asset["properties"], metadata=asset.get("metadata"))
        for name, value in parameters.items():
            fields = [field for field in info["variables"] if field["name"] == name and field["slots"]]
            if len(fields) != 1 or len(fields[0]["slots"]) != 1 or fields[0]["component"] is None:
                raise ValueError(f"Could not resolve one register lane for {name}")
            field = fields[0]
            slot = field["slots"][0]
            values = value if isinstance(value, (tuple, list)) else [value]
            if not values:
                raise ValueError(f"Empty external parameter {name}")
            start = field["buffer_byte_offset"] // 4
            other_offsets = {other["buffer_byte_offset"] // 4 for other in info["variables"]
                             if other is not field and other["buffer"] == field["buffer"]}
            if any(start + i in other_offsets for i in range(len(values))):
                raise ValueError(f"External parameter {name} overlaps another field")
            for i, lane in enumerate(values):
                offset = start + i
                key = f"cb{slot}[{slot}][{offset // 4}].{'xyzw'[offset % 4]}"
                if key in bindings:
                    raise ValueError(f"Duplicate uniform binding {key}")
                bindings[key] = lane
    return bindings
