"""Lift cooked Niagara system VM output into a conservative scalar dependency graph.

The optional cached Kit HLSL supplies dataset names, not VM values. Its complete
output layout must match the VM; this is a necessary consistency check, not a
proof that two independently captured scripts are equivalent. Use a matching
asset/script/version. Constant offsets without an explicit name map remain
unknown, even when their numerical value resembles a literal.
"""


import hashlib
import math
import re
import random
from functools import cache


_IO = re.compile(r'(?:(Context\.Map\.[\w.]+)\s*=\s*InputData(Float|Int|Bool)\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)|OutputData(Float|Int|Bool)\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*\w+\s*,\s*(Context\.Map\.[\w.]+)\s*\))', re.S)


_FIELDS = {'Count', 'InterpStartDt', 'IntervalDt', 'SpawnGroup'}


def scalar_type(s):
    return 'float' if s.lower() == 'float' else 'int32'


def parse_hlsl(text):
    inputs, outputs = {}, {}
    for m in _IO.finditer(text):
        name, typ, ds, comp, otyp, ods, ocomp, oname = m.groups()
        dest = inputs if name else outputs
        key = (int(ds or ods), scalar_type(typ or otyp), int(comp or ocomp))
        value = (name or oname).removeprefix('Context.Map.')
        if key in dest and dest[key] != value:
            raise ValueError(f'ambiguous HLSL dataset component {key}')
        dest[key] = value
    if not outputs:
        raise ValueError('no named HLSL outputs found')
    return inputs, outputs


def lift(vm, source, constants=None):
    """Lift a VM using cached HLSL or a verified (inputs, outputs) layout."""
    rows = vm['instructions']
    inputs, outputs = parse_hlsl(source) if isinstance(source, str) else source
    actual = [(r['dataset'], scalar_type(r['op'].split('_')[-1]), r['component'])
              for r in rows if r['op'].startswith('outputdata_')]
    if len(actual) != len(set(actual)) or set(actual) != set(outputs):
        raise ValueError('Named layout and VM output components differ or contain duplicates')
    actual_inputs = {(r['dataset'], scalar_type(r['op'].split('_')[-1]), r['component'])
                     for r in rows if r['op'].startswith('inputdata_')}
    missing_inputs = actual_inputs - inputs.keys()
    if missing_inputs:
        sample = ', '.join(f'dataset {dataset} {kind} {component}'
                           for dataset, kind, component in sorted(missing_inputs)[:8])
        extra = f' and {len(missing_inputs) - 8} more' if len(missing_inputs) > 8 else ''
        raise ValueError(f'Named layout does not identify VM inputs {sample}{extra}')
    constants = {int(k): v for k, v in (constants or {}).items()}
    nodes, registers, writes, external_calls = [], {}, {}, []

    def node(**kwargs):
        nodes.append(kwargs)
        return len(nodes) - 1

    def operand(o):
        if 'register' in o:
            r = o['register']
            if r not in registers:
                return node(kind='unresolved_register', register=r)
            return registers[r]
        offset = o['constant']
        if 'literal' in o:
            return node(kind='literal', offset=offset, literalOffset=o['literal'],
                        i32=o['i32'], f32=o['f32'] if o['f32'] is not None and math.isfinite(o['f32']) else None)
        name = constants.get(offset)
        return node(kind='parameter' if name else 'unresolved_constant',
                    offset=offset, **({'name': name} if name else {}))

    for row in rows:
        op = row['op']
        if op.startswith('inputdata_'):
            key = (row['dataset'], scalar_type(op.split('_')[-1]), row['component'])
            registers[row['destination']] = node(kind='dataset_input', dataset=key[0],
                type=key[1], component=key[2], name=inputs.get(key), offset=row['offset'])
        elif op.startswith('outputdata_'):
            key = (row['dataset'], scalar_type(op.split('_')[-1]), row['component'])
            writes[key] = operand(row['source'])
        elif 'sources' in row and 'destination' in row:
            args = [operand(x) for x in row['sources']]
            registers[row['destination']] = node(kind='operation', op=op, args=args, offset=row['offset'])
        elif op == 'external_func_call':
            # Capture arguments before replacing outputs: a call may reuse an
            # input or unrelated temporary as its destination.
            owner = row.get('owner') or ''
            cancel = (
                isinstance(owner, str) and owner.endswith('.VFX Function Library')
                and 0 <= row['functionIndex'] < len(vm.get('external_functions', ()))
                and vm['external_functions'][row['functionIndex']].get('name') == 'VFXSpawnCancelRate'
                and len(row['inputs']) == 2 and not row['inputs'][1] & 0x8000
                and row['functionName'] == 'VFXSpawnCancelRate'
                and len(row['outputs']) == 1 and row['inputs'][0] & 0x8000
            )
            call_inputs = [
                operand({"register": raw & 0x7fff} if raw & 0x8000 else
                        vm.get("external_constant_operands", {}).get(raw, {"constant": raw}))
                for raw in row["inputs"]
            ]
            external_calls.append({"offset": row["offset"], "name": row["functionName"],
                                   "owner": row.get("owner"), "arguments": call_inputs})
            channels = {"SampleCurve": 1, "SampleVector2DCurve": 2,
                        "SampleVectorCurve": 3, "SampleColorCurve": 4}.get(row["functionName"])
            if channels != len(row["outputs"]) or len(call_inputs) != 1:
                channels = None
            for channel, out in enumerate(row["outputs"]):
                if out & 0x7fff != 0x7fff:
                    if cancel:
                        registers[out & 0x7fff] = node(kind='operation', op='vfx_spawn_cancel_rate',
                                                      args=call_inputs, offset=row['offset'])
                    elif channels is not None:
                        registers[out & 0x7fff] = node(kind="curve_sample", owner=row.get("owner"),
                            channel=channel, channels=channels, args=call_inputs, offset=row["offset"])
                    else:
                        registers[out & 0x7fff] = node(kind='unresolved_external',
                            function=row['functionName'], owner=row.get('owner'), args=call_inputs, offset=row['offset'],
                            channel=channel, channels=len(row['outputs']))
        elif op in ('acquireindex', 'exec_index'):
            registers[row['destination']] = node(kind='unresolved_index', op=op, offset=row['offset'])
        elif op in ('update_id', 'acquire_id'):
            for reg in row['registers']:
                registers[reg] = node(kind='unresolved_id', op=op, offset=row['offset'])
        elif op not in ('enter_stat_scope', 'exit_stat_scope', 'done'):
            raise ValueError(f'unsupported VM instruction {op} at {row.get("offset")}')

    groups = {}
    for key, name in outputs.items():
        prefix, dot, field = name.rpartition('.')
        if dot and field in _FIELDS:
            groups.setdefault(prefix, {})[field] = (key, writes[key])
    schedules = []
    for name, fields in groups.items():
        if set(fields) != _FIELDS:
            continue
        roots = {field: value[1] for field, value in fields.items()}
        seen = set()
        def visit(n):
            if n in seen: return
            seen.add(n)
            for arg in nodes[n].get('args', []): visit(arg)
        for root in roots.values(): visit(root)
        ops = {nodes[n].get('op') for n in seen}
        unresolved = [n for n in sorted(seen) if nodes[n]['kind'].startswith('unresolved')]
        # Names and coarse graph signatures are only candidate labels. The
        # underlying graph remains the authoritative result, not a fitted rate.
        classification = 'unclassified'
        interval = nodes[roots['IntervalDt']]
        zero_interval = interval['kind'] == 'literal' and interval['i32'] == 0
        if not unresolved and 'select' in ops and 'f2i' in ops:
            if 'SpawnBurst_Instantaneous' in name and zero_interval and {'sub', 'cmplt'} <= ops:
                classification = 'instantaneous_burst_candidate'
            elif 'SpawnRate' in name and {'div', 'floor'} <= ops and not zero_interval:
                classification = 'continuous_rate_candidate'
        schedules.append({'name': name, 'classification': classification, 'fields': roots,
                          'dependencies': sorted(seen), 'unresolved': unresolved})
    return {'usage': vm.get('usage'), 'nodes': nodes, 'schedules': schedules, 'external_calls': external_calls,
            'outputs': {outputs[key]: value for key, value in writes.items()},
            'output_types': {outputs[key]: key[1] for key in writes},
            'notes': ['HLSL output layout equality does not prove script identity.',
                      'Candidate labels require semantic verification; no parameter values are inferred.']}


def resolve_stateful_spawn(report, spawn_report, group_names, bindings, emitter, *,
                           emitter_outputs=None, shader_outputs=()):
    """Lower supported cooked VM graphs into simultaneous prior-frame state updates.

    This is an expression translation, not a claim that the cached HLSL layout
    proves script identity. Owner execution is assumed active; scalability and
    reactivation semantics outside the captured VM are not represented.
    """
    nodes, outputs = report['nodes'], report['outputs']
    if emitter_outputs is not None and shader_outputs:
        raise ValueError('Emitter renderer outputs and particle shader inputs use separate simulation modes')
    deactivate_at = bindings.get('owner_deactivate_at')
    if deactivate_at is not None and (type(deactivate_at) not in (int, float)
                                      or not math.isfinite(deactivate_at) or deactivate_at < 0):
        raise ValueError('owner deactivation time must be finite and nonnegative')
    if (not group_names and emitter_outputs is None) or len(set(group_names)) != len(group_names):
        raise ValueError('expected distinct output groups')
    if emitter_outputs is not None and (group_names or not emitter_outputs or len(set(emitter_outputs)) != len(emitter_outputs)):
        raise ValueError('expected distinct emitter output names without spawn groups')
    groups = []
    for group_name in group_names:
        matches = [g for g in report['schedules'] if g['name'] == group_name]
        if len(matches) != 1 or not group_name.startswith(emitter + '.'):
            raise ValueError('expected one output group belonging to emitter')
        groups.append(matches[0]['fields'])
    constants = {int(k): v for k, v in bindings.get('constants', {}).items()}
    values = bindings.get('values', {})
    preview_inputs = bindings.get('inputs', {})
    state, compiling = {}, set()
    uses_preview_random = False
    uses_initial_preview_random = False
    used_curves = set()
    baked_user_params = set()
    def bound_value(name):
        # Unreal FName identifiers compare case-insensitively. Restrict this
        # fallback to ASCII names; reject colliding user bindings rather than
        # guessing which value should win.
        if not isinstance(name, str): return False, None
        matches = [value for key, value in values.items()
                   if isinstance(key, str) and key.isascii() and name.isascii()
                   and key.lower() == name.lower()]
        if len(matches) > 1: raise ValueError('ambiguous case-insensitive VM binding ' + name)
        if matches: return True, matches[0]
        return (True, values[name]) if name in values else (False, None)
    def bound_preview_input(name):
        if not isinstance(name, str) or not preview_inputs:
            return False, None
        if name in preview_inputs:
            return True, preview_inputs[name]
        if name.isascii():
            matches = [value for key, value in preview_inputs.items()
                       if isinstance(key, str) and key.isascii() and key.lower() == name.lower()]
            if len(matches) > 1:
                raise ValueError('ambiguous case-insensitive VM preview input ' + name)
            if matches:
                return True, matches[0]
        return False, None
    def op(code, *args):
        # Simplify only identities that do not change floating-point arithmetic.
        if code == 'select':
            if isinstance(args[0], bool): return args[1] if args[0] else args[2]
            if type(args[0]) is int: return args[1] if args[0] != 0 else args[2]
            if args[1] == args[2]: return args[1]
        if code in ('bool_and', 'bool_or'):
            if isinstance(args[0], bool):
                return args[1] if args[0] == (code == 'bool_and') else args[0]
            if isinstance(args[1], bool):
                return args[0] if args[1] == (code == 'bool_and') else args[1]
        if code in ('eq', 'ne', 'lt', 'le', 'gt', 'ge') and all(type(x) in (int, float) for x in args):
            a, b = args
            return {'eq': a == b, 'ne': a != b, 'lt': a < b, 'le': a <= b, 'gt': a > b, 'ge': a >= b}[code]
        return {'op': code, 'args': list(args)}
    @cache
    def initial_value(i, expected='FLOAT'):
        nonlocal uses_initial_preview_random
        n = spawn_report['nodes'][i]
        kind = n['kind']
        if kind == 'literal':
            value = n['i32'] if expected in ('INT', 'BOOLEAN') else n['f32']
            if value is None or not math.isfinite(value): raise ValueError('invalid cooked initial literal')
            return bool(value) if expected == 'BOOLEAN' else value
        if kind == 'dataset_input':
            name = n.get('name')
            found, value = bound_value(name)
            if found and isinstance(name, str) and name.casefold().startswith('user.'):
                baked_user_params.add(name)
            if not found and name and '.' in name:
                base, axis = name.rsplit('.', 1)
                axis = axis.lower()
                found, vector = bound_value(base)
                if found and axis in ('x', 'y', 'z', 'w') and isinstance(vector, (list, tuple)):
                    index = 'xyzw'.index(axis)
                    found = index < len(vector)
                    value = vector[index] if found else None
                    if found and base.casefold().startswith('user.'):
                        baked_user_params.add(name)
            if not found and name in (
                'Engine.Owner.Position.x', 'Engine.Owner.Position.y', 'Engine.Owner.Position.z',
                'Engine.Owner.Velocity.x', 'Engine.Owner.Velocity.y', 'Engine.Owner.Velocity.z',
                'Engine.Owner.Rotation.x', 'Engine.Owner.Rotation.y', 'Engine.Owner.Rotation.z',
            ):
                found, value = True, 0.0
            elif not found and name in (
                'Engine.Owner.Scale.x', 'Engine.Owner.Scale.y', 'Engine.Owner.Scale.z',
                'Engine.Owner.Rotation.w',
            ):
                found, value = True, 1.0
            if not found or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('unbound cooked initial input ' + str(name))
            return value
        if kind == 'operation':
            code, a = n['op'], n['args']
            if code == 'select': return initial_value(a[1] if initial_value(a[0], 'BOOLEAN') else a[2], expected)
            if code == 'random':
                uses_initial_preview_random = True
                seed = values.get('Engine.Preview.SystemRandomSeed', 0)
                if type(seed) is not int: raise ValueError('invalid preview random seed')
                key = (emitter + ':spawn:' + str(n['offset']) + ':' + str(seed)).encode('utf-8')
                salt = int.from_bytes(hashlib.blake2s(key, digest_size=8).digest(), 'little')
                return random.Random(salt).random() * initial_value(a[0])
            if code in ('min', 'max'):
                select = min if code == 'min' else max
                return select(*(initial_value(j) for j in a))
            if code == 'mad':
                x, y, z = (initial_value(j) for j in a)
                return x * y + z
            if code == 'select':
                c = initial_value(a[0], 'BOOLEAN')
                return initial_value(a[1], expected) if c else initial_value(a[2], expected)
            if code in ('bit_and', 'bit_or', 'bit_xor', 'shl', 'shr', 'bit_lshift', 'bit_rshift',
                        'addi', 'subi', 'muli', 'divi', 'modi',
                        'cmplti', 'cmpgti', 'cmpeqi', 'cmpneqi', 'cmplei', 'cmpgei'):
                x, y = (int(initial_value(j, 'INT')) for j in a)
                return {'bit_and': lambda: x & y, 'bit_or': lambda: x | y, 'bit_xor': lambda: x ^ y,
                        'shl': lambda: x << (y & 31), 'shr': lambda: (x & 0xffffffff) >> (y & 31),
                        'bit_lshift': lambda: x << (y & 31), 'bit_rshift': lambda: (x & 0xffffffff) >> (y & 31),
                        'addi': lambda: x + y, 'subi': lambda: x - y, 'muli': lambda: x * y,
                        'divi': lambda: int(x / y) if y else 0, 'modi': lambda: x % y if y else 0,
                        'cmplti': lambda: x < y, 'cmpgti': lambda: x > y, 'cmpeqi': lambda: x == y,
                        'cmpneqi': lambda: x != y, 'cmplei': lambda: x <= y, 'cmpgei': lambda: x >= y}[code]()
            if code in ('bit_not', 'b2i', 'i2b'):
                if code == 'bit_not':
                    return ~int(initial_value(a[0], 'INT'))
                if code == 'b2i':
                    return 1 if initial_value(a[0], 'BOOLEAN') else 0
                return bool(initial_value(a[0], 'INT'))
            if code in ('i2f', 'f2i', 'sin', 'cos', 'abs', 'neg', 'floor', 'ceil', 'sqrt', 'rsq'):
                x = initial_value(a[0], 'INT' if code == 'i2f' else 'FLOAT')
                return {'i2f': lambda: float(x), 'f2i': lambda: int(x),
                        'sin': lambda: math.sin(x), 'cos': lambda: math.cos(x),
                        'abs': lambda: abs(x), 'neg': lambda: -x,
                        'floor': lambda: math.floor(x), 'ceil': lambda: math.ceil(x),
                        'sqrt': lambda: math.sqrt(max(0.0, x)),
                        'rsq': lambda: 1.0 / math.sqrt(max(1e-12, x))}[code]()
            if code in ('add', 'sub', 'mul', 'div', 'cmpgt', 'cmplt', 'cmpeq', 'cmpge', 'cmple', 'cmpneq'):
                x, y = (initial_value(j) for j in a)
                return {'add': lambda: x+y, 'sub': lambda: x-y, 'mul': lambda: x*y,
                        'div': lambda: x/y, 'cmpgt': lambda: x>y,
                        'cmplt': lambda: x<y, 'cmpeq': lambda: x==y,
                        'cmpge': lambda: x>=y, 'cmple': lambda: x<=y,
                        'cmpneq': lambda: x!=y}[code]()
        raise ValueError('unsupported cooked initial expression ' + str(kind) + ' ' + str(n.get('op')))
    @cache
    def lower(i, expected='FLOAT'):
        nonlocal uses_preview_random
        n = nodes[i]; kind = n['kind']
        if kind == 'literal':
            v = n['i32'] if expected in ('INT', 'BOOLEAN') else n['f32']
            if v is None or not math.isfinite(v): raise ValueError('nonfinite VM literal')
            return bool(v) if expected == 'BOOLEAN' else v
        if kind in ('parameter', 'unresolved_constant'):
            name = n.get('name') or constants.get(n.get('offset'))
            if name in ('Engine.DeltaTime', 'Engine.WorldDeltaTime'): return {'input': 'delta_time'}
            ok_input, input_expr = bound_preview_input(name)
            if ok_input:
                return input_expr
            found, value = bound_value(name)
            if not found and name and '.' in name:
                base, axis = name.rsplit('.', 1)
                axis = axis.lower()
                ok_vec, vector = bound_value(base)
                if ok_vec and isinstance(vector, (list, tuple)):
                    lanes = {2: 'xy', 3: 'xyz', 4: 'rgba' if axis in 'rgba' else 'xyzw'}.get(len(vector), '')
                    if axis in lanes:
                        found, value = True, vector[lanes.index(axis)]
            if not found: raise ValueError('unbound VM constant ' + str(name or n.get('offset')))
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError('invalid runtime value ' + str(name))
            return value
        if kind == 'dataset_input':
            name = n.get('name')
            ok_input, input_expr = bound_preview_input(name)
            if ok_input:
                return input_expr
            found, value = bound_value(name)
            if not found and name and '.' in name:
                base, axis = name.rsplit('.', 1)
                axis = axis.lower()
                found, vector = bound_value(base)
                if found and axis in ('x', 'y', 'z', 'w') and isinstance(vector, (list, tuple)):
                    index = 'xyzw'.index(axis)
                    found = index < len(vector)
                    value = vector[index] if found else None
                else:
                    found = False
            if found:
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError('invalid runtime value ' + name)
                if n['type'] == 'int32' and (int(value) != value or not -2147483648 <= value < 2147483648):
                    raise ValueError('invalid int32 runtime value ' + name)
                return int(value) if n['type'] == 'int32' else value
            if name == 'Engine.System.TickCount' and n['type'] == 'int32':
                return {'input': 'dispatch_tick'}
            if name == 'Engine.System.Age' and n['type'] == 'float32':
                return op('add', {'input': 'elapsed'}, {'input': 'delta_time'})
            if name == 'Engine.Owner.ExecutionState':
                if bindings.get('owner_execution_input', False):
                    return {'input': 'owner_execution_state'}
                if deactivate_at is None:
                    return 0
                update_time = op('add', {'input': 'elapsed'}, {'input': 'delta_time'})
                return op('select', op('ge', update_time, float(deactivate_at)), 1, 0)
            if name == 'Engine.' + emitter + '.NumParticles': return {'input': 'existing_count'}
            prefix = 'Engine.Owner.Velocity.'
            if name and name.startswith(prefix) and name[len(prefix):].lower() in ('x', 'y', 'z'):
                axis = name[-1].lower()
                return op('div', op('sub', {'input': 'owner_position_' + axis},
                                    {'input': 'previous_owner_position_' + axis}), {'input': 'delta_time'})
            pos_prefix = 'Engine.Owner.Position.'
            if name and name.startswith(pos_prefix) and name[len(pos_prefix):].lower() in ('x', 'y', 'z'):
                return {'input': 'owner_position_' + name[-1].lower()}
            # Translation-only identity owner matrices and axes (matching cooked_gpu.bind_dispatch).
            if name in ('Engine.Owner.LODDistance', 'Engine.Owner.LODDistanceFraction', 'Engine.Owner.TimeSinceRendered'):
                return 0.0
            if name and name.startswith('Engine.Owner.'):
                owner_field = name.removeprefix('Engine.Owner.')
                axis_vectors = {
                    'SystemXAxis': (1.0, 0.0, 0.0), 'SystemYAxis': (0.0, 1.0, 0.0),
                    'SystemZAxis': (0.0, 0.0, 1.0), 'Scale': (1.0, 1.0, 1.0),
                    'Rotation': (0.0, 0.0, 0.0, 1.0),
                }
                if '.' in owner_field:
                    mat_name, lane = owner_field.split('.', 1)
                    if mat_name in axis_vectors and lane.lower() in 'xyzw'[:len(axis_vectors[mat_name])]:
                        return axis_vectors[mat_name]['xyzw'.index(lane.lower())]
                    if mat_name in (
                        'SystemLocalToWorld', 'SystemWorldToLocal',
                        'SystemLocalToWorldTransposed', 'SystemWorldToLocalTransposed',
                        'SystemLocalToWorldNoScale', 'SystemWorldToLocalNoScale',
                    ):
                        parts = lane.split('.')
                        if len(parts) == 2 and parts[0].startswith('Row') and parts[0][3:] in '0123' and parts[1].lower() in 'xyzw':
                            row_i = int(parts[0][3:])
                            col_i = 'xyzw'.index(parts[1].lower())
                            transposed = mat_name.endswith('Transposed')
                            inverse = 'WorldToLocal' in mat_name
                            if not transposed and row_i == 3 and col_i < 3:
                                pos = {'input': 'owner_position_' + 'xyz'[col_i]}
                                return op('sub', 0.0, pos) if inverse else pos
                            if transposed and col_i == 3 and row_i < 3:
                                pos = {'input': 'owner_position_' + 'xyz'[row_i]}
                                return op('sub', 0.0, pos) if inverse else pos
                            return 1.0 if row_i == col_i else 0.0
            if n['dataset'] != 0 or name not in outputs:
                raise ValueError('unsupported VM input ' + str(name))
            if name not in state:
                if name in compiling: return {'input': name}
                compiling.add(name)
                initial_index = spawn_report.get('outputs', {}).get(name)
                if initial_index is None: raise ValueError('missing cooked initial state ' + name)
                typ = 'INT' if n['type'] == 'int32' else 'FLOAT'
                value = initial_value(initial_index, typ)
                if value is None or not math.isfinite(value): raise ValueError('invalid cooked initial state ' + name)
                next_expr = lower(outputs[name], typ)
                state[name] = {'type': typ, 'initial': value, 'next': next_expr}
                compiling.remove(name)
            return {'input': name}
        if kind == 'unresolved_external':
            call = (n['owner'], n['function'], n['offset'])
            results = bindings.get('external_float_results', {}).get(call)
            if results is None and n['function'] == 'GetSkinnedBoneDataWS':
                ch = n['channel']
                if 0 <= ch < 3:
                    return {'input': 'owner_position_' + 'xyz'[ch]}
                if 3 <= ch < 6:
                    return 0.0
                if ch == 6:
                    return 1.0
                if 7 <= ch < 10:
                    ax = 'xyz'[ch - 7]
                    return op('div', op('sub', {'input': 'owner_position_' + ax},
                                        {'input': 'previous_owner_position_' + ax}), {'input': 'delta_time'})
            if results is None and n['function'] == 'GetFilteredSocketOrBone':
                return 0
            if results is None and n['function'] in ('GetCameraPropertiesCPU/GPU', 'GetCameraProperties') and n['channels'] == 12:
                ch = n['channel']
                if 0 <= ch < 3:
                    return {'input': 'shader_camera_position_' + 'xyz'[ch]}
                if 3 <= ch < 6:
                    return {'input': 'shader_camera_forward_' + 'xyz'[ch - 3]}
                fx, fy, fz = ({'input': 'shader_camera_forward_' + a} for a in 'xyz')
                rlen = op('sqrt', op('max', op('add', op('mul', fx, fx), op('mul', fy, fy)), 1e-12))
                rx = op('div', op('sub', 0.0, fy), rlen)
                ry = op('div', fx, rlen)
                if 9 <= ch < 12:
                    return (rx, ry, 0.0)[ch - 9]
                # Up = cross(fwd, right) in UE left-handed Z-up
                ux = op('sub', 0.0, op('mul', fz, ry))
                uy = op('mul', fz, rx)
                uz = op('sub', op('mul', fx, ry), op('mul', fy, rx))
                return (ux, uy, uz)[ch - 6]
            if results is not None:
                if (expected not in (None, 'FLOAT') or len(results) != n['channels']
                        or any(type(value) not in (int, float) or not math.isfinite(value) for value in results)):
                    raise ValueError('invalid preview results for VM external function ' + str(call))
                return float(results[n['channel']])
            raise ValueError('unsupported VM external function ' + str(n.get('owner')) + '.' + str(n.get('function')) + ' at ' + str(n.get('offset')))
        if kind == 'curve_sample':
            curve = bindings.get('system_curves', {}).get(n['owner'])
            if curve is None: raise ValueError('unresolved system curve ' + str(n['owner']))
            channels = n["channels"]
            count = curve["num_samples_minus_one"]
            if curve.get("channels", 1) != channels or len(curve["samples"]) != (count + 1) * channels:
                raise ValueError("incompatible system curve channels for " + str(n["owner"]))
            used_curves.add(n["owner"])
            x = lower(n["args"][0])
            pos = op('min', count, op('max', 0.0, op('mul', op('mul', op('sub', x, curve['min_time']), curve['inv_time_range']), count)))
            index = op('to_int_trunc', pos)
            next_index = op('to_int_trunc', op('min', count, op('add', op('to_float', index), 1.0)))
            samples = curve["samples"][n["channel"]::channels]
            left = {'op': 'lut_lookup', 'args': [index], 'values': samples}
            right = {'op': 'lut_lookup', 'args': [next_index], 'values': samples}
            return op('add', left, op('mul', op('sub', pos, op('to_float', index)), op('sub', right, left)))
        if kind != 'operation': raise ValueError('unsupported VM node ' + kind)
        code, a = n['op'], n['args']
        binary = {'add':'add','sub':'sub','mul':'mul','div':'div','max':'max','min':'min',
                  'cmpeq':'eq','cmpneq':'ne','cmplt':'lt','cmple':'le','cmpgt':'gt','cmpge':'ge'}
        integer_tests = {'cmpeqi':'eq','cmpneqi':'ne','cmplti':'lt','cmplei':'le','cmpgti':'gt','cmpgei':'ge'}
        if code in binary: return op(binary[code], *(lower(x) for x in a))
        if code in integer_tests: return op(integer_tests[code], *(lower(x, 'INT') for x in a))
        if code in ('logic_and','logic_or'):
            return op('bool_and' if code == 'logic_and' else 'bool_or', *(lower(x,'BOOLEAN') for x in a))
        if code == 'select': return op('select', lower(a[0], 'BOOLEAN'), lower(a[1], expected), lower(a[2], expected))
        if code in ('abs', 'sin', 'cos'): return op(code, lower(a[0], 'FLOAT'))
        if code == 'mad': return op('fma', *(lower(x) for x in a))
        if code == 'lerp':
            # FVectorKernelLerp: Src1 * Src2 + Src0 * (1 - Src2).
            left, right, alpha = (lower(x) for x in a)
            return op('fma', right, alpha, op('mul', left, op('sub', 1.0, alpha)))
        if code == 'pow':
            # VectorVM's safe power returns zero unless the base exceeds
            # SMALL_NUMBER (1e-8), including for negative bases.
            base, exponent = (lower(x) for x in a)
            return op('select', op('gt', base, 1e-8), op('pow', base, exponent), 0.0)
        if code == 'vfx_spawn_cancel_rate':
            uses_preview_random = True
            seed = values.get('Engine.Preview.SystemRandomSeed', 0)
            if type(seed) is not int or not -2147483648 <= seed <= 2147483647:
                raise ValueError('invalid preview random seed')
            # Distinct call sites sample independent sequences.
            seed = (seed + n['offset'] + 2**31) % 2**32 - 2**31
            return op(code, *(lower(x) for x in a), {'input': 'dispatch_tick'}, seed)
        if code == 'random':
            # VectorVM multiplies its operand by a nondeterministic stream
            # fraction. A stable per-instruction stream approximates it in the
            # preview; it cannot reproduce the original engine's random values.
            uses_preview_random = True
            key = (emitter + ':' + str(n['offset'])).encode('utf-8')
            seed = values.get('Engine.Preview.SystemRandomSeed', 0)
            if isinstance(seed, bool) or not isinstance(seed, int) or not -2147483648 <= seed < 2147483648:
                raise ValueError('invalid preview random seed')
            salt = (int.from_bytes(hashlib.blake2s(key, digest_size=4).digest(), 'little') ^ seed) & 0x7fffffff
            return op('preview_random', lower(a[0]), {'input': 'dispatch_tick'}, salt)
        if code in ('sqrt','floor','trunc'): return op(code, lower(a[0]))
        if code == 'rsq': return op('div', 1.0, op('sqrt', op('max', lower(a[0]), 1e-12)))
        if code == 'neg': return op('sub', 0.0, lower(a[0]))
        if code == 'clamp': return op('min', op('max', lower(a[0]), lower(a[1])), lower(a[2]))
        if code == 'f2i': return op('to_int_trunc', lower(a[0]))
        if code == 'i2f': return op('to_float', lower(a[0], 'INT'))
        if code == 'b2i': return op('select', lower(a[0], 'BOOLEAN'), 1, 0)
        if code == 'muli': return op('int_mul', *(lower(x, 'INT') for x in a))
        if code == 'addi': return op('int_add', *(lower(x, 'INT') for x in a))
        if code == 'bit_and':
            result = None
            for shift_id, mask_id in (a, a[::-1]):
                shift, mask = nodes[shift_id], nodes[mask_id]
                if (mask.get('kind') == 'literal' and mask.get('i32') == 0xffffff
                        and shift.get('op') == 'bit_rshift' and len(shift['args']) == 2):
                    amount = nodes[shift['args'][1]]
                    if amount.get('kind') == 'literal' and amount.get('i32') == 8:
                        result = op('uint24_from_high', lower(shift['args'][0], 'INT'))
                        break
            if result is None: result = op('int_bit_and', *(lower(x, 'INT') for x in a))
            return op('int_nonzero', result) if expected == 'BOOLEAN' else result
        if code == 'bit_rshift':
            result = op('int_rshift', *(lower(x, 'INT') for x in a))
            return op('int_nonzero', result) if expected == 'BOOLEAN' else result
        if code == 'bit_or':
            result = op('int_bit_or', *(lower(x, 'INT') for x in a))
            return op('int_nonzero', result) if expected == 'BOOLEAN' else result
        if code == 'bit_lshift':
            result = op('int_lshift', *(lower(x, 'INT') for x in a))
            return op('int_nonzero', result) if expected == 'BOOLEAN' else result
        if code == 'maxi': return op('select', op('gt', lower(a[0], 'INT'), lower(a[1], 'INT')), lower(a[0], 'INT'), lower(a[1], 'INT'))
        if code == 'rcp': return op('div', 1.0, lower(a[0]))
        if code == 'fmod': return op('sub', lower(a[0]), op('mul', lower(a[1]), op('trunc', op('div', lower(a[0]), lower(a[1])))))
        raise ValueError('unsupported schedule VM operation ' + code)
    # Every expression reads the same old state; next values commit together.
    execution_name = emitter + '.ExecutionState'
    if execution_name not in outputs:
        raise ValueError('missing cooked execution state output ' + execution_name)
    execution = lower(outputs[execution_name], 'INT')
    if emitter_outputs is not None:
        scalar_outputs = {}
        for name in emitter_outputs:
            if not name.startswith(emitter + '.') or name not in outputs:
                raise ValueError('missing emitter VM output ' + name)
            scalar_outputs[name] = lower(outputs[name])
        # A complete or disabled emitter no longer renders. Inactive emitters
        # continue to run and render (UE4 NiagaraTypes.h and IsComplete()).
        return {'status': 'resolved', 'kind': 'emitter_mode',
                'state': state, 'outputs': scalar_outputs,
                'visible': op('bool_and', op('ne', execution, 3), op('ne', execution, 4)),
                'system_curves': {name: {'index': bindings['system_curves'][name]['export_index'],
                                          'sha256': bindings['system_curves'][name]['source_sha256']}
                                  for name in sorted(used_curves)},
                'assumptions': ('active owner; no scalability overrides; prior-frame state updates are simultaneous'
                                + ('; initial random uses deterministic preview values, not the engine random stream' if uses_initial_preview_random else '')
                                + ('; update random uses deterministic preview values, not the engine random stream' if uses_preview_random else '')
                                + ('; system curves use cooked defaults without runtime interface overrides' if used_curves else ''))}
    lowered = []
    for roots in groups:
        count = op('select', op('eq', execution, 0), lower(roots['Count'], 'INT'), 0)
        lowered.append({'count': count,
                        'interval': lower(roots['IntervalDt']),
                        'start_dt': lower(roots['InterpStartDt']),
                        'spawn_group': lower(roots['SpawnGroup'], 'INT')})
    shader_inputs, shader_output_bindings = {}, {}
    for name in shader_outputs:
        if not isinstance(name, str) or not name.startswith((emitter + '.', 'System.')) or name not in outputs:
            raise ValueError('missing emitter VM shader output ' + str(name))
        if name in shader_output_bindings:
            raise ValueError('duplicate emitter VM shader output ' + name)
        output_type = report.get('output_types', {}).get(name, 'float')
        initial_type = spawn_report.get('output_types', {}).get(name, output_type)
        if output_type not in ('float', 'int32') or initial_type != output_type:
            raise ValueError('inconsistent VM shader output type ' + name)
        typ = 'INT' if output_type == 'int32' else 'FLOAT'
        current = lower(outputs[name], typ)
        if name not in state:
            initial_index = spawn_report['outputs'].get(name)
            if initial_index is None:
                raise ValueError('missing cooked initial value for shader output ' + name)
            state[name] = {'type': typ, 'initial': initial_value(initial_index, typ), 'next': current}
        if state[name]['type'] != typ:
            raise ValueError('inconsistent emitter VM shader state type ' + name)
        current_key = 'shader_current_' + name
        previous_key = 'shader_previous_' + name
        shader_inputs[current_key] = current
        shader_inputs[previous_key] = {'input': name}
        shader_output_bindings[name] = {'current': {'input': current_key},
                                        'previous': {'input': previous_key}}
    return {'status': 'resolved', 'kind': 'stateful_spawn',
            'output_groups': list(group_names),
            'stateful_spawn': {'state': state, 'groups': lowered,
                               **({'shader_inputs': shader_inputs} if shader_inputs else {})},
            **({'shader_output_bindings': shader_output_bindings} if shader_output_bindings else {}),
            **({'system_curves': {name: {'index': bindings['system_curves'][name]['export_index'],
                                       'sha256': bindings['system_curves'][name]['source_sha256']}
                                   for name in sorted(used_curves)}} if used_curves else {}),
            **({'baked_user_params': sorted(baked_user_params)} if baked_user_params else {}),
            'assumptions': (('active owner' if deactivate_at is None else
                             'owner execution state becomes Inactive at the preview deactivation time')
                            + ', no scalability overrides, positive frame delta, owner velocity from frame displacement; state updates are simultaneous'
                            + ('; random uses deterministic preview values, not the engine random stream' if uses_preview_random else '')
                            + ('; system curves use cooked defaults without runtime interface overrides' if used_curves else ''))}
