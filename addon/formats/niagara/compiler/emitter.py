"""Assemble the simulation statements and renderer bindings for an emitter."""


from .gpu_recipe import assign, attribute


def build_emitter(name, attrs, program, renderers, derived, schedule):
    """Supply the common simultaneous GPU update and sprite simulation contract."""
    spawn = [assign(key, value) for key, value in program['spawn'].items()]
    changed = [(key, value) for key, value in program['existing'].items() if value != attribute(key)]
    attrs.update({'niagara_pending.' + key: attrs[key] for key, _ in changed})
    update = [assign('niagara_pending.' + key, value) for key, value in changed]
    update += [assign(key, attribute('niagara_pending.' + key)) for key, _ in changed]
    renderer = {'renderer': renderers[0]} if len(renderers) == 1 else {'renderers': renderers}
    return {
        'name': name, 'attributes': attrs, 'spawn': spawn + derived,
        'update': update + derived, **renderer, 'alive_attribute': 'niagara__alive',
        'stateful_spawn': schedule['stateful_spawn'], 'dispatch_inputs': True,
        'advance_emitter_tick': True, 'update_existing_only': True, 'camera_view': True,
    }
