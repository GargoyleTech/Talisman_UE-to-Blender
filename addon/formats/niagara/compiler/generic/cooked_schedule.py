"""Correlate cooked system instructions with a matching Creator Kit dataset layout."""

import math
import struct

from .cooked_properties import decode_properties
from .curve_data import decode_curve
from .system_schedule import lift, parse_hlsl, resolve_continuous_rate, resolve_initial_burst, resolve_rate_window, resolve_distance_spawn
from ..system_vm import decode_bytecode, opcode_profile, properties as vm_properties
from .named_system_schedule import resolve_named_schedule


def decode_report(report, _engine=None):
    """Return instructions with bounded literal annotations from a system report."""
    tags = vm_properties(report['properties'])
    usage = tags.get('Usage', '')
    if usage not in ('ENiagaraScriptUsage::SystemSpawnScript', 'ENiagaraScriptUsage::SystemUpdateScript'):
        raise ValueError(f'expected system script Usage, got {usage!r}')
    vm = vm_properties(tags['CachedScriptVM'])
    store = vm_properties(tags['ScriptExecutionParamStore'])
    code = bytes.fromhex(vm['ByteCode']['hex'])
    literals = bytes.fromhex(vm['ScriptLiterals']['hex'])
    parameter_size = store.get('ParameterSize', 0)
    if not isinstance(parameter_size, int) or parameter_size < 0:
        raise ValueError('invalid execution parameter size')
    base = 32 + parameter_size
    names, arities = opcode_profile()
    functions = vm.get('CalledVMExternalFunctions', {}).get('values', [])
    rows = decode_bytecode(code, functions, vm['NumTempRegisters'], names, arities)
    external_constant_operands = {}
    for row in rows:
        operands = row.get('sources', []) + ([row['source']] if 'source' in row else [])
        for operand in operands:
            if 'constant' not in operand:
                continue
            offset = operand['constant']
            if offset % 4:
                raise ValueError(f'unaligned constant offset {offset} at {row["offset"]}')
            if offset >= base:
                local = offset - base
                if local + 4 > len(literals):
                    raise ValueError(f'literal offset {local} out of bounds at {row["offset"]}')
                value = struct.unpack_from('<f', literals, local)[0]
                operand.update(literal=local, i32=struct.unpack_from('<i', literals, local)[0],
                               f32=value if math.isfinite(value) else None)
        if row['op'] == 'external_func_call':
            for raw in row.get('inputs', []):
                if raw & 0x8000 or raw < base:
                    continue
                if raw % 4:
                    raise ValueError(f'unaligned external constant offset {raw} at {row["offset"]}')
                local = raw - base
                if local + 4 > len(literals):
                    raise ValueError(f'external literal offset {local} out of bounds at {row["offset"]}')
                value = struct.unpack_from('<f', literals, local)[0]
                external_constant_operands[raw] = {
                    'constant': raw, 'literal': local,
                    'i32': struct.unpack_from('<i', literals, local)[0],
                    'f32': value if math.isfinite(value) else None,
                }
    result = {'usage': usage, 'bytecodeBytes': len(code), 'literalBytes': len(literals),
              'registerCount': vm['NumTempRegisters'], 'externalParameterSize': parameter_size,
              'literalBase': base, 'instructions': rows}
    if external_constant_operands:
        result['external_constant_operands'] = external_constant_operands
    return result


_EXECUTION_PARAM_TYPES = {
    '/Script/Niagara.NiagaraFloat': ('f', ('',)),
    '/Script/Niagara.NiagaraInt32': ('i', ('',)),
    '/Script/Niagara.NiagaraBool': ('i', ('',)),
    '/Script/Niagara.ENiagaraExecutionState': ('i', ('',)),
    '/Script/Niagara.ENiagaraExecutionStateSource': ('i', ('',)),
    '/Script/CoreUObject.Vector2D': ('f', ('.x', '.y')),
    '/Script/CoreUObject.Vector': ('f', ('.x', '.y', '.z')),
    '/Script/CoreUObject.Vector4': ('f', ('.x', '.y', '.z', '.w')),
    '/Script/CoreUObject.Quat': ('f', ('.x', '.y', '.z', '.w')),
    '/Script/CoreUObject.LinearColor': ('f', ('.r', '.g', '.b', '.a')),
}


def _execution_constants(properties, metadata, vm):
    """Name supported scalar execution-store offsets, without inventing values."""
    constants = {'0': 'Engine.DeltaTime'}
    store = {tag['name']: tag.get('value') for tag in properties.get('script_execution_param_store', [])}
    entries = store.get('SortedParameterOffsets') or {}
    if entries.get('count', 0) != len(entries.get('values', [])):
        raise ValueError('invalid execution parameter offsets')
    imports = {entry['packageIndex']: entry.get('path') for entry in metadata.get('imports', [])}
    occupied = set()
    for entry in entries.get('values', []):
        fields = {tag['name']: tag.get('value') for tag in entry.get('typeDefinition', [])}
        typ = imports.get(fields.get('ClassStructOrEnum'))
        spec = _EXECUTION_PARAM_TYPES.get(typ)
        if spec is None:
            continue
        _, suffixes = spec
        # Data interfaces and objects use separate tables whose offsets can
        # overlap the scalar execution bytes.
        offset = entry.get('offset')
        if type(offset) is not int or offset < 0 or offset % 4:
            raise ValueError('invalid scalar execution parameter offsets')
        name = entry.get('name')
        if (offset + 4 * len(suffixes) > vm['externalParameterSize']
                or not isinstance(name, str) or not name):
            raise ValueError('invalid execution parameter')
        for i, suffix in enumerate(suffixes):
            lane = offset + 4 * i
            if lane in occupied:
                raise ValueError('overlapping execution parameter offsets')
            occupied.add(lane)
            constants[str(32 + lane)] = name + suffix
    return constants


def extract_script_constants(properties, metadata):
    """Extract cooked Constants.* rapid-iteration defaults from a script store."""
    store = {tag['name']: tag.get('value') for tag in properties.get('script_execution_param_store', [])}
    entries = store.get('SortedParameterOffsets') or {}
    param_data = store.get('ParameterData')
    if not entries.get('values') or not isinstance(param_data, dict) or 'hex' not in param_data:
        return {}
    raw = bytes.fromhex(param_data['hex'])
    imports = {entry['packageIndex']: entry.get('path') for entry in metadata.get('imports', [])}
    result = {}
    for entry in entries.get('values', []):
        name = entry.get('name')
        if not isinstance(name, str) or not name.startswith('Constants.'):
            continue
        fields = {tag['name']: tag.get('value') for tag in entry.get('typeDefinition', [])}
        spec = _EXECUTION_PARAM_TYPES.get(imports.get(fields.get('ClassStructOrEnum')))
        if spec is None:
            continue
        fmt, suffixes = spec
        offset = entry.get('offset')
        if type(offset) is not int or offset < 0 or offset % 4 or offset + 4 * len(suffixes) > len(raw):
            continue
        values = struct.unpack_from('<' + fmt * len(suffixes), raw, offset)
        if fmt == 'f' and not all(math.isfinite(v) for v in values):
            continue
        if len(suffixes) == 1:
            result[name] = values[0]
        else:
            result[name] = list(values)
            for suffix, value in zip(suffixes, values, strict=True):
                result[name + suffix] = value
    return result


def _cached_hlsl(package):
    marker = b'// Shader generated by Niagara HLSL Translator'
    offset = package.find(marker)
    while offset >= 0:
        if offset >= 4:
            length = struct.unpack_from('<i', package, offset - 4)[0]
            end = offset + length
            if len(marker) < length <= 4 * 1024 * 1024 and end <= len(package) and package[end - 1] == 0:
                data = package[offset:end - 1]
                if b'\0' not in data and b'OutputData' in data:
                    try:
                        yield data.decode('utf-8')
                    except UnicodeDecodeError:
                        pass
        offset = package.find(marker, offset + len(marker))


def recover_schedules(update, creator_asset, engine_source, groups, values):
    """Resolve requested (emitter, module-kind, output-group) bindings."""
    data, metadata = update
    properties = decode_properties(data, metadata)
    vm = decode_report(properties, engine_source)
    if vm["usage"] != 'ENiagaraScriptUsage::SystemUpdateScript':
        raise ValueError("Spawn scheduling must come from SystemUpdateScript")
    constants = _execution_constants(properties, metadata, vm)
    bindings = {'constants': constants, 'values': values}
    resolvers = {'burst': resolve_initial_burst, 'rate': resolve_continuous_rate,
                 'windowed_rate': resolve_continuous_rate}
    candidates, failures = [], set()
    for source in _cached_hlsl(creator_asset.read_bytes()):
        try:
            report = lift(vm, source, constants)
        except ValueError:
            continue
        schedules = {}
        for emitter, (kind, name) in groups.items():
            try:
                result = resolvers[kind](report, name, bindings)
            except ValueError as error:
                failures.add(str(error))
                break
            if result['status'] != 'resolved':
                failures.add(result.get('reason', 'unknown schedule error'))
                break
            if kind == 'windowed_rate':
                window = resolve_rate_window(report, result)
                if window['status'] != 'resolved':
                    failures.add(window.get('reason', 'unknown emission window'))
                    break
                result['window'] = window
            schedules[emitter] = result
        if len(schedules) == len(groups):
            candidates.append(schedules)
    if not candidates:
        detail = "; ".join(sorted(failures)) or "no matching cached HLSL dataset layout"
        raise ValueError(f"Could not resolve the cooked spawn schedule ({detail})")
    # Node IDs have meaning only within their own VM lift.
    def comparable(schedules):
        return {emitter: {key: value for key, value in result.items() if key != 'gate_node'}
                for emitter, result in schedules.items()}
    if any(comparable(item) != comparable(candidates[0]) for item in candidates[1:]):
        raise ValueError("Multiple Creator Kit dataset interpretations give different schedules")
    return candidates[0]


def _always_active_window(report, result, emitter):
    """Prove the normal infinite emitter loop and active execution state."""
    nodes, outputs = report['nodes'], report.get('outputs', {})
    def op(i, code):
        n = nodes[i]
        if n.get('op') != code: raise ValueError(code)
        return n['args']
    def lit(i, value, integer=False):
        n = nodes[i]
        return n['kind'] == 'literal' and n['i32' if integer else 'f32'] == value
    def named(i, name):
        return nodes[i].get('name') == name and nodes[i]['kind'] in ('dataset_input', 'parameter')
    try:
        age, zero = op(result['gate_node'], 'cmpge')
        if not lit(zero, 0) or age != outputs[emitter + '.LoopedAge']: return None
        _, residual, residual2 = op(age, 'select')
        if residual != residual2: return None
        accumulated, product = op(residual, 'sub')
        converted, duration = op(product, 'mul')
        count, = op(converted, 'i2f')
        quotient, zero = op(count, 'maxi')
        if not lit(zero, 0, True): return None
        quotient, = op(quotient, 'f2i')
        num, den = op(quotient, 'div')
        if num != accumulated or den != duration: return None
        dt, previous = op(accumulated, 'add')
        if not named(dt, 'Engine.DeltaTime') or not named(previous, emitter + '.LoopedAge'): return None
        first, initial, saved = op(duration, 'select')
        age_input, zero = op(first, 'cmpeq')
        if not named(age_input, emitter + '.Age') or not lit(zero, 0): return None
        if not named(saved, emitter + '.CurrentLoopDuration'): return None
        d = nodes[initial]
        if d['kind'] != 'literal' or d['f32'] is None or d['f32'] <= 0: return None
        duration_output = outputs.get(emitter + '.CurrentLoopDuration')
        _, d1, d2 = op(duration_output, 'select')
        if d1 != duration or d2 != duration: return None
        normal = {'System.ExecutionState': 0, 'System.ExecutionStateSource': 0,
                  'Engine.Owner.ExecutionState': 0, emitter + '.ExecutionState': 0,
                  emitter + '.ExecutionStateSource': 0}
        def evaluate(i, particles):
            n = nodes[i]
            if n['kind'] == 'literal': return n['i32']
            if n['kind'] == 'dataset_input':
                if n.get('name') == 'Engine.' + emitter + '.NumParticles': return particles
                return normal[n['name']]
            code = n.get('op'); a = n.get('args', [])
            if code == 'select': return evaluate(a[1] if evaluate(a[0], particles) else a[2], particles)
            left, right = (evaluate(x, particles) for x in a)
            return {'logic_and': lambda: bool(left) and bool(right),
                    'cmplei': lambda: left <= right, 'cmpneqi': lambda: left != right,
                    'cmpeqi': lambda: left == right, 'cmpgti': lambda: left > right}[code]()
        for target in ('System.ExecutionState', emitter + '.ExecutionState'):
            for particles in (0, 1):
                if evaluate(outputs[target], particles) != 0: return None
        return {'status': 'resolved', 'start_seconds': 0.0, 'end_seconds': None,
                'bounds_kind': 'always active', 'gate_node': result['gate_node'],
                'assumptions': 'normal active owner, default initial loop age, positive finite frame steps and loop duration, finite in-range arithmetic, and normal ticking'}
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def resolve_asset_schedules(update, creator_asset, engine_source, emitter_aliases, runtime_values, *,
                            spawn=None, spawn_order=None, capture_system_curve=None, layouts=None,
                            shader_outputs=None, runtime_inputs=None):
    """Discover one supported schedule per owner from matching HLSL and shipping VM.

    emitter_aliases maps cooked owner names to lists of exact HLSL emitter aliases.
    Runtime values must be explicitly supplied; no parameter values are guessed.
    All matching dataset interpretations must agree, including output group names.
    """
    if not emitter_aliases or not isinstance(emitter_aliases, dict):
        raise ValueError('emitter_aliases must map cooked owners to HLSL aliases')
    alias_owners = {}
    for owner, aliases in emitter_aliases.items():
        if not isinstance(aliases, (list, tuple)) or not aliases:
            raise ValueError(f'{owner}: expected a nonempty alias list')
        for alias in aliases:
            if not isinstance(alias, str) or not alias:
                raise ValueError(f'{owner}: invalid emitter alias')
            if alias in alias_owners and alias_owners[alias] != owner:
                raise ValueError(f'Emitter alias {alias} belongs to multiple owners')
            alias_owners[alias] = owner
    data, metadata = update
    properties = decode_properties(data, metadata)
    vm = decode_report(properties, engine_source)
    if vm['usage'] != 'ENiagaraScriptUsage::SystemUpdateScript':
        raise ValueError('Spawn scheduling must come from SystemUpdateScript')
    constants = _execution_constants(properties, metadata, vm)
    curves = {}
    if capture_system_curve is not None:
        interfaces = properties.get('data_interfaces', {})
        compiled = interfaces.get('vm_info') or {}
        defaults = interfaces.get('default_interfaces') or {}
        cv, dv = compiled.get('values', []), defaults.get('values', [])
        if compiled.get('count', 0) != len(cv) or defaults.get('count', 0) != len(dv) or len(cv) != len(dv):
            raise ValueError('mismatched system interface arrays')
        called = {r.get('owner') for r in vm['instructions'] if r['op'] == 'external_func_call' and r['functionName'] == 'SampleCurve'}
        pending_curves = {}
        for c, d in zip(cv, dv):
            c, d = ({x['name']: x.get('value') for x in tags} for tags in (c, d))
            name = c.get('Name')
            if name not in called: continue
            ref = d.get('DataInterface')
            pending_curves.setdefault(name, []).append((d.get('Name'), ref))
        class LazyCurves(dict):
          def get(self, name, default=None):
            if name in self: return self[name]
            candidates = pending_curves.get(name, [])
            if not candidates: return default
            if len(candidates) != 1:
                raise ValueError('ambiguous system curve interface ' + str(name))
            default_name, ref = candidates[0]
            if name != default_name or type(ref) is not int or ref <= 0:
                raise ValueError('invalid system curve interface ' + str(name))
            data_curve, meta_curve = capture_system_curve(ref - 1, 'NiagaraDataInterfaceCurve')
            tags = decode_properties(data_curve, meta_curve)['properties']
            lut_flags = [x for x in tags if x['name'] == 'bUseLUT']
            if len(lut_flags) > 1 or (lut_flags and (lut_flags[0].get('type') != 'BoolProperty' or lut_flags[0].get('value') is not True)):
                raise ValueError('system curve does not use LUT')
            self[name] = decode_curve(data_curve, meta_curve)
            return self[name]
        curves = LazyCurves()
    bindings = {'constants': constants, 'values': runtime_values, 'system_curves': curves}
    candidates, failures = [], []
    if layouts is None:
        sources = spawn_sources = list(_cached_hlsl(creator_asset.read_bytes()))
    else:
        sources = [layouts['SystemUpdateScript']]
        spawn_sources = [layouts['SystemSpawnScript']] if spawn is not None else []
    spawn_vm = None
    if spawn is not None:
        spawn_vm = decode_report(decode_properties(*spawn), engine_source)
        if spawn_vm['usage'] != 'ENiagaraScriptUsage::SystemSpawnScript':
            raise ValueError('Expected SystemSpawnScript')
    for source in sources:
        try:
            report = lift(vm, source, constants)
        except ValueError:
            continue
        schedules = {}
        for owner, aliases in emitter_aliases.items():
            matches = [(g, alias) for g in report['schedules'] for alias in set(aliases)
                       if g['name'].startswith(alias + '.')]
            if not matches or len({alias for _, alias in matches}) != 1:
                failures.append(f'{owner}: expected one emitter alias with output groups; found ' +
                                ', '.join(g['name'] + ' (' + alias + ')' for g, alias in matches))
                break
            alias = matches[0][1]
            owner_bindings = {**bindings, 'inputs': (runtime_inputs or {}).get(owner, {})}
            names = [g['name'] for g, _ in matches]
            if len(names) > 1:
                ordered = (spawn_order or {}).get(owner)
                if not isinstance(ordered, (list, tuple)) or len(ordered) != len(names) or set(ordered) != set(names):
                    failures.append(f'{owner}: multiple groups require verified cooked SpawnAttributes order')
                    break
                names = list(ordered)
            name = names[0]
            result = None
            requested_outputs = (shader_outputs or {}).get(owner, [])
            if len(names) == 1 and not requested_outputs:
                burst = resolve_initial_burst(report, name, bindings)
                rate = resolve_continuous_rate(report, name, bindings)
                successes = [r for r in (burst, rate) if r['status'] == 'resolved']
                if len(successes) == 1:
                    result = successes[0]
                    if result['kind'] == 'continuous_rate':
                        window = resolve_rate_window(report, result)
                        if window['status'] != 'resolved':
                            window = _always_active_window(report, result, alias)
                        if window is None or window['status'] != 'resolved':
                            result = None
                        else:
                            result['window'] = window
            if result is None:
                try:
                    if spawn_vm is None:
                        raise ValueError('cooked SystemSpawnScript required for state initialization')
                    spawn_reports = []
                    for spawn_source in spawn_sources:
                        try:
                            spawn_reports.append(lift(spawn_vm, spawn_source, constants))
                        except ValueError:
                            continue
                    if not spawn_reports:
                        raise ValueError('no matching SystemSpawnScript dataset layout')
                    if len(names) == 1 and '.SpawnPerUnit.' in name:
                        variants = [resolve_distance_spawn(report, sr, name, bindings, alias) for sr in spawn_reports]
                    else:
                        variants = [resolve_named_schedule(sr, report, [alias], owner_bindings,
                                                           group_order=names, shader_outputs=requested_outputs,
                                                           validate_output_types=False) for sr in spawn_reports]
                        for variant in variants:
                            variant.pop('emitter_alias')
                    if any(item != variants[0] for item in variants[1:]):
                        raise ValueError('ambiguous cooked initial state')
                    result = variants[0]
                except (ValueError, KeyError) as error:
                    failures.append(f'{owner}: {names}: unsupported stateful schedule: {error}')
                    break
            if result['kind'] == 'stateful_spawn':
                def uses_motion(value):
                    if isinstance(value, dict):
                        return (str(value.get('input', '')).startswith(('owner_position_', 'previous_owner_position_'))
                                or any(uses_motion(v) for v in value.values()))
                    return isinstance(value, list) and any(uses_motion(v) for v in value)
                result['owner_motion'] = uses_motion(result['stateful_spawn'])
            result['output_group'] = name
            result['emitter_alias'] = alias
            schedules[owner] = result
        if len(schedules) == len(emitter_aliases):
            candidates.append(schedules)
    if failures:
        raise ValueError('Could not resolve cooked spawn schedules: ' + '; '.join(sorted(set(failures))))
    if not candidates:
        raise ValueError('Could not resolve cooked spawn schedules: no matching named dataset layout')
    def comparable(schedules):
        def clean(value):
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items() if k != 'gate_node'}
            return value
        return clean(schedules)
    if any(comparable(item) != comparable(candidates[0]) for item in candidates[1:]):
        raise ValueError('Multiple Creator Kit dataset interpretations give different schedules')
    return candidates[0]


def recover_vm_parameters(spawn, update, creator_asset, engine_source, *, layouts=None):
    """Return stable defaults and unambiguous named scalar VM outputs.

    Every matching HLSL interpretation must agree on name, scalar type and value.
    Values are defaults only; runtime overrides are not represented.
    """
    reports = []
    hlsl_sources = list(_cached_hlsl(creator_asset.read_bytes())) if layouts is None else None
    for capture, usage in ((spawn, 'SystemSpawnScript'), (update, 'SystemUpdateScript')):
        data, metadata = capture
        vm = decode_report(decode_properties(data, metadata), engine_source)
        if vm['usage'] != 'ENiagaraScriptUsage::' + usage:
            raise ValueError('Expected ' + usage)
        matches = []
        for source in (hlsl_sources if layouts is None else [layouts[usage]]):
            try:
                report = lift(vm, source, {'0': 'Engine.DeltaTime'})
                _, outputs = parse_hlsl(source) if isinstance(source, str) else source
            except ValueError:
                continue
            typed = {}
            ambiguous = set()
            for key, name in outputs.items():
                if name in typed:
                    ambiguous.add(name)
                typed[name] = (key[1], report['nodes'][report['outputs'][name]])
            for name in ambiguous:
                del typed[name]
            matches.append(typed)
        if not matches:
            raise ValueError('No matching named dataset layout for ' + usage)
        reports.append(matches)
    def literal(typ, node):
        if node['kind'] != 'literal':
            return None
        value = node['f32' if typ == 'float' else 'i32']
        if value is None or typ == 'float' and not math.isfinite(value):
            return None
        return value
    def interpretation(spawn_fields, update_fields):
        values = {}
        for name in spawn_fields.keys() & update_fields.keys():
            typ, first = spawn_fields[name]
            other_type, later = update_fields[name]
            if typ != other_type:
                continue
            value = literal(typ, first)
            if value is None:
                continue
            carried = (later['kind'] == 'dataset_input' and later.get('name') == name
                       and later.get('type') == typ)
            later_value = literal(typ, later)
            if carried or later_value is not None and later['i32'] == first['i32']:
                values[name] = (typ, first['i32'], value)
        return values
    interpretations = [interpretation(a, b) for a in reports[0] for b in reports[1]]
    first = interpretations[0]
    defaults = {name: value for name, (typ, bits, value) in first.items()
                if all(other.get(name) == (typ, bits, value) for other in interpretations[1:])}
    first_layout, *other_layouts = (*reports[0], *reports[1])
    outputs = {name: typ for name, (typ, _) in first_layout.items()
               if all(name in layout and layout[name][0] == typ for layout in other_layouts)}
    return defaults, outputs
