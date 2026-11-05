"""Editable UI for Unreal local-light attenuation imported from UMAPs."""

from __future__ import annotations

from ..language import strings

import bpy

from ..formats.ue_map import lights


DISABLE_CUSTOM_ATTENUATION_PROP = getattr(
    lights,
    "UE_DISABLE_CUSTOM_ATTENUATION_PROP",
    "ue_disable_custom_attenuation",
)


def _property_owner(light_object: bpy.types.Object, property_name: str):
    """Return where an imported attenuation property is stored, if present."""
    light_data = getattr(light_object, "data", None)
    for owner in (light_object, light_data):
        if owner is not None and property_name in owner:
            return owner
    return None


def _draw_custom_property(layout, light_object: bpy.types.Object, property_name: str, text: str):
    owner = _property_owner(light_object, property_name)
    if owner is not None:
        layout.prop(owner, f'["{property_name}"]', text=text)
    return owner


class OBJECT_OT_sqex_refresh_light_source(bpy.types.Operator):
    bl_idname = "object.sqex_refresh_light_source"
    bl_label = strings.LABEL_REFRESH_SOURCE_SHAPE
    bl_description = strings.MESSAGE_REAPPLY_UE_AUTHORING_VALUES_TO_THE_LIGHT_AND_SOURCE_HELPERS_BA
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (obj is not None and obj.type == 'LIGHT'
                and lights.UE_LIGHT_KIND_PROP in obj and not obj.get('ue_light_helper'))

    def execute(self, context):
        from ..formats.ue_map.light_rig import BAKED_PROP, bind_light_controls, ensure_source_helpers, bake_static_light_parameters
        # Upgrade the shared shader in saved scenes as well as the source rig.
        lights.get_ue_light_attenuation_group()
        was_baked = context.object.get(BAKED_PROP, False)
        bind_light_controls(context.object)
        ensure_source_helpers(context.object)
        if was_baked:
            bake_static_light_parameters([context.object])
        return {'FINISHED'}


class DATA_PT_sqex_ue4_light_attenuation(bpy.types.Panel):
    bl_idname = "DATA_PT_sqex_ue4_light_attenuation"
    bl_label = strings.LABEL_TALISMAN_UE4_LIGHT
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "data"

    @classmethod
    def poll(cls, context):
        light_object = context.object
        if light_object is None or light_object.type != "LIGHT":
            return False
        return any(
            _property_owner(light_object, property_name) is not None
            for property_name in (
                lights.UE_ATTENUATION_RADIUS_PROP,
                lights.UE_INVERSE_SQUARED_FALLOFF_PROP,
                lights.UE_LIGHT_FALLOFF_EXPONENT_PROP,
                lights.UE_SOURCE_RADIUS_PROP,
            )
        )

    def draw(self, context):
        layout = self.layout
        light_object = context.object

        if light_object.get('ue_light_helper'):
            layout.label(text=strings.LABEL_SOURCE_SAMPLE_EDIT_ITS_PARENT_LIGHT, icon='INFO')
            return

        baked = light_object.get('ue_light_parameters_baked', False)
        if baked:
            layout.label(text=strings.LABEL_BAKED_NATIVE_LIGHT_PROPERTIES_ARE_EDITABLE, icon='INFO')
            layout.prop(light_object.data, 'energy', text=strings.LABEL_POWER)
            if hasattr(light_object.data, 'use_temperature'):
                layout.prop(light_object.data, 'use_temperature')
                layout.prop(light_object.data, 'temperature')
        elif lights.UE_INTENSITY_PROP in light_object:
            from ..formats.ue_map.light_photometry import unit_name
            units = strings.light_unit_label(unit_name(light_object[lights.UE_UNIT_CODE_PROP]))
            _draw_custom_property(layout, light_object, lights.UE_INTENSITY_PROP, strings.LABEL_INTENSITY.format(units=(units)))
            _draw_custom_property(layout, light_object, lights.UE_EXPOSURE_PROP, strings.LABEL_EXPOSURE_MULTIPLIER)
            _draw_custom_property(layout, light_object, lights.UE_EFFICACY_PROP, strings.LABEL_LUMENS_PER_WATT)
            _draw_custom_property(layout, light_object, lights.UE_USE_TEMPERATURE_PROP, strings.LABEL_USE_TEMPERATURE)
            _draw_custom_property(layout, light_object, lights.UE_TEMPERATURE_PROP, strings.LABEL_TEMPERATURE_K)

        layout.separator()

        disable_owner = _draw_custom_property(
            layout,
            light_object,
            DISABLE_CUSTOM_ATTENUATION_PROP,
            strings.LABEL_USE_BLENDER_NATIVE_ATTENUATION,
        )
        use_native = (
            bool(disable_owner[DISABLE_CUSTOM_ATTENUATION_PROP])
            if disable_owner else False
        )

        settings = layout.column()
        settings.enabled = not use_native
        _draw_custom_property(
            settings,
            light_object,
            lights.UE_ATTENUATION_RADIUS_PROP,
            strings.LABEL_ATTENUATION_RADIUS,
        )
        inverse = settings.column()
        inverse.enabled = light_object.data.type != 'AREA'
        inverse_owner = _draw_custom_property(
            inverse,
            light_object,
            lights.UE_INVERSE_SQUARED_FALLOFF_PROP,
            strings.LABEL_USE_INVERSE_SQUARED_FALLOFF,
        )

        exponent = settings.column()
        use_inverse_squared = (
            bool(inverse_owner[lights.UE_INVERSE_SQUARED_FALLOFF_PROP])
            if inverse_owner is not None else True
        )
        exponent.enabled = not use_inverse_squared
        _draw_custom_property(
            exponent,
            light_object,
            lights.UE_LIGHT_FALLOFF_EXPONENT_PROP,
            strings.LABEL_FALLOFF_EXPONENT,
        )
        shape = layout.column()
        if light_object.data.type in {'POINT', 'SPOT'}:
            if baked:
                shape.prop(light_object.data, 'shadow_soft_size', text=strings.LABEL_SOURCE_RADIUS)
                shape.label(text=strings.LABEL_LENGTH_SOFT_RADIUS_EDITS_REQUIRE_APPLY_UE_CONTROLS)
            for prop, label in ((lights.UE_SOURCE_RADIUS_PROP, strings.LABEL_SOURCE_RADIUS),
                                (lights.UE_SOURCE_LENGTH_PROP, strings.LABEL_SOURCE_LENGTH),
                                (lights.UE_SOFT_SOURCE_RADIUS_PROP, strings.LABEL_SOFT_SOURCE_RADIUS)):
                if baked and prop == lights.UE_SOURCE_RADIUS_PROP:
                    continue
                _draw_custom_property(shape, light_object, prop, label)
            if lights.UE_LIGHT_KIND_PROP in light_object:
                shape.operator(OBJECT_OT_sqex_refresh_light_source.bl_idname,
                               text=strings.LABEL_APPLY_UE_CONTROLS if baked else strings.LABEL_REFRESH_SOURCE_SHAPE)
                if not baked:
                    shape.label(text=strings.LABEL_REFRESH_AFTER_ENABLING_LENGTH_OR_SOFT_RADIUS)
        if light_object.data.type == 'SPOT':
            if baked:
                shape.label(text=strings.LABEL_THE_UE_CONE_MASK_ALSO_LIMITS_THE_BEAM)
            _draw_custom_property(shape, light_object, lights.UE_INNER_CONE_PROP, strings.LABEL_INNER_HALF_ANGLE)
            _draw_custom_property(shape, light_object, lights.UE_OUTER_CONE_PROP, strings.LABEL_OUTER_HALF_ANGLE)
        elif light_object.data.type == 'AREA':
            if baked:
                shape.prop(light_object.data, 'size', text=strings.LABEL_SOURCE_WIDTH)
                shape.prop(light_object.data, 'size_y', text=strings.LABEL_SOURCE_HEIGHT)
            for prop, label in ((lights.UE_SOURCE_WIDTH_PROP, strings.LABEL_SOURCE_WIDTH),
                                (lights.UE_SOURCE_HEIGHT_PROP, strings.LABEL_SOURCE_HEIGHT),
                                (lights.UE_BARN_ANGLE_PROP, strings.LABEL_BARN_DOOR_ANGLE),
                                (lights.UE_BARN_LENGTH_PROP, strings.LABEL_BARN_DOOR_LENGTH)):
                if baked and prop in {lights.UE_SOURCE_WIDTH_PROP, lights.UE_SOURCE_HEIGHT_PROP}:
                    label = strings.LABEL_BARN_MASK_WIDTH if prop == lights.UE_SOURCE_WIDTH_PROP else strings.LABEL_BARN_MASK_HEIGHT
                _draw_custom_property(shape, light_object, prop, label)
            status = light_object.data.get('ue_source_texture_status')
            if status:
                shape.label(text=strings.LABEL_SOURCE_TEXTURE + strings.light_texture_status_label(status))
        layout.label(text=strings.LABEL_DISTANCES_USE_BLENDER_UNITS, icon="INFO")
        if context.scene.render.engine != 'CYCLES':
            layout.label(text=strings.LABEL_UE_ATTENUATION_MASKS_REQUIRE_CYCLES, icon="INFO")


CLASSES = (OBJECT_OT_sqex_refresh_light_source, DATA_PT_sqex_ue4_light_attenuation)
