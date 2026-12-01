"""Resolve named Niagara spawn groups from already lifted system VM graphs.

Both cooked dataset layouts and matching cached HLSL can feed system_schedule's
lift. The caller authenticates the source layouts and supplies runtime inputs.
"""
from .system_schedule import resolve_stateful_spawn


def resolve_named_schedule(spawn_report, update_report, aliases, bindings, *,
                           group_order=None, shader_outputs=(), validate_output_types=True):
    """Resolve one unambiguous emitter alias, preserving verified group order.

    Multiple groups require their exact cooked execution order; dataset order
    alone does not establish dispatch order. No values or bindings are guessed.
    Legacy callers may opt out of typed-output validation to preserve their
    established treatment of partial outputs.
    """
    if not isinstance(aliases, (list, tuple)) or not aliases or any(
            not isinstance(alias, str) or not alias for alias in aliases):
        raise ValueError('expected nonempty emitter aliases')
    if len(set(aliases)) != len(aliases):
        raise ValueError('duplicate emitter alias')
    schedules = update_report.get('schedules')
    if not isinstance(schedules, list):
        raise ValueError('expected lifted update schedule graph')
    matches = [(alias, group.get('name')) for group in schedules if isinstance(group, dict)
               and isinstance(group.get('name'), str) for alias in aliases
               if group['name'].startswith(alias + '.')]
    if not matches or len({alias for alias, _ in matches}) != 1:
        raise ValueError('expected exactly one matching emitter alias')
    alias = matches[0][0]
    names = [name for _, name in matches]
    if validate_output_types:
        # A partial or mistyped spawn-info output must not be silently ignored by
        # lift(), which only includes complete groups in its schedules list.
        types = update_report.get('output_types')
        if not isinstance(types, dict):
            raise ValueError('expected typed lifted output metadata')
        candidates = [key.removesuffix('.SpawnGroup') for key in types
                      if key.startswith(alias + '.') and key.endswith('.SpawnGroup')]
        fields = {'Count': 'int32', 'InterpStartDt': 'float',
                  'IntervalDt': 'float', 'SpawnGroup': 'int32'}
        if (set(candidates) != set(names) or any(
                types.get(f'{name}.{field}') != kind
                for name in candidates for field, kind in fields.items())):
            raise ValueError('incomplete or mistyped spawn-info outputs')
    if len(set(names)) != len(names):
        raise ValueError('duplicate spawn group')
    if group_order is None:
        if len(names) != 1:
            raise ValueError('multiple spawn groups require verified execution order')
    elif (not isinstance(group_order, (list, tuple)) or len(group_order) != len(names)
          or len(set(group_order)) != len(group_order) or set(group_order) != set(names)):
        raise ValueError('spawn group order differs from lifted output groups')
    else:
        names = list(group_order)
    result = resolve_stateful_spawn(update_report, spawn_report, names, bindings, alias,
                                    shader_outputs=shader_outputs)
    return {'emitter_alias': alias, **result}
