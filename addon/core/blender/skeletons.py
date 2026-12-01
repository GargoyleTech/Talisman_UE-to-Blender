"""Build a Blender armature from package-decoded Skeleton/SkeletalMesh data.

Bone translation/rotation values are UE-space (centimeters, left-handed quaternions),
parent-relative, matching ``FTransform``. See ``ue_bone_transform_to_blender`` below
for the coordinate conversion and why it differs from the one in
``json/map_import.py``.
"""

from __future__ import annotations

from ...language import strings

import json
import math
from typing import Any

import bpy
from mathutils import Matrix, Quaternion, Vector

from ...formats.ue_map.map_import import location_from_relative, rotation_from_relative

MIN_BONE_LENGTH = 0.0005
DEGENERATE_LENGTH = 1.0e-5
DEFAULT_BONE_LENGTH = 0.05
LEAF_LENGTH_RATIO = 0.5

# Scene-unit distance (1 ft) in front of the eyes for the artist-facing limbal controller.
LIMBAL_BONE_NAME = "C_Limbal"
# Non-deforming rigging subtree driven by KineDriver.
KDI_ROOT_BONE_NAME = "C_KDIRoot"
FACE_BASE_BONE_NAME = "C_FaceBase_a"
FACE_BASE_CHILD_WIDGET_NAME = "WGT_Cube"
LIMBAL_DISTANCE = 0.3048
EYE_BONE_NAMES: frozenset[str] = frozenset(("l_eye", "r_eye"))

# Chain successors align with bone +X; accessory children (cloth, armor, props) diverge >= 3 deg.
ALIGNED_CHILD_DEGREES = 5.0
ALIGNED_CHILD_COSINE = math.cos(math.radians(ALIGNED_CHILD_DEGREES))

# Display-length caps by case-insensitive bone suffix (longest suffix first).
BONE_LENGTH_CLAMPS: tuple[tuple[str, float], ...] = (
    ("Kdi", 0.02),
)

# Driver-translated helper suffixes that must never be locked via use_connect.
NEVER_CONNECT_SUFFIXES: tuple[str, ...] = ("Kdi", "Spo")

CONNECT_DISTANCE_THRESHOLD = 0.0001

# Rotates +X-forward UE skeletons -90 deg about Z to face Blender's -Y.
Y_FORWARD_ROTATION = Matrix.Rotation(math.radians(-90.0), 4, "Z")

# Stored on armatures so animation/KDI importers can read the build convention without UI imports.
FACE_FORWARD_UNREAL = "UNREAL"
FACE_FORWARD_BLENDER = "BLENDER"
FACE_FORWARD_PROPERTY = "sqex_face_forward"
AXIS_ORDER_UNREAL = "UNREAL"
AXIS_ORDER_BLENDER = "BLENDER"
AXIS_ORDER_PROPERTY = "sqex_axis_order"
# Distinguishes legacy UNREAL rigs (which had X-to-Y display roll) from preserved source-axis rigs.
BONE_AXIS_FRAME_PROPERTY = "sqex_bone_axis_frame"
BONE_AXIS_FRAME_SOURCE = "SOURCE"
BONE_AXIS_FRAME_BLENDER = "BLENDER"


def preserves_source_bone_axes(armature_obj: Any) -> bool:
    if armature_obj is None:
        return False
    return armature_obj.get(
        BONE_AXIS_FRAME_PROPERTY, armature_obj.data.get(BONE_AXIS_FRAME_PROPERTY)
    ) == BONE_AXIS_FRAME_SOURCE


def armature_face_forward(armature_obj: Any) -> str:
    """Read the rig's forward axis, defaulting legacy map rigs to UE forward."""
    return armature_obj.get(
        FACE_FORWARD_PROPERTY, armature_obj.data.get(FACE_FORWARD_PROPERTY, FACE_FORWARD_UNREAL)
    )


def apply_naive_ik(armature_obj: bpy.types.Object) -> tuple[int, int]:
    """Compatibility entry point for the optional target-and-pole IK generator."""
    from .ik_rig import generate_limb_ik
    return generate_limb_ik(armature_obj)


def max_length_for_bone(bone_name: str) -> float | None:
    """Return the display-length cap for this bone, or None if it is unclamped."""
    lowered = bone_name.casefold()
    for suffix, limit in BONE_LENGTH_CLAMPS:
        if lowered.endswith(suffix.casefold()):
            return limit
    return None


def allows_connect(bone_name: str) -> bool:
    """Whether this bone may ever be switched into Blender's "connected" mode."""
    lowered = bone_name.casefold()
    return not any(lowered.endswith(suffix.casefold()) for suffix in NEVER_CONNECT_SUFFIXES)


def ue_bone_transform_to_blender(
        translation: tuple[float, float, float],
        rotation: tuple[float, float, float, float],
        scale_factor: float,
        bone_scale: tuple[float, float, float] | None = None,
) -> Matrix:
    """Convert one parent-relative UE bone FTransform to a Blender matrix.

    Mirror M = diag(1, -1, 1) via similarity M T M^-1 negates Y on translation and
    maps UE (X, Y, Z, W) to Blender (W, -X, Y, -Z). Differs from map_import's
    rotation_from_quaternion (which negates Y and Z) on non-yaw 3D rotations.
    """
    tx, ty, tz = translation
    rx, ry, rz, rw = rotation
    location = Vector((tx * scale_factor, -ty * scale_factor, tz * scale_factor))
    orientation = Quaternion((rw, -rx, ry, -rz))
    orientation.normalize()
    result = Matrix.Translation(location) @ orientation.to_matrix().to_4x4()
    if bone_scale is not None:
        result = result @ Matrix.Diagonal((*bone_scale, 1.0))
    return result


def _bones_from_gargoyle(data: dict[str, Any]) -> list[dict[str, Any]]:
    bones = []
    for bone in data.get("bones") or []:
        translation = bone.get("translation") or (0.0, 0.0, 0.0)
        rotation = bone.get("rotation") or (0.0, 0.0, 0.0, 1.0)
        bones.append({
            "name": bone["name"],
            "parent_index": int(bone.get("parentIndex", -1)),
            "translation": tuple(translation),
            "rotation": tuple(rotation),
            "scale": tuple(bone.get("scale") or (1.0, 1.0, 1.0)),
        })
    return bones


def build_armature_from_bones(
        context: Any,
        name: str,
        bones: list[dict[str, Any]],
        sockets: list[dict[str, Any]] | None = None,
        scale_factor: float = 0.01,
        connect_bones: bool = False,
        create_socket_empties: bool = True,
        create_socket_bones: bool = False,
        setup_naive_ik: bool = False,
        face_y_forward: bool = False,
        create_limbal_bone: bool = False,
        preserve_ue_axis_order: bool = False,
        game_features: bool = True,
        preserve_socket_axes: bool = False,
) -> bpy.types.Object:
    """Create an armature object from parent-ordered UE `bones` and optional `sockets`.

    Derives cosmetic bone lengths from child offsets; ``preserve_ue_axis_order``
    keeps UE local +X/+Y/+Z intact instead of reorienting +Y down the bone chain.
    ``connect_bones`` snaps heads within ``CONNECT_DISTANCE_THRESHOLD`` (excluding
    KDI/Spo helpers). ``face_y_forward`` rotates root bones -90 deg about Z.
    """

    if not bones:
        raise ValueError(strings.MESSAGE_NO_BONES_TO_IMPORT)

    armature_data = bpy.data.armatures.new(f"{name}_Skeleton")
    armature_obj = bpy.data.objects.new(name, armature_data)
    context.collection.objects.link(armature_obj)
    for obj in context.selected_objects:
        obj.select_set(False)
    context.view_layer.objects.active = armature_obj
    armature_obj.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    try:
        armature_space = _build_edit_bones(
            armature_data, bones, scale_factor, connect_bones, face_y_forward,
            preserve_ue_axis_order, game_features,
        )
        socket_bone_names = (
            _build_socket_edit_bones(
                armature_data, sockets, bones, armature_space, scale_factor,
                preserve_ue_axis_order=preserve_ue_axis_order or preserve_socket_axes,
            )
            if sockets and create_socket_bones
            else {}
        )
        limbal_created = (
            _build_limbal_edit_bone(armature_data, bones, face_y_forward)
            if create_limbal_bone
            else False
        )
    except Exception:
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.data.objects.remove(armature_obj)
        bpy.data.armatures.remove(armature_data)
        raise
    bpy.ops.object.mode_set(mode="OBJECT")

    # Baked into rest matrices; animation/KDI imports need the original convention.
    armature_obj[AXIS_ORDER_PROPERTY] = (
        AXIS_ORDER_UNREAL if preserve_ue_axis_order else AXIS_ORDER_BLENDER
    )
    for target in (armature_obj, armature_data):
        target[FACE_FORWARD_PROPERTY] = FACE_FORWARD_BLENDER if face_y_forward else FACE_FORWARD_UNREAL
        target[BONE_AXIS_FRAME_PROPERTY] = (
            BONE_AXIS_FRAME_SOURCE if preserve_ue_axis_order else BONE_AXIS_FRAME_BLENDER
        )
    armature_obj["ue_import_scale"] = scale_factor

    if limbal_created:
        _add_limbal_face_constraint(context, armature_obj)
        _assign_face_base_child_custom_shapes(context, armature_obj)

    if sockets:
        armature_obj["sqex_sockets"] = json.dumps(sockets, ensure_ascii=False)
        if socket_bone_names:
            _finalize_socket_bones(armature_obj, socket_bone_names)
        if create_socket_empties and not socket_bone_names:
            _create_socket_empties(
                armature_obj, sockets, bones, armature_space, scale_factor
            )

    if setup_naive_ik:
        apply_naive_ik(armature_obj)

    return armature_obj


def _build_limbal_edit_bone(
        armature_data: Any,
        bones: list[dict[str, Any]],
        face_y_forward: bool,
) -> bool:
    """Add ``C_Limbal`` at eye height in front of the character, centered horizontally."""
    edit_bones = armature_data.edit_bones
    if edit_bones.get(LIMBAL_BONE_NAME) is not None:
        return False

    eye_name = next(
        (str(bone.get("name", "")) for bone in bones
         if str(bone.get("name", "")).casefold() in EYE_BONE_NAMES),
        None,
    )
    eye_bone = edit_bones.get(eye_name) if eye_name else None
    if eye_bone is None:
        return False

    # Center horizontally on the character's forward axis (-Y if face_y_forward, else +X).
    if face_y_forward:
        head = Vector((0.0, eye_bone.head.y - LIMBAL_DISTANCE, eye_bone.head.z))
        forward = Vector((0.0, -1.0, 0.0))
    else:
        head = Vector((eye_bone.head.x + LIMBAL_DISTANCE, 0.0, eye_bone.head.z))
        forward = Vector((1.0, 0.0, 0.0))

    limbal = edit_bones.new(LIMBAL_BONE_NAME)
    limbal.head = head
    limbal.tail = head + forward * DEFAULT_BONE_LENGTH
    limbal.use_deform = False
    return True


def _add_limbal_face_constraint(context: Any, armature_obj: bpy.types.Object) -> bool:
    """Have the unparented ``C_Limbal`` follow ``C_FaceBase_a`` by default."""
    limbal = armature_obj.pose.bones.get(LIMBAL_BONE_NAME)
    face_base = armature_obj.pose.bones.get(FACE_BASE_BONE_NAME)
    if limbal is None or face_base is None:
        return False

    constraint = limbal.constraints.new(type="CHILD_OF")
    constraint.name = f"Child Of {FACE_BASE_BONE_NAME}"
    constraint.target = armature_obj
    constraint.subtarget = FACE_BASE_BONE_NAME
    constraint.target_space = "WORLD"
    constraint.owner_space = "WORLD"
    context.view_layer.update()
    constraint.inverse_matrix = (
        armature_obj.matrix_world @ face_base.matrix
    ).inverted()
    return True


def _assign_face_base_child_custom_shapes(context: Any, armature_obj: bpy.types.Object) -> int:
    """Set up widget display and collection membership for face-base children."""
    armature_data = armature_obj.data
    face_base = armature_data.bones.get(FACE_BASE_BONE_NAME)
    if face_base is None or not face_base.children:
        return 0
    face_collection = armature_data.collections.get("Face")
    if face_collection is None:
        face_collection = armature_data.collections.new("Face")

    shape = bpy.data.objects.get(FACE_BASE_CHILD_WIDGET_NAME)
    if shape is None:
        mesh = bpy.data.meshes.new(f"{FACE_BASE_CHILD_WIDGET_NAME}Mesh")
        vertices = [
            (-1.0, -1.0, -1.0), (1.0, -1.0, -1.0), (1.0, 1.0, -1.0), (-1.0, 1.0, -1.0),
            (-1.0, -1.0, 1.0), (1.0, -1.0, 1.0), (1.0, 1.0, 1.0), (-1.0, 1.0, 1.0),
        ]
        faces = [
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
        ]
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        shape = bpy.data.objects.new(FACE_BASE_CHILD_WIDGET_NAME, mesh)
        context.collection.objects.link(shape)
    shape.display_type = "WIRE"
    shape.hide_render = True
    shape.hide_set(True)
    for child in face_base.children:
        if face_collection not in list(child.collections):
            face_collection.assign(child)
        child.show_wire = True
        pose_bone = armature_obj.pose.bones.get(child.name)
        if pose_bone is None:
            continue
        pose_bone.custom_shape = shape
        pose_bone.use_custom_shape_bone_size = False
        pose_bone.custom_shape_scale_xyz = (0.008, 0.003, 0.003)
    return len(face_base.children)


def _socket_local_matrix(socket: dict[str, Any], scale_factor: float) -> Matrix:
    """Convert one socket's bone-relative UE offset (quaternion or Rotator) to Blender."""
    if "translation" in socket or "rotation" in socket:
        return ue_bone_transform_to_blender(
            tuple(socket.get("translation") or (0.0, 0.0, 0.0)),
            tuple(socket.get("rotation") or (0.0, 0.0, 0.0, 1.0)),
            scale_factor,
        )

    location = location_from_relative(socket.get("relativeLocation") or {}, scale_factor)
    rotation = rotation_from_relative(socket.get("relativeRotation") or {})
    return Matrix.Translation(location) @ rotation.to_matrix().to_4x4()


def _create_socket_empties(
        armature_obj: bpy.types.Object,
        sockets: list[dict[str, Any]],
        bones: list[dict[str, Any]],
        armature_space: list[Matrix],
        scale_factor: float,
) -> int:
    """Create bone-parented Empties for sockets in Object mode.

    Composes offsets in ``armature_space`` (UE-converted axes) before rebasing
    onto Blender's displayed bone frame.
    """
    bone_index_by_name = {bone["name"]: index for index, bone in enumerate(bones)}
    collection = armature_obj.users_collection[0] if armature_obj.users_collection else None
    created = 0

    for socket in sockets:
        socket_name = socket.get("name")
        bone_name = socket.get("boneName")
        if not socket_name or not bone_name:
            continue
        bone_index = bone_index_by_name.get(bone_name)
        bone = armature_obj.data.bones.get(bone_name)
        if bone_index is None or bone is None:
            print(f"[Talisman Skeleton] Socket '{socket_name}': bone '{bone_name}' not found; skipped.")
            continue

        socket_matrix = armature_space[bone_index] @ _socket_local_matrix(socket, scale_factor)

        empty = bpy.data.objects.new(f"{armature_obj.name}_{socket_name}", None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.02
        empty["sqex_socket_bone"] = bone_name
        if collection is not None:
            collection.objects.link(empty)

        # Blender parents to a bone's tail (+Y); undo that offset so matrix_basis stays readable.
        parent_frame = bone.matrix_local @ Matrix.Translation((0.0, bone.length, 0.0))
        empty.parent = armature_obj
        empty.parent_type = "BONE"
        empty.parent_bone = bone_name
        empty.matrix_parent_inverse = Matrix.Identity(4)
        empty.matrix_basis = parent_frame.inverted() @ socket_matrix
        created += 1

    return created


def _build_socket_edit_bones(
        armature_data: bpy.types.Armature,
        sockets: list[dict[str, Any]],
        bones: list[dict[str, Any]],
        armature_space: list[Matrix],
        scale_factor: float,
        preserve_ue_axis_order: bool = False,
) -> dict[str, str]:
    """Add one non-deforming edit bone at each socket transform.

    Compose the socket in the source skeleton's frame. Map attachments use
    these authored axes, while standalone rigs can use the bone display axes.
    """
    bone_index_by_name = {bone["name"]: index for index, bone in enumerate(bones)}
    edit_bones = armature_data.edit_bones
    socket_bone_names: dict[str, str] = {}
    for socket in sockets:
        socket_name = socket.get("name")
        parent_name = socket.get("boneName")
        parent_index = bone_index_by_name.get(parent_name)
        parent_bone = edit_bones.get(parent_name) if parent_name else None
        if not socket_name or parent_index is None or parent_bone is None:
            print(f"[Talisman Skeleton] Socket '{socket_name}': bone '{parent_name}' not found; skipped.")
            continue

        socket_matrix = armature_space[parent_index] @ _socket_local_matrix(socket, scale_factor)
        socket_bone = edit_bones.new(socket_name)
        socket_bone.parent = parent_bone
        socket_bone.use_connect = False
        basis = socket_matrix.to_3x3()
        head = socket_matrix.translation
        socket_bone.head = head
        if preserve_ue_axis_order:
            aim = (basis @ Vector((0.0, 1.0, 0.0))).normalized()
            socket_bone.tail = head + aim * DEFAULT_BONE_LENGTH
            socket_bone.align_roll(basis @ Vector((0.0, 0.0, 1.0)))
        else:
            aim = (basis @ Vector((1.0, 0.0, 0.0))).normalized()
            socket_bone.tail = head + aim * DEFAULT_BONE_LENGTH
            socket_bone.align_roll(basis @ Vector((0.0, 0.0, 1.0)))
            socket_bone.roll += math.pi * 0.5
        socket_bone_names[socket_name] = socket_bone.name
    return socket_bone_names


def _finalize_socket_bones(
        armature_obj: bpy.types.Object,
        socket_bone_names: dict[str, str],
) -> None:
    """Move socket bones into a hidden collection and ensure they never deform."""
    armature_data = armature_obj.data
    socket_collection = armature_data.collections.get("Sockets")
    if socket_collection is None:
        socket_collection = armature_data.collections.new("Sockets")
    for socket_bone_name in socket_bone_names.values():
        bone = armature_data.bones.get(socket_bone_name)
        if bone is None:
            continue
        bone.use_deform = False
        for collection in list(bone.collections):
            collection.unassign(bone)
        socket_collection.assign(bone)
    socket_collection.is_visible = False


def _build_edit_bones(
        armature_data: Any,
        bones: list[dict[str, Any]],
        scale_factor: float,
        connect_bones: bool,
        face_y_forward: bool = False,
        preserve_ue_axis_order: bool = False,
        game_features: bool = True,
) -> list[Matrix]:
    """Populate an armature's edit bones. Must be called in Edit mode.

    Returns each bone's armature-space bind matrix in UE-converted axes (before
    the display-frame aim/roll applied to the edit bones), which socket placement
    needs in order to compose bone-relative UE offsets correctly.
    """
    edit_bones = armature_data.edit_bones
    created = []
    for bone in bones:
        edit_bone = edit_bones.new(bone["name"])
        edit_bone.head = (0.0, 0.0, 0.0)
        edit_bone.tail = (0.0, DEFAULT_BONE_LENGTH, 0.0)
        created.append(edit_bone)

    armature_space: list[Matrix] = [Matrix.Identity(4)] * len(bones)
    children_of: dict[int, list[int]] = {}
    for index, bone in enumerate(bones):
        local_matrix = ue_bone_transform_to_blender(
            bone["translation"], bone["rotation"], scale_factor,
            bone.get("scale") if not game_features else None,
        )
        parent_index = bone["parent_index"]
        if parent_index is not None and 0 <= parent_index < index:
            armature_space[index] = armature_space[parent_index] @ local_matrix
            created[index].parent = created[parent_index]
            children_of.setdefault(parent_index, []).append(index)
        else:
            # Introduce -Y-forward only on root bones; descendants inherit via parent composition.
            armature_space[index] = Y_FORWARD_ROTATION @ local_matrix if face_y_forward else local_matrix
        created[index].matrix = armature_space[index]

    bone_length: dict[int, float] = {}
    for index, edit_bone in enumerate(created):
        basis = armature_space[index].to_3x3()
        head = armature_space[index].translation
        aim = (basis @ Vector((1.0, 0.0, 0.0))).normalized()

        # Longest aligned child skips intermediate helper bones (e.g. _Spo) along +X.
        aligned: list[float] = []
        offset: list[float] = []
        for child in children_of.get(index, ()):
            delta = armature_space[child].translation - head
            distance = delta.length
            if distance < DEGENERATE_LENGTH:
                continue
            if delta.normalized().dot(aim) >= ALIGNED_CHILD_COSINE:
                aligned.append(distance)
            else:
                offset.append(distance)

        if aligned:
            length = max(aligned)
        elif offset:
            length = min(offset)
        else:
            parent_index = bones[index]["parent_index"]
            length = bone_length.get(parent_index, DEFAULT_BONE_LENGTH) * LEAF_LENGTH_RATIO
        cap = max_length_for_bone(bones[index]["name"]) if game_features else None
        if cap is not None:
            length = min(length, cap)
        length = max(length, MIN_BONE_LENGTH)
        bone_length[index] = length

        # UE chains follow local +X while Blender draws along +Y.
        if preserve_ue_axis_order:
            # Construct Y/Z explicitly; setting .matrix loses roll near -Y.
            source_y = (basis @ Vector((0.0, 1.0, 0.0))).normalized()
            edit_bone.tail = head + source_y * length
            edit_bone.align_roll(basis @ Vector((0.0, 0.0, 1.0)))
        else:
            edit_bone.tail = head + aim * length
            edit_bone.align_roll(basis @ Vector((0.0, 0.0, 1.0)))
            edit_bone.roll += math.pi * 0.5

        if connect_bones and edit_bone.parent is not None and (not game_features or allows_connect(bones[index]["name"])):
            # Move parent tail first so use_connect does not shift the child's head.
            if (head - edit_bone.parent.tail).length <= CONNECT_DISTANCE_THRESHOLD:
                edit_bone.parent.tail = head
                edit_bone.use_connect = True

    if game_features:
        _disable_kdi_root_deform(bones, created, children_of)

    return armature_space


def _disable_kdi_root_deform(
        bones: list[dict[str, Any]],
        created: list[Any],
        children_of: dict[int, list[int]],
) -> None:
    """Disable Deform on ``C_KDIRoot`` and its descendants."""
    root_index = next(
        (index for index, bone in enumerate(bones) if bone["name"] == KDI_ROOT_BONE_NAME),
        None,
    )
    if root_index is None:
        return

    stack = [root_index]
    while stack:
        index = stack.pop()
        created[index].use_deform = False
        stack.extend(children_of.get(index, ()))
