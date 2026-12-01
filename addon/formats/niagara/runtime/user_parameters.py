"""Expose Niagara User.* parameters as Owner custom properties driven onto modifier inputs."""

from dataclasses import dataclass
import hashlib
import json
import math


INPUT_PREFIX = 'user_param:'
SUPPORTED_TYPES = {'FLOAT', 'INT', 'BOOLEAN'}
SOCKET_TYPES = {
    'FLOAT': 'NodeSocketFloat',
    'INT': 'NodeSocketInt',
    'BOOLEAN': 'NodeSocketBool',
}
_MAX_PROP_BYTES = 63


@dataclass(frozen=True)
class PropertyGroup:
    prop_name: str
    kind: str  # 'COLOR', 'VECTOR', 'FLOAT', 'INT', 'BOOLEAN'
    lanes: tuple[tuple[str, int | None], ...]


def _safe_prop_name(name, used):
    encoded = name.encode('utf-8')
    if len(encoded) <= _MAX_PROP_BYTES and name not in used:
        used.add(name)
        return name
    digest = hashlib.sha256(encoded).hexdigest()[:8]
    suffix = f'_{digest}'
    limit = _MAX_PROP_BYTES - len(suffix.encode('utf-8'))
    prefix = encoded[:limit].decode('utf-8', errors='ignore').rstrip()
    candidate = prefix + suffix
    counter = 1
    while candidate in used:
        tag = f'_{digest}_{counter}'
        limit = _MAX_PROP_BYTES - len(tag.encode('utf-8'))
        candidate = encoded[:limit].decode('utf-8', errors='ignore').rstrip() + tag
        counter += 1
    used.add(candidate)
    return candidate


def _coerce_value(name, kind, value):
    if kind == 'BOOLEAN':
        if isinstance(value, bool):
            return value
        if type(value) is int and value in (0, 1, -1):
            return bool(value)
        raise ValueError(f'Invalid boolean value for Niagara user parameter {name}: {value!r}')
    if kind == 'INT':
        if type(value) is not int or not -(2**31) <= value < 2**31:
            raise ValueError(f'Invalid int32 value for Niagara user parameter {name}: {value!r}')
        return value
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'Invalid float value for Niagara user parameter {name}: {value!r}')
    return float(value)


def validate(raw):
    """Validate emitter['user_parameters'] and return normalized {name: {'type', 'default'}}."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('user_parameters must be a dictionary')
    result = {}
    for name, spec in raw.items():
        if not isinstance(name, str) or not name or not isinstance(spec, dict):
            raise ValueError('Invalid user_parameters entry: ' + repr(name))
        if set(spec) != {'type', 'default'}:
            raise ValueError(f'user_parameters[{name!r}] must specify type and default')
        kind = spec['type']
        if kind not in SUPPORTED_TYPES:
            raise ValueError(f'Unsupported user parameter type {kind!r} for {name}')
        default = _coerce_value(name, kind, spec['default'])
        result[name] = {'type': kind, 'default': default}
    return result


def referenced_inputs(root):
    """Return the set of user parameter names referenced via {'input': 'user_param:<name>'}."""
    found = set()
    stack = [root]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            inp = item.get('input')
            if isinstance(inp, str) and inp.startswith(INPUT_PREFIX) and set(item) == {'input'}:
                found.add(inp.removeprefix(INPUT_PREFIX))
            stack.extend(item.values())
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
    return found


def resolve_values(specs, overrides=None):
    """Resolve {canonical_name: value} applying case-insensitive overrides over defaults."""
    resolved = {name: spec['default'] for name, spec in specs.items()}
    if not overrides:
        return resolved
    canonical = {name.casefold(): name for name in specs}
    for key, value in overrides.items():
        if not isinstance(key, str):
            continue
        folded = key.casefold()
        if folded in canonical:
            name = canonical[folded]
            resolved[name] = _coerce_value(name, specs[name]['type'], value)
        elif isinstance(value, (list, tuple)) and len(value) in (2, 3, 4):
            suffix_sets = (
                (('.r', '.g', '.b', '.a'), ('.x', '.y', '.z', '.w'))
                if len(value) == 4 else
                (('.x', '.y', '.z')[:len(value)],)
            )
            for suffixes in suffix_sets:
                targets = [canonical.get(folded + suffix) for suffix in suffixes]
                if all(targets):
                    for target, component in zip(targets, value, strict=True):
                        resolved[target] = _coerce_value(target, specs[target]['type'], component)
                    break
    return resolved


def group_properties(specs):
    """Group scalar User.* lanes into RGBA color, XY/XYZ/XYZW vector, or scalar properties."""
    by_folded = {name.casefold(): name for name in specs}
    consumed = set()
    used_props = set()
    groups = []
    lane_bindings = {}

    def _try_group(base, suffixes, kind):
        names = [by_folded.get((base + '.' + s).casefold()) for s in suffixes]
        if not all(names) or any(n in consumed for n in names):
            return False
        if any(specs[n]['type'] != 'FLOAT' for n in names):
            return False
        prop_name = _safe_prop_name(base, used_props)
        lanes = tuple((n, idx) for idx, n in enumerate(names))
        groups.append(PropertyGroup(prop_name=prop_name, kind=kind, lanes=lanes))
        for n, idx in lanes:
            consumed.add(n)
            lane_bindings[n] = (prop_name, idx)
        return True

    # Identify candidate vector/color bases in deterministic order.
    bases = []
    seen_bases = set()
    for name in specs:
        if '.' in name:
            base, suffix = name.rsplit('.', 1)
            if suffix.upper() in {'R', 'G', 'B', 'A', 'X', 'Y', 'Z', 'W'} and base.casefold() not in seen_bases:
                seen_bases.add(base.casefold())
                bases.append(base)

    for base in bases:
        if _try_group(base, ('R', 'G', 'B', 'A'), 'COLOR'):
            continue
        if _try_group(base, ('X', 'Y', 'Z', 'W'), 'VECTOR'):
            continue
        if _try_group(base, ('X', 'Y', 'Z'), 'VECTOR'):
            continue
        _try_group(base, ('X', 'Y'), 'VECTOR')

    for name, spec in specs.items():
        if name in consumed:
            continue
        prop_name = _safe_prop_name(name, used_props)
        groups.append(PropertyGroup(prop_name=prop_name, kind=spec['type'], lanes=((name, None),)))
        consumed.add(name)
        lane_bindings[name] = (prop_name, None)

    return groups, lane_bindings


def data_path(prop_name, index=None):
    """Return the RNA data_path for an IDProperty or an element of an array IDProperty."""
    base = f'[{json.dumps(prop_name)}]'
    return base if index is None else f'{base}[{index}]'


def populate_owner(owner, specs, overrides=None):
    """Create or update User.* custom properties on owner and return lane bindings."""
    resolved = resolve_values(specs, overrides)
    groups, lane_bindings = group_properties(specs)
    if owner is None:
        return resolved, lane_bindings

    for group in groups:
        prop = group.prop_name
        if group.kind in ('COLOR', 'VECTOR'):
            defaults = [float(specs[lane]['default']) for lane, _ in group.lanes]
            values = [float(resolved[lane]) for lane, _ in group.lanes]
            if prop not in owner:
                owner[prop] = values
                ui = owner.id_properties_ui(prop)
                kwargs = {
                    'default': defaults,
                    'description': f'Niagara user parameter {prop}',
                }
                if group.kind == 'COLOR':
                    kwargs['subtype'] = 'COLOR'
                    kwargs['soft_min'] = 0.0
                    kwargs['soft_max'] = 1.0
                ui.update(**kwargs)
        elif group.kind == 'BOOLEAN':
            lane = group.lanes[0][0]
            if prop not in owner:
                owner[prop] = bool(resolved[lane])
                owner.id_properties_ui(prop).update(
                    default=bool(specs[lane]['default']),
                    description=f'Niagara user parameter {prop}',
                )
        elif group.kind == 'INT':
            lane = group.lanes[0][0]
            if prop not in owner:
                owner[prop] = int(resolved[lane])
                owner.id_properties_ui(prop).update(
                    default=int(specs[lane]['default']),
                    description=f'Niagara user parameter {prop}',
                )
        else:
            lane = group.lanes[0][0]
            if prop not in owner:
                owner[prop] = float(resolved[lane])
                owner.id_properties_ui(prop).update(
                    default=float(specs[lane]['default']),
                    description=f'Niagara user parameter {prop}',
                )

    return resolved, lane_bindings


def attach_drivers(mod, owner, user_sockets, lane_bindings, resolved_values):
    """Set initial modifier input values and drive them from Owner custom properties."""
    properties = getattr(mod, 'properties', None)
    for name, identifier in user_sockets.items():
        value = resolved_values[name]
        if properties is None:
            mod[identifier] = value
        else:
            getattr(properties.inputs, identifier).value = value
        if owner is None or name not in lane_bindings:
            continue
        prop_name, index = lane_bindings[name]
        if properties is None:
            curve = mod.driver_add(f'["{identifier}"]')
        else:
            curve = getattr(properties.inputs, identifier).driver_add('value')
        driver = curve.driver
        driver.type = 'AVERAGE'
        variable = driver.variables.new()
        variable.type = 'SINGLE_PROP'
        variable.targets[0].id_type = 'OBJECT'
        variable.targets[0].id = owner
        variable.targets[0].data_path = data_path(prop_name, index)
