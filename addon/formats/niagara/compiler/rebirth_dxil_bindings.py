"""Shared reflected runtime and preview bindings for Rebirth DXIL.

The caller supplies verified shader reflection and decoded vector-field data.
The identity owner and clamp tiling remain explicit preview assumptions.
"""


def engine_uniforms(reflection, instance_seed, material_seed, *, emitter_seed=None):
    values = {'Engine_DeltaTime': {'input':'delta_time'},
              'Engine_InverseDeltaTime': {'op':'div', 'args':[1.0, {'input':'delta_time'}]},
              'Engine_Emitter_TotalSpawnedParticles': {'input':'total_spawned'},
              'Engine_Emitter_InstanceSeed':instance_seed,
              'Engine_Emitter_VfxMaterialIndependentParameterInstanceSeed':material_seed,
              'EmitterTickCounter':{'input':'dispatch_tick'},
              'Emitter_Age': {'op':'add', 'args':[{'input':'elapsed'}, {'input':'delta_time'}]},
              'PREV_Emitter_Age': {'input': 'elapsed'}}
    if emitter_seed is not None:
        values['Emitter_RandomSeed'] = emitter_seed
    uniforms = {(buffer['name'], field['offset'], 'i32' if field['type'] in ('int','uint') else 'float'):
                values[field['name']] for buffer in reflection['constant_buffers'] for field in buffer['fields']
                if field['name'] in values}
    return uniforms


def reflected_float4x4_uniforms(reflection, buffer_name, field_name, rows):
    """Bind logical row/column values using the shader's reflected storage order."""
    buffers = [buffer for buffer in reflection["constant_buffers"] if buffer["name"] == buffer_name]
    if len(buffers) != 1:
        raise ValueError("Expected one reflected buffer " + buffer_name)
    buffer = buffers[0]
    matches = [field for field in buffer["fields"] if field["name"] == field_name]
    if len(matches) != 1:
        raise ValueError("Expected one reflected matrix " + field_name)
    field = matches[0]
    major = field.get("matrix_major")
    offset = field["offset"]
    if (field["type"] != "float4x4" or major not in ("row_major", "column_major")
            or "array_count" in field or offset % 16 or offset < buffer["offset"]
            or offset + 64 > buffer["offset"] + buffer["size"]
            or len(rows) != 4 or any(len(row) != 4 for row in rows)):
        raise ValueError("Invalid reflected float4x4 binding for " + field_name)
    storage = rows if major == "row_major" else zip(*rows, strict=True)
    return {(buffer_name, offset + 16 * register + 4 * component, "float"): value
            for register, values in enumerate(storage) for component, value in enumerate(values)}


def reflected_schedule_matrix_uniforms(reflection, schedule, field, prefix):
    """Bind the current and any reflected previous matrix to the cooked VM outputs."""
    from .rebirth_schedule import schedule_matrix_rows

    uniforms = reflected_float4x4_uniforms(reflection, "FNiagaraExternalParameters", field,
                                          schedule_matrix_rows(schedule, prefix))
    buffer_name = "PREV_FNiagaraExternalParameters"
    previous = "PREV_" + field
    if any(buffer["name"] == buffer_name and any(item["name"] == previous for item in buffer["fields"])
           for buffer in reflection["constant_buffers"]):
        uniforms.update(reflected_float4x4_uniforms(
            reflection, buffer_name, previous, schedule_matrix_rows(schedule, prefix, "previous")))
    return uniforms


def preview_owner_motion_uniforms():
    """Bind the current and previous Unreal owner position and velocity lanes."""
    return {
        (buffer, offset + 4 * component, "float"): {"input": phase + symbol + axis}
        for buffer, phase in (("FNiagaraOwnerParameters", ""), ("PREV_FNiagaraOwnerParameters", "previous_"))
        for offset, symbol in ((400, "owner_position_"), (416, "owner_velocity_"))
        for component, axis in enumerate("xyz")
    }


def bind_identity_owner(uniforms):
    for buffer in ('FNiagaraOwnerParameters', 'PREV_FNiagaraOwnerParameters'):
        for matrix in (0,64,128,192,256,320):
            for row in range(4):
                for col in range(4): uniforms[(buffer,matrix+16*row+4*col,'float')] = float(row == col)
        for offset, vector_value in ((384,(0,0,0,1)),(400,(0,0,0,0)),(416,(0,0,0,0)),
                                     (432,(1,0,0,0)),(448,(0,1,0,0)),(464,(0,0,1,0)),
                                     (480,(1,1,1,0)),(496,(0,0,0,0))):
            for component, v in enumerate(vector_value): uniforms[(buffer,offset+4*component,'float')] = float(v)


def bind_vector_field(uniforms, reflection, info, *, suffix='_Emitter_SampleVectorField_VectorField'):
    components = {'TilingAxes':[0.0]*3, 'Dimensions':info['dimensions'],
                  'MinBounds':info['bounds_min'], 'MaxBounds':info['bounds_max']}
    for buffer in reflection['constant_buffers']:
        for field in buffer['fields']:
            base = field['name'].removesuffix(suffix)
            if base != field['name'] and base in components:
                if field['type'] != 'float3': raise ValueError('invalid field uniform type')
                for i,v in enumerate(components[base]): uniforms[(buffer['name'],field['offset']+4*i,'float')] = float(v)
