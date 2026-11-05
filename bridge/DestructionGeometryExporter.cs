using System.Collections;
using System.Numerics;
using CUE4Parse.UE4.Assets.Exports.GeometryCollection;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.Chaos.GeometryCollection;
using CUE4Parse.UE4.Objects.UObject;

/// <summary>Static rest geometry only; never executes a fracture or physics solver.</summary>
internal static class DestructionGeometryExporter
{
    public static UObject? FindAsset(IPackage package, string requestedPath)
    {
        var path = requestedPath.Split(':', 2)[0];
        var suffix = path.LastIndexOf('.');
        if (suffix > path.LastIndexOf('/') && !path.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase) &&
            !path.EndsWith(".umap", StringComparison.OrdinalIgnoreCase))
        {
            var target = GenericUnreal.ResolveExport<UObject>(package, requestedPath);
            return target is UGeometryCollection or CUE4Parse.UE4.Assets.Exports.ApexDestruction.UDestructibleMesh ? target : null;
        }
        // Header-only filter: asking for an embedded StaticMesh must not force
        // every unrelated actor/export in the map to deserialize.
        var primaryName = Path.GetFileNameWithoutExtension(path);
        var candidates = new List<int>();
        var hasOrdinaryMesh = false;
        for (var index = 0; index < package.ExportMapLength; index++)
        {
            var type = package switch {
                Package legacy => legacy.ResolvePackageIndex(legacy.ExportMap[index].ClassIndex)?.Name.Text,
                IoPackage io => io.ResolveObjectIndex(io.ExportMap[index].ClassIndex)?.Name.Text,
                _ => null };
            var name = package switch {
                Package legacy => legacy.ExportMap[index].ObjectName.Text,
                IoPackage io => io.CreateFNameFromMappedName(io.ExportMap[index].ObjectName).Text,
                _ => null };
            if (type == "StaticMesh")
            {
                hasOrdinaryMesh = true;
                if (string.Equals(name, primaryName, StringComparison.OrdinalIgnoreCase)) return null;
            }
            if (type is not ("GeometryCollection" or "DestructibleMesh")) continue;
            if (string.Equals(name, primaryName, StringComparison.OrdinalIgnoreCase)) return package.GetExport(index);
            candidates.Add(index);
        }
        return candidates.Count == 1 && !hasOrdinaryMesh ? package.GetExport(candidates[0]) : null;
    }

    public static Dictionary<string, object?> Collection(UGeometryCollection asset)
    {
        var data = asset.GeometryCollection
            ?? throw new InvalidDataException("GeometryCollection has no readable transform collection.");
        var transforms = GlobalTransforms(data.GetAttributeValue<FTransform>("Transform", "Transform"),
            data.GetAttributeValue<int>("Parent", "Transform"));
        FVector[] positions, normals, tangents;
        float[] signs;
        int[] bones, indices, materialIds;
        bool[]? visible = null;
        var uvs = new List<float[][]>();
        int[][]? colors = null;
        string source;
        if (data.TryGetAttributeValue<FVector>("Vertex", "Vertices", out var vertices) && vertices.Length > 0)
        {
            source = "ManagedArrayCollection";
            positions = vertices;
            normals = data.GetAttributeValue<FVector>("Normal", "Vertices");
            tangents = data.GetAttributeValue<FVector>("TangentU", "Vertices");
            var bitangents = data.GetAttributeValue<FVector>("TangentV", "Vertices");
            RequireLength(positions.Length, normals, tangents, bitangents);
            signs = Enumerable.Range(0, positions.Length).Select(i =>
                FVector.DotProduct(FVector.CrossProduct(normals[i], tangents[i]), bitangents[i]) < 0 ? -1f : 1f).ToArray();
            bones = data.GetAttributeValue<int>("BoneMap", "Vertices");
            indices = data.GetAttributeValue<FIntVector>("Indices", "Faces")
                .SelectMany(face => new[] { face.X, face.Y, face.Z }).ToArray();
            materialIds = data.GetAttributeValue<int>("MaterialID", "Faces");
            data.TryGetAttributeValue<bool>("Visible", "Faces", out visible);
            // UE4 stores an array of UVs per vertex; UE5 uses UVLayerN attributes.
            if (data.TryGetAttributeValue<FVector2D[]>("UVs", "Vertices", out var legacyUvs))
            {
                RequireLength(positions.Length, (Array)legacyUvs);
                var channels = legacyUvs.Length == 0 ? 0 : legacyUvs.Min(row => row.Length);
                for (var channel = 0; channel < Math.Min(8, channels); channel++)
                    uvs.Add(legacyUvs.Select(row => new[] { row[channel].X, row[channel].Y }).ToArray());
            }
            else for (var channel = 0; channel < 8; channel++)
            {
                if (!data.TryGetAttributeValue<FVector2D>($"UVLayer{channel}", "Vertices", out var uv)) break;
                RequireLength(positions.Length, uv);
                uvs.Add(uv.Select(value => new[] { value.X, value.Y }).ToArray());
            }
            if (data.TryGetAttributeValue<FLinearColor>("Color", "Vertices", out var vertexColors) && vertexColors.Length > 0)
            {
                RequireLength(positions.Length, vertexColors);
                colors = vertexColors.Select(value => value.ToFColor(true))
                    .Select(value => new[] { (int)value.R, value.G, value.B, value.A }).ToArray();
            }
        }
        else
        {
            source = "CollectionRenderData";
            var resources = asset.RenderData?.MeshResources;
            var description = asset.RenderData?.MeshDescription;
            // Marvel retains the conventional buffers in its custom render-data list.
            if (asset.RenderData?.CustomData is List<(FGeometryCollectionMeshResources, FGeometryCollectionMeshDescription?)> custom && custom.Count > 0)
                (resources, description) = custom[0];
            if (resources is null || !description.HasValue)
                throw new InvalidDataException("GeometryCollection has no readable conventional surfaces; Nanite-only collections require a separate decoder.");
            positions = resources.PositionVertexBuffer.Verts;
            var uvItems = resources.StaticMeshVertexBuffer.UV;
            RequireLength(positions.Length, uvItems);
            normals = uvItems.Select(value => new FVector(value.Normal[2].X, value.Normal[2].Y, value.Normal[2].Z)).ToArray();
            tangents = uvItems.Select(value => new FVector(value.Normal[0].X, value.Normal[0].Y, value.Normal[0].Z)).ToArray();
            signs = uvItems.Select(value => value.Normal[2].W).ToArray();
            bones = resources.BoneMapVertexBuffer.BoneMap.Select(value => (int)value).ToArray();
            indices = resources.IndexBuffer.Buffer?.Select(value => checked((int)value)).ToArray()
                ?? throw new InvalidDataException("GeometryCollection has no index buffer.");
            materialIds = Enumerable.Repeat(-1, indices.Length / 3).ToArray();
            foreach (var section in description.Value.Sections)
            {
                var start = checked((int)section.TriangleStart * 3);
                var count = checked((int)section.TriangleCount);
                if (start % 3 != 0 || start < 0 || start / 3 > materialIds.Length - count)
                    throw new InvalidDataException("Invalid geometry-collection section range.");
                Array.Fill(materialIds, (int)section.MaterialIndex, start / 3, count);
            }
            for (var channel = 0; channel < Math.Min(8, resources.StaticMeshVertexBuffer.NumTexCoords); channel++)
                uvs.Add(uvItems.Select(value => new[] { value.UV[channel].U, value.UV[channel].V }).ToArray());
            if (resources.ColorVertexBuffer?.Data is { Length: > 0 } vertexColors)
            {
                RequireLength(positions.Length, vertexColors);
                colors = vertexColors.Select(value => new[] { (int)value.R, value.G, value.B, value.A }).ToArray();
            }
        }
        RequireLength(positions.Length, bones);
        if (indices.Length == 0 || indices.Length % 3 != 0 || materialIds.Length != indices.Length / 3 ||
            (visible is { Length: > 0 } && visible.Length != materialIds.Length))
            throw new InvalidDataException("GeometryCollection face streams disagree.");
        var outputPositions = new float[positions.Length][];
        var outputNormals = new float[positions.Length][];
        var outputTangents = new float[positions.Length][];
        var inverseTransforms = transforms.Select(matrix => Matrix4x4.Invert(matrix, out var inverse)
            ? Matrix4x4.Transpose(inverse) : throw new InvalidDataException("Singular collection rest transform.")).ToArray();
        for (var i = 0; i < positions.Length; i++)
        {
            var bone = bones[i];
            if (bone < 0 || bone >= transforms.Length) throw new InvalidDataException("Invalid collection vertex bone.");
            var matrix = transforms[bone];
            outputPositions[i] = Row(Vector3.Transform(Vector(positions[i]), matrix));
            var normal = Unit(Vector3.TransformNormal(Vector(normals[i]), inverseTransforms[bone]));
            var tangent = Vector3.TransformNormal(Vector(tangents[i]), matrix);
            tangent = Unit(tangent - normal * Vector3.Dot(normal, tangent));
            outputNormals[i] = Row(normal);
            outputTangents[i] = [tangent.X, tangent.Y, tangent.Z, signs[i] * (matrix.GetDeterminant() < 0 ? -1 : 1)];
        }
        var sections = new List<object?>();
        var ordered = new List<int>();
        foreach (var group in Enumerable.Range(0, materialIds.Length)
                     .Where(face => visible is not { Length: > 0 } || visible[face])
                     .GroupBy(face => materialIds[face]).OrderBy(group => group.Key))
        {
            var material = group.Key;
            if (material < 0 || material >= asset.Materials.Length) throw new InvalidDataException("Invalid collection material index.");
            var start = ordered.Count;
            foreach (var face in group)
            {
                var tri = indices.AsSpan(face * 3, 3);
                foreach (var index in tri)
                    if (index < 0 || index >= positions.Length) throw new InvalidDataException("Invalid collection face index.");
                var bone = bones[tri[0]];
                if (bones[tri[1]] != bone || bones[tri[2]] != bone)
                    throw new InvalidDataException("A collection triangle spans different rigid transforms.");
                ordered.Add(tri[0]);
                ordered.Add(tri[transforms[bone].GetDeterminant() < 0 ? 2 : 1]);
                ordered.Add(tri[transforms[bone].GetDeterminant() < 0 ? 1 : 2]);
            }
            var path = asset.Materials[material].ResolvedObject?.GetPathName();
            sections.Add(new Dictionary<string, object?> { ["materialIndex"] = material,
                ["materialPath"] = path, ["materialName"] = path?.Split('.').Last(),
                ["firstIndex"] = start, ["triangleCount"] = (ordered.Count - start) / 3 });
        }
        if (ordered.Count == 0) throw new InvalidDataException("GeometryCollection has no visible rest faces.");
        return new Dictionary<string, object?> { ["name"] = asset.Name, ["sourceType"] = "UGeometryCollection",
            ["geometrySource"] = "COLLECTION_REST", ["collectionSource"] = source,
            ["objectPath"] = asset.GetPathName(), ["vertexCount"] = positions.Length,
            ["triangleCount"] = ordered.Count / 3, ["positions"] = outputPositions,
            ["normals"] = outputNormals, ["tangents"] = outputTangents,
            ["uvChannels"] = uvs, ["colors"] = colors, ["indices"] = ordered, ["sections"] = sections };
    }

    internal static Matrix4x4[] GlobalTransforms(FTransform[] local, int[] parents)
    {
        RequireLength(local.Length, parents);
        var result = new Matrix4x4[local.Length];
        var done = new bool[local.Length];
        for (var start = 0; start < local.Length; start++)
        {
            var chain = new List<int>(); var visited = new HashSet<int>(); var current = start;
            while (current != -1 && !done[current])
            {
                if (!visited.Add(current)) throw new InvalidDataException("Cyclic collection transform hierarchy.");
                chain.Add(current); current = parents[current];
                if (current < -1 || current >= local.Length) throw new InvalidDataException("Invalid collection parent.");
            }
            for (var j = chain.Count - 1; j >= 0; j--)
            {
                var index = chain[j]; var transform = local[index]; var q = transform.Rotation;
                var rotation = new Quaternion(q.X, q.Y, q.Z, q.W);
                if (!float.IsFinite(rotation.LengthSquared()) || Math.Abs(rotation.LengthSquared() - 1) > .01f)
                    throw new InvalidDataException("Invalid collection rest rotation.");
                var matrix = Matrix4x4.CreateScale(Vector(transform.Scale3D)) * Matrix4x4.CreateFromQuaternion(rotation) *
                    Matrix4x4.CreateTranslation(Vector(transform.Translation));
                result[index] = parents[index] == -1 ? matrix : matrix * result[parents[index]];
                done[index] = true;
            }
        }
        return result;
    }

    public static Dictionary<string, object?> Apex(Dictionary<string, object?> mesh)
    {
        // Apex chunk i is bound to skeletal bone i+1. Only chunk zero is the
        // intact root; including all the child chunks overlays fracture surfaces.
        var weights = ((IEnumerable)mesh["weights"]!).Cast<IEnumerable>().Select(row => row.Cast<IEnumerable>()
            .Select(pair => pair.Cast<object>().Select(Convert.ToSingle).ToArray()).ToArray()).ToArray();
        var indices = ((IEnumerable)mesh["indices"]!).Cast<object>().Select(Convert.ToInt32).ToArray();
        var output = new List<int>(); var sections = new List<object?>();
        foreach (var section in ((IEnumerable)mesh["sections"]!).Cast<Dictionary<string, object?>>())
        {
            var start = Convert.ToInt32(section["firstIndex"]); var count = Convert.ToInt32(section["triangleCount"]);
            var first = output.Count;
            for (var face = 0; face < count; face++)
            {
                var tri = indices.AsSpan(start + face * 3, 3);
                if (tri.ToArray().All(index => weights[index].Length == 1 && weights[index][0][0] == 1 && weights[index][0][1] > .999f))
                    output.AddRange(tri);
            }
            if (output.Count > first) sections.Add(new Dictionary<string, object?>(section) {
                ["firstIndex"] = first, ["triangleCount"] = (output.Count - first) / 3 });
        }
        if (output.Count == 0) throw new InvalidDataException("DestructibleMesh has no readable intact root-chunk faces.");
        var used = output.Distinct().Order().ToArray();
        var remap = used.Select((vertex, index) => (vertex, index)).ToDictionary(pair => pair.vertex, pair => pair.index);
        // Materialize once: skin/static streams may be lazy projections.
        foreach (var field in new[] { "positions", "normals", "tangents", "colors" })
        {
            if (mesh.GetValueOrDefault(field) is IEnumerable stream)
            { var rows = stream.Cast<object?>().ToArray(); mesh[field] = used.Select(i => rows[i]).ToArray(); }
        }
        if (mesh["uvChannels"] is IEnumerable channels)
            mesh["uvChannels"] = channels.Cast<IEnumerable>().Select(channel => {
                var rows = channel.Cast<object?>().ToArray(); return used.Select(i => rows[i]).ToArray(); }).ToArray();
        foreach (var field in new[] { "weights", "boneNames", "inlineSkeleton", "skeletonPath", "linkedSkeletonPath", "kdiPaths", "bnmPaths" }) mesh.Remove(field);
        mesh["indices"] = output.Select(index => remap[index]).ToArray(); mesh["sections"] = sections;
        mesh["vertexCount"] = used.Length; mesh["triangleCount"] = output.Count / 3;
        mesh["sourceType"] = "UDestructibleMesh"; mesh["geometrySource"] = "APEX_INTACT_ROOT";
        return mesh;
    }

    private static void RequireLength(int count, params Array[] arrays)
    {
        if (arrays.Any(array => array.Length != count)) throw new InvalidDataException(
            $"Destruction streams disagree: expected {count}; got {string.Join(", ", arrays.Take(4).Select(array => array.GetType().Name + "=" + array.Length))}.");
    }
    private static Vector3 Vector(FVector value) => new(value.X, value.Y, value.Z);
    private static float[] Row(Vector3 value)
    {
        if (!float.IsFinite(value.X) || !float.IsFinite(value.Y) || !float.IsFinite(value.Z))
            throw new InvalidDataException("Non-finite destruction geometry.");
        return [value.X, value.Y, value.Z];
    }
    private static Vector3 Unit(Vector3 value) => value.LengthSquared() > 1e-16f ? Vector3.Normalize(value) : Vector3.UnitZ;
}
