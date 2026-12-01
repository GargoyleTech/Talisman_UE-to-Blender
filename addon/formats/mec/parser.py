"""
parser.py
Binary reader, UE4 property skipper, import hash table, and scene builder.

Sections
--------
1. BinReader         - little-endian byte-buffer reader with UE4 helpers
2. skip_properties   - advance past a UE4 tagged property list
3. Export layout     - seek_group_array, decode_tangent_frame
4. Hash table        - build_import_hash_table, import_ref_to_hash
5. Scene builder     - build_objects_from_component

Naming
------
Local names follow Square Enix's own, recovered from shader symbols in a
RenderDoc capture of the running game. Massive Environment is a GPU-driven
meshlet renderer: culling runs in compute, and geometry is drawn by mesh shaders
via ExecuteIndirect with DISPATCH_MESH. Nothing goes through the input assembler,
so the mesh shader pulls every stream itself from bindless SRV arrays:

    ControlPointsSRVs        space1   StructuredBuffer<FMassiveEnvironmentControlPoint>
    PrimitiveInfosSRVs       space2   StructuredBuffer<FMassiveEnvironmentPrimitiveInfo>
    MeshletsSRVs             space3   StructuredBuffer<FMeshlet>
    UniqueVertexIndicesSRVs  space4   Buffer<uint>
    PrimitiveIndicesSRVs     space5   Buffer<uint>
    PositionsSRVs            space6   Buffer<float>
    TexcoordsSRVs            space7   Buffer<half2>
    TangentsSRVs             space8   Buffer<half4>
    DeformContextASRVs       space9   ByteAddressBuffer   wind-sway transforms
    DeformContextBSRVs       space10  ByteAddressBuffer   per-vertex ubyte4 weights
    DeformContextCSRVs       space11  ByteAddressBuffer   per-cluster constants
    DeformContextIndicesSRVs space12  StructuredBuffer<int>

The compute passes use a different space numbering for the same bindless idea
(2=ControlPoints, 3=PrimitiveInfos, 4=MeshInfos, 5=MaterialInfos,
6=CurrentMeshMipIndices, 7=CullData, 8=MeshletLODGroups, 9=MeshletGroupIndices,
10=MeshletLODHierarchyNodes), and the base-pass pixel shader a third
(21=MaterialTextures, 22=MaterialInfos).

    struct FMeshlet { int VertexCount, VertexOffset, PrimitiveCount, PrimitiveOffset; };
    struct FMassiveEnvironmentControlPoint { int; float3 Position; float4 Quaternion; };

Culling runs ahead of that in compute - GenerateMassiveEnvironmentBatchedNodesCS,
ComputeMassiveEnvironmentGenerateBatches, then GenerateMassiveEnvironmentBatchedMeshlets
- which between them consume several per-meshlet and per-mesh buffers. All of
them live in the .ubulk; see FORMAT.md for their offsets:

    struct FMeshletCullData { float4; float4; float; float3; float; float3; int; };
    struct FMeshletLODGroup { int x4; float4 x3; };
    struct FMeshletLODHierarchyNode { float4[8]; float4[8]; float4[8]; int[8]; };
    struct FMassiveEnvironmentMeshInfo { int x6; int[2]; float4; float[16]; };
    struct FMassiveEnvironmentMaterialInfo { int x14; float x14; };
    struct FMassiveEnvironmentPrimitiveInfo { int x16; float3; int; float3; int;
                                              float4; float3; float; float3; float; };

FMeshletCullData is 68 bytes since the 2026 update and was 80 before it. Its
first float4 is a bounding centre and radius, which the culling pass rotates by
the control point's quaternion exactly as the mesh shader rotates a vertex.

What this file calls the "cluster" table is FMassiveEnvironmentPrimitiveInfo,
and what it calls "material refs" are texture refs - no material asset is
referenced anywhere in the file pair.

FMassiveEnvironmentMaterialInfo is 112 bytes and is the table this importer reads
for texture identities - see the notes at its read site below.

What this file calls a "group" is one culling group - one entry in each bindless
array, and one contiguous block of the .ubulk. The shader's per-group constants
live in a MassiveEnvironmentCullingGroups cbuffer of 128 entries: RenderDataCounters,
TextureOffsets, RenderDataPositions and RenderDataLODParameters.

The shader composes a vertex as

    world = MassiveEnvironmentOrigin
          + RenderDataPositions[group]
          + controlPoint.Position
          + rotate(controlPoint.Quaternion, position)

MassiveEnvironmentOrigin is a per-continent offset, not per map, and is
deliberately not applied here - see the README.

Round-trip fields
-----------------
Header and record fields this importer reads but has no Blender concept to
hold - unknown fields, and known ones with no rendering effect - are stashed
as `mec_*` custom properties on the collection/mesh/object that best matches
their scope, rather than discarded, so a future exporter can read a value back
out instead of having to recompute or guess it. Names mostly match FORMAT.md's
own field names. Not covered: per-meshlet clustering (Blender flattens it into
an ordinary face list) and any submesh a LOD_mode/LOD_bias setting caused this
importer to skip reading entirely.
"""

from ...language import strings

import struct
from collections import defaultdict

import bpy
import numpy as np
from mathutils import Matrix, Vector, Quaternion

from .material import setup_material_nodes, resolve_hash, texture_material_namespace, material_image_loader
from ...core.blender.material_nodes import refresh_material_textures
from ...core.blender.import_cache import find_datablock, remember_datablock, scoped_import
from ...core.blender.mesh_geometry import populate_triangle_mesh


OPPOSITE_FACE_OFFSET = 0.0005
DEFAULT_SCALE_FACTOR = 0.01
OPPOSITE_FACE_DOT_THRESHOLD = -0.99
OPPOSITE_FACE_POSITION_DECIMALS = 6


def scaled_opposite_face_offset(scale_factor: float) -> float:
    try:
        scale_ratio = abs(float(scale_factor)) / DEFAULT_SCALE_FACTOR
    except (TypeError, ValueError):
        scale_ratio = 1.0
    return OPPOSITE_FACE_OFFSET * scale_ratio


def offset_opposite_face_geometry(
        verts_arr: np.ndarray,
        normals_arr: np.ndarray,
        faces_arr: np.ndarray,
        *,
        offset: float = OPPOSITE_FACE_OFFSET,
) -> int:
    """Directly offset vertices on overlapping faces with opposite normals."""
    if offset == 0.0 or len(verts_arr) == 0 or len(faces_arr) == 0:
        return 0

    # Quantize each vertex once, then group triangles by three sorted position
    # IDs. This keeps the all-triangle scan in NumPy instead of allocating nine
    # Python floats and nested tuples for every face.
    coordinates = np.asarray(verts_arr, dtype=np.float64)
    rounded = np.round(coordinates, OPPOSITE_FACE_POSITION_DECIMALS)
    scaled = coordinates * 10**OPPOSITE_FACE_POSITION_DECIMALS
    # NumPy's multiply/rint shortcut can disagree with Python round at decimal
    # half-way boundaries. Preserve the original rule for those rare values.
    halfway = np.abs(np.abs(scaled - np.rint(scaled)) - 0.5)
    ambiguous = np.isfinite(scaled) & (halfway <= np.abs(np.spacing(scaled)) * 2)
    for row, column in zip(*np.nonzero(ambiguous)):
        rounded[row, column] = round(float(coordinates[row, column]), OPPOSITE_FACE_POSITION_DECIMALS)
    del scaled, halfway, ambiguous, coordinates
    _, position_ids = np.unique(rounded, axis=0, return_inverse=True)
    position_ids = position_ids.reshape(-1)
    del rounded
    keys = np.sort(position_ids[faces_arr], axis=1)
    _, group_ids, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    group_ids = group_ids.reshape(-1)
    del keys, position_ids, _
    candidates = np.flatnonzero(counts[group_ids] > 1)
    del counts
    if not candidates.size:
        return 0
    candidates = candidates[np.argsort(group_ids[candidates], kind="stable")]
    boundaries = np.r_[0, np.flatnonzero(np.diff(group_ids[candidates])) + 1, len(candidates)]
    del group_ids

    # Only coincident triangles need normals or pair comparisons.
    face_vertices = verts_arr[faces_arr[candidates]]
    face_normals = np.cross(
        face_vertices[:, 1] - face_vertices[:, 0],
        face_vertices[:, 2] - face_vertices[:, 0],
    ).astype(np.float32, copy=False)
    face_normal_lengths = np.sqrt((face_normals * face_normals).sum(axis=1))
    valid_face_normals = face_normal_lengths > 1e-30
    face_normals[valid_face_normals] /= face_normal_lengths[valid_face_normals, None]

    affected_vertices: set[int] = set()
    for start, end in zip(boundaries[:-1], boundaries[1:]):
        for face_a in range(start, end - 1):
            if not valid_face_normals[face_a]:
                continue
            normal_a = face_normals[face_a]
            for face_b in range(face_a + 1, end):
                if not valid_face_normals[face_b]:
                    continue
                if float(np.dot(normal_a, face_normals[face_b])) < OPPOSITE_FACE_DOT_THRESHOLD:
                    affected_vertices.update(int(idx) for idx in faces_arr[candidates[face_a]])
                    affected_vertices.update(int(idx) for idx in faces_arr[candidates[face_b]])

    if not affected_vertices:
        return 0

    affected_indices = np.fromiter(sorted(affected_vertices), dtype=np.int32)
    offset_dirs = normals_arr[affected_indices].astype(np.float32, copy=True)
    offset_dir_lengths = np.sqrt((offset_dirs * offset_dirs).sum(axis=1))
    valid_offset_dirs = offset_dir_lengths > 1e-30
    if not np.any(valid_offset_dirs):
        return 0

    offset_dirs[valid_offset_dirs] /= offset_dir_lengths[valid_offset_dirs, None]
    valid_indices = affected_indices[valid_offset_dirs]
    verts_arr[valid_indices] += offset_dirs[valid_offset_dirs] * float(offset)
    return int(len(valid_indices))


# ============================================================
#  1. BinReader
# ============================================================

class BinReader:
    """Stateful little-endian byte-buffer reader with UE4 helpers."""

    __slots__ = ('data', 'pos')

    def __init__(self, data: bytes):
        self.data = data
        self.pos  = 0

    def tell(self) -> int:
        return self.pos

    def seek(self, pos: int) -> None:
        self.pos = pos

    def read(self, n: int) -> bytes:
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def read_byte(self) -> int:
        b = self.data[self.pos]
        self.pos += 1
        return b

    def read_sbyte(self) -> int:
        return struct.unpack('<b', self.read(1))[0]

    def read_uint16(self) -> int:
        return struct.unpack('<H', self.read(2))[0]

    def read_int32(self) -> int:
        return struct.unpack('<i', self.read(4))[0]

    def read_uint32(self) -> int:
        return struct.unpack('<I', self.read(4))[0]

    def read_int64(self) -> int:
        return struct.unpack('<q', self.read(8))[0]

    def read_uint64(self) -> int:
        return struct.unpack('<Q', self.read(8))[0]

    def read_float(self) -> float:
        return struct.unpack('<f', self.read(4))[0]

    def read_ue4_string(self) -> str:
        b1 = self.read_byte()
        b2 = self.read_byte()
        if b1 != 0:
            chars = [chr(self.read_byte()) for _ in range(b2) if not self.read_byte()]
        else:
            chars = [chr(self.read_byte()) for _ in range(b2)]
        return ''.join(chars)

    @staticmethod
    def half_to_float(h: int) -> float:
        """Decode a uint16 half-float to a Python float.

        Retained for API compatibility with scalar callers.
        """
        sign = (h & 0x8000) >> 8
        exp  = h & 0x7C00
        if exp:
            exp = (exp + 0x1C000) >> 3
        mant = (h & 0x03FF) << 5
        bits = (sign << 24) | (exp << 16) | (mant << 8)
        return struct.unpack('>f', struct.pack('>I', bits))[0]


# ============================================================
#  2. skip_properties
# ============================================================

def skip_properties(reader: BinReader, name_table: list) -> None:
    """Advance *reader* past a UE4 tagged property list."""
    while True:
        name_idx = reader.read_int64()
        if name_idx < 0 or name_idx >= len(name_table):
            break
        if name_table[name_idx] == "None":
            break
        type_idx  = reader.read_int64()
        prop_type = name_table[type_idx] if 0 <= type_idx < len(name_table) else "?"
        size      = reader.read_int32()
        reader.read_int32()  # unknown padding

        if prop_type == "IntProperty":
            reader.read_byte(); reader.read_int32()
        elif prop_type == "StructProperty":
            reader.read_int64(); reader.read_byte()
            reader.read_int64(); reader.read_int64()
            reader.read(size)
        elif prop_type == "ObjectProperty":
            reader.read_byte(); reader.read_int32()
        elif prop_type == "FloatProperty":
            reader.read_byte(); reader.read_float()
        elif prop_type == "BoolProperty":
            reader.read_byte(); reader.read_byte()
        elif prop_type == "NameProperty":
            reader.read_byte(); reader.read_int32(); reader.read_int32()
        elif prop_type == "ArrayProperty":
            reader.read_int64(); reader.read_byte(); reader.read(size)
        elif prop_type == "MapProperty":
            reader.read_int64(); reader.read_int64()
            reader.read_byte(); reader.read(size)
        elif prop_type == "ByteProperty":
            reader.read_int64(); reader.read_byte(); reader.read(size)
        elif prop_type == "StrProperty":
            reader.read_byte()
            strlen = reader.read_int32()
            reader.read(strlen)
        elif prop_type == "QWordProperty":
            reader.read_byte(); reader.read_uint64()
        elif prop_type == "EnumProperty":
            reader.read_byte(); reader.read_int64(); reader.read_int64()
        else:
            reader.read_byte(); reader.read(size)


# ============================================================
#  3. Export layout
# ============================================================

# Export layout: property list (shorter/unversioned since 2026), unknown int32,
# GROUP_ARRAY_MARKER (4), group count, then groups starting with GROUP_HEADER_TAG (51).
# Anchor on the trailing marker rather than decoding either property encoding.
GROUP_ARRAY_MARKER = 4
GROUP_HEADER_TAG = 51
MAX_GROUPS = 4096
GROUP_ARRAY_SEARCH_BYTES = 512

# Unversioned property lists (<16B) arrived alongside the 4B packed tangent frame.
UNVERSIONED_PROPERTY_MAX = 16

PACKED_TANGENT_FRAME_STRIDE = 4
SPLIT_TANGENT_FRAME_STRIDE = 8


def seek_group_array(reader: BinReader, comp_offset: int) -> tuple[int, int]:
    """Skip the component's property list.

    Returns (num_groups, property_bytes) and leaves *reader* on the first group.
    """
    data = reader.data
    limit = min(comp_offset + GROUP_ARRAY_SEARCH_BYTES, len(data) - 12)
    empty_pos = None

    for pos in range(comp_offset, limit):
        if struct.unpack_from('<i', data, pos + 4)[0] != GROUP_ARRAY_MARKER:
            continue
        num_groups = struct.unpack_from('<i', data, pos + 8)[0]
        # Empty placeholders have no .ubulk or group header; fall back to the first one if no real array follows.
        if num_groups == 0:
            if empty_pos is None:
                empty_pos = pos
            continue
        if not 1 <= num_groups <= MAX_GROUPS or pos + 16 > len(data):
            continue
        if struct.unpack_from('<i', data, pos + 12)[0] == GROUP_HEADER_TAG:
            reader.seek(pos + 12)
            return num_groups, pos - comp_offset

    if empty_pos is not None:
        reader.seek(empty_pos + 12)
        return 0, empty_pos - comp_offset

    raise ValueError(
        strings.MESSAGE_NO_GROUP_ARRAY_WITHIN_BYTES_OF_THE_COMPONENT_AT.format(GROUP_ARRAY_SEARCH_BYTES=(GROUP_ARRAY_SEARCH_BYTES), comp_offset=(comp_offset))
    )


def tangent_frame_stride(tangents_bytes: int, vert_cnt: int,
                         property_bytes: int) -> int:
    """Infer vertex normal stride (4 or 8 bytes) from buffer size, falling back to property encoding."""
    default = (PACKED_TANGENT_FRAME_STRIDE
               if property_bytes < UNVERSIONED_PROPERTY_MAX
               else SPLIT_TANGENT_FRAME_STRIDE)
    if vert_cnt <= 0 or tangents_bytes <= 0:
        return default
    if tangents_bytes % vert_cnt == 0:
        stated = tangents_bytes // vert_cnt
        if stated in (PACKED_TANGENT_FRAME_STRIDE, SPLIT_TANGENT_FRAME_STRIDE):
            return stated
    return default


def decode_tangent_frame(combined: bytes, offset: int, vert_cnt: int,
                         stride: int) -> np.ndarray:
    """Decode the per-vertex normal stream to an unnormalised (N, 3) float32 array.

    Stride 8 is the pre-2026 layout: two FPackedNormals, a tangent followed by
    the normal, whose signed bytes sit at 4..6.

    Stride 4 is the packed tangent frame introduced by the 2026 update, an
    R10G10B10A2_UNORM vertex attribute:
        bits  0-9   u = px + py
        bits 10-19  v = py - px
        bits 20-29  tangent rotation about the normal (unused here)
        bits 30-31  sign bits; bit 0 set means nz >= 0
    px and py are the octahedral projection of the normal onto a square rotated
    45 degrees, which leaves |pz| = 1 - |px| - |py|.

    The game's own mesh shader computes nx = x - y, ny = x + y - 1 from the
    UNORM-decoded channels and takes the sign from round(w * 3) & 1. Substituting
    u = 2x - 1 and v = 2y - 1 turns the form below into exactly that, and for a
    2-bit UNORM alpha, round(w * 3) & 1 is bit 30. The game also ships a half4
    container carrying the same four fields, so the stride can differ while the
    decode does not.
    """
    if stride == PACKED_TANGENT_FRAME_STRIDE:
        packed = np.frombuffer(combined, dtype='<u4', offset=offset, count=vert_cnt)
        u = (packed & 0x3FF).astype(np.float32) * (1.0 / 511.5) - 1.0
        v = ((packed >> 10) & 0x3FF).astype(np.float32) * (1.0 / 511.5) - 1.0
        nx = (u - v) * 0.5
        ny = (u + v) * 0.5
        nz = 1.0 - np.abs(nx) - np.abs(ny)
        nz = np.where((packed >> 30) & 1, nz, -nz).astype(np.float32)
        return np.stack([nx, ny, nz], axis=1)

    raw = np.frombuffer(combined, dtype=np.int8, offset=offset,
                        count=vert_cnt * stride).reshape(-1, stride)
    return raw[:, 4:7].astype(np.float32) * (1.0 / 128.0)


# ============================================================
#  4. Hash table
# ============================================================

def build_import_hash_table(umap_data: bytes, offset3: int, import_table_end: int) -> list:
    """Read the flat uint64 hash table from the umap header.

    Hashes are stored as raw big-endian hex strings matching the literal
    byte ordering in the file.
    """
    hashes = []
    pos = offset3
    while pos + 8 <= import_table_end:
        hashes.append(umap_data[pos:pos + 8].hex().upper())
        pos += 8
    return hashes


def import_ref_to_hash(ref: int, import_hashes: list) -> str | None:
    """Convert a negative import reference to a hash string."""
    if ref >= 0:
        return None
    idx = -ref - 1
    if 0 <= idx < len(import_hashes):
        return import_hashes[idx]
    return None


# ============================================================
#  5. Scene builder
# ============================================================

# Accumulated across a batch and summarized once at the end to avoid console spam.
_unresolved_texture_hashes: set = set()


def clear_unresolved_texture_hashes() -> None:
    _unresolved_texture_hashes.clear()


def get_unresolved_texture_hashes() -> set:
    return set(_unresolved_texture_hashes)


DEFORM_BONES = 4

# NTSC 60000/1001 fps: View_EnvironmentTime * 59.94006 -> DeformContextA frame index in base-pass IR.
DEFORM_SOURCE_FPS = 60000.0 / 1001.0


def read_deform_context(combined, base_ubulk, deform_desc, cluster_arr, vert_cnt):
    """Decode the DeformContext (wind sway) buffers for one group.

    Returns None when the group has no sway data, else a dict with the raw
    buffers plus per-cluster transform tables. Layout, all recovered from the
    base-pass mesh shader (see FORMAT.md):

        A        cluster[16] + frame*64   4 bones x (half4 translation,
                                          half4 quaternion), cluster[48] frames
        B        cluster[24] + idx*4      ubyte4, one 0-255 weight per bone
        C        cluster[32]              4 bones x half3 pivot (8-byte stride)
        Indices  per vertex               int32, -1 means the vertex is rigid
    """
    a_off, b_off = deform_desc[1], deform_desc[4]
    c_off, i_off = deform_desc[7], deform_desc[10]
    if not (deform_desc[2] and deform_desc[5] and deform_desc[8] and deform_desc[11]):
        return None
    if len(cluster_arr) == 0:
        return None

    vert_deform_index = np.frombuffer(combined, dtype='<i4',
                                      offset=base_ubulk + i_off,
                                      count=vert_cnt).astype(np.int32, copy=True)
    if not np.any(vert_deform_index >= 0):
        return None

    clusters = []
    for row in cluster_arr:
        rel_a, rel_b, rel_c = int(row[4]), int(row[6]), int(row[8])
        frames = int(row[12])
        if frames <= 0:
            clusters.append(None)
            continue
        # A: frames x 32 halves -> (frames, 4 bones, 8)
        a = np.frombuffer(combined, dtype='<f2',
                          offset=base_ubulk + a_off + rel_a,
                          count=frames * 32).astype(np.float32).reshape(frames, DEFORM_BONES, 8)
        # C: 4 bones x 4 halves, only xyz used
        c = np.frombuffer(combined, dtype='<f2',
                          offset=base_ubulk + c_off + rel_c,
                          count=DEFORM_BONES * 4).astype(np.float32).reshape(DEFORM_BONES, 4)
        clusters.append({
            'frames':      frames,
            'translation': np.ascontiguousarray(a[:, :, 0:3]),   # (frames, 4, 3)
            'quaternion':  np.ascontiguousarray(a[:, :, 4:8]),   # (frames, 4, xyzw)
            'pivot':       np.ascontiguousarray(c[:, 0:3]),      # (4, 3)
            'weight_base': rel_b,
        })
    if not any(clusters):
        return None
    return {'clusters': clusters, 'vert_deform_index': vert_deform_index,
            'b_off': b_off, 'combined': combined, 'base_ubulk': base_ubulk}


def _quat_rotate(quat, vecs):
    """Rotate (N,3) by a single xyzw quaternion, matching the shader's form."""
    qxyz = quat[0:3]
    t = 2.0 * np.cross(np.broadcast_to(qxyz, vecs.shape), vecs)
    return vecs + quat[3] * t + np.cross(np.broadcast_to(qxyz, t.shape), t)


def deform_frame_positions(deform, cluster_idx, frame, raw_positions,
                           vert_start=0, vert_count=None):
    """One animation frame for [vert_start, vert_start+vert_count), file space.

    Mirrors the mesh shader: each bone rotates the vertex about its pivot, adds
    its translation, and the four results are blended by the ubyte4 weights.
    Whatever weight is left over keeps the vertex at rest, so the four weights
    are amplitudes rather than a normalized skin partition.

    The range matters. A deform index is only meaningful inside the region of
    the cluster that owns the vertex, and the weight arrays of different
    clusters sit back to back in one buffer - feed a cluster vertices it does
    not own and the indices land in a neighbour's weights, which routinely sum
    past 1 and fling the vertex hundreds of units away.
    """
    cluster = deform['clusters'][cluster_idx]
    if cluster is None:
        return None
    if vert_count is None:
        vert_count = len(raw_positions) - vert_start
    idx = deform['vert_deform_index'][vert_start:vert_start + vert_count]
    base = raw_positions[vert_start:vert_start + vert_count]
    moving = idx >= 0
    if not np.any(moving):
        return None

    combined, base_ubulk = deform['combined'], deform['base_ubulk']
    sel = idx[moving]
    byte_off = base_ubulk + deform['b_off'] + cluster['weight_base']
    weight_bytes = np.frombuffer(combined, dtype='<u1',
                                 offset=byte_off,
                                 count=(int(sel.max()) + 1) * 4).reshape(-1, 4)
    weights = weight_bytes[sel].astype(np.float32) / 255.0        # (M, 4)

    moving_pos = base[moving]                                      # (M, 3)
    rest = np.clip(1.0 - weights.sum(axis=1), 0.0, 1.0)[:, None]
    out = moving_pos * rest
    f = frame % cluster['frames']
    for bone in range(DEFORM_BONES):
        w = weights[:, bone:bone + 1]
        if not np.any(w):
            continue
        pivot = cluster['pivot'][bone]
        rotated = _quat_rotate(cluster['quaternion'][f, bone], moving_pos - pivot)
        out += w * (rotated + pivot + cluster['translation'][f, bone])

    result = base.copy()
    result[moving] = out
    return result


def find_eval_time_fcurve(key):
    """Locate the eval_time F-curve on a shape-key datablock's action.

    Blender 5.0 removed the legacy Action.fcurves API in favor of slotted
    actions (fcurves live in a channelbag under action.layers[].strips[],
    keyed by the animation slot); handle both layouts.
    """
    anim = key.animation_data
    if not anim or not anim.action:
        return None
    action = anim.action
    if hasattr(action, "fcurves"):
        return action.fcurves.find("eval_time")
    slot = getattr(anim, "action_slot", None)
    for layer in action.layers:
        for strip in layer.strips:
            channelbag = strip.channelbag(slot) if slot else None
            if channelbag:
                fcurve = channelbag.fcurves.find("eval_time")
                if fcurve:
                    return fcurve
    return None


def get_or_create_scene_collection(context, name: str, parent_collection=None):
    """Return an existing collection, linking it beneath the requested parent."""
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
    parent = parent_collection or context.scene.collection
    if parent.children.get(coll.name) is None:
        parent.children.link(coll)
    return coll


def get_untextured_mec_material():
    """Return the lightweight neutral material used by the nearby-terrain tool."""
    name = "FF7R MEC Terrain (Untextured)"
    material = bpy.data.materials.get(name)
    if material is not None:
        return material

    material = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    shader = nodes.new("ShaderNodeBsdfPrincipled")
    shader.inputs["Base Color"].default_value = (0.19, 0.29, 0.12, 1.0)
    shader.inputs["Roughness"].default_value = 0.92
    shader.inputs["IOR"].default_value = 1.3
    if "Specular IOR Level" in shader.inputs:
        shader.inputs["Specular IOR Level"].default_value = 0.2
    material.node_tree.links.new(shader.outputs["BSDF"], output.inputs["Surface"])
    material["ff7r_mec_untextured"] = True
    return material


@scoped_import
def build_objects_from_component(
        context,
        base_name: str,
        combined: bytes,
        umap_len: int,
        comp_offset: int,
        reader: BinReader,
        name_table: list,
        import_hashes: list,
        *,
        scale_factor: float = 1.0,
        create_originals: bool = True,
        create_map_origin: bool = True,
        lod_bias: int = 0,
        lod_mode: str = "LEVEL",
        lod_quality: float = 1.0,
        lod_level: int = 0,
        import_names: list | None = None,
        tex_root: str = "",
        tex_ext: str = "dds",
        tex_index: "dict | None" = None,
        offset_opposite_faces: bool = False,
        import_sway: bool = True,
        world_offset=(0.0, 0.0, 0.0),
        group_filter=None,
        instance_filter=None,
        untextured: bool = False,
        parent_collection=None,
) -> None:
    """Parse ONE MassiveEnvironmentComponent0 and populate the Blender scene."""

    lod_bias = max(0, int(lod_bias))
    lod_mode = (lod_mode or "LEVEL").upper()
    if lod_mode not in {"QUALITY", "LEVEL", "ALL"}:
        lod_mode = "LEVEL"
    lod_quality = max(0.0, min(1.0, float(lod_quality)))
    lod_level = min(0, int(lod_level))
    if lod_mode == "LEVEL":
        lod_bias = max(lod_bias, -lod_level)
    import_all_lods = lod_mode == "ALL"

    reader.seek(comp_offset)
    num_groups, property_bytes = seek_group_array(reader, comp_offset)
    print(f"Groups: {num_groups}")
    print(f"LOD mode: {lod_mode}")
    if lod_mode == "QUALITY":
        print(f"LOD quality: {lod_quality:.3f}")
    elif lod_mode == "LEVEL":
        print(f"LOD level: {-lod_bias}")
    print(f"Import all LODs: {import_all_lods}")

    try:
        world_offset = Vector(world_offset)
    except (TypeError, ValueError):
        world_offset = Vector((0.0, 0.0, 0.0))
    root_coll = None
    imported_group_centers: list[Vector] = []
    imported_mesh_objects: list[bpy.types.Object] = []

    for group_idx in range(num_groups):
        print(f"\n--- Group {group_idx} ---")

        hdr_a = reader.read_int32()
        hdr_b_bytes = reader.read(32)
        hdr_c = reader.read_int32()
        reader.read_int32()   # hdr_d - always equals hdr_c, not stored
        ubulk_data_offset = reader.read_int32()
        base_ubulk = umap_len + ubulk_data_offset
        reader.read_int32()   # unknown, always 0

        n_texture_refs_primary   = reader.read_int32()
        texture_refs_primary = list(struct.unpack_from(f'<{n_texture_refs_primary}i', combined, reader.tell()))
        reader.read(n_texture_refs_primary * 4)
        n_texture_refs_secondary   = reader.read_int32()
        texture_refs_secondary = list(struct.unpack_from(f'<{n_texture_refs_secondary}i', combined, reader.tell()))
        reader.read(n_texture_refs_secondary * 4)
        texture_refs   = texture_refs_primary + texture_refs_secondary

        f0, f1, f2 = reader.read_float(), reader.read_float(), reader.read_float()
        f3, f4, f5 = reader.read_float(), reader.read_float(), reader.read_float()
        bbox_cx = (f0 + f3) * 0.5
        bbox_cy = (f1 + f4) * 0.5
        bbox_cz = (f2 + f5) * 0.5
        print(f"  bbox_center=({bbox_cx:.1f},{bbox_cy:.1f},{bbox_cz:.1f})")

        reader.read_byte()   # always 1, not stored
        seven = [reader.read_int32() for _ in range(7)]

        meshlet_count    = reader.read_int32()
        meshlets_offset = reader.read_int32()
        # Unread meshlet chain descriptors (FMeshlet, CullData, LODGroup, GroupIndices, LODHierarchyNode).
        thirteen = [reader.read_int32() for _ in range(13)]

        # Buffer descriptors are (count, offset, byte_size).
        unique_vertex_index_count = reader.read_int32()
        unique_vertex_indices_offset = reader.read_int32()
        reader.read_int32()          # byte size = count * 4 (int32 indices)

        primitive_index_count = reader.read_int32()
        primitive_indices_offset = reader.read_int32()
        reader.read_int32()          # byte size = count * 4 (packed int32)

        # Overlapping stream descriptors: each states its own byte size then the next stream's.
        position_float_count = reader.read_int32()
        vert_cnt       = position_float_count // 3
        positions_offset = reader.read_int32()
        reader.read_int32()          # own size  = vert_cnt * 12 (3 x float32)
        reader.read_int32()          # restates the UV buffer size below

        texcoords_offset = reader.read_int32()
        texcoords_bytes = reader.read_int32()             # vert_cnt * 4 or * 8
        reader.read_int32()          # restates the tangent frame size below

        tangents_offset = reader.read_int32()
        tangents_bytes = reader.read_int32()   # vert_cnt * 8, or * 4 since 2026

        # DeformContext descriptors: five (count, offset, byte_size) triplets,
        # A / B / C / Indices / unused. Zero in groups with no wind sway.
        deform_desc = list(struct.unpack_from('<15i', combined, reader.tell()))
        reader.read(60)
        reader.read(20)          # blk20 - pure restatement of `thirteen`'s sizes, not stored
        blk40 = list(struct.unpack('<10i', reader.read(40)))

        control_point_count = reader.read_int32()
        control_points_offset = reader.read_int32()
        reader.read_int32()          # byte size = count * 32

        primitive_info_count = reader.read_int32()
        primitive_infos_offset = reader.read_int32()
        reader.read_int32()          # byte size = count * 144

        mesh_type_cnt   = reader.read_int32()
        submesh_rec_cnt = reader.read_int32()
        mesh_infos_offset = reader.read_int32()   # FMassiveEnvironmentMeshInfo table
        reader.read_int32()          # mesh_infos_bytes, always mesh_type_cnt * 112

        material_info_count = reader.read_int32()   # == mesh_type_cnt
        material_infos_offset     = reader.read_int32()
        # thirteen2[6],[8],[10]: base-mip (coarsest LoD) unique-vertex/primitive/vertex counts.
        thirteen2 = [reader.read_int32() for _ in range(13)]
        trailing20 = list(struct.unpack('<5i', reader.read(20)))

        mt_submesh_counts = list(struct.unpack_from(f'<{mesh_type_cnt}i', combined, reader.tell()))
        reader.read(mesh_type_cnt * 4)

        # Submesh records (64B = 16 int32): [1] first_meshlet, [2] meshlet_count, [7] first_vert, [8] vert_count.
        if submesh_rec_cnt:
            sub_arr = np.frombuffer(combined, dtype='<i4',
                                    offset=reader.tell(),
                                    count=submesh_rec_cnt * 16).reshape(-1, 16)
            reader.read(submesh_rec_cnt * 64)
            sub_meshlet_first = sub_arr[:, 1].tolist()
            sub_meshlet_count = sub_arr[:, 2].tolist()
            vert_start = sub_arr[:, 7].tolist()
            vert_count = sub_arr[:, 8].tolist()
        else:
            sub_meshlet_first, sub_meshlet_count, vert_start, vert_count = [], [], [], []

        # Mesh-type cumulative-sum table
        cumsum_entry_count    = mesh_type_cnt * 2 - 1
        cumsum_table = struct.unpack_from(f'<{cumsum_entry_count}i', combined, reader.tell())
        reader.read(cumsum_entry_count * 4)

        mt_submesh_cumsum = []
        for k in range(0, cumsum_entry_count - 1, 2):
            mt_submesh_cumsum.append(cumsum_table[k + 1])
        mt_submesh_cumsum.append((mt_submesh_cumsum[-1] if mt_submesh_cumsum else 0) + cumsum_table[-1])

        lod_counts = [
            mt_submesh_cumsum[i] - (mt_submesh_cumsum[i - 1] if i > 0 else 0)
            for i in range(len(mt_submesh_cumsum))
        ]
        if lod_counts:
            print(f"  LOD levels available: {max(lod_counts)}")
        else:
            print("  LOD levels available: 0")

        def mt_sub_range(mt: int):
            s = mt_submesh_cumsum[mt - 1] if mt > 0 else 0
            return s, mt_submesh_cumsum[mt]

        def selected_submesh_for_mt(mt: int) -> int | None:
            if mt < 0 or mt >= len(mt_submesh_cumsum):
                return None
            sub_s, sub_e = mt_sub_range(mt)
            if sub_s >= sub_e:
                return None
            if lod_mode == "QUALITY":
                lod_count = sub_e - sub_s
                lod_offset = round((1.0 - lod_quality) * (lod_count - 1))
                return sub_s + lod_offset
            return min(sub_s + lod_bias, sub_e - 1)

        def selected_submeshes_for_mt(mt: int) -> list[int]:
            if mt < 0 or mt >= len(mt_submesh_cumsum):
                return []
            sub_s, sub_e = mt_sub_range(mt)
            if sub_s >= sub_e:
                return []
            if import_all_lods:
                return list(range(sub_s, sub_e))
            selected = selected_submesh_for_mt(mt)
            return [] if selected is None else [selected]

        # Group bounds are relative to MassiveEnvironmentOrigin; convert to Blender space for culling.
        group_bounds_min = Vector((f0, -f4, f2)) * scale_factor + world_offset
        group_bounds_max = Vector((f3, -f1, f5)) * scale_factor + world_offset
        if group_filter is not None and not group_filter(
                group_idx, group_bounds_min, group_bounds_max):
            print(f"  Group {group_idx}: outside requested terrain range")
            continue

        # FMassiveEnvironmentMaterialInfo (112B/mesh_type): 14 int32 texture indices + 14 float streaming sizes.
        # Valid slots are the dense prefix with size[i] > 0 (scanning indices for -1 can read into floats).
        _MT_STRIDE  = 112
        material_infos_base = base_ubulk + material_infos_offset
        mt_mat_indices = []
        if material_info_count:
            material_info_raw = np.frombuffer(
                combined, dtype='<i4',
                offset=material_infos_base,
                count=material_info_count * 28,
            ).reshape(-1, 28)
            material_info_sizes = np.frombuffer(
                combined, dtype='<f4',
                offset=material_infos_base,
                count=material_info_count * 28,
            ).reshape(-1, 28)[:, 14:]
            for row, sizes in zip(material_info_raw[:, :14], material_info_sizes):
                mt_mat_indices.append(row[:int((sizes > 0).sum())].tolist())

        # FMassiveEnvironmentMeshInfo (112B/mesh_type): stashed on meshes for round-trip metadata.
        meshinfo_base = base_ubulk + mesh_infos_offset
        if mesh_type_cnt:
            meshinfo_ints_arr = np.frombuffer(combined, dtype='<i4', offset=meshinfo_base,
                                              count=mesh_type_cnt * 28).reshape(-1, 28)
            meshinfo_floats_arr = np.frombuffer(combined, dtype='<f4', offset=meshinfo_base,
                                                count=mesh_type_cnt * 28).reshape(-1, 28)
        else:
            meshinfo_ints_arr = np.empty((0, 28), dtype=np.int32)
            meshinfo_floats_arr = np.empty((0, 28), dtype=np.float32)

        # FMassiveEnvironmentControlPoint (32B): u32 cluster_idx (masked), float3 pos, float4 quat (x,y,z,w).
        if control_point_count:
            control_points_base  = base_ubulk + control_points_offset
            control_point_u32  = np.frombuffer(combined, dtype='<u4',
                                      offset=control_points_base,
                                      count=control_point_count * 8).reshape(-1, 8)
            control_point_f32  = np.frombuffer(combined, dtype='<f4',
                                      offset=control_points_base,
                                      count=control_point_count * 8).reshape(-1, 8)
            control_point_cluster = (control_point_u32[:, 0] & 0x7FFFFFFF).tolist()

            pos_arr      = control_point_f32[:, 1:4].astype(np.float32, copy=True)
            pos_arr[:, 0] += bbox_cx
            pos_arr[:, 1] += bbox_cy
            pos_arr[:, 2] += bbox_cz
            pos_arr[:, 1] = -pos_arr[:, 1]

            # (qx,qy,qz,qw) -> Blender (w,x,y,z) with Y mirror
            quat_in  = control_point_f32[:, 4:8]
            quat_arr = np.empty((control_point_count, 4), dtype=np.float32)
            quat_arr[:, 0] = -quat_in[:, 3]   # w = -qw
            quat_arr[:, 1] =  quat_in[:, 0]   # x =  qx
            quat_arr[:, 2] = -quat_in[:, 1]   # y = -qy
            quat_arr[:, 3] =  quat_in[:, 2]   # z =  qz

            inst_positions = [Vector(p) for p in pos_arr.tolist()]
            inst_quats     = [Quaternion(q) for q in quat_arr.tolist()]
        else:
            control_point_cluster, inst_positions, inst_quats = [], [], []

        # Cluster records (144B): [0:8] inclusive mesh-type range, [96:140] local-space sphere/AABB.
        if primitive_info_count:
            cl_arr = np.frombuffer(combined, dtype='<i4',
                                   offset=base_ubulk + primitive_infos_offset,
                                   count=primitive_info_count * 36).reshape(-1, 36)
            cl_arr_f = np.frombuffer(combined, dtype='<f4',
                                     offset=base_ubulk + primitive_infos_offset,
                                     count=primitive_info_count * 36).reshape(-1, 36)
            cl_mt_start = cl_arr[:, 0].tolist()
            cl_mt_end   = cl_arr[:, 1].tolist()
        else:
            cl_arr = np.empty((0, 36), dtype=np.int32)
            cl_arr_f = np.empty((0, 36), dtype=np.float32)
            cl_mt_start, cl_mt_end = [], []

        positions_arr = np.frombuffer(combined, dtype='<f4',
                                      offset=base_ubulk + positions_offset,
                                      count=vert_cnt * 3).reshape(-1, 3).astype(np.float32, copy=True)
        # Keep pre-flip positions for wind-sway baking in file space.
        raw_positions_arr = positions_arr.copy() if import_sway else None
        positions_arr[:, 1] = -positions_arr[:, 1]

        deform = None
        if import_sway:
            try:
                deform = read_deform_context(combined, base_ubulk, deform_desc,
                                             cl_arr, vert_cnt)
            except Exception as ex:
                print(f"  Group {group_idx}: sway data unreadable, skipping ({ex})")
            if deform:
                frames = max(c['frames'] for c in deform['clusters'] if c)
                moving = int((deform['vert_deform_index'] >= 0).sum())
                print(f"  Group {group_idx}: sway on {moving}/{vert_cnt} vertices, "
                      f"{frames} frames")

        def cluster_for_mesh_type(mt: int):
            for ci, (s, e) in enumerate(zip(cl_mt_start, cl_mt_end)):
                if s <= mt <= e:
                    return ci
            return None

        normal_stride = tangent_frame_stride(tangents_bytes, vert_cnt,
                                             property_bytes)
        nxyz = decode_tangent_frame(combined, base_ubulk + tangents_offset,
                                    vert_cnt, normal_stride)
        nxyz[:, 1] = -nxyz[:, 1]
        lens = np.sqrt((nxyz * nxyz).sum(axis=1, keepdims=True))
        np.maximum(lens, 1e-30, out=lens)
        normals_arr = nxyz / lens

        # Buffer<half2> UVs (4B for 1 channel, 8B for 2 channels); flip V for Blender.
        uv_stride = (texcoords_bytes // vert_cnt) if vert_cnt else 4
        if uv_stride not in (4, 8):
            uv_stride = (tangents_offset - texcoords_offset) // vert_cnt if vert_cnt else 4
        num_uv_ch = uv_stride // 4
        if vert_cnt and num_uv_ch:
            half_count = vert_cnt * num_uv_ch * 2
            uvs_arr = np.frombuffer(combined, dtype='<f2',
                                    offset=base_ubulk + texcoords_offset,
                                    count=half_count).astype(np.float32).reshape(vert_cnt, num_uv_ch * 2)
            uvs_arr[:, 1::2] = 1.0 - uvs_arr[:, 1::2]
        else:
            uvs_arr = np.empty((vert_cnt, num_uv_ch * 2), dtype=np.float32)
        has_uv2 = num_uv_ch >= 2

        # FMeshlet (16B): VertexCount, VertexOffset, PrimitiveCount, PrimitiveOffset.
        if meshlet_count:
            meshlet_arr = np.frombuffer(combined, dtype='<i4',
                                   offset=base_ubulk + meshlets_offset,
                                   count=meshlet_count * 4).reshape(-1, 4)
            meshlet_vertex_offset    = meshlet_arr[:, 1].tolist()
            meshlet_primitive_count    = meshlet_arr[:, 2].tolist()
            meshlet_primitive_offset = meshlet_arr[:, 3].tolist()
        else:
            meshlet_vertex_offset, meshlet_primitive_count, meshlet_primitive_offset = [], [], []

        unique_vertex_indices    = np.frombuffer(combined, dtype='<i4',
                                               count=unique_vertex_index_count,
                                               offset=base_ubulk + unique_vertex_indices_offset)
        primitive_indices = np.frombuffer(combined, dtype='<i4',
                                               count=primitive_index_count,
                                               offset=base_ubulk + primitive_indices_offset)

        def get_triangles(sub_idx):
            """Return an (N, 3) int32 numpy array of remapped triangle indices."""
            vs = vert_start[sub_idx]
            parts = []
            for grp in range(sub_meshlet_first[sub_idx], sub_meshlet_first[sub_idx] + sub_meshlet_count[sub_idx]):
                if grp >= meshlet_count:
                    break
                base  = meshlet_vertex_offset[grp]
                doff  = meshlet_primitive_offset[grp]
                ntri  = meshlet_primitive_count[grp]
                packed = primitive_indices[doff:doff + ntri]
                i0 = unique_vertex_indices[base + (packed & 0x3FF)]         - vs
                i1 = unique_vertex_indices[base + ((packed >> 10) & 0x3FF)] - vs
                i2 = unique_vertex_indices[base + ((packed >> 20) & 0x3FF)] - vs
                parts.append(np.stack([i0, i1, i2], axis=1))
            if not parts:
                return np.empty((0, 3), dtype=np.int32)
            return np.concatenate(parts, axis=0)

        # Carry control-point index on each tuple since one control point places all types in its cluster.
        mesh_instances: dict = {}
        for inst_idx in range(control_point_count):
            cid = control_point_cluster[inst_idx]
            if cid >= primitive_info_count:
                continue
            ipos = inst_positions[inst_idx]
            iquat = inst_quats[inst_idx]
            instance_location = ipos * scale_factor + world_offset
            cluster_radius = float(cl_arr_f[cid][27]) * scale_factor
            if instance_filter is not None and not instance_filter(
                    group_idx, cid, instance_location, cluster_radius):
                continue
            for mt in range(cl_mt_start[cid], cl_mt_end[cid] + 1):
                selected_submeshes = selected_submeshes_for_mt(mt)
                if not selected_submeshes:
                    continue
                mesh_instances.setdefault(mt, []).append((ipos, iquat, inst_idx, cid))

        if not mesh_instances:
            print(f"  Group {group_idx}: no visible control-point placements")
            continue

        # One center per group (already in Blender world coords) rather than weighting by instance count.
        imported_group_centers.append((group_bounds_min + group_bounds_max) / 2.0)

        if root_coll is None:
            root_coll = get_or_create_scene_collection(
                context, base_name, parent_collection
            )

        inst_coll = bpy.data.collections.new(f"{base_name}_Group{group_idx}_Instances")
        root_coll.children.link(inst_coll)

        # Round-trip header metadata
        inst_coll['mec_hdr_a']             = hdr_a
        inst_coll['mec_hdr_c']             = hdr_c
        inst_coll['mec_ubulk_offset']      = ubulk_data_offset
        inst_coll['mec_guid']              = hdr_b_bytes[4:20].hex().upper()
        inst_coll['mec_hdr_b_byte20']      = hdr_b_bytes[20]
        inst_coll['mec_hdr_b_version_tag'] = hdr_b_bytes[28:32].hex().upper()
        inst_coll['mec_bbox_min']          = [f0, f1, f2]
        inst_coll['mec_bbox_max']          = [f3, f4, f5]
        inst_coll['mec_seven']             = seven
        inst_coll['mec_n_tex_primary']     = n_texture_refs_primary
        inst_coll['mec_n_tex_secondary']   = n_texture_refs_secondary
        inst_coll['mec_thirteen']          = thirteen
        inst_coll['mec_deform_desc']       = deform_desc
        inst_coll['mec_blk40']             = blk40
        inst_coll['mec_thirteen2']         = thirteen2
        inst_coll['mec_trailing20']        = trailing20

        orig_coll = None
        if create_originals:
            orig_coll = bpy.data.collections.new(f"{base_name}_Group{group_idx}_Originals")
            root_coll.children.link(orig_coll)

        group_material_map:    dict = {}
        group_material_hashes: dict = {}
        next_mat_id = 1

        def mats_for_mt(mt):
            """Resolve one mesh type's texture slots positionally (keeping None for unset slots)."""
            if mt >= len(mt_mat_indices):
                return []
            result = []
            for idx in mt_mat_indices[mt]:
                h = None
                if 0 <= idx < len(texture_refs):
                    ref = texture_refs[idx]
                    if ref < 0:
                        name_idx = -ref - 1
                        # Priority 1: metadata JSON
                        if import_names is not None and name_idx < len(import_names) and import_names[name_idx]:
                            h = import_names[name_idx]
                        else:
                            raw = import_ref_to_hash(ref, import_hashes)
                            # Priority 2: texture_hashes.csv
                            h = resolve_hash(raw) if raw else None
                            # Priority 3: raw hex hash or decimal placeholder
                            if not h:
                                h = raw or f"{name_idx:04d}"
                                if h not in _unresolved_texture_hashes:
                                    _unresolved_texture_hashes.add(h)
                                    print(f"    Unknown texture hash: {h}")
                    else:
                        # Local export index; keep distinct from an unset slot.
                        h = f"EXPORT#{ref}"
                result.append(h)
            return result

        for mt, inst_list in mesh_instances.items():
            mat_hashes = [] if untextured else mats_for_mt(mt)
            hash_key   = tuple(mat_hashes)
            if hash_key not in group_material_map:
                mat_name = f"{base_name}_Group{group_idx}_mat{next_mat_id:03d}"
                group_material_map[hash_key]    = mat_name
                group_material_hashes[mat_name] = mat_hashes
                next_mat_id += 1
            else:
                mat_name = group_material_map[hash_key]

            selected_submeshes = selected_submeshes_for_mt(mt)
            base_submesh = mt_sub_range(mt)[0]
            for sub_s in selected_submeshes:
                if sub_s >= submesh_rec_cnt:
                    continue
                vs = vert_start[sub_s]
                vc = vert_count[sub_s]
                if vc == 0 or vs + vc > vert_cnt:
                    continue

                mesh_name = f"{base_name}_Group{group_idx}_MeshType{mt}"
                lod_index = sub_s - base_submesh
                if import_all_lods or lod_index > 0:
                    mesh_name += f"_LOD{lod_index}"
                mesh = bpy.data.meshes.new(mesh_name)

                # Round-trip submesh/cluster/MeshInfo metadata
                mesh['mec_mesh_type']       = mt
                mesh['mec_submesh_index']   = sub_s
                mesh['mec_lod_index']       = lod_index
                mesh['mec_total_lod_count'] = lod_counts[mt] if mt < len(lod_counts) else 0
                mesh['mec_submesh_record']  = sub_arr[sub_s].tolist()

                ci = cluster_for_mesh_type(mt)
                if ci is not None:
                    mesh['mec_cluster_index']          = ci
                    mesh['mec_cluster_unknown_8_12']   = int(cl_arr[ci][2])
                    mesh['mec_cluster_flags']          = int(cl_arr[ci][3])
                    mesh['mec_cluster_second_modulus'] = int(cl_arr[ci][13])
                    mesh['mec_cluster_bounds_radius']  = float(cl_arr_f[ci][27])
                    mesh['mec_cluster_bounds_min']     = cl_arr_f[ci][28:31].tolist()
                    mesh['mec_cluster_bounds_max']     = cl_arr_f[ci][32:35].tolist()

                if mt < len(meshinfo_ints_arr):
                    mesh['mec_meshinfo_ints']           = meshinfo_ints_arr[mt, :8].tolist()
                    mesh['mec_meshinfo_bounds_center']  = meshinfo_floats_arr[mt, 8:11].tolist()
                    mesh['mec_meshinfo_bounds_radius']  = float(meshinfo_floats_arr[mt, 11])
                    mesh['mec_meshinfo_lod_thresholds'] = meshinfo_floats_arr[mt, 12:28].tolist()

                if mt < len(material_info_sizes):
                    for slot_i, (hash_val, size_val) in enumerate(
                            zip(mat_hashes, material_info_sizes[mt][:len(mat_hashes)])):
                        if hash_val is None:
                            continue
                        mesh[f'mec_tex_size_{slot_i:02d}'] = float(size_val)

                verts_slice = positions_arr[vs:vs + vc] * scale_factor   # (vc, 3) float32
                norms_slice = normals_arr[vs:vs + vc]                    # (vc, 3) float32
                uvs_slice   = uvs_arr[vs:vs + vc]                        # (vc, num_uv_ch*2) float32

                faces_arr = get_triangles(sub_s)                         # (N, 3) int32
                if offset_opposite_faces:
                    offset_count = offset_opposite_face_geometry(
                        verts_slice,
                        norms_slice,
                        faces_arr,
                        offset=scaled_opposite_face_offset(scale_factor),
                    )
                    if offset_count:
                        print(f"    {mesh_name}: offset {offset_count} opposite-face vertices")
                populate_triangle_mesh(mesh, verts_slice, faces_arr)

                loop_count = len(mesh.loops)
                if loop_count:
                    loop_vi = faces_arr.reshape(-1)

                    uv_layer0 = mesh.uv_layers.new(name="UVMap", do_init=False)
                    uv0 = np.ascontiguousarray(uvs_slice[loop_vi, 0:2], dtype=np.float32).ravel()
                    uv_layer0.data.foreach_set("uv", uv0)

                    if has_uv2:
                        uv_layer1 = mesh.uv_layers.new(name="UVMap2", do_init=False)
                        uv1 = np.ascontiguousarray(uvs_slice[loop_vi, 2:4], dtype=np.float32).ravel()
                        uv_layer1.data.foreach_set("uv", uv1)
                else:
                    mesh.uv_layers.new(name="UVMap")
                    if has_uv2:
                        mesh.uv_layers.new(name="UVMap2")

                if bpy.app.version < (4, 1, 0):
                    mesh.use_auto_smooth = True
                # .tolist() avoids slow NumPy scalar iteration in Blender RNA.
                mesh.normals_split_custom_set_from_vertices(norms_slice.tolist())

                if untextured:
                    mesh.materials.append(get_untextured_mec_material())
                elif mat_name:
                    namespace = texture_material_namespace(tex_root, tex_ext)
                    mat = find_datablock("materials", "mec-material", (namespace, mat_name),
                                         lambda item: (item.get("ue_texture_namespace"),
                                                       item.get("ue_mec_material_name")))
                    if mat is None:
                        mat = bpy.data.materials.new(mat_name)
                        mat["ue_mec_material_name"] = mat_name
                        mat["ue_texture_namespace"] = namespace
                        hashes = group_material_hashes[mat_name]
                        for hash_idx, hash_val in enumerate(hashes):
                            if hash_val is None:
                                continue
                            mat[f"UE import {hash_idx:02d}"] = hash_val
                        setup_material_nodes(mat, hashes, tex_root, tex_ext,
                                             tex_index=tex_index)
                        remember_datablock("materials", mat)
                    else:
                        refresh_material_textures(mat, material_image_loader(tex_root, tex_ext, tex_index))
                    mesh.materials.append(mat)
                    npoly = len(mesh.polygons)
                    if npoly:
                        mesh.polygons.foreach_set("material_index", np.zeros(npoly, dtype=np.int32))

                # Wind sway shape keys live on the mesh; one temporary object suffices.
                sway_cluster = cluster_for_mesh_type(mt) if deform else None
                if sway_cluster is not None:
                    cl_info = deform['clusters'][sway_cluster]
                    if cl_info is not None:
                        key_obj = bpy.data.objects.new(f"{mesh_name}_SwayTmp", mesh)
                        try:
                            key_obj.shape_key_add(name='Basis', from_mix=False)
                            mesh.shape_keys.use_relative = False
                            added = 0
                            for frame in range(cl_info['frames']):
                                slice_ = deform_frame_positions(
                                    deform, sway_cluster, frame, raw_positions_arr,
                                    vert_start=vs, vert_count=vc)
                                if slice_ is None:
                                    break
                                slice_[:, 1] = -slice_[:, 1]
                                slice_ *= scale_factor
                                kb = key_obj.shape_key_add(name=f"Sway_{frame:03d}",
                                                           from_mix=False)
                                kb.data.foreach_set(
                                    "co", np.ascontiguousarray(slice_, dtype=np.float32).ravel())
                                added += 1
                            if added:
                                key = mesh.shape_keys
                                # ShapeKey.frame is read-only (Blender auto-spaces by 10); drive eval_time across the range.
                                first_frame = key.key_blocks[1].frame
                                last_frame = key.key_blocks[added].frame
                                key.eval_time = first_frame
                                if added > 1:
                                    # cluster[124] (float col 31) scales the frame-index rate against DEFORM_SOURCE_FPS.
                                    speed_scale = 1.0
                                    if sway_cluster < len(cl_arr_f):
                                        raw_scale = float(cl_arr_f[sway_cluster][31])
                                        if raw_scale > 0:
                                            speed_scale = raw_scale
                                    source_fps = DEFORM_SOURCE_FPS * speed_scale

                                    scene_fps = source_fps
                                    scene = getattr(context, "scene", None)
                                    render = getattr(scene, "render", None) if scene else None
                                    if render is not None and getattr(render, "fps", 0):
                                        scene_fps = float(render.fps)
                                    end_scene_frame = max(
                                        1, round((added - 1) * scene_fps / source_fps))

                                    key.keyframe_insert(data_path="eval_time", frame=0)
                                    key.eval_time = last_frame
                                    key.keyframe_insert(data_path="eval_time",
                                                        frame=end_scene_frame)

                                    fcurve = find_eval_time_fcurve(key)
                                    if fcurve is not None:
                                        for kp in fcurve.keyframe_points:
                                            kp.interpolation = 'LINEAR'
                                        fcurve.modifiers.new('CYCLES')
                        finally:
                            bpy.data.objects.remove(key_obj)

                if orig_coll:
                    orig_obj = bpy.data.objects.new(f"{mesh_name}_Original", mesh)
                    orig_coll.objects.link(orig_obj)
                    orig_obj.display_type = 'WIRE'
                    orig_obj.hide_set(True)
                    imported_mesh_objects.append(orig_obj)

                for local_idx, (ipos, quat, orig_cp_idx, cid) in enumerate(inst_list):
                    inst_obj = bpy.data.objects.new(f"{mesh_name}_Inst{local_idx}", mesh)
                    inst_obj.location            = ipos * scale_factor + world_offset
                    inst_obj.rotation_mode       = 'QUATERNION'
                    inst_obj.rotation_quaternion = quat
                    inst_obj['mec_control_point_index'] = orig_cp_idx
                    inst_obj['mec_cluster_index']        = cid
                    inst_coll.objects.link(inst_obj)
                    imported_mesh_objects.append(inst_obj)

        print(f"  Group {group_idx}: {sum(len(v) for v in mesh_instances.values())} instances "
              f"across {len(mesh_instances)} mesh types.")

    if create_map_origin and root_coll is not None and imported_group_centers:
        from ..ue_map.map_import import ensure_map_import_root, parent_map_objects_to_root

        map_origin = ensure_map_import_root(
            root_coll,
            base_name,
            display_size=max(scale_factor * 100.0, 0.1),
        )
        map_origin.location = sum(imported_group_centers, Vector()) / len(imported_group_centers)

        # Syncs depsgraph before computing parenting inverse so newly created roots aren't stale.
        parent_map_objects_to_root(map_origin, imported_mesh_objects)

    print("\nImport finished.")
