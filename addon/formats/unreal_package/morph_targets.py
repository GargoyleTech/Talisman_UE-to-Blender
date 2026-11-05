"""Import sparse Unreal render-LOD morph deltas as relative shape keys."""

import json

import numpy as np


def import_morph_targets(obj, payload, *, scale_factor=0.01, face_y_forward=False):
    """Keep render vertex identity and add every valid target to a fixed Basis.

    Shape keys evaluate before Blender modifiers, including the armature. Build
    from the already imported Basis so baked opposite-face offsets survive.
    """
    warnings = list(payload.get("morphWarnings") or [])
    targets = payload.get("morphTargets") or []
    mesh = obj.data
    count = len(mesh.vertices)
    lod = int(payload.get("lodIndex", 0))
    base = np.empty((count, 3), dtype=np.float32)
    mesh.vertices.foreach_get("co", base.ravel())
    imported = 0
    normal_targets = []
    names = []
    for target in targets:
        name = str(target.get("name") or "Morph")
        try:
            if int(target.get("lodIndex", -1)) != lod or int(target.get("baseVertexCount", -1)) != count:
                raise ValueError("LOD or vertex count differs from imported geometry")
            raw_indices = np.asarray(target.get("sourceIndices") or [])
            if raw_indices.ndim != 1 or raw_indices.dtype.kind not in "iu":
                raise ValueError("invalid render vertex indices")
            if raw_indices.size == 0:
                continue
            if np.any(raw_indices < 0) or np.any(raw_indices >= count) or len(np.unique(raw_indices)) != len(raw_indices):
                raise ValueError("out-of-range or repeated render vertex indices")
            indices = raw_indices.astype(np.intp, copy=False)
            deltas = np.asarray(target.get("positionDeltas"), dtype=np.float32)
            if deltas.shape != (len(indices), 3) or not np.isfinite(deltas).all():
                raise ValueError("invalid position delta stream")
            deltas = deltas.copy() * scale_factor
            deltas[:, 1] *= -1
            if face_y_forward:
                deltas = deltas[:, [1, 0, 2]].copy()
                deltas[:, 1] *= -1
            if not np.isfinite(deltas).all():
                raise ValueError("non-finite converted position deltas")
            coordinates = base.copy()
            coordinates[indices] += deltas
            if mesh.shape_keys is None:
                obj.shape_key_add(name="Basis", from_mix=False)
            key = obj.shape_key_add(name=name, from_mix=False)
            key.data.foreach_set("co", coordinates.ravel())
            key.value = 0.0
            # UE animation curves may contain negative corrective weights.
            key.slider_min = -1.0
            key.slider_max = 1.0
            imported += 1
            names.append({"source": name, "shapeKey": key.name})
            if target.get("hasNormalDeltas"):
                normal_targets.append(name)
        except (ValueError, TypeError, OverflowError) as exc:
            warnings.append(f"Morph {name}: {exc}")
    mesh["ue_morph_target_count"] = imported
    mesh["ue_morph_target_names"] = json.dumps(names, ensure_ascii=False)
    mesh["ue_morph_source_lod"] = lod
    mesh["ue_morph_warnings"] = json.dumps(warnings, ensure_ascii=False)
    if normal_targets:
        mesh["ue_morph_normal_delta_targets"] = json.dumps(normal_targets, ensure_ascii=False)
        mesh["ue_morph_normal_mode"] = "Position shape keys; authored tangent-normal deltas are not applied"
    for warning in warnings:
        print(f"[Unreal morph WARNING] {obj.name}: {warning}")
    return imported
