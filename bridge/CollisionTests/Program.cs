using System.Numerics;
using System.Text;
using Ff7r.Rebirth;

static void Check(bool condition, string message)
{
    if (!condition) throw new Exception(message);
}
static void U32(byte[] bytes, int offset, uint value) => BitConverter.GetBytes(value).CopyTo(bytes, offset);
static void F32(byte[] bytes, int offset, float value) => BitConverter.GetBytes(value).CopyTo(bytes, offset);
static void Header(byte[] bytes, string kind, uint version)
{
    Encoding.ASCII.GetBytes("NXS\u0001" + kind).CopyTo(bytes, 0);
    U32(bytes, 8, version);
}
static byte[] Height(byte m0, byte m1)
{
    var bytes = new byte[112]; Header(bytes, "HFHF", 1);
    U32(bytes, 12, 2); U32(bytes, 16, 2); U32(bytes, 42, 1); U32(bytes, 70, 4); U32(bytes, 74, 4);
    for (var i = 0; i < 4; i++) BitConverter.GetBytes((short)((i - 1) * 128)).CopyTo(bytes, 96 + i * 4);
    bytes[98] = m0; bytes[99] = m1;
    return bytes;
}
var height = RebirthCollisionGeometry.Decode(Height(3, 5));
Check(height.Warnings.Count == 0 && height.Parts.Count == 1, "Heightfield was not decoded");
var h = height.Parts[0];
Check(h.Positions.Length == 4 && h.Indices.Length == 6 && h.Materials.SequenceEqual(new[] { 3, 5 }), "Heightfield materials/topology changed");
Check(h.Positions.Contains(new Vector3(0, 0, -1)) && h.Positions.Contains(new Vector3(1, 1, 2)), "Signed height scale or grid axes changed");
var hole = RebirthCollisionGeometry.Decode(Height(127, 133)).Parts.Single();
Check(hole.Indices.Length == 3 && hole.Materials.Single() == 5 && hole.HoleTriangles == 1,
    "Independent heightfield holes/reserved material bit changed");
var empty = RebirthCollisionGeometry.Decode(Height(255, 127)).Parts.Single();
Check(empty.Indices.Length == 0 && empty.Positions.Length == 0 && empty.HoleTriangles == 2, "All-hole tile created phantom geometry");
var alternate = RebirthCollisionGeometry.Decode(Height(131, 5)).Parts.Single();
static HashSet<string> Edges(RebirthCollisionGeometry.Part part)
{
    var edges = new HashSet<string>();
    for (var i = 0; i < part.Indices.Length; i += 3)
        for (var j = 0; j < 3; j++)
        {
            var a = part.Positions[part.Indices[i + j]];
            var b = part.Positions[part.Indices[i + (j + 1) % 3]];
            var keyA = $"{a.X},{a.Y}"; var keyB = $"{b.X},{b.Y}";
            edges.Add(string.CompareOrdinal(keyA, keyB) < 0 ? keyA + ":" + keyB : keyB + ":" + keyA);
        }
    return edges;
}
Check(Edges(h).Contains("0,1:1,0") && Edges(alternate).Contains("0,0:1,1") &&
    !Edges(h).SetEquals(Edges(alternate)), "Authored tessellation diagonal was ignored");
foreach (var part in new[] { h, alternate })
    for (var i = 0; i < part.Indices.Length; i += 3)
        Check(Vector3.Cross(part.Positions[part.Indices[i + 1]] - part.Positions[part.Indices[i]],
            part.Positions[part.Indices[i + 2]] - part.Positions[part.Indices[i]]).Z > 0, "Heightfield winding faces down");

static byte[] Mesh(int width)
{
    var bytes = new byte[100]; Header(bytes, "MESH", 15);
    U32(bytes, 16, (uint)(1 | (width == 1 ? 4 : width == 2 ? 8 : 0)));
    U32(bytes, 20, 3); U32(bytes, 24, 1);
    F32(bytes, 44, 1); F32(bytes, 60, 1); // (0,0,0), (1,0,0), (0,1,0)
    if (width == 1) { bytes[80] = 0; bytes[81] = 1; bytes[82] = 2; }
    else if (width == 2) { bytes[80] = 0; bytes[82] = 1; bytes[84] = 2; }
    else { U32(bytes, 80, 0); U32(bytes, 84, 1); U32(bytes, 88, 2); }
    bytes[96] = 12;
    return bytes;
}
foreach (var width in new[] { 1, 2, 4 })
{
    var part = RebirthCollisionGeometry.Decode(Mesh(width)).Parts.Single();
    Check(part.Indices.SequenceEqual(new[] { 0, 1, 2 }) && part.Materials.Single() == 12,
        $"{width}-byte indices or aligned triangle materials changed");
}

static byte[] Convex()
{
    var bytes = new byte[224]; Header(bytes, "CVXM", 13);
    Encoding.ASCII.GetBytes("ICE\u0001CLHL").CopyTo(bytes, 16); U32(bytes, 24, 9);
    U32(bytes, 28, 4); U32(bytes, 32, 6); U32(bytes, 36, 4); U32(bytes, 40, 12);
    var vertices = new[] { Vector3.Zero, Vector3.UnitX, Vector3.UnitY, Vector3.UnitZ };
    var faces = new[] { new[] { 0, 2, 1 }, new[] { 0, 1, 3 }, new[] { 0, 3, 2 }, new[] { 1, 2, 3 } };
    for (var f = 0; f < 4; f++)
    {
        var n = Vector3.Normalize(Vector3.Cross(vertices[faces[f][1]] - vertices[faces[f][0]], vertices[faces[f][2]] - vertices[faces[f][0]]));
        F32(bytes, 48 + f * 20, n.X); F32(bytes, 52 + f * 20, n.Y); F32(bytes, 56 + f * 20, n.Z);
        bytes[64 + f * 20] = (byte)(f * 3); bytes[66 + f * 20] = 3;
        for (var i = 0; i < 3; i++) bytes[128 + 48 + 12 + 12 + f * 3 + i] = (byte)faces[f][i];
    }
    for (var i = 0; i < 4; i++)
    { F32(bytes, 128 + i * 12, vertices[i].X); F32(bytes, 132 + i * 12, vertices[i].Y); F32(bytes, 136 + i * 12, vertices[i].Z); }
    return bytes;
}
var convex = RebirthCollisionGeometry.Decode(Convex()).Parts.Single();
Check(convex.Positions.Length == 4 && convex.Indices.Length == 12, "Cooked convex faces were not recovered");

var truncated = RebirthCollisionGeometry.Decode(Mesh(2)[..85]);
Check(truncated.Parts.Count == 0 && truncated.Warnings.Count == 1, "Truncated record was accepted");
var invalidIndex = Mesh(2); invalidIndex[84] = 9;
Check(RebirthCollisionGeometry.Decode(invalidIndex).Parts.Count == 0, "Out-of-range index was accepted");
var oversized = Mesh(2); U32(oversized, 20, uint.MaxValue);
Check(RebirthCollisionGeometry.Decode(oversized).Parts.Count == 0, "Unbounded vertex allocation was accepted");
var nonfinite = Mesh(2); F32(nonfinite, 32, float.NaN);
Check(RebirthCollisionGeometry.Decode(nonfinite).Parts.Count == 0, "Non-finite vertex was accepted");
var mixed = Mesh(2).Concat(Convex()).Concat(Height(3, 5)).ToArray();
Check(RebirthCollisionGeometry.Decode(mixed).Parts.Count == 3, "Multiple native record types were not decoded");
var partial = invalidIndex.Concat(Height(3, 5)).ToArray();
var decodedPartial = RebirthCollisionGeometry.Decode(partial);
Check(decodedPartial.Parts.Count == 1 && decodedPartial.Warnings.Count == 1, "Bad record discarded later supported geometry");
var badConvex = Convex(); U32(badConvex, 8, 99);
var remainingConvex = RebirthCollisionGeometry.Decode(badConvex.Concat(Convex()).ToArray());
Check(remainingConvex.DetectedConvexRecords == 2 && remainingConvex.Parts.Single().ConvexIndex == 1,
    "Partial convex decoding lost the authored transform index");
var unknown = new byte[12]; Header(unknown, "ZZZZ", 1);
var withUnknown = RebirthCollisionGeometry.Decode(unknown.Concat(Height(3, 5)).ToArray());
Check(withUnknown.Warnings.Count == 1 && withUnknown.DetectedRecords == 2 && withUnknown.Parts.Count == 1,
    "Unknown PhysX records were silently ignored");
Console.WriteLine("REBIRTH_COOKED_COLLISION_OK: heightfields, holes, tessellation, indices, hulls, malformed records");
