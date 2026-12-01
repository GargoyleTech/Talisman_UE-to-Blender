"""Geometry Nodes building blocks for explicit, ephemeral event records.

The caller owns event detection, payload semantics, scheduling and lifetime.
These helpers do not infer a Niagara event ABI or guarantee cross-object
evaluation order or same-tick delivery.
"""

from .node_groups import arrange_group, get_or_create_shared_group

EVENT_TAG = '.talisman_event_record'


def filter_events(graph, geometry, selection, payload):
    """Filter source points and store caller-specified typed event fields.

    ``payload`` is an iterable of (attribute_name, data_type, field) tuples.
    Values are evaluated on the source point domain. The returned geometry is
    a distinct event stream; it is not a persistent particle buffer.
    """
    payload = list(payload)
    names = set()
    for name, data_type, _ in payload:
        if (not isinstance(name, str) or not name or name == EVENT_TAG or name in names
                or data_type not in {'FLOAT', 'INT', 'BOOLEAN', 'FLOAT_VECTOR', 'FLOAT_COLOR'}):
            raise ValueError('Invalid event payload field')
        names.add(name)
    # Materialize fields on the full source domain before filtering. Anonymous
    # capture fields can be re-evaluated on a filtered domain in Blender.
    marker_name = '.talisman_event_selection'
    if marker_name in names:
        raise ValueError('Reserved event selection attribute')
    mark = graph.node('GeometryNodeStoreNamedAttribute', 'Snapshot event selection')
    mark.domain = 'POINT'
    mark.data_type = 'BOOLEAN'
    mark.inputs['Name'].default_value = marker_name
    graph.put(mark.inputs['Geometry'], geometry)
    graph.put(mark.inputs['Value'], selection)
    events = mark.outputs['Geometry']
    for name, data_type, value in payload:
        store = graph.node('GeometryNodeStoreNamedAttribute', 'Capture event ' + name)
        store.domain = 'POINT'
        store.data_type = data_type
        store.inputs['Name'].default_value = name
        graph.put(store.inputs['Geometry'], events)
        graph.put(store.inputs['Value'], value)
        events = store.outputs['Geometry']
    selected = graph.node('GeometryNodeInputNamedAttribute', 'Event selection')
    selected.data_type = 'BOOLEAN'
    selected.inputs['Name'].default_value = marker_name
    separate = graph.node('GeometryNodeSeparateGeometry', 'Filter event candidates')
    separate.domain = 'POINT'
    graph.put(separate.inputs['Geometry'], events)
    graph.put(separate.inputs['Selection'], selected.outputs['Attribute'])
    clear = graph.node('GeometryNodeRemoveAttribute', 'Clear event selection')
    clear.inputs['Name'].default_value = marker_name
    graph.put(clear.inputs['Geometry'], separate.outputs['Selection'])
    return clear.outputs['Geometry']



def export_events(graph, rendered, events):
    """Tag and expose event points alongside rendered geometry for one output."""
    def _build(tree):
        tree.interface.new_socket(name='Rendered', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Events', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        inner = type(graph)(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')
        tag = inner.node('GeometryNodeStoreNamedAttribute', 'Expose event records')
        tag.domain = 'POINT'
        tag.data_type = 'BOOLEAN'
        tag.inputs['Name'].default_value = EVENT_TAG
        tag.inputs['Value'].default_value = True
        inner.put(tag.inputs['Geometry'], source['Events'])
        hide = inner.node('GeometryNodeSetPointRadius', 'Hide event records')
        hide.inputs['Radius'].default_value = 0.0
        inner.put(hide.inputs['Points'], tag.outputs['Geometry'])
        join = inner.node('GeometryNodeJoinGeometry', 'Renderer and event records')
        inner.put(join.inputs['Geometry'], source['Rendered'])
        inner.put(join.inputs['Geometry'], hide.outputs['Points'])
        inner.put(sink.inputs['Geometry'], join.outputs['Geometry'])
        arrange_group(tree)

    group = get_or_create_shared_group('Niagara Event Buffer Export', _build, version=1)
    node = graph.node('GeometryNodeGroup', 'Expose event records')
    node.node_tree = group
    graph.put(node.inputs['Rendered'], rendered)
    graph.put(node.inputs['Events'], events)
    return node.outputs['Geometry']


def read_events(graph, source_object):
    """Read only event-tagged points from an explicitly selected object."""
    def _build(tree):
        tree.interface.new_socket(name='Source', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Events', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        inner = type(graph)(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')
        marker = inner.node('GeometryNodeInputNamedAttribute', 'Event record marker')
        marker.data_type = 'BOOLEAN'
        marker.inputs['Name'].default_value = EVENT_TAG
        separate = inner.node('GeometryNodeSeparateGeometry', 'Select event records')
        separate.domain = 'POINT'
        inner.put(separate.inputs['Geometry'], source['Source'])
        inner.put(separate.inputs['Selection'], marker.outputs['Attribute'])
        inner.put(sink.inputs['Events'], separate.outputs['Selection'])
        arrange_group(tree)

    info = graph.node('GeometryNodeObjectInfo', 'Event source')
    info.inputs['Object'].default_value = source_object
    group = get_or_create_shared_group('Niagara Event Buffer Read', _build, version=1)
    node = graph.node('GeometryNodeGroup', 'Select event records')
    node.node_tree = group
    graph.put(node.inputs['Source'], info.outputs['Geometry'])
    return node.outputs['Events']


def duplicate_events(graph, events, amount):
    """Create receiver points, retaining event attributes and duplicate index.

    The caller supplies the per-event integer amount and is responsible for
    validating its range and assigning receiver particle IDs and lifetime.
    """
    def _build(tree):
        tree.interface.new_socket(name='Events', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Amount', in_out='INPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Duplicate Index', in_out='OUTPUT', socket_type='NodeSocketInt')
        inner = type(graph)(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')
        duplicate = inner.node('GeometryNodeDuplicateElements', 'Expand event records')
        duplicate.domain = 'POINT'
        inner.put(duplicate.inputs['Geometry'], source['Events'])
        inner.put(duplicate.inputs['Amount'], source['Amount'])
        # Receiver particles are not themselves event records. The copied
        # payload survives, but the transport marker must not propagate.
        remove = inner.node('GeometryNodeRemoveAttribute', 'Clear event record marker')
        remove.inputs['Name'].default_value = EVENT_TAG
        inner.put(remove.inputs['Geometry'], duplicate.outputs['Geometry'])
        inner.put(sink.inputs['Geometry'], remove.outputs['Geometry'])
        inner.put(sink.inputs['Duplicate Index'], duplicate.outputs['Duplicate Index'])
        arrange_group(tree)

    group = get_or_create_shared_group('Niagara Event Duplicate', _build, version=1)
    node = graph.node('GeometryNodeGroup', 'Expand event records')
    node.node_tree = group
    graph.put(node.inputs['Events'], events)
    graph.put(node.inputs['Amount'], amount)
    return node.outputs['Geometry'], node.outputs['Duplicate Index']


def limit_events(graph, events, limit):
    """Keep the first ``limit`` records in their current stream order."""
    if type(limit) is not int or limit < 0:
        raise ValueError('Invalid event record limit')

    def _build(tree):
        tree.interface.new_socket(name='Events', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name='Limit', in_out='INPUT', socket_type='NodeSocketInt')
        tree.interface.new_socket(name='Events', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        inner = type(graph)(tree, {}, None)
        source = inner.node('NodeGroupInput').outputs
        sink = inner.node('NodeGroupOutput')
        index = inner.node('GeometryNodeInputIndex', 'Event record order')
        compare = inner.node('FunctionNodeCompare', 'Limit events per tick')
        compare.data_type = 'INT'
        compare.operation = 'LESS_THAN'
        inputs = [socket for socket in compare.inputs if socket.enabled]
        inner.put(inputs[0], index.outputs['Index'])
        inner.put(inputs[1], source['Limit'])
        select = inner.node('GeometryNodeSeparateGeometry', 'Keep ordered event records')
        select.domain = 'POINT'
        inner.put(select.inputs['Geometry'], source['Events'])
        inner.put(select.inputs['Selection'], compare.outputs['Result'])
        inner.put(sink.inputs['Events'], select.outputs['Selection'])
        arrange_group(tree)

    group = get_or_create_shared_group('Niagara Event Limit', _build, version=1)
    node = graph.node('GeometryNodeGroup', 'Limit events per tick')
    node.node_tree = group
    graph.put(node.inputs['Events'], events)
    graph.put(node.inputs['Limit'], limit)
    return node.outputs['Events']
