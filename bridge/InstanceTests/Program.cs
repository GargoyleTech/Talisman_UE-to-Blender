using System.Buffers.Binary;
using CUE4Parse.UE4.Objects.Core.Math;

static void Check(bool condition, string message)
{
    if (!condition) throw new Exception(message);
}

static byte[] Bulk(int stride, params float[][] matrices)
{
    using var stream = new MemoryStream();
    using var writer = new BinaryWriter(stream);
    writer.Write(stride); writer.Write(matrices.Length);
    foreach (var matrix in matrices)
    {
        foreach (var v in matrix) writer.Write(v);
        for (var n = 64; n < stride; n += 4) writer.Write(-1f);
    }
    return stream.ToArray();
}

float[] first = [1,0,0,0, 0,2,0,0, 0,0,3,0, 10,20,30,1];
float[] second = [0,1,0,0, -1,0,0,0, 0,0,1,0, -50,60,70,1];
var bytes = Bulk(80, first, second);
var rows = LegacyInstanceTransforms.Read(bytes, 0);
Check(rows.Count == 2 && (rows[0].Translation-new FVector(10,20,30)).Size() < .00001f,
    "Uncounted ISM bulk framing did not recover the first matrix");
Check((rows[1].Translation-new FVector(-50,60,70)).Size() < .00001f &&
      (rows[0].Scale3D-new FVector(1,2,3)).Size() < .00001f,
    "The 16-byte render tail shifted the next matrix or lost scale");
Check(LegacyInstanceTransforms.Read(Bulk(64,first,second),0).Count==2,
    "Conventional 64-byte bulk matrices failed");
Check(LegacyInstanceTransforms.Read(bytes.Concat(new byte[48]).ToArray(),2).Count==2,
    "Counted HISM could not retain its trailing native metadata");
Check(LegacyInstanceTransforms.Read(bytes.Concat(new byte[4]).ToArray(),0).Count==0,
    "An inferred count was accepted without an exact export-end boundary");
Check(LegacyInstanceTransforms.Read(bytes,3).Count==0,"Mismatched NumBuiltInstances was accepted");
Check(LegacyInstanceTransforms.Read(bytes.AsSpan(0,bytes.Length-1),0).Count==0,
    "Truncated matrix records were accepted");
var invalid=(byte[])bytes.Clone();BinaryPrimitives.WriteInt32LittleEndian(invalid.AsSpan(8+80+20,4),BitConverter.SingleToInt32Bits(float.NaN));
Check(LegacyInstanceTransforms.Read(invalid,2).Count==0,"A malformed later record was not validated");
var interior=Bulk(80,first,second,first,second,first);
BinaryPrimitives.WriteInt32LittleEndian(interior.AsSpan(8+80+60,4),BitConverter.SingleToInt32Bits(0));
Check(LegacyInstanceTransforms.Read(interior,5).Count==0,
    "An invalid interior matrix outside the first/middle/last samples was accepted");
var ambiguous=Bulk(80,first).Concat(Bulk(80,second)).ToArray();
Check(LegacyInstanceTransforms.Read(ambiguous,1).Count==0,"Ambiguous matrix arrays were guessed");
float[] hidden = [0,0,0,0, 0,0,0,0, 0,0,0,0, 10,20,30,1];
Check(LegacyInstanceTransforms.Read(Bulk(80,hidden),0).Count==1,"A valid zero-scale instance was discarded");
var malicious=(byte[])bytes.Clone();BinaryPrimitives.WriteInt32LittleEndian(malicious.AsSpan(4,4),int.MaxValue);
Check(LegacyInstanceTransforms.Read(malicious,0).Count==0,"A count outside payload bounds was accepted");
Check(LegacyInstanceTransforms.Read([],0).Count==0 && LegacyInstanceTransforms.Read(bytes,-1).Count==0,
    "Empty or invalid count input failed");
Console.WriteLine("LEGACY_INSTANCE_TRANSFORMS_OK: framing, 64/80-byte stride, bounds, all records, ambiguity, zero scale");
