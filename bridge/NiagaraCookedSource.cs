using CUE4Parse.Compression;
using CUE4Parse.FileProvider.Objects;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.IO.Objects;
using CUE4Parse.UE4.Objects.UObject;
using CUE4Parse.UE4.Pak;
using CUE4Parse.UE4.Pak.Objects;
using CUE4Parse.UE4.Readers;
using CUE4Parse.UE4.Versions;
using System.Text.Json;

/// <summary>Read cooked Niagara records and deserialized Niagara exports.</summary>
internal static class NiagaraCookedSource
{
    private const string ShaderArchiveExtension = "ushaderbytecode";
    private const int CopyBufferSize = 1024 * 1024;

    private sealed record ImportRecord(int packageIndex, int importIndex, string? path, string? error);
    private sealed record ExportRecord(int index, string name, string? classPath, string? outer,
        long serialOffset, long serialSize);
    private sealed record StoredRange(string path, long offset, long size);

    public static object HandleRequest(CachedFileProvider provider, string action, JsonElement request,
        bool isGeneric = false)
    {
        if (action == "niagara_shader_archives")
        {
            var archives = provider.Files.Keys
                .Where(path => path.EndsWith("." + ShaderArchiveExtension, StringComparison.OrdinalIgnoreCase))
                .OrderBy(path => path, StringComparer.OrdinalIgnoreCase)
                .ToArray();
            var storedRanges = new Dictionary<string, StoredRange>(StringComparer.OrdinalIgnoreCase);
            foreach (var path in archives)
            {
                if (GetStoredRange(provider.Files[path]) is { } range)
                    storedRanges.Add(path, range);
            }
            return new { ok = true, action, archives, storedRanges };
        }

        var rawPath = request.GetProperty("assetPath").GetString();
        var assetPath = rawPath?.Replace('\\', '/').TrimStart('/');
        GameFile? file = null;
        if (!string.IsNullOrEmpty(assetPath))
            provider.Files.TryGetValue(assetPath, out file);
        if (file is null && isGeneric && !string.IsNullOrEmpty(rawPath))
        {
            var resolved = GenericUnreal.ResolveAsset(provider, rawPath);
            provider.Files.TryGetValue(resolved, out file);
            assetPath = resolved;
        }
        if (file is null)
            throw new FileNotFoundException("Mounted Niagara source was not found.", assetPath);

        if (action == "niagara_capture")
            return new { ok = true, action, capture = CapturePackage(provider, file) };
        if (action == "niagara_dump")
            return new { ok = true, action, dump = DumpPackage(provider, file) };

        if (!file.Extension.Equals(ShaderArchiveExtension, StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("The mounted path must identify a shader bytecode archive.");
        var output = request.GetProperty("archiveOutput").GetString();
        if (string.IsNullOrWhiteSpace(output) || !Path.IsPathFullyQualified(output))
            throw new ArgumentException("Shader archive extraction needs an absolute output path.");
        var size = CopyArchive(file, Path.GetFullPath(output));
        return new { ok = true, action, archive = new { path = file.Path, size } };
    }

    private static object DumpPackage(CachedFileProvider provider, GameFile file)
    {
        var package = provider.LoadPackage(file);
        ExportRecord[] exports;
        ImportRecord[] imports;
        string format;
        switch (package)
        {
            case IoPackage io:
                format = "IoStore";
                exports = io.ExportMap.Select((export, index) => new ExportRecord(index,
                    io.CreateFNameFromMappedName(export.ObjectName).Text,
                    ResolvePath(() => io.ResolveObjectIndex(export.ClassIndex), out _),
                    ResolvePath(() => io.ResolveObjectIndex(export.OuterIndex), out _),
                    checked((long)export.CookedSerialOffset), checked((long)export.CookedSerialSize))).ToArray();
                imports = io.ImportMap.Select((import, index) => new ImportRecord(-index - 1, index,
                    ResolvePath(() => io.ResolveObjectIndex(import), out var error), error)).ToArray();
                break;
            case Package legacy:
                format = "Package";
                exports = legacy.ExportMap.Select((export, index) => new ExportRecord(index,
                    export.ObjectName.Text,
                    ResolvePath(() => legacy.ResolvePackageIndex(export.ClassIndex), out _),
                    ResolvePath(() => legacy.ResolvePackageIndex(export.OuterIndex), out _),
                    export.SerialOffset, export.SerialSize)).ToArray();
                imports = legacy.ImportMap.Select((_, index) => new ImportRecord(-index - 1, index,
                    ResolvePath(() => legacy.ResolvePackageIndex(new FPackageIndex(legacy, -index - 1)), out var error),
                    error)).ToArray();
                break;
            default:
                throw new NotSupportedException($"Unsupported Niagara package type {package.GetType().Name}.");
        }

        var objects = new List<object>();
        foreach (var export in exports)
        {
            if (!IsDumpType(export.classPath))
                continue;
            try
            {
                var obj = package.GetExport(export.index);
                if (obj is null)
                    continue;
                var serialized = Newtonsoft.Json.JsonConvert.SerializeObject(obj);
                objects.Add(new
                {
                    index = export.index,
                    name = export.name,
                    classPath = export.classPath,
                    outer = export.outer,
                    objectData = JsonSerializer.Deserialize<JsonElement>(serialized),
                });
            }
            catch (Exception exc)
            {
                Console.Error.WriteLine($"Niagara dump skipped export {export.index} ({export.name}): {exc.GetBaseException().Message}");
            }
        }

        return new
        {
            path = file.Path,
            format,
            flags = package.Summary.PackageFlags.ToString(),
            exports,
            imports,
            objects,
        };
    }

    private static bool IsDumpType(string? classPath) => IsCaptureType(classPath) ||
        classPath is "/Script/Engine.MaterialInstanceConstant";

    private static object CapturePackage(CachedFileProvider provider, GameFile file)
    {
        var package = provider.LoadPackage(file);
        ExportRecord[] exports;
        ImportRecord[] imports;
        string?[] names;
        Dictionary<int, string> data;
        string format;
        switch (package)
        {
            case IoPackage io:
                format = "IoStore";
                exports = io.ExportMap.Select((export, index) => new ExportRecord(index,
                    io.CreateFNameFromMappedName(export.ObjectName).Text,
                    ResolvePath(() => io.ResolveObjectIndex(export.ClassIndex), out _),
                    ResolvePath(() => io.ResolveObjectIndex(export.OuterIndex), out _),
                    checked((long)export.CookedSerialOffset), checked((long)export.CookedSerialSize))).ToArray();
                imports = io.ImportMap.Select((import, index) => new ImportRecord(-index - 1, index,
                    ResolvePath(() => io.ResolveObjectIndex(import), out var error), error)).ToArray();
                names = io.NameMap.Select(name => name.Name).ToArray();
                var sourceBytes = provider.ReadSource(file);
                var ranges = provider.Versions.Game >= EGame.GAME_UE5_0
                    ? ReadZenIoExportRanges(sourceBytes, file.Path, provider.Versions, exports)
                    : ReadIoExportRanges(sourceBytes, file.Path, provider.Versions,
                        exports.Select(export => export.serialSize).ToArray());
                data = exports.Where(export => IsCaptureType(export.classPath)).ToDictionary(
                    export => export.index, export =>
                    {
                        var range = ranges[export.index] ??
                            throw new InvalidDataException("A Niagara export has no IoStore serialize command.");
                        return Convert.ToBase64String(sourceBytes, range.Offset, range.Size);
                    });
                break;
            case Package legacy:
                format = "Package";
                exports = legacy.ExportMap.Select((export, index) => new ExportRecord(index,
                    export.ObjectName.Text,
                    ResolvePath(() => legacy.ResolvePackageIndex(export.ClassIndex), out _),
                    ResolvePath(() => legacy.ResolvePackageIndex(export.OuterIndex), out _),
                    export.SerialOffset, export.SerialSize)).ToArray();
                imports = legacy.ImportMap.Select((_, index) => new ImportRecord(-index - 1, index,
                    ResolvePath(() => legacy.ResolvePackageIndex(new FPackageIndex(legacy, -index - 1)), out var error),
                    error)).ToArray();
                names = legacy.NameMap.Select(name => name.Name).ToArray();
                var asset = provider.ReadSource(file);
                provider.Files.FindPayloads(file, out var exportFile, out _, out _, false);
                var source = exportFile is null ? asset : provider.ReadSource(exportFile);
                var offset = exportFile is null ? 0 : asset.LongLength;
                data = exports.Where(export => IsCaptureType(export.classPath)).ToDictionary(
                    export => export.index, export => EncodeExport(source, export, export.serialOffset - offset));
                break;
            default:
                throw new NotSupportedException($"Unsupported Niagara package type {package.GetType().Name}.");
        }

        return new { path = file.Path, format, flags = package.Summary.PackageFlags.ToString(),
            exportCount = exports.Length, exports, imports, names, data };
    }

    private static string? ResolvePath(Func<ResolvedObject?> resolve, out string? error)
    {
        error = null;
        try { return resolve()?.GetPathName(); }
        catch (Exception exception)
        {
            error = exception.GetBaseException().Message;
            return null;
        }
    }

    private static bool IsCaptureType(string? classPath) => classPath is not null && (
        classPath.StartsWith("/Script/Niagara.", StringComparison.Ordinal) ||
        classPath.StartsWith("/Script/EndGame.EndNiagaraDataInterface", StringComparison.Ordinal) ||
        classPath is "/Script/EndGame.EndNDIVolumetricFogProbe" or "/Script/Engine.VectorFieldStatic" or
            "/Script/Engine.ShaderResourceBuffer" or "/Script/Engine.EffectAppendixMesh");

    private static (int Offset, int Size)?[] ReadZenIoExportRanges(byte[] source, string path,
        CUE4Parse.UE4.Versions.VersionContainer versions, ExportRecord[] exports)
    {
        using var archive = new FByteArchive(path, source, versions);
        var summary = new FZenPackageSummary(archive);
        var allExportDataOffset = (long)summary.HeaderSize;
        var ranges = new (int Offset, int Size)?[exports.Length];
        for (var index = 0; index < exports.Length; index++)
        {
            var export = exports[index];
            var position = allExportDataOffset + export.serialOffset;
            if (position >= 0 && export.serialSize >= 0 && position <= source.LongLength - export.serialSize)
                ranges[index] = ((int)position, (int)export.serialSize);
        }
        return ranges;
    }

    internal static (int Offset, int Size)?[] ReadIoExportRanges(byte[] source, string path,
        CUE4Parse.UE4.Versions.VersionContainer versions, long[] exportSizes)
    {
        // This is the UE4 IoStore layout used by Rebirth. Physical export offsets
        // follow the serialize commands, while cooked offsets describe the package.
        using var archive = new FByteArchive(path, source, versions);
        var summary = archive.Read<FPackageSummary>();
        var bundleTableSize = (long)summary.GraphDataOffset - summary.ExportBundlesOffset;
        var position = (long)summary.GraphDataOffset + summary.GraphDataSize;
        const int bundleEntrySize = sizeof(uint) * 2;
        if (summary.ExportBundlesOffset < archive.Position || bundleTableSize < 0 ||
            bundleTableSize % bundleEntrySize != 0 || summary.GraphDataSize < 0 || position > source.LongLength)
            throw new InvalidDataException("Invalid Niagara IoStore bundle offsets.");

        archive.Position = summary.ExportBundlesOffset;
        var slots = bundleTableSize / bundleEntrySize;
        long commandCount = 0;
        var headers = new List<FExportBundleHeader>();
        while (commandCount < slots)
        {
            var header = new FExportBundleHeader(archive);
            headers.Add(header);
            slots--;
            commandCount += header.EntryCount;
        }
        if (commandCount != slots || commandCount > int.MaxValue)
            throw new InvalidDataException("Invalid Niagara IoStore bundle table.");

        var commands = archive.ReadArray<FExportBundleEntry>((int)commandCount);
        var ranges = new (int Offset, int Size)?[exportSizes.Length];
        foreach (var header in headers)
        {
            if ((long)header.FirstEntryIndex + header.EntryCount > commands.Length)
                throw new InvalidDataException("Niagara IoStore bundle commands exceed the table.");
            for (var index = 0u; index < header.EntryCount; index++)
            {
                var command = commands[header.FirstEntryIndex + index];
                if (command.CommandType != EExportCommandType.ExportCommandType_Serialize)
                    continue;
                var exportIndex = command.LocalExportIndex;
                if (exportIndex >= exportSizes.Length)
                    throw new InvalidDataException("Niagara IoStore bundle points outside the export map.");
                var size = exportSizes[exportIndex];
                if (size < 0 || position > source.LongLength - size || ranges[exportIndex] is not null)
                    throw new InvalidDataException($"Niagara export {exportIndex} has an invalid IoStore range.");
                ranges[exportIndex] = ((int)position, (int)size);
                position += size;
            }
        }
        return ranges;
    }

    private static string EncodeExport(byte[] source, ExportRecord export, long position)
    {
        ValidateSpan(source, export, position);
        return Convert.ToBase64String(source, (int)position, (int)export.serialSize);
    }

    private static void ValidateSpan(byte[] source, ExportRecord export, long position)
    {
        if (position < 0 || export.serialSize < 0 || position > source.LongLength - export.serialSize)
            throw new InvalidDataException($"Niagara export {export.index} lies outside its package bytes.");
    }

    private static StoredRange? GetStoredRange(GameFile file)
    {
        if (file is OsGameFile loose)
            return new StoredRange(loose.ActualFile.FullName, 0, file.Size);
        if (file is not FPakEntry { IsEncrypted: false, CompressionMethod: CompressionMethod.None } entry ||
            entry.Vfs is not PakFileReader pak || !Path.IsPathFullyQualified(pak.Path) || !File.Exists(pak.Path))
            return null;

        var offset = checked(entry.Offset + entry.StructSize);
        return offset >= 0 && entry.Size >= 0 && offset <= pak.Length - entry.Size
            ? new StoredRange(pak.Path, offset, entry.Size) : null;
    }

    private static long CopyArchive(GameFile file, string output)
    {
        if (file.Size <= 0)
            throw new InvalidDataException("The mounted shader archive is empty.");
        // CreateNew protects existing files. Only clean up after our own open succeeds.
        var destination = new FileStream(output, FileMode.CreateNew, FileAccess.Write);
        try
        {
            using (destination)
            {
                for (var offset = 0L; offset < file.Size;)
                {
                    var count = (int)Math.Min(CopyBufferSize, file.Size - offset);
                    var range = new FByteBulkDataHeader(default, count, (uint)count, offset, default);
                    var chunk = file.Read(range);
                    if (chunk.Length != count)
                        throw new EndOfStreamException("Incomplete shader archive read.");
                    destination.Write(chunk);
                    offset += count;
                }
            }
            return file.Size;
        }
        catch
        {
            File.Delete(output);
            throw;
        }
    }
}
