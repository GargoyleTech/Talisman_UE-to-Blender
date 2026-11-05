using System.Buffers.Binary;
using CUE4Parse.UE4.Objects.Core.Math;

/// <summary>Recover SQEX's cooked matrix arrays when the stock native reader skips them.</summary>
internal static class LegacyInstanceTransforms
{
    private readonly record struct ArrayLayout(int Offset, int Count, int Stride);

    public static List<FTransform> Read(ReadOnlySpan<byte> payload, int expectedCount)
    {
        if (expectedCount < 0) return [];
        var candidates = new HashSet<ArrayLayout>();
        // Remake/KH ISM exports end with a bulk array: element size, count,
        // then FMatrix + four render-side floats (80 bytes per instance).
        // These ISMs have no NumBuiltInstances property. Infer their count
        // only from a fully framed array that ends at the export boundary.
        for (var offset = 0; offset <= payload.Length - 8; offset++)
        {
            var stride = BinaryPrimitives.ReadInt32LittleEndian(payload.Slice(offset, 4));
            if (stride is not (64 or 80 or 96 or 112)) continue;
            var count = BinaryPrimitives.ReadInt32LittleEndian(payload.Slice(offset + 4, 4));
            if (count <= 0 || expectedCount > 0 && count != expectedCount) continue;
            var end = (long)offset + 8 + (long)stride * count;
            if (end > payload.Length) continue;
            if (expectedCount == 0 && (stride is not (64 or 80) || end != payload.Length)) continue;
            var layout = new ArrayLayout(offset + 8, count, stride);
            if (Valid(payload, layout)) candidates.Add(layout);
        }
        // Retain the older counted-array fallback only when the authored
        // instance count is known and no explicit bulk framing was found.
        if (candidates.Count == 0 && expectedCount > 0)
        {
            for (var offset = 0; offset <= payload.Length - 4; offset++)
            {
                if (BinaryPrimitives.ReadInt32LittleEndian(payload.Slice(offset, 4)) != expectedCount) continue;
                foreach (var stride in new[] { 80, 64, 96, 112 })
                {
                    if ((long)offset + 4 + (long)stride * expectedCount > payload.Length) continue;
                    var layout = new ArrayLayout(offset + 4, expectedCount, stride);
                    if (Valid(payload, layout)) candidates.Add(layout);
                }
            }
        }
        // Multiple layouts are not evidence for choosing the first match.
        // For a single matrix only its start matters; there is no stride hop.
        var distinct = candidates.Select(c => (c.Offset, c.Count, Stride: c.Count == 1 ? 64 : c.Stride)).Distinct().ToArray();
        if (distinct.Length != 1) return [];
        var selected = distinct[0];
        var transforms = new List<FTransform>(selected.Count);
        for (var index = 0; index < selected.Count; index++)
        {
            var start = selected.Offset + index * selected.Stride;
            transforms.Add(new FTransform(
                Vector(payload, start), Vector(payload, start + 16), Vector(payload, start + 32), Vector(payload, start + 48)));
        }
        return transforms;
    }

    private static float Single(ReadOnlySpan<byte> bytes, int offset) =>
        BitConverter.Int32BitsToSingle(BinaryPrimitives.ReadInt32LittleEndian(bytes.Slice(offset, 4)));

    private static FVector Vector(ReadOnlySpan<byte> bytes, int offset) =>
        new(Single(bytes, offset), Single(bytes, offset + 4), Single(bytes, offset + 8));

    private static bool Valid(ReadOnlySpan<byte> bytes, ArrayLayout layout)
    {
        for (var index = 0; index < layout.Count; index++)
        {
            var start = layout.Offset + index * layout.Stride;
            for (var column = 0; column < 16; column++)
            {
                var value = Single(bytes, start + column * 4);
                if (!float.IsFinite(value) || MathF.Abs(value) > 100_000_000f) return false;
            }
            if (MathF.Abs(Single(bytes, start + 12)) > .001f ||
                MathF.Abs(Single(bytes, start + 28)) > .001f ||
                MathF.Abs(Single(bytes, start + 44)) > .001f ||
                MathF.Abs(Single(bytes, start + 60) - 1) > .001f) return false;
            // Zero scale is a valid authored/hidden instance. Affine framing
            // and finite values are required, not an invertible basis.
        }
        return true;
    }
}
