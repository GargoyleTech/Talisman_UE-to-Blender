using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.PhysicsEngine;

namespace Ff7r.Rebirth;

/// <summary>Small BodySetup previews without transferring cooked collision meshes.</summary>
internal static class CollisionBodyExporter
{
    public static Dictionary<string, object?> Metadata(UBodySetup body)
    {
        var raw = body.GetOrDefault<FStructFallback?>("AggGeom", null);
        var bounds = Bounds(body.AggGeom, raw?.GetOrDefault<FStructFallback[]>("ConvexElems", []));
        return new Dictionary<string, object?>
        {
            ["Name"] = body.Name.ToString(),
            ["ObjectPath"] = body.GetPathName(),
            ["Bounds"] = bounds.IsValid == 0 ? null : new Dictionary<string, object?>
            {
                ["Min"] = new[] { bounds.Min.X, bounds.Min.Y, bounds.Min.Z },
                ["Max"] = new[] { bounds.Max.X, bounds.Max.Y, bounds.Max.Z },
            },
        };
    }

    public static FBox Bounds(FKAggregateGeom? geometry, IReadOnlyList<FStructFallback>? rawConvex = null)
    {
        var bounds = new FBox();
        if (geometry is null) return bounds;

        void Add(FVector point)
        {
            if (float.IsFinite(point.X) && float.IsFinite(point.Y) && float.IsFinite(point.Z))
                bounds += point;
        }

        void AddSphere(FVector center, float radius)
        {
            var extent = new FVector(MathF.Abs(radius));
            Add(center - extent);
            Add(center + extent);
        }

        foreach (var sphere in geometry.SphereElems)
            AddSphere(sphere.Center, sphere.Radius);
        foreach (var box in geometry.BoxElems)
        {
            var transform = new FTransform(box.Rotation, box.Center, FVector.OneVector);
            foreach (var corner in Corners(new FVector(-box.X, -box.Y, -box.Z) * .5f,
                         new FVector(box.X, box.Y, box.Z) * .5f))
                Add(transform.TransformPosition(corner));
        }
        foreach (var capsule in geometry.SphylElems)
        {
            var axis = new FQuat(capsule.Rotation).RotateVector(new FVector(0, 0, capsule.Length * .5f));
            AddSphere(capsule.Center - axis, capsule.Radius);
            AddSphere(capsule.Center + axis, capsule.Radius);
        }
        foreach (var capsule in geometry.TaperedCapsuleElems)
        {
            var axis = new FQuat(capsule.Rotation).RotateVector(new FVector(0, 0, capsule.Length * .5f));
            AddSphere(capsule.Center + axis, capsule.Radius0);
            AddSphere(capsule.Center - axis, capsule.Radius1);
        }
        for (var index = 0; index < geometry.ConvexElems.Length; index++)
        {
            var convex = geometry.ConvexElems[index];
            var raw = rawConvex is not null && index < rawConvex.Count ? rawConvex[index] : null;
            var transform = raw?.GetOrDefault("Transform", FTransform.Identity) ?? convex.Transform;
            var instances = raw?.GetOrDefault<FTransform[]>("SQEX_InstancedTransforms", []) ?? [];
            if (instances.Length == 0) instances = [FTransform.Identity];
            IEnumerable<FVector> points = convex.VertexData.Length > 0 ? convex.VertexData
                : convex.ElemBox.IsValid != 0 ? Corners(convex.ElemBox.Min, convex.ElemBox.Max) : [];
            foreach (var point in points)
                foreach (var instance in instances)
                    Add(instance.TransformPosition(transform.TransformPosition(point)));
        }
        return bounds;
    }

    private static IEnumerable<FVector> Corners(FVector min, FVector max)
    {
        for (var x = 0; x < 2; x++)
            for (var y = 0; y < 2; y++)
                for (var z = 0; z < 2; z++)
                    yield return new FVector(x == 0 ? min.X : max.X,
                        y == 0 ? min.Y : max.Y, z == 0 ? min.Z : max.Z);
    }
}
