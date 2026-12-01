"""Discover Niagara exports from a cooked package export table.

The export inventory describes export-table evidence. Optional system capture
discovery also recognizes a bounded emitter-handle format and compiled layouts;
it does not decode simulation targets, script bytecode, renderer bindings or defaults.
"""


import hashlib
import re
from .rebirth_dataset import discover_emitter_dataset
from .emitter_handles import discover_handles


def _class(entry):
    return (entry.get('classPath') or '').rsplit('.', 1)[-1]


def _is_interface(entry):
    return ('DataInterface' in _class(entry)
            or entry.get('classPath') == '/Script/EndGame.EndNDIVolumetricFogProbe')


def _record(entry):
    return {key: entry.get(key) for key in
            ('index', 'name', 'classPath', 'outer', 'serialOffset', 'serialSize')}


def _script_role(name, system=False):
    names = {'SystemSpawnScript': 'system_spawn', 'SystemUpdateScript': 'system_update'} if system else {
        'GPUComputeScript': 'gpu_compute', 'SpawnScript': 'particle_spawn',
        'UpdateScript': 'particle_update', 'EventScript': 'particle_event'}
    for base, role in names.items():
        if re.fullmatch(re.escape(base) + r'(?:_\d+)?', name):
            return role
    return 'other'


def discover(report):
    """Return structured inventory, rejecting ambiguous or malformed ownership.

    `report` is a cooked package export table. Indexes are zero-based export
    indexes and must be recaptured from the same package, not reused as IDs.
    """
    exports = report.get('exports')
    if not isinstance(exports, list) or not isinstance(report.get('path'), str):
        raise ValueError('expected a package report with path and exports')
    if report.get('exportCount') != len(exports):
        raise ValueError('export count does not match export table')
    indexes = set()
    for entry in exports:
        if not isinstance(entry, dict) or not isinstance(entry.get('index'), int) or entry['index'] < 0:
            raise ValueError('invalid export index')
        if entry['index'] in indexes or not isinstance(entry.get('name'), str) or not entry['name']:
            raise ValueError('duplicate index or missing export name')
        indexes.add(entry['index'])
    if indexes != set(range(len(exports))):
        raise ValueError('export indexes are not a contiguous zero-based table')
    systems = [e for e in exports if _class(e) == 'NiagaraSystem']
    if len(systems) != 1:
        raise ValueError('expected exactly one NiagaraSystem export')
    system = systems[0]
    if system.get('outer') is not None:
        raise ValueError('expected a top-level NiagaraSystem export')
    # Owned objects reveal the fully qualified root path; the system export's
    # own outer is null in IoStore. Require a single matching path.
    root_candidates = {e['outer'].split(':', 1)[0] for e in exports
                       if isinstance(e.get('outer'), str)
                       and e['outer'].split(':', 1)[0].endswith('.' + system['name'])}
    if len(root_candidates) != 1:
        raise ValueError('cannot determine a unique system object path from ownership')
    root = root_candidates.pop()
    emitters = [e for e in exports if _class(e) == 'NiagaraEmitter' and e.get('outer') == root]
    names = [e['name'] for e in emitters]
    if len(set(names)) != len(names):
        raise ValueError('duplicate emitter names under system')
    assigned = {system['index']} | {e['index'] for e in emitters}
    result_emitters = []
    for emitter in emitters:
        owner = root + ':' + emitter['name']
        owned = [e for e in exports if isinstance(e.get('outer'), str)
                 and (e['outer'] == owner or e['outer'].startswith(owner + '.'))]
        assigned.update(e['index'] for e in owned)
        scripts, renderers, interfaces, other = [], [], [], []
        for entry in owned:
            cls = _class(entry)
            record = _record(entry)
            if cls == 'NiagaraScript' and entry['outer'] == owner:
                record['role'] = _script_role(entry['name'])
                scripts.append(record)
            elif cls.endswith('RendererProperties') and entry['outer'] == owner:
                renderers.append(record)
            elif _is_interface(entry):
                interfaces.append(record)
            else:
                other.append(record)
        result_emitters.append({'export': _record(emitter), 'object_path': owner,
                                'scripts': scripts, 'renderers': renderers,
                                'data_interfaces': interfaces, 'other_owned_exports': other})
    system_scripts = []
    for entry in exports:
        if _class(entry) == 'NiagaraScript' and entry.get('outer') == root:
            record = _record(entry)
            record['role'] = _script_role(entry['name'], system=True)
            related = [e for e in exports if e.get("outer") == root + ":" + entry["name"] and _is_interface(e)]
            record["data_interfaces"] = [_record(e) for e in related]
            system_scripts.append(record)
            assigned.update([entry["index"], *(e["index"] for e in related)])
    return {'asset': report['path'], 'format': report.get('format'),
            'system': _record(system), 'system_object_path': root,
            'system_scripts': system_scripts, 'emitters': result_emitters,
            'unassigned_exports': [_record(e) for e in exports if e['index'] not in assigned],
            'limitations': ['Ownership and script roles are inferred from export paths, classes and names.',
                            'The export table alone does not establish handle enablement or execution target.',
                            'Export indexes apply only to this inspected package version.']}


def discover_components(inventory, data, metadata):
    """Attach independently validated compiled particle layouts where supported.

    A missing match is reported per emitter, not treated as an empty dataset.
    This associates layouts using the eight-record serialized emitter binding.
    Supported handle arrays link binding names to local emitter exports; they
    do not prove renderer/VM behavior.
    """
    system = inventory['system']
    if (metadata.get('path') != inventory['asset'] or metadata.get('index') != system['index']
            or metadata.get('classPath') != system['classPath']
            or metadata.get('bytes') != len(data)
            or metadata.get('sha256') != hashlib.sha256(data).hexdigest()):
        raise ValueError('captured system does not match inspected export')
    names = metadata.get('names')
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError('invalid system capture name table')
    try:
        handle_rows = discover_handles(data, metadata, inventory)
        handle_error = None
    except ValueError as exc:
        handle_rows = []
        handle_error = str(exc)
    by_name = {row['name']: row for row in handle_rows}
    # Compiled binding names can be linked to local emitter exports only when
    # the independently validated handle array establishes that ownership.
    suffix = '.SpawnInterval'
    candidates = sorted({name[:-len(suffix)] for name in names
                         if name.endswith(suffix) and len(name) > len(suffix)})
    components = []
    for name in candidates:
        component = {'binding_name': name}
        if name in by_name:
            component['handle'] = by_name[name]
        try:
            component['particle_dataset'] = discover_emitter_dataset(data, metadata, name)
        except (ValueError, KeyError, TypeError) as exc:
            component['dataset_unavailable'] = str(exc)
        components.append(component)
    result = {'capture_sha256': metadata.get('sha256'), 'binding_candidates': components,
              'handles': handle_rows,
              'limitations': ['A recognized dataset is evidence of a compiled layout, not a working simulation or active emitter.',
                              'Handle enablement does not establish runtime execution or simulation target.',
                              'Unsupported and ambiguous layouts are reported as unavailable.']}
    if handle_error is not None:
        result['handles_unavailable'] = handle_error
    return result


def plan_particle_exports(inventory, components, names, *, system_only=(), binding_names=None,
                          event_handlers=()):
    """Select enabled emitters and their particle scripts by cooked handle."""
    if components.get("handles_unavailable"):
        raise ValueError(components["handles_unavailable"])
    emitters = {item["export"]["index"]: item for item in inventory["emitters"]}
    handles = {item["name"]: item for item in components["handles"]}
    datasets = {item["binding_name"]: item for item in components["binding_candidates"]}
    stages = {}
    for role in ("system_spawn", "system_update"):
        matches = [script for script in inventory["system_scripts"] if script["role"] == role]
        if len(matches) != 1:
            raise ValueError(f"Expected one cooked {role} script")
        stages[role] = matches[0]

    selected = {}
    binding_names = binding_names or {}
    for name in names:
        handle = handles.get(name)
        if not handle or not handle["enabled"]:
            raise ValueError(f"No enabled emitter handle for {name}")
        emitter = emitters[handle["export_index"]]
        by_role = {role: [row for row in emitter["scripts"] if row["role"] == role]
                   for role in ("gpu_compute", "particle_spawn", "particle_update", "particle_event")}
        roles = ("gpu_compute",) if by_role["gpu_compute"] else ("particle_spawn", "particle_update")
        if name in event_handlers:
            if by_role["gpu_compute"]:
                raise ValueError(f"Expected a CPU event receiver for {name}")
            roles = (*roles, "particle_event")
        if any(len(by_role[role]) != 1 for role in roles):
            raise ValueError(f"Missing or ambiguous particle scripts for {name}")
        layout = datasets.get(binding_names.get(name, name), {}).get("particle_dataset")
        if name not in system_only and (not layout or layout["dataset_id"] != handle["id"]):
            raise ValueError(f"No cooked particle dataset with matching handle ID for {name}")
        selected[name] = {"handle": handle, "layout": layout, "export": emitter["export"],
                          "scripts": {role: by_role[role][0] for role in roles},
                          "renderers": emitter["renderers"], "data_interfaces": emitter["data_interfaces"]}
    return {"system": inventory["system"], **stages, "emitters": selected,
            "omitted_emitters": [item["name"] for item in components["handles"]
                                 if item["enabled"] and item["name"] not in selected]}


def verify_system_function_library(vm, script):
    local = vm.get("function_library_export_index")
    if local is None:
        return
    kind = "/Script/VFXNiagara.VFXNiagaraDataInterfaceFunctionLibrary"
    if not any(item["index"] == local and item["classPath"] == kind for item in script["data_interfaces"]):
        raise ValueError(f"System VM export {script['index']} has no matching owned function-library interface")
