"""Persistent, user-triggered sublevel loading; no background handlers or keys."""
import hashlib
import itertools
import json
import math

import bpy

from ...core.blender.reporting import SQEX_LoggedOperator, report
from ...language import strings
from .map_import import collect_level_streaming_asset_paths


_OPTIONS = ("cue4parse_profile", "path_filter", "import_lights", "lod_mode", "import_originals", "import_sway", "lod_quality", "lod_level",
            "nanite_mode", "max_nanite_triangles", "nanite_cache_mb", "import_niagara")


def validate_source(operator, session):
    expected = getattr(operator, "expected_streaming_source", "")
    if expected and expected != session.cache_namespace:
        raise ValueError("The game profile or source settings changed. Reimport the parent map to create new loading regions")


def _references(value):
    if isinstance(value, str):
        if value and value != "None":
            yield value
    elif isinstance(value, list):
        for item in value:
            yield from _references(item)
    elif isinstance(value, dict):
        for name in ("AssetPathName", "ObjectPath", "PackageNameToLoad", "WorldAsset"):
            if name in value:
                yield from _references(value[name])


def _bounds(record):
    try:
        low, high = record["boundsWorldMin"], record["boundsWorldMax"]
        if len(low) == len(high) == 3 and all(math.isfinite(float(v)) for v in (*low, *high)):
            if all(float(a) <= float(b) for a, b in zip(low, high)):
                return list(low), list(high)
    except (KeyError, TypeError, ValueError):
        pass
    return None


def region_records(queue, entries, probe):
    """Return authored boxes first, then unresolved/unbounded map markers."""
    records, covered = [], set()
    for volume in probe.get("streamingVolumes") or []:
        props = volume.get("properties") or {}
        if props.get("bDisabled") or props.get("bEditorPreVisOnly"):
            continue
        references = list(_references(volume.get("mapPaths") or props.get("StreamingLevels") or []))
        paths = list(dict.fromkeys(queue.resolve(ref) or ref for ref in references))
        if not paths:
            continue
        covered.update(path.casefold() for path in paths)
        records.append(dict(name=volume.get("name") or "Loading region", paths=paths,
                            bounds=_bounds(volume), references=references))
    for reference in collect_level_streaming_asset_paths(entries):
        path = queue.resolve(reference) or reference
        if path.casefold() in covered:
            continue
        covered.add(path.casefold())
        records.append(dict(name=path.rsplit("/", 1)[-1].split(".")[0], paths=[path],
                            bounds=None, references=[reference]))
    return records


def _settings(operator):
    from .package_importer import MAP_OPTION_NAMES
    result = {}
    for name in (*MAP_OPTION_NAMES, *_OPTIONS):
        value = getattr(operator, name, None)
        if isinstance(value, (str, bool, int, float)):
            result[name] = value
    result.update(recursive_import=True, defer_streaming_maps=True)
    return result


def _map_key(source, scale, path):
    return hashlib.sha256(json.dumps([source, float(scale), path.casefold()]).encode()).hexdigest()


def _loaded(scene):
    try:
        value = json.loads(scene.get("ue_loaded_streaming_maps", "[]"))
        return set(value) if isinstance(value, list) else set()
    except (ValueError, TypeError):
        return set()


def create_regions(context, operator, session, queue, virtual_path, entries):
    """Called only after the selected parent map has imported successfully."""
    if not (operator.recursive_import and operator.defer_streaming_maps):
        return 0
    source = session.cache_namespace
    scale = operator.scale_factor
    loaded = _loaded(context.scene)
    loaded.add(_map_key(source, scale, virtual_path))
    context.scene["ue_loaded_streaming_maps"] = json.dumps(sorted(loaded))
    try:
        probe = session.streaming_probe(virtual_path)
    except Exception as exc:
        probe = {}
        print(f"[Loading regions] Bounds unavailable for {virtual_path}: {exc}")
    records = region_records(queue, entries, probe)
    if not records:
        return 0
    collection_key = _map_key(source, scale, virtual_path)
    collection = next((c for c in bpy.data.collections if c.get("ue_loading_region_owner") == collection_key), None)
    if collection is None:
        collection = bpy.data.collections.new(virtual_path.rsplit("/", 1)[-1] + " Loading Regions")
        context.scene.collection.children.link(collection)
        collection["ue_loading_region_owner"] = collection_key
    settings = json.dumps(_settings(operator), sort_keys=True)
    count = 0
    for index, record in enumerate(records):
        identity = hashlib.sha256(json.dumps([collection_key, record["name"], record["paths"]]).encode()).hexdigest()
        obj = next((o for o in collection.objects if o.get("ue_loading_region_id") == identity), None)
        if obj is not None:
            continue
        bounds = record["bounds"]
        if bounds:
            lo, hi = bounds
            points = list(itertools.product(*zip(lo, hi)))
            center = tuple((a + b) * 0.5 for a, b in zip(lo, hi))
            vertices = [((x - center[0]) * scale, -(y - center[1]) * scale, (z - center[2]) * scale) for x, y, z in points]
            edges = [(a, b) for a in range(8) for b in range(a + 1, 8) if (a ^ b) in (1, 2, 4)]
            mesh = bpy.data.meshes.new(record["name"] + " Region Bounds")
            mesh.from_pydata(vertices, edges, [])
            obj = bpy.data.objects.new(record["name"] + " [Load region]", mesh)
            obj.location = (center[0] * scale, -center[1] * scale, center[2] * scale)
            obj.display_type = "WIRE"
        else:
            obj = bpy.data.objects.new(record["name"] + " [Map reference; bounds unavailable]", None)
            obj.empty_display_type = "CUBE"
            obj.empty_display_size = max(scale * 100, 0.1)
            obj.location = (index * max(scale * 250, 0.25), 0, 0)
        collection.objects.link(obj)
        obj.hide_render = True
        obj.show_in_front = True
        obj.color = (0.15, 0.65, 1, 1)
        obj["ue_loading_region_id"] = identity
        obj["ue_loading_region_source"] = source
        obj["ue_loading_region_parent_map"] = virtual_path
        obj["ue_loading_region_maps"] = json.dumps(record["paths"])
        obj["ue_loading_region_references"] = json.dumps(record["references"])
        obj["ue_loading_region_bounds_known"] = bool(bounds)
        if bounds:
            obj["ue_loading_region_bounds_ue"] = json.dumps(bounds)
        identifier = operator.bl_idname
        if "." not in identifier and "_OT_" in identifier:
            namespace, name = identifier.split("_OT_", 1)
            identifier = namespace.lower() + "." + name
        obj["ue_loading_region_importer"] = identifier
        obj["ue_loading_region_options"] = settings
        obj["ue_loading_region_scale"] = scale
        obj["ue_loading_region_state"] = "UNLOADED"
        count += 1
    return count


def load_regions(context, objects, *, force=False, run_import=None):
    """Public backend shared by the Object menu and a future sidebar."""
    from .package_importer import MAP_OPTION_NAMES
    allowed_options = set((*MAP_OPTION_NAMES, *_OPTIONS))
    loaded = _loaded(context.scene)
    successes, skipped, errors = 0, 0, []
    for obj in objects:
        try:
            identifier = obj["ue_loading_region_importer"]
            namespace, name = identifier.split(".", 1)
            rna_name = namespace.upper() + "_OT_" + name
            cls = bpy.types.Operator.bl_rna_get_subclass_py(rna_name)
            if cls is None or not hasattr(cls, "_map_source"):
                raise ValueError("The original Talisman map importer is unavailable")
            options = json.loads(obj["ue_loading_region_options"])
            options = {k: v for k, v in options.items() if k in allowed_options}
            options.update(recursive_import=True, defer_streaming_maps=True)
            paths = json.loads(obj["ue_loading_region_maps"])
            if not isinstance(paths, list) or not all(isinstance(p, str) and p for p in paths):
                raise ValueError("The loading region has invalid map references")
            obj["ue_loading_region_state"] = "LOADING"
            failed = False
            for path in paths:
                key = _map_key(obj["ue_loading_region_source"], obj["ue_loading_region_scale"], path)
                if key in loaded and not force:
                    skipped += 1
                    continue
                call = run_import or getattr(getattr(bpy.ops, namespace), name)
                try:
                    result = call("EXEC_DEFAULT", virtual_path=path,
                                  expected_streaming_source=obj["ue_loading_region_source"], **options)
                except Exception as exc:
                    result = {"CANCELLED"}
                    errors.append(str(exc))
                if result != {"FINISHED"}:
                    # An importer may discover regions before a later stage
                    # fails. Never let that provisional marker suppress retry.
                    loaded.discard(key)
                    persisted = _loaded(context.scene)
                    persisted.discard(key)
                    context.scene["ue_loaded_streaming_maps"] = json.dumps(sorted(persisted))
                    failed = True
                    errors.append(path)
                    continue
                loaded.add(key)
                # Merge descendants' updates instead of overwriting them.
                loaded.update(_loaded(context.scene))
                context.scene["ue_loaded_streaming_maps"] = json.dumps(sorted(loaded))
                successes += 1
            obj["ue_loading_region_state"] = "FAILED" if failed else "LOADED"
        except Exception as exc:
            obj["ue_loading_region_state"] = "FAILED"
            obj["ue_loading_region_error"] = str(exc)
            errors.append(str(exc))
    return successes, skipped, errors


class OBJECT_OT_load_talisman_map_regions(SQEX_LoggedOperator):
    bl_idname = "object.talisman_load_map_regions"
    bl_label = strings.LABEL_LOAD_STREAMING_MAPS
    bl_description = "Import maps associated with selected loading regions and discover their child regions"
    bl_options = {"REGISTER", "UNDO"}

    force_reload: bpy.props.BoolProperty(name=strings.LABEL_RELOAD_STREAMING_MAPS, default=False,
        description=strings.MAP_RELOAD_STREAMING_MAPS)

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(o.get("ue_loading_region_maps") for o in context.selected_objects)

    def execute(self, context):
        regions = [o for o in context.selected_objects if o.get("ue_loading_region_maps")]
        count, skipped, errors = load_regions(context, regions, force=self.force_reload)
        report(self, {"WARNING"} if errors else {"INFO"},
               strings.MESSAGE_LOADED_STREAMING_MAPS.format(count=count, skipped=skipped, failed=len(errors)))
        for error in errors:
            print(f"[Loading regions] {error}")
        return {"FINISHED"} if count or skipped else {"CANCELLED"}


CLASSES = (OBJECT_OT_load_talisman_map_regions,)
