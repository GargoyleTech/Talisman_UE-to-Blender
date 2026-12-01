"""Ownership and scene-wide versioned sharing of Blender node groups."""

import bpy

from ....core.blender.import_cache import live_datablock


SHARED_GROUP_KEY = 'talisman_shared_group'
SHARED_VERSION_KEY = 'talisman_group_version'
MAX_DATABLOCK_NAME_BYTES = 255 if getattr(getattr(bpy, 'app', None), 'version', (0, 0, 0)) >= (5, 0, 0) else 63
_SHARED_GROUP_CACHE = {}


def versioned_name(base_name, version=1):
    """Return ``'<base_name> v01'`` and ensure it fits Blender's 63-byte ID limit."""
    if not isinstance(base_name, str) or not base_name.strip():
        raise ValueError('Shared node group base name must be nonempty')
    if type(version) is not int or version < 1:
        raise ValueError('Shared node group version must be a positive integer')
    name = f'{base_name} v{version:02d}'
    if len(name.encode('utf-8')) > MAX_DATABLOCK_NAME_BYTES:
        raise ValueError(f'Shared node group name exceeds {MAX_DATABLOCK_NAME_BYTES} bytes: {name!r}')
    return name


def get_or_create_shared_group(base_name, build, *, tree_type='GeometryNodeTree', version=1):
    """Reuse an existing versioned shared node group in ``bpy.data.node_groups`` or build it.

    Version suffixes (starting at ``v01``) isolate future script updates so
    existing scenes keep their older node groups untouched.
    """
    name = versioned_name(base_name, version)
    cache_key = (tree_type, name)
    cached = _SHARED_GROUP_CACHE.get(cache_key)
    if (cached is not None and live_datablock('node_groups', cached)
            and cached.bl_idname == tree_type and cached.get(SHARED_GROUP_KEY) == name):
        return cached
    existing = bpy.data.node_groups.get(name)
    if (existing is not None and existing.bl_idname == tree_type
            and existing.get(SHARED_GROUP_KEY) == name):
        _SHARED_GROUP_CACHE[cache_key] = existing
        return existing
    if existing is not None:
        for candidate in bpy.data.node_groups:
            if candidate.bl_idname == tree_type and candidate.get(SHARED_GROUP_KEY) == name:
                _SHARED_GROUP_CACHE[cache_key] = candidate
                return candidate
    prior = set(bpy.data.node_groups)
    group = bpy.data.node_groups.new(name, tree_type)
    try:
        group[SHARED_GROUP_KEY] = name
        group[SHARED_VERSION_KEY] = version
        build(group)
    except Exception:
        remove_new_node_groups(prior)
        raise
    _SHARED_GROUP_CACHE[cache_key] = group
    return group


def remove_new_node_groups(previous):
    """Release unused parents first so their nested groups can become unused."""
    pending = set(bpy.data.node_groups).difference(previous)
    while pending:
        unused = [group for group in pending if group.users == 0]
        if not unused:
            break
        for group in unused:
            pending.remove(group)
            bpy.data.node_groups.remove(group)


def _node_height(node):
    """Estimate vertical footprint in node-editor units so tall nodes do not overlap."""
    inputs = sum(1 for s in node.inputs if s.enabled and not s.hide)
    outputs = sum(1 for s in node.outputs if s.enabled and not s.hide)
    sockets = max(inputs, outputs, 1)
    return max(220, 120 + sockets * 26)


def _node_width(node):
    """Estimate horizontal footprint in node-editor units."""
    width = getattr(node, 'width', 140.0) or 140.0
    if node.bl_idname in {'GeometryNodeGroup', 'ShaderNodeGroup'}:
        width = max(width, 220.0)
    elif node.bl_idname in {
        'GeometryNodeStoreNamedAttribute', 'GeometryNodeCaptureAttribute',
        'GeometryNodeSampleIndex', 'GeometryNodeInstanceOnPoints',
    }:
        width = max(width, 200.0)
    return max(width, 140.0)


def arrange_group(tree):
    """Lay out an acyclic node group in dependency columns with non-overlapping rows."""
    nodes = [node for node in tree.nodes if node.bl_idname != 'NodeFrame']
    if not nodes:
        return
    node_set = set(nodes)
    order = {node: idx for idx, node in enumerate(nodes)}
    parents = {node: [] for node in nodes}
    for link in tree.links:
        if link.from_node in node_set and link.to_node in node_set:
            parents[link.to_node].append(link.from_node)
    columns = {}
    visiting = set()

    def column(node):
        if node in columns:
            return columns[node]
        if node.bl_idname == 'NodeGroupInput':
            columns[node] = 0
            return 0
        if node in visiting:
            return 0
        visiting.add(node)
        columns[node] = 1 + max((column(parent) for parent in parents[node]), default=-1)
        visiting.remove(node)
        return columns[node]

    outputs = []
    for node in nodes:
        if node.bl_idname == 'NodeGroupOutput':
            outputs.append(node)
        else:
            column(node)
    max_col = max(columns.values(), default=0)
    for node in outputs:
        columns[node] = max_col + 1 if columns else 0

    by_col = {}
    for node in nodes:
        by_col.setdefault(columns[node], []).append(node)

    y_pos = {}
    x = 0.0
    for col in sorted(by_col):
        col_nodes = by_col[col]
        if col > 0:
            def _barycenter(n):
                placed = [y_pos[p] for p in parents[n] if p in y_pos]
                if not placed:
                    return (1, float(order[n]))
                # Negative because Y decreases downward; sort top-to-bottom.
                return (0, -sum(placed) / len(placed), float(order[n]))
            col_nodes.sort(key=_barycenter)
        y = 0.0
        col_width = 140.0
        for node in col_nodes:
            node.location = (x, y)
            h = _node_height(node)
            y_pos[node] = y - h * 0.5
            y -= h + 40.0
            col_width = max(col_width, _node_width(node))
        x += col_width + 90.0
