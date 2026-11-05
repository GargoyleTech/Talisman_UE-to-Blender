"""Generate the supplied R_Deform Along Curves UE v1 Geometry Nodes setup.

Reconstructed from ``example geometry nodes.blend``, object
``sm_motorist_barriere_1.002``. The authored graph and bounds-aware normalization are built in Python;
no .blend file, external object names or add-on imports are needed at runtime.
The modifier values are the saved instance values, rather than group defaults.
Normalize length uses (X - min X) / (max X - min X), with zero-size bounds
handled by Blender's safe divide. The undeformed source passthrough is removed.
Redundant joins and zero subtraction are bypassed; four multiply/scale-and-add
pairs use Vector Math Multiply Add nodes.
Subdivision is deliberately excluded as requested.
Rotate axis? is initialized from the retained Unreal forward axis. The average
saved endpoint scales initialize an editable XYZ Scale modifier input. Scale
is applied to source geometry before deformation and length normalization.
The per-segment component-frame implementation remains an opt-in script path;
ordinary imports have no segment data modifier or attribute dependency.
Endpoint roll initializes editable curve tilt; cross-section offset remains
retained metadata. Two-point spans use cubic-parameter sampling for both their
shape and tilt, with curve-space frames transformed after deformation.

Run this file in Blender's Text Editor after a Talisman spline-mesh import to
place each mesh at its curve's world origin with its own rotation/scale, then
attach the setup. This also repairs older curve-parented imports. For explicit objects use
``attach_modifier(mesh_object, curves_object)``. Blender 5.0+ is required by the
authored bundle nodes. Repeated calls reuse the generated group and modifiers.
"""

import hashlib
import json
import math

import bpy
from mathutils import Matrix, Vector

# This file also runs independently in Blender's Text Editor. Keep an English
# fallback for standalone copies that do not have the add-on's language folder.
if globals().get("__package__"):
    from ...language import strings as _text
else:
    class _StandaloneLanguage:
        MESSAGE_SPLINE_EXPECTED_SEGMENTS = 'Expected a nonempty segment list'
        MESSAGE_SPLINE_EXPECTED_TRANSFORM = 'Expected a 4x4 component transform'
        MESSAGE_SPLINE_NONFINITE_PROFILE = 'Nonfinite spline profile settings'
        MESSAGE_SPLINE_INVALID_INDEX = 'Invalid spline index'
        MESSAGE_SPLINE_INDEX_OUTSIDE = 'Spline index outside curve'
        MESSAGE_SPLINE_DUPLICATE_INDEX = 'Duplicate spline index'
        MESSAGE_SPLINE_INCOMPLETE_SEGMENTS = 'Segment metadata does not cover every spline'
        MESSAGE_SPLINE_MISSING_PROPERTY = '{identifier} has no {name} property'
        MESSAGE_SPLINE_REQUIRES_BLENDER_5 = 'The authored spline deformation nodes require Blender 5.0 or newer'
        MESSAGE_SPLINE_NONFINITE_SCALE = 'Nonfinite cross-section scale'
        MESSAGE_SPLINE_SCALE_SOCKET = "Additional multiplier in the spline's cross-section frame"
        MESSAGE_SPLINE_SOURCE_SCALE_SOCKET = 'Source XYZ scale before deformation; Y/Z control the spline cross-section'
        MESSAGE_SPLINE_SMOOTH_SOCKET = "Ease endpoint tilt using Unreal's smoothstep interpolation"
        MESSAGE_SPLINE_GEOMETRY_SOCKET = 'The geometry to deform'
        MESSAGE_SPLINE_GROUP_DESCRIPTION = 'Deform a mesh along curves with array options'
        MESSAGE_SPLINE_PROFILE_UNAVAILABLE = 'Spline profile metadata unavailable: {error}'
        MESSAGE_SPLINE_FORWARD_UNREADABLE = 'Unreadable forward-axis metadata; Rotate axis? left at zero'
        MESSAGE_SPLINE_FORWARD_MIXED = 'Mixed or unknown forward axes; Rotate axis? left at zero'
        MESSAGE_SPLINE_SCALE_MIGRATED = 'Object scale differs from the saved average and was preserved; authored endpoint scales are now applied by nodes'
        MESSAGE_SPLINE_ORIENTATION_UNREADABLE = 'Unreadable orientation metadata: {error}'
        MESSAGE_SPLINE_ENDPOINTS_UNREADABLE = 'Unreadable endpoint scales; modifier scale retained'
        MESSAGE_SPLINE_ROLL_MIXED = 'Mixed smooth-roll settings; use segment profiles for exact interpolation'

    _text = _StandaloneLanguage()


GROUP_NAME = "R_Deform Along Curves UE v1"
MODIFIER_NAME = "Deform Along Curves"
MIN_BLENDER = (5, 0, 0)
SCHEMA = 1
_GROUP_SCHEMA = "ue_spline_deform_schema"
_GROUP_SOURCE = "ue_spline_deform_source"
_MODIFIER_KEY = "ue_spline_deformation_modifier"
_AVERAGE_SCALE_KEY = "ue_spline_average_object_scale"
_PROFILE_GRAPH = "ue_spline_profile_graph"
_PROFILE_DATA = "ue_spline_profile_data"
_PROFILE_REVISION = "editable-average-scale-native-tilt"
_AVERAGE_INPUT_KEY = "ue_spline_average_modifier_scale"
REFERENCE_SIGNATURE = '6ab7b92ed2fce8b94f7cf28c322b8b3456f94d7c5cdaa64f359371321d28ca4a'

MODIFIER_SETTINGS = {'Offset along curve': 0.0,
 'Deform': True,
 'Normalize length': True,
 'Normalize offset': False,
 'Eat': False,
 'Rotate axis?': [0.0, 0.0, 0.0],
 'Ignore world position': True}

# Socket name, direction, type and authored interface defaults.
_INTERFACE = [('Geometry', 'OUTPUT', 'NodeSocketGeometry',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE'}),
 ('Geometry', 'INPUT', 'NodeSocketGeometry',
  {'description': 'Geometry',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE'}),
 ('Curve', 'INPUT', 'NodeSocketGeometry',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE'}),
 ('Curves Object', 'INPUT', 'NodeSocketObject',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': True,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE'}),
 ('Offset along curve', 'INPUT', 'NodeSocketFloat',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'subtype': 'FACTOR',
   'default_value': 0.0,
   'min_value': 0.0,
   'max_value': 1.0}),
 ('Deform', 'INPUT', 'NodeSocketBool',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'default_value': True}),
 ('Normalize length', 'INPUT', 'NodeSocketBool',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'default_value': False}),
 ('OR Geometry', 'INPUT', 'NodeSocketGeometry',
  {'description': _text.MESSAGE_SPLINE_GEOMETRY_SOCKET,
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE'}),
 ('Normalize offset', 'INPUT', 'NodeSocketBool',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'default_value': True}),
 ('Eat', 'INPUT', 'NodeSocketBool',
  {'description': 'Eat',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'default_value': False}),
 ('Rotate axis?', 'INPUT', 'NodeSocketRotation',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'default_value': [-1.5707963705062866, 0.0, 0.0]}),
 ('Ignore world position', 'INPUT', 'NodeSocketBool',
  {'description': '',
   'hide_value': False,
   'hide_in_modifier': False,
   'force_non_field': False,
   'menu_expanded': False,
   'optional_label': False,
   'attribute_domain': 'POINT',
   'default_attribute_name': '',
   'structure_type': 'AUTO',
   'default_input': 'VALUE',
   'default_value': False})]

# Type, name, parent frame, properties, input defaults, bundle items.
_NODES = [('NodeGroupOutput', 'Group Output', None,
  {'location': [5347.43310546875, -4.6018500328063965],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'is_active_output': True},
  [], []),
 ('GeometryNodeInputPosition', 'Position.002', 'Frame.007',
  {'location': [457.3375244140625, -474.5450744628906],
   'width': 101.99983215332031,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [], []),
 ('NodeGroupInput', 'Group Input', 'Frame.007',
  {'location': [29.794708251953125, -199.63818359375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeSampleCurve', 'Sample Curve', 'Deformation math',
  {'location': [628.9739990234375, -477.008056640625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'mode': 'LENGTH',
   'data_type': 'FLOAT'},
  [(1, 'Value', 0.0), (2, 'Factor', 0.28318583965301514), (3, 'Length', 0.0), (4, 'Curve Index', 0)], []),
 ('ShaderNodeVectorMath', 'Vector Math.005', 'Deformation math',
  {'location': [1049.66650390625, -647.2525024414062],
   'width': 140.85977172851562,
   'height': 100.0,
   'label': 'Width + Height',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'MULTIPLY_ADD'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [1.0, 1.0, 1.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeVectorMath', 'Vector Math.006', 'Deformation math',
  {'location': [2000.175537109375, -574.794677734375],
   'width': 140.0,
   'height': 100.0,
   'label': 'Scale (Profile)',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'SCALE'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [0.0, 0.0, 0.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeVectorMath', 'Vector Math.003', 'Deformation math',
  {'location': [915.975341796875, -686.077392578125],
   'width': 103.97492980957031,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'SCALE'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [0.0, 0.0, 0.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeVectorMath', 'Vector Math.002', 'Deformation math',
  {'location': [907.95703125, -627.8754272460938],
   'width': 124.34086608886719,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'CROSS_PRODUCT'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [0.0, 0.0, 0.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('GeometryNodeSetPosition', 'Set Position', None,
  {'location': [4718.63623046875, 651.1538696289062],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Selection', True), (2, 'Position', [0.0, 0.0, 0.0]), (3, 'Offset', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeInstanceOnPoints', 'Instance on Points', 'Object Instancing',
  {'location': [1029.6383056640625, -232.800537109375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Selection', True), (3, 'Pick Instance', True), (4, 'Instance Index', 0), (5, 'Rotation', [0.0, 0.0, 0.0]),
   (6, 'Scale', [1.0, 1.0, 1.0])],
  []),
 ('GeometryNodeStoreNamedAttribute', 'Store Named Attribute', 'Object Instancing',
  {'location': [186.8839111328125, -152.2366943359375],
   'width': 212.21139526367188,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'FLOAT',
   'domain': 'POINT'},
  [(1, 'Selection', True), (2, 'Name', 'Length'), (3, 'Value', 0.0)], []),
 ('GeometryNodeInputNamedAttribute', 'Named Attribute', 'Deformation math',
  {'location': [200.156494140625, -1023.9005126953125],
   'width': 139.98468017578125,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'INT'},
  [(0, 'Name', 'deform_index')], []),
 ('GeometryNodeSetPosition', 'Set Position.001', 'Object Instancing',
  {'location': [623.3157958984375, -211.983642578125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Selection', True), (2, 'Position', [0.0, 0.0, 0.0]), (3, 'Offset', [0.0, 0.0, 0.0])], []),
 ('NodeGroupInput', 'Group Input.005', None,
  {'location': [3780.3603515625, 884.7145385742188],
   'width': 153.3031463623047,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('NodeFrame', 'Deformation math', None,
  {'location': [1326.11962890625, 617.3294067382812],
   'width': 2170.88037109375,
   'height': 1176.38818359375,
   'label': 'Deformation math',
   'use_custom_color': True,
   'color': [0.3598898947238922, 0.4045274257659912, 0.4324258267879486],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'shrink': True,
   'label_size': 20},
  [], []),
 ('NodeFrame', 'Object Instancing', None,
  {'location': [1789.9412841796875, 1225.0941162109375],
   'width': 1199.8822021484375,
   'height': 382.79998779296875,
   'label': 'Object Instancing',
   'use_custom_color': True,
   'color': [0.5141833424568176, 0.6079999804496765, 0.42740482091903687],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'shrink': True,
   'label_size': 20},
  [], []),
 ('NodeReroute', 'Reroute', None,
  {'location': [1417.673583984375, 1034.7667236328125],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketGeometry'},
  [], []),
 ('ShaderNodeSeparateXYZ', 'Separate XYZ.003', 'Frame.007',
  {'location': [924.7149658203125, -621.2300415039062],
   'width': 147.50112915039062,
   'height': 100.0,
   'label': 'Separate vert pos',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(0, 'Vector', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeSplineLength', 'Spline Length', 'Deformation math',
  {'location': [203.98876953125, -986.6063232421875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeSampleIndex', 'Sample Index', 'Deformation math',
  {'location': [501.5048828125, -942.6727294921875],
   'width': 142.75381469726562,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'FLOAT',
   'domain': 'CURVE',
   'clamp': False},
  [(1, 'Value', 0.0), (2, 'Index', 0)], []),
 ('NodeFrame', 'Frame.007', None,
  {'location': [-305.4706115722656, 864.0353393554688],
   'width': 1287.7647705078125,
   'height': 973.6235961914062,
   'label': 'Mutual object prep and bbox calculation',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'shrink': True,
   'label_size': 20},
  [], []),
 ('ShaderNodeMath', 'Math.018', 'Frame.001',
  {'location': [247.1556396484375, -281.138916015625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'MULTIPLY',
   'use_clamp': False},
  [(0, 'Value', 1.0), (1, 'Value_001', -1.0), (2, 'Value_002', 0.5)], []),
 ('ShaderNodeVectorMath', 'Vector Math.008', 'Frame.007',
  {'location': [599.9762573242188, -628.6685180664062],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'ADD'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [0.0, 0.0, 0.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('GeometryNodeSelfObject', 'Self Object.001', 'Frame.007',
  {'location': [65.4036865234375, -825.1867065429688],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeObjectInfo', 'Object Info.002', 'Frame.007',
  {'location': [230.20074462890625, -688.4057006835938],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'transform_space': 'ORIGINAL'},
  [(1, 'As Instance', False)], []),
 ('GeometryNodeObjectInfo', 'Object Info.003', 'Frame.007',
  {'location': [489.4979248046875, -243.91363525390625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'transform_space': 'RELATIVE'},
  [(1, 'As Instance', False)], []),
 ('GeometryNodeSeparateComponents', 'Separate Components', 'Frame.007',
  {'location': [883.935302734375, -230.73687744140625],
   'width': 160.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeObjectInfo', 'Object Info.004', 'Frame.007',
  {'location': [217.25335693359375, -425.4775085449219],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'transform_space': 'ORIGINAL'},
  [(1, 'As Instance', False)], []),
 ('GeometryNodeTransform', 'Transform Geometry.003', 'Frame.007',
  {'location': [1117.7025146484375, -35.65057373046875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Mode', 'Components'), (2, 'Translation', [0.0, 0.0, 0.0]), (3, 'Rotation', [0.0, 0.0, 0.0]),
   (4, 'Scale', [1.0, 1.0, 1.0])],
  []),
 ('ShaderNodeVectorMath', 'Vector Math.007', 'Deformation math',
  {'location': [1738.26171875, -851.624267578125],
   'width': 140.0,
   'height': 100.0,
   'label': 'Position + Extension',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'MULTIPLY_ADD'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [1.0, 1.0, 1.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeMath', 'Math.017', 'Frame.001',
  {'location': [209.2266845703125, -39.81156921386719],
   'width': 137.80674743652344,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'LESS_THAN',
   'use_clamp': False},
  [(0, 'Value', 0.0), (1, 'Value_001', 0.0), (2, 'Value_002', 0.5)], []),
 ('GeometryNodeSwitch', 'Switch.008', 'Frame.001',
  {'location': [403.7513427734375, -45.501678466796875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'input_type': 'FLOAT'},
  [(0, 'Switch', False), (1, 'False', 0.0), (2, 'True', 0.0)], []),
 ('GeometryNodeInputRadius', 'Radius', 'Deformation math',
  {'location': [499.7288818359375, -686.7596435546875],
   'width': 100.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [], []),
 ('NodeCombineBundle', 'Combine Bundle', 'Frame.007',
  {'location': [1092.551513671875, -600.98193359375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'define_signature': False},
  [(0, 'Item_9', 0.0), (1, 'Item_10', 0.0), (2, 'Item_11', 0.0)],
  [('FLOAT', 'Relative vertex X', 'AUTO'), ('FLOAT', 'Relative vertex Y', 'AUTO'),
   ('FLOAT', 'Relative vertex Z', 'AUTO')]),
 ('GeometryNodeInputPosition', 'Position.003', 'Deformation math',
  {'location': [1309.843017578125, -327.71063232421875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeSetPosition', 'Set Position.004', None,
  {'location': [4387.904296875, 783.8306274414062],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Selection', True), (2, 'Position', [0.0, 0.0, 0.0]), (3, 'Offset', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeGeometryToInstance', 'Geometry to Instance.001', 'Object Instancing',
  {'location': [506.5457763671875, -35.8070068359375],
   'width': 160.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('ShaderNodeSeparateXYZ', 'Separate XYZ.006', 'Deformation math',
  {'location': [700, 330],
   'width': 140.0,
   'height': 100.0,
   'label': 'Source bounds size',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(0, 'Vector', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeBoundBox', 'Bounding Box.001', 'Deformation math',
  {'location': [312.26708984375, -35.7666015625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Use Radius', True)], []),
 ('ShaderNodeCombineXYZ', 'Combine XYZ.004', 'Deformation math',
  {'location': [860.6181640625, -324.4574890136719],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [(0, 'X', 1.0), (1, 'Y', 1.0), (2, 'Z', 1.0)], []),
 ('ShaderNodeMath', 'Math.025', 'Deformation math',
  {'location': [677.751953125, -323.0572814941406],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'DIVIDE',
   'use_clamp': False},
  [(0, 'Value', 821.9999389648438), (1, 'Value_001', 1562.7999267578125), (2, 'Value_002', 0.5)], []),
 ('ShaderNodeMath', 'Math.020', 'Frame.001',
  {'location': [245.1654052734375, -229.7003936767578],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'GREATER_THAN',
   'use_clamp': False},
  [(0, 'Value', 0.0), (1, 'Value_001', 1.0), (2, 'Value_002', 0.5)], []),
 ('GeometryNodeSwitch', 'Switch.010', 'Frame.001',
  {'location': [598.7254638671875, -90.36700439453125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'input_type': 'FLOAT'},
  [(0, 'Switch', True), (1, 'False', 0.0), (2, 'True', 0.0)], []),
 ('ShaderNodeMath', 'Math', 'Frame.001',
  {'location': [242.5543212890625, -137.8470001220703],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'SUBTRACT',
   'use_clamp': False},
  [(0, 'Value', 1.0), (1, 'Value_001', 387.12994384765625), (2, 'Value_002', 0.5)], []),
 ('GeometryNodeSwitch', 'Switch.002', 'Deformation math',
  {'location': [1050.299072265625, -242.7513427734375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'input_type': 'VECTOR'},
  [(0, 'Switch', True), (1, 'False', [1.0, 1.0, 1.0]), (2, 'True', [1.0, 1.0, 1.0])], []),
 ('GeometryNodeStoreNamedAttribute', 'Store Named Attribute.002', 'Frame.007',
  {'location': [686.9605712890625, -257.733154296875],
   'width': 160.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'INT',
   'domain': 'CURVE'},
  [(1, 'Selection', True), (2, 'Name', 'deform_index'), (3, 'Value', -22)], []),
 ('GeometryNodeInputIndex', 'Index.003', 'Frame.007',
  {'location': [487.5484619140625, -379.5130310058594],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeSplineLength', 'Spline Length.002', 'Object Instancing',
  {'location': [30.2735595703125, -272.9033203125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('GeometryNodeInputNamedAttribute', 'Named Attribute.004', 'Deformation math',
  {'location': [228.3199462890625, -188.81167602539062],
   'width': 139.98468017578125,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'FLOAT'},
  [(0, 'Name', 'Length')], []),
 ('GeometryNodeRealizeInstances', 'Realize Instances.004', 'Frame',
  {'location': [253.08154296875, -36.025421142578125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(1, 'Selection', True), (2, 'Realize All', True), (3, 'Depth', 0)], []),
 ('NodeReroute', 'Reroute.002', 'Deformation math',
  {'location': [35.2059326171875, -909.8680419921875],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketBundle'},
  [], []),
 ('NodeReroute', 'Reroute.003', None,
  {'location': [1240.5849609375, -50.35792541503906],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketBundle'},
  [], []),
 ('ShaderNodeVectorMath', 'Vector Math.011', 'Deformation math',
  {'location': [1815.8837890625, -206.72528076171875],
   'width': 140.0,
   'height': 100.0,
   'label': 'Scale + Offset',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'MULTIPLY_ADD'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [1.0, 1.0, 1.0]),
   (2, 'Vector_002', [0.0, 0.0, 0.0]), (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeMath', 'Math.003', 'Deformation math',
  {'location': [1049.199951171875, -179.53485107421875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'SUBTRACT',
   'use_clamp': False},
  [(0, 'Value', 0.0), (1, 'Value_001', 1.649999976158142), (2, 'Value_002', 0.5)], []),
 ('ShaderNodeCombineXYZ', 'Combine XYZ.005', 'Deformation math',
  {'location': [1607.2548828125, -113.04681396484375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(0, 'X', 605.0999755859375), (1, 'Y', 0.0), (2, 'Z', 0.0)], []),
 ('ShaderNodeMapRange', 'Map Range', 'Deformation math',
  {'location': [1417.065673828125, -132.28201293945312],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'clamp': False,
   'interpolation_type': 'LINEAR',
   'data_type': 'FLOAT'},
  [(0, 'Value', 1.0), (1, 'From Min', 0.0), (2, 'From Max', 1.0), (3, 'To Min', 0.0), (4, 'To Max', 1.0),
   (5, 'Steps', 4.0), (6, 'Vector', [0.0, 0.0, 0.0]), (7, 'From_Min_FLOAT3', [0.0, 0.0, 0.0]),
   (8, 'From_Max_FLOAT3', [1.0, 1.0, 1.0]), (9, 'To_Min_FLOAT3', [0.0, 0.0, 0.0]),
   (10, 'To_Max_FLOAT3', [1.0, 1.0, 1.0]), (11, 'Steps_FLOAT3', [4.0, 4.0, 4.0])],
  []),
 ('GeometryNodeSwitch', 'Switch.006', 'Deformation math',
  {'location': [1205.487060546875, -115.05221557617188],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'input_type': 'FLOAT'},
  [(0, 'Switch', False), (1, 'False', 1.0), (2, 'True', 0.0)], []),
 ('ShaderNodeMath', 'Math.014', 'Deformation math',
  {'location': [422.82373046875, -333.4241638183594],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'operation': 'ADD',
   'use_clamp': False},
  [(0, 'Value', 0.0), (1, 'Value_001', 93.29999542236328), (2, 'Value_002', 0.5)], []),
 ('ShaderNodeVectorMath', 'Vector Math', 'Frame.007',
  {'location': [601.1395874023438, -786.21142578125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'SUBTRACT'},
  [(0, 'Vector', [1.0, 1.0, 1.0]), (1, 'Vector_001', [0.0, 0.0, 0.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeSeparateXYZ', 'Separate XYZ.002', 'Deformation math',
  {'location': [240.1844482421875, -330.3722839355469],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [(0, 'Vector', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeDeleteGeometry', 'Delete Geometry', 'Frame',
  {'location': [643.905517578125, -65.16773986816406],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'mode': 'ALL',
   'domain': 'FACE'},
  [(1, 'Selection', True)], []),
 ('ShaderNodeMath', 'Math.006', 'Frame',
  {'location': [334.581298828125, -163.88668823242188],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'GREATER_THAN',
   'use_clamp': False},
  [(0, 'Value', 591.9999389648438), (1, 'Value_001', 521.4999389648438), (2, 'Value_002', 0.5)], []),
 ('GeometryNodeInputNamedAttribute', 'Named Attribute.002', 'Frame',
  {'location': [30.340576171875, -234.1172332763672],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'FLOAT'},
  [(0, 'Name', 'Length')], []),
 ('GeometryNodeSwitch', 'Switch.007', None,
  {'location': [4149.65283203125, 853.7777709960938],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'input_type': 'GEOMETRY'},
  [(0, 'Switch', False)], []),
 ('NodeReroute', 'Reroute.001', 'Frame',
  {'location': [118.4833984375, -478.0057373046875],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketFloat'},
  [(0, 'Input', 0.0)], []),
 ('ShaderNodeMath', 'Math.011', 'Frame',
  {'location': [351.53857421875, -444.38714599609375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'LESS_THAN',
   'use_clamp': False},
  [(0, 'Value', 591.9999389648438), (1, 'Value_001', 0.0), (2, 'Value_002', 0.5)], []),
 ('ShaderNodeMath', 'Math.015', 'Frame',
  {'location': [519.780517578125, -363.50799560546875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'ADD',
   'use_clamp': False},
  [(0, 'Value', 0.0), (1, 'Value_001', 0.0), (2, 'Value_002', 0.5)], []),
 ('NodeReroute', 'Reroute.007', None,
  {'location': [1102.6708984375, 497.5511169433594],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketGeometry'},
  [], []),
 ('NodeFrame', 'Frame', None,
  {'location': [3535.941162109375, 208.62351989746094],
   'width': 814.470458984375,
   'height': 618.9176635742188,
   'label': 'Clean up',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'shrink': True,
   'label_size': 20},
  [], []),
 ('ShaderNodeSeparateXYZ', 'Separate XYZ.004', 'Frame.007',
  {'location': [765.20703125, -827.7669677734375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(0, 'Vector', [0.0, 0.0, 0.0])], []),
 ('ShaderNodeMath', 'Math.016', 'Frame.007',
  {'location': [929.3231201171875, -755.22265625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'MULTIPLY',
   'use_clamp': False},
  [(0, 'Value', 0.5), (1, 'Value_001', -1.0), (2, 'Value_002', 0.5)], []),
 ('ShaderNodeVectorMath', 'Vector Math.014', 'Deformation math',
  {'location': [1545.657958984375, -728.9485473632812],
   'width': 140.0,
   'height': 100.0,
   'label': 'Profile + Tangent Offset',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'operation': 'MULTIPLY_ADD'},
  [(0, 'Vector', [0.0, 0.0, 0.0]), (1, 'Vector_001', [1.0, 1.0, 1.0]), (2, 'Vector_002', [0.0, 0.0, 0.0]),
   (3, 'Scale', 1.0)],
  []),
 ('ShaderNodeSeparateXYZ', 'Separate XYZ.005', 'Frame.007',
  {'location': [761.9402465820312, -490.46533203125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [(0, 'Vector', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeSwitch', 'Switch.012', 'Deformation math',
  {'location': [1766.92626953125, -559.37646484375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'input_type': 'VECTOR'},
  [(0, 'Switch', False), (1, 'False', [0.0, 0.0, 0.0]), (2, 'True', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeSwitch', 'Switch.014', 'Deformation math',
  {'location': [1939.18408203125, -733.167236328125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'input_type': 'VECTOR'},
  [(0, 'Switch', False), (1, 'False', [0.0, 0.0, 0.0]), (2, 'True', [0.0, 0.0, 0.0])], []),
 ('GeometryNodeSwitch', 'Switch.013', 'Deformation math',
  {'location': [336.631103515625, -707.4591064453125],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'input_type': 'FLOAT'},
  [(0, 'Switch', True), (1, 'False', 0.0), (2, 'True', 0.0)], []),
 ('ShaderNodeSeparateXYZ', 'Separate XYZ', 'Frame.007',
  {'location': [506.18499755859375, -106.36883544921875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [(0, 'Vector', [0.0, 0.0, 0.0])], []),
 ('FunctionNodeRotateRotation', 'Rotate Rotation', 'Frame.007',
  {'location': [848.9151611328125, -72.51812744140625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'rotation_space': 'GLOBAL'},
  [(0, 'Rotation', [0.0, 0.0, 0.0]), (1, 'Rotate By', [0.0, 0.0, 0.0])], []),
 ('ShaderNodeCombineXYZ', 'Combine XYZ', 'Frame.007',
  {'location': [672.5706787109375, -107.30902099609375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False},
  [(0, 'X', 0.0), (1, 'Y', 0.0), (2, 'Z', 0.0)], []),
 ('NodeReroute', 'Reroute.004', 'Frame.007',
  {'location': [415.0018310546875, -120.47320556640625],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketRotation'},
  [(0, 'Input', [0.0, 0.0, 0.0])], []),
 ('NodeReroute', 'Reroute.005', 'Frame.007',
  {'location': [406.5340270996094, -768.3365478515625],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketRotation'},
  [(0, 'Input', [0.0, 0.0, 0.0])], []),
 ('NodeSeparateBundle', 'Separate Bundle.001', 'Frame.001',
  {'location': [30.210693359375, -39.3004150390625],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'define_signature': False},
  [],
  [('FLOAT', 'Relative vertex X', 'AUTO'), ('FLOAT', 'Relative vertex Y', 'AUTO'),
   ('FLOAT', 'Relative vertex Z', 'AUTO')]),
 ('NodeReroute', 'Reroute.006', 'Deformation math',
  {'location': [323.39208984375, -661.5634765625],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketGeometry'},
  [], []),
 ('FunctionNodeInputVector', 'Vector', 'Object Instancing',
  {'location': [454.7122802734375, -248.04632568359375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'vector': [0.0, 0.0, 0.0],
   'vector_dimensions': 3},
  [], []),
 ('NodeSeparateBundle', 'Separate Bundle.002', 'Deformation math',
  {'location': [57.5504150390625, -702.8615112304688],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': True,
   'color': [0.4208831787109375, 0.36082977056503296, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'define_signature': False},
  [],
  [('FLOAT', 'Relative vertex X', 'AUTO'), ('FLOAT', 'Relative vertex Y', 'AUTO'),
   ('FLOAT', 'Relative vertex Z', 'AUTO')]),
 ('NodeGroupInput', 'Group Input.011', 'Deformation math',
  {'location': [1536.540771484375, -608.5580444335938],
   'width': 117.6982421875,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('NodeGroupInput', 'Group Input.012', 'Deformation math',
  {'location': [68.184814453125, -645.630126953125],
   'width': 117.6982421875,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False},
  [], []),
 ('NodeFrame', 'Frame.001', 'Deformation math',
  {'location': [675.5863037109375, -777.3882446289062],
   'width': 987.0587158203125,
   'height': 368.82354736328125,
   'label': 'Extrapolation',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'shrink': True,
   'label_size': 20},
  [], []),
 ('GeometryNodeInputNamedAttribute', 'Named Attribute.005', 'Frame.001',
  {'location': [31.853759765625, -218.4491729736328],
   'width': 139.98468017578125,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'data_type': 'FLOAT'},
  [(0, 'Name', 'Length')], []),
 ('NodeReroute', 'Reroute.008', 'Deformation math',
  {'location': [49.760498046875, -1054.580078125],
   'width': 9.5,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': False,
   'mute': False,
   'show_texture': False,
   'socket_idname': 'NodeSocketGeometry'},
  [], []),
 ('ShaderNodeMix', 'Mix', 'Frame.007',
  {'location': [429.3335266113281, -568.829833984375],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'data_type': 'VECTOR',
   'factor_mode': 'UNIFORM',
   'blend_type': 'MIX',
   'clamp_factor': True,
   'clamp_result': False},
  [(0, 'Factor_Float', 1.0), (1, 'Factor_Vector', [0.5, 0.5, 0.5]), (2, 'A_Float', 0.0), (3, 'B_Float', 0.0),
   (4, 'A_Vector', [0.0, 0.0, 0.0]), (5, 'B_Vector', [0.0, 0.0, 0.0]), (6, 'A_Color', [0.5, 0.5, 0.5, 1.0]),
   (7, 'B_Color', [0.5, 0.5, 0.5, 1.0]), (8, 'A_Rotation', [0.0, 0.0, 0.0]), (9, 'B_Rotation', [0.0, 0.0, 0.0])],
  []),
 ('ShaderNodeMix', 'Mix.001', 'Frame.007',
  {'location': [421.6144104003906, -789.2498779296875],
   'width': 140.0,
   'height': 100.0,
   'label': '',
   'use_custom_color': False,
   'color': [0.6079999804496765, 0.6079999804496765, 0.6079999804496765],
   'show_options': True,
   'show_preview': False,
   'hide': True,
   'mute': False,
   'show_texture': False,
   'data_type': 'VECTOR',
   'factor_mode': 'UNIFORM',
   'blend_type': 'MIX',
   'clamp_factor': True,
   'clamp_result': False},
  [(0, 'Factor_Float', 1.0), (1, 'Factor_Vector', [0.5, 0.5, 0.5]), (2, 'A_Float', 0.0), (3, 'B_Float', 0.0),
   (4, 'A_Vector', [0.0, 0.0, 0.0]), (5, 'B_Vector', [0.0, 0.0, 0.0]), (6, 'A_Color', [0.5, 0.5, 0.5, 1.0]),
   (7, 'B_Color', [0.5, 0.5, 0.5, 1.0]), (8, 'A_Rotation', [0.0, 0.0, 0.0]), (9, 'B_Rotation', [0.0, 0.0, 0.0])],
  []),
 ('ShaderNodeVectorMath', 'Source Bounds Size', 'Deformation math',
  {'location': [500, 330], 'width': 180, 'label': 'Source bounds: max - min', 'operation': 'SUBTRACT'}, [], []),
 ('ShaderNodeSeparateXYZ', 'Source Bounds Minimum', 'Deformation math',
  {'location': [500, 600], 'width': 160, 'label': 'Source minimum X'}, [], []),
 ('ShaderNodeCombineXYZ', 'Normalize Origin Offset', 'Deformation math',
  {'location': [700, 600], 'width': 160, 'label': 'Longitudinal origin offset'}, [(1, 'Y', 0.0), (2, 'Z', 0.0)],
  []),
 ('GeometryNodeSwitch', 'Normalize Origin Switch', 'Deformation math',
  {'location': [1040, 500], 'width': 190, 'label': 'Normalize length: start at min X', 'input_type': 'VECTOR'},
  [(1, 'False', [0.0, 0.0, 0.0])], []),
 ('ShaderNodeVectorMath', 'Position From Bounds', 'Deformation math',
  {'location': [1350, -140],
   'width': 190,
   'label': 'Position relative to source minimum',
   'operation': 'SUBTRACT'},
  [], [])]

# Output node/socket, input node/socket, original multi-input order.
_LINKS = [('Vector Math.003', 0, 'Vector Math.005', 2, 0),
 ('Store Named Attribute', 0, 'Set Position.001', 0, 0), ('Set Position.004', 0, 'Set Position', 0, 0),
 ('Named Attribute', 0, 'Sample Curve', 4, 0), ('Transform Geometry.003', 0, 'Reroute', 0, 0),
 ('Math.018', 0, 'Vector Math.005', 1, 0), ('Vector Math.002', 0, 'Vector Math.003', 0, 0),
 ('Sample Curve', 3, 'Vector Math.002', 0, 0), ('Self Object.001', 0, 'Object Info.002', 0, 0),
 ('Store Named Attribute.002', 0, 'Separate Components', 0, 0), ('Named Attribute', 0, 'Sample Index', 2, 0),
 ('Set Position.001', 0, 'Instance on Points', 0, 0), ('Spline Length', 0, 'Sample Index', 1, 0),
 ('Group Input', 2, 'Object Info.003', 0, 0), ('Group Input', 2, 'Object Info.004', 0, 0),
 ('Sample Curve', 1, 'Vector Math.007', 2, 0), ('Sample Curve', 2, 'Vector Math.007', 0, 0),
 ('Position.002', 0, 'Vector Math.008', 0, 0), ('Sample Curve', 3, 'Vector Math.005', 0, 0),
 ('Sample Curve', 2, 'Vector Math.002', 1, 0), ('Radius', 0, 'Sample Curve', 1, 0),
 ('Rotate Rotation', 0, 'Transform Geometry.003', 3, 0), ('Switch.014', 0, 'Set Position', 2, 0),
 ('Vector Math.006', 0, 'Set Position', 3, 0), ('Geometry to Instance.001', 0, 'Instance on Points', 2, 0),
 ('Math.017', 0, 'Switch.008', 0, 0), ('Switch.002', 0, 'Vector Math.011', 1, 0),
 ('Switch.008', 0, 'Switch.010', 1, 0), ('Vector Math.011', 0, 'Set Position.004', 2, 0),
 ('Sample Index', 0, 'Math.020', 1, 0), ('Math.025', 0, 'Combine XYZ.004', 0, 0),
 ('Object Info.003', 4, 'Store Named Attribute.002', 0, 0), ('Index.003', 0, 'Store Named Attribute.002', 3, 0),
 ('Spline Length.002', 0, 'Store Named Attribute', 3, 0), ('Reroute', 0, 'Geometry to Instance.001', 0, 0),
 ('Math.014', 0, 'Math.025', 0, 0), ('Switch.010', 0, 'Vector Math.007', 1, 0),
 ('Sample Curve', 0, 'Vector Math.006', 3, 0), ('Reroute.003', 0, 'Reroute.002', 0, 0),
 ('Combine Bundle', 0, 'Reroute.003', 0, 0),
 ('Combine XYZ.005', 0, 'Vector Math.011', 2, 0), ('Named Attribute.004', 0, 'Math.003', 0, 0),
 ('Separate XYZ.006', 0, 'Math.003', 1, 0), ('Group Input', 3, 'Map Range', 0, 0),
 ('Map Range', 0, 'Combine XYZ.005', 0, 0), ('Switch.006', 0, 'Map Range', 4, 0),
 ('Math.003', 0, 'Switch.006', 2, 0), ('Group Input', 7, 'Switch.006', 0, 0),
 ('Instance on Points', 0, 'Realize Instances.004', 0, 0), ('Reroute.007', 0, 'Store Named Attribute', 0, 0),
 ('Vector Math', 0, 'Separate XYZ.002', 0, 0),
 ('Separate XYZ.006', 0, 'Math.025', 1, 0), ('Mix.001', 1, 'Vector Math', 1, 0),
 ('Combine XYZ.004', 0, 'Switch.002', 2, 0), ('Named Attribute.004', 0, 'Math.014', 0, 0),
 ('Group Input', 5, 'Switch.002', 0, 0), ('Realize Instances.004', 0, 'Delete Geometry', 0, 0),
 ('Math.015', 0, 'Delete Geometry', 1, 0), ('Named Attribute.002', 0, 'Math.006', 1, 0),
 ('Reroute.001', 0, 'Math.006', 0, 1), ('Realize Instances.004', 0, 'Switch.007', 1, 0),
 ('Switch.007', 0, 'Set Position.004', 0, 0),
 ('Delete Geometry', 0, 'Switch.007', 2, 0), ('Group Input.005', 8, 'Switch.007', 0, 0),
 ('Math.006', 0, 'Math.015', 0, 0), ('Math.011', 0, 'Math.015', 1, 0), ('Reroute.001', 0, 'Math.011', 0, 0),
 ('Separate Components', 1, 'Reroute.007', 0, 0), ('Reroute.008', 0, 'Sample Index', 0, 0),
 ('Reroute.006', 0, 'Sample Curve', 0, 0), ('Reroute', 0, 'Bounding Box.001', 0, 0),
 ('Vector Math.008', 0, 'Separate XYZ.003', 0, 0),
 ('Separate XYZ.002', 0, 'Math.014', 1, 0), ('Vector Math', 0, 'Separate XYZ.004', 0, 0),
 ('Separate XYZ.004', 0, 'Math.016', 0, 0), ('Switch.013', 0, 'Sample Curve', 3, 0),
 ('Switch.012', 0, 'Vector Math.006', 0, 0), ('Position.002', 0, 'Separate XYZ.005', 0, 0),
 ('Vector Math.005', 0, 'Vector Math.014', 2, 0),
 ('Math', 0, 'Switch.010', 2, 0), ('Math.020', 0, 'Switch.010', 0, 0),
 ('Separate XYZ.005', 0, 'Vector Math.014', 1, 0), ('Math.016', 0, 'Switch.013', 1, 0),
 ('Sample Curve', 2, 'Vector Math.014', 0, 0), ('Vector Math.005', 0, 'Switch.012', 2, 0),
 ('Vector Math.014', 0, 'Switch.012', 1, 0), ('Sample Curve', 1, 'Switch.014', 1, 0),
 ('Vector Math.007', 0, 'Switch.014', 2, 0), ('Reroute.004', 0, 'Separate XYZ', 0, 0),
 ('Group Input', 9, 'Rotate Rotation', 0, 0), ('Combine XYZ', 0, 'Rotate Rotation', 1, 0),
 ('Separate XYZ', 2, 'Combine XYZ', 2, 0), ('Reroute.005', 0, 'Reroute.004', 0, 0),
 ('Object Info.002', 2, 'Reroute.005', 0, 0), ('Reroute.002', 0, 'Separate Bundle.001', 0, 0),
 ('Separate XYZ.003', 0, 'Combine Bundle', 0, 0), ('Separate XYZ.003', 1, 'Combine Bundle', 1, 0),
 ('Separate XYZ.003', 2, 'Combine Bundle', 2, 0), ('Separate Bundle.001', 1, 'Math.018', 0, 0),
 ('Separate Bundle.001', 0, 'Math.017', 0, 0), ('Separate Bundle.001', 0, 'Math.020', 0, 0),
 ('Separate Bundle.001', 0, 'Switch.008', 2, 0), ('Separate Bundle.001', 0, 'Math', 0, 0),
 ('Separate Bundle.001', 0, 'Reroute.001', 0, 0), ('Reroute.007', 0, 'Reroute.006', 0, 0),
 ('Separate Bundle.002', 2, 'Vector Math.003', 3, 0), ('Separate Bundle.002', 0, 'Switch.013', 2, 0),
 ('Group Input.011', 4, 'Switch.014', 0, 0), ('Group Input.011', 4, 'Switch.012', 0, 0),
 ('Group Input.012', 4, 'Switch.013', 0, 0), ('Reroute.003', 0, 'Separate Bundle.002', 0, 0),
 ('Named Attribute.005', 0, 'Math', 1, 0), ('Reroute.007', 0, 'Reroute.008', 0, 0),
 ('Mix', 1, 'Vector Math', 0, 0), ('Set Position', 0, 'Group Output', 0, 0),
 ('Group Input', 0, 'Transform Geometry.003', 0, 0), ('Mix.001', 1, 'Vector Math.008', 1, 0),
 ('Object Info.002', 1, 'Mix.001', 4, 0), ('Object Info.004', 1, 'Mix', 4, 0),
 ('Group Input', 10, 'Mix.001', 0, 0), ('Group Input', 10, 'Mix', 0, 0), ('Vector', 0, 'Set Position.001', 2, 0),
 ('Bounding Box.001', 2, 'Source Bounds Size', 0, 0), ('Bounding Box.001', 1, 'Source Bounds Size', 1, 0),
 ('Source Bounds Size', 0, 'Separate XYZ.006', 0, 0), ('Bounding Box.001', 1, 'Source Bounds Minimum', 0, 0),
 ('Source Bounds Minimum', 0, 'Normalize Origin Offset', 0, 0),
 ('Group Input', 5, 'Normalize Origin Switch', 0, 0),
 ('Normalize Origin Offset', 0, 'Normalize Origin Switch', 2, 0),
 ('Position.003', 0, 'Position From Bounds', 0, 0), ('Normalize Origin Switch', 0, 'Position From Bounds', 1, 0),
 ('Position From Bounds', 0, 'Vector Math.011', 0, 0)]


# Authored hidden sockets keep the saved graph layout compact.
_SOCKET_UI = [('Group Input', 'OUTPUT', 1, {'hide': True}), ('Group Input', 'OUTPUT', 4, {'hide': True}),
 ('Group Input', 'OUTPUT', 6, {'hide': True}), ('Group Input', 'OUTPUT', 8, {'hide': True}),
 ('Group Input', 'OUTPUT', 11, {'hide': True}), ('Sample Curve', 'INPUT', 1, {'hide_value': True}),
 ('Set Position', 'INPUT', 1, {'hide': True, 'hide_value': True}),
 ('Set Position', 'INPUT', 2, {'hide_value': True}),
 ('Instance on Points', 'INPUT', 1, {'hide': True, 'hide_value': True}),
 ('Instance on Points', 'INPUT', 3, {'hide': True}), ('Instance on Points', 'INPUT', 4, {'hide_value': True}),
 ('Instance on Points', 'INPUT', 5, {'hide': True}), ('Instance on Points', 'INPUT', 6, {'hide': True}),
 ('Store Named Attribute', 'INPUT', 1, {'hide_value': True}),
 ('Set Position.001', 'INPUT', 1, {'hide': True, 'hide_value': True}),
 ('Set Position.001', 'INPUT', 2, {'hide_value': True}), ('Set Position.001', 'INPUT', 3, {'hide': True}),
 ('Group Input.005', 'OUTPUT', 0, {'hide': True}), ('Group Input.005', 'OUTPUT', 1, {'hide': True}),
 ('Group Input.005', 'OUTPUT', 2, {'hide': True}), ('Group Input.005', 'OUTPUT', 3, {'hide': True}),
 ('Group Input.005', 'OUTPUT', 4, {'hide': True}), ('Group Input.005', 'OUTPUT', 5, {'hide': True}),
 ('Group Input.005', 'OUTPUT', 6, {'hide': True}), ('Group Input.005', 'OUTPUT', 7, {'hide': True}),
 ('Group Input.005', 'OUTPUT', 9, {'hide': True}), ('Group Input.005', 'OUTPUT', 10, {'hide': True}),
 ('Group Input.005', 'OUTPUT', 11, {'hide': True}), ('Spline Length', 'OUTPUT', 1, {'hide': True}),
 ('Sample Index', 'INPUT', 1, {'hide_value': True}), ('Object Info.003', 'INPUT', 1, {'hide': True}),
 ('Object Info.003', 'OUTPUT', 0, {'hide': True}), ('Object Info.003', 'OUTPUT', 1, {'hide': True}),
 ('Object Info.003', 'OUTPUT', 2, {'hide': True}), ('Object Info.003', 'OUTPUT', 3, {'hide': True}),
 ('Transform Geometry.003', 'INPUT', 1, {'hide': True}), ('Transform Geometry.003', 'INPUT', 2, {'hide': True}),
 ('Transform Geometry.003', 'INPUT', 4, {'hide': True}), ('Transform Geometry.003', 'INPUT', 5, {'hide': True}),
 ('Set Position.004', 'INPUT', 1, {'hide_value': True}), ('Set Position.004', 'INPUT', 2, {'hide_value': True}),
 ('Switch.002', 'INPUT', 1, {'hide': True}), ('Store Named Attribute.002', 'INPUT', 1, {'hide_value': True}),
 ('Spline Length.002', 'OUTPUT', 1, {'hide': True}), ('Realize Instances.004', 'INPUT', 1, {'hide_value': True}),
 ('Map Range', 'INPUT', 1, {'hide': True}), ('Map Range', 'INPUT', 2, {'hide': True}),
 ('Map Range', 'INPUT', 3, {'hide': True}), ('Map Range', 'INPUT', 5, {'hide': True}),
 ('Map Range', 'INPUT', 6, {'hide': True, 'hide_value': True}), ('Map Range', 'INPUT', 7, {'hide': True}),
 ('Map Range', 'INPUT', 8, {'hide': True}), ('Map Range', 'INPUT', 9, {'hide': True}),
 ('Map Range', 'INPUT', 10, {'hide': True}), ('Map Range', 'INPUT', 11, {'hide': True}),
 ('Map Range', 'OUTPUT', 1, {'hide': True}), ('Delete Geometry', 'INPUT', 1, {'hide_value': True}),
 ('Separate Bundle.001', 'OUTPUT', 3, {'hide': True}), ('Separate Bundle.002', 'OUTPUT', 3, {'hide': True}),
 ('Group Input.011', 'OUTPUT', 0, {'hide': True}), ('Group Input.011', 'OUTPUT', 1, {'hide': True}),
 ('Group Input.011', 'OUTPUT', 2, {'hide': True}), ('Group Input.011', 'OUTPUT', 3, {'hide': True}),
 ('Group Input.011', 'OUTPUT', 5, {'hide': True}), ('Group Input.011', 'OUTPUT', 6, {'hide': True}),
 ('Group Input.011', 'OUTPUT', 7, {'hide': True}), ('Group Input.011', 'OUTPUT', 8, {'hide': True}),
 ('Group Input.011', 'OUTPUT', 9, {'hide': True}), ('Group Input.011', 'OUTPUT', 10, {'hide': True}),
 ('Group Input.011', 'OUTPUT', 11, {'hide': True}), ('Group Input.012', 'OUTPUT', 0, {'hide': True}),
 ('Group Input.012', 'OUTPUT', 1, {'hide': True}), ('Group Input.012', 'OUTPUT', 2, {'hide': True}),
 ('Group Input.012', 'OUTPUT', 3, {'hide': True}), ('Group Input.012', 'OUTPUT', 5, {'hide': True}),
 ('Group Input.012', 'OUTPUT', 6, {'hide': True}), ('Group Input.012', 'OUTPUT', 7, {'hide': True}),
 ('Group Input.012', 'OUTPUT', 8, {'hide': True}), ('Group Input.012', 'OUTPUT', 9, {'hide': True}),
 ('Group Input.012', 'OUTPUT', 10, {'hide': True}), ('Group Input.012', 'OUTPUT', 11, {'hide': True})]


class _ProfileNodes:
    """Small field-graph builder, with readable labels and deterministic layout."""

    def __init__(self, group, label):
        self.group = group
        self.frame = group.nodes.new("NodeFrame")
        self.frame.label = self.frame.name = label
        self.frame.location = (5100, 0)
        self.count = 0

    def node(self, kind, label, **properties):
        node = self.group.nodes.new(kind)
        node.name = node.label = label
        for name, value in properties.items():
            setattr(node, name, value)
        node.parent = self.frame
        node.location = ((self.count // 8) * 210, -(self.count % 8) * 190)
        self.count += 1
        return node

    def put(self, socket, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.group.links.new(value, socket)
        else:
            socket.default_value = value

    def math(self, operation, *values, label=None):
        node = self.node("ShaderNodeMath", label or operation, operation=operation)
        for socket, value in zip(node.inputs, values):
            self.put(socket, value)
        return node.outputs[0]

    def vector(self, operation, *values, label=None):
        node = self.node("ShaderNodeVectorMath", label or operation, operation=operation)
        inputs = [node.inputs[0], node.inputs[3]] if operation == "SCALE" else node.inputs
        for socket, value in zip(inputs, values):
            self.put(socket, value)
        return node.outputs[1 if operation in {"DOT_PRODUCT", "DISTANCE", "LENGTH"} else 0]

    def switch(self, kind, condition, false, true, label):
        node = self.node("GeometryNodeSwitch", label, input_type=kind)
        for socket, value in zip(node.inputs, (condition, false, true)):
            self.put(socket, value)
        return node.outputs[0]

    def lerp(self, start, end, factor, label):
        delta = self.vector("SUBTRACT", end, start, label=label + " delta")
        return self.vector("ADD", start, self.vector("SCALE", delta, factor), label=label)

    def transform(self, vector, matrix, *, point=False, label):
        node = self.node("FunctionNodeTransformPoint" if point else "FunctionNodeTransformDirection", label)
        self.put(node.inputs[0], vector)
        self.put(node.inputs[1], matrix)
        return node.outputs[0]


def _profile_records(curves_object):
    """Expand retained segment settings to spline-indexed, validated values."""
    curve = curves_object.data
    raw = curve.get("ue_spline_segments")
    if raw is None:
        props = json.loads(curve.get("ue_spline_properties", "{}"))
        if not props:
            return None
        segments = [{"Properties": props, "SplineIndices": list(range(len(curve.splines)))}]
    else:
        segments = json.loads(raw)
        if not isinstance(segments, list) or not segments:
            raise ValueError(_text.MESSAGE_SPLINE_EXPECTED_SEGMENTS)
    records = []
    for spline in curve.splines:
        valid = spline.type == "BEZIER" and len(spline.bezier_points) == 2 and not spline.use_cyclic_u
        records.append({"start": (1., 1., 0.), "end": (1., 1., 0.), "smooth": False,
                        "matrix": Matrix.Identity(4), "up": (0., 0., 1.),
                        "roll": (0., 0., 0.), "valid": valid})
    assigned = set()
    for index, segment in enumerate(segments):
        props = segment.get("Properties") or {}
        params = props.get("SplineParams") or {}
        endpoints = []
        for key in ("StartScale", "EndScale"):
            scale = params.get(key) or {}
            endpoints.append(tuple(float(scale.get(axis, 1.)) for axis in ("X", "Y")) + (0.,))
        axis = _forward_axis(props.get("ForwardAxis"))
        roll = (float(params.get("StartRoll", 0.)), float(params.get("EndRoll", 0.)),
                {"Y": math.pi/2, "Z": -math.pi/2}.get(axis, 0.))
        up = props.get("SplineUpDir") or {"Z": 1.}
        up = (float(up.get("X", 0.)), -float(up.get("Y", 0.)), float(up.get("Z", 0.)))
        matrix = Matrix(segment.get("ComponentToCurve", Matrix.Identity(4)))
        if len(matrix) != 4 or any(len(row) != 4 for row in matrix):
            raise ValueError(_text.MESSAGE_SPLINE_EXPECTED_TRANSFORM)
        if not all(math.isfinite(v) for value in (*endpoints, up, roll, *matrix) for v in value):
            raise ValueError(_text.MESSAGE_SPLINE_NONFINITE_PROFILE)
        matrix.inverted()  # Singular component frames cannot define a cross-section.
        indices = segment.get("SplineIndices", [index])
        for spline_index in indices:
            if not isinstance(spline_index, int) or isinstance(spline_index, bool) or spline_index < 0:
                raise ValueError(_text.MESSAGE_SPLINE_INVALID_INDEX)
            if spline_index >= len(records):
                # Old single-span metadata sometimes duplicated the representative span.
                if "SplineIndices" in segment:
                    raise ValueError(_text.MESSAGE_SPLINE_INDEX_OUTSIDE)
                continue
            if spline_index in assigned:
                raise ValueError(_text.MESSAGE_SPLINE_DUPLICATE_INDEX)
            assigned.add(spline_index)
            records[spline_index].update(start=endpoints[0], end=endpoints[1], matrix=matrix,
                up=up, roll=roll, smooth=bool(props.get("bSmoothInterpRollScale", False)))
    if assigned != set(range(len(records))):
        raise ValueError(_text.MESSAGE_SPLINE_INCOMPLETE_SEGMENTS)
    return records


def prepare_profile_data(curves_object):
    """Expose legacy Curve metadata as evaluated spline-domain attributes.

    Legacy Bezier datablocks have no generic attributes API. A pass-through
    modifier stores constants selected by spline index without adding objects,
    changing control points, or writing endpoint values into radius/tilt.
    """
    if not available():
        return False
    modifier = next((mod for mod in curves_object.modifiers if mod.type == "NODES"
                     and mod.node_group and mod.node_group.get(_PROFILE_DATA)), None)
    try:
        records = _profile_records(curves_object)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError) as exc:
        curves_object["ue_spline_profile_warning"] = _text.MESSAGE_SPLINE_PROFILE_UNAVAILABLE.format(error=exc)
        if modifier:
            modifier.show_viewport = modifier.show_render = False
        return False
    if records is None:
        if modifier:
            modifier.show_viewport = modifier.show_render = False
        return False
    payload = [{**record, "matrix": [list(row) for row in record["matrix"]]} for record in records]
    signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if modifier and modifier.node_group.get(_PROFILE_DATA) == signature:
        modifier.show_viewport = modifier.show_render = True
        if "ue_spline_profile_warning" in curves_object:
            del curves_object["ue_spline_profile_warning"]
        return True
    group = bpy.data.node_groups.new("Spline segment profile data", "GeometryNodeTree")
    try:
        group.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        group.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        builder = _ProfileNodes(group, "Saved per-segment profiles")
        input_node = builder.node("NodeGroupInput", "Curve input")
        output_node = builder.node("NodeGroupOutput", "Curve with profile attributes")
        index = builder.node("GeometryNodeInputIndex", "Spline index").outputs[0]
        geometry = input_node.outputs[0]
        settings = [("start", "VECTOR", "FLOAT_VECTOR"), ("end", "VECTOR", "FLOAT_VECTOR"),
                    ("roll", "VECTOR", "FLOAT_VECTOR"),
                    ("smooth", "BOOLEAN", "BOOLEAN"), ("matrix", "MATRIX", "FLOAT4X4"),
                    ("up", "VECTOR", "FLOAT_VECTOR"),
                    ("valid", "BOOLEAN", "BOOLEAN")]
        matrices = {}
        for key, switch_type, attribute_type in settings:
            select = builder.node("GeometryNodeIndexSwitch", "Segment " + key, data_type=switch_type)
            select.index_switch_items.clear()
            for record in records:
                select.index_switch_items.new()
            builder.put(select.inputs["Index"], index)
            for socket, record in zip(list(select.inputs)[1:], records):
                value = record[key]
                if key == "matrix":
                    matrix_key = tuple(v for row in value for v in row)
                    if matrix_key not in matrices:
                        constant = builder.node("FunctionNodeCombineMatrix", "Saved component matrix")
                        for column in range(4):
                            for row in range(4):
                                constant.inputs[column * 4 + row].default_value = value[row][column]
                        matrices[matrix_key] = constant.outputs[0]
                    value = matrices[matrix_key]
                builder.put(socket, value)
            store = builder.node("GeometryNodeStoreNamedAttribute", "Store profile " + key,
                                 data_type=attribute_type, domain="CURVE")
            store.inputs["Name"].default_value = "ue_profile_" + key
            builder.put(store.inputs["Geometry"], geometry)
            builder.put(store.inputs["Value"], select.outputs[0])
            geometry = store.outputs["Geometry"]
        builder.put(output_node.inputs[0], geometry)
        group[_PROFILE_DATA] = signature
        if modifier is None:
            modifier = curves_object.modifiers.new("Spline segment data", "NODES")
        old_group = modifier.node_group
        modifier.node_group = group
        modifier.show_viewport = modifier.show_render = True
        modifier.show_in_editmode = True
        if old_group and old_group.users == 0 and old_group.get(_PROFILE_DATA):
            bpy.data.node_groups.remove(old_group)
    except Exception:
        if group.users == 0:
            bpy.data.node_groups.remove(group)
        raise
    if "ue_spline_profile_warning" in curves_object:
        del curves_object["ue_spline_profile_warning"]
    curves_object.update_tag()
    return True


def _add_profile_deformation(group):
    """Scale in the component frame, then transform the entire cross-section.

    Evaluate the editable cubic at the longitudinal parameter, rather than
    treating an arc-length fraction as a Bezier parameter. Inverse component
    transforms recover the original tangent before constructing the frame;
    forwarding the frame afterwards retains nonuniform scale and shear.
    """
    for name in ("Width scale", "Height scale"):
        socket = group.interface.new_socket(name=name, in_out="INPUT", socket_type="NodeSocketFloat")
        socket.default_value = 1.
        socket.min_value, socket.max_value = -10000., 10000.
        socket.description = _text.MESSAGE_SPLINE_SCALE_SOCKET
    b = _ProfileNodes(group, "Component-space cross-section deformation")
    inputs = b.node("NodeGroupInput", "Profile controls")
    curve_info = group.nodes["Object Info.004"]  # ORIGINAL: editable curve-local control points.
    curves = curve_info.outputs["Geometry"]
    spline_index = group.nodes["Named Attribute"].outputs[0]

    def attribute(key, kind):
        node = b.node("GeometryNodeInputNamedAttribute", "Read profile " + key, data_type=kind)
        node.inputs["Name"].default_value = "ue_profile_" + key
        sample = b.node("GeometryNodeSampleIndex", "Sample segment " + key, data_type=kind, domain="CURVE")
        b.put(sample.inputs["Geometry"], curves)
        b.put(sample.inputs["Value"], node.outputs["Attribute"])
        b.put(sample.inputs["Index"], spline_index)
        return sample.outputs[0]

    start = attribute("start", "FLOAT_VECTOR")
    end = attribute("end", "FLOAT_VECTOR")
    smooth = attribute("smooth", "BOOLEAN")
    rolls = attribute("roll", "FLOAT_VECTOR")
    component = attribute("matrix", "FLOAT4X4")
    up = attribute("up", "FLOAT_VECTOR")
    valid = attribute("valid", "BOOLEAN")
    # Resolve control-point indices from live topology, so editing an earlier
    # span cannot silently move every later span's endpoint lookup.
    topology_index = b.node("GeometryNodeInputIndex", "Live curve topology index").outputs[0]
    topology = b.node("GeometryNodePointsOfCurve", "Live span control points")
    b.put(topology.inputs["Curve Index"], topology_index)
    b.put(topology.inputs["Weights"], topology_index)
    topology_values = []
    for output, label in (("Point Index", "First span control point"), ("Total", "Span control-point count")):
        sample = b.node("GeometryNodeSampleIndex", label, data_type="INT", domain="CURVE")
        b.put(sample.inputs["Geometry"], curves)
        b.put(sample.inputs["Value"], topology.outputs[output])
        b.put(sample.inputs["Index"], spline_index)
        topology_values.append(sample.outputs[0])
    point_index, point_count = topology_values
    valid = b.math("MULTIPLY", valid, b.math("COMPARE", point_count, 2., .1), label="Two-point span profile")
    length = group.nodes["Sample Index"].outputs[0]
    distance = group.nodes["Switch.013"].outputs[0]
    parameter = b.math("DIVIDE", distance, length, label="Longitudinal segment parameter")
    t = b.math("MINIMUM", b.math("MAXIMUM", parameter, 0.), 1., label="Clamp segment parameter")
    eased = b.math("MULTIPLY", b.math("MULTIPLY", t, t),
                   b.math("SUBTRACT", 3., b.math("MULTIPLY", 2., t)), label="Smooth scale interpolation")
    blend = b.switch("FLOAT", smooth, t, eased, "Select scale interpolation")
    scales = b.lerp(start, end, blend, "Interpolate endpoint scales")
    scale_xyz = b.node("ShaderNodeSeparateXYZ", "Width and height factors")
    b.put(scale_xyz.inputs[0], scales)

    def sample_point(field, index, label):
        node = b.node("GeometryNodeSampleIndex", label, data_type="FLOAT_VECTOR", domain="POINT")
        b.put(node.inputs["Geometry"], curves)
        b.put(node.inputs["Value"], field)
        b.put(node.inputs["Index"], index)
        return node.outputs[0]

    positions = b.node("GeometryNodeInputPosition", "Editable control positions").outputs[0]
    handles = b.node("GeometryNodeInputCurveHandlePositions", "Editable Bezier handles")
    next_point = b.math("ADD", point_index, 1.)
    p0 = sample_point(positions, point_index, "Span start")
    p1 = sample_point(handles.outputs["Right"], point_index, "Start handle")
    p2 = sample_point(handles.outputs["Left"], next_point, "End handle")
    p3 = sample_point(positions, next_point, "Span end")
    a = b.lerp(p0, p1, t, "Bezier first edge")
    c = b.lerp(p1, p2, t, "Bezier middle edge")
    d = b.lerp(p2, p3, t, "Bezier last edge")
    e = b.lerp(a, c, t, "Bezier first quadratic")
    f = b.lerp(c, d, t, "Bezier second quadratic")
    center = b.lerp(e, f, t, "Bezier position")
    tangent = b.vector("SUBTRACT", f, e, label="Curve-local tangent")
    endpoint_direction = b.switch("VECTOR", b.math("GREATER_THAN", t, .5),
        b.vector("SUBTRACT", p2, p0), b.vector("SUBTRACT", p3, p1), "Zero-handle tangent")
    tangent = b.switch("VECTOR", b.math("LESS_THAN", b.vector("LENGTH", tangent), 1e-8),
                       tangent, endpoint_direction, "Stable curve-local tangent")
    inverse = b.node("FunctionNodeInvertMatrix", "Curve to component")
    b.put(inverse.inputs[0], component)
    tangent_component = b.vector("NORMALIZE", b.transform(tangent, inverse.outputs[0], label="Component tangent"))
    sideways = b.vector("CROSS_PRODUCT", up, tangent_component, label="Component sideways")
    # Use a stable alternate up axis for vertical tangents or a zero saved up vector.
    tangent_xyz = b.node("ShaderNodeSeparateXYZ", "Component tangent coordinates")
    b.put(tangent_xyz.inputs[0], tangent_component)
    vertical = b.math("GREATER_THAN", b.math("ABSOLUTE", tangent_xyz.outputs[2]), .9)
    alternate_up = b.switch("VECTOR", vertical, (0., 0., 1.), (1., 0., 0.), "Alternate up axis")
    alternate_side = b.vector("CROSS_PRODUCT", alternate_up, tangent_component)
    degenerate = b.math("LESS_THAN", b.vector("LENGTH", sideways), 1e-6)
    sideways = b.vector("NORMALIZE", b.switch("VECTOR", degenerate, sideways, alternate_side, "Stable sideways"))
    upwards = b.vector("NORMALIZE", b.vector("CROSS_PRODUCT", tangent_component, sideways), label="Component upwards")
    roll_xyz = b.node("ShaderNodeSeparateXYZ", "Saved roll endpoints and axis offset")
    b.put(roll_xyz.inputs[0], rolls)
    roll_angle = b.math("ADD", roll_xyz.outputs[0],
        b.math("MULTIPLY", b.math("SUBTRACT", roll_xyz.outputs[1], roll_xyz.outputs[0]), blend))
    roll_angle = b.math("ADD", roll_angle, roll_xyz.outputs[2])
    rotated = []
    for vector, label in ((sideways, "Rolled component sideways"), (upwards, "Rolled component upwards")):
        rotate = b.node("ShaderNodeVectorRotate", label, rotation_type="AXIS_ANGLE")
        b.put(rotate.inputs["Vector"], vector)
        b.put(rotate.inputs["Axis"], tangent_component)
        b.put(rotate.inputs["Angle"], roll_angle)
        rotated.append(rotate.outputs[0])
    sideways, upwards = rotated
    coords = group.nodes["Separate Bundle.002"]
    width = b.math("MULTIPLY", coords.outputs[1], scale_xyz.outputs[0])
    width = b.math("MULTIPLY", width, inputs.outputs["Width scale"], label="Scaled profile width")
    height = b.math("MULTIPLY", coords.outputs[2], scale_xyz.outputs[1])
    height = b.math("MULTIPLY", height, inputs.outputs["Height scale"], label="Scaled profile height")
    cross_section = b.vector("ADD", b.vector("SCALE", sideways, width), b.vector("SCALE", upwards, height),
                             label="Component cross-section")
    offset = b.transform(cross_section, component, label="Component cross-section to curve")
    relative = group.nodes["Object Info.003"].outputs["Transform"]
    center = b.transform(center, relative, point=True, label="Curve position to source")
    offset = b.transform(offset, relative, label="Curve cross-section to source")
    # Preserve the original graph's linear extension outside the span endpoints.
    outside = b.math("SUBTRACT", distance, b.math("MULTIPLY", t, length))
    tangent_source = b.vector("NORMALIZE", b.transform(tangent, relative, label="Curve tangent to source"))
    center = b.vector("ADD", center, b.vector("SCALE", tangent_source, outside), label="Position with extension")
    enabled = b.math("MULTIPLY", valid, inputs.outputs["Deform"], label="Use saved segment profile")
    old_position = group.nodes["Switch.014"].outputs[0]
    old_offset = group.nodes["Vector Math.006"].outputs[0]
    position = b.switch("VECTOR", enabled, old_position, center, "Select deformed position")
    offset = b.switch("VECTOR", enabled, old_offset, offset, "Select deformed cross-section")
    b.put(group.nodes["Set Position"].inputs["Position"], position)
    b.put(group.nodes["Set Position"].inputs["Offset"], offset)
    # The same controls also work for hand-made curves with no Unreal metadata.
    for target, socket_index, control, label in (
        ("Math.018", 0, "Width scale", "Fallback width multiplier"),
        ("Vector Math.003", 3, "Height scale", "Fallback height multiplier"),
    ):
        socket = group.nodes[target].inputs[socket_index]
        original = socket.links[0].from_socket
        scaled = b.math("MULTIPLY", original, inputs.outputs[control], label=label)
        b.put(socket, scaled)


def available():
    return bpy.app.version >= MIN_BLENDER


def _properties(target, values, *, optional=False):
    for name, value in values.items():
        prop = target.bl_rna.properties.get(name)
        if prop is None:
            # 5.2 exposes vector dimensionality; the earlier vector input is
            # already three-dimensional. Other missing semantic settings fail.
            if optional or (name == "vector_dimensions" and value == 3):
                continue
            raise RuntimeError(_text.MESSAGE_SPLINE_MISSING_PROPERTY.format(identifier=target.bl_rna.identifier, name=name))
        if not prop.is_readonly:
            setattr(target, name, value)


def _add_average_scale(group):
    socket = group.interface.new_socket(name="Scale", in_out="INPUT", socket_type="NodeSocketVector")
    socket.default_value = (1., 1., 1.)
    socket.description = _text.MESSAGE_SPLINE_SOURCE_SCALE_SOCKET
    b = _ProfileNodes(group, "Editable source scale")
    inputs = b.node("NodeGroupInput", "Source scale controls")
    transform = b.node("GeometryNodeTransform", "Scale source before deformation")
    b.put(transform.inputs["Geometry"], group.nodes["Transform Geometry.003"].outputs[0])
    b.put(transform.inputs["Scale"], inputs.outputs["Scale"])
    b.put(group.nodes["Reroute"].inputs[0], transform.outputs[0])


def _add_editable_tilt_deformation(group):
    """Read native endpoint tilts at the cubic parameter, before object transforms.

    Keeping the curve's normal calculation in curve space avoids rebuilding
    its Z-Up frame in the source object's rotated/nonuniformly scaled space.
    Multi-point user curves retain Blender's ordinary sampling behavior.
    """
    smooth_socket = group.interface.new_socket(name="Smooth tilt", in_out="INPUT", socket_type="NodeSocketBool")
    smooth_socket.default_value = False
    smooth_socket.description = _text.MESSAGE_SPLINE_SMOOTH_SOCKET
    b = _ProfileNodes(group, "Editable curve tilt and cubic sampling")
    controls = b.node("NodeGroupInput", "Tilt interpolation controls")
    geometry = group.nodes["Object Info.004"].outputs["Geometry"]
    b.put(group.nodes["Store Named Attribute.002"].inputs["Geometry"], geometry)
    sampler = group.nodes["Sample Curve"]
    consumers = [(link.from_socket.name, link.to_socket) for link in list(group.links)
                 if link.from_node == sampler and link.from_socket.name in {"Position", "Tangent", "Normal"}]
    curve_index = group.nodes["Named Attribute"].outputs[0]
    index = b.node("GeometryNodeInputIndex", "Curve topology index").outputs[0]
    topology = b.node("GeometryNodePointsOfCurve", "Span endpoint indices")
    b.put(topology.inputs["Curve Index"], index)
    b.put(topology.inputs["Weights"], index)

    def sample(value, index_value, kind, domain, label):
        node = b.node("GeometryNodeSampleIndex", label, data_type=kind, domain=domain)
        b.put(node.inputs["Geometry"], geometry)
        b.put(node.inputs["Value"], value)
        b.put(node.inputs["Index"], index_value)
        return node.outputs[0]

    first = sample(topology.outputs["Point Index"], curve_index, "INT", "CURVE", "First endpoint index")
    count = sample(topology.outputs["Total"], curve_index, "INT", "CURVE", "Endpoint count")
    enabled = b.math("COMPARE", count, 2., .1, label="Two-point editable span")
    second = b.math("ADD", first, 1.)
    position_field = b.node("GeometryNodeInputPosition", "Editable positions").outputs[0]
    handles = b.node("GeometryNodeInputCurveHandlePositions", "Editable handles")
    tilt_field = b.node("GeometryNodeInputCurveTilt", "Editable control-point tilt").outputs[0]
    p0 = sample(position_field, first, "FLOAT_VECTOR", "POINT", "Start position")
    p1 = sample(handles.outputs["Right"], first, "FLOAT_VECTOR", "POINT", "Start handle")
    p2 = sample(handles.outputs["Left"], second, "FLOAT_VECTOR", "POINT", "End handle")
    p3 = sample(position_field, second, "FLOAT_VECTOR", "POINT", "End position")
    roll0 = sample(tilt_field, first, "FLOAT", "POINT", "Start tilt")
    roll1 = sample(tilt_field, second, "FLOAT", "POINT", "End tilt")
    parameter = b.math("DIVIDE", group.nodes["Switch.013"].outputs[0],
                       group.nodes["Sample Index"].outputs[0], label="Native cubic parameter")
    t = b.math("MINIMUM", b.math("MAXIMUM", parameter, 0.), 1.)
    a = b.lerp(p0, p1, t, "First Bezier edge")
    c = b.lerp(p1, p2, t, "Middle Bezier edge")
    d = b.lerp(p2, p3, t, "Last Bezier edge")
    e = b.lerp(a, c, t, "First quadratic")
    f = b.lerp(c, d, t, "Second quadratic")
    position = b.lerp(e, f, t, "Cubic position")
    derivative = b.vector("SUBTRACT", f, e)
    endpoint = b.switch("VECTOR", b.math("GREATER_THAN", t, .5),
                        b.vector("SUBTRACT", p2, p0), b.vector("SUBTRACT", p3, p1), "Zero-handle direction")
    derivative = b.switch("VECTOR", b.math("LESS_THAN", b.vector("LENGTH", derivative), 1e-8),
                          derivative, endpoint, "Stable derivative")
    tangent = b.vector("NORMALIZE", derivative, label="Cubic tangent")
    normal = b.vector("CROSS_PRODUCT", tangent, (0., 0., 1.), label="Z-Up baseline")
    normal = b.switch("VECTOR", b.math("LESS_THAN", b.vector("LENGTH", normal), 1e-6),
                      b.vector("NORMALIZE", normal), (1., 0., 0.), "Vertical baseline")
    eased = b.math("MULTIPLY", b.math("MULTIPLY", t, t), b.math("SUBTRACT", 3., b.math("MULTIPLY", 2., t)))
    blend = b.switch("FLOAT", controls.outputs["Smooth tilt"], t, eased, "Tilt interpolation")
    angle = b.math("ADD", roll0, b.math("MULTIPLY", b.math("SUBTRACT", roll1, roll0), blend))
    rotate = b.node("ShaderNodeVectorRotate", "Apply editable tilt", rotation_type="AXIS_ANGLE")
    b.put(rotate.inputs["Vector"], normal)
    b.put(rotate.inputs["Axis"], tangent)
    b.put(rotate.inputs["Angle"], angle)
    outputs = {"Position": position, "Tangent": tangent, "Normal": rotate.outputs[0]}
    for name in outputs:
        outputs[name] = b.switch("VECTOR", enabled, sampler.outputs[name], outputs[name], "Select " + name)
    for name, target in consumers:
        b.put(target, outputs[name])
    relative = group.nodes["Object Info.003"].outputs["Transform"]
    final = group.nodes["Set Position"]
    for name, point in (("Position", True), ("Offset", False)):
        value = final.inputs[name].links[0].from_socket
        b.put(final.inputs[name], b.transform(value, relative, point=point, label="Curve " + name + " to source"))


def build_node_group(*, reuse=True, use_segment_profiles=False):
    """Build a self-contained editable graph, preserving unrelated node groups."""
    if not available():
        raise RuntimeError(_text.MESSAGE_SPLINE_REQUIRES_BLENDER_5)
    revision = _PROFILE_REVISION + ("-segments" if use_segment_profiles else "")
    if reuse:
        for group in bpy.data.node_groups:
            if (group.get(_GROUP_SCHEMA) == SCHEMA and group.get(_GROUP_SOURCE) == REFERENCE_SIGNATURE
                    and group.get(_PROFILE_GRAPH) == revision):
                return group
    group = bpy.data.node_groups.new(GROUP_NAME, "GeometryNodeTree")
    try:
        _properties(group, {"description": _text.MESSAGE_SPLINE_GROUP_DESCRIPTION,
                            "color_tag": "GEOMETRY", "is_modifier": True}, optional=True)
        for name, direction, socket_type, props in _INTERFACE:
            socket = group.interface.new_socket(name=name, in_out=direction, socket_type=socket_type)
            _properties(socket, props, optional=True)
        for node_type, name, parent, props, defaults, bundles in _NODES:
            node = group.nodes.new(node_type)
            node.name = name
            _properties(node, {key: value for key, value in props.items() if key != "location"})
            if bundles:
                node.bundle_items.clear()
                for socket_type, item_name, structure in bundles:
                    item = node.bundle_items.new(socket_type, item_name)
                    _properties(item, {"structure_type": structure}, optional=True)
        for node_type, name, parent, props, defaults, bundles in _NODES:
            node = group.nodes[name]
            if parent:
                node.parent = group.nodes[parent]
            node.location = props["location"]
        # Creating each multi-input's links in its saved order preserves
        # deterministic joined geometry order.
        for from_name, output, to_name, input_, sort_id in sorted(_LINKS, key=lambda link: (link[2], link[3], link[4])):
            group.links.new(group.nodes[from_name].outputs[output], group.nodes[to_name].inputs[input_])
        for node_type, name, parent, props, defaults, bundles in _NODES:
            node = group.nodes[name]
            for index, identifier, value in defaults:
                socket = next((s for s in node.inputs if s.identifier == identifier), None)
                # Bundle item identifiers are allocated by Blender. Their
                # authored order, rather than the old numeric IDs, is stable.
                socket = socket if socket is not None else node.inputs[index]
                if hasattr(socket, "default_value"):
                    socket.default_value = value
        for name, direction, index, props in _SOCKET_UI:
            sockets = group.nodes[name].inputs if direction == "INPUT" else group.nodes[name].outputs
            _properties(sockets[index], props, optional=True)
        if use_segment_profiles:
            _add_profile_deformation(group)
        else:
            _add_editable_tilt_deformation(group)
        _add_average_scale(group)
        group[_GROUP_SCHEMA] = SCHEMA
        group[_GROUP_SOURCE] = REFERENCE_SIGNATURE
        group[_PROFILE_GRAPH] = revision
        return group
    except Exception:
        bpy.data.node_groups.remove(group)
        raise


def set_input(modifier, name, value):
    """Set a modifier input by interface name on both Blender input APIs."""
    socket = next(item for item in modifier.node_group.interface.items_tree
                  if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name == name)
    if hasattr(modifier, "properties"):
        getattr(modifier.properties.inputs, socket.identifier).value = value
    else:
        modifier[socket.identifier] = value
        if socket.socket_type in {"NodeSocketFloat", "NodeSocketBool", "NodeSocketRotation", "NodeSocketVector"}:
            modifier[socket.identifier + "_use_attribute"] = False
    modifier.id_data.update_tag()


def place_source_at_curve_origin(mesh_object, curves_object, *, location=None):
    """Copy only the curve origin's world position, retaining the mesh's own pose.

    Source meshes belong beside the curve hierarchy under the map origin. They
    must not inherit the path/actor rotation or scale used by the deformer.
    Raw RNA parenting retains the object's own rotation and scale channels.
    """
    if mesh_object.type != "MESH" or curves_object.type != "CURVE":
        raise TypeError("Spline source placement needs a mesh object and a curve object")
    if location is None:
        bpy.context.view_layer.update()
        position = curves_object.matrix_world.translation.copy()
    else:
        position = Vector(location)
    map_root = curves_object.parent
    while map_root is not None and not (map_root.get("ue_map_import_root") or map_root.get("sqex_map_import_root")):
        map_root = map_root.parent
    mesh_object.parent = map_root
    mesh_object.parent_type = "OBJECT"
    mesh_object.matrix_parent_inverse = map_root.matrix_world.inverted() if map_root else Matrix.Identity(4)
    mesh_object.location = position
    mesh_object.update_tag()
    return mesh_object


def _forward_axis(value):
    """Read CUE4Parse's enum name or numeric ESplineMeshAxis value."""
    if value is None:
        return "X"  # No serialized override: retain the existing X-forward setup.
    if isinstance(value, int) and not isinstance(value, bool):
        return {0: "X", 1: "Y", 2: "Z"}.get(value)
    if isinstance(value, str):
        return {"X": "X", "Y": "Y", "Z": "Z", "0": "X", "1": "Y", "2": "Z"}.get(
            value.rsplit("::", 1)[-1].upper())
    return None


def forward_axis_rotation(curves_object):
    """Align the imported Unreal forward direction with the deformer's +X.

    UE positions become (X, -Y, Z) on import, so Unreal +Y is Blender -Y.
    These minimal rotations only select the longitudinal axis; they do not
    include StartRoll/EndRoll or cross-section scale. A pooled modifier cannot
    express differing forward axes, so leave its default and flag that case.
    """
    warning_key = "ue_spline_forward_axis_warning"
    try:
        raw_segments = curves_object.data.get("ue_spline_segments")
        if raw_segments is not None:
            segments = json.loads(raw_segments)
            if not isinstance(segments, list) or not segments:
                raise ValueError(_text.MESSAGE_SPLINE_EXPECTED_SEGMENTS)
            properties = [segment.get("Properties") or {} for segment in segments]
        else:
            properties = [json.loads(curves_object.data.get("ue_spline_properties", "{}"))]
        axes = {_forward_axis(props.get("ForwardAxis")) for props in properties}
    except (TypeError, ValueError, AttributeError):
        curves_object[warning_key] = _text.MESSAGE_SPLINE_FORWARD_UNREADABLE
        return (0.0, 0.0, 0.0)
    if None in axes or len(axes) != 1:
        curves_object[warning_key] = _text.MESSAGE_SPLINE_FORWARD_MIXED
        return (0.0, 0.0, 0.0)
    if warning_key in curves_object:
        del curves_object[warning_key]
    axis = axes.pop()
    return {"X": (0.0, 0.0, 0.0),
            "Y": (0.0, 0.0, math.pi / 2),
            "Z": (0.0, math.pi / 2, 0.0)}[axis]


def average_profile_scale(curves_object):
    """Average endpoint scale after each span's forward-axis preparation.

    Rotate axis? changes the mesh's transverse coordinate order as well as its
    longitudinal axis. X-forward keeps UE width/height on prepared Y/Z;
    Y/Z-forward need height/width. Roll is applied later and does not select
    this mapping. Preserve the existing width-based longitudinal magnitude.
    """
    raw = curves_object.data.get("ue_spline_segments")
    if raw is None:
        properties = [json.loads(curves_object.data.get("ue_spline_properties", "{}"))]
    else:
        segments = json.loads(raw)
        if not isinstance(segments, list) or not segments:
            raise ValueError(_text.MESSAGE_SPLINE_EXPECTED_SEGMENTS)
        properties = [segment.get("Properties") or {} for segment in segments]
    samples = []
    native_widths = []
    for props in properties:
        params = props.get("SplineParams") or {}
        swap = _forward_axis(props.get("ForwardAxis")) in {"Y", "Z"}
        for endpoint in ("StartScale", "EndScale"):
            scale = params.get(endpoint) or {}
            sample = tuple(float(scale.get(axis, 1.)) for axis in ("X", "Y"))
            if not all(math.isfinite(value) for value in sample):
                raise ValueError(_text.MESSAGE_SPLINE_NONFINITE_SCALE)
            native_widths.append(sample[0])
            samples.append(sample[::-1] if swap else sample)
    y, z = (math.fsum(value[i] for value in samples) / len(samples) for i in (0, 1))
    width = math.fsum(native_widths) / len(native_widths)
    return (abs(width) or 1., y, z)


def initialize_profile_scale(mesh_object, curves_object):
    """Migrate the former object-scale workaround without resetting manual edits.

    Authored endpoint scales now belong to the node graph. Only undo an old
    generated object scale when its channels still match the recorded value.
    A manual edit, including one made after migration, is never reset.
    """
    migration_key = "ue_spline_object_scale_migration"
    if _AVERAGE_SCALE_KEY in mesh_object and migration_key not in mesh_object:
        previous = mesh_object[_AVERAGE_SCALE_KEY]
        try:
            matches = (len(previous) == 3 and all(math.isclose(a, float(b), rel_tol=1e-6, abs_tol=1e-7)
                       for a, b in zip(mesh_object.scale, previous)))
        except (TypeError, ValueError, OverflowError):
            matches = False
        if matches:
            mesh_object.scale = (1., 1., 1.)
            mesh_object[migration_key] = "Removed generated average scale"
        else:
            mesh_object[migration_key] = "Preserved manual object scale"
            mesh_object["ue_spline_scale_migration_warning"] = _text.MESSAGE_SPLINE_SCALE_MIGRATED
        if "ue_spline_average_scale_warning" in mesh_object:
            del mesh_object["ue_spline_average_scale_warning"]
        mesh_object.update_tag()
    return tuple(mesh_object.scale)


def initialize_average_scale(mesh_object, curves_object, *, force=False):
    """Legacy script entry point; ``force`` no longer resets manual edits."""
    return initialize_profile_scale(mesh_object, curves_object)


def attach_modifier(mesh_object, curves_object, *, use_segment_profiles=False):
    """Attach authored settings with this curve and its Unreal forward axis."""
    if mesh_object.type != "MESH" or curves_object.type != "CURVE":
        raise TypeError("Spline deformation needs a mesh object and a curve object")
    if (curves_object.data.get("ue_spline_segments") or curves_object.data.get("ue_spline_properties")):
        if __package__:
            from .splines import initialize_tilt
        else:
            import importlib.util
            from pathlib import Path
            spec = importlib.util.spec_from_file_location("ue_spline_orientation", Path(__file__).with_name("splines.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            initialize_tilt = module.initialize_tilt
        try:
            initialize_tilt(curves_object)
        except (TypeError, ValueError, AttributeError, KeyError, OverflowError) as exc:
            curves_object["ue_spline_tilt_warning"] = _text.MESSAGE_SPLINE_ORIENTATION_UNREADABLE.format(error=exc)
    average = None
    if use_segment_profiles:
        prepare_profile_data(curves_object)
    else:
        # Retain the implementation as an explicit fallback, with no extra
        # curve modifier or attribute dependency in the ordinary editing path.
        for mod in list(curves_object.modifiers):
            if mod.type == "NODES" and mod.node_group and mod.node_group.get(_PROFILE_DATA):
                curves_object.modifiers.remove(mod)
        try:
            average = average_profile_scale(curves_object)
            if "ue_spline_average_scale_warning" in mesh_object:
                del mesh_object["ue_spline_average_scale_warning"]
        except (TypeError, ValueError, AttributeError, OverflowError):
            mesh_object["ue_spline_average_scale_warning"] = _text.MESSAGE_SPLINE_ENDPOINTS_UNREADABLE
    if use_segment_profiles or average is not None:
        initialize_profile_scale(mesh_object, curves_object)
    group = build_node_group(use_segment_profiles=use_segment_profiles)
    modifier = mesh_object.modifiers.get(mesh_object.get(_MODIFIER_KEY, ""))
    if modifier is None:
        modifier = next((mod for mod in mesh_object.modifiers if mod.type == "NODES"
                         and mod.node_group is not None and mod.node_group.get(_GROUP_SCHEMA) == SCHEMA
                         and mod.node_group.get(_GROUP_SOURCE)), None)
    if modifier is None or modifier.type != "NODES" or modifier.node_group is None or not modifier.node_group.get(_GROUP_SCHEMA):
        modifier = mesh_object.modifiers.new(MODIFIER_NAME, "NODES")
    profile_controls = {}
    if modifier.node_group:
        for item in modifier.node_group.interface.items_tree:
            if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name in {"Width scale", "Height scale", "Scale", "Smooth tilt"}:
                profile_controls[item.name] = (getattr(modifier.properties.inputs, item.identifier).value
                    if hasattr(modifier, "properties") else modifier.get(item.identifier, 1.))
    modifier.node_group = group
    for name, value in MODIFIER_SETTINGS.items():
        set_input(modifier, name, value)
    set_input(modifier, "Curves Object", curves_object)
    set_input(modifier, "Rotate axis?", forward_axis_rotation(curves_object))
    supported_controls = {"Scale", "Width scale", "Height scale"} if use_segment_profiles else {"Scale", "Smooth tilt"}
    for name, value in profile_controls.items():
        if name in supported_controls:
            set_input(modifier, name, value)
    if not use_segment_profiles and "Smooth tilt" not in profile_controls:
        try:
            raw = curves_object.data.get("ue_spline_segments")
            properties = ([segment.get("Properties") or {} for segment in json.loads(raw)] if raw else
                          [json.loads(curves_object.data.get("ue_spline_properties", "{}"))])
            settings = {bool(props.get("bSmoothInterpRollScale", False)) for props in properties}
            set_input(modifier, "Smooth tilt", settings == {True})
            if len(settings) > 1:
                curves_object["ue_spline_tilt_warning"] = _text.MESSAGE_SPLINE_ROLL_MIXED
        except (TypeError, ValueError, AttributeError):
            pass
    mode_key = "ue_spline_segment_profiles"
    previous_mode = mesh_object.get(mode_key)
    generated_average = (average is not None and "Scale" in profile_controls
        and tuple(profile_controls["Scale"]) == tuple(mesh_object.get(_AVERAGE_INPUT_KEY, ())))
    if "Scale" not in profile_controls or previous_mode != use_segment_profiles or generated_average:
        set_input(modifier, "Scale", (1., 1., 1.) if use_segment_profiles else (average or (1., 1., 1.)))
        if average is not None:
            mesh_object[_AVERAGE_INPUT_KEY] = average
    mesh_object[mode_key] = use_segment_profiles
    modifier.show_viewport = modifier.show_render = modifier.show_in_editmode = True
    modifier.show_on_cage = False
    mesh_object[_MODIFIER_KEY] = modifier.name
    mesh_object.update_tag()
    return modifier


def apply_to_imported_sources(objects=None, *, use_segment_profiles=False):
    """Place and attach existing Talisman sources using their direct curve links."""
    modifiers = []
    for obj in list(bpy.data.objects if objects is None else objects):
        curve = obj.get("ue_spline_curve_object")
        if obj.type == "MESH" and obj.get("ue_spline_source") and isinstance(curve, bpy.types.Object):
            place_source_at_curve_origin(obj, curve)
            modifiers.append(attach_modifier(obj, curve, use_segment_profiles=use_segment_profiles))
    return modifiers


if __name__ == "__main__":
    print(f"Attached spline deformation to {len(apply_to_imported_sources())} source mesh(es)")
