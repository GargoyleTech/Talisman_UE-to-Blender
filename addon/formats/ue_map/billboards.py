"""Unlit Unreal sprites with an explicit, user-assigned camera orientation."""

from ...language import strings

import json

import bpy

from ...core.blender.import_cache import find_datablock, remember_datablock
from .decals import reference_path
from .lights import apply_component_visibility, bool_or_default, float_or_default


def _material(image, cutoff, session):
    # Use the actual loaded image identity: different game/texture quality
    # sessions must never reuse a material bound to another image.
    key = (image.name, cutoff)
    material = find_datablock("materials", "billboard-material", key,
        lambda m: (m.get("ue_billboard_image"), m.get("ue_billboard_cutoff")), session)
    if material is not None:
        return material
    material = bpy.data.materials.new(image.name + "_Billboard")
    material["ue_billboard_image"] = image.name
    material["ue_billboard_cutoff"] = cutoff
    if bpy.app.version < (5, 0, 0):
        material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.extension = "REPEAT"
    emission = nodes.new("ShaderNodeEmission")
    links.new(texture.outputs["Color"], emission.inputs["Color"])
    # UE discards alpha strictly below the reference, including when the
    # reference is explicitly zero. The surviving pixels are fully opaque.
    masked = nodes.new("ShaderNodeMath")
    masked.operation = "LESS_THAN"
    masked.inputs[1].default_value = cutoff
    links.new(texture.outputs["Alpha"], masked.inputs[0])
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(masked.outputs[0], mix.inputs[0])
    links.new(emission.outputs[0], mix.inputs[1])
    links.new(transparent.outputs[0], mix.inputs[2])
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(mix.outputs[0], output.inputs["Surface"])
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = "DITHERED"
    elif hasattr(material, "blend_method"):
        material.blend_method = "HASHED"
    material.use_backface_culling = False
    remember_datablock("materials", material, session)
    return material


def _bind_sprite(sprite, root, absolute_scale):
    # Constraint links keep the visual independent of parent shear and mirrored
    # axes. Unreal uses a positive uniform maximum-axis scale for its sprite.
    location = sprite.constraints.new("COPY_LOCATION")
    location.name = "Billboard component position"
    location.target = root
    orientation = sprite.constraints.new("COPY_ROTATION")
    orientation.name = "Billboard initial component orientation"
    orientation.target = root
    camera = sprite.constraints.new("COPY_ROTATION")
    camera.name = "Billboard — assign camera"
    camera.owner_space = camera.target_space = "WORLD"
    camera.mix_mode = "REPLACE"
    for axis in range(3):
        driver = sprite.driver_add("scale", axis).driver
        for name, channel in zip(("sx", "sy", "sz"), ("SCALE_X", "SCALE_Y", "SCALE_Z")):
            variable = driver.variables.new()
            variable.name = name
            variable.type = "TRANSFORMS"
            target = variable.targets[0]
            target.id = root
            target.transform_type = channel
            target.transform_space = "TRANSFORM_SPACE" if absolute_scale else "WORLD_SPACE"
        driver.expression = "max(abs(sx), abs(sy), abs(sz))"
    root["ue_billboard_sprite"] = sprite
    sprite["ue_billboard_component"] = root


def create_billboard(name, props, collection, location_scale=0.01, texture_loader=None):
    """Return the attachment root and optional sprite (one logical component)."""
    props = {"bHiddenInGame": True, "bAbsoluteScale": True, **props}
    root = bpy.data.objects.new(name, None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = abs(location_scale) * 25
    collection.objects.link(root)
    root["ue_billboard"] = True
    path = reference_path(props.get("Sprite"))
    root["ue_billboard_texture"] = path
    root["ue_billboard_settings"] = json.dumps({k: props[k] for k in (
        "U", "V", "UL", "VL", "OpacityMaskRefVal", "ScreenSize", "bIsScreenSizeScaled",
        "bUseInEditorScaling", "SpriteInfo", "bIsEditorOnly", "bAbsoluteScale") if k in props})
    root["ue_billboard_screen_size_scaled"] = bool_or_default(props.get("bIsScreenSizeScaled"), False)
    root["ue_billboard_screen_size"] = float_or_default(props.get("ScreenSize"), 0.0025)
    apply_component_visibility(root, props)
    image = None
    status = strings.MESSAGE_ASSET_SPRITE_MISSING
    if path:
        try:
            image = texture_loader(path) if texture_loader is not None else None
            status = strings.MESSAGE_ASSET_TEXTURED if image is not None else strings.MESSAGE_ASSET_SPRITE_UNAVAILABLE
        except Exception as exc:
            status = strings.MESSAGE_ASSET_SPRITE_ERROR.format(error=exc)
    root["ue_billboard_status"] = status
    if image is None:
        # No invented visible geometry for editor resources absent from a cook.
        root.name = name + " [Billboard: texture unavailable]"
        return root, None
    width = max(1., float_or_default(props.get("SpriteWidth"),
        image.get("ue_texture_source_width", image.size[0])))
    height = max(1., float_or_default(props.get("SpriteHeight"),
        image.get("ue_texture_source_height", image.size[1])))
    u, v = (float_or_default(props.get(k), 0.) for k in ("U", "V"))
    ul, vl = (float_or_default(props.get(k), 0.) for k in ("UL", "VL"))
    ul = width if ul == 0 else ul
    vl = height if vl == 0 else vl
    # UE DrawSprite receives half extents of 0.25 * the cropped pixel span.
    x, y = ul * 0.25 * location_scale, vl * 0.25 * location_scale
    mesh = bpy.data.meshes.new(name + " Sprite")
    mesh.from_pydata([(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name="UVMap")
    coords = [(u / width, 1 - (v + vl) / height), ((u + ul) / width, 1 - (v + vl) / height),
              ((u + ul) / width, 1 - v / height), (u / width, 1 - v / height)]
    for loop in mesh.loops:
        uv.data[loop.index].uv = coords[loop.vertex_index]
    sprite = bpy.data.objects.new(name + " Sprite", mesh)
    collection.objects.link(sprite)
    sprite["ue_billboard_visual"] = True
    sprite["ue_receives_decals"] = False
    cutoff = float_or_default(props.get("OpacityMaskRefVal"), 0.3333)
    mesh.materials.append(_material(image, cutoff, texture_loader))
    apply_component_visibility(sprite, props)
    _bind_sprite(sprite, root, bool_or_default(props.get("bAbsoluteScale"), True))
    return root, sprite
