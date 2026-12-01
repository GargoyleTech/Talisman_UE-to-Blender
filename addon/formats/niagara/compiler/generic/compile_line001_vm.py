"""Bind Field Materia mesh CPU VMs using the observed Rebirth LWC layout.

LWC owner size is supported by resident Rebirth DXIL reflection, while the rest
of the layout follows stock UE 4.27 and the recovered execution store. Callers
must supply every live offset and execution-index/random expression explicitly.
"""
import math
import struct
from .field_particle_vm_lower import dependencies, lower, VectorVMLoweringError

PROFILES = {
    11: ('7ca3689a0872b4440f326e2af35fbaa4e5dcea5fbc077d4b94fa1e1ebe419fd2',
         '12317f7014517839638e78234c0753ed406dd8f880d72f602324baeccc81dc4b', 1296, 76),
    12: ('1c30750fd6b0d111c8bd3c7dcafde9f046675ea057546d90c763a6cf103fd4f2',
         '6c81e187572758beafdc4fd8b7c5bce333e9f0a511ed813a46b5bd6d4f1702e2', 624, 64),
    15: ('b7776c020843b67aac04af4693bdbc5b7c73a2038497be6209d7558629d1ea55',
         '78074ac9fbe2fcccddfbbdb8b6737850e93a4aa6422fe42db57bb96f9ac06465', 1336, 100),
    16: ('e8528d50674b26311a1a323c972844737b5c538628d98769ba1725605a506126',
         '1ff168e6110f466a43b4eb9f2116d785aea9c835d092b29473f1dfaccbb16ad6', 644, 84),
    13: ('9de79e83414113b6229f577838f2e15451f200090921f7c478ab9152e71c508c',
         '3f74d69c83f319d9c860a4bc5e048a1c5ea263defbaf1c206934e0471448b932', 1336, 96),
    14: ('0ff5afd9587ab6346d70c0c4bfb23546f83c6bca6aa5f43d63c8611dd68411fe',
         '33fd78c03015cf54577ef1890c14bbeba506895f5ec1213c69dc0916a2bf59dd', 644, 76),
}


COMMAND_PROFILES = {
    11: ('9be64d784b4875545f169915781f002347b824a8bb49a204916a94d50700806f',
         'f9d0990fc353693e3f2d67da509885a3a349f7e9578ac4fabb25020fc484754d', 1296, 84),
    12: ('ad2e82cdcf6df986802dbedbf5156c42b78c3d1db99f55f0fb3f664ab554390d',
         '32581427e6ca8fafb94583925ea52d491169aed1d193d622651f3e8885506ad5', 624, 72),
    13: ('643ceef31e3dd2106abecd7729210384136cb37c8fdb22487c14e502a89f949b',
         'c625a684b8ac256802e537629e18d44c297ad01d5e1d3414f028c8f219be03e5', 1336, 96),
    14: ('cc8626ba82a345eb2d645a37fd1ca5588042b90935fcb8d0d226aea063230cfd',
         '813d51ca5434e721ffb46526be7b499e2dcffa0871b5561a4eda30389a37b157', 644, 76),
    15: ('2d2ba62015be474e54832e73336bc864fa161eaf61e0114f56d20819300116c3',
         '5bfe8dc91c14fbf06ae47d8c1ab8d7050593ba7bf7a0c432f26c1aa889d40a9b', 1336, 100),
    16: ('f2749791882d9d03a6196c3b573b3c52221c52f9ba2c6a1a0a85f558160ffa6c',
         '4c33f239794986716ed69f9f305986ce0cbea2b4fd67dd60981d8efba9c0a672', 644, 84),
}
FIELD_MESH_SYSTEM = 'b667521ba58eb09a906a08d436dca86d3d84af247ea039149cd9413bef14b761'
COMMAND_MESH_SYSTEM = 'fe71ebcbf3a592116bde7639a9cb3fd6b8924ad2f199898944836036fb1c787d'
FIELD_MESH_EMITTERS = {'Line001': (13, 14, 43), 'Line': (15, 16, 43), 'Glow_LoopOff': (11, 12, 45)}


def curve_expression(curve, time, component=0):
    """Stock Niagara CPU LUT sampler expressed in ordinary scalar GN IR."""
    samples = curve['samples']
    count = curve['num_samples_minus_one']
    channels = curve.get('channels', 1)
    if (not samples or not 0 <= component < channels or len(samples) != (count + 1) * channels
            or any(not math.isfinite(v) for v in samples)):
        raise VectorVMLoweringError('invalid curve LUT')
    values = samples[component::channels]
    if count == 0:
        return float(values[0])
    def op(name, *args): return {'op': name, 'args': list(args)}
    coord = op('min', op('max', op('mul', op('mul', op('sub', time, curve['min_time']),
                                               curve['inv_time_range']), float(count)), 0.0), float(count))
    lo = op('to_int_trunc', coord)
    hi = op('to_int_trunc', op('min', op('add', op('to_float', lo), 1.0), float(count)))
    a = {'op': 'lut_lookup', 'args': [lo], 'values': values}
    b = {'op': 'lut_lookup', 'args': [hi], 'values': values}
    return op('add', a, op('mul', op('sub', b, a), op('sub', coord, op('to_float', lo))))


def compile_particle_profile(vm, lanes, runtime, profile, *, execution_index, random_value, math_mode, external_functions=None, persistent_ids=None, output_overrides=None):
    """Compile a hash-pinned particle VM phase; runtime keys are (byte offset, type).

    This function deliberately has no guessed runtime defaults. `vm` must be
    returned by the verified capture decoder, with the recovered `curves` added.
    Identity fields are checked but are not a substitute for calling that
    decoder on the original bytes. A caller should provide independent evidence
    of the UE kernel mode and note RNG differences when using preview random.
    """
    if not profile or (vm.get('capture_sha256'), vm.get('bytecode_sha256')) != profile[:2]:
        raise VectorVMLoweringError('unexpected particle VM identity')
    raw = bytes.fromhex(vm['literal_bytes_hex']); base, size = profile[2:]
    if len(raw) != size: raise VectorVMLoweringError('literal buffer size mismatch')
    signatures = {key: binding[1:] for key, binding in (external_functions or {}).items()
                  if isinstance(binding, tuple)}
    report = dependencies(vm, lanes, external_signatures=signatures, persistent_ids=persistent_ids, output_overrides=output_overrides)
    needed = {tuple(item[1:]) for entries in report.values() for item in entries if item[0] == 'constant'}
    bindings = dict(runtime)
    for offset, typ in needed:
        if not base <= offset < base + size:
            if (offset, typ) not in bindings:
                raise VectorVMLoweringError(f'missing live particle VM binding {(offset, typ)}')
            continue
        pos = offset - base
        if pos % 4 or pos + 4 > len(raw): raise VectorVMLoweringError('misaligned literal')
        word = struct.unpack_from('<i', raw, pos)[0]
        if typ == 'float':
            value = struct.unpack_from('<f', raw, pos)[0]
            if not math.isfinite(value): raise VectorVMLoweringError('nonfinite float literal')
        elif typ == 'int': value = word
        elif typ == 'bool':
            if word not in (0, -1): raise VectorVMLoweringError('non-mask boolean literal')
            value = word != 0
        else: raise VectorVMLoweringError(f'unsupported type {typ}')
        bindings[(offset, typ)] = value
    curves = {owner: (lambda data: lambda x: curve_expression(data, x))(data)
              for owner, data in vm['curves'].items()}
    return lower(vm, lanes, bindings, curves, execution_index=execution_index,
                 random_value=random_value, math_mode=math_mode, external_functions=external_functions,
                 persistent_ids=persistent_ids, output_overrides=output_overrides)


def compile_line001_vm(vm, lanes, runtime, *, execution_index, random_value, math_mode):
    return compile_particle_profile(vm, lanes, runtime, PROFILES.get(vm.get('export_index')),
                            execution_index=execution_index, random_value=random_value, math_mode=math_mode)


SMOKE_PROFILES = {
    11: ('9ea4475d7cd7d0ba4ed5b76c96d8d1808865744a6b0c8a16b0696c82ecf2f534',
         '039f1a9997cc98b14fb11c2faf441efb7e7d025f0c12a471711315036356511b', 1312, 116),
    12: ('6e4dcb75d6f73c6f75b0c206ea3e9f1990cf52869ab4d9b1bb2ddae07bde0954',
         'ef8a27003d3acfbbb79fd82fa1b1975214c840fee01a6a4f72528b5ce8103821', 632, 88),
}


def compile_smoke_vm(vm, lanes, runtime, *, execution_index, random_value, math_mode):
    """Lower one hash-pinned Main Menu Smoke002 particle VM phase."""
    return compile_particle_profile(vm, lanes, runtime, SMOKE_PROFILES.get(vm.get('export_index')),
                            execution_index=execution_index, random_value=random_value, math_mode=math_mode)


def compile_field_mesh(spawn_vm, update_vm, spawn_store, update_store, layout, schedule, mesh_name,
                       *, emitter, instance_seed, material_seed, math_mode):
    """Assemble one editable Line001 emitter from validated decoded resources.

    Owner and scene-camera positions are preview inputs in Unreal centimeters.
    Instance/material seeds and random stream are explicitly preview choices.
    The LWC owner extension is evidenced by captured Rebirth DXIL; remaining
    buffer organization follows stock UE 4.27 and the checked parameter stores.
    """
    from .compile_shader import _renderer_fields
    from .gpu_recipe import assign, attribute
    if emitter not in FIELD_MESH_EMITTERS: raise VectorVMLoweringError('unsupported field mesh emitter')
    spawn_index, update_index, floats = FIELD_MESH_EMITTERS[emitter]
    system_hash = layout.get('capture_sha256')
    if (system_hash not in (FIELD_MESH_SYSTEM, COMMAND_MESH_SYSTEM)
            or layout.get('emitter_binding') != emitter or layout.get('counts') != {'float': floats, 'int': 2}):
        raise VectorVMLoweringError('unexpected Line001 dataset')
    if (spawn_vm.get('export_index'), update_vm.get('export_index')) != (spawn_index, update_index):
        raise VectorVMLoweringError('VMs do not belong to the requested emitter')
    phase_profiles = COMMAND_PROFILES if system_hash == COMMAND_MESH_SYSTEM else PROFILES
    for store, index in ((spawn_store, spawn_index), (update_store, update_index)):
        if store.get('export_index') != index or store.get('capture_sha256') != phase_profiles[index][0]:
            raise VectorVMLoweringError('unexpected Line001 execution store')
    if schedule.get('status') != 'resolved' or schedule.get('kind') != 'stateful_spawn':
        raise VectorVMLoweringError('field mesh requires the recovered stateful schedule')
    if not schedule.get('output_groups') or any(not group.startswith(emitter + '.') for group in schedule['output_groups']):
        raise VectorVMLoweringError('schedule does not belong to the requested emitter')
    if not isinstance(mesh_name, str) or not mesh_name:
        raise VectorVMLoweringError('Line001 mesh object name is required')
    if any(type(s) is not int for s in (instance_seed, material_seed)):
        raise VectorVMLoweringError('preview seeds must be integers')
    state = schedule['stateful_spawn']['state']
    system_state = state['System.ExecutionState']['next']
    lanes = {(0, 'float' if lane['scalar'] == 'float' else 'int32', lane['component']):
             'Niagara.' + lane['attribute_lane'] for lane in layout['lanes']}
    attrs = {name: 'FLOAT' if key[1] == 'float' else 'INT' for key, name in lanes.items()}
    attrs['niagara__alive'] = 'BOOLEAN'
    def inp(name): return {'input': name}
    common = {(0,'float'): inp('delta_time'), (480,'float'): inp('owner_position_x'),
              (484,'float'): inp('owner_position_y'), (612,'int'): instance_seed}
    spawn_runtime = {**common, (596,'int'): inp('total_spawned'), (616,'int'): material_seed,
                     (632,'int'): system_state, (636,'float'): inp('camera_position_x'),
                     (640,'float'): inp('camera_position_y'), (656,'float'): inp('spawn_interval'),
                     (660,'float'): inp('spawn_start_dt')}
    update_runtime = {**common, (628,'int'): system_state,
                      (632,'float'): inp('camera_position_x'), (636,'float'): inp('camera_position_y')}
    if emitter == 'Line':
        spawn_runtime[(604,'float')] = update_runtime[(604,'float')] = state['Line.Age']['next']
    if emitter == 'Glow_LoopOff':
        spawn_runtime[(636,'float')] = inp('spawn_interval')
        spawn_runtime[(640,'float')] = inp('spawn_start_dt')
    local_index = {'op':'int_add', 'args':[inp('spawn_index'),
                   {'op':'int_mul','args':[inp('spawn_group_offset'), -1]}]}
    random = {'op':'preview_random', 'args':[1.0, inp('spawn_index'), instance_seed]}
    spawn = compile_particle_profile(spawn_vm, lanes, spawn_runtime, phase_profiles[spawn_index],
                                     execution_index=local_index, random_value=random, math_mode=math_mode)
    update = compile_particle_profile(update_vm, lanes, update_runtime, phase_profiles[update_index],
                                      execution_index=inp('existing_index'), random_value=random, math_mode=math_mode)
    by_name = {name.removeprefix('Niagara.').lower(): name for name in lanes.values()}
    by_name.update({name: by_name[name.lower()] for name in ('Age','Lifetime','NormalizedAge','MaterialRandom')
                    if name.lower() in by_name})
    mesh = {'kind':'mesh', 'object':mesh_name, 'position':'position', 'scale':'scale'}
    if emitter == 'Glow_LoopOff':
        mesh['camera_offset'] = 'cameraoffset'
    renderers, derived_attrs, derived = _renderer_fields([mesh], by_name)
    attrs.update(derived_attrs)
    spawn_assign = [assign(name,value) for name,value in spawn['outputs'].items()]
    spawn_assign.append(assign('niagara__alive', spawn['alive']))
    changed = [(name,value) for name,value in update['outputs'].items() if value != attribute(name)]
    changed.append(('niagara__alive',update['alive']))
    attrs.update({'niagara_pending.'+name: attrs[name] for name,_ in changed})
    update_assign = [assign('niagara_pending.'+name,value) for name,value in changed]
    update_assign += [assign(name,attribute('niagara_pending.'+name)) for name,_ in changed]
    return {'name':('Command Materia ' if system_hash == COMMAND_MESH_SYSTEM else 'Field Materia ') + emitter, 'attributes':attrs,
            'spawn':spawn_assign+derived, 'update':update_assign+derived,
            'alive_attribute':'niagara__alive', 'renderer':renderers[0],
            'stateful_spawn':schedule['stateful_spawn'], 'dispatch_inputs':True,
            'advance_emitter_tick':True, 'update_existing_only':True, 'camera_view':True}



def compile_line001(spawn_vm, update_vm, spawn_store, update_store, layout, schedule, mesh_name,
                    *, instance_seed, material_seed, math_mode):
    """Backward-compatible Line001 entry point."""
    return compile_field_mesh(spawn_vm, update_vm, spawn_store, update_store, layout, schedule, mesh_name,
                              emitter='Line001', instance_seed=instance_seed,
                              material_seed=material_seed, math_mode=math_mode)


def compile_smoke002(spawn_vm, update_vm, spawn_store, update_store, layout, schedule, mesh_name,
                     *, instance_seed, material_seed, math_mode):
    """Assemble the captured Main Menu Smoke002 CPU mesh emitter.

    The live owner/system values and preview RNG have the same scope as the
    Field mesh path. Renderer bindings use Niagara's standard mesh attributes;
    the cooked renderer's serialized binding overrides are not decoded.
    """
    from .compile_shader import _renderer_fields
    from .gpu_recipe import assign, attribute
    if (layout.get('capture_sha256') != '40f262b38ab97aa656b17934ada6d6cf4b68a381ed6b87d689790e842b8819c0'
            or layout.get('emitter_binding') != 'Smoke002' or layout.get('counts') != {'float':46, 'int':2}):
        raise VectorVMLoweringError('unexpected Smoke002 dataset')
    for vm, store, index in ((spawn_vm, spawn_store, 11), (update_vm, update_store, 12)):
        if (vm.get('export_index') != index or store.get('export_index') != index
                or store.get('capture_sha256') != SMOKE_PROFILES[index][0]
                or store.get('literal_base') != SMOKE_PROFILES[index][2]):
            raise VectorVMLoweringError('unexpected Smoke002 execution store')
    if (schedule.get('status') != 'resolved' or schedule.get('kind') != 'stateful_spawn'
            or not schedule.get('output_groups')
            or any(not group.startswith('Smoke002.') for group in schedule['output_groups'])):
        raise VectorVMLoweringError('Smoke002 requires its recovered stateful schedule')
    if not isinstance(mesh_name, str) or not mesh_name:
        raise VectorVMLoweringError('Smoke002 mesh object name is required')
    if any(type(seed) is not int for seed in (instance_seed, material_seed)):
        raise VectorVMLoweringError('preview seeds must be integers')
    state = schedule['stateful_spawn']['state']['System.ExecutionState']['next']
    lanes = {(0, 'float' if lane['scalar'] == 'float' else 'int32', lane['component']):
             'Niagara.' + lane['attribute_lane'] for lane in layout['lanes']}
    attrs = {name: 'FLOAT' if key[1] == 'float' else 'INT' for key, name in lanes.items()}
    attrs['niagara__alive'] = 'BOOLEAN'
    def inp(name): return {'input': name}
    spawn_runtime = {(0,'float'):inp('delta_time'), (596,'int'):inp('total_spawned'),
                     (612,'int'):instance_seed, (616,'int'):material_seed, (632,'int'):state,
                     (644,'float'):inp('spawn_interval'), (648,'float'):inp('spawn_start_dt')}
    update_runtime = {(0,'float'):inp('delta_time'), (612,'int'):instance_seed, (628,'int'):state}
    local_index = {'op':'int_add', 'args':[inp('spawn_index'),
                   {'op':'int_mul', 'args':[inp('spawn_group_offset'), -1]}]}
    random = {'op':'preview_random', 'args':[1.0, inp('spawn_index'), instance_seed]}
    spawn = compile_smoke_vm(spawn_vm, lanes, spawn_runtime, execution_index=local_index,
                             random_value=random, math_mode=math_mode)
    update = compile_smoke_vm(update_vm, lanes, update_runtime, execution_index=inp('existing_index'),
                              random_value=random, math_mode=math_mode)
    by_name = {name.removeprefix('Niagara.').lower(): name for name in lanes.values()}
    by_name.update({name: by_name[name.lower()] for name in ('Age','Lifetime','NormalizedAge','MaterialRandom')})
    renderers, derived_attrs, derived = _renderer_fields(
        [{'kind':'mesh', 'object':mesh_name, 'position':'position', 'scale':'scale',
          'rotation':'meshorientation', 'camera_offset':'cameraoffset'}], by_name)
    attrs.update(derived_attrs)
    spawn_assign = [assign(name, value) for name, value in spawn['outputs'].items()]
    spawn_assign.append(assign('niagara__alive', spawn['alive']))
    changed = [(name, value) for name, value in update['outputs'].items() if value != attribute(name)]
    changed.append(('niagara__alive', update['alive']))
    attrs.update({'niagara_pending.'+name: attrs[name] for name, _ in changed})
    update_assign = [assign('niagara_pending.'+name, value) for name, value in changed]
    update_assign += [assign(name, attribute('niagara_pending.'+name)) for name, _ in changed]
    return {'name':'Main Menu Smoke002', 'attributes':attrs,
            'spawn':spawn_assign+derived, 'update':update_assign+derived,
            'alive_attribute':'niagara__alive', 'renderer':renderers[0],
            'stateful_spawn':schedule['stateful_spawn'], 'dispatch_inputs':True,
            'advance_emitter_tick':True, 'update_existing_only':True, 'camera_view':True}



def matrix_quaternion_expression(matrix, component):
    """UE 4.27 FastMatrixToQuaternion CPU branch logic, in scalar IR."""
    if len(matrix) != 16 or component not in range(4):
        raise VectorVMLoweringError('invalid matrix quaternion signature')
    def op(name, *args): return {'op':name, 'args':list(args)}
    def m(i, j): return matrix[4*i+j]
    def factor(v): return op('div', 0.5, op('sqrt', v))
    trace = op('add', op('add', m(0,0), m(1,1)), m(2,2))
    f = factor(op('add', trace, 1.0))
    positive = [op('mul', op('sub', m(1,2), m(2,1)), f),
                op('mul', op('sub', m(2,0), m(0,2)), f),
                op('mul', op('sub', m(0,1), m(1,0)), f),
                op('mul', 0.5, op('sqrt', op('add', trace, 1.0)))]
    branches = []
    for i in range(3):
        j, k = (i+1)%3, (i+2)%3
        diagonal = op('add', op('sub', op('sub', m(i,i), m(j,j)), m(k,k)), 1.0)
        scale = factor(diagonal)
        q = [None]*4
        q[i] = op('mul', 0.5, op('sqrt', diagonal))
        q[j] = op('mul', op('add', m(i,j), m(j,i)), scale)
        q[k] = op('mul', op('add', m(i,k), m(k,i)), scale)
        q[3] = op('mul', op('sub', m(j,k), m(k,j)), scale)
        branches.append(q[component])
    choose1 = op('gt', m(1,1), m(0,0))
    best01 = op('select', choose1, m(1,1), m(0,0))
    negative = op('select', op('gt', m(2,2), best01), branches[2],
                  op('select', choose1, branches[1], branches[0]))
    return op('select', op('gt', trace, 0.0), positive[component], negative)


def torus_external_functions(field):
    """Bind the CPU vector-field coordinates and fast-path quaternion call."""
    from .vector_field import rebirth_field_sample_callback

    if (not isinstance(field, dict) or field.get('export_sha256') !=
            '2f4b3b44e0902005e1c62068157c1daf80ec5609be01c0a56a5d89d8176f9cd6'):
        raise VectorVMLoweringError('expected captured Sand vector field')
    return {('SampleField', 'Emitter.SampleVectorField.VectorField'): rebirth_field_sample_callback(field, 'sand'),
            ('FastMatrixToQuaternion', 'FastPathLibrary'):matrix_quaternion_expression}


TORUS_PROFILES = {
    15: ('1887db3fd30da05ebf794aefb2021ba208777e725dce9671ec4db10a1a1095f0',
         '9a29ecd449c3f18df4bd2d558ead1e0318aa3bf7e7d00526f72e45c86b915db2', 1424, 164),
    16: ('850458ca42b60acd7db422531fca23923c336055bba2ae0a261de914806af0ee',
         '5a484bfd25c6462d3b27e0353d296f07f5d9964a5296d411016f83a9bdae6cda', 688, 132),
}


def compile_torus(spawn_vm, update_vm, spawn_store, update_store, layout, schedule, vector_field,
                  *, instance_seed, material_seed, math_mode, component_matrix=None):
    """Lower Main Menu Torus CPU particles using a caller-supplied field capture.

    Default owner and component transforms describe an identity, stationary
    component. The field association and clamp tiling are preview assumptions.
    """
    import base64
    import hashlib
    from .compile_shader import _renderer_fields
    from .gpu_recipe import assign, attribute
    if (layout.get('capture_sha256') != '40f262b38ab97aa656b17934ada6d6cf4b68a381ed6b87d689790e842b8819c0'
            or layout.get('emitter_binding') != 'Torus_Particle_01'
            or layout.get('counts') != {'float':55, 'int':3}):
        raise VectorVMLoweringError('unexpected Torus particle dataset')
    for vm, store, index in ((spawn_vm, spawn_store, 15), (update_vm, update_store, 16)):
        if (vm.get('export_index') != index or store.get('export_index') != index
                or store.get('capture_sha256') != TORUS_PROFILES[index][0]
                or store.get('literal_base') != TORUS_PROFILES[index][2]):
            raise VectorVMLoweringError('unexpected Torus execution store')
    if (schedule.get('status') != 'resolved' or schedule.get('kind') != 'stateful_spawn'
            or not schedule.get('output_groups')
            or any(not group.startswith('Torus_Particle_01.') for group in schedule['output_groups'])):
        raise VectorVMLoweringError('Torus requires its recovered stateful schedule')
    if any(type(seed) is not int for seed in (instance_seed, material_seed)):
        raise VectorVMLoweringError('preview seeds must be integers')
    identity = [1.0 if i//4 == i%4 else 0.0 for i in range(16)]
    matrix = identity if component_matrix is None else component_matrix
    if (not isinstance(matrix, (list, tuple)) or len(matrix) != 16 or
            any(not isinstance(v, (float, int)) or not math.isfinite(v) for v in matrix)):
        raise VectorVMLoweringError('component matrix must contain sixteen finite scalar values')
    if not isinstance(vector_field, (tuple, list)) or len(vector_field) != 2:
        raise VectorVMLoweringError('decoded Sand vector field is required')
    field, payload = vector_field
    callbacks = torus_external_functions(field)
    if (not isinstance(payload, bytes) or hashlib.sha256(payload).hexdigest() != field.get('payload_sha256')
            or len(payload) != math.prod(field['dimensions']) * 8):
        raise VectorVMLoweringError('invalid captured vector field payload')
    state = schedule['stateful_spawn']['state']
    lanes = {(0, 'float' if lane['scalar'] == 'float' else 'int32', lane['component']):
             'Niagara.' + lane['attribute_lane'] for lane in layout['lanes']}
    attrs = {name: 'FLOAT' if key[1] == 'float' else 'INT' for key,name in lanes.items()}
    attrs['niagara__alive'] = 'BOOLEAN'
    def inp(name): return {'input': name}
    delta = inp('delta_time')
    common = {(0,'float'):delta, (4,'float'):{'op':'div','args':[1.0,delta]},
              (480,'float'):0.0, (484,'float'):0.0, (488,'float'):0.0, (604,'float'):state['Torus_Particle_01.Age']['next'],
              (612,'int'):instance_seed}
    for i in range(16): common[(80+4*i,'float')] = identity[i]
    spawn_runtime = {**common, (596,'int'):inp('total_spawned'), (616,'int'):material_seed,
                     (624,'float'):0.0, (1336,'float'):0.0, (700,'float'):inp('spawn_interval'),
                     (704,'float'):inp('spawn_start_dt'), (1192,'float'):0.0, (1196,'float'):0.0, (1200,'float'):0.0}
    update_runtime = dict(common)
    for i, value in enumerate(matrix):
        spawn_runtime[(628+4*i,'float')] = value
        update_runtime[(624+4*i,'float')] = value
    index = {'op':'int_add', 'args':[inp('spawn_index'),
             {'op':'int_mul','args':[inp('spawn_group_offset'),-1]}]}
    random = {'op':'preview_random', 'args':[1.0,inp('spawn_index'),instance_seed]}
    spawn = compile_particle_profile(spawn_vm, lanes, spawn_runtime, TORUS_PROFILES[15], execution_index=index,
                             random_value=random, math_mode=math_mode, external_functions=callbacks)
    update = compile_particle_profile(update_vm, lanes, update_runtime, TORUS_PROFILES[16], execution_index=inp('existing_index'),
                              random_value=random, math_mode=math_mode, external_functions=callbacks)
    names = {name.removeprefix('Niagara.').lower():name for name in lanes.values()}
    names.update({name:names[name.lower()] for name in ('Age','Lifetime','NormalizedAge','MaterialRandom')})
    renderers, derived_attrs, derived = _renderer_fields([{'kind':'points','position':'position'}], names)
    attrs.update(derived_attrs)
    spawn_assign = [assign(name,value) for name,value in spawn['outputs'].items()]
    spawn_assign.append(assign('niagara__alive',spawn['alive']))
    changed = [(name,value) for name,value in update['outputs'].items() if value != attribute(name)]
    changed.append(('niagara__alive',update['alive']))
    attrs.update({'niagara_pending.'+name:attrs[name] for name,_ in changed})
    update_assign = [assign('niagara_pending.'+name,value) for name,value in changed]
    update_assign += [assign(name,attribute('niagara_pending.'+name)) for name,_ in changed]
    from ..compact_program import compact_emitter
    emitter = {'name':'Main Menu Torus', 'attributes':attrs,
            'spawn':spawn_assign+derived, 'update':update_assign+derived,
            'alive_attribute':'niagara__alive', 'renderer':renderers[0],
            'vector_fields':{'sand':{'dimensions':field['dimensions'], 'tile':[False,False,False],
                            'values':base64.b64encode(payload).decode('ascii'),
                            'payload_sha256':field['payload_sha256']}},
            'stateful_spawn':schedule['stateful_spawn'], 'dispatch_inputs':True,
            'advance_emitter_tick':True, 'update_existing_only':True}
    return compact_emitter(emitter)
