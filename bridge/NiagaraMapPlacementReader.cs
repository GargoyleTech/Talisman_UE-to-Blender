using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Assets.Objects.Properties;
using CUE4Parse.UE4.Assets.Objects.Unversioned;
using CUE4Parse.UE4.Assets.Readers;
using CUE4Parse.UE4.Readers;

/// <summary>Read placement fields and locate the component's reflected Niagara override store.</summary>
internal sealed class NiagaraMapPlacementReader
{
    private readonly IoPackage _package;
    private readonly string _path;
    private readonly byte[] _source;
    private readonly (int Offset, int Size)?[] _ranges;

    internal NiagaraMapPlacementReader(IoPackage package, string path, byte[] source)
    {
        _package = package;
        _path = path;
        _source = source;
        _ranges = NiagaraCookedSource.ReadIoExportRanges(source, path, package.Provider!.Versions,
            package.ExportMap.Select(row => checked((long)row.CookedSerialSize)).ToArray());
    }

    internal string[] Names => _package.NameMap.Select(entry => entry.Name).ToArray();

    internal List<FPropertyTag> Recover(int index, string type, Dictionary<string, object?> decoded,
        out string? overrideStore)
    {
        overrideStore = null;
        if (_package.Mappings?.Types.TryGetValue(type, out var mapping) != true ||
            _ranges[index] is not { } range)
            return [];
        var export = _package.ExportMap[index];
        // Restrict the property reader to this export, including malformed headers.
        using var ar = new FAssetArchive(new FByteArchive(_path, _source.AsSpan(range.Offset, range.Size).ToArray(),
            _package.Provider!.Versions), _package);
        if (!ar.HasUnversionedProperties)
            return [];
        ar.AbsoluteOffset = checked((int)export.CookedSerialOffset);
        var header = new FUnversionedHeader(ar);
        if (!header.HasValues)
            return [];
        var active = new List<(int Index, bool Serialized)>();
        using var iterator = new FIterator(header);
        do { active.Add(iterator.Current); } while (iterator.MoveNext());

        // All nonzero fields before OverrideParameters must have known sizes. The
        // Python store reader consumes only its length-delimited arrays.
        var overrideOffset = ar.Position;
        foreach (var field in active.Where(field => field.Serialized))
        {
            if (!mapping!.TryGetValue(field.Index, out var property))
                break;
            if (property.Name == "OverrideParameters" && property.MappingType.StructType == "NiagaraUserRedirectionParameterStore")
            {
                if (overrideOffset < range.Size)
                    overrideStore = Convert.ToBase64String(_source, range.Offset + (int)overrideOffset,
                        range.Size - (int)overrideOffset);
                break;
            }
            var size = FixedSize(property.Name, property.MappingType.Type.ToString());
            if (size < 0)
                break;
            overrideOffset += size;
        }

        var needed = active.Where(field => mapping!.TryGetValue(field.Index, out var property) &&
            IsPlacement(property.Name) && !decoded.ContainsKey(property.Name)).Select(field => field.Index).ToHashSet();
        if (needed.Count == 0)
            return [];

        // Placed Rebirth Niagara components end with the UObject GUID marker.
        // Walk backwards from that boundary through schema-defined fixed-size fields only.
        var headerEnd = ar.Position;
        var dataEnd = ar.Length - sizeof(int);
        if (dataEnd < headerEnd)
            throw new InvalidDataException("Truncated Niagara component.");
        ar.Position = dataEnd;
        if (ar.Read<int>() != 0)
            throw new InvalidDataException("Unsupported Niagara component GUID or native trailer.");
        var position = dataEnd;
        var result = new List<FPropertyTag>();
        for (var i = active.Count - 1; i >= 0 && needed.Count > 0; i--)
        {
            var field = active[i];
            if (!mapping!.TryGetValue(field.Index, out var property))
            {
                if (!field.Serialized) continue;
                break;
            }
            var size = field.Serialized ? FixedSize(property.Name, property.MappingType.Type.ToString()) : 0;
            if (size < 0 || position - size < headerEnd)
                break;
            position -= size;
            if (!needed.Remove(field.Index))
                continue;
            ar.Position = position;
            var tag = new FPropertyTag(ar, property, field.Serialized ? ReadType.NORMAL : ReadType.ZERO);
            if (tag.Tag is null || ar.Position != position + size)
                throw new InvalidDataException($"Unexpected Niagara placement field encoding for {property.Name}.");
            result.Add(tag);
        }
        if (needed.Count != 0)
            throw new InvalidDataException("An unsupported trailing property obscures the Niagara placement.");
        return result;
    }

    /// <summary>
    /// Safely read fixed-size NiagaraComponent properties before and after OverrideParameters
    /// without invoking CUE4Parse's full UObject deserialization (which blows up LOH allocations
    /// on Rebirth's unversioned OverrideParameters layout).
    /// </summary>
    internal List<FPropertyTag> RecoverSafeSequenceProperties(int index, string type)
    {
        if (_package.Mappings?.Types.TryGetValue(type, out var mapping) != true ||
            _ranges[index] is not { } range)
            return [];
        var export = _package.ExportMap[index];
        using var ar = new FAssetArchive(new FByteArchive(_path, _source.AsSpan(range.Offset, range.Size).ToArray(),
            _package.Provider!.Versions), _package);
        if (!ar.HasUnversionedProperties)
            return [];
        ar.AbsoluteOffset = checked((int)export.CookedSerialOffset);
        var header = new FUnversionedHeader(ar);
        if (!header.HasValues)
            return [];
        var active = new List<(int Index, bool Serialized)>();
        using var iterator = new FIterator(header);
        do { active.Add(iterator.Current); } while (iterator.MoveNext());

        var headerEnd = ar.Position;
        var result = new List<FPropertyTag>();
        var decodedIndices = new HashSet<int>();

        // Forward pass: decode fixed-size properties before OverrideParameters (e.g. Asset).
        var position = headerEnd;
        foreach (var field in active)
        {
            if (!mapping!.TryGetValue(field.Index, out var property))
                break;
            if (property.Name == "OverrideParameters")
                break;
            var size = field.Serialized ? FixedSize(property.Name, property.MappingType.Type.ToString()) : 0;
            if (size < 0 || position + size > ar.Length)
                break;
            ar.Position = position;
            try
            {
                var tag = new FPropertyTag(ar, property, field.Serialized ? ReadType.NORMAL : ReadType.ZERO);
                if (tag.Tag is not null && ar.Position == position + size)
                {
                    result.Add(tag);
                    decodedIndices.Add(field.Index);
                }
            }
            catch
            {
                break;
            }
            position += size;
        }

        // Backward pass: walk from the trailing UObject zero-GUID marker through fixed-size fields
        // (RelativeLocation/Rotation/Scale3D, AttachParent, AttachSocketName, bAutoActivate, etc.).
        var dataEnd = ar.Length - sizeof(int);
        if (dataEnd >= headerEnd)
        {
            ar.Position = dataEnd;
            if (ar.Read<int>() == 0)
            {
                position = dataEnd;
                for (var i = active.Count - 1; i >= 0; i--)
                {
                    var field = active[i];
                    if (decodedIndices.Contains(field.Index))
                        continue;
                    if (!mapping!.TryGetValue(field.Index, out var property))
                    {
                        if (!field.Serialized) continue;
                        break;
                    }
                    if (property.Name == "OverrideParameters")
                        break;
                    var size = field.Serialized ? FixedSize(property.Name, property.MappingType.Type.ToString()) : 0;
                    if (size < 0 || position - size < headerEnd)
                        break;
                    position -= size;
                    ar.Position = position;
                    try
                    {
                        var tag = new FPropertyTag(ar, property, field.Serialized ? ReadType.NORMAL : ReadType.ZERO);
                        if (tag.Tag is not null && ar.Position == position + size)
                        {
                            result.Add(tag);
                            decodedIndices.Add(field.Index);
                        }
                    }
                    catch
                    {
                        break;
                    }
                }
            }
        }
        return result;
    }

    private static bool IsPlacement(string name) => name is
        "RelativeLocation" or "RelativeRotation" or "RelativeScale3D" or "AttachParent" or "AttachSocketName" or
        "bAbsoluteLocation" or "bAbsoluteRotation" or "bAbsoluteScale" or "bVisible" or "bHiddenInGame" or
        "bAutoActivate";

    private static int FixedSize(string name, string type) => (name, type) switch
    {
        ("RelativeLocation" or "RelativeRotation" or "RelativeScale3D" or "ComponentVelocity", "StructProperty") => 12,
        (_, "BoolProperty" or "ByteProperty") => 1,
        ("TickBehavior", "EnumProperty") => 1,
        (_, "ObjectProperty" or "IntProperty" or "FloatProperty") => 4,
        (_, "NameProperty") => 8,
        _ => -1,
    };
}
