"""Validate and load bounded, temporary bridge geometry streams as typed arrays."""

if __package__:
    from ...language import strings
else:
    import sys as _language_sys
    from pathlib import Path as _LanguagePath
    _language_root = str(_LanguagePath(__file__).resolve().parents[2])
    _language_sys.path.insert(0, _language_root)
    try:
        from language import strings
    finally:
        _language_sys.path.remove(_language_root)

from pathlib import Path

import numpy as np


class SkinWeights:
    """Ragged influence rows backed by typed arrays, without Python pair lists."""

    def __init__(self, offsets, pairs):
        self.offsets, self.pairs = offsets, pairs

    def __len__(self):
        return len(self.offsets) - 1

    def __iter__(self):
        for start, end in zip(self.offsets[:-1], self.offsets[1:]):
            yield self.pairs[start:end]

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[row] for row in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError(index)
        return self.pairs[self.offsets[index]:self.offsets[index + 1]]


def load_binary_geometry(payload, output_root):
    manifest = payload.get("binaryGeometry")
    if not manifest:
        return payload
    if manifest.get("version") != 1:
        raise ValueError(strings.MESSAGE_UNSUPPORTED_BINARY_GEOMETRY_FORMAT)
    root = Path(output_root).resolve()
    directory = Path(manifest["directory"]).resolve()
    if directory.parent != root:
        raise ValueError(strings.MESSAGE_GEOMETRY_DIRECTORY_IS_OUTSIDE_THIS_REQUEST_S_OUTPUT_FOLDER)
    vertices, triangles = int(payload["vertexCount"]), int(payload["triangleCount"])
    if vertices <= 0 or triangles <= 0 or max(vertices, triangles * 3) > 2**31 - 1:
        raise ValueError(strings.MESSAGE_GEOMETRY_EXCEEDS_BLENDER_S_MESH_INDEX_LIMITS)
    allowed = {
        "positions": ("<f4", [vertices, 3]), "normals": ("<f4", [vertices, 3]),
        "tangents": ("<f4", [vertices, 4]), "colors": ("|u1", [vertices, 4]),
        "indices": ("<i4", [triangles * 3]),
        "collisionMaterialIndices": ("<i4", [triangles]),
        "collisionShapeIndices": ("<i4", [triangles]),
        **{f"uv{i}": ("<f4", [vertices, 2]) for i in range(8)},
    }
    streams = manifest.get("streams") or {}
    influence_count = int(payload.get("skinInfluenceCount", 0))
    if not 0 <= influence_count <= 2**31 - 1:
        raise ValueError(strings.MESSAGE_INVALID_SKIN_INFLUENCE_COUNT)
    allowed.update({
        "weightOffsets": ("<i4", [vertices + 1]),
        "weightPairs": ("<f4", [influence_count, 2]),
    })
    if not {"positions", "normals", "indices"} <= streams.keys():
        raise ValueError(strings.MESSAGE_GEOMETRY_IS_MISSING_REQUIRED_STREAMS)
    loaded = {}
    for name, info in streams.items():
        if name not in allowed or (info.get("dtype"), info.get("shape")) != allowed[name]:
            raise ValueError(strings.MESSAGE_INVALID_GEOMETRY_STREAM_DESCRIPTOR.format(name=(name)))
        path = (directory / info["file"]).resolve()
        if path.parent != directory or path.suffix != ".bin":
            raise ValueError(strings.MESSAGE_INVALID_GEOMETRY_STREAM_PATH)
        dtype, shape = allowed[name]
        count = int(np.prod(shape, dtype=np.int64))
        if path.stat().st_size != count * np.dtype(dtype).itemsize:
            raise ValueError(strings.MESSAGE_INCOMPLETE_GEOMETRY_STREAM.format(name=(name)))
        values = np.fromfile(path, dtype=dtype, count=count).reshape(shape)
        if values.dtype.kind == "f" and not np.isfinite(values).all():
            raise ValueError(strings.MESSAGE_NON_FINITE_GEOMETRY_STREAM.format(name=(name)))
        loaded[name] = values
    uv_names = [name for name in loaded if name.startswith("uv")]
    if set(uv_names) != {f"uv{i}" for i in range(len(uv_names))}:
        raise ValueError(strings.MESSAGE_GEOMETRY_UV_CHANNELS_ARE_NOT_CONSECUTIVE)
    indices = loaded["indices"]
    if indices.min() < 0 or indices.max() >= vertices:
        raise ValueError(strings.MESSAGE_GEOMETRY_CONTAINS_OUT_OF_RANGE_INDICES)
    result = dict(payload)
    result.update({name: values for name, values in loaded.items()
                   if not name.startswith(("uv", "weight"))})
    result["uvChannels"] = [loaded[f"uv{i}"] for i in range(len(uv_names))]
    if {"weightOffsets", "weightPairs"} & loaded.keys():
        if not {"weightOffsets", "weightPairs"} <= loaded.keys():
            raise ValueError(strings.MESSAGE_INCOMPLETE_SKIN_WEIGHT_STREAMS)
        offsets, pairs = loaded["weightOffsets"], loaded["weightPairs"]
        if offsets[0] != 0 or offsets[-1] != influence_count or np.any(offsets[1:] < offsets[:-1]):
            raise ValueError(strings.MESSAGE_INVALID_SKIN_WEIGHT_OFFSETS)
        bones = len(payload.get("boneNames") or [])
        if (np.any(pairs[:, 0] < 0) or np.any(pairs[:, 0] >= bones)
                or np.any(pairs[:, 0] != np.floor(pairs[:, 0])) or np.any(pairs[:, 1] <= 0)):
            raise ValueError(strings.MESSAGE_INVALID_SKIN_INFLUENCES)
        result["weights"] = SkinWeights(offsets, pairs)
    if "lods" in result:
        result["lods"] = [load_binary_geometry(lod, output_root) for lod in result["lods"]]
    result.pop("binaryGeometry")
    return result


def load_binary_animation(payload, output_root):
    """Load flat float32 animation track buffers exported alongside the JSON header."""
    manifest = payload.get("binaryAnimation")
    if not manifest:
        return payload
    if manifest.get("version") != 2 or manifest.get("dtype") != "<f4":
        raise ValueError("Unsupported binary animation format.")
    root = Path(output_root).resolve()
    path = Path(manifest["file"]).resolve()
    if path.parent != root or path.suffix != ".bin":
        raise ValueError("Binary animation stream path is outside this session's output folder.")
    track_count = int(manifest["trackCount"])
    num_samples = int(manifest["numSamples"])
    bone_names = manifest.get("boneNames") or []
    if track_count < 0 or num_samples < 0 or len(bone_names) != track_count:
        raise ValueError("Invalid binary animation track metadata.")
    expected_floats = track_count * (10 + num_samples * 10)
    try:
        if path.stat().st_size != expected_floats * 4:
            raise ValueError("Incomplete binary animation stream.")
        raw = np.fromfile(path, dtype="<f4", count=expected_floats)
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    cursor = 0

    def take(shape):
        nonlocal cursor
        size = int(np.prod(shape, dtype=np.int64))
        view = raw[cursor:cursor + size].reshape(shape)
        cursor += size
        return view

    bind_t = take((track_count, 3))
    bind_r = take((track_count, 4))
    bind_s = take((track_count, 3))
    trans = take((track_count, num_samples, 3))
    rot = take((track_count, num_samples, 4))
    scale = take((track_count, num_samples, 3))
    frames = np.arange(num_samples, dtype=np.float32)

    tracks = [
        {
            "boneName": bone_names[i],
            "bindTranslation": bind_t[i],
            "bindRotation": bind_r[i],
            "bindScale": bind_s[i],
            "translations": trans[i],
            "translationFrames": frames,
            "rotations": rot[i],
            "rotationFrames": frames,
            "scales": scale[i],
            "scaleFrames": frames,
            "_uniformFrames": True,
        }
        for i in range(track_count)
    ]
    result = dict(payload)
    result.pop("binaryAnimation", None)
    result["tracks"] = tracks
    return result
