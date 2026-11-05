using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Objects.UObject;

/// <summary>Preserve cooked assembly ownership; expand only readable authored data.</summary>
internal static class SceneAssemblyExporter
{
    public static object Prefab(DefaultFileProvider provider, UObject component,
        IReadOnlyDictionary<string, object?> properties, IEnumerable<UObject> exports)
    {
        var owner = component.Outer?.Load();
        var members = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        // Map entries resolve to existing actors. They are authoritative, including
        // intentionally removed members: never rebuild a whole template over them.
        var hasMap = properties.ContainsKey("PrefabInstancesMap");
        void References(object? value)
        {
            if (value is Dictionary<string, object?> dict)
            {
                if (dict.GetValueOrDefault("ObjectPath") is string path) members.Add(path);
                else foreach (var child in dict.Values) References(child);
            }
            else if (value is System.Collections.IEnumerable sequence && value is not string)
                foreach (var child in sequence) References(child);
        }
        References(properties.GetValueOrDefault("PrefabInstancesMap"));
        foreach (var child in owner?.GetOrDefault<FPackageIndex[]>("Children", []) ?? [])
            if (child.ResolvedObject is { } resolved) members.Add(resolved.GetPathName());
        // Prefabricator actors often serialize their children via component
        // attachments rather than the actor's Children array.
        var pathName = component.GetPathName();
        foreach (var export in exports)
            if (!ReferenceEquals(export, component) && export.GetOrDefault<FPackageIndex?>("AttachParent", null)?.ResolvedObject?.GetPathName() == pathName)
                members.Add(export.Outer?.GetPathName() ?? export.GetPathName());
        var result = new Dictionary<string, object?> { ["Kind"] = "Prefab", ["Members"] = members.Order().ToArray(),
            ["SerializedMembers"] = hasMap || members.Count > 0 };
        try
        {
            UObject? asset = null;
            // Only resolve a template when it is needed. Most cooked prefabs have
            // already materialized their children and must not load it again.
            if (result["SerializedMembers"] is true) return result;
            var visited = new HashSet<UObject>(); var current = component;
            while (current is not null && visited.Add(current))
            {
                if (current.Properties.Any(p => p.Name.Text == "Prefab"))
                { asset = current.GetOrDefault<FPackageIndex?>("Prefab", null)?.Load(); break; }
                if (current.Properties.Any(p => p.Name.Text == "PrefabAssetInterface"))
                {
                    var soft = current.GetOrDefault<FSoftObjectPath?>("PrefabAssetInterface", null);
                    if (soft.HasValue && !string.IsNullOrEmpty(soft.Value.AssetPathName.Text))
                    {
                        var path = soft.Value.AssetPathName.Text;
                        asset = GenericUnreal.ResolveExport<UObject>(provider.LoadPackage(GenericUnreal.ResolveAsset(provider, path)), path);
                    }
                    break;
                }
                current = current.Template?.Load();
            }
            if (asset is null) { result["Warning"] = "No readable prefab template or serialized members."; return result; }
            result["AssetPath"] = asset.GetPathName();
            if (asset.GetOrDefault<string?>("PrefabContent", null) is { } content)
            { result["Format"] = "T3D"; result["Content"] = content; }
            else
            {
                // Retain structured templates for inspection; executing generated
                // classes or guessing construction-script results is not safe.
                result["Format"] = asset.ExportType;
                result["Warning"] = "Template requires construction or structured prefab expansion; no serialized members were found.";
            }
        }
        catch (Exception error) { result["Warning"] = error.Message; }
        return result;
    }

    public static IEnumerable<object> Containers(IEnumerable<UObject> exports, Func<object?, object?> convert)
    {
        foreach (var export in exports.Where(export => export.ExportType is "EndAssetActor" or "TresInstanceActor"))
            yield return new Dictionary<string, object?> {
                ["Type"] = "SceneAssembly", ["SourceType"] = export.ExportType, ["ObjectPath"] = export.GetPathName(),
                ["Role"] = export.ExportType == "EndAssetActor" ? "ResourceReferences" : "SerializedInstanceChildren",
                ["RootComponent"] = convert(export.GetOrDefault<FPackageIndex?>("RootComponent", null)),
                ["InstanceComponents"] = convert(export.GetOrDefault<FPackageIndex[]>("InstanceComponents", [])),
                ["AssetUserData"] = convert(export.GetOrDefault<FPackageIndex[]>("AssetUserData", [])),
            };
    }
}
