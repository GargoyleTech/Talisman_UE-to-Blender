"""Verify instance placement, hierarchy and shared geometry for SQEX map types."""
from pathlib import Path
import sys

import bpy
from mathutils import Euler, Matrix, Vector

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from addon.formats.ue_map import map_import

mesh=bpy.data.meshes.new('Instance fixture')
mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)],[],[(0,1,2)])
asset='/Game/Fixture/Prop.Prop'
mesh['ue_virtual_path']=asset
actor='/Game/Fixture.Map:PersistentLevel.Owner'

def ref(path):return dict(ObjectPath=path,ObjectName=f"Object'{path}'")
root=dict(Type='SceneComponent',AttachmentParentOnly=True,Name='Root',Outer=ref(actor),Properties={
    'RelativeLocation':dict(X=1000,Y=2000,Z=3000),'RelativeRotation':dict(Pitch=12,Yaw=37),
    'RelativeScale3D':dict(X=2,Y=3,Z=.5)})
props=dict(StaticMesh=dict(ObjectPath=asset,ObjectName="StaticMesh'Prop'"),RelativeLocation=dict(X=120,Y=-240,Z=360),
           RelativeRotation=dict(Pitch=17,Yaw=63,Roll=27),RelativeScale3D=dict(X=1.5,Y=-2,Z=.75),
           AttachParent=ref(actor+'.Root'),PerInstanceSMData=[
               dict(Translation=dict(X=100,Y=200,Z=300),Rotation=dict(W=1),Scale3D=dict(X=1,Y=2,Z=3)),
               dict(Translation=dict(X=-300,Y=500,Z=100),Rotation=dict(W=.9238795,Z=.3826834),Scale3D=dict(X=.5,Y=.75,Z=1.25))])

def component_matrix(p):
    return Matrix.LocRotScale(map_import.location_from_relative(p.get('RelativeLocation',{}),.01),
                             map_import.rotation_from_relative(p.get('RelativeRotation',{})),
                             map_import.scale_from_entry(p))

def matrix_close(a,b):return max(abs(a[i][j]-b[i][j]) for i in range(4) for j in range(4))<.00005

for kind in ('InstancedStaticMeshComponent','HierarchicalInstancedStaticMeshComponent','FoliageInstancedStaticMeshComponent'):
    for normalized in (False,True):
        entry=dict(Type='FoliageInstancedStaticMeshComponent' if normalized else kind,
                   SourceType=kind,Name='Instances',Outer=ref(actor),Properties=props)
        assert map_import.collect_package_static_mesh_paths_for_import([entry])=={asset}
        assert map_import.collect_asset_names_for_import([entry])[0]=={'Prop'}
        made=[]
        count,missing=map_import.import_map_entries([entry,root],f'{kind}-{normalized}.umap',1,1,
            static_mesh_resolver=lambda path:mesh,component_initializer=lambda obj,e:made.append((obj,e['Name'])),
            game_features=False,import_lights=False,import_splines=False,import_landscapes=False,parent_to_root=False)
        assert count==3 and not missing
        foliage=next(obj for obj,name in made if name=='Instances')
        parent=next(obj for obj,name in made if name=='Root')
        assert foliage.parent==parent and foliage['source_type']==kind
        assert foliage['sqex_foliage_instance_count']==2 and len(foliage.data.vertices)==2
        assert len(foliage.modifiers)==1 and foliage.modifiers[0].type=='NODES'
        bpy.context.view_layer.update()
        rotations=foliage.data.attributes['sqex_foliage_rotation']
        scales=foliage.data.attributes['sqex_foliage_scale']
        for i,source in enumerate(props['PerInstanceSMData']):
            location,rotation,scale=map_import.transform_location_rotation_scale(source,.01)
            expected=component_matrix(root['Properties']) @ component_matrix(props) @ Matrix.LocRotScale(location,rotation,scale)
            actual=foliage.matrix_world @ Matrix.LocRotScale(foliage.data.vertices[i].co,
                Euler(rotations.data[i].vector,'XYZ'),Vector(scales.data[i].vector))
            assert matrix_close(actual,expected),(kind,normalized,i,actual,expected)
        before=foliage.matrix_world @ foliage.data.vertices[0].co
        parent.location.x+=5;bpy.context.view_layer.update()
        assert (foliage.matrix_world @ foliage.data.vertices[0].co-before-Vector((5,0,0))).length<.0001
        # An empty serialized array must not manufacture one rigid placement.
        count,missing=map_import.import_map_entries([{**entry,'Properties':{**props,'PerInstanceSMData':[]}}],
            'Empty.umap',1,1,static_mesh_resolver=lambda path:mesh,game_features=False,
            import_lights=False,import_splines=False,import_landscapes=False,parent_to_root=False)
        assert count==0 and not missing

assert len([o for o in bpy.data.objects if o.get('sqex_foliage_source')])==6
assert len({o.data.as_pointer() for o in bpy.data.objects if o.get('sqex_foliage_source')})==1
print('SQEX_INSTANCING_OK: raw/normalized ISM HISM foliage, local matrices, deferred parents, negative scale, shared sources, empty arrays',flush=True)
