"""Share expression objects in a compiled emitter before serializing its JSON."""


import json


def compact_emitter(emitter):
    """Return a shallow emitter copy with expression DAG nodes stored once.

    Identity skips revisits to a compiler node. The packed node key also
    combines equivalent trees once their children have become references.
    """
    result = dict(emitter)
    expressions = []
    indices = {}
    structures = {}

    def pack(value):
        if not isinstance(value, dict):
            return value
        stack = [(value, False)]
        active = set()
        while stack:
            current, ready = stack.pop()
            identity = id(current)
            if identity in indices:
                continue
            if not ready:
                if identity in active:
                    raise ValueError('Cyclic expression graph')
                active.add(identity)
                stack.append((current, True))
                for arg in reversed(current.get('args', []) if isinstance(current.get('args'), list) else []):
                    if isinstance(arg, dict) and id(arg) not in indices:
                        stack.append((arg, False))
                continue
            packed = dict(current)
            if isinstance(current.get('args'), list):
                packed['args'] = [{'ref': indices[id(arg)]} if isinstance(arg, dict) else arg
                                  for arg in current['args']]
            key = json.dumps(packed, sort_keys=True, separators=(",", ":"), allow_nan=False)
            index = structures.get(key)
            if index is None:
                index = len(expressions)
                expressions.append(packed)
                structures[key] = index
            indices[identity] = index
            active.remove(identity)
        return {'ref': indices[id(value)]}

    for stage in ("spawn", "update"):
        if stage in emitter:
            result[stage] = [{**assignment, "value": pack(assignment["value"])}
                             for assignment in emitter[stage]]
    for kind in ("distance_spawn", "stateful_spawn"):
        if kind not in emitter:
            continue
        schedule = dict(emitter[kind])
        schedule["state"] = {name: {**spec, "next": pack(spec["next"])}
                             for name, spec in schedule["state"].items()}
        keys = ("count", "interval", "start_dt", "spawn_group")
        if kind == "distance_spawn":
            schedule.update({key: pack(schedule[key]) for key in keys})
        else:
            schedule["groups"] = [{**group, **{key: pack(group[key]) for key in keys}}
                                  for group in schedule["groups"]]
            if "shader_inputs" in schedule:
                schedule["shader_inputs"] = {name: pack(expr) for name, expr in schedule["shader_inputs"].items()}
            if "event_enabled" in schedule:
                schedule["event_enabled"] = pack(schedule["event_enabled"])
        result[kind] = schedule
    if "emitter_mode" in emitter:
        mode = emitter["emitter_mode"]
        result["emitter_mode"] = {
            "state": {name: {**spec, "next": pack(spec["next"])}
                      for name, spec in mode["state"].items()},
            "outputs": [{**assignment, "value": pack(assignment["value"])}
                        for assignment in mode["outputs"]],
            "visible": pack(mode["visible"]),
        }
    if "location_events" in emitter:
        location = emitter["location_events"]
        result["location_events"] = {
            **location,
            **{stage: {"condition": pack(location[stage]["condition"]),
                       "payload": {name: pack(expr) for name, expr in location[stage]["payload"].items()}}
               for stage in ("spawn", "existing")},
        }
    if "location_event_handler" in emitter:
        handler = emitter["location_event_handler"]
        result["location_event_handler"] = {
            **handler,
            "assignments": {name: pack(expr) for name, expr in handler["assignments"].items()},
            "alive": pack(handler["alive"]),
        }
        if "post_assignments" in handler:
            result["location_event_handler"]["post_assignments"] = [
                {**assignment, "value": pack(assignment["value"])} for assignment in handler["post_assignments"]
            ]
        if "every_particle_assignments" in handler:
            result["location_event_handler"]["every_particle_assignments"] = {
                name: pack(expr) for name, expr in handler["every_particle_assignments"].items()}
            result["location_event_handler"]["every_particle_alive"] = pack(handler["every_particle_alive"])
    if expressions:
        result["expressions"] = expressions
    return result
