using CUE4Parse.UE4.Assets.Exports.Animation;
using CUE4Parse.UE4.Objects.Core.Math;

static FMorphTargetDelta Delta(uint index, float x = 1) => new(new FVector(x, 2, 3), new FVector(0, 0, 1), index);
var model = new FMorphTargetLODModel { NumBaseMeshVerts = 2, Vertices = [Delta(4), Delta(1)] };
var target = GenericMorphExporter.Build("Smile", model, 2, 5);
if (target.baseVertexCount != 5 || target.lodIndex != 2 || target.sourceIndices[0] != 4 ||
    target.positionDeltas[0][1] != 2 || !target.hasNormalDeltas)
    throw new Exception("Sparse morph LOD/render indices or UE-space deltas changed.");

void Reject(FMorphTargetDelta[] vertices)
{
    try { GenericMorphExporter.Build("Invalid", new() { Vertices = vertices }, 0, 5); }
    catch (InvalidDataException) { return; }
    throw new Exception("Malformed morph was accepted.");
}
Reject([Delta(5)]);
Reject([Delta(1), Delta(1)]);
Reject([Delta(1, float.NaN)]);
Console.WriteLine("MORPH_EXPORT_TESTS_OK");

// Optional read-only game check. Keys are read in-process from a private file
// and never written to the result or supplied on a command line.
if (args.Length >= 4)
{
    using var document = System.Text.Json.JsonDocument.Parse(File.ReadAllText(args[0]));
    var config = document.RootElement.GetProperty(args[1]);
    string Setting(string name) => config.TryGetProperty(name, out var value) ? value.GetString() ?? "" : "";
    CUE4Parse.Compression.OodleHelper.Initialize(Setting("oodle"));
    using var provider = new CUE4Parse.FileProvider.DefaultFileProvider(Setting("root"), SearchOption.AllDirectories,
        new CUE4Parse.UE4.Versions.VersionContainer(Enum.Parse<CUE4Parse.UE4.Versions.EGame>(Setting("version"))), StringComparer.OrdinalIgnoreCase);
    if (Setting("usmap") is { Length: > 0 } mapping)
        provider.MappingsContainer = new CUE4Parse.MappingsProvider.Usmap.FileUsmapTypeMappingsProvider(mapping);
    provider.Initialize();
    var key = Setting("key") is { Length: > 0 } value ? new CUE4Parse.Encryption.Aes.FAesKey(value) : null;
    if (key != null)
        foreach (var reader in provider.UnloadedVfs.Where(reader => !reader.IsEncrypted)) reader.AesKey = key;
    provider.Mount();
    if (key != null)
        foreach (var guid in provider.RequiredKeys.ToArray()) provider.SubmitKey(guid, key);
    provider.PostMount();
    provider.LoadVirtualPaths();
    var rows = new List<object>();
    var paths = args[2] == "-"
        ? provider.Files.Keys.Where(path => path.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase) &&
            Path.GetFileName(path).StartsWith("SK_", StringComparison.OrdinalIgnoreCase) &&
            (path.Contains("head", StringComparison.OrdinalIgnoreCase) || path.Contains("face", StringComparison.OrdinalIgnoreCase)))
            .OrderBy(path => path).Take(24).ToArray()
        : File.ReadAllLines(args[2]).Where(path => !string.IsNullOrWhiteSpace(path)).ToArray();
    foreach (var path in paths)
    {
        try
        {
            var mesh = provider.LoadPackage(path).GetExports().OfType<CUE4Parse.UE4.Assets.Exports.SkeletalMesh.USkeletalMesh>().FirstOrDefault();
            if (mesh == null) { rows.Add(new { path, status = "not_skeletal_mesh" }); continue; }
            var lods = mesh.LODModels ?? [];
            var lod = Array.FindIndex(lods, l => !l.SkipLod &&
                (l.VertexBufferGPUSkin.VertsFloat.Length > 0 || l.VertexBufferGPUSkin.VertsHalf.Length > 0));
            if (lod < 0) { rows.Add(new { path, status = "no_render_lod" }); continue; }
            var buffer = lods[lod].VertexBufferGPUSkin;
            var payload = new Dictionary<string, object?> { ["lodIndex"] = lod,
                ["vertexCount"] = Math.Max(buffer.VertsFloat.Length, buffer.VertsHalf.Length) };
            GenericMorphExporter.Attach(payload, mesh);
            var targets = (List<GenericMorphExporter.Target>)payload["morphTargets"]!;
            if (targets.Count > 0 && args.Length > 4 && !File.Exists(args[4]))
            {
                dynamic[] verts = (buffer.VertsFloat.Length > 0
                    ? buffer.VertsFloat.Cast<dynamic>() : buffer.VertsHalf.Cast<dynamic>()).ToArray();
                payload["name"] = mesh.Name;
                payload["positions"] = verts.Select(v => new[] { (float)v.Pos.X, (float)v.Pos.Y, (float)v.Pos.Z }).ToArray();
                payload["normals"] = verts.Select(v => new[] { (float)v.Normal[2].X, (float)v.Normal[2].Y, (float)v.Normal[2].Z }).ToArray();
                payload["indices"] = lods[lod].Indices!.Buffer!;
                File.WriteAllText(args[4], System.Text.Json.JsonSerializer.Serialize(payload));
            }
            rows.Add(new { path, lod, referenceCount = mesh.MorphTargets.Length, importedCount = targets.Count,
                deltaCount = targets.Sum(t => t.sourceIndices.Length), warnings = payload["morphWarnings"] });
            Console.WriteLine($"MORPH_GAME_SAMPLE_OK {mesh.Name} targets={targets.Count}");
        }
        catch (Exception ex)
        {
            var message = System.Text.RegularExpressions.Regex.Replace(ex.GetBaseException().Message,
                @"(?i)(?:0x)?[0-9a-f]{64}", "[redacted]");
            rows.Add(new { path, error = message });
        }
    }
    File.WriteAllText(args[3], System.Text.Json.JsonSerializer.Serialize(rows,
        new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
}
