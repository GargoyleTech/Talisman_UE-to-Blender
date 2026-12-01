"""Expose and sample the compacted point buffer of another emitter."""

import json

from .node_groups import arrange_group, get_or_create_shared_group

BUFFER_TAG = ".talisman_particle_read_buffer"
VECTOR_SAMPLE_LABEL = "Niagara particle vector read"


def emitter_order(emitters):
    dependencies = {}
    exported = set()
    event_sources = set()
    for emitter in emitters:
        name = emitter["name"]
        sources = emitter.get("reads_particles_from", [])
        if (not isinstance(sources, list)
                or any(not isinstance(source, str) or not source for source in sources)
                or len(sources) != len(set(sources))):
            raise ValueError("Invalid particle source declaration on " + name)
        source = emitter.get("location_event_source")
        source_list = emitter.get('location_event_sources')
        if source is not None and source_list is not None:
            raise ValueError("Use one location event source declaration on " + name)
        event_inputs = source_list if source_list is not None else ([source] if source is not None else [])
        if (not isinstance(event_inputs, list) or any(not isinstance(item, str) or not item for item in event_inputs)
                or len(set(event_inputs)) != len(event_inputs)):
            raise ValueError("Invalid location event source on " + name)
        dependencies[name] = list(dict.fromkeys([*sources, *event_inputs]))
        exported.update(sources)
        event_sources.update(event_inputs)
    required = exported | event_sources
    if not required:
        return emitters, exported
    by_name = {emitter["name"]: emitter for emitter in emitters}
    if len(by_name) != len(emitters):
        raise ValueError("Particle dependencies require unique emitter names")
    if missing := required - by_name.keys():
        raise ValueError("Missing particle emitters: " + ", ".join(sorted(missing)))
    for name in event_sources:
        if not by_name[name].get("location_events"):
            raise ValueError("Emitter has no location event writes: " + name)
    for emitter in emitters:
        sources = emitter.get('location_event_sources') or ([emitter['location_event_source']]
                  if emitter.get('location_event_source') else [])
        for source in sources:
            if by_name[source]['location_events']['source_event'] != emitter['location_event_handler']['source_event']:
                raise ValueError("Emitter event source type does not match: " + emitter['name'])

    visiting = set()
    finished = set()
    ordered = []

    def visit(name):
        if name in finished:
            return
        if name in visiting:
            raise ValueError("Cyclic particle dependency on " + name)
        visiting.add(name)
        for source in dependencies[name]:
            visit(source)
        visiting.remove(name)
        finished.add(name)
        ordered.append(by_name[name])

    for name in by_name:
        visit(name)
    return ordered, exported


def export_buffer(graph, rendered, points):
    def _build(tree):
        tree.interface.new_socket(name="Rendered", in_out="INPUT", socket_type="NodeSocketGeometry")
        tree.interface.new_socket(name="Points", in_out="INPUT", socket_type="NodeSocketGeometry")
        tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        inner = type(graph)(tree, {}, None)
        source = inner.node("NodeGroupInput").outputs
        sink = inner.node("NodeGroupOutput")
        tag = inner.node("GeometryNodeStoreNamedAttribute", "Expose current particle buffer")
        tag.domain = "POINT"
        tag.data_type = "BOOLEAN"
        inner.put(tag.inputs["Geometry"], source["Points"])
        tag.inputs["Name"].default_value = BUFFER_TAG
        tag.inputs["Value"].default_value = True
        hide_points = inner.node("GeometryNodeSetPointRadius", "Hide dependency points")
        inner.put(hide_points.inputs["Points"], tag.outputs["Geometry"])
        hide_points.inputs["Radius"].default_value = 0.0
        join = inner.node("GeometryNodeJoinGeometry", "Renderer and particle buffer")
        inner.put(join.inputs["Geometry"], source["Rendered"])
        inner.put(join.inputs["Geometry"], hide_points.outputs["Points"])
        inner.put(sink.inputs["Geometry"], join.outputs["Geometry"])
        arrange_group(tree)

    group = get_or_create_shared_group("Niagara Particle Buffer Export", _build, version=1)
    node = graph.node("GeometryNodeGroup", "Expose current particle buffer")
    node.node_tree = group
    graph.put(node.inputs["Rendered"], rendered)
    graph.put(node.inputs["Points"], points)
    return node.outputs["Geometry"]


def _buffer(graph, name):
    if name not in graph.particle_buffers:
        def _build(tree):
            tree.interface.new_socket(name="Source", in_out="INPUT", socket_type="NodeSocketGeometry")
            tree.interface.new_socket(name="Points", in_out="OUTPUT", socket_type="NodeSocketGeometry")
            inner = type(graph)(tree, {}, None)
            source = inner.node("NodeGroupInput").outputs
            sink = inner.node("NodeGroupOutput")
            marker = inner.node("GeometryNodeInputNamedAttribute", "Particle buffer marker")
            marker.data_type = "BOOLEAN"
            marker.inputs["Name"].default_value = BUFFER_TAG
            select = inner.node("GeometryNodeSeparateGeometry", "Read compacted source points")
            select.domain = "POINT"
            inner.put(select.inputs["Geometry"], source["Source"])
            inner.put(select.inputs["Selection"], marker.outputs["Attribute"])
            inner.put(sink.inputs["Points"], select.outputs["Selection"])
            arrange_group(tree)

        obj, _ = graph.particle_sources[name]
        info = graph.node("GeometryNodeObjectInfo", "Particle source " + name)
        info.inputs["Object"].default_value = obj
        group = get_or_create_shared_group("Niagara Particle Buffer Read", _build, version=1)
        node = graph.node("GeometryNodeGroup", "Read compacted source points")
        node.node_tree = group
        graph.put(node.inputs["Source"], info.outputs["Geometry"])
        graph.particle_buffers[name] = node.outputs["Points"]
    return graph.particle_buffers[name]


def _vector_triplet(graph, expr, attrs):
    """Find a complete explicitly read XYZ triplet with the exact same index."""
    attribute = expr['attribute']
    if (not isinstance(attribute, str) or len(attribute) < 3 or attribute[-2] != '.'
            or attribute[-1] not in 'xyzXYZ'):
        return None
    prefix, axis = attribute[:-1], attribute[-1]
    axes = 'xyz' if axis.islower() else 'XYZ'
    names = tuple(prefix + component for component in axes)
    if any(attrs.get(item) != 'FLOAT' for item in names):
        return None
    try:
        index_key = json.dumps(expr['args'][0], sort_keys=True, separators=(',', ':'), allow_nan=False)
        found = set()
        for item in graph.expressions:
            if (not isinstance(item, dict) or set(item) != {'op', 'source', 'attribute', 'args'}
                    or item.get('op') != 'particle_read' or item.get('source') != expr['source']
                    or item.get('attribute') not in names or not isinstance(item.get('args'), list)
                    or len(item['args']) != 1):
                continue
            if json.dumps(item['args'][0], sort_keys=True, separators=(',', ':'), allow_nan=False) == index_key:
                found.add(item['attribute'])
        if found == set(names):
            return names, axes.index(axis), index_key
    except (TypeError, ValueError, RecursionError):
        pass
    return None


def _vector_sample(graph, source_name, names, index, index_key):
    """Sample three FLOAT fields together, without clamping the source index."""
    key = ('particle_vector_read', source_name, names, index_key)
    node = graph.expression_nodes.get(key)
    if node is not None:
        return node
    group = getattr(graph, 'particle_vector_sample_group', None)
    if group is None:
        def _build(tree):
            tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
            tree.interface.new_socket(name='Index', in_out='INPUT', socket_type='NodeSocketInt')
            for axis in 'XYZ':
                tree.interface.new_socket(name=axis, in_out='INPUT', socket_type='NodeSocketFloat')
                tree.interface.new_socket(name=axis, in_out='OUTPUT', socket_type='NodeSocketFloat')
            inner = type(graph)(tree, {}, None)
            source = inner.node('NodeGroupInput')
            sink = inner.node('NodeGroupOutput')
            combine = inner.node('ShaderNodeCombineXYZ')
            for axis in 'XYZ':
                inner.put(combine.inputs[axis], source.outputs[axis])
            sample = inner.node('GeometryNodeSampleIndex', 'Sample source vector')
            sample.data_type = 'FLOAT_VECTOR'
            sample.domain = 'POINT'
            sample.clamp = False
            inner.put(sample.inputs['Geometry'], source.outputs['Geometry'])
            inner.put(sample.inputs['Value'], combine.outputs['Vector'])
            inner.put(sample.inputs['Index'], source.outputs['Index'])
            split = inner.node('ShaderNodeSeparateXYZ')
            inner.put(split.inputs['Vector'], sample.outputs['Value'])
            for axis in 'XYZ':
                inner.put(sink.inputs[axis], split.outputs[axis])
            arrange_group(tree)

        group = get_or_create_shared_group('Niagara Particle Vector Sample', _build, version=1)
        graph.particle_vector_sample_group = group
    node = graph.node('GeometryNodeGroup', VECTOR_SAMPLE_LABEL)
    node.node_tree = group
    graph.put(node.inputs['Geometry'], _buffer(graph, source_name))
    graph.put(node.inputs['Index'], index)
    for axis, attribute in zip('XYZ', names, strict=True):
        graph.put(node.inputs[axis], graph.named_attribute(attribute, 'FLOAT'))
    graph.expression_nodes[key] = node
    return node


def expression(graph, expr):
    name = expr.get("source")
    args = expr.get("args")
    if not isinstance(name, str) or name not in graph.particle_sources or not isinstance(args, list):
        raise ValueError("Particle read requires a declared source emitter")
    if expr["op"] == "particle_count":
        if set(expr) != {"op", "source", "args"} or args:
            raise ValueError("Invalid particle count expression")
        size = graph.node("GeometryNodeAttributeDomainSize", "Current source particle count")
        size.component = "POINTCLOUD"
        graph.put(size.inputs["Geometry"], _buffer(graph, name))
        return size.outputs["Point Count"], "INT"

    _, attrs = graph.particle_sources[name]
    attribute = expr.get("attribute")
    data_type = attrs.get(attribute) if isinstance(attribute, str) else None
    if (set(expr) != {"op", "source", "attribute", "args"} or len(args) != 1
            or data_type not in {"FLOAT", "INT"}):
        raise ValueError("Particle read requires a FLOAT or INT source attribute and one index")
    index, index_type = graph.expr(args[0])
    if index_type != "INT":
        raise ValueError("Particle read index must be an integer")
    if data_type == 'FLOAT':
        vector = _vector_triplet(graph, expr, attrs)
        if vector is not None:
            names, component, index_key = vector
            node = _vector_sample(graph, name, names, index, index_key)
            return node.outputs['XYZ'[component]], 'FLOAT'
    field = graph.named_attribute(attribute, data_type)
    sample = graph.node("GeometryNodeSampleIndex", "Sample " + name)
    sample.data_type = data_type
    sample.domain = "POINT"
    sample.clamp = False
    graph.put(sample.inputs["Geometry"], _buffer(graph, name))
    graph.put(sample.inputs["Value"], field)
    graph.put(sample.inputs["Index"], index)
    return sample.outputs["Value"], data_type
