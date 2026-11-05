"""Background Blender regression: source equations, node evaluation and map routing."""

from pathlib import Path
import math
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from addon.formats.ue_map import height_fog, map_import


def close(a, b):
    assert math.isclose(a, b, rel_tol=2e-6, abs_tol=1e-10), (a, b)


def node_density(volume, z, camera_distance=10000):
    """Evaluate the actual built shader's math graph at a sample position."""
    tree = volume.data.materials[0].node_tree
    density_node = tree.nodes["Finite fog extinction"]
    cache = {}
    drivers = {fc.data_path: fc.driver for fc in tree.animation_data.drivers}

    def input_value(socket):
        return output_value(socket.links[0].from_socket) if socket.is_linked else socket.default_value

    def output_value(socket):
        key = socket.as_pointer()
        if key in cache:
            return cache[key]
        node = socket.node
        if node.type == "VALUE":
            driver = drivers[socket.path_from_id("default_value")]
            variables = {v.name: v.targets[0].id.path_resolve(v.targets[0].data_path) for v in driver.variables}
            value = eval(driver.expression, {"__builtins__": {}, "max": max, "min": min}, variables)
        elif node.type == "NEW_GEOMETRY":
            value = (0, 0, z)
        elif node.type == "OBJECT_INFO":
            value = tuple(volume.matrix_world.translation)
        elif node.type == "CAMERA":
            value = camera_distance
        elif node.type == "SEPXYZ":
            value = input_value(node.inputs[0])[list(node.outputs).index(socket)]
        elif node.type == "MATH":
            a, b = (input_value(node.inputs[index]) for index in range(2))
            value = {"ADD": lambda: a+b, "SUBTRACT": lambda: a-b, "MULTIPLY": lambda: a*b,
                     "POWER": lambda: a**b, "MAXIMUM": lambda: max(a,b), "MINIMUM": lambda: min(a,b),
                     "GREATER_THAN": lambda: float(a>b)}[node.operation]()
        else:
            raise AssertionError(node.type)
        cache[key] = value
        return value
    return output_value(density_node.outputs[0])


collection = bpy.data.collections.new("Fog regression")
bpy.context.scene.collection.children.link(collection)
props = {"FogDensity": 0.03, "FogHeightFalloff": 0.5,
         "SecondFogData": {"FogDensity": 0.01, "FogHeightFalloff": 0.2, "FogHeightOffset": 1000},
         "FogInscatteringColor": {"R": 0.2, "G": 0.3, "B": 0.4, "A": 1},
         "StartDistance": 100, "FogMaxOpacity": 0.5}
owner = height_fog.create_height_fog("Height Fog", props, collection, 0.01)
owner.location.z = 17
bpy.context.view_layer.update()
volume = bpy.data.objects[owner["ue_fog_volume_name"]]
assert volume.parent == owner and volume.display_type == "WIRE"
assert all(math.isclose(volume.scale[i], height_fog.DEFAULT_EXTENT_CM[i]*0.01) for i in range(3))
for relative_z in (-100, 0, 10, 50, 100):
    close(node_density(volume, relative_z+17), height_fog.extinction_at_height(props, 0.01, relative_z+17, 17))
assert node_density(volume, 17, camera_distance=0.5) == 0
close(node_density(volume, 17, camera_distance=1.01), height_fog.extinction_at_height(props, 0.01, 17, 17))
owner["ue_fog_max_opacity"] = 0.0
assert node_density(volume, 17) == 0
owner["ue_fog_max_opacity"] = 0.5
owner["ue_fog_density_0"] = 0.0
second_only = {**props, "FogDensity": 0.0}
close(node_density(volume, 17), height_fog.extinction_at_height(second_only, 0.01, 17, 17))
owner["ue_fog_density_0"] = 0.03
owner["ue_fog_volume_half_extent"] = (10, 20, 30)
owner.update_tag()
bpy.context.scene.frame_set(2)
bpy.context.view_layer.update()
assert tuple(volume.scale) == (10, 20, 30)

# Compare the extinction integral with UE4 HeightFogCommon.ush's equations,
# including the horizontal-ray Taylor limit and exp2 transmission.
simple = {"FogDensity": 0.02, "FogHeightFalloff": 0.2}
density_cm, falloff_cm, length_cm, climb_cm = 0.02/1000, 0.2/1000, 100000, 10000
ue_integral = density_cm * (1 - 2**(-falloff_cm*climb_cm)) / (falloff_cm*climb_cm) * length_cm
ue_transmission = 2**(-ue_integral)
steps = 10000
optical_depth = sum(height_fog.extinction_at_height(simple, .01, climb_cm*.01*(i+.5)/steps)
                    * length_cm*.01/steps for i in range(steps))
close(math.exp(-optical_depth), ue_transmission)
horizontal = math.exp(-height_fog.extinction_at_height(simple, .01, 0) * length_cm*.01)
close(horizontal, 2**(-density_cm*math.log(2)*length_cm))
for z in (-100, 0, 100):
    close(height_fog.extinction_at_height(props, .01, z)*100,
          height_fog.extinction_at_height(props, .02, z*2)*200)
assert height_fog.extinction_at_height(simple, .01, -100) > height_fog.extinction_at_height(simple, .01, 0)

entry = {"Type": "ExponentialHeightFogComponent", "Name": "FogFixture",
         "Properties": {**props, "RelativeLocation": {"X": 100, "Y": 200, "Z": 300}, "bHiddenInGame": True}}
before = set(bpy.data.objects)
count, missing = map_import.import_map_entries([entry], "FogRouteFixture.umap", 1, 1,
    import_models=False, import_lights=False, import_cameras=False, import_helpers=False,
    import_reflection_probes=False, import_height_fog=True, game_features=False, parent_to_root=False)
created = set(bpy.data.objects)-before
assert count == 1 and not missing and len(created) == 2
root = next(obj for obj in created if obj.get("ue_height_fog"))
child = next(obj for obj in created if obj.get("ue_height_fog_volume"))
assert tuple(root.location) == tuple(map_import.location_from_relative(entry["Properties"]["RelativeLocation"], .01))
assert root.hide_render and child.hide_render
for options in ({"import_height_fog": False}, {"include_hidden_objects": False}):
    count, missing = map_import.import_map_entries([entry], "FogDisabled.umap", 1, 1,
        import_models=False, import_lights=False, import_cameras=False, import_helpers=False,
        import_reflection_probes=False, game_features=False, **options)
    assert count == 0 and not missing
print("HEIGHT_FOG_SOURCE_NODE_AND_MAP_OK", flush=True)
