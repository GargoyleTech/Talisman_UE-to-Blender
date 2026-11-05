"""Static capture cameras and render-target identities for future material links."""

from ...language import strings

import json
import math

from . import cameras
from .decals import reference_path
from .lights import bool_or_default, float_or_default


COMPONENT_TYPES = {"SceneCaptureComponent2D", "SBSceneCaptureComponent2D", "RSSceneCaptureComponent2D"}


def create_capture_camera(name, props, collection, location_scale=0.01, *, source_id="", component_path="", map_path=""):
    # Capture FOV is horizontal; the render target supplies the pixel aspect.
    # Scene-wide render dimensions must remain under the user's control.
    width = float_or_default(props.get("TextureTargetSizeX"), 0)
    height = float_or_default(props.get("TextureTargetSizeY"), 0)
    have_size = math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0
    converted = {**props, "FieldOfView": props.get("FOVAngle", 90.),
                 "ProjectionMode": props.get("ProjectionType", "Perspective"),
                 "AspectRatio": width / height if have_size else 1.}
    obj = cameras.create_camera_object(name, converted, collection, location_scale)
    obj["ue_scene_capture_2d"] = True
    obj["ue_capture_texture_target"] = reference_path(props.get("TextureTarget"))
    obj["ue_capture_source_id"] = source_id
    obj["ue_capture_component_path"] = component_path
    obj["ue_capture_map"] = map_path
    obj["ue_capture_target_size"] = [int(width), int(height)] if have_size else [0, 0]
    obj["ue_capture_aspect_fallback"] = not have_size
    obj["ue_capture_source"] = str(props.get("CaptureSource", "ESceneCaptureSource::SCS_SceneColorHDR"))
    obj["ue_capture_settings"] = json.dumps(props, ensure_ascii=False)
    custom = bool_or_default(props.get("bUseCustomProjectionMatrix"))
    obj["ue_capture_projection_status"] = (
        strings.MESSAGE_ASSET_CAPTURE_CUSTOM if custom else strings.MESSAGE_ASSET_CAPTURE_STANDARD)
    if not custom and props.get("RenderCalcProjectionMtx") is not None:
        obj["ue_capture_projection_status"] = strings.MESSAGE_ASSET_CAPTURE_GAME
    obj["ue_capture_material_status"] = strings.MESSAGE_ASSET_CAPTURE_MATERIAL
    # Keep identities on the object: its evaluated matrix remains the live
    # future anchor after parenting, editing, animation and save/reload.
    return obj
