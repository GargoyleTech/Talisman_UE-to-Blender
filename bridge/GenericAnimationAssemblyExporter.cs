using CUE4Parse.FileProvider;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Exports.Animation;

/// <summary>Authored montage/composite layout, without animation Blueprint execution.</summary>
internal static class GenericAnimationAssemblyExporter
{
    public static Dictionary<string, object?> Index(DefaultFileProvider provider, string skeletonPath, string? filter)
    {
        var target = GenericUnreal.ResolveAsset(provider, skeletonPath);
        if (!provider.Files.ContainsKey(target)) throw new FileNotFoundException("Skeleton is not mounted.", target);
        var paths = new SortedSet<string>(StringComparer.OrdinalIgnoreCase);
        var types = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var warnings = new List<string>();
        foreach (var type in new[] { "AnimSequence", "AnimMontage", "AnimComposite" })
        {
            var index = GenericUnreal.AssetIndex(provider, type, filter);
            warnings.AddRange((IEnumerable<string>)index["warnings"]!);
            foreach (var item in (object[])index["assets"]!)
            {
                var asset = (Dictionary<string, object?>)item;
                var path = (string)asset["path"]!;
                var tags = (Dictionary<string, string>)asset["tags"]!;
                try
                {
                    var linked = tags.GetValueOrDefault("Skeleton");
                    if (string.IsNullOrWhiteSpace(linked) || linked.Equals("None", StringComparison.OrdinalIgnoreCase))
                        linked = provider.LoadPackage(path).GetExports().OfType<UAnimationAsset>().FirstOrDefault()?.Skeleton?.ResolvedObject?.GetPathName();
                    if (!string.IsNullOrWhiteSpace(linked) && GenericUnreal.ResolveAsset(provider, linked).Equals(target, StringComparison.OrdinalIgnoreCase))
                    { paths.Add(path); types[path] = type; }
                }
                catch (Exception ex) { warnings.Add($"{path}: {ex.Message}"); }
            }
        }
        return new() { ["paths"] = paths.ToArray(), ["assetTypes"] = types,
            ["skeletonPath"] = target, ["warnings"] = warnings.Distinct().ToArray() };
    }

    public static Dictionary<string, object?> Export(DefaultFileProvider provider, IPackage package)
    {
        var source = package.GetExports().OfType<UAnimCompositeBase>().FirstOrDefault()
            ?? throw new InvalidOperationException("Package has no AnimMontage or AnimComposite.");
        var segments = new List<Dictionary<string, object?>>();
        var warnings = new List<string>();
        var sections = new List<Dictionary<string, object?>>();
        var outerRate = float.IsFinite(source.RateScale) && Math.Abs(source.RateScale) > 1e-6 ? source.RateScale : 1;
        var speed = Math.Abs(outerRate);
        var authoredLength = Math.Max(0, source.SequenceLength);

        void AddTrack(FAnimTrack? track, string slot)
        {
            foreach (var segment in track?.AnimSegments ?? [])
            {
                try
                {
                    if (segment.AnimReference?.TryLoad<UAnimSequence>(out var sequence) != true)
                        throw new NotSupportedException("Segment is not a readable AnimSequence; nested assemblies are not evaluated.");
                    var lo = segment.AnimStartTime;
                    var hi = segment.AnimEndTime;
                    var rate = segment.GetValidPlayRate();
                    var loops = Math.Max(1, segment.LoopingCount);
                    if (!float.IsFinite(lo) || !float.IsFinite(hi) || lo < 0 || hi <= lo || hi > sequence.SequenceLength + 0.001f ||
                        !float.IsFinite(rate) || !float.IsFinite(segment.StartPos) || segment.StartPos < 0 || loops > 10000)
                        throw new InvalidOperationException("Invalid segment trim, rate, position or loop count.");
                    var duration = loops * (hi - lo) / Math.Abs(rate);
                    authoredLength = Math.Max(authoredLength, segment.StartPos + duration);
                    segments.Add(new() {
                        ["assetPath"] = GenericUnreal.ResolveAsset(provider, sequence.GetPathName()),
                        ["objectPath"] = sequence.GetPathName(), ["slot"] = slot,
                        ["start"] = segment.StartPos / speed, ["sourceStart"] = lo, ["sourceEnd"] = hi,
                        ["playRate"] = rate * outerRate, ["loops"] = loops, ["duration"] = duration / speed,
                    });
                }
                catch (Exception ex) { warnings.Add($"Slot {slot}: {ex.Message}"); }
            }
        }

        if (source is UAnimMontage montage)
        {
            foreach (var track in montage.SlotAnimTracks ?? []) AddTrack(track.AnimTrack, track.SlotName.Text);
            foreach (var section in montage.CompositeSections ?? [])
                sections.Add(new() { ["name"] = section.SectionName.Text,
                    ["start"] = section.GetTime() / speed, ["next"] = section.NextSectionName.IsNone ? null : section.NextSectionName.Text });
        }
        else if (source is UAnimComposite composite) AddTrack(composite.AnimationTrack, "DefaultSlot");
        if (outerRate < 0)
        {
            foreach (var segment in segments)
                segment["start"] = authoredLength / speed - (float)segment["start"]! - (float)segment["duration"]!;
            foreach (var section in sections) section["start"] = authoredLength / speed - (float)section["start"]!;
        }
        if (segments.Count == 0) throw new InvalidOperationException("Assembly has no supported animation segments. " + string.Join(" ", warnings));
        return new() {
            ["kind"] = source is UAnimMontage ? "AnimMontage" : "AnimComposite", ["name"] = source.Name,
            ["skeletonPath"] = source.Skeleton?.ResolvedObject?.GetPathName(),
            ["segments"] = segments, ["sections"] = sections, ["duration"] = authoredLength / speed,
            ["warnings"] = warnings,
        };
    }
}
