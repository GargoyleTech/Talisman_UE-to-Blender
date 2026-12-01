"""Blender approximation of Rebirth's cooked RM_Particle shader."""

from functools import lru_cache
import json
from pathlib import Path

import bpy

from ....core.blender.colors import ue_linear_to_working
from ....core.blender.import_cache import find_datablock, remember_datablock
from ....core.blender.material_nodes import make_normal_map, refresh_material_textures, set_color_space
from ....formats.unreal_package.paths import _game_asset_path_to_virtual_uasset
from ..profile import PROFILE
from . import rmi_surface


_MASTER = 'end/content/renderer/material/rm_particle.uasset'
_VARIANTS = 'end/content/renderer/materialinstance/particle/'
_TEXTURE_IS_COLOR = {'Diffuse', 'Emissive', 'Transmittance'}


@lru_cache(maxsize=1)
def _catalog():
    return json.loads((Path(__file__).parent / 'rmi_sources' / 'particle_variants.json').read_text(encoding='utf-8'))


def _particle_name(path):
    mounted = (_game_asset_path_to_virtual_uasset(path, profile=PROFILE) or '').casefold()
    if mounted == _MASTER:
        return 'RM_Particle'
    if mounted.startswith(_VARIANTS + 'rmi_particle_'):
        return mounted.rsplit('/', 1)[-1].removesuffix('.uasset')
    return ''


@lru_cache(maxsize=1)
def _variants():
    return {'rmi_particle_' + name.casefold(): ('RMI_Particle_' + name, settings)
            for name, settings in _catalog()['variants'].items()}


def _resolve_variant(path, properties, read_parent):
    """Resolve a renderer preset and apply closer static overrides last."""
    chain = []
    visited = set()
    while path and path.casefold() not in visited:
        visited.add(path.casefold())
        chain.append(properties)
        name = _particle_name(path)
        if name == 'RM_Particle':
            return name, {}, chain
        if name and name in _variants():
            name, variant = _variants()[name]
            return name, variant, chain

        path = rmi_surface._object_path(rmi_surface._first(properties, 'Parent'))
        # Known presets already have the renderer's effective switches and
        # base properties, including fields absent from older bridge builds.
        parent_name = _particle_name(path)
        if parent_name and (parent_name == 'RM_Particle' or parent_name in _variants()):
            properties = {}
        elif path and read_parent is not None:
            properties = rmi_surface._properties(read_parent(path))
        else:
            break
    return '', {}, ()


def _settings(preset, chain):
    switches = set(preset.get('switches', ()))
    base = dict(preset)
    for props in reversed(chain):
        static = rmi_surface._first(props, 'StaticParameters', 'StaticParametersRuntime')
        for entry in rmi_surface._first(static, 'StaticSwitchParameters') or ():
            name = rmi_surface._parameter_name(entry)
            value = rmi_surface._first(entry, 'Value')
            if name and isinstance(value, bool) and rmi_surface._first(entry, 'bOverride') is not False:
                (switches.add if value else switches.discard)(name)
        overrides = rmi_surface._first(props, 'BasePropertyOverrides')
        for name in ('BlendMode', 'Masked', 'PreDepth', 'TranslucencyLightingMode',
                     'ExtraRenderPass', 'OpacityMaskClipValue', 'TwoSided'):
            value = rmi_surface._first(overrides, name)
            if value is not None and rmi_surface._first(overrides, 'bOverride_' + name):
                base[name] = value.split('::')[-1] if isinstance(value, str) else value
    return switches, base


def _texture_color_space(image, loader, path, role):
    info = getattr(loader, 'texture_info', {}).get(path.casefold(), {})
    srgb = image.get('ue_texture_srgb', info.get('srgb'))
    if srgb is None and 'ue_pixel_format' in image:
        # A reused generic image already has the cooked texture's color space.
        return
    if srgb is None:
        srgb = role in _TEXTURE_IS_COLOR and not image.is_float
    color_space = 'sRGB' if srgb else 'Linear Rec.709' if image.is_float and role in _TEXTURE_IS_COLOR else 'Non-Color'
    set_color_space(image, color_space)


class _Graph:
    def __init__(self, material, switches, keep_all, properties, loader, texture_overrides,
                 parameter_overrides, independent_parameters, atlas_size, atlas_attribute, uv_map):
        self.tree = material.node_tree
        self.switches, self.keep_all = switches, keep_all
        self.loader, self.live = loader, dict(independent_parameters)
        self.atlas_size, self.atlas_attribute = atlas_size, atlas_attribute
        self.uv_map = uv_map
        self.defaults = _catalog()['defaults']
        self.textures, self.colors, self.scalars = rmi_surface._role_values(properties)
        self.textures.update((rmi_surface._normalized(name), path) for name, path in texture_overrides)
        for name, value in parameter_overrides:
            key = rmi_surface._normalized(name)
            if name in self.defaults['scalar']:
                self.scalars[key] = value[0]
            elif name in self.defaults['vector']:
                self.colors[key] = value
        self.controls, self.uvs = {}, {}
        self.frame = None

    def column(self, label, x):
        self.frame = self.tree.nodes.new('NodeFrame')
        self.frame.label = label
        self.frame.location = (x, 0)
        self.row = 0

    def node(self, kind, label):
        node = self.tree.nodes.new(kind)
        node.parent = self.frame
        node.name = node.label = label
        # Two columns keep successive operations next to their inputs.
        node.location = (220 * (self.row % 2), -220 * (self.row // 2))
        self.row += 1
        return node

    def put(self, target, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, target)
        else:
            target.default_value = value

    def math(self, op, a, b=0.0, label=''):
        node = self.node('ShaderNodeMath', label or op.replace('_', ' ').title())
        node.operation = op
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs[0]

    def vector(self, op, a, b, label):
        node = self.node('ShaderNodeVectorMath', label)
        node.operation = op
        self.put(node.inputs[0], a[:3] if isinstance(a, tuple) else a)
        self.put(node.inputs['Scale' if op == 'SCALE' else 1], b[:3] if isinstance(b, tuple) else b)
        return node.outputs[0]

    def split(self, value, label):
        node = self.node('ShaderNodeSeparateXYZ', label)
        self.put(node.inputs[0], value)
        return node.outputs[0], node.outputs[1]

    def combine(self, x, y, label):
        node = self.node('ShaderNodeCombineXYZ', label)
        self.put(node.inputs[0], x)
        self.put(node.inputs[1], y)
        return node.outputs[0]

    def mix(self, kind, factor, a, b, label):
        node = self.node('ShaderNodeMix', label)
        node.data_type = kind
        indices = {'FLOAT': (2, 3, 0), 'VECTOR': (4, 5, 1), 'RGBA': (6, 7, 2)}
        a_index, b_index, result = indices[kind]
        for socket, value in ((0, factor), (a_index, a), (b_index, b)):
            self.put(node.inputs[socket], value)
        return node.outputs[result]

    def enabled(self, switch):
        return self.keep_all or switch in self.switches

    def gate(self, switch, kind, inactive, active):
        if not self.keep_all:
            return active if switch in self.switches else inactive
        if switch not in self.controls:
            node = self.node('ShaderNodeValue', switch)
            node.outputs[0].default_value = float(switch in self.switches)
            self.controls[switch] = node.outputs[0]
        return self.mix(kind, self.controls[switch], inactive, active, switch + ' branch')

    def scalar(self, name):
        if name not in self.controls:
            socket = self.node('ShaderNodeValue', name).outputs[0]
            socket.default_value = self.scalars.get(rmi_surface._normalized(name), self.defaults['scalar'][name])
            self.controls[name] = socket
        return self.controls[name]

    def scalar_value(self, name):
        return self.scalars.get(rmi_surface._normalized(name), self.defaults['scalar'][name])

    def color(self, name):
        if name not in self.controls:
            value = self.colors.get(rmi_surface._normalized(name), self.defaults['vector'][name])
            socket = self.node('ShaderNodeRGB', name).outputs[0]
            socket.default_value = ue_linear_to_working(tuple(value))
            self.controls[name] = socket
        return self.controls[name]

    def xy(self, name):
        if name not in self.controls:
            value = self.colors.get(rmi_surface._normalized(name), self.defaults['vector'][name])
            node = self.node('ShaderNodeCombineXYZ', name)
            node.inputs[0].default_value, node.inputs[1].default_value = value[:2]
            self.controls[name] = node.outputs[0]
        return self.controls[name]

    def parameter(self, name, slot, axis):
        """Use a bound independent lane, with the uniform as its standalone default."""
        source = self.live.get(str(slot))
        if source is None:
            return self.color(name) if axis == 'rgb' else self.scalar(name)

        def lane(index):
            key = source[index]
            if key not in self.controls:
                node = self.node('ShaderNodeAttribute', f'Independent parameter {slot}.{"xyzw"[index]}')
                node.attribute_name = key
                self.controls[key] = node.outputs['Fac']
            return self.controls[key]

        if axis != 'rgb':
            return lane('xyzw'.index(axis))
        node = self.node('ShaderNodeCombineXYZ', name + ' binding')
        for i in range(3):
            self.put(node.inputs[i], lane(i))
        return node.outputs[0]

    def tone(self, value, tone, label):
        return self.math('POWER', value, self.math('POWER', 2.0, tone), label)

    def dot(self, a, b, label):
        node = self.node('ShaderNodeVectorMath', label)
        node.operation = 'DOT_PRODUCT'
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs['Value']

    def geometry_fade(self, prefix, normal=None):
        geometry = self.node('ShaderNodeNewGeometry', prefix + ' geometry')
        surface_normal = geometry.outputs['Normal']
        if normal is not None:
            segment = self.math('GREATER_THAN', self.math('ABSOLUTE', self.scalar(prefix + 'ToneSegment')), 0.0)
            surface_normal = self.mix('VECTOR', segment, surface_normal, normal, prefix + ' angle normal')
        facing = self.math('ABSOLUTE', self.dot(surface_normal, geometry.outputs['Incoming'], prefix + ' view angle'))
        gradient = self.scalar(prefix + 'ToneGradient')
        reverse = self.math('LESS_THAN', gradient, 0.0)
        facing = self.mix('FLOAT', reverse, facing, self.math('SUBTRACT', 1.0, facing), prefix + ' gradient direction')
        enabled = self.math('GREATER_THAN', self.math('ABSOLUTE', gradient), 0.0)
        return self.mix('FLOAT', enabled, 1.0, facing, prefix + ' geometry gradient')

    def distortion_direction(self, normal):
        geometry = self.node('ShaderNodeNewGeometry', 'Parallax geometry')
        tangent = self.node('ShaderNodeTangent', self.uv_map + ' tangent')
        tangent.direction_type = 'UV_MAP'
        tangent.uv_map = self.uv_map
        tangent = tangent.outputs[0]
        surface_normal = geometry.outputs['Normal']
        bitangent = self.vector('CROSS_PRODUCT', tangent, surface_normal, 'Unreal V direction')
        incoming = geometry.outputs['Incoming']
        x = self.dot(incoming, tangent, 'View along U')
        y = self.dot(incoming, bitangent, 'View along V')
        z = self.dot(incoming, normal if normal is not None else surface_normal, 'View along normal')
        parallax = self.vector('SCALE', self.combine(x, y, 'Tangent view XY'), z, 'View-dependent UV direction')
        angle = self.math('MULTIPLY', self.math('ADD', self.scalar('EmitterDistortionRotation'), 0.25),
                          6.283185307179586, 'Distortion rotation')
        direction = self.combine(self.math('COSINE', angle), self.math('SINE', angle), 'Fixed distortion direction')
        use_parallax = self.math('GREATER_THAN', self.math('ABSOLUTE', self.scalar('EmitterDistortionParallax')), 0.0)
        return self.mix('VECTOR', use_parallax, direction, parallax, 'Distortion direction')

    def distance_fade(self):
        names = ('EmitterDistanceFadeVicinityNear', 'EmitterDistanceFadeVicinityFar',
                 'EmitterDistanceFadeFarawayNear', 'EmitterDistanceFadeFarawayFar')
        if not self.keep_all and not any(self.scalar_value(name) for name in names):
            return 1.0
        camera = self.node('ShaderNodeCameraData', 'Camera distance')
        distance = self.math('MULTIPLY', camera.outputs['View Distance'], 100.0, 'Camera distance in UE cm')
        fades = []
        for index, label in ((0, 'Near distance fade'), (2, 'Far distance fade')):
            near, far = (self.scalar(name) for name in names[index:index + 2])
            fade = self.node('ShaderNodeMapRange', label)
            fade.interpolation_type = 'SMOOTHSTEP'
            self.put(fade.inputs['Value'], distance)
            self.put(fade.inputs['From Min'], near)
            self.put(fade.inputs['From Max'], far)
            enabled = self.math('GREATER_THAN', self.math('ABSOLUTE', self.math('SUBTRACT', far, near)), 0.0)
            value = fade.outputs[0] if index == 0 else self.math('SUBTRACT', 1.0, fade.outputs[0])
            fades.append(self.mix('FLOAT', enabled, 1.0, value, label + ' enabled'))
        return self.math('MULTIPLY', *fades, 'Distance visibility')

    def atlas_uv(self):
        if 'Atlas coordinates' in self.controls:
            return self.controls['Atlas coordinates']
        columns, rows = self.atlas_size
        frame = 0.0
        if self.atlas_attribute:
            node = self.node('ShaderNodeAttribute', 'Niagara subimage index')
            node.attribute_name = self.atlas_attribute
            frame = self.math('FLOOR', self.math('ADD', node.outputs['Fac'], 0.5), 'Nearest subimage')
            frame = self.math('MINIMUM', self.math('MAXIMUM', frame, 0.0), columns * rows - 1)
        col = self.math('MODULO', frame, columns)
        row = self.math('FLOOR', self.math('DIVIDE', frame, columns))
        u, v = self.split(self.native_uv, 'Atlas native UV')
        u = self.math('DIVIDE', self.math('ADD', u, col), columns)
        v = self.math('DIVIDE', self.math('ADD', v, self.math('SUBTRACT', rows - 1, row)), rows)
        self.controls['Atlas coordinates'] = self.combine(u, v, 'Atlas coordinates')
        return self.controls['Atlas coordinates']

    def particle_offset_random(self):
        name = 'UV offset distribution seed'
        if name not in self.controls:
            noise = self.node('ShaderNodeTexWhiteNoise', name)
            noise.noise_dimensions = '1D'
            self.put(noise.inputs['W'], self.parameter('ParticleIdentifier', 0, 'z'))
            signed = self.math('SUBTRACT', self.math('MULTIPLY', noise.outputs['Value'], 2.0), 1.0)
            self.controls[name] = self.gate('ParticleIdentifier_', 'FLOAT', 0.0, signed)
        return self.controls[name]

    def uv(self, role, shift=None):
        key = role, shift
        if key in self.uvs:
            return self.uvs[key]
        prefix = 'EmitterCoordinate' + role
        u, v = self.split(self.native_uv, role + ' UV')
        uv = self.combine(u, self.math('SUBTRACT', 1.0, v), 'Unreal ' + role + ' UV')
        if shift is not None:
            uv = self.vector('ADD', uv, shift, role + ' displaced UV')
        offset_scale = self.gate('ParticleCoordinate_', 'FLOAT', 1.0,
                                 self.parameter('ParticleCoordinateOffsetScale', 5, 'x'))
        offset = self.vector('SCALE', self.xy(prefix + 'Offset'), offset_scale, role + ' offset scale')
        distribution = prefix + 'OffsetDistribution'
        value = self.colors.get(rmi_surface._normalized(distribution), self.defaults['vector'][distribution])
        if self.keep_all or any(value[:2]):
            distributed = self.vector('SCALE', self.xy(distribution), self.particle_offset_random(), role + ' random offset')
            offset = self.vector('ADD', offset, distributed, role + ' offset + distribution')
        uv = self.vector('ADD', uv, offset, role + ' UV offset')
        uv = self.vector('MULTIPLY', uv, self.xy(prefix + 'Scale'), role + ' UV scale')
        # The mesh PS quantizes rotation in turns to quarters and recenters.
        turn = self.math('ADD', self.scalar(prefix + 'Rotation'), 0.125)
        turn = self.math('FRACT', turn)
        quarter = self.math('FLOOR', self.math('MULTIPLY', turn, 4.0))
        rotation = self.node('ShaderNodeVectorRotate', role + ' quarter rotation')
        rotation.rotation_type = 'Z_AXIS'
        self.put(rotation.inputs['Vector'], uv)
        rotation.inputs['Center'].default_value = (0.5, 0.5, 0.0)
        self.put(rotation.inputs['Angle'], self.math('MULTIPLY', quarter, -1.5707963267948966))
        u, v = self.split(rotation.outputs[0], role + ' rotated UV')
        result = self.combine(u, self.math('SUBTRACT', 1.0, v), 'Blender ' + role + ' UV')
        if self.atlas_size and self.atlas_size != (1, 1):
            name = prefix + 'FlipBook'
            # In a resource preview the presence of a multi-cell atlas is the
            # usable default when the emitter has no explicit scalar override.
            self.scalars.setdefault(rmi_surface._normalized(name), 1.0)
            flipbook = self.math('GREATER_THAN', self.math('ABSOLUTE', self.scalar(name)), 0.0)
            result = self.mix('VECTOR', flipbook, result, self.atlas_uv(), role + ' flipbook UV')
        self.uvs[key] = result
        return result

    def texture(self, role, uv):
        path = self.textures.get(rmi_surface._normalized(role), self.defaults['texture'][role])
        is_color = role in _TEXTURE_IS_COLOR
        authored = rmi_surface._renderer_constant_texture(path, decode_srgb=is_color)
        constant = authored or rmi_surface._renderer_constant_texture(self.defaults['texture'][role], decode_srgb=is_color)
        if role == 'Normal' and authored:
            # BC5 neutral UNORM is centered at 128 in the source.
            constant = tuple(0.5 if i < 2 and c == 128 / 255 else c for i, c in enumerate(constant))
        if is_color or role == 'Normal':
            fallback = self.node('ShaderNodeRGB', role + ' constant').outputs[0]
            fallback.default_value = ue_linear_to_working(constant) if is_color else constant
            kind = 'RGBA'
        else:
            fallback = self.node('ShaderNodeValue', role + ' constant R').outputs[0]
            fallback.default_value = constant[0]
            kind = 'FLOAT'
        if authored is not None:
            return fallback

        image = self.loader(path)
        node = self.node('ShaderNodeTexImage', role)
        node.name = 'TEX_' + role
        node['ue_texture_path'] = path
        if image is not None:
            _texture_color_space(image, self.loader, path, role)
            node.image = image
        self.put(node.inputs['Vector'], uv)
        value = node.outputs['Color']
        if kind == 'FLOAT':
            channels = self.node('ShaderNodeSeparateColor', role + ' channels')
            self.put(channels.inputs[0], value)
            value = channels.outputs['Red']
        available = self.node('ShaderNodeValue', role + ' image available')
        available.name = 'IMAGE_AVAILABLE_' + role
        available.outputs[0].default_value = float(image is not None)
        return self.mix(kind, available.outputs[0], fallback, value, role + ' sample')


def _surface(graph, base):
    g = graph
    g.column('Renderer coordinates', 0)
    uv = g.node('ShaderNodeUVMap', g.uv_map)
    uv.uv_map = g.uv_map
    g.native_uv = uv.outputs[0]
    white = (1.0, 1.0, 1.0, 1.0)
    neutral_normal = (0.5, 0.5, 1.0, 1.0)
    normal = None
    if g.enabled('Normal_') and g.enabled('Detail_'):
        g.column('Detail and distortion', 500)
        normal_color = g.gate('Normal_', 'RGBA', neutral_normal, g.texture('Normal', g.uv('Detail')))
        normal_color = g.gate('Detail_', 'RGBA', neutral_normal, normal_color)
        # The game samples BC5 RG and derives +Z. Doing the same also handles
        # DDS readers that leave the B lane empty.
        r, y = g.split(normal_color, 'Detail normal RG')
        x = g.math('MULTIPLY_ADD', r, 2.0, 'Normal X')
        x.node.inputs[2].default_value = -1.0
        g_y = g.math('MULTIPLY_ADD', y, 2.0, 'Normal Y')
        g_y.node.inputs[2].default_value = -1.0
        z2 = g.math('SUBTRACT', 1.0, g.math('ADD', g.math('MULTIPLY', x, x), g.math('MULTIPLY', g_y, g_y)))
        z = g.math('SQRT', g.math('MAXIMUM', z2, 0.0), label='Reconstruct BC5 Z')
        rgb = g.combine(r, y, 'Normal RGB')
        g.put(rgb.node.inputs[2], g.math('ADD', g.math('MULTIPLY', z, 0.5), 0.5))
        normal_map = make_normal_map(g.tree, g.tree.links, rgb, (g.frame.location.x + 400, -220 * g.row),
                                     legacy_mode='INVERT', label='Particle detail normal')
        normal_map.uv_map = g.uv_map
        normal_map.parent = g.frame
        normal_map.location = (0, -220 * ((g.row + 1) // 2))
        g.row += 3
        normal = normal_map.outputs[0]
    distance_uv = None
    if g.enabled('Distortion_') and g.enabled('Distance_'):
        if normal is None:
            g.column('Distortion', 500)
        distance = g.gate('Distance_', 'FLOAT', 0.0, g.texture('Distance', g.uv('Distortion')))
        tone = g.math('ADD', g.parameter('ParticleDistortionDistanceTone', 4, 'w'), g.scalar('EmitterDistortionDistanceTone'))
        distance = g.tone(distance, tone, 'Distance texture response')
        direction = g.distortion_direction(normal)
        amount = g.math('MULTIPLY', distance, g.scalar('EmitterDistortionDistance'))
        distance_uv = g.vector('SCALE', direction, amount, 'Texture displacement')
        distance_uv = g.gate('Distortion_', 'VECTOR', (0.0, 0.0, 0.0), distance_uv)

    g.column('Visibility and coverage', 1000)
    visibility = 1.0
    if g.enabled('Visibility_'):
        for role in ('Visibility0', 'Visibility1'):
            if g.enabled(role + '_'):
                offset = (g.vector('SCALE', distance_uv, g.scalar('EmitterCoordinate' + role + 'Distortion'), role + ' distortion')
                          if distance_uv is not None else None)
                mask = g.texture(role, g.uv(role, offset))
                visibility = g.math('MULTIPLY', visibility, g.gate(role + '_', 'FLOAT', 1.0, mask))
        particle_tone = g.parameter('ParticleVisibilityTone', 4, 'z')
        tone = g.math('ADD', particle_tone, g.scalar('EmitterVisibilityTone'))
        visibility = g.tone(visibility, tone, 'Visibility response')
        geometry_tone = g.math('ADD', particle_tone, g.scalar('EmitterGeometryVisibilityTone'))
        geometry_alpha = g.tone(g.geometry_fade('EmitterGeometryVisibility', normal), geometry_tone, 'Geometry visibility')
        visibility = g.gate('Visibility_', 'FLOAT', 1.0, g.math('MULTIPLY', visibility, geometry_alpha))
    coverage = (g.gate('ParticleCoverage_', 'FLOAT', 1.0, g.parameter('ParticleCoverage', 0, 'y'))
                if g.enabled('ParticleCoverage_') else 1.0)
    coverage = g.math('MULTIPLY', visibility, coverage, 'Visible coverage')
    coverage = g.math('MULTIPLY', coverage, g.distance_fade(), 'Distance coverage')

    g.column('Lit material', 1500)
    transparent = g.node('ShaderNodeBsdfTransparent', 'Background transmission')
    if g.enabled('Transmittance_'):
        transmittance = g.texture('Transmittance', g.uv('Lit'))
        g.put(transparent.inputs['Color'], g.gate('Transmittance_', 'RGBA', white, transmittance))
    surface = transparent.outputs[0]
    blend = base.get('BlendMode', 'BLEND_AlphaComposite')
    masked = blend == 'BLEND_Masked' or (base.get('Masked') and not base.get('PreDepth'))
    if g.enabled('Lit_'):
        offset = (g.vector('SCALE', distance_uv, g.scalar('EmitterCoordinateLitDistortion'), 'Lit distortion')
                  if distance_uv is not None else None)
        lit_uv = g.uv('Lit', offset)
        diffuse = white
        if g.enabled('Diffuse_'):
            diffuse = g.gate('Diffuse_', 'RGBA', white, g.texture('Diffuse', lit_uv))
        tint = (g.gate('ParticleLit_', 'RGBA', white, g.parameter('ParticleLitColor', 3, 'rgb'))
                if g.enabled('ParticleLit_') else white)
        diffuse = g.vector('MULTIPLY', diffuse, tint, 'Lit color')
        if g.enabled('Occlusion_'):
            occlusion = g.gate('Occlusion_', 'FLOAT', 1.0, g.texture('Occlusion', lit_uv))
            diffuse = g.vector('SCALE', diffuse, occlusion, 'Diffuse × occlusion')
        opacity = 1.0
        if g.enabled('Opacity_'):
            opacity = g.texture('Opacity', lit_uv)
            particle_tone = g.gate('ParticleLit_', 'FLOAT', 0.0, g.parameter('ParticleLitOpacityTone', 4, 'y'))
            tone = g.math('ADD', particle_tone, g.scalar('EmitterLitOpacityTone'))
            opacity = g.gate('Opacity_', 'FLOAT', 1.0, g.tone(opacity, tone, 'Opacity response'))
        if g.enabled('ParticleLit_'):
            opacity = g.math('MULTIPLY', opacity, g.gate('ParticleLit_', 'FLOAT', 1.0,
                             g.parameter('ParticleLitOpacity', 3, 'w')), 'Particle lit opacity')
        opacity = g.math('MULTIPLY', opacity, coverage, 'Lit opacity × coverage')
        if masked:
            opacity = g.math('GREATER_THAN', opacity, float(base.get('OpacityMaskClipValue', 0.3333)), 'Opacity mask clip')
        opacity = g.gate('Lit_', 'FLOAT', 0.0, opacity)
        lit = g.node('ShaderNodeBsdfPrincipled', 'Particle lighting')
        g.put(lit.inputs['Base Color'], diffuse)
        g.put(lit.inputs['Metallic'], g.scalar('EmitterLitChrome'))
        mode = base.get('TranslucencyLightingMode', '')
        lit.inputs['Roughness'].default_value = {'TLM_VolumetricGloss': 0.22, 'TLM_VolumetricRough': 0.75,
                                                 'TLM_VolumetricRefract': 0.25}.get(mode, 0.5)
        if normal is not None:
            g.put(lit.inputs['Normal'], normal)
        mix = g.node('ShaderNodeMixShader', 'Translucent lit surface')
        for socket, value in enumerate((opacity, surface, lit.outputs[0])):
            g.put(mix.inputs[socket], value)
        surface = mix.outputs[0]

    if g.enabled('Emit_'):
        g.column('Additive emission', 2000)
        offset = (g.vector('SCALE', distance_uv, g.scalar('EmitterCoordinateEmitDistortion'), 'Emit distortion')
                  if distance_uv is not None else None)
        sample = (g.gate('Emissive_', 'RGBA', (0.0, 0.0, 0.0, 1.0), g.texture('Emissive', g.uv('Emit', offset)))
                  if g.enabled('Emissive_') else (0.0, 0.0, 0.0, 1.0))
        sample_red = g.node('ShaderNodeSeparateColor', 'Emissive intensity')
        g.put(sample_red.inputs[0], sample)
        rgb = g.math('GREATER_THAN', g.math('ABSOLUTE', g.scalar('EmitterEmitChrome')), 0.0, 'Use RGB emission')
        sample = g.mix('RGBA', rgb, sample_red.outputs['Red'], sample, 'Emission R or RGB')
        ramp = g.node('ShaderNodeRGBToBW', 'Emissive luminance')
        g.put(ramp.inputs[0], sample)
        particle_tone = g.gate('ParticleEmit_', 'FLOAT', 0.0, g.parameter('ParticleEmitTone', 4, 'x'))
        tone = g.math('ADD', particle_tone, g.scalar('EmitterEmitTone'))
        gamma = g.node('ShaderNodeGamma', 'Emission color response')
        g.put(gamma.inputs[0], sample)
        g.put(gamma.inputs[1], g.math('POWER', 2.0, tone))
        top = g.parameter('ParticleEmitColorTop', 1, 'rgb')
        bottom = g.parameter('ParticleEmitColorBottom', 2, 'rgb')
        ramp_factor = g.tone(ramp.outputs[0], g.scalar('EmitterEmitTint'), 'Emissive tint ramp factor')
        tint = g.mix('RGBA', ramp_factor, bottom, top, 'Particle emissive tint ramp')
        luminance = g.parameter('ParticleEmitLuminance', 1, 'w')
        tint = g.gate('ParticleEmit_', 'RGBA', white, tint)
        strength = g.gate('ParticleEmit_', 'FLOAT', 1.0, luminance)
        facing = g.geometry_fade('EmitterGeometryEmit', normal)
        geometry_t = g.tone(facing, g.scalar('EmitterGeometryEmitTint'), 'Geometry tint ramp factor')
        geometry_tint = g.mix('RGBA', geometry_t, g.color('EmitterGeometryEmitColorBottom'),
                              g.color('EmitterGeometryEmitColorTop'), 'Geometry emissive tint ramp')
        tint = g.vector('MULTIPLY', tint, geometry_tint, 'Particle × geometry tint')
        geometry_tone = g.math('ADD', particle_tone, g.scalar('EmitterGeometryEmitTone'))
        strength = g.math('MULTIPLY', strength, g.tone(facing, geometry_tone, 'Emissive angle response'))
        strength = g.math('MULTIPLY', coverage, strength, 'Emissive luminance × coverage')
        strength = g.gate('Emit_', 'FLOAT', 0.0, strength)
        if masked and g.enabled('Lit_'):
            strength = g.math('MULTIPLY', opacity, strength, 'Masked emission')
        emission = g.node('ShaderNodeEmission', 'Particle emissive radiance')
        g.put(emission.inputs['Color'], g.vector('MULTIPLY', gamma.outputs[0], tint, 'Emissive texture × tint'))
        g.put(emission.inputs['Strength'], strength)
        added = g.node('ShaderNodeAddShader', 'Alpha composite with additive emission')
        g.put(added.inputs[0], surface)
        g.put(added.inputs[1], emission.outputs[0])
        surface = added.outputs[0]

    g.column('Particle output', 2500)
    output = g.node('ShaderNodeOutputMaterial', 'RM_Particle')
    g.put(output.inputs['Surface'], surface)
    return masked


def build_material(name, path, data, image_loader, *, read_parent=None, texture_overrides=(), independent_parameters=(),
                   parameter_overrides=(), atlas_size=(), atlas_attribute='', uv_map='Coordinate0'):
    """Build the active renderer variant or decline other shader families."""
    props = rmi_surface._properties(data)
    variant, preset, chain = _resolve_variant(path, props, read_parent)
    if not variant:
        return None
    switches, base = _settings(preset, chain)
    keep_all = rmi_surface._import_all_material_switches()
    namespace = getattr(image_loader, 'texture_namespace', '')
    policy = json.dumps([variant, keep_all, texture_overrides, independent_parameters,
                         parameter_overrides, atlas_size, atlas_attribute, uv_map])

    def identity(material):
        return (material.get('ue_texture_namespace'), material.get('ue_virtual_path', '').casefold(),
                material.get('sqex_rmi_particle_policy'))

    material = find_datablock('materials', 'rm-particle', (namespace, path.casefold(), policy), identity, image_loader)
    if material is not None:
        refresh_material_textures(material, image_loader)
        for node in material.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.name.startswith('TEX_'):
                role = node.name[4:]
                if node.image is not None:
                    _texture_color_space(node.image, image_loader,
                                         node.image.get('ue_virtual_path') or node.get('ue_texture_path', ''), role)
                if available := material.node_tree.nodes.get('IMAGE_AVAILABLE_' + role):
                    available.outputs[0].default_value = float(node.image is not None)
        return material

    material = bpy.data.materials.new(name)
    try:
        if bpy.app.version < (5, 0, 0):
            material.use_nodes = True
        material.node_tree.nodes.clear()
        graph = _Graph(material, switches, keep_all, props, image_loader, texture_overrides,
                       parameter_overrides, independent_parameters, atlas_size, atlas_attribute, uv_map)
        masked = _surface(graph, base)
        material.surface_render_method = 'DITHERED' if masked else 'BLENDED'
        material.use_backface_culling = base.get('TwoSided') is False
        material['ue_virtual_path'] = path
        material['ue_texture_namespace'] = namespace
        material['sqex_rmi_particle_policy'] = policy
        material['sqex_rmi_variant'] = variant
        material['sqex_rmi_particle_switches'] = json.dumps(sorted(switches))
        material['sqex_rmi_particle_base_properties'] = json.dumps({k: v for k, v in base.items() if k != 'switches'}, sort_keys=True)
        if parameter_overrides:
            material['sqex_rmi_particle_renderer_values'] = json.dumps(dict(parameter_overrides), sort_keys=True)
    except Exception:
        bpy.data.materials.remove(material)
        raise
    remember_datablock('materials', material, image_loader)
    return material
