using CUE4Parse.UE4.Assets.Exports;
using CUE4Parse.UE4.Assets.Readers;

namespace Ff7r.Rebirth;

/// <summary>Preserve the native collision stream following CollisionAsset's properties.</summary>
public sealed class URebirthCollisionAsset : UObject
{
    public byte[] NativeCollisionData = [];
    public string? NativeCollisionError;

    public override void Deserialize(FAssetArchive archive, long validPos)
    {
        base.Deserialize(archive, validPos);
        var remaining = validPos - archive.Position;
        if (remaining < 0 || remaining > 512L * 1024 * 1024)
        {
            NativeCollisionError = "CollisionAsset native payload has an unsupported size.";
            archive.Position = validPos;
            return;
        }
        NativeCollisionData = archive.ReadBytes((int)remaining);
    }
}
