"""Extract bounded cooked Niagara sprite/mesh renderer properties.

Defaults follow the stock UE 4.27 renderer constructors and InitBindings.  A
caller must honor ``unsupported`` before claiming an exact conversion.
"""
import hashlib
from .cooked_properties import Reader

_COMMON = {'Position': 'Position', 'Color': 'Color', 'Velocity': 'Velocity',
           'NormalizedAge': 'NormalizedAge', 'CustomSorting': 'NormalizedAge',
           'CameraOffset': 'CameraOffset', 'MaterialRandom': 'MaterialRandom',
           'DynamicMaterial': 'DynamicMaterialParameter',
           'DynamicMaterial1': 'DynamicMaterialParameter1',
           'DynamicMaterial2': 'DynamicMaterialParameter2',
           'DynamicMaterial3': 'DynamicMaterialParameter3'}
_SPRITE = dict(_COMMON, SpriteSize='SpriteSize', SpriteRotation='SpriteRotation',
               SpriteFacing='SpriteFacing', SpriteAlignment='SpriteAlignment',
               PivotOffset='PivotOffset', SubImageIndex='SubImageIndex', UVScale='UVScale')
_MESH = dict(_COMMON, Scale='Scale', MeshOrientation='MeshOrientation', MeshIndex='MeshIndex',
             SubImageIndex='SubImageIndex')
_LIGHT = {'Position': 'Position', 'Color': 'Color', 'Radius': 'LightRadius',
          'LightExponent': 'LightExponent', 'LightRenderingEnabled': 'LightEnabled',
          'VolumetricScattering': 'LightVolumetricScattering'}
_RIBBON = {'Position': 'Position', 'Color': 'Color', 'Velocity': 'Velocity',
           'NormalizedAge': 'NormalizedAge', 'RibbonTwist': 'RibbonTwist',
           'RibbonWidth': 'RibbonWidth', 'RibbonFacing': 'RibbonFacing',
           'RibbonId': 'RibbonID', 'RibbonLinkOrder': 'RibbonLinkOrder',
           'MaterialRandom': 'MaterialRandom',
           'DynamicMaterial': 'DynamicMaterialParameter',
           'DynamicMaterial1': 'DynamicMaterialParameter1',
           'DynamicMaterial2': 'DynamicMaterialParameter2',
           'DynamicMaterial3': 'DynamicMaterialParameter3',
           'RibbonUVDistance': 'RibbonUVDistance',
           'U0Override': 'RibbonU0Override', 'V0RangeOverride': 'RibbonV0RangeOverride',
           'U1Override': 'RibbonU1Override', 'V1RangeOverride': 'RibbonV1RangeOverride'}

_SUPPORTED_CLASSES = {
    'NiagaraSpriteRendererProperties': ('sprite', _SPRITE),
    'NiagaraMeshRendererProperties': ('mesh', _MESH),
    'NiagaraLightRendererProperties': ('light', _LIGHT),
    'NiagaraRibbonRendererProperties': ('ribbon', _RIBBON),
}


def _tag_value(tag):
    if 'decodeError' in tag or tag.get('unconsumedBytes') or 'value' not in tag:
        raise ValueError('Cannot decode property ' + tag['name'])
    return tag['value']


def _reference(index, meta):
    if index == 0:
        return None
    if index > 0:
        return {'package_index': index, 'path': None, 'status': 'local_export_unresolved'}
    matches = [x for x in meta.get('imports', []) if x.get('packageIndex') == index]
    if len(matches) != 1 or not matches[0].get('path') or matches[0].get('error'):
        return {'package_index': index, 'path': None, 'status': 'unresolved'}
    return {'package_index': index, 'path': matches[0]['path'], 'status': 'import'}


def _binding(tag, default):
    result = {'attribute': 'Particles.' + default, 'exists_on_source': None,
              'source': 'stock_default'}
    if tag is None:
        return result
    fields = _tag_value(tag)
    if not isinstance(fields, list):
        raise ValueError('Invalid binding ' + tag['name'])
    for field in fields:
        value = _tag_value(field)
        name = field['name']
        if name == 'bBindingExistsOnSource':
            result['exists_on_source'] = value
        elif name in ('DataSetVariable', 'ParamMapVariable', 'RootVariable'):
            if not isinstance(value, dict) or not isinstance(value.get('name'), str):
                raise ValueError('Invalid variable in ' + tag['name'])
            result.setdefault('serialized_variables', {})[name] = value['name']
        elif name == 'bIsCachedParticleValue':
            result['particle_value'] = value
        elif name == 'BindingSourceMode':
            result['binding_source_mode'] = value
        else:
            raise ValueError('Unsupported binding field ' + name)
    variables = result.get('serialized_variables', {})
    if variables:
        selected = variables.get('DataSetVariable') or variables.get('ParamMapVariable')
        if not selected:
            raise ValueError('Cannot derive dataset variable from ' + tag['name'])
        result['attribute'] = selected if '.' in selected else 'Particles.' + selected
        result['source'] = 'serialized'
    return result


def extract_renderer(data, metadata):
    """Return a renderer spec; unresolved operations are listed in unsupported.

    ``data`` is one complete captured export and ``metadata`` is the matching
    ArchiveProbe JSON, including the package name table and import paths.
    """
    digest = hashlib.sha256(data).hexdigest()
    if metadata.get('sha256') and digest.lower() != metadata['sha256'].lower():
        raise ValueError('export SHA-256 does not match metadata')
    cls_name = metadata.get('classPath', '').rsplit('.', 1)[-1]
    if cls_name not in _SUPPORTED_CLASSES:
        raise ValueError('Unsupported renderer class ' + cls_name)
    kind, binding_table = _SUPPORTED_CLASSES[cls_name]
    reader = Reader(data, metadata['names'])
    tags = reader.tags()
    by_name = {}
    for tag in tags:
        if tag['name'] in by_name or tag['index'] != 0:
            raise ValueError('Duplicate or indexed renderer property ' + tag['name'])
        by_name[tag['name']] = tag
    if kind in ('sprite', 'mesh'):
        defaults = {'SourceMode': 'ENiagaraRendererSourceDataMode::Particles',
                    'SortMode': 'ENiagaraSortMode::None', 'bSortOnlyWhenTranslucent': True,
                    'SubImageSize': [1.0, 1.0], 'bSubImageBlend': False, 'SortOrderHint': 0,
                    'MotionVectorSetting': 'ENiagaraRendererMotionVectorSetting::AutoDetect',
                    'Platforms': None}
        if kind == 'sprite':
            defaults.update(Alignment='ENiagaraSpriteAlignment::Unaligned',
                            FacingMode='ENiagaraSpriteFacingMode::FaceCamera',
                            PivotInUVSpace=[0.5, 0.5])
        else:
            defaults.update(FacingMode='ENiagaraMeshFacingMode::Default',
                            bOverrideMaterials=False, bLockedAxisEnable=False,
                            LockedAxis=[0., 0., 1.], LockedAxisSpace='ENiagaraMeshLockedAxisSpace::Simulation')
    elif kind == 'light':
        defaults = {'SourceMode': 'ENiagaraRendererSourceDataMode::Particles',
                    'bUseInverseSquaredFalloff': True, 'bAffectsTranslucency': False,
                    'bAlphaScalesBrightness': False, 'bAffectsVolumetricLighting': False,
                    'RadiusScale': 1.0, 'DefaultExponent': 1.0,
                    'ColorAdd': [0.0, 0.0, 0.0], 'SortOrderHint': 0,
                    'MotionVectorSetting': 'ENiagaraRendererMotionVectorSetting::AutoDetect',
                    'Platforms': None}
    else:  # ribbon
        defaults = {'SourceMode': 'ENiagaraRendererSourceDataMode::Particles',
                    'FacingMode': 'ENiagaraRibbonFacingMode::Screen',
                    'Shape': 'ENiagaraRibbonShapeMode::Plane',
                    'bEnableAccurateGeometry': False, 'WidthSegmentationCount': 1,
                    'MultiPlaneCount': 2, 'TubeSubdivisions': 3, 'CurveTension': 0.0,
                    'TessellationMode': 'ENiagaraRibbonTessellationMode::Automatic',
                    'TessellationFactor': 16, 'bUseConstantFactor': False,
                    'TessellationAngle': 15.0, 'bScreenSpaceTessellation': True,
                    'UV0Settings': None, 'UV1Settings': None, 'SortOrderHint': 0,
                    'MotionVectorSetting': 'ENiagaraRendererMotionVectorSetting::AutoDetect',
                    'Platforms': None}
    settings = {name: _tag_value(by_name[name]) if name in by_name else value
                for name, value in defaults.items()}
    bindings = {name: _binding(by_name.get(name + 'Binding') or (by_name.get(name) if name == 'RibbonUVDistance' else None), value)
                for name, value in binding_table.items()}
    unsupported = []
    # UE compares the integer particle VisibilityTag to RendererVisibility.
    if 'RendererVisibility' in by_name or 'RendererVisibilityTagBinding' in by_name:
        settings['RendererVisibility'] = (_tag_value(by_name['RendererVisibility'])
                                          if 'RendererVisibility' in by_name else 0)
        if not isinstance(settings['RendererVisibility'], int) or isinstance(settings['RendererVisibility'], bool):
            raise ValueError('Invalid RendererVisibility')
        if not 0 <= settings['RendererVisibility'] < 2**31:
            unsupported.append('renderer visibility value outside supported int32 range')
        bindings['RendererVisibilityTag'] = _binding(by_name.get('RendererVisibilityTagBinding'), 'VisibilityTag')
    source_mode = settings['SourceMode'].split('::')[-1]
    if source_mode not in ('Particles', 'Emitter'):
        unsupported.append('unknown renderer source mode: ' + str(settings['SourceMode']))
    if kind in ('sprite', 'mesh'):
        if settings['SortMode'].split('::')[-1] not in ('None', 'ViewDepth', 'ViewDistance', 'CustomAscending', 'CustomDecending', 'CustomDescending'):
            unsupported.append('unknown sort mode: ' + str(settings['SortMode']))
        if kind == 'mesh' and settings['bLockedAxisEnable']:
            space = settings['LockedAxisSpace'].split('::')[-1]
            if space not in ('Simulation', 'World', 'Local'):
                unsupported.append('unknown mesh locked axis space: ' + str(settings['LockedAxisSpace']))
    elif kind == 'ribbon':
        if settings['FacingMode'].split('::')[-1] != 'Screen':
            unsupported.append('unsupported ribbon facing mode: ' + str(settings['FacingMode']))
        shape = settings['Shape'].split('::')[-1]
        if shape not in ('Plane', 'Tube'):
            unsupported.append('unsupported ribbon shape: ' + str(settings['Shape']))
        if shape == 'Plane' and (type(settings['WidthSegmentationCount']) is not int or not 1 <= settings['WidthSegmentationCount'] <= 16):
            unsupported.append('unsupported ribbon width segmentation count: ' + str(settings['WidthSegmentationCount']))
        if shape == 'Tube' and (type(settings['TubeSubdivisions']) is not int or not 3 <= settings['TubeSubdivisions'] <= 16):
            unsupported.append('unsupported ribbon tube subdivisions: ' + str(settings['TubeSubdivisions']))
        for uv_key in ('UV0Settings', 'UV1Settings'):
            uv_val = settings[uv_key]
            if isinstance(uv_val, list):
                settings[uv_key] = {field['name']: _tag_value(field) for field in uv_val}
    references = {}
    for name in ('Material', 'ParticleMesh'):
        if name in by_name:
            references[name] = _reference(_tag_value(by_name[name]), metadata)
    for name in ('Meshes', 'OverrideMaterials'):
        if name in by_name:
            arr = _tag_value(by_name[name])
            if not isinstance(arr, dict) or 'values' not in arr:
                raise ValueError('Unsupported ' + name + ' array')
            entries = []
            for element in arr['values']:
                if not isinstance(element, list):
                    raise ValueError('Unsupported ' + name + ' entry')
                entry = {}
                for field in element:
                    v = _tag_value(field)
                    entry[field['name']] = _reference(v, metadata) if field['type'] in ('ObjectProperty', 'WeakObjectProperty') else v
                entries.append(entry)
            references[name] = entries
    # Keep reflected material bindings even when the caller cannot yet lower
    # them. UE resolves these against the emitter/system parameter store, not
    # the individual particle dataset.
    material_bindings = []
    if 'MaterialParameterBindings' in by_name:
        array = _tag_value(by_name['MaterialParameterBindings'])
        values = array.get('values') if isinstance(array, dict) else None
        if (not isinstance(values, list) or array.get('count') != len(values)
                or array.get('structType') != 'NiagaraMaterialAttributeBinding'):
            raise ValueError('Invalid material parameter bindings array')
        imports = {x.get('packageIndex'): x.get('path') for x in metadata.get('imports', [])}
        for entry in values:
            if not isinstance(entry, list):
                raise ValueError('Invalid material parameter binding')
            fields = {field['name']: _tag_value(field) for field in entry}
            if (len(fields) != len(entry) or set(fields) !=
                    {'MaterialParameterName', 'NiagaraVariable',
                     'ResolvedNiagaraVariable', 'NiagaraChildVariable'}):
                raise ValueError('Unexpected material parameter binding fields')
            parameter = fields['MaterialParameterName']
            def variable(value):
                if not isinstance(value, dict) or not isinstance(value.get('name'), str):
                    raise ValueError('Invalid material binding variable')
                definition = value.get('typeDefinition')
                if not isinstance(definition, list):
                    raise ValueError('Invalid material binding type')
                type_fields = {field['name']: _tag_value(field) for field in definition}
                if len(type_fields) != len(definition):
                    raise ValueError('Duplicate material binding type field')
                return {'name': value['name'], 'type': imports.get(type_fields.get('ClassStructOrEnum'))}
            source = variable(fields['NiagaraVariable'])
            resolved = variable(fields['ResolvedNiagaraVariable'])
            child = variable(fields['NiagaraChildVariable'])
            if parameter == 'None' and all(x['name'] == 'None' for x in (source, resolved, child)):
                continue
            if not isinstance(parameter, str) or parameter == 'None':
                raise ValueError('Invalid material parameter name')
            material_bindings.append({'parameter': parameter, 'variable': source,
                                      'resolved_variable': resolved, 'child_variable': child})
        if material_bindings:
            unsupported.append('material parameter bindings')
    handled = (set(settings) | {x + 'Binding' for x in bindings}
               | ({'RibbonUVDistance'} if kind == 'ribbon' else set())
               | {'Material', 'ParticleMesh', 'Meshes', 'OverrideMaterials', 'MaterialParameterBindings'})
    # Unknown serialized properties may change rendering; never silently discard them.
    for name in by_name.keys() - handled:
        unsupported.append('unhandled renderer property: ' + name)
    def check_refs(value, label):
        if isinstance(value, dict):
            if 'package_index' in value and value.get('status') != 'import':
                unsupported.append('unresolved ' + label + ' reference')
            else:
                for child_key, child in value.items():
                    check_refs(child, label + '.' + child_key)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                check_refs(child, label + '[' + str(i) + ']')
    check_refs(references, 'references')
    for name, binding in bindings.items():
        if source_mode == 'Particles' and binding.get('particle_value') is False:
            unsupported.append('non-particle binding: ' + name)
    return {'kind': kind, 'name': metadata.get('name'),
            'source_sha256': digest, 'property_end': reader.pos, 'settings': settings,
            'bindings': bindings, 'material_bindings': material_bindings,
            'references': references, 'unsupported': sorted(unsupported)}


