internal static partial class MaterialTexturePruning
{
    internal sealed record Binding(string Name, string Identity, string? Path);
    internal sealed record Skipped(string path, string[] parameters, string reason);
    internal sealed record Result(string status, string? shaderSource, Skipped[] skipped)
    {
        public bool Keep(string path) => !skipped.Any(s => s.path.Equals(path, StringComparison.OrdinalIgnoreCase));
    }

    // Keep this decision separate from deserialization so incomplete evidence
    // never becomes an empty allow-list. Unlabelled references stay untouched.
    internal static Skipped[] Decide(IEnumerable<Binding> bindings, HashSet<string> active,
        HashSet<string> protectedPaths, HashSet<string> streamingNames)
    {
        var effective = new Dictionary<string, Binding>(StringComparer.OrdinalIgnoreCase);
        var all = bindings.ToArray(); // Child first, including null overrides.
        foreach (var binding in all) effective.TryAdd(binding.Identity, binding);
        return all.Where(b => !string.IsNullOrWhiteSpace(b.Path))
            .GroupBy(b => b.Path!, StringComparer.OrdinalIgnoreCase)
            .Where(group => !protectedPaths.Contains(group.Key) &&
                !streamingNames.Contains(group.Key.Split('/').Last().Split('.')[0]) &&
                !streamingNames.Contains(group.Key.Split('.').Last()) &&
                // An overridden assignment is retained if that parameter is
                // active: absence of use is stronger evidence than inheritance.
                group.All(b => !active.Contains(b.Name)) &&
                !effective.Values.Any(b => b.Path != null &&
                    b.Path.Equals(group.Key, StringComparison.OrdinalIgnoreCase) && active.Contains(b.Name)))
            .Select(group => new Skipped(group.Key, group.Select(b => b.Name).Distinct().ToArray(),
                "Named parameter absent from the nearest readable shader maps; no other known use."))
            .ToArray();
    }

}
