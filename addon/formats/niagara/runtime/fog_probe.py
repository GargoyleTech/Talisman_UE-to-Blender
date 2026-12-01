"""Render cooked Niagara fog probes as colored Blender volume grids."""

import bpy


def _material():
    name = "Talisman Niagara Fog Probe"
    material = bpy.data.materials.get(name)
    if material is not None and material.get("ue_niagara_fog_probe") == 1:
        return material
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    volume = tree.nodes.new("ShaderNodeVolumePrincipled")
    volume.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    volume.inputs["Color Attribute"].default_value = "color"
    volume.inputs["Density Attribute"].default_value = "density"
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    output.location.x = 280
    tree.links.new(volume.outputs["Volume"], output.inputs["Volume"])
    material["ue_niagara_fog_probe"] = 1
    return material


def build(g, points, renderer):
    if not hasattr(bpy.types, "GeometryNodeFieldToGrid"):
        raise ValueError("Volumetric fog probes require Blender volume grid nodes")
    radius, _ = g.attribute(renderer["radius_attribute"])
    density, _ = g.attribute(renderer["density_attribute"])
    albedo, _ = g.attribute(renderer["albedo_attribute"])
    cloud = g.node("GeometryNodePointsToVolume", "Spherical fog falloff")
    g.put(cloud.inputs["Points"], points)
    g.put(cloud.inputs["Radius"], radius)
    cloud.inputs["Voxel Amount"].default_value = 40.0
    topology = g.node("GeometryNodeGetNamedGrid", "Fog bounds and falloff")
    g.put(topology.inputs["Volume"], cloud.outputs["Volume"])
    topology.inputs["Name"].default_value = "density"
    topology.inputs["Remove"].default_value = False
    grid = topology.outputs["Grid"]

    voxel_position = g.node("GeometryNodeInputPosition", "Fog voxel position").outputs["Position"]
    falloff = g.node("GeometryNodeSampleGrid", "Sample fog falloff")
    g.put(falloff.inputs["Grid"], grid)
    g.put(falloff.inputs["Position"], voxel_position)
    nearest = g.node("GeometryNodeSampleNearest", "Nearest fog probe")
    nearest.domain = "POINT"
    g.put(nearest.inputs["Geometry"], points)
    g.put(nearest.inputs["Sample Position"], voxel_position)

    def sample(kind, field, label):
        node = g.node("GeometryNodeSampleIndex", label)
        node.data_type = kind
        node.domain = "POINT"
        g.put(node.inputs["Geometry"], points)
        g.put(node.inputs["Value"], field)
        g.put(node.inputs["Index"], nearest.outputs["Index"])
        return node.outputs["Value"]

    fields = g.node("GeometryNodeFieldToGrid", "Bake authored fog density and albedo")
    fields.grid_items.new("FLOAT", "Density")
    fields.grid_items.new("VECTOR", "Albedo")
    g.put(fields.inputs["Topology"], grid)
    # Convert the preview's authored density from centimeter distance to
    # the program's meter distance. Blender applies its own volume lighting.
    strength = g.math("MULTIPLY", sample("FLOAT", density, "Probe density"), 100.0)
    g.put(fields.inputs["Density"], g.math("MULTIPLY", strength, falloff.outputs["Value"]))
    g.put(fields.inputs["Albedo"], sample("FLOAT_VECTOR", albedo, "Probe albedo"))
    result = topology.outputs["Volume"]
    for kind, name, output in (("FLOAT", "density", "Density"), ("VECTOR_FLOAT", "color", "Albedo")):
        store = g.node("GeometryNodeStoreNamedGrid", "Store fog " + name)
        store.data_type = kind
        g.put(store.inputs["Volume"], result)
        store.inputs["Name"].default_value = name
        g.put(store.inputs["Grid"], fields.outputs[output])
        result = store.outputs["Volume"]
    material = g.node("GeometryNodeSetMaterial", "Fog volume material")
    g.put(material.inputs["Geometry"], result)
    material.inputs["Material"].default_value = _material()
    return material.outputs["Geometry"]
