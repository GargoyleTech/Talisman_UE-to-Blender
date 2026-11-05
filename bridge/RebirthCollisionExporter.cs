using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.PhysicsEngine;
using CUE4Parse.UE4.Objects.UObject;
using Vector3 = System.Numerics.Vector3;

namespace Ff7r.Rebirth;

internal static class RebirthCollisionExporter
{
    public static Dictionary<string, object?> Export(URebirthCollisionAsset source)
    {
        var decoded = RebirthCollisionGeometry.Decode(source.NativeCollisionData);
        if (source.NativeCollisionError is not null) decoded.Warnings.Add(source.NativeCollisionError);
        var body = source.GetOrDefault<FPackageIndex?>("BodySetup", null)?.Load<UBodySetup>();
        var raw = body?.GetOrDefault<FStructFallback?>("AggGeom", null)
            ?.GetOrDefault<FStructFallback[]>("ConvexElems", []) ?? [];
        // Do not pair a partly decoded stream with the wrong authored transform.
        var applyConvexTransforms = raw.Length == decoded.DetectedConvexRecords;
        if (raw.Length > 0 && !applyConvexTransforms)
            decoded.Warnings.Add("Convex record count differs from BodySetup; convex placements were skipped.");

        var positions = new List<Vector3>();
        var indices = new List<int>();
        var materials = new List<int>();
        var shapes = new List<int>();
        var parts = new List<object>();
        var kinds = new HashSet<string>();
        var shapeIndex = 0;
        foreach (var part in decoded.Parts)
        {
            if (part.Indices.Length == 0) continue;
            var transform = FTransform.Identity;
            FTransform[] instances = [FTransform.Identity];
            if (part.ConvexIndex >= 0 && raw.Length > 0)
            {
                if (!applyConvexTransforms || part.ConvexIndex >= raw.Length) continue;
                transform = raw[part.ConvexIndex].GetOrDefault("Transform", FTransform.Identity);
                var authoredInstances = raw[part.ConvexIndex].GetOrDefault<FTransform[]>("SQEX_InstancedTransforms", []);
                if (authoredInstances.Length > 0) instances = authoredInstances;
            }
            foreach (var instance in instances)
            {
                if ((long)positions.Count + part.Positions.Length > RebirthCollisionGeometry.MaxVertices ||
                    (long)indices.Count / 3 + part.Indices.Length / 3 > RebirthCollisionGeometry.MaxTriangles)
                    throw new InvalidDataException("Instanced collision geometry exceeds the asset limit.");
                var firstVertex = positions.Count;
                foreach (var value in part.Positions)
                {
                    var v = instance.TransformPosition(transform.TransformPosition(new FVector(value.X, value.Y, value.Z)));
                    if (!float.IsFinite(v.X) || !float.IsFinite(v.Y) || !float.IsFinite(v.Z))
                        throw new InvalidDataException("Non-finite collision shape transform.");
                    positions.Add(new Vector3(v.X, v.Y, v.Z));
                }
                var mirrored = transform.Scale3D.X * transform.Scale3D.Y * transform.Scale3D.Z *
                    instance.Scale3D.X * instance.Scale3D.Y * instance.Scale3D.Z < 0;
                for (var i = 0; i < part.Indices.Length; i += 3)
                {
                    indices.Add(firstVertex + part.Indices[i]);
                    indices.Add(firstVertex + part.Indices[i + (mirrored ? 2 : 1)]);
                    indices.Add(firstVertex + part.Indices[i + (mirrored ? 1 : 2)]);
                    materials.Add(part.Materials[i / 3]);
                    shapes.Add(shapeIndex);
                }
                parts.Add(new { kind = part.Kind, sourceOffset = part.SourceOffset,
                    vertexCount = part.Positions.Length, triangleCount = part.Indices.Length / 3,
                    rows = part.Rows, columns = part.Columns, holeTriangles = part.HoleTriangles });
                kinds.Add(part.Kind);
                shapeIndex++;
            }
        }
        var normals = new Vector3[positions.Count];
        for (var i = 0; i < indices.Count; i += 3)
        {
            var a = indices[i]; var b = indices[i + 1]; var c = indices[i + 2];
            var normal = Vector3.Cross(positions[b] - positions[a], positions[c] - positions[a]);
            normals[a] += normal; normals[b] += normal; normals[c] += normal;
        }
        return new Dictionary<string, object?>
        {
            ["name"] = source.Name,
            ["sourceType"] = "Rebirth cooked PhysX collision",
            ["objectPath"] = source.GetPathName(),
            ["vertexCount"] = positions.Count,
            ["triangleCount"] = indices.Count / 3,
            ["positions"] = positions.Select(v => new[] { v.X, v.Y, v.Z }).ToArray(),
            ["normals"] = normals.Select(v => v.LengthSquared() > 1e-20f ? Vector3.Normalize(v) : Vector3.UnitZ)
                .Select(v => new[] { v.X, v.Y, v.Z }).ToArray(),
            ["indices"] = indices.ToArray(),
            ["collisionMaterialIndices"] = materials.ToArray(),
            ["collisionShapeIndices"] = shapes.ToArray(),
            ["physicalMaterials"] = source.GetOrDefault<FPackageIndex[]>("PhysicalMaterials", [])
                .Select((reference, index) => new { index, objectPath = reference.ResolvedObject?.GetPathName() ?? "" }).ToArray(),
            ["geometryKinds"] = kinds.Order().ToArray(),
            ["parts"] = parts,
            ["detectedRecords"] = decoded.DetectedRecords,
            ["warnings"] = decoded.Warnings,
        };
    }
}
