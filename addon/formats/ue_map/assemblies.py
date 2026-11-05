"""Read authored prefab records without executing Unreal code or construction scripts."""

from ...language import strings

import json
import math
import re


_COMPONENTS = {"StaticMeshComponent", "SkeletalMeshComponent", "PointLightComponent",
               "SpotLightComponent", "RectLightComponent", "SceneComponent"}
_VECTORS = {"RelativeLocation", "RelativeRotation", "RelativeScale3D", "LightColor"}
_REFERENCES = {"StaticMesh", "SkeletalMesh"}
_NUMBERS = {"Intensity", "AttenuationRadius", "InnerConeAngle", "OuterConeAngle",
            "SourceWidth", "SourceHeight"}


def _reference(value):
    value = value.strip().strip('"')
    if "'" in value:
        value = value.split("'", 1)[1].rstrip("'").strip('"')
    if value.casefold() == "none" or not value:
        return None
    return {"ObjectPath": value, "ObjectName": f"Object'{value}'"}


def _attributes(line):
    return {key: (quoted if quoted else word) for key, quoted, word in
            re.findall(r'(\w+)=(?:"([^"]*)"|([^\s]+))', line)}


def _components(content):
    """Parse explicit components in the bounded T3D subset; never evaluate text."""
    if not isinstance(content, str) or len(content) > 8_000_000:
        raise ValueError(strings.MESSAGE_PREFAB_CONTENT_IS_MISSING_OR_EXCEEDS_THE_8_MB_LIMIT)
    actors, actor, stack = [], None, []
    for raw in content.splitlines():
        line = raw.strip()
        if line.startswith("Begin Actor "):
            if actor is not None:
                raise ValueError(strings.MESSAGE_NESTED_T3D_ACTOR_BLOCK)
            actor = {"name": _attributes(line).get("Name", "Actor"), "objects": {}, "root": ""}
        elif line == "End Actor":
            if actor is None or stack:
                raise ValueError(strings.MESSAGE_UNBALANCED_T3D_ACTOR_BLOCK)
            actors.append(actor)
            if len(actors) > 10_000:
                raise ValueError(strings.MESSAGE_PREFAB_EXCEEDS_THE_10_000_ACTOR_LIMIT)
            actor = None
        elif actor is not None and line.startswith("Begin Object "):
            attrs = _attributes(line)
            name = attrs.get("Name", "Component")
            # Nested subobjects can be non-render data with misleading field names.
            obj = actor["objects"].setdefault(name, {"type": "", "props": {}}) if not stack else None
            if obj is not None and attrs.get("Class"):
                obj["type"] = attrs["Class"].rsplit(".", 1)[-1]
            stack.append((name, obj))
        elif actor is not None and line == "End Object":
            if not stack:
                raise ValueError(strings.MESSAGE_UNBALANCED_T3D_OBJECT_BLOCK)
            stack.pop()
        elif actor is not None and "=" in line:
            key, value = line.split("=", 1)
            if not stack:
                if key == "RootComponent":
                    actor["root"] = value.strip('"')
                continue
            obj = stack[-1][1]
            if obj is None:
                continue
            props = obj["props"]
            if key in _REFERENCES:
                props[key] = _reference(value)
            elif key in _VECTORS:
                vector = {axis: float(number) for axis, number in re.findall(
                    r'(\w+)=([-+\d.eE]+)', value)}
                if any(not math.isfinite(number) for number in vector.values()):
                    raise ValueError(strings.MESSAGE_NON_FINITE_PREFAB_TRANSFORM)
                props[key] = vector
            elif key in _NUMBERS:
                number = float(value)
                if not math.isfinite(number):
                    raise ValueError(strings.MESSAGE_NON_FINITE_PREFAB_LIGHT_VALUE)
                props[key] = number
            elif key == "AttachParent":
                props[key] = value.strip('"')
            elif re.fullmatch(r"OverrideMaterials\(\d+\)", key):
                slot = int(key[18:-1])
                if slot > 255:
                    raise ValueError(strings.MESSAGE_PREFAB_MATERIAL_SLOT_EXCEEDS_255)
                materials = props.setdefault("OverrideMaterials", [])
                materials.extend([None] * (slot + 1 - len(materials)))
                materials[slot] = _reference(value)
    if actor is not None or stack:
        raise ValueError(strings.MESSAGE_UNTERMINATED_T3D_BLOCK)
    return actors


def expand_prefabs(entries):
    """Return fresh entries and recover only templates without serialized members."""
    result = list(entries)
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("Assembly"), dict):
            continue
        assembly = entry["Assembly"]
        if assembly.get("SerializedMembers") or assembly.get("Format") != "T3D":
            continue
        try:
            actors = _components(assembly.get("Content"))
            outer = entry.get("Outer") or {}
            owner = outer.get("ObjectPath", "")
            if not owner:
                raise ValueError(strings.MESSAGE_PREFAB_COMPONENT_HAS_NO_UNAMBIGUOUS_OWNER_PATH)
            root = owner + "." + entry["Name"]
            recovered = []
            for index, actor in enumerate(actors):
                path = f"{owner}.__Prefab_{index}_{actor['name']}"
                supported = {name: obj for name, obj in actor["objects"].items() if obj["type"] in _COMPONENTS}
                root_name = actor["root"]
                # Unknown root semantics require review rather than world-zero objects.
                if root_name not in supported:
                    continue
                for name, obj in supported.items():
                    props = dict(obj["props"])
                    parent = props.pop("AttachParent", None)
                    if name == root_name:
                        parent_path = root
                    elif parent in supported:
                        parent_path = path + "." + parent
                    else:
                        continue
                    props["AttachParent"] = _reference(parent_path)
                    recovered.append({"Type": obj["type"], "SourceType": obj["type"], "Name": name,
                                      "Outer": _reference(path), "Properties": props,
                                      "AttachmentParentOnly": obj["type"] == "SceneComponent",
                                      "PrefabSource": assembly.get("AssetPath", "")})
            result.extend(recovered)
            assembly["RecoveredComponents"] = len(recovered)
            if not recovered:
                assembly["Warning"] = strings.MESSAGE_ASSET_PREFAB_EMPTY
        except (ValueError, TypeError, KeyError) as error:
            assembly["Warning"] = str(error)
    return result


def metadata(assembly):
    return json.dumps({key: value for key, value in assembly.items() if key != "Content"},
                      ensure_ascii=False, separators=(",", ":"))
