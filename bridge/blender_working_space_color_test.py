"""Run with Blender 5: validate imported colors and non-color channels."""
from pathlib import Path
from types import SimpleNamespace
import sys

import bpy
from mathutils import Color

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from addon.core.blender.colors import ue_linear_to_working
from addon.formats.ue_map import lights, cutscene_import, text_render
from addon.formats.unreal_mesh.sequence_import import Importer
from addon.games.remake import materials as remake
from addon.games.rebirth.materials import rmi_surface as rmi


def near(actual, expected, tol=2e-5):
    assert len(actual) == len(expected), (actual, expected)
    assert all(abs(a - b) < tol for a, b in zip(actual, expected)), (list(actual), expected)


def curve(a, b):
    return {'Times': [{'Value': 0}, {'Value': 1000}], 'Values': [
        {'Value': a, 'InterpMode': 'RCIM_Linear'}, {'Value': b, 'InterpMode': 'RCIM_Linear'}]}


for space in ('Linear Rec.709', 'Linear Rec.2020', 'ACEScg'):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.set_working_color_space(working_space=space, convert_colors=False)
    rgb = (.8, .25, .1)
    expected = tuple(Color(rgb).from_rec709_linear_to_scene_linear())
    near(ue_linear_to_working((*rgb, .37)), (*expected, .37))
    light = lights.create_static_light_data('Test', 'POINT', {'LinearLightColor': dict(zip('RGB', rgb))})
    near(light.color, expected)
    byte_light = lights.create_static_light_data('Byte', 'POINT', {'LightColor': {'R': 204, 'G': 64, 'B': 26}})
    near(byte_light.color, tuple(Color((204/255, 64/255, 26/255)).from_srgb_to_scene_linear()))

    text = text_render.create_text_object('Text', {'TextRenderColor': {'R': 204, 'G': 64, 'B': 26, 'A': 127}},
                                          bpy.context.scene.collection)
    near(text.color, (*tuple(Color((204/255, 64/255, 26/255)).from_srgb_to_scene_linear()), 127/255))

    tree = bpy.data.materials.new('Constants').node_tree
    if tree is None:  # Blender versions where materials require use_nodes
        material = bpy.data.materials['Constants']
        material.use_nodes = True
        tree = material.node_tree
    color = remake._texture_node(tree.nodes, lambda _: None, '/Game/CC401AFF_HDR',
                                  label='color', location=(0, 0), colour_space='sRGB')
    near(color.outputs[0].default_value, (*ue_linear_to_working((204/255, 64/255, 26/255)), 1))
    data = remake._texture_node(tree.nodes, lambda _: None, '/Game/CC401AFF_BC5',
                                 label='data', location=(0, 0), colour_space='Non-Color')
    near(data.outputs[0].default_value, (204/255, 64/255, 26/255, 1))
    raw = remake._texture_node(tree.nodes, lambda _: None, '/Game/CC401AFF_sRGB',
                                label='raw', location=(0, 0), colour_space='Non-Color')
    near(raw.outputs[0].default_value, (204/255, 64/255, 26/255, 1))

    masters, helper, truth = rmi._module_set()
    variant = next(v for v, flags in truth.items() if rmi._master_for_switches(flags).PROFILE_NAME == 'surface')
    payload = {'properties': [
        {'name': 'Parent', 'value': {'ObjectPath': '/Game/Materials/' + variant}},
        {'name': 'VectorParameterValues', 'value': [
            {'ParameterInfo': {'Name': 'Color'}, 'ParameterValue': [*rgb, .37]},
            {'ParameterInfo': {'Name': 'Normal'}, 'ParameterValue': [.8, .25, .1, .37]}]}]}
    class Loader:
        texture_namespace = 'working-' + space
        def __call__(self, path):
            return None
    mat = rmi.build_material('RMI', '/Game/' + space, payload, Loader())
    near(helper._mix_ab(mat.node_tree.nodes['USE_Color'])[1].default_value, (*expected, .37))
    near(helper._mix_ab(mat.node_tree.nodes['USE_Normal'])[1].default_value, (*rgb, .37))

    obj = bpy.data.objects.new('Animated', light)
    bpy.context.scene.collection.objects.link(obj)
    section = {'Type': 'MovieSceneColorSection', 'Properties': {
        'RedCurve': curve(.8, .2), 'GreenCurve': curve(.25, .5), 'BlueCurve': curve(.1, .3)}}
    track = {'Type': 'MovieSceneColorTrack', 'Properties': {
        'PropertyBinding': {'PropertyName': 'LightColor'}, 'Sections': [{'ObjectPath': '/Game/Test.0'}]}}
    cutscene_import._configure_animated_light(obj, [section, track], ['/Game/Test.1'],
        SimpleNamespace(tick_num=1000, scene_fps=24), {})
    bpy.context.scene.frame_set(12)
    bpy.context.view_layer.update()
    near(obj.data.color, ue_linear_to_working((.5, .375, .2)))
    assert all(f.driver.is_valid for f in obj.data.animation_data.drivers)

    span = {'Value': {'LowerBound': {'Type': 'Inclusive', 'Value': {'Value': 0}},
                      'UpperBound': {'Type': 'Exclusive', 'Value': {'Value': 2000}}}}
    section['Properties']['SectionRange'] = span
    sequence = [
        {'Type': 'LevelSequence', 'Name': 'Seq', 'Package': '/Game/Test',
         'Properties': {'MovieScene': {'ObjectPath': '/Game/Test.1'}}},
        {'Type': 'MovieScene', 'Name': 'Scene', 'Package': '/Game/Test', 'Properties': {
            'TickResolution': {'Numerator': 1000}, 'DisplayRate': {'Numerator': 24}, 'PlaybackRange': span,
            'Spawnables': [{'Guid': 'L', 'Name': 'Generic', 'ObjectTemplate': {'ObjectPath': '/Game/Template.light'}}],
            'Possessables': [], 'ObjectBindings': [{'ObjectGuid': 'L', 'Tracks': [{'ObjectPath': '/Game/Test.3'}]}], 'MasterTracks': []}},
        {'Type': section['Type'], 'Name': 'ColorSection', 'Package': '/Game/Test', 'Properties': section['Properties']},
        {'Type': track['Type'], 'Name': 'ColorTrack', 'Package': '/Game/Test', 'Properties': {
            'PropertyBinding': {'PropertyName': 'LightColor'}, 'Sections': [{'ObjectPath': '/Game/Test.2'}]}},
    ]
    class Mounted:
        cache_namespace = 'working-sequence-' + space
        mount_info = {'contentRoot': '/Game/'}
        game_version = 'GAME_UE4_27'
        pbr_mapping = {}
        def request(self, request):
            if request['action'] == 'generic_sequence':
                return {'sequence': {'exports': sequence, 'warnings': []}}
            if request['action'] == 'generic_actor_template':
                return {'template': {'actor': {'Type': 'PointLight', 'Name': 'Point', 'ObjectPath': '/Game/Template.light',
                    'Properties': {'RootComponent': {'ObjectPath': '/Game/Template.light.Component'}}},
                    'components': [{'Type': 'PointLightComponent', 'Name': 'Component',
                        'ObjectPath': '/Game/Template.light.Component', 'Properties': {}}], 'warnings': []}}
            raise AssertionError(request)
    bpy.context.scene.render.fps = 24
    runner = Importer(bpy.context, Mounted(), '/Game/Test', factor=.01, start_frame=1)
    report = runner.run()
    assert report['unsupportedTracks'] == 0, report
    generic = next(item for item in runner.collection.all_objects if item.type == 'LIGHT')
    bpy.context.scene.frame_set(13)
    bpy.context.view_layer.update()
    near(generic.data.color, ue_linear_to_working((.5, .375, .2)))
    print('WORKING_SPACE_OK', space, flush=True)
