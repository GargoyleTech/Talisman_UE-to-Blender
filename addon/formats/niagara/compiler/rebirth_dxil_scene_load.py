"""Bind authenticated Rebirth DXIL scene loads to the camera-raycast preview.

ScenePreview samples normalized UVs and quantizes to pixel centers. The
shipping shader uses integer Texture.Load, so this adapter converts the
already-quantized integer coordinates back to pixel-center UVs. Camera-visible
opaque Blender geometry approximates the game's depth and GBuffer normals;
it is not a captured game frame. A camera and scene geometry are required.
Pixel casts assume the preview's finite positive, signed-int-sized image
dimensions and its standard screen scale/bias. The shader gates these casts
on normalized viewport coordinates in [-1, 1]. At the exact outer edge the
preview clamps a pixel coordinate equal to the dimension.
"""


from .dxil_ir import parse_text, ssa_ref
from .dxil_particle import _binding_resolvers, _dxop, token
from .dxil_reflection import parse_reflection
from .lower_float import operation


_DEPTH = 'SceneTexturesStruct_SceneDepthTexture'


_NORMAL = 'SceneTexturesStruct_GBufferATexture'


def scene_load_bindings(assembly):
    """Return an external_reads descriptor for structurally verified DXIL scene loads."""
    reflection = parse_reflection(assembly)
    function = parse_text(assembly, reflection['entry'])
    resources = {r['name']: r for r in reflection['resources']}
    for name in (_DEPTH, _NORMAL):
        item = resources.get(name, {})
        if (item.get('type'), item.get('format'), item.get('dimension'), item.get('register_class'),
                item.get('count')) != ('texture', 'f32', '2d', 't', 1):
            raise ValueError('unexpected DXIL scene texture reflection')
    defs = {i.result: i for block in function.blocks for i in block.instructions if i.result is not None}
    binding, _ = _binding_resolvers(defs, reflection)
    blocks = {i.result: b.label for b in function.blocks for i in b.instructions if i.result is not None}
    found = [i.result for b in function.blocks for i in b.instructions if _dxop(i) == 'textureLoad']
    if not found:
        raise ValueError('unexpected DXIL scene load count')
    loads, pixel_casts = {}, {}
    for result in found:
        load = defs[result]
        args = load.operands
        if len(args) != 9 or token(args[0]) != '66' or token(args[2]) != '0' or any(token(x) != 'undef' for x in args[5:]):
            raise ValueError('unexpected DXIL scene load instruction')
        resource = binding(ssa_ref(args[1]))
        if resource not in (_DEPTH, _NORMAL):
            raise ValueError('unexpected DXIL scene load resource')
        block = blocks[result]
        coords = tuple(ssa_ref(x) for x in args[3:5])
        for coord in coords:
            inst = defs.get(coord)
            if (inst is None or inst.opcode != 'fptoui' or blocks.get(coord) != block
                    or len(inst.operands) != 1 or not inst.operands[0].startswith('float %')
                    or not inst.operands[0].endswith(' to i32')):
                raise ValueError('unexpected DXIL scene pixel coordinate')
            src = inst.operands[0].removeprefix('float %').removesuffix(' to i32')
            if coord in pixel_casts and pixel_casts[coord] != src:
                raise ValueError('conflicting DXIL scene pixel coordinate')
            pixel_casts[coord] = src
        extracts = [i for b in function.blocks for i in b.instructions
                    if i.opcode == 'extractvalue' and ssa_ref(i.operands[0]) == result]
        max_lanes = 1 if resource == _DEPTH else 3
        by_lane = {}
        for ext in extracts:
            if blocks.get(ext.result) != block or not ext.operands[1].isdigit():
                raise ValueError('unexpected DXIL scene result component')
            lane = int(ext.operands[1])
            if lane >= max_lanes or lane in by_lane:
                raise ValueError('unexpected DXIL scene result component')
            by_lane[lane] = ext.result
        if not by_lane or sorted(by_lane) != list(range(len(by_lane))):
            raise ValueError('unexpected DXIL scene result uses')
        loads[result] = (block, resource, coords, tuple(by_lane[i] for i in range(len(by_lane))))
    outputs = {}
    for result, (block, resource, coords, lanes) in loads.items():
        load = defs[result]
        args = load.operands
        if (blocks[result] != block or len(args) != 9 or token(args[0]) != '66'
                or binding(ssa_ref(args[1])) != resource or token(args[2]) != '0'
                or tuple(ssa_ref(x) for x in args[3:5]) != coords
                or any(token(x) != 'undef' for x in args[5:])):
            raise ValueError('unexpected DXIL scene load instruction')
        for coordinate in coords:
            inst = defs.get(coordinate)
            source = pixel_casts.get(coordinate)
            if (inst is None or inst.opcode != 'fptoui' or blocks[coordinate] != block
                    or inst.operands != [f'float %{source} to i32']):
                raise ValueError('unexpected DXIL scene pixel coordinate')
        extracts = [i for b in function.blocks for i in b.instructions
                    if i.opcode == 'extractvalue' and ssa_ref(i.operands[0]) == result]
        if {i.result for i in extracts} != set(lanes):
            raise ValueError('unexpected DXIL scene result uses')
        for lane, result_name in enumerate(lanes):
            inst = defs[result_name]
            if blocks[result_name] != block or inst.operands[1] != str(lane):
                raise ValueError('unexpected DXIL scene result component')
            outputs['%' + result_name] = (coords, 'depth' if resource == _DEPTH else 'normal_' + 'xyz'[lane])

    def bind(phase, ref, kind, resolve):
        cast_source = pixel_casts.get(ref.removeprefix('%'))
        if cast_source is not None:
            if phase not in ('spawn', 'existing') or kind != 'i32':
                raise ValueError('unexpected DXIL scene pixel cast type or phase')
            return operation('to_int_trunc', resolve('%' + cast_source, 'float'))
        selected = outputs.get(ref)
        if selected is None:
            return None
        if phase not in ('spawn', 'existing') or kind != 'float':
            raise ValueError('unexpected DXIL scene result type or phase')
        coords, channel = selected
        uv = [operation('mul', operation('add', operation('to_float', resolve('%' + value, 'i32')), 0.5),
                        {'input': 'scene_view_130_' + axis})
              for value, axis in zip(coords, 'zw', strict=True)]
        return {'op': 'scene_sample', 'args': uv, 'channel': channel}

    return {'resources': {_DEPTH, _NORMAL}, 'blocks': {entry[0] for entry in loads.values()}, 'bind': bind}
