"""Verify component filtering and map collection placement in Blender."""
from pathlib import Path
import sys
import bpy
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import addon
addon.register()
from addon.formats.ue_map import map_import

def entry(kind, name, **props):
    return {"Type": kind, "Name": name, "Properties": props}

def ref(path):
    return {"ObjectPath": path, "ObjectName": "StaticMesh'%s'" % path}

def run(name, data, **options):
    return map_import.import_map_entries(data, name, 1, 1, game_features=False,
        static_mesh_resolver=lambda path: None if "Missing" in path else bpy.data.meshes.new(path),
        **options)

entries = [entry("StaticMeshComponent", "Basic", StaticMesh=ref("/Engine/BasicShapes/Cube.Cube")),
           entry("StaticMeshComponent", "Missing", StaticMesh=ref("/Game/Missing.Missing")),
           entry("StaticMeshComponent", "Hidden", StaticMesh=ref("/Game/Hidden.Hidden"), bHiddenInGame=True),
           entry("ArrowComponent", "Arrow"), entry("CameraComponent", "Cam"),
           entry("PointLightComponent", "Point"), entry("DirectionalLightComponent", "Sun")]
run("Categories.umap", entries)
root = bpy.data.collections["Categories"]
assert root.children.get("Categories_Primitives")
assert root.children.get("Categories_MissingAssets")
assert root.children.get("Categories_Cameras")
assert root.children.get("Categories_Arrows")
lights = root.children["Categories_Lights"]
assert lights.children.get("Categories_PointLights") and lights.children.get("Categories_SunLights")
run("Filtered.umap", entries, import_static_meshes=False, import_helpers=False,
    import_cameras=False, include_hidden_objects=False)
root = bpy.data.collections["Filtered"]
assert not root.children.get("Filtered_Primitives")
assert not root.children.get("Filtered_MissingAssets")
assert not root.children.get("Filtered_Arrows")
assert not root.children.get("Filtered_Cameras")
called = []
map_import.import_map_entries(entries, "NoHidden.umap", 1, 1, game_features=False,
    include_hidden_objects=False, static_mesh_resolver=lambda path: called.append(path) or bpy.data.meshes.new(path))
assert not any("Hidden" in path for path in called)
print("MAP_COMPONENT_FILTERS_OK")
