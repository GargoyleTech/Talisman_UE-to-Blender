"""Mounted CUE4Parse sessions and package request transport.

Callers provide a game profile; the runtime does not select a title.
"""

from __future__ import annotations

from ...language import strings

import json
import hashlib
import os
import subprocess
import tempfile
import time
from pathlib import Path

import bpy

from ...core.blender.material_nodes import load_packed_image, image_meets_texture_request
from ...core.blender.import_cache import (
    ImportCache, find_datablock, import_cache_scope, live_datablock, remember_datablock,
)

from ...core.bridge import gargoyle_command
from ...core.profiles import GamePaths
from .paths import _texture_package_path
from .binary_geometry import load_binary_animation, load_binary_geometry
from ..ue_map.instance_geometry import load_map_instances


class BridgeRequestError(RuntimeError):
    """Keep the original bridge response available for internal decisions."""

    def __init__(self, message):
        self.bridge_message = message or ""
        super().__init__(strings.localize_bridge_message(self.bridge_message))


def _gargoyle_command(
    game_root: str,
    oodle_dll: str,
    usmap_path: str,
    output_json: str,
    profile,
    aes_key: str = "",
    **options,
) -> list[str]:
    return gargoyle_command(
        Path(__file__).resolve().parents[2],
        profile,
        GamePaths(game_root, oodle_dll, usmap_path, aes_key),
        output_json,
        **options,
    )


def _run_gargoyle(
    game_root: str,
    oodle_dll: str,
    usmap_path: str,
    *,
    path_filter: str = "",
    asset_path: str = "",
    raw_output: str = "",
    summary: bool = False,
    profile,
    aes_key: str = "",
) -> dict:
    output_handle = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    output_path = output_handle.name
    output_handle.close()
    command = _gargoyle_command(
        game_root,
        oodle_dll,
        usmap_path,
        output_path,
        path_filter=path_filter,
        asset_path=asset_path,
        raw_output=raw_output,
        summary=summary,
        profile=profile,
        aes_key=aes_key,
    )
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if completed.returncode:
            detail = completed.stderr.strip() or completed.stdout.strip()
            raise BridgeRequestError(
                detail or strings.MESSAGE_BRIDGE_EXITED_WITH_CODE.format(returncode=(completed.returncode))
            )
        with open(output_path, encoding="utf-8-sig") as stream:
            return json.load(stream)
    finally:
        try:
            os.remove(output_path)
        except OSError:
            pass


def _run_gargoyle_asset_request(
    game_root: str,
    oodle_dll: str,
    usmap_path: str,
    payload: dict,
    *,
    profile,
    aes_key: str = "",
) -> dict:
    """Run one short-lived asset-server request (used by package pickers)."""
    command = _gargoyle_command(
        game_root,
        oodle_dll,
        usmap_path,
        "-",
        profile=profile,
        aes_key=aes_key,
        operation="asset-server",
    )
    completed = subprocess.run(
        command,
        input=json.dumps(payload) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise BridgeRequestError(detail or strings.MESSAGE_BRIDGE_EXITED_WITH_CODE.format(returncode=(completed.returncode)))
    response_line = next(
        (line for line in completed.stdout.splitlines() if line.strip()), ""
    )
    if not response_line:
        raise RuntimeError(
            strings.MESSAGE_THE_PACKAGE_BRIDGE_RETURNED_NO_RESPONSE_WHILE_INDEXING_MESHES
        )
    response = json.loads(response_line)
    if not response.get("ok"):
        details = response.get("errorDetails")
        if details:
            print(
                "[Talisman bridge ERROR] Asset-server request failed:\n" + str(details)
            )
        raise BridgeRequestError(response.get("error") or strings.MESSAGE_PACKAGE_MESH_INDEXING_FAILED)
    return response


class PackageAssetSession:
    """Keep CUE4Parse mounted for a complete multi-asset import batch."""

    UMAP_RESTART_WORKING_SET_MB = 2048

    def __init__(
        self,
        game_root: str,
        oodle_dll: str,
        usmap_path: str,
        *,
        profile,
        aes_key: str = "",
        max_texture_resolution: int = 0,
        texture_mip_offset: int = 0,
        import_textures: bool = True,
    ):
        self.game_root = game_root
        self.oodle_dll = oodle_dll
        self.usmap_path = usmap_path
        self.profile = profile
        self.aes_key = aes_key
        self.max_texture_resolution = max(0, int(max_texture_resolution))
        self.texture_mip_offset = max(-16, min(0, int(texture_mip_offset)))
        source = [os.path.normcase(os.path.abspath(game_root)), profile.key,
                  os.path.normcase(os.path.abspath(usmap_path)) if usmap_path else ""]
        self.cache_namespace = hashlib.sha256(json.dumps(source).encode()).hexdigest()
        self.texture_namespace = self.cache_namespace
        self.import_textures = import_textures
        if not import_textures:
            self.texture_namespace += ":no-textures"
        self.process = None
        self.cache: dict[str, bpy.types.Image | None] = {}
        self.material_cache: dict[str, dict] = {}
        self.bnm_asset_cache: dict[str, dict] = {}
        self.loaded = 0
        self.failed = 0
        self._import_datablocks = ImportCache()
        self._datablock_scope = None
        self._animation_tempdir = None
        self._texture_tempdir = None
        self.request_seconds = {}
        self.request_counts = {}
        self.bridge_restarts = 0

    def __enter__(self):
        self._import_datablocks = ImportCache()
        self._start_process()
        self._datablock_scope = import_cache_scope(self._import_datablocks)
        self._datablock_scope.__enter__()
        return self

    def _start_process(self):
        command = _gargoyle_command(
            self.game_root,
            self.oodle_dll,
            self.usmap_path,
            "-",
            profile=self.profile,
            aes_key=self.aes_key,
            operation="asset-server",
        )
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

    def _stop_process(self):
        if self.process is not None:
            try:
                self.process.stdin.close()
                self.process.wait(timeout=10)
            except Exception:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except Exception:
                    self.process.kill()
            finally:
                self.process = None

    def __exit__(self, _exc_type, _exc, _traceback):
        try:
            self._stop_process()
        finally:
            if self._animation_tempdir is not None:
                self._animation_tempdir.cleanup()
                self._animation_tempdir = None
            if self._texture_tempdir is not None:
                self._texture_tempdir.cleanup()
                self._texture_tempdir = None
            if self._datablock_scope is not None:
                self._datablock_scope.__exit__(_exc_type, _exc, _traceback)
                self._datablock_scope = None
        if self.loaded or self.failed:
            print(
                f"Package textures: {self.loaded} packed image(s), {self.failed} failed"
            )

    def release_batch_memory(self, *, force=False) -> dict:
        """Collect under memory pressure, or force cleanup, and recycle if needed."""
        threshold_bytes = self.UMAP_RESTART_WORKING_SET_MB * 1024 * 1024
        response = self.request(
            {
                "action": "release_batch_memory",
                "restartThresholdBytes": threshold_bytes,
                "force": force,
            }
        )
        memory = response.get("memory") or {}
        if memory.get("restartRecommended"):
            working_set_mb = int(memory.get("workingSetBytes") or 0) / (1024 * 1024)
            print(
                f"Package bridge retained {working_set_mb:,.0f} MiB after cleanup; "
                "recycling it before the next map."
            )
            self._stop_process()
            self._start_process()
            self.bridge_restarts += 1
        return memory

    def request(self, payload: dict, *, report_errors: bool = True) -> dict:
        start = time.perf_counter()
        try:
            return self._request(payload, report_errors=report_errors)
        finally:
            action = payload.get("action", "texture")
            self.request_seconds[action] = self.request_seconds.get(action, 0.0) + time.perf_counter() - start
            self.request_counts[action] = self.request_counts.get(action, 0) + 1

    def performance_summary(self):
        """Import-scoped timings for diagnostics; no request/asset payloads retained."""
        return {"bridgeSeconds": dict(self.request_seconds), "bridgeRequests": dict(self.request_counts),
                "bridgeRestarts": self.bridge_restarts}

    def _request(self, payload: dict, *, report_errors: bool = True) -> dict:
        if self.process is None or self.process.poll() is not None:
            raise RuntimeError(strings.MESSAGE_THE_PACKAGE_BRIDGE_IS_NOT_RUNNING)
        self.process.stdin.write(json.dumps(payload) + "\n")
        self.process.stdin.flush()
        response_line = self.process.stdout.readline()
        if not response_line:
            raise RuntimeError(strings.MESSAGE_THE_PACKAGE_BRIDGE_STOPPED_UNEXPECTEDLY)
        response = json.loads(response_line)
        if not response.get("ok"):
            details = response.get("errorDetails")
            if details and report_errors:
                print("[Talisman bridge ERROR] " + str(details))
            raise BridgeRequestError(response.get("error") or strings.MESSAGE_UNKNOWN_PACKAGE_BRIDGE_ERROR)
        return response

    def extract_raw(
        self,
        asset_path: str,
        output_path: str,
        *,
        report_errors: bool = True,
    ) -> None:
        self.request(
            {"action": "raw", "assetPath": asset_path, "output": output_path},
            report_errors=report_errors,
        )

    def import_names(self, asset_path: str) -> list[str | None]:
        response = self.request({"action": "metadata", "assetPath": asset_path})
        return response.get("importNames") or []

    def kdi_asset(self, asset_path: str) -> dict:
        return self.request({"action": "kdi", "assetPath": asset_path}).get("kdi") or {}

    def bnm_asset(self, asset_path: str, *, report_errors: bool = True) -> dict:
        """Return one raw Bonamik asset, cached for the current import session."""
        cache_key = asset_path.casefold()
        if cache_key not in self.bnm_asset_cache:
            self.bnm_asset_cache[cache_key] = (
                self.request(
                    {"action": "bnm", "assetPath": asset_path},
                    report_errors=report_errors,
                ).get("bnm")
                or {}
            )
        return self.bnm_asset_cache[cache_key]

    def skeleton_asset(self, asset_path: str) -> dict:
        return (
            self.request({"action": "skeleton", "assetPath": asset_path}).get(
                "skeleton"
            )
            or {}
        )

    def animation_asset(self, asset_path: str, *, report_errors: bool = True) -> dict:
        if self._animation_tempdir is None:
            self._animation_tempdir = tempfile.TemporaryDirectory(prefix="talisman_anim_")
        directory = self._animation_tempdir.name
        payload = (
            self.request(
                {"action": "animation", "assetPath": asset_path, "animationOutput": directory},
                report_errors=report_errors,
            ).get("animation")
            or {}
        )
        return load_binary_animation(payload, directory)

    def find_files(
        self,
        *,
        prefix: str | None = None,
        contains: str | None = None,
        suffix: str | None = None,
        suffixes: list[str] | tuple[str, ...] | None = None,
        check_export_types: bool = False,
    ) -> dict:
        payload: dict[str, object] = {"action": "find_files"}
        if prefix:
            payload["prefix"] = prefix
        if contains:
            payload["contains"] = contains
        if suffix:
            payload["suffix"] = suffix
        if suffixes:
            payload["suffixes"] = list(suffixes)
        if check_export_types:
            payload["checkExportTypes"] = True
        return self.request(payload)

    def static_mesh(self, asset_path: str) -> dict:
        return self._mesh_geometry("static_mesh", "staticMesh", asset_path)

    def _mesh_geometry(self, action, field, asset_path, *, report_errors=True):
        with tempfile.TemporaryDirectory(prefix="talisman_geometry_") as directory:
            payload = self.request({"action": action, "assetPath": asset_path,
                                    "geometryOutput": directory}, report_errors=report_errors).get(field) or {}
            return load_binary_geometry(payload, directory)

    def material_instance(self, asset_path: str, *, report_errors: bool = True) -> dict:
        cache_key = asset_path.casefold()
        if cache_key not in self.material_cache:
            self.material_cache[cache_key] = (
                self.request({"action": "material", "assetPath": asset_path}, report_errors=report_errors).get(
                    "material"
                )
                or {}
            )
        return self.material_cache[cache_key]

    def niagara_asset(self, asset_path: str) -> dict:
        """Return the gargoyle's partial Niagara report for one system package."""
        return (
            self.request({"action": "niagara", "assetPath": asset_path}).get("niagara")
            or {}
        )

    def skeletal_mesh(self, asset_path: str, *, report_errors: bool = True) -> dict:
        return self._mesh_geometry("skeletal_mesh", "skeletalMesh", asset_path,
                                   report_errors=report_errors)

    def skeleton_bone_usage(self, asset_path: str, search_path: str) -> dict:
        return (
            self.request(
                {
                    "action": "skeleton_bone_usage",
                    "assetPath": asset_path,
                    "searchPath": search_path,
                }
            ).get("skeletonBoneUsage")
            or {}
        )

    def skeleton_users(self, asset_path: str, search_path: str) -> list[dict]:
        """Return package SkeletalMeshes that use one Skeleton in its model family."""
        return (
            self.request(
                {
                    "action": "skeleton_users",
                    "assetPath": asset_path,
                    "searchPath": search_path,
                }
            ).get("users")
            or []
        )

    def umap_actors(self, asset_path: str) -> dict:
        return self._map_data("umap_actors", asset_path)[1]

    def collision_mesh(self, asset_path: str) -> dict:
        """Load native Rebirth collision through the bounded binary transport."""
        with tempfile.TemporaryDirectory(prefix="talisman_collision_") as directory:
            response = self.request({"action": "collision_mesh", "assetPath": asset_path,
                                     "geometryOutput": directory})
            return load_binary_geometry(response.get("collisionMesh") or {}, directory)

    def landscape_mesh(self, info: dict, lod: int = 0) -> dict:
        from ..ue_map.landscapes import load_landscape
        with tempfile.TemporaryDirectory(prefix="talisman_landscape_") as directory:
            response = self.request({"action": "landscape", "assetPath": info["sourceMap"],
                                     "objectPath": info["objectPath"], "lod": lod, "landscapeOutput": directory})
            return load_landscape(response.get("landscape") or {}, directory)

    def umap_data(self, asset_path: str, *, include_niagara=False) -> tuple[list[str | None], dict]:
        return self._map_data("umap_data", asset_path, include_niagara=include_niagara)

    def _map_data(self, action, asset_path, *, include_niagara=False):
        with tempfile.TemporaryDirectory(prefix="talisman_instances_") as directory:
            request = {"action": action, "assetPath": asset_path, "instanceOutput": directory}
            if include_niagara:
                request["includeNiagara"] = True
            response = self.request(request)
            actors = load_map_instances(response.get("umapActors") or {}, directory)
            return response.get("importNames") or [], actors

    def streaming_probe(self, asset_path: str) -> dict:
        return (
            self.request({"action": "streaming_probe", "assetPath": asset_path}).get(
                "streamingProbe"
            )
            or {}
        )

    def cutscene_asset(self, asset_path: str) -> dict:
        """Decode an EndCinemaSequence package into FModel-compatible exports."""
        return (
            self.request({"action": "cutscene", "assetPath": asset_path}).get(
                "cutscene"
            )
            or {}
        )

    def kh_matinee_asset(self, asset_path: str) -> dict:
        """Decode a Kingdom Hearts legacy Matinee cutscene-map package."""
        return (
            self.request({"action": "kh_matinee", "assetPath": asset_path}).get(
                "matinee"
            )
            or {}
        )

    def color_lut(self, game_path):
        """Load a full-resolution HDR color cube as a packed 2D slice atlas."""
        if not self.import_textures:
            return None
        import numpy as np
        key = game_path.casefold()
        existing = next((image for image in bpy.data.images
                         if image.get("ue_lut_path", "").casefold() == key
                         and image.get("ue_texture_namespace") == self.texture_namespace), None)
        if existing is not None:
            return existing
        asset_path, name = _texture_package_path(game_path, profile=self.profile)
        with tempfile.TemporaryDirectory(prefix="talisman_lut_") as directory:
            output = os.path.join(directory, "lut.rgba")
            info = self.request({"action": "color_lut", "assetPath": asset_path,
                                 "lutOutput": output})["colorLut"]
            size = int(info["size"])
            pixels = np.fromfile(output, dtype="<f4")
        if pixels.size != size ** 3 * 4 or not np.isfinite(pixels).all():
            raise ValueError(strings.MESSAGE_INVALID_HDR_LUT_SAMPLE_DATA)
        # X is red, Y green, Z blue. Put blue slices beside one another.
        atlas = pixels.reshape(size, size, size, 4).transpose(1, 0, 2, 3).copy()
        atlas[..., 3] = 1.0  # Texture3D's unused alpha is zero in shipped LUTs.
        image = bpy.data.images.new(name + " LUT", width=size * size, height=size,
                                    alpha=True, float_buffer=True)
        image.colorspace_settings.name = "Non-Color"
        image.pixels.foreach_set(atlas.ravel())
        image["ue_lut_size"] = size
        image["ue_lut_path"] = game_path
        image["ue_texture_namespace"] = self.texture_namespace
        image.use_fake_user = True
        image.pack()
        return image

    @property
    def texture_request_options(self):
        return {"maxTextureResolution": self.max_texture_resolution,
                "textureMipOffset": self.texture_mip_offset}

    def __call__(self, game_path: str):
        if not self.import_textures:
            return None
        cache_key = game_path.casefold()
        if cache_key in self.cache:
            image = self.cache[cache_key]
            if image is None or (live_datablock("images", image) and image_meets_texture_request(
                    image, self.max_texture_resolution, self.texture_mip_offset)):
                return image
            del self.cache[cache_key]

        existing = find_datablock("images", "package-texture", (self.texture_namespace, cache_key),
                                  lambda item: (item.get("ue_texture_namespace"),
                                                item.get("ue_virtual_path", "").casefold()), self)

        if existing is not None and image_meets_texture_request(
                existing, self.max_texture_resolution, self.texture_mip_offset):
            self.cache[cache_key] = existing
            return existing

        temp_path = ""
        try:
            asset_path, image_name = _texture_package_path(
                game_path, profile=self.profile
            )
            # Reuse one session temp folder while retaining the DDS's game name
            # so Blender records the game asset's basename when packing.
            if self._texture_tempdir is None:
                self._texture_tempdir = tempfile.TemporaryDirectory(prefix="ff7r_texture_")
            temp_path = os.path.join(self._texture_tempdir.name, f"{image_name}.dds")
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except OSError:
                pass
            response = self.request(
                {
                    "action": "texture",
                    "assetPath": asset_path,
                    "ddsOutput": temp_path,
                    **self.texture_request_options,
                }
            )
            dds_info = response.get("dds") or {}
            if int(dds_info.get("byteLength") or 0) <= 0:
                raise RuntimeError(
                    strings.MESSAGE_CUE4PARSE_RETURNED_NO_USABLE_IMAGE_PAYLOAD_FOR.format(value=(dds_info.get('pixelFormat', strings.MESSAGE_UNKNOWN_FORMAT)))
                )
            image = load_packed_image(
                dds_info.get("output") or temp_path,
                image_name,
                metadata={
                    "ue_virtual_path": game_path,
                    "ff7r_pixel_format": dds_info.get("pixelFormat", ""),
                    **({"ue_texture_srgb": dds_info["srgb"]} if isinstance(dds_info.get("srgb"), bool) else {}),
                    "ue_texture_namespace": self.texture_namespace,
                    "ue_texture_mip_index": dds_info.get("mipIndex", -1),
                    "ue_max_texture_resolution": self.max_texture_resolution,
                    "ue_texture_mip_offset": self.texture_mip_offset,
                    "ue_texture_source_width": dds_info.get("sourceWidth", dds_info.get("width", 1)),
                    "ue_texture_source_height": dds_info.get("sourceHeight", dds_info.get("height", 1)),
                },
                max_resolution=self.max_texture_resolution,
                existing=existing,
            )
            self.cache[cache_key] = image
            remember_datablock("images", image, self)
            self.loaded += 1
            return image
        except Exception as exc:
            print(
                f"  Warning: package texture '{game_path}' could not be loaded: {exc}"
            )
            self.cache[cache_key] = None
            self.failed += 1
            return None
        finally:
            if temp_path:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
