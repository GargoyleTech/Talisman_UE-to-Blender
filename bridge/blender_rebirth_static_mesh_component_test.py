"""Verify raw/normalized Rebirth meshes, shared geometry and parent transforms."""
from pathlib import Path
import sys

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from addon.formats.ue_map import map_import

mesh = bpy.data.meshes.new('EndStaticMesh fixture')
mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
asset = '/Game/Fixture/Conveyor.Conveyor'
actor = '/Game/Fixture.Map:PersistentLevel.Conveyor'


def ref(path):
    return dict(ObjectPath=path, ObjectName=f"Object'{path}'")


def matrix(props):
    return Matrix.LocRotScale(
        map_import.location_from_relative(props.get('RelativeLocation', {}), .01),
        map_import.rotation_from_relative(props.get('RelativeRotation', {})),
        map_import.scale_from_entry(props))


root = dict(Type='SceneComponent', AttachmentParentOnly=True, Name='Root', Outer=ref(actor), Properties={
    'RelativeLocation': dict(X=1000, Y=-2000, Z=3000), 'RelativeRotation': dict(Pitch=17, Yaw=43, Roll=-8),
    'RelativeScale3D': dict(X=2, Y=.5, Z=3)})
props = dict(StaticMesh=dict(ObjectPath=asset, ObjectName="StaticMesh'Conveyor'"), AttachParent=ref(actor + '.Root'),
             RelativeLocation=dict(X=120, Y=-240, Z=360), RelativeRotation=dict(Pitch=-12, Yaw=63, Roll=27),
             RelativeScale3D=dict(X=1.5, Y=-2, Z=.75))
made_meshes = []
for normalized in (False, True):
    entry = dict(Type='StaticMeshComponent' if normalized else 'EndStaticMeshComponent',
                 SourceType='EndStaticMeshComponent', Name='EndStaticMesh', Outer=ref(actor),
                 Properties={**props, 'bHiddenInGame': normalized})
    assert map_import.collect_package_static_mesh_paths_for_import([entry]) == {asset}
    assert map_import.collect_asset_names_for_import([entry])[0] == {'Conveyor'}
    made = []
    calls = []

    def resolver(path):
        calls.append(path)
        return mesh

    count, missing = map_import.import_map_entries([entry, root], f'EndStaticMesh-{normalized}.umap', 1, 1,
        static_mesh_resolver=resolver, component_initializer=lambda obj, source: made.append((obj, source)),
        game_features=False, import_lights=False, import_landscapes=False, import_splines=False,
        import_reflection_probes=False, parent_to_root=False)
    assert count == 2 and not missing, (count, missing)
    obj = next(o for o, e in made if e is entry)
    parent = next(o for o, e in made if e is root)
    assert obj.type == 'MESH' and obj.data == mesh and calls == [asset]
    assert obj['source_type'] == 'EndStaticMeshComponent'
    assert obj.hide_render == normalized and obj.hide_get() == normalized
    assert obj.parent == parent
    bpy.context.view_layer.update()
    expected = matrix(root['Properties']) @ matrix(props)
    assert max(abs(obj.matrix_world[i][j] - expected[i][j]) for i in range(4) for j in range(4)) < .00005
    before = obj.matrix_world.translation.copy()
    parent.location.x += 5
    bpy.context.view_layer.update()
    assert abs(obj.matrix_world.translation.x - before.x - 5) < .00005
    made_meshes.append(obj)
    count, missing = map_import.import_map_entries([entry], 'ModelsOff.umap', 1, 1, import_models=False,
        static_mesh_resolver=lambda path: (_ for _ in ()).throw(AssertionError('Models disabled')),
        game_features=False, import_lights=False, import_splines=False, import_landscapes=False,
        import_reflection_probes=False, parent_to_root=False)
    assert count == 0 and not missing

assert made_meshes[0].data == made_meshes[1].data
print('REBIRTH_STATIC_MESH_COMPONENT_OK: raw/normalized, dependency discovery, shared mesh, hierarchy, models switch')
