"""Precomputed, single-region area-weighted triangle selection for GN.

The caller supplies reference triangles in sampler face order. UE 4.27 builds
area weights ahead of time; this approximation similarly freezes the weights,
but uses Blender reference positions, not UE render LOD or its random stream.
"""
import math

from .node_groups import arrange_group


def region_alias_table(vertices, triangles):
    """Return (probabilities, aliases, total area) for reference triangles."""
    areas = []
    for tri in triangles:
        if len(tri) != 3:
            raise ValueError('Area sampling requires triangle-only region faces')
        a, b, c = (vertices[i] for i in tri)
        ab = [b[i] - a[i] for i in range(3)]
        ac = [c[i] - a[i] for i in range(3)]
        cross = (ab[1]*ac[2]-ab[2]*ac[1], ab[2]*ac[0]-ab[0]*ac[2], ab[0]*ac[1]-ab[1]*ac[0])
        areas.append(0.5 * math.sqrt(sum(v*v for v in cross)))
    total = sum(areas)
    if not math.isfinite(total):
        raise ValueError('Region triangle area must be finite')
    count = len(areas)
    if not count or total <= 0:
        return [], [], total
    scaled = [area * count / total for area in areas]
    probability, alias = [1.0] * count, list(range(count))
    small, large = [], []
    for i in reversed(range(count)):
        (small if scaled[i] < 1 else large).append(i)
    while small and large:
        left, right = small.pop(), large.pop()
        probability[left], alias[left] = scaled[left], right
        scaled[right] += scaled[left] - 1
        (small if scaled[right] < 1 else large).append(right)
    return probability, alias, total


def build_region_area_sampler(vertices, triangles, name='Niagara region area sampler'):
    """Build a GN field group with independent Bucket and Coin fractions.

    Output is the region face index, or -1 for an empty/zero-area region.
    Fractions are clamped to [0, 1); no UE RNG or region-index mapping is
    implied. Tables are baked at construction and must be rebuilt on edits.
    """
    import bpy
    probability, alias, _ = region_alias_table(vertices, triangles)
    tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    for socket, direction, kind in (('Bucket', 'INPUT', 'NodeSocketFloat'),
                                     ('Coin', 'INPUT', 'NodeSocketFloat'),
                                     ('Triangle Index', 'OUTPUT', 'NodeSocketInt')):
        tree.interface.new_socket(name=socket, in_out=direction, socket_type=kind)
    nodes, links = tree.nodes, tree.links
    source, target = nodes.new('NodeGroupInput'), nodes.new('NodeGroupOutput')
    if not probability:
        target.inputs['Triangle Index'].default_value = -1
        return tree
    def math_node(operation, a, b):
        node = nodes.new('ShaderNodeMath')
        node.operation = operation
        for socket, value in zip(node.inputs, (a, b)):
            if isinstance(value, (float, int)):
                socket.default_value = value
            else:
                links.new(value, socket)
        return node.outputs[0]
    def clamp(value):
        return math_node('MAXIMUM', 0.0, math_node('MINIMUM', value, 0.99999994))
    bucket = math_node('FLOOR', math_node('MULTIPLY', clamp(source.outputs['Bucket']), len(probability)), 0.0)
    indexes = []
    for data_type, values in (('FLOAT', probability), ('INT', alias)):
        node = nodes.new('GeometryNodeIndexSwitch')
        node.data_type = data_type
        while len(node.index_switch_items) < len(values):
            node.index_switch_items.new()
        links.new(bucket, node.inputs['Index'])
        for i, value in enumerate(values):
            node.inputs[str(i)].default_value = value
        indexes.append(node.outputs[0])
    choose = nodes.new('GeometryNodeSwitch')
    choose.input_type = 'INT'
    links.new(math_node('LESS_THAN', clamp(source.outputs['Coin']), indexes[0]), choose.inputs['Switch'])
    links.new(indexes[1], choose.inputs['False'])
    links.new(bucket, choose.inputs['True'])
    links.new(choose.outputs[0], target.inputs['Triangle Index'])
    arrange_group(tree)
    return tree


_build_region_area_sampler = build_region_area_sampler

def build_region_area_sampler(vertices, triangles, name='Niagara region area sampler'):
    """Build the sampler and remove its partial group if construction fails."""
    import bpy
    before = set(bpy.data.node_groups)
    try:
        return _build_region_area_sampler(vertices, triangles, name)
    except Exception:
        for group in set(bpy.data.node_groups) - before:
            bpy.data.node_groups.remove(group, do_unlink=True)
        raise
