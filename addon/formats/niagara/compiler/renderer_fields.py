"""Compile a bound SM5 Niagara particle shader to a Blender emitter.

The shader supplies particle arithmetic and control flow. A binding document
supplies the independently recovered CPU schedule, runtime values, and renderer.
"""


import math
from .gpu_recipe import assign, attribute
from .lower_float import LoweringError, operation


def _renderer_fields(renderers, lane_names, *, sprite_rotation_degrees=False):
    attrs, expressions, normalized = {}, [], []

    def lanes(name, axes):
        result = [lane_names.get(name + "." + axis) for axis in axes]
        if any(value is None for value in result):
            raise LoweringError(f"Missing renderer components for {name}")
        return [attribute(value) for value in result]

    def write(name, kind, value):
        if name != "position":
            attrs[name] = kind
        expressions.append(assign(name, value))

    for index, bindings in enumerate(renderers):
        renderer = dict(bindings)
        prefix = "niagara_" if len(renderers) == 1 else f"niagara_renderer_{index}_"
        source = renderer.pop("position", None)
        default_pos = renderer.pop("default_position", None)
        if source is None and default_pos is None:
            raise LoweringError("Specify the renderer's cooked Position binding")
        target = "position" if len(renderers) == 1 else prefix + "position"
        if source is not None:
            values = [operation("mul", value, factor)
                      for value, factor in zip(lanes(source, "xyz"), (0.01, -0.01, 0.01))]
        else:
            values = [float(v) for v in default_pos]
        write(target, "FLOAT_VECTOR", operation("combine", *values))
        if target != "position":
            renderer["position_attribute"] = target

        for selector in ("visibility", "mesh_index"):
            selection = renderer.pop(selector, None)
            if selection is not None:
                tag = lane_names.get(selection["attribute"])
                if tag is None or type(selection["value"]) is not int:
                    raise LoweringError(f"Renderer {selector} needs a cooked integer tag and comparison value")
                renderer.update({selector + "_attribute": tag, selector + "_value": selection["value"]})

        source = renderer.pop("color", None)
        if source is not None:
            target = prefix + "bound_color"
            write(target, "FLOAT_COLOR", operation("combine_color", *lanes(source, "rgba")))
            renderer["color_attribute"] = target

        source = renderer.pop("size", None)
        default_size = renderer.pop("default_sprite_size_cm", None)
        if source is not None or default_size is not None:
            target = prefix + "sprite_size"
            values = (lanes(source, "xy") if source is not None else default_size)
            values = [operation("mul", value, 0.01) for value in values]
            write(target, "FLOAT_VECTOR", operation("combine", *values, 1.0))
            renderer["size_attribute"] = target

        for name, values in renderer.pop("material_uniforms", {}).items():
            if not name.startswith("niagara_material_"):
                raise LoweringError("Invalid renderer material attribute name")
            if name in attrs:
                raise LoweringError(f"Duplicate renderer material attribute {name}")
            if len(values) == 4:
                write(name, "FLOAT_COLOR", operation("combine_color", *values))
            elif len(values) == 3:
                write(name, "FLOAT_VECTOR", operation("combine", *values))
            elif len(values) == 2:
                write(name, "FLOAT_VECTOR", operation("combine", values[0], values[1], 0.0))
            elif len(values) == 1:
                write(name, "FLOAT", values[0])
            else:
                raise LoweringError("Unsupported renderer material parameter width")

        for role in ("alignment_velocity", "facing_vector"):
            source = renderer.pop(role, None)
            if source is None:
                continue
            target = prefix + role
            values = [operation("mul", value, factor)
                      for value, factor in zip(lanes(source, "xyz"), (1.0, -1.0, 1.0))]
            write(target, "FLOAT_VECTOR", operation("combine", *values))
            renderer[role + "_attribute"] = target

        source = renderer.pop("uv_scale", None)
        if source is not None:
            target = prefix + "uv_scale"
            write(target, "FLOAT_VECTOR", operation("combine", *lanes(source, "xy"), 1.0))
            renderer["uv_scale_attribute"] = target

        particle_parameters = {}
        for slot, source in renderer.pop("material_parameters", {}).items():
            axes = 'xyz' if renderer['kind'] == 'mesh' and slot == '0' else 'xyzw'
            names = [f"{prefix}material_parameter_{slot}_{axis}" for axis in axes]
            for name, value in zip(names, lanes(source, axes), strict=True):
                write(name, "FLOAT", value)
            particle_parameters[slot] = names
        if renderer['kind'] in {'mesh', 'sprite'} and particle_parameters:
            renderer['particle_parameters'] = particle_parameters

        default_subimage = renderer.pop("subimage_default", None)
        if default_subimage is not None:
            if default_subimage != 0.0 or "subimage" in renderer:
                raise LoweringError("Unsupported default sprite subimage")
            target = prefix + "subimage"
            write(target, "FLOAT", 0.0)
            renderer["subimage_attribute"] = target

        for role, factor in (("subimage", 1.0), ("camera_offset", 0.01)):
            source = renderer.pop(role, None)
            if source is None:
                continue
            if source not in lane_names:
                raise LoweringError(f"Missing renderer {role} data for {source}")
            target = prefix + role
            write(target, "FLOAT", operation("mul", attribute(lane_names[source]), factor))
            renderer[role + "_attribute"] = target

        source = renderer.pop("rotation", None)
        static_rotation = renderer.pop("mesh_rotation", None)
        if source or static_rotation:
            target = prefix + "rotation"
            if renderer["kind"] == "sprite":
                if source not in lane_names:
                    raise LoweringError(f"Missing sprite rotation {source}")
                # Unreal's sprite vertex factory converts cooked degrees to radians.
                # Y reflection and the downward V tangent reverse the spin.
                from_degrees = sprite_rotation_degrees or renderer.get("facing") == "custom"
                scale = -math.pi / 180.0 if from_degrees else -1.0
                write(target, "FLOAT", operation("mul", attribute(lane_names[source]), scale))
            else:
                if static_rotation is not None:
                    if not isinstance(static_rotation, list) or len(static_rotation) != 3:
                        raise LoweringError("Mesh renderer rotation must have three components")
                    # UE4 FRotator(Pitch, Yaw, Roll) -> FQuat (exact FRotator::Quaternion formula)
                    hp, hy, hr = (math.radians(float(a)) * 0.5 for a in static_rotation)
                    sp, cp = math.sin(hp), math.cos(hp)
                    sy, cy = math.sin(hy), math.cos(hy)
                    sr, cr = math.sin(hr), math.cos(hr)
                    qx = cr * sp * sy - sr * cp * cy
                    qy = -cr * sp * cy - sr * cp * sy
                    qz = cr * cp * sy - sr * sp * cy
                    qw = cr * cp * cy + sr * sp * sy
                if source:
                    px, py, pz, pw = lanes(source, "xyzw")
                    if static_rotation is not None:
                        def _add4(a, b, c, d):
                            return operation("add", operation("add", a, b), operation("add", c, d))
                        x = _add4(operation("mul", pw, qx), operation("mul", px, qw),
                                  operation("mul", py, qz), operation("mul", pz, -qy))
                        y = _add4(operation("mul", pw, qy), operation("mul", px, -qz),
                                  operation("mul", py, qw), operation("mul", pz, qx))
                        z = _add4(operation("mul", pw, qz), operation("mul", px, qy),
                                  operation("mul", py, -qx), operation("mul", pz, qw))
                        w = _add4(operation("mul", pw, qw), operation("mul", px, -qx),
                                  operation("mul", py, -qy), operation("mul", pz, -qz))
                    else:
                        x, y, z, w = px, py, pz, pw
                    write(target, "FLOAT_VECTOR", operation("quat_euler", operation("mul", x, -1.0),
                                                            y, operation("mul", z, -1.0), w))
                else:
                    write(target, "FLOAT_VECTOR", operation("quat_euler", -qx, qy, -qz, qw))
            renderer["rotation_attribute"] = target

        source = renderer.pop("scale", None)
        static_scale = renderer.pop("mesh_scale", None)
        pivot = renderer.pop("mesh_pivot", None)
        if pivot is not None:
            if not isinstance(pivot, list) or len(pivot) != 3:
                raise LoweringError("Mesh pivot must have three components")
            particle_scale = lanes(source, "xyz") if source else [1.0, 1.0, 1.0]
            target = prefix + "mesh_pivot"
            write(target, "FLOAT_VECTOR", operation("combine", *(
                operation("mul", value, factor) for value, factor in zip(particle_scale, pivot, strict=True))))
            renderer["mesh_pivot_attribute"] = target
        if source or static_scale:
            static_scale = static_scale or [1.0, 1.0, 1.0]
            if not isinstance(static_scale, list) or len(static_scale) != 3:
                raise LoweringError("Mesh renderer scale must have three components")
            target = prefix + "scale"
            if source:
                static_scale = [operation("mul", value, factor)
                                for value, factor in zip(lanes(source, "xyz"), static_scale)]
            write(target, "FLOAT_VECTOR", operation("combine", *static_scale))
            renderer["scale_attribute"] = target
        normalized.append(renderer)

    for source, target in (("MaterialRandom", "niagara_material_random"), ("NormalizedAge", "niagara_normalized_age"),
                           ("Age", "age"), ("Lifetime", "lifetime"), ("Color.a", "niagara_alpha")):
        if source in lane_names:
            write(target, "FLOAT", attribute(lane_names[source]))
    if all("Color." + axis in lane_names for axis in "rgb"):
        write("niagara_color", "FLOAT_VECTOR", operation("combine", *lanes("Color", "rgb")))
    if any(renderer.get("realize_instances") for renderer in normalized):
        # The material reads these from the sprite vertices. Stock Niagara
        # supplies opaque white when the particle has no color binding.
        if "niagara_color" not in attrs:
            write("niagara_color", "FLOAT_VECTOR", [1.0, 1.0, 1.0])
        if "niagara_alpha" not in attrs:
            write("niagara_alpha", "FLOAT", 1.0)
    return normalized, attrs, expressions
