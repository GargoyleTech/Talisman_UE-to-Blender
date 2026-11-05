using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets.Exports.Material;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Assets.Exports.Texture;
using System.Text.Json;

/// <summary>Optional, conservative filtering of the generic inventory only.</summary>
internal static partial class MaterialTexturePruning
{
    public static Result Read(DefaultFileProvider provider, string assetPath, string? objectPath)
    {
        if (!provider.ReadShaderMaps) return new("disabled", null, []);
        try
        {
            var package = provider.LoadPackage(assetPath);
            var current = string.IsNullOrWhiteSpace(objectPath)
                ? package.GetExports().OfType<UMaterialInterface>().FirstOrDefault()
                : GenericUnreal.ResolveExport<UMaterialInterface>(package, objectPath);
            var visited = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var active = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var protectedPaths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var streaming = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var bindings = new List<Binding>();
            string? shaderSource = null;
            while (current != null)
            {
                if (visited.Count >= 32 || !visited.Add(current.GetPathName())) return new("unknown_hierarchy", null, []);
                foreach (var value in current.GetOrDefault<FTextureParameterValue[]>("TextureParameterValues", []))
                {
                    var info = value.ParameterInfo;
                    bindings.Add(new(value.Name, $"{value.Name}:{info?.Association}:{info?.Index}",
                        value.ParameterValue?.ResolvedObject?.GetPathName()));
                }
                foreach (var value in current.TextureStreamingData) streaming.Add(value.TextureName.Text);
                if (current is UMaterial master)
                    foreach (var reference in master.ReferencedTextures)
                        if (reference?.ResolvedObject is { } resolved) protectedPaths.Add(resolved.GetPathName());

                // Functions can sample unnamed textures. Protect their entire
                // dependency inventory; a missing function invalidates the veto.
                if (current.Owner is { } owner)
                {
                    foreach (var texture in owner.GetExports().OfType<UTexture>()) protectedPaths.Add(texture.GetPathName());
                    for (var index = 0; index < owner.ImportMapLength; index++)
                    {
                        var reference = owner.ResolvePackageIndex(new FPackageIndex(owner, -index - 1));
                        if (reference?.Class?.Name.Text.Contains("MaterialFunction", StringComparison.OrdinalIgnoreCase) == true &&
                            !reference.GetPathName().StartsWith("/Script/", StringComparison.OrdinalIgnoreCase))
                        {
                            var path = reference.GetPathName();
                            var inventory = GenericUnreal.MaterialTextures(provider,
                                GenericUnreal.ResolveAsset(provider, path), path, evaluatePruning: false);
                            if (inventory["warnings"] is IEnumerable<string> warnings && warnings.Any())
                                return new("unknown_function_references", null, []);
                            foreach (var texture in JsonSerializer.SerializeToElement(inventory["textures"]).EnumerateArray())
                                protectedPaths.Add(texture.GetProperty("path").GetString()!);
                        }
                    }
                }

                if (shaderSource == null)
                {
                    var resources = current.LoadedMaterialResources;
                    if (resources?.Count > 0)
                    {
                        foreach (var resource in resources)
                        {
                            if (resource.LoadedShaderMap?.Content is not FMaterialShaderMapContent
                                { MaterialCompilationOutput.UniformExpressionSet: { } uniforms })
                                return new("unknown_shader_data", null, []);
                            // Other texture systems are deliberately outside the
                            // supported named-parameter evidence.
                            if (uniforms.UniformExternalTextureParameters?.Length > 0 || uniforms.VTStacks?.Length > 0)
                                return new("unknown_texture_bindings", null, []);
                            foreach (var group in uniforms.UniformTextureParameters)
                                foreach (var parameter in group ?? [])
                                {
                                    var name = parameter.ParameterInfo?.Name.Text ?? parameter.ParameterName;
                                    if (string.IsNullOrWhiteSpace(name) || name == "None")
                                        return new("unknown_texture_bindings", null, []);
                                    active.Add(name);
                                }
                        }
                        if (active.Count == 0) return new("unknown_shader_data", null, []);
                        shaderSource = current.GetPathName();
                    }
                    else if (current is UMaterialInstance { bHasStaticPermutationResource: true })
                        return new("unknown_shader_data", null, []);
                }
                if (current is not UMaterialInstance instance || instance.Parent == null || instance.Parent.IsNull) break;
                if (!instance.Parent.TryLoad<UMaterialInterface>(out var parent)) return new("unknown_hierarchy", null, []);
                current = parent;
            }
            if (shaderSource == null) return new("unknown_shader_data", null, []);
            return new("evaluated", shaderSource, Decide(bindings, active, protectedPaths, streaming));
        }
        catch
        {
            // Shader readers vary by title. Keep the original inventory on any
            // exception rather than failing a material or assuming inactivity.
            return new("unknown_shader_data", null, []);
        }
    }
}
