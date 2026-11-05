using Binding = MaterialTexturePruning.Binding;

static HashSet<string> Set(params string[] values) => new(values, StringComparer.OrdinalIgnoreCase);
var bindings = new[] {
    new Binding("Color", "Color:global", "/Game/Child.Child"),
    new Binding("Color", "Color:global", "/Game/Parent.Parent"),
    new Binding("Unused", "Unused:global", "/Game/Unused.Unused"),
    new Binding("UnusedAlias", "UnusedAlias:global", "/Game/Shared.Shared"),
    new Binding("Normal", "Normal:global", "/Game/Shared.Shared"),
    new Binding("RawUse", "RawUse:global", "/Game/Raw.Raw"),
    new Binding("StreamUse", "StreamUse:global", "/Game/Stream.Stream"),
    new Binding("Layer", "Layer:0", "/Game/Layer.Layer"),
    new Binding("Layer", "Layer:1", "/Game/LayerOther.LayerOther"),
};
var skipped = MaterialTexturePruning.Decide(bindings, Set("color", "Normal", "Layer"),
    Set("/game/raw.raw"), Set("stream"));
if (skipped.Length != 1 || skipped[0].path != "/Game/Unused.Unused")
    throw new Exception("Active aliases, inherited active defaults, layer names and other uses must survive.");
if (!new MaterialTexturePruning.Result("evaluated", "shader", skipped).Keep("/Game/Raw.Raw") ||
    new MaterialTexturePruning.Result("evaluated", "shader", skipped).Keep("/game/unused.unused"))
    throw new Exception("Path veto must be case insensitive.");
Console.WriteLine("MATERIAL_PRUNING_RULES_OK");
