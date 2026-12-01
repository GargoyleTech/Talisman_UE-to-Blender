"""Bind camera uniforms for reflected scene load kernels."""


def scene_view_uniforms(reflection):
    """Map reflected Rebirth View fields to the existing camera preview ABI."""
    blocks = [b for b in reflection['constant_buffers'] if b['name'] == 'View']
    if len(blocks) != 1:
        raise ValueError('missing Debris View buffer')
    fields = {x['name']: (x['type'], x['offset']) for x in blocks[0]['fields']}
    expected = {'View_TranslatedWorldToClip': ('float4x4', 0),
                'View_ScreenToWorld': ('float4x4', 896),
                'View_InvDeviceZToWorldZTransform': ('float4', 1168),
                'View_ScreenPositionScaleBias': ('float4', 1184),
                'View_WorldCameraOrigin': ('float3', 1200),
                'View_PreViewTranslation': ('float3', 1248),
                'View_BufferSizeAndInvSize': ('float4', 2576)}
    if any(fields.get(name) != value for name, value in expected.items()):
        raise ValueError('unexpected Debris View fields')
    registers = {**{i: (i, 'xyzw') for i in range(4)},
                 **{56+i: (48+i, 'xyzw') for i in range(4)},
                 73: (65, 'xyzw'), 74: (66, 'xyzw'), 75: (67, 'xyz'),
                 78: (70, 'xyz'), 161: (130, 'xyzw')}
    return {('View', 16*source+4*i, 'float'): {'input': f'scene_view_{target}_{c}'}
            for source, (target, components) in registers.items()
            for i, c in enumerate(components)}
