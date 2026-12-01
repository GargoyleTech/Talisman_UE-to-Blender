"""Verified scene-depth bindings for Security Breach waterfall shaders.

The cooked shader fingerprint fixes the resource slots and View layout.  Other
shaders must not inherit these bindings merely because they use scene depth.
"""

import hashlib

from ...scene_bindings import SCENE_GEOMETRY_PLACEHOLDER


_SHADERS = frozenset({
    "517304c43ba21b71ea1fe246ef0e516953151b02770904527f37dff1d5db02a3",
    "fe913343e33e4a59236de394d826eb9b302cc6e5e1ec5eb11824c2766987c431",
})


def bind(shader, buffers, uniforms):
    """Return the preview settings for a recognized shader, otherwise nothing."""
    digest = shader["source"].get("shader_sha256")
    if digest not in _SHADERS or hashlib.sha256(shader["payload"]).hexdigest() != digest:
        return {}
    classes = shader["resource"].get("data_interface_classes") or []
    if (buffers.count("View") != 1 or "SceneTexturesStruct" not in buffers
            or not any(cls.endswith("NiagaraDataInterfaceCollisionQuery") for cls in classes)):
        raise ValueError("Unexpected Security Breach scene-depth shader bindings")

    view_slot = buffers.index("View")
    for index in (*range(4), *range(48, 52), 65, 66, 70):
        for axis in "xyzw":
            uniforms[f"cb{view_slot}[{view_slot}][{index}].{axis}"] = {
                "input": f"scene_view_{index}_{axis}"
            }
    return {
        "scene_textures": {
            "t0": {"channel": "depth", "sampler": "s0"},
            "t1": {"channel": "normal", "sampler": "s0"},
        },
        "scene_view": {"geometry": SCENE_GEOMETRY_PLACEHOLDER, "stencil": None},
    }
