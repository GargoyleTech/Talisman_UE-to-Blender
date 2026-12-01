"""Lower decoded CPU VectorVM particle programs to Niagara Lab scalar expressions.

Constants, named dataset lanes, curves and the random stream are caller supplied;
no offsets or defaults are inferred from bytecode. `lower` fails closed when a
reachable dependency cannot be bound. Output expressions use the same scalar
IR as lower_float.py; an explicit alive expression represents acquireindex.
"""
from functools import lru_cache

class VectorVMLoweringError(ValueError):
    pass


def inspect(vm):
    """Return observed offsets and IO, before binding or lowering."""
    constants, inputs, outputs, external, ops = set(), set(), set(), set(), set()
    for r in vm['instructions']:
        op = r['op']; ops.add(op)
        for a in r.get('sources', []) + ([r['source']] if 'source' in r else []):
            if 'constant' in a: constants.add(a['constant'])
        if op.startswith('inputdata_'):
            inputs.add((r['dataset'], op.removeprefix('inputdata_'), r['component']))
        if op.startswith('outputdata_'):
            outputs.add((r['dataset'], op.removeprefix('outputdata_'), r['component']))
        if op == 'external_func_call':
            external.add((r['functionName'], r['owner']))
            constants.update(x for x in r['inputs'] if not x & 0x8000)
    return {'constants': sorted(constants), 'inputs': sorted(inputs),
            'outputs': sorted(outputs), 'external': sorted(external), 'ops': sorted(ops)}


def lower(vm, lanes, constants, curves, *, execution_index, random_value, math_mode, external_functions=None,
          persistent_ids=None, output_overrides=None, omit_event_writes=False, event_write_lanes=None):
    """Return named output expressions and alive expression for one VM phase.

    lanes maps (dataset, 'float'/'int32', component) to particle attribute
    names. constants maps (byte_offset, type) to typed IR expressions. curves
    maps owner to a callable taking a float expression and returning IR.
    execution_index and random_value are caller-supplied typed IR expressions;
    random_value is a unit sample or a function of the VM instruction offset.
    math_mode must explicitly select "safe" or "unchecked" VM kernels. The
    caller must preserve output compaction / alive semantics between phases.
    """
    if math_mode not in ("safe", "unchecked"):
        raise VectorVMLoweringError("math_mode must be safe or unchecked")
    external_functions = external_functions or {}
    nodes, regs, writes = [], {}, {}
    alive = None
    event_indices = {}
    event_conditions, event_writes = {}, {}
    def node(kind, **kw):
        nodes.append(dict(kind=kind, **kw)); return len(nodes)-1
    def operand(o):
        if 'register' in o:
            if o['register'] not in regs:
                raise VectorVMLoweringError(f"uninitialized register {o['register']}")
            return regs[o['register']]
        return node('constant', offset=o['constant'])
    for r in vm['instructions']:
        op = r['op']
        if op == 'acquire_id':
            if persistent_ids is None or len(persistent_ids) != 2 or r.get('dataset') != 0 or len(r.get('registers', [])) != 2:
                raise VectorVMLoweringError('persistent ID allocation is not bound')
            for register, value in zip(r['registers'], persistent_ids, strict=True):
                regs[register] = node('preview_id', value=value)
        elif op == 'update_id':
            if persistent_ids is None or r.get('dataset') != 0 or len(r.get('registers', [])) != 2:
                raise VectorVMLoweringError('persistent ID update is not bound')
            if any(register not in regs for register in r['registers']):
                raise VectorVMLoweringError('uninitialized persistent ID update')
        elif op.startswith('inputdata_'):
            key = (r['dataset'], op.removeprefix('inputdata_').removeprefix('noadvance_'), r['component'])
            regs[r['destination']] = node('input', key=key)
        elif op.startswith('outputdata_'):
            key = (r['dataset'], op.removeprefix('outputdata_'), r['component'])
            if key[0] != 0 and event_write_lanes is not None and key[0] in {k[0] for k in event_write_lanes}:
                if key not in event_write_lanes or key in event_writes:
                    raise VectorVMLoweringError(f'unsupported event output lane {key}')
                if regs.get(r['indexRegister']) != event_indices.get(key[0]) or key[0] not in event_indices:
                    raise VectorVMLoweringError('event output index is not the acquired event index')
                event_writes[key] = operand(r['source'])
                continue
            if key[0] != 0 and omit_event_writes:
                if regs.get(r['indexRegister']) != event_indices.get(key[0]) or key[0] not in event_indices:
                    raise VectorVMLoweringError('event output index is not the acquired event index')
                continue
            if key in writes: raise VectorVMLoweringError(f'duplicate output {key}')
            if alive is None or regs.get(r['indexRegister']) != alive[0]:
                raise VectorVMLoweringError('output index is not the acquired particle index')
            writes[key] = operand(r['source'])
        elif 'sources' in r and 'destination' in r:
            regs[r['destination']] = node('op', op=op, args=[operand(x) for x in r['sources']], offset=r['offset'])
        elif op == 'exec_index': regs[r['destination']] = node('execution_index')
        elif op == 'external_func_call':
            name, owner = r['functionName'], r['owner']
            binding_key = r['functionIndex'] if r['functionIndex'] in external_functions else (name, owner)
            args = [operand({'register': raw & 0x7fff} if raw & 0x8000 else {'constant': raw})
                    for raw in r['inputs']]
            if name == 'SampleCurve' and len(args) == 1 and len(r['outputs']) == 1:
                out = r['outputs'][0]
                if out & 0x7fff != 0x7fff:
                    regs[out & 0x7fff] = node('curve', owner=owner, arg=args[0])
            elif binding_key in external_functions:
                for component, out in enumerate(r['outputs']):
                    if out & 0x7fff != 0x7fff:
                        regs[out & 0x7fff] = node('external', name=name, owner=owner, binding_key=binding_key,
                                                  args=args, component=component)
            else:
                raise VectorVMLoweringError(f'unsupported external call {r}')
        elif op == 'acquireindex':
            if r.get('dataset', 0) != 0 and event_write_lanes is not None and r['dataset'] in {k[0] for k in event_write_lanes}:
                if r['dataset'] in event_indices:
                    raise VectorVMLoweringError('multiple event index acquisitions for a dataset')
                index = node('event_index')
                event_indices[r['dataset']] = index
                event_conditions[r['dataset']] = operand(r['source'])
                regs[r['destination']] = index
                continue
            if r.get('dataset', 0) != 0 and omit_event_writes:
                # A distinct marker means that any dependency on the omitted
                # event index still fails during particle expression lowering.
                index = node('omitted_event_index')
                event_indices[r['dataset']] = index
                regs[r['destination']] = index
                continue
            if alive is not None: raise VectorVMLoweringError('multiple acquireindex instructions')
            index = node('acquired_index'); alive = (index, operand(r['source']))
            regs[r['destination']] = index
        elif op not in ('enter_stat_scope', 'exit_stat_scope', 'done'):
            raise VectorVMLoweringError(f'unsupported instruction {op} at {r.get("offset")}')
    if alive is None: raise VectorVMLoweringError('missing acquireindex')
    def expr(op, *args): return {'op': op, 'args': list(args)}
    @lru_cache(None)
    def visit(index, typ):
        n = nodes[index]; kind = n['kind']
        if kind == 'constant':
            key = (n['offset'], typ)
            if key not in constants: raise VectorVMLoweringError(f'missing typed constant {key}')
            return constants[key]
        if kind == 'input':
            key = n['key']
            if key not in lanes: raise VectorVMLoweringError(f'missing dataset lane {key}')
            if typ == 'bool' and key[1] == 'int32':
                return expr('bool_not', expr('int_eq', {'attribute': lanes[key]}, 0))
            if typ != ('float' if key[1] == 'float' else 'int'):
                raise VectorVMLoweringError(f'unsupported reinterpretation of {key} as {typ}')
            return {'attribute': lanes[key]}
        if kind == 'execution_index':
            if typ == 'float': return expr('to_float', execution_index)
            if typ != 'int': raise VectorVMLoweringError('execution index used as non-integer')
            return execution_index
        if kind == 'preview_id':
            if typ == 'float': return expr('to_float', n['value'])
            if typ != 'int': raise VectorVMLoweringError('persistent ID used as non-integer')
            return n['value']
        if kind == 'curve':
            if typ != 'float' or n['owner'] not in curves: raise VectorVMLoweringError(f"missing curve {n['owner']}")
            return curves[n['owner']](visit(n['arg'], 'float'))
        if kind == 'external':
            binding = external_functions[n['binding_key']]
            if isinstance(binding, tuple):
                callback, input_types, output_types = binding
                if len(input_types) != len(n['args']) or n['component'] >= len(output_types) or typ != output_types[n['component']]:
                    raise VectorVMLoweringError('external function signature mismatch')
            else:
                callback, input_types = binding, ['float'] * len(n['args'])
                if typ != 'float': raise VectorVMLoweringError('external output must be float')
            return callback([None if t == 'unused' else visit(a, t)
                             for a, t in zip(n['args'], input_types)], n['component'])
        if kind != 'op': raise VectorVMLoweringError(f'unsupported expression {kind}')
        op, a = n['op'], n['args']
        floatops = {'add':'add','sub':'sub','mul':'mul','mad':'fma','min':'min','max':'max'}
        if op in floatops and typ == 'float': return expr(floatops[op], *(visit(x, 'float') for x in a))
        if op == 'div' and typ == 'float':
            left, right = (visit(x, 'float') for x in a)
            value = expr('div', left, right)
            return (expr('select', expr('gt', expr('abs', right), 1e-8), value, 0.0)
                    if math_mode == 'safe' else value)
        if op == 'sqrt' and typ == 'float':
            value = visit(a[0], 'float')
            root = expr('sqrt', value)
            return (expr('select', expr('gt', value, 1e-8), root, 0.0)
                    if math_mode == 'safe' else root)
        if op == 'pow' and typ == 'float':
            base, exponent = (visit(x, 'float') for x in a)
            result = expr('pow', base, exponent)
            return expr('select', expr('gt', base, 1e-8), result, 0.0) if math_mode == 'safe' else result
        if op == 'rcp' and typ == 'float':
            value = visit(a[0], 'float')
            result = expr('div', 1.0, value)
            return (expr('select', expr('gt', expr('abs', value), 1e-8), result, 0.0)
                    if math_mode == 'safe' else result)
        if op == 'neg' and typ == 'float': return expr('mul', -1.0, visit(a[0], 'float'))
        if op == 'trunc' and typ == 'float': return expr('trunc', visit(a[0], 'float'))
        if op == 'frac' and typ == 'float':
            value = visit(a[0], 'float')
            return expr('sub', value, expr('trunc', value))  # UE4 VectorFractional
        if op == 'lerp' and typ == 'float':
            x, y, t = (visit(v, 'float') for v in a)
            return expr('add', x, expr('mul', t, expr('sub', y, x)))
        if op == 'fmod' and typ == 'float':
            x, y = (visit(v, 'float') for v in a)
            return expr('sub', x, expr('mul', y, expr('trunc', expr('div', x, y))))
        if op == 'divi' and typ == 'int': return expr('int_div_safe', *(visit(v, 'int') for v in a))
        if op in ('muli', 'bit_and', 'bit_or', 'bit_xor', 'bit_lshift', 'bit_rshift') and typ == 'int':
            operation = {'muli':'int_mul', 'bit_and':'int_bit_and', 'bit_or':'int_bit_or',
                         'bit_xor':'int_bit_xor', 'bit_lshift':'int_lshift', 'bit_rshift':'int_rshift'}[op]
            return expr(operation, *(visit(v, 'int') for v in a))
        if op == 'rsq' and typ == 'float':
            value = visit(a[0], 'float')
            result = expr('div', 1.0, expr('sqrt', value))
            return (expr('select', expr('gt', value, 1e-8), result, 0.0)
                    if math_mode == 'safe' else result)
        if op in ('sin', 'cos', 'acos', 'abs', 'floor', 'ceil') and typ == 'float':
            return expr(op, visit(a[0], 'float'))
        if op == 'tan' and typ == 'float':
            value = visit(a[0], 'float')
            c = expr('cos', value)
            result = expr('div', expr('sin', value), c)
            return expr('select', expr('gt', expr('abs', c), 1e-8), result, 0.0) if math_mode == 'safe' else result
        if op == 'round' and typ == 'float':
            # UE 4.27 FVectorKernelRound: trunc(x) + trunc((x - trunc(x)) * FloatAlmostTwo)
            value = visit(a[0], 'float')
            t = expr('trunc', value)
            return expr('add', t, expr('trunc', expr('mul', expr('sub', value, t), 1.9999998807907104)))
        if op == 'sign' and typ == 'float':
            # UE 4.27 VectorSign: x >= 0 ? 1.0 : -1.0
            return expr('select', expr('ge', visit(a[0], 'float'), 0.0), 1.0, -1.0)
        if op == 'step' and typ == 'float':
            # UE 4.27 VectorStep: x >= 0 ? 1.0 : 0.0
            return expr('select', expr('ge', visit(a[0], 'float'), 0.0), 1.0, 0.0)
        if op == 'clamp' and typ == 'float':
            return expr('min', expr('max', visit(a[0], 'float'), visit(a[1], 'float')), visit(a[2], 'float'))
        if op == 'addi' and typ == 'int': return expr('int_add', *(visit(x,'int') for x in a))
        if op == 'addi' and typ == 'float': return expr('to_float', expr('int_add', *(visit(x,'int') for x in a)))
        if op == 'maxi' and typ == 'int': return expr('int_max', *(visit(x,'int') for x in a))
        if op == 'mini' and typ == 'int': return expr('int_min', *(visit(x,'int') for x in a))
        if op == 'negi' and typ == 'int': return expr('int_mul', visit(a[0], 'int'), -1)
        if op == 'absi' and typ == 'int':
            v = visit(a[0], 'int')
            return expr('int_max', v, expr('int_mul', v, -1))
        if op == 'subi' and typ == 'int': return expr('int_add', visit(a[0], 'int'), expr('int_mul', visit(a[1], 'int'), -1))
        if op == 'subi' and typ == 'float':
            return expr('to_float', expr('int_add', visit(a[0], 'int'), expr('int_mul', visit(a[1], 'int'), -1)))
        if op == 'i2f' and typ == 'float': return expr('to_float', visit(a[0], 'int'))
        if op == 'f2i' and typ == 'int': return expr('to_int_trunc', visit(a[0], 'float'))
        if op == 'b2i' and typ == 'int': return expr('select', visit(a[0], 'bool'), 1, 0)
        if op == 'b2f' and typ == 'float': return expr('select', visit(a[0], 'bool'), 1.0, 0.0)
        if op == 'i2b' and typ == 'bool': return expr('int_slt', 0, visit(a[0], 'int'))
        if op == 'random' and typ == 'float':
            sample = random_value(n['offset']) if callable(random_value) else random_value
            return expr('mul', visit(a[0], 'float'), sample)
        bool_ops = ('cmplt', 'cmple', 'cmpgt', 'cmpge', 'cmpeq', 'cmpneq',
                    'cmpeqi', 'cmpneqi', 'cmplti', 'cmplei', 'cmpgti', 'cmpgei',
                    'i2b', 'logic_and', 'logic_or', 'logic_not')
        if op in bool_ops and typ == 'int':
            return expr('select', visit(index, 'bool'), -1, 0)
        if op in ('cmplt', 'cmple', 'cmpgt', 'cmpge', 'cmpeq', 'cmpneq') and typ == 'bool':
            return expr({'cmplt':'lt', 'cmple':'le', 'cmpgt':'gt', 'cmpge':'ge',
                         'cmpeq':'eq', 'cmpneq':'ne'}[op], *(visit(x, 'float') for x in a))
        if op == 'cmpeqi' and typ == 'bool':
            return expr('int_eq', *(visit(x, 'int') for x in a))
        if op == 'cmpneqi' and typ == 'bool':
            return expr('bool_not', expr('int_eq', *(visit(x, 'int') for x in a)))
        if op == 'cmplti' and typ == 'bool':
            return expr('int_slt', visit(a[0], 'int'), visit(a[1], 'int'))
        if op == 'cmpgti' and typ == 'bool':
            return expr('int_slt', visit(a[1], 'int'), visit(a[0], 'int'))
        if op == 'cmplei' and typ == 'bool':
            return expr('bool_not', expr('int_slt', visit(a[1], 'int'), visit(a[0], 'int')))
        if op == 'cmpgei' and typ == 'bool':
            return expr('bool_not', expr('int_slt', visit(a[0], 'int'), visit(a[1], 'int')))
        if op in ('logic_and', 'logic_or') and typ == 'bool':
            return expr('bool_and' if op == 'logic_and' else 'bool_or', *(visit(x, 'bool') for x in a))
        if op == 'logic_not' and typ == 'bool':
            return expr('bool_not', visit(a[0], 'bool'))
        if op == 'select': return expr('select', visit(a[0], 'bool'), visit(a[1], typ), visit(a[2], typ))
        raise VectorVMLoweringError(f'unsupported {op} as {typ} at {n["offset"]}')
    result = {}
    for key, index in writes.items():
        if key not in lanes: raise VectorVMLoweringError(f'missing output lane {key}')
        name = lanes[key]
        result[name] = (output_overrides[name] if output_overrides and name in output_overrides
                        else visit(index, 'float' if key[1] == 'float' else 'int'))
    result = {'outputs': result, 'alive': visit(alive[1], 'bool')}
    if event_write_lanes is not None:
        datasets = {key[0] for key in event_write_lanes}
        if set(event_writes) != set(event_write_lanes) or len(datasets) != 1 or set(event_conditions) != datasets:
            raise VectorVMLoweringError('incomplete or unsupported event dataset writes')
        event_dataset = next(iter(datasets))
        result['event'] = {
            'condition': visit(event_conditions[event_dataset], 'bool'),
            'payload': {event_write_lanes[key]: visit(index, 'float' if key[1] == 'float' else 'int')
                        for key, index in event_writes.items()},
        }
    return result


def dependencies(vm, lanes, outputs=None, external_signatures=None, persistent_ids=None, output_overrides=None,
                 omit_event_writes=False, event_write_lanes=None):
    """Trace named output dependencies without assigning unknown VM constants.

    Includes control/data dependencies before constant folding; the caller may
    distinguish runtime parameters from literals only with an established layout.
    """
    info = inspect(vm)
    constants = {(offset, typ): {'dependency': ['constant', offset, typ]}
                 for offset in info['constants'] for typ in ('float', 'int', 'bool')}
    curves = {owner: (lambda name: lambda time: {
        'dependency': ['curve', name], 'args': [time]})(owner)
              for function, owner in info['external'] if function == 'SampleCurve'}
    external = {(name, owner): (lambda n, o: lambda args, component: {
        'dependency': ['external', n, o, component], 'args': args})(name, owner)
                for name, owner in info['external'] if name != 'SampleCurve'}
    for key, (inputs, outputs_types) in (external_signatures or {}).items():
        external[key] = ((lambda k: lambda args, component: {
            'dependency':['external', str(k), component], 'args':args})(key), inputs, outputs_types)
    result = lower(vm, lanes, constants, curves, external_functions=external,
                   execution_index={'dependency': ['execution_index']},
                   random_value={'dependency': ['random']}, math_mode='safe', persistent_ids=persistent_ids,
                   output_overrides=output_overrides, omit_event_writes=omit_event_writes,
                   event_write_lanes=event_write_lanes)
    def collect(value, found, seen):
        # Expressions are DAGs: a register may be reused many times. Walking
        # every reference as a tree makes dependency analysis exponential.
        if isinstance(value, (dict, list, tuple)):
            identity = id(value)
            if identity in seen: return
            seen.add(identity)
        if isinstance(value, dict):
            if 'dependency' in value: found.add(tuple(value['dependency']))
            if 'attribute' in value: found.add(('attribute', value['attribute']))
            for item in value.values(): collect(item, found, seen)
        elif isinstance(value, (list, tuple)):
            for item in value: collect(item, found, seen)
    selected = result['outputs'] if outputs is None else {name: result['outputs'][name] for name in outputs}
    selected = dict(selected, __alive__=result['alive'])
    if 'event' in result:
        selected['__event_condition__'] = result['event']['condition']
        selected.update({'__event_' + name: value for name, value in result['event']['payload'].items()})
    report = {}
    for name, expression in selected.items():
        found = set(); collect(expression, found, set())
        report[name] = [list(item) for item in sorted(found, key=repr)]
    return report
