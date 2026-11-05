using CUE4Parse.UE4.Assets.Exports.Animation;
using CUE4Parse.UE4.Assets.Exports.SkeletalMesh;

/// <summary>Sparse render-vertex morphs for the exact LOD exported to Blender.</summary>
internal static class GenericMorphExporter
{
    internal sealed record Target(string name, int lodIndex, int baseVertexCount,
        uint[] sourceIndices, float[][] positionDeltas, bool hasNormalDeltas);

    public static void Attach(Dictionary<string, object?> payload, USkeletalMesh source)
    {
        var targets = new List<Target>();
        var warnings = new List<string>();
        payload["morphTargets"] = targets;
        payload["morphWarnings"] = warnings;
        if (source.MorphTargets.Length == 0) return;
        var lod = Convert.ToInt32(payload.GetValueOrDefault("lodIndex", 0));
        var vertices = Convert.ToInt32(payload["vertexCount"]);
        // UE5 can keep morph deltas in GPU batches rather than UMorphTarget's
        // CPU array. Ask the upstream reader to populate its decoded models.
        try { source.PopulateMorphTargetVerticesData(); }
        catch (Exception ex) { warnings.Add($"Morph decoding: {ex.GetBaseException().Message}"); }
        foreach (var reference in source.MorphTargets)
        {
            try
            {
                if (!reference.TryLoad<UMorphTarget>(out var target))
                { warnings.Add($"Morph target could not be loaded: {reference.Name}"); continue; }
                if (lod < 0 || lod >= target.MorphLODModels.Length)
                { warnings.Add($"Morph {target.Name} has no data for imported LOD {lod}."); continue; }
                var model = target.MorphLODModels[lod];
                if (model.Vertices.Length == 0)
                {
                    if (model.NumBaseMeshVerts > 0)
                        warnings.Add($"Morph {target.Name} LOD {lod} has no readable vertex deltas.");
                    continue;
                }
                targets.Add(Build(target.Name, model, lod, vertices));
            }
            catch (Exception ex)
            { warnings.Add($"Morph {reference.Name}: {ex.GetBaseException().Message}"); }
        }
    }

    internal static Target Build(string name, FMorphTargetLODModel model, int lod, int vertices)
    {
        if (vertices <= 0 || lod < 0) throw new InvalidDataException("Invalid morph base geometry.");
        // Do not compare NumBaseMeshVerts to the render buffer's vertex count:
        // UE4 MorphTools sets it to the incoming delta count, and GPU-decoded
        // models also use their sparse delta count. SourceIdx is authoritative.
        var seen = new HashSet<uint>();
        var indices = new uint[model.Vertices.Length];
        var positions = new float[model.Vertices.Length][];
        var normals = false;
        for (var i = 0; i < model.Vertices.Length; i++)
        {
            var delta = model.Vertices[i];
            if (delta.SourceIdx >= vertices || !seen.Add(delta.SourceIdx))
                throw new InvalidDataException("Morph has out-of-range or repeated render vertex indices.");
            var p = delta.PositionDelta;
            if (!float.IsFinite(p.X) || !float.IsFinite(p.Y) || !float.IsFinite(p.Z))
                throw new InvalidDataException("Morph has non-finite position deltas.");
            indices[i] = delta.SourceIdx;
            positions[i] = [p.X, p.Y, p.Z]; // Keep UE coordinates; Blender owns axis/scale conversion.
            var n = delta.TangentZDelta;
            normals |= n.X != 0 || n.Y != 0 || n.Z != 0;
        }
        return new(name, lod, vertices, indices, positions, normals);
    }
}
