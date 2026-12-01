"""Lift hash-verified Rebirth Materia and Main Menu GPU emitter schedules.

Literal bases and runtime bindings must come from independently verified engine
and execution-store layouts. This module intentionally does not assume either.
"""


import copy
import math
import struct
from .system_schedule import lift, resolve_stateful_spawn


def lift_captured_system(layout, spawn_vm, update_vm):
    """Lift authenticated cooked system scripts with discovered dataset lanes."""
    if (spawn_vm.get("script"), update_vm.get("script")) != ("SystemSpawnScript", "SystemUpdateScript"):
        raise ValueError("Expected authenticated SystemSpawn and SystemUpdate bytecode")
    system = {(0, "int32" if lane["scalar"] == "int" else "float", lane["component"]): lane["name"]
              for lane in layout["lanes"]}
    spawn_params = {(1, "int32" if lane["scalar"] == "int" else "float", lane["component"]): lane["name"]
                    for lane in layout.get("spawn_instance_parameter_lanes", ())}
    update_params = {(1, "int32" if lane["scalar"] == "int" else "float", lane["component"]): lane["name"]
                     for lane in layout["update_instance_parameter_lanes"]}
    spawn = lift(_annotate(spawn_vm, spawn_vm["capture_sha256"], spawn_vm["literal_base"]),
                 (spawn_params, system), {0: "Engine.DeltaTime"})
    update = lift(_annotate(update_vm, update_vm["capture_sha256"], update_vm["literal_base"]),
                  ({**system, **update_params}, system), {0: "Engine.DeltaTime"})
    return spawn, update


def matrix_output_names(prefix):
    """Return the cooked dataset lane names in logical row/column order."""
    return tuple(tuple(f"{prefix}.M{row}{col}" for col in range(4)) for row in range(4))


def schedule_matrix_rows(schedule, prefix, phase="current"):
    """Read a resolved matrix's typed lane bindings as row vectors."""
    bindings = schedule["shader_output_bindings"]
    try:
        return tuple(tuple(bindings[name][phase] for name in row) for row in matrix_output_names(prefix))
    except KeyError as exc:
        raise ValueError(f"Missing cooked {phase} matrix binding: {exc.args[0]}") from exc


def resolve_lifted_schedule(spawn, update, update_vm, emitter, bindings, *, groups=None,
                            shader_outputs=(), report_unordered=False):
    """Reuse lifted graphs and optionally inspect groups whose dispatch order is unknown."""
    types = update["output_types"]
    fields = {"Count": "int32", "InterpStartDt": "float", "IntervalDt": "float", "SpawnGroup": "int32"}
    candidates = [name.removesuffix(".SpawnGroup") for name in types
                  if name.startswith(emitter + ".") and name.endswith(".SpawnGroup")]
    if not candidates or any(types.get(f"{name}.{field}") != kind
                             for name in candidates for field, kind in fields.items()):
        raise ValueError(f"No complete cooked spawn-info bindings for {emitter}")
    if groups is not None and (len(groups) != len(candidates) or set(groups) != set(candidates)):
        raise ValueError(f"Spawn groups differ from the cooked dataset for {emitter}")
    unordered = groups is None and len(candidates) != 1
    order_error = f"Multiple spawn groups for {emitter} need verified execution order"
    if unordered and not report_unordered:
        raise ValueError(order_error)

    curves = dict(bindings.get("system_curves", {}))
    for name, curve in update_vm.get("system_curves", {}).items():
        if curves.setdefault(name, curve) != curve:
            raise ValueError(f"Conflicting cooked system curve binding for {name}")
    bindings = {**bindings, "system_curves": curves}
    if unordered:
        # These are independent expression closures, not an ordered simulation.
        group_schedules = {}
        for name in sorted(candidates):
            try:
                group_schedules[name] = resolve_stateful_spawn(update, spawn, (name,), bindings, emitter)
            except ValueError as exc:
                group_schedules[name] = {"status": "unavailable", "reason": str(exc)}
        return {"status": "unavailable", "reason": order_error, "group_schedules": group_schedules}
    return resolve_stateful_spawn(update, spawn, candidates if groups is None else groups, bindings,
                                  emitter, shader_outputs=shader_outputs)


def _annotate(vm, expected_hash, base):
    if vm.get('capture_sha256') != expected_hash:
        raise ValueError('unexpected script capture')
    if not isinstance(base, int) or base < 0 or base % 4:
        raise ValueError('literal base must be a nonnegative aligned offset')
    vm = copy.deepcopy(vm)
    vm['profile'] = 'rebirth_system'
    literal = bytes.fromhex(vm['literal_bytes_hex'])
    for row in vm['instructions']:
        operands = list(row.get('sources', []))
        if 'source' in row:
            operands.append(row['source'])
        for operand in operands:
            if 'constant' not in operand:
                continue
            offset = operand['constant']
            if offset >= base:
                local = offset - base
                if local % 4 or local + 4 > len(literal):
                    raise ValueError('literal offset outside script literal buffer')
                value = struct.unpack_from('<f', literal, local)[0]
                operand.update(literal=local, i32=struct.unpack_from('<i', literal, local)[0],
                               f32=value if math.isfinite(value) else None)
    # Encoded external operands use the high bit for register inputs.
    external_constants = {}
    for row in vm['instructions']:
        if row['op'] != 'external_func_call':
            continue
        for raw in row['inputs']:
            if raw & 0x8000:
                continue
            operand = {'constant': raw}
            if raw >= base:
                local = raw - base
                if local % 4 or local + 4 > len(literal):
                    raise ValueError('external literal offset outside script literal buffer')
                value = struct.unpack_from('<f', literal, local)[0]
                operand.update(literal=local, i32=struct.unpack_from('<i', literal, local)[0],
                               f32=value if math.isfinite(value) else None)
            external_constants[raw] = operand
    vm['external_constant_operands'] = external_constants
    vm['literalBase'] = base
    return vm
