using System.Buffers.Binary;
using System.Numerics;
using System.Text;

namespace Ff7r.Rebirth;

/// <summary>Rebirth's aligned, memory-layout variants of cooked PhysX records.</summary>
internal static class RebirthCollisionGeometry
{
    internal const int MaxVertices = 4_194_304;
    internal const int MaxTriangles = 8_388_608;

    internal sealed record Part(string Kind, int SourceOffset, int ConvexIndex,
        Vector3[] Positions, int[] Indices, int[] Materials, int Rows = 0, int Columns = 0,
        int HoleTriangles = 0);
    internal sealed record Result(List<Part> Parts, List<string> Warnings, int DetectedRecords,
        int DetectedConvexRecords);

    public static Result Decode(byte[] data)
    {
        var parts = new List<Part>();
        var warnings = new List<string>();
        int cursor = 0, detected = 0, convexIndex = 0;
        long vertices = 0, triangles = 0;
        while (cursor + 12 <= data.Length)
        {
            var found = data.AsSpan(cursor).IndexOf("NXS"u8);
            if (found < 0) break;
            var start = cursor + found;
            cursor = start + 4;
            if (start + 12 > data.Length) break;
            var kind = Encoding.ASCII.GetString(data, start + 4, 4);
            if (kind is not ("HFHF" or "MESH" or "CVXM"))
            {
                if (data[start + 3] == 1 && kind.All(c => c is >= 'A' and <= 'Z'))
                {
                    detected++;
                    if (warnings.Count < 16) warnings.Add($"Unsupported PhysX record {kind} at {start}.");
                }
                continue;
            }
            detected++;
            var ordinal = kind == "CVXM" ? convexIndex++ : -1;
            try
            {
                if (data[start + 3] != 1)
                    throw new InvalidDataException("Only little-endian cooked records are supported.");
                var part = kind switch
                {
                    "HFHF" => HeightField(data, start),
                    "MESH" => TriangleMesh(data, start),
                    _ => Convex(data, start, ordinal),
                };
                vertices += part.Positions.Length;
                triangles += part.Indices.Length / 3;
                if (vertices > MaxVertices || triangles > MaxTriangles)
                    throw new InvalidDataException("Collision asset exceeds the geometry limit.");
                parts.Add(part);
            }
            catch (Exception error) when (error is InvalidDataException or OverflowException or ArgumentOutOfRangeException)
            {
                if (warnings.Count < 16) warnings.Add($"{kind} at {start}: {error.Message}");
                if (vertices > MaxVertices || triangles > MaxTriangles) break;
            }
        }
        if (detected == 0) warnings.Add("No supported cooked PhysX records were found.");
        return new Result(parts, warnings, detected, convexIndex);
    }

    private static Part HeightField(byte[] data, int start)
    {
        if (U32(data, start + 8) != 1) throw new InvalidDataException("Unknown heightfield version.");
        var rows = Count(data, start + 12, MaxVertices);
        var columns = Count(data, start + 16, MaxVertices);
        var samples = checked(rows * columns);
        if (rows < 2 || columns < 2 || samples > MaxVertices)
            throw new InvalidDataException("Invalid heightfield dimensions.");
        // The 86-byte scalar header is padded to 96 bytes in Rebirth. Samples
        // are signed int16 heights followed by material/tessellation bytes.
        if (U32(data, start + 42) != 1 || U32(data, start + 70) != 4 ||
            U32(data, start + 74) != samples)
            throw new InvalidDataException("Unsupported heightfield sample layout.");
        var sampleStart = checked(start + 96);
        Require(data, sampleStart, checked(samples * 4));
        var positions = new List<Vector3>();
        var indices = new List<int>();
        var materials = new List<int>();
        var remap = new int[samples];
        Array.Fill(remap, -1);
        int Vertex(int source)
        {
            if (remap[source] >= 0) return remap[source];
            remap[source] = positions.Count;
            // Rebirth stores UE X/Y grid axes, with 1/128 cm signed height
            // units. This reproduces CollisionAsset's serialized local bounds.
            positions.Add(new Vector3(source / columns, source % columns,
                I16(data, sampleStart + source * 4) / 128.0f));
            return remap[source];
        }
        void Face(int a, int b, int c, int material)
        {
            if (material == 127) return; // PhysX eHOLE, independently per triangle.
            // Swap the PhysX Y-up winding after mapping its grid to UE Z-up.
            indices.Add(Vertex(a)); indices.Add(Vertex(c)); indices.Add(Vertex(b));
            materials.Add(material);
        }
        for (var row = 0; row < rows - 1; row++)
            for (var column = 0; column < columns - 1; column++)
            {
                var a = row * columns + column;
                var m0 = data[sampleStart + a * 4 + 2];
                var m1 = data[sampleStart + a * 4 + 3];
                if ((m0 & 128) != 0)
                {
                    Face(a + columns, a, a + columns + 1, m0 & 127);
                    Face(a + 1, a + columns + 1, a, m1 & 127);
                }
                else
                {
                    Face(a, a + 1, a + columns, m0 & 127);
                    Face(a + columns + 1, a + columns, a + 1, m1 & 127);
                }
            }
        return new Part("HEIGHTFIELD", start, -1, positions.ToArray(), indices.ToArray(), materials.ToArray(),
            rows, columns, checked((rows - 1) * (columns - 1) * 2 - materials.Count));
    }

    private static Part TriangleMesh(byte[] data, int start)
    {
        if (U32(data, start + 8) != 15 || U32(data, start + 12) > 1)
            throw new InvalidDataException("Unknown triangle-mesh version or midphase.");
        var flags = U32(data, start + 16);
        if ((flags & ~63u) != 0 || (flags & 12u) == 12u)
            throw new InvalidDataException("Unsupported triangle index flags.");
        var vertices = Count(data, start + 20, MaxVertices);
        var triangles = Count(data, start + 24, MaxTriangles);
        if (vertices < 3 || triangles < 1) throw new InvalidDataException("Empty triangle mesh.");
        var positions = ReadPositions(data, checked(start + 32), vertices);
        var offset = checked(start + Align16(checked(32 + vertices * 12)));
        int width = (flags & 4) != 0 ? 1 : (flags & 8) != 0 ? 2 : 4;
        var indices = new int[checked(triangles * 3)];
        Require(data, offset, checked(indices.Length * width));
        for (var index = 0; index < indices.Length; index++)
        {
            var position = offset + index * width;
            var value = width == 1 ? data[position] : width == 2 ? U16(data, position) : U32(data, position);
            if (value >= vertices) throw new InvalidDataException("Triangle index exceeds the vertex count.");
            indices[index] = (int)value;
        }
        offset = checked(start + Align16(checked(offset - start + indices.Length * width)));
        var materials = new int[triangles];
        if ((flags & 1) != 0)
        {
            Require(data, offset, checked(triangles * 2));
            for (var face = 0; face < triangles; face++) materials[face] = U16(data, offset + face * 2);
        }
        else Array.Fill(materials, -1);
        return new Part("TRIANGLE_MESH", start, -1, positions, indices, materials);
    }

    private static Part Convex(byte[] data, int start, int ordinal)
    {
        if (U32(data, start + 8) != 13)
            throw new InvalidDataException("Unknown convex-mesh version.");
        Require(data, start + 16, 32);
        if (!data.AsSpan(start + 16, 8).SequenceEqual("ICE\u0001CLHL"u8) || U32(data, start + 24) != 9)
            throw new InvalidDataException("Unsupported convex hull layout.");
        var vertices = Count(data, start + 28, 255);
        var edgeFlags = U32(data, start + 32);
        if (edgeFlags > 65535) throw new InvalidDataException("Invalid convex edge count.");
        var edges = (int)(edgeFlags & 32767);
        var faces = Count(data, start + 36, 255);
        var references = Count(data, start + 40, 65535);
        if (vertices < 4 || faces < 4 || references < faces * 3)
            throw new InvalidDataException("Invalid convex counts.");
        // Rebirth bulk-copies the hull buffer: polygon descriptors first,
        // vertices next, adjacency tables, then the byte-sized face references.
        var polygons = checked(start + 48);
        var vertexStart = checked(polygons + faces * 20);
        var positions = ReadPositions(data, vertexStart, vertices);
        var indexStart = checked(vertexStart + vertices * 12 + edges * 2 + vertices * 3 +
            ((edgeFlags & 32768) != 0 ? edges * 4 : 0));
        Require(data, indexStart, references);
        var indices = new List<int>();
        for (var face = 0; face < faces; face++)
        {
            var polygon = polygons + face * 20;
            var first = U16(data, polygon + 16);
            var count = data[polygon + 18];
            if (count < 3 || first + count > references)
                throw new InvalidDataException("Invalid convex polygon references.");
            var normal = new Vector3(F32(data, polygon), F32(data, polygon + 4), F32(data, polygon + 8));
            var a = data[indexStart + first];
            for (var corner = 1; corner < count - 1; corner++)
            {
                var b = data[indexStart + first + corner];
                var c = data[indexStart + first + corner + 1];
                if (a >= vertices || b >= vertices || c >= vertices)
                    throw new InvalidDataException("Convex index exceeds the vertex count.");
                if (Vector3.Dot(Vector3.Cross(positions[b] - positions[a], positions[c] - positions[a]), normal) < 0)
                    (b, c) = (c, b);
                indices.Add(a); indices.Add(b); indices.Add(c);
            }
        }
        var materials = new int[indices.Count / 3];
        Array.Fill(materials, -1);
        return new Part("CONVEX_HULL", start, ordinal, positions, indices.ToArray(), materials);
    }

    private static Vector3[] ReadPositions(byte[] data, int offset, int count)
    {
        Require(data, offset, checked(count * 12));
        var positions = new Vector3[count];
        for (var i = 0; i < count; i++, offset += 12)
            positions[i] = new Vector3(F32(data, offset), F32(data, offset + 4), F32(data, offset + 8));
        return positions;
    }

    private static int Align16(int size) => checked((size + 15) & ~15);
    private static int Count(byte[] data, int offset, int maximum)
    {
        var value = U32(data, offset);
        if (value > maximum) throw new InvalidDataException("Cooked geometry count exceeds its limit.");
        return (int)value;
    }
    private static void Require(byte[] data, int offset, int size)
    {
        if (offset < 0 || size < 0 || offset > data.Length - size)
            throw new InvalidDataException("Truncated cooked collision data.");
    }
    private static uint U32(byte[] data, int offset)
    {
        Require(data, offset, 4);
        return BinaryPrimitives.ReadUInt32LittleEndian(data.AsSpan(offset, 4));
    }
    private static ushort U16(byte[] data, int offset)
    {
        Require(data, offset, 2);
        return BinaryPrimitives.ReadUInt16LittleEndian(data.AsSpan(offset, 2));
    }
    private static short I16(byte[] data, int offset) => unchecked((short)U16(data, offset));
    private static float F32(byte[] data, int offset)
    {
        var number = BitConverter.UInt32BitsToSingle(U32(data, offset));
        if (!float.IsFinite(number)) throw new InvalidDataException("Non-finite cooked geometry coordinate.");
        return number;
    }
}
