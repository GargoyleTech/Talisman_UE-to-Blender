using System.Reflection;
using System.Text.Json;
using CUE4Parse.FileProvider.Objects;
using CUE4Parse.Compression;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.Assets.Objects;
using CUE4Parse.UE4.Readers;
using CUE4Parse.UE4.Versions;
using CUE4Parse.UE4.Objects.Core.Math;
using CUE4Parse.UE4.Objects.PhysicsEngine;
using Ff7r.Rebirth;

static void Check(bool value, string message)
{
    if (!value) throw new Exception(message);
}

// Generated collision previews need authored shape transforms and invalid
// bounds handling; object placement/scaling is verified in Blender separately.
var aggregate = new FKAggregateGeom(new FStructFallback());
Check(CollisionBodyExporter.Bounds(aggregate).IsValid == 0, "Empty collision bounds became valid");
aggregate.BoxElems = [new FKBoxElem(new FStructFallback())
    { Center = new FVector(10, 20, 30), Rotation = new FRotator(0, 90, 0), X = 2, Y = 4, Z = 6 }];
var boxBounds = CollisionBodyExporter.Bounds(aggregate);
Check((boxBounds.Min - new FVector(8, 19, 27)).Size() < .0001f &&
      (boxBounds.Max - new FVector(12, 21, 33)).Size() < .0001f, "Rotated collision box bounds changed");
aggregate.BoxElems = [];
aggregate.ConvexElems = [new FKConvexElem(new FStructFallback())
    { VertexData = [new FVector(1, 2, 3), new FVector(5, 6, 7)],
      Transform = new FTransform(new FRotator(0, 90, 0), new FVector(10, 20, 30), new FVector(2, 3, 4)) }];
var convexBounds = CollisionBodyExporter.Bounds(aggregate);
Check((convexBounds.Min - new FVector(-8, 22, 42)).Size() < .0001f &&
      (convexBounds.Max - new FVector(4, 30, 58)).Size() < .0001f, "Convex collision transform changed");
aggregate.ConvexElems[0].VertexData = [];
aggregate.ConvexElems[0].ElemBox = new FBox(new FVector(1, 2, 3), new FVector(5, 6, 7));
var fallbackBounds = CollisionBodyExporter.Bounds(aggregate);
Check((fallbackBounds.Min - convexBounds.Min).Size() < .0001f &&
      (fallbackBounds.Max - convexBounds.Max).Size() < .0001f, "Convex ElemBox fallback changed");
aggregate.ConvexElems = [];
aggregate.SphylElems = [new FKSphylElem(new FStructFallback())
    { Rotation = new FRotator(0, 0, 90), Radius = 2, Length = 10 }];
var capsuleBounds = CollisionBodyExporter.Bounds(aggregate);
Check((capsuleBounds.Min - new FVector(-2, -7, -2)).Size() < .0001f &&
      (capsuleBounds.Max - new FVector(2, 7, 2)).Size() < .0001f, "Capsule collision axis changed");
Console.WriteLine("COLLISION_BOUNDS_OK");

var directory = Path.GetFullPath(args[0]);
Directory.CreateDirectory(directory);
var mesh = new Dictionary<string, object?>
{
    ["name"] = "BinaryFixture", ["vertexCount"] = 3, ["triangleCount"] = 1,
    ["positions"] = new[] { new[] { 0f, 0f, 0f }, new[] { 1f, 0f, 0f }, new[] { 0f, 1f, 0f } },
    ["normals"] = Enumerable.Repeat(new[] { 0f, 0f, 1f }, 3).ToArray(),
    ["tangents"] = Enumerable.Repeat(new[] { 1f, 0f, 0f, -1f }, 3).ToArray(),
    ["uvChannels"] = new object[] { new[] { new[] { 0f, 0f }, new[] { 1f, 0f }, new[] { 0f, 1f } } },
    ["colors"] = new[] { new[] { 255, 0, 0, 128 }, new[] { 0, 255, 0, 64 }, new[] { 0, 0, 255, 255 } },
    ["indices"] = new uint[] { 0, 1, 2 },
    ["collisionMaterialIndices"] = new[] { 12 }, ["collisionShapeIndices"] = new[] { 3 },
    ["sections"] = new[] { new { materialIndex = 0, firstIndex = 0, triangleCount = 1 } },
    ["boneNames"] = new[] { "root", "tip" },
    ["weights"] = new object[] { new[] { new[] { 0f, .25f }, new[] { 1f, .75f } },
        Array.Empty<float[]>(), new[] { new[] { 1f, 1f } } },
};
var binary = BinaryGeometryExporter.Export(mesh, directory);
Check(!binary.ContainsKey("positions") && !binary.ContainsKey("weights"), "Numeric data remained in JSON");
Check(mesh.ContainsKey("positions"), "Legacy payload was mutated");
File.WriteAllText(Path.Combine(directory, "fixture.json"), JsonSerializer.Serialize(binary));
var manifest = JsonSerializer.SerializeToElement(binary).GetProperty("binaryGeometry");
var geometryDirectory = manifest.GetProperty("directory").GetString()!;
Check(!binary.ContainsKey("collisionMaterialIndices") && !binary.ContainsKey("collisionShapeIndices"),
    "Collision face arrays remained in JSON");
Check(File.ReadAllBytes(Path.Combine(geometryDirectory, "collisionMaterialIndices.bin")).SequenceEqual(new byte[] { 12, 0, 0, 0 }) &&
    File.ReadAllBytes(Path.Combine(geometryDirectory, "collisionShapeIndices.bin")).SequenceEqual(new byte[] { 3, 0, 0, 0 }),
    "Collision face attributes changed in the binary transport");
Check(File.ReadAllBytes(Path.Combine(geometryDirectory, "weightOffsets.bin"))
    .SequenceEqual(new byte[] { 0, 0, 0, 0, 2, 0, 0, 0, 2, 0, 0, 0, 3, 0, 0, 0 }),
    "Ragged offsets changed");
using (var reader = new BinaryReader(File.OpenRead(Path.Combine(geometryDirectory, "weightPairs.bin"))))
    foreach (var expected in new[] { 0f, .25f, 1f, .75f, 1f, 1f })
        Check(reader.ReadSingle() == expected, "Skin influence changed");
Check(File.ReadAllBytes(Path.Combine(geometryDirectory, "colors.bin"))
    .SequenceEqual(new byte[] { 255, 0, 0, 128, 0, 255, 0, 64, 0, 0, 255, 255 }), "Colors changed");
var before = Directory.GetDirectories(directory).Length;
var broken = new Dictionary<string, object?>(mesh) { ["indices"] = new[] { 0, 1, 9 } };
try { BinaryGeometryExporter.Export(broken, directory); throw new Exception("Accepted invalid index"); }
catch (InvalidDataException) { }
Check(Directory.GetDirectories(directory).Length == before, "Partial geometry directory leaked");

using var provider = new CachedFileProvider(directory, SearchOption.TopDirectoryOnly,
    new VersionContainer(EGame.GAME_UE4_27), StringComparer.OrdinalIgnoreCase);
var package = DispatchProxy.Create<IPackage, EmptyPackage>();
var file = new FixtureFile("Map.umap");
var reads = 0;
IPackage Read() { reads++; return package; }
Check(ReferenceEquals(provider.GetOrLoad(file, Read), provider.GetOrLoad(file, Read)) && reads == 1,
    "Repeated package was loaded again");
for (var i = 0; i < 40; i++) provider.GetOrLoad(new FixtureFile($"Mesh{i}.uasset"), Read);
using (var stats = JsonDocument.Parse(JsonSerializer.Serialize(provider.PackageCacheStats())))
    Check(stats.RootElement.GetProperty("entries").GetInt32() == 32 &&
        stats.RootElement.GetProperty("evictions").GetInt64() == 9, "LRU entry bound failed");
provider.GetOrLoad(file, Read);
Check(reads == 42, "LRU eviction did not reload its package");
provider.ClearPackageCache();
var failed = new FixtureFile("Failed.uasset");
try { provider.GetOrLoad(failed, () => throw new IOException("fixture")); }
catch (IOException) { }
provider.GetOrLoad(failed, Read);
var huge = new FixtureFile("Huge.umap", 300L * 1024 * 1024);
provider.GetOrLoad(huge, Read); provider.GetOrLoad(huge, Read);
Check(reads == 45, "Failure or oversize request was cached");
provider.ClearPackageCache();
for (var i = 0; i < 3; i++) provider.GetOrLoad(new FixtureFile($"Big{i}.umap", 100L * 1024 * 1024), Read);
using (var stats = JsonDocument.Parse(JsonSerializer.Serialize(provider.PackageCacheStats())))
    Check(stats.RootElement.GetProperty("entries").GetInt32() == 2, "Serialized byte bound failed");
provider.ClearPackageCache();
Console.WriteLine("GEOMETRY_AND_PACKAGE_CACHE_OK");

var inventoryCache = new MaterialInventoryCache();
var inventoriesBuilt = 0;
MaterialInventoryCache.Inventory Inventory() { inventoriesBuilt++; return new("material", "type", [new("/Game/T.T", "Albedo")], ["/Game/Parent.Parent"], []); }
var inventory = inventoryCache.GetOrAdd("object:/Game/M.M", Inventory);
Check(ReferenceEquals(inventory, inventoryCache.GetOrAdd("OBJECT:/game/m.m", Inventory)) && inventoriesBuilt == 1,
    "Shared inventory was rebuilt or its path matching changed");
for (var i = 0; i < 4100; i++) inventoryCache.GetOrAdd($"object:{i}", Inventory);
inventoryCache.GetOrAdd("object:/Game/M.M", Inventory);
Check(inventoriesBuilt == 4102, "Material inventory bound did not evict old entries");
var graphCache = new MaterialInventoryCache();
graphCache.CacheResolvedGraph(new Dictionary<string, MaterialInventoryCache.Inventory>
{
    ["parent"] = new("Parent", "Material", [new("/Game/T.T", "BaseColor")], ["function"], []),
    ["function"] = new("Function", "MaterialFunction", [new("/Game/N.N", "Normal"), new("/Game/T.T")], ["parent"], []),
    ["incomplete"] = new("Incomplete", "Material", [], ["missing"], []),
});
Check(graphCache.TryGet("resolved:parent", out var resolvedGraph) && resolvedGraph.Textures.Length == 2 &&
    resolvedGraph.Dependencies.Length == 0 && resolvedGraph.Textures.Any(t => t.Label == "BaseColor"),
    "Shared/cyclic material closure lost a parameter label or dependency texture");
Check(!graphCache.TryGet("resolved:incomplete", out _), "An incomplete material traversal was cached as complete");
var sourceFile = new FixtureFile("Source.uasset");
Check(ReferenceEquals(provider.ReadSource(sourceFile), provider.ReadSource(sourceFile)) && sourceFile.ReadCount == 1,
    "Primary source buffer was decompressed twice");
provider.ClearPackageCache();
provider.ReadSource(sourceFile);
Check(sourceFile.ReadCount == 2, "Source cleanup retained raw bytes");
var transform = new CUE4Parse.UE4.Objects.Core.Math.FTransform(
    new CUE4Parse.UE4.Objects.Core.Math.FQuat(0, 0, 0, 1),
    new CUE4Parse.UE4.Objects.Core.Math.FVector(1, 2, 3),
    new CUE4Parse.UE4.Objects.Core.Math.FVector(4, 5, 6));
var instances = JsonSerializer.SerializeToElement(InstanceTransformExporter.Export(new[] { transform }, directory)).GetProperty("binaryInstances");
using (var reader = new BinaryReader(File.OpenRead(Path.Combine(directory, instances.GetProperty("file").GetString()!))))
    foreach (var expected in new[] { 1f, 2f, 3f, 1f, 0f, 0f, 0f, 4f, 5f, 6f })
        Check(reader.ReadSingle() == expected, "Native instance stream layout changed");
using (var batch = new InstanceTransformExporter(directory))
{
    var first = JsonSerializer.SerializeToElement(batch.Write(new[] { transform })).GetProperty("binaryInstances");
    var second = JsonSerializer.SerializeToElement(batch.Write(new[] { transform, transform })).GetProperty("binaryInstances");
    Check(first.GetProperty("file").GetString() == second.GetProperty("file").GetString() &&
        second.GetProperty("byteOffset").GetInt64() == 40, "Foliage components did not share a correctly bounded stream");
    batch.Complete();
    Check(new FileInfo(Path.Combine(directory, first.GetProperty("file").GetString()!)).Length == 120,
        "Batched foliage stream has an incorrect byte length");
}
Console.WriteLine("MATERIAL_SOURCE_AND_INSTANCE_CACHE_OK");

// Exercise the bundled bridge's actual property converter. Moss ships a fern
// with ComponentVelocity=(NaN, NaN, -Infinity); unrelated placement data must
// remain usable and its JSON must still parse with the default strict reader.
var bridgeAssembly = Assembly.LoadFrom(Path.Combine(AppContext.BaseDirectory, "TalismanGameAssetBridge.dll"));
var propertyConverter = bridgeAssembly.GetType("Program")!
    .GetMethods(BindingFlags.NonPublic | BindingFlags.Static)
    .Single(method => method.Name.Contains("g__ConvertValue|", StringComparison.Ordinal));
object? ConvertProperty(object value) => propertyConverter.Invoke(null, [value, 0]);
var previousCulture = System.Globalization.CultureInfo.CurrentCulture;
try
{
    System.Globalization.CultureInfo.CurrentCulture = System.Globalization.CultureInfo.GetCultureInfo("fr-FR");
    var actor = new Dictionary<string, object?>
    {
        ["Name"] = "SM_Fern_0",
        ["Properties"] = new Dictionary<string, object?>
        {
            ["ComponentVelocity"] = ConvertProperty(new CUE4Parse.UE4.Objects.Core.Math.FVector(
                float.NaN, float.NaN, float.NegativeInfinity)),
            ["RelativeLocation"] = ConvertProperty(new CUE4Parse.UE4.Objects.Core.Math.FVector(
                2071.8198f, 222.32147f, 502.24307f)),
            ["SpecialNumbers"] = ConvertProperty(new object[]
            {
                float.PositiveInfinity, double.NaN, double.PositiveInfinity, double.NegativeInfinity,
                15470.784f, double.MaxValue,
            }),
        },
    };
    using var document = JsonDocument.Parse(JsonSerializer.Serialize(new { ok = true, actors = new[] { actor } }));
    var properties = document.RootElement.GetProperty("actors")[0].GetProperty("Properties");
    var velocity = properties.GetProperty("ComponentVelocity");
    Check(velocity.GetProperty("X").GetString() == "NaN" &&
        velocity.GetProperty("Y").GetString() == "NaN" &&
        velocity.GetProperty("Z").GetString() == "-Infinity", "Non-finite vector values were not preserved as text");
    var location = properties.GetProperty("RelativeLocation");
    Check(location.GetProperty("X").GetSingle() == 2071.8198f &&
        location.GetProperty("Y").GetSingle() == 222.32147f &&
        location.GetProperty("Z").GetSingle() == 502.24307f, "Finite placement values changed");
    var numbers = properties.GetProperty("SpecialNumbers");
    Check(numbers[0].GetString() == "Infinity" && numbers[1].GetString() == "NaN" &&
        numbers[2].GetString() == "Infinity" && numbers[3].GetString() == "-Infinity",
        "Non-finite scalar values changed with culture or precision");
    Check(numbers[4].GetSingle() == 15470.784f && numbers[5].GetDouble() == double.MaxValue,
        "Finite HDR or double values were clamped or converted to text");
}
finally { System.Globalization.CultureInfo.CurrentCulture = previousCulture; }
Console.WriteLine("NONFINITE_PROPERTY_JSON_OK");

// Hi-Fi Rush's native subclasses deserialize as plain UObject. Their serialized
// mesh references still use the ordinary UE contract and must reach placement.
var componentClassifier = bridgeAssembly.GetType("GenericUnreal")!
    .GetMethod("ComponentType", BindingFlags.Public | BindingFlags.Static)!;
string? ClassifyComponent(string className)
{
    var component = new CUE4Parse.UE4.Assets.Exports.UObject
    {
        Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass(className)),
    };
    return (string?)componentClassifier.Invoke(null, [component]);
}
Check(ClassifyComponent("HbkStaticMeshComponent") == "StaticMeshComponent",
    "Custom static components were silently omitted");
Check(ClassifyComponent("BillboardComponent") == "BillboardComponent" &&
      ClassifyComponent("MaterialBillboardComponent") is null &&
      ClassifyComponent("MJBillboardComponent") is null,
    "Stock billboards must route without guessing material or game-specific sprite contracts");
Console.WriteLine("BILLBOARD_ROUTES_OK");
// Exercise the actual map exporter on both routes: cooked instances commonly
// store sprite crop/visibility only on their Blueprint component templates.
FPropertyTag BillboardFloat(string name, float value) => new()
{
    Name = new(name), PropertyType = new("FloatProperty"),
    Tag = new CUE4Parse.UE4.Assets.Objects.Properties.FloatProperty(value),
};
var billboardTemplate = new CUE4Parse.UE4.Assets.Exports.UObject { Name = "SpriteTemplate" };
billboardTemplate.Properties.Add(BillboardFloat("UL", 128));
billboardTemplate.Properties.Add(BillboardFloat("ScreenSize", 0));
billboardTemplate.Properties.Add(new FPropertyTag
{
    Name = new("bHiddenInGame"), PropertyType = new("BoolProperty"),
    Tag = new CUE4Parse.UE4.Assets.Objects.Properties.BoolProperty(false),
});
var billboardFixture = new CUE4Parse.UE4.Assets.Exports.UObject
{
    Name = "BillboardFixture",
    Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("BillboardComponent")),
    Template = new ResolvedLoadedObject(billboardTemplate),
};
billboardFixture.Properties.Add(BillboardFloat("UL", 64));
var billboardDefault = new CUE4Parse.UE4.Assets.Exports.UObject
{
    Name = "BillboardDefault", Class = billboardFixture.Class,
};
var billboardPackage = DispatchProxy.Create<IPackage, BillboardPackage>();
((BillboardPackage)(object)billboardPackage).Exports = [billboardFixture, billboardDefault];
var mapExporter = propertyConverter.DeclaringType!.GetMethods(BindingFlags.NonPublic | BindingFlags.Static)
    .Single(method => method.Name.Contains("g__ExportUmapActors|", StringComparison.Ordinal));
foreach (var genericRoute in new[] { false, true })
{
    var payload = mapExporter.Invoke(null, [provider, "Fixture.umap", billboardPackage, genericRoute, null]);
    var exported = JsonSerializer.SerializeToElement(payload).GetProperty("actors");
    Check(exported.GetArrayLength() == 2, "Billboards were dropped by a map export route");
    var authored = exported[0].GetProperty("Properties");
    var defaults = exported[1].GetProperty("Properties");
    Check(authored.GetProperty("UL").GetSingle() == 64 &&
          authored.GetProperty("ScreenSize").GetSingle() == 0 &&
          !authored.GetProperty("bHiddenInGame").GetBoolean(),
        "Billboard template values or explicit instance overrides were lost");
    Check(defaults.GetProperty("bHiddenInGame").GetBoolean() &&
          defaults.GetProperty("bAbsoluteScale").GetBoolean(), "Billboard native defaults were lost");
}
Console.WriteLine("BILLBOARD_MAP_TEMPLATES_OK");
Check(ClassifyComponent("ArrowComponent") == "ArrowComponent" &&
      ClassifyComponent("TresDebugArrowComponent") is null &&
      ClassifyComponent("ExtendableArrowComponent") is null,
    "Arrow helpers must route without assuming game-specific arrow behavior");
var arrowTemplate = new CUE4Parse.UE4.Assets.Exports.UObject { Name = "ArrowTemplate" };
arrowTemplate.Properties.Add(BillboardFloat("ArrowLength", 150));
arrowTemplate.Properties.Add(BillboardFloat("ScreenSize", 0));
foreach (var (name, value) in new[] { ("bHiddenInGame", false), ("bTreatAsASprite", true), ("bUseInEditorScaling", false) })
    arrowTemplate.Properties.Add(new FPropertyTag {
        Name = new(name), PropertyType = new("BoolProperty"),
        Tag = new CUE4Parse.UE4.Assets.Objects.Properties.BoolProperty(value),
    });
var nativeArrow = new CUE4Parse.UE4.Assets.Exports.Component.UArrowComponent {
    Name = "NativeArrow", ArrowSize = 2, ArrowLength = 120,
    ArrowColor = new(10, 20, 30, 40),
    Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("ArrowComponent")),
};
var templatedArrow = new CUE4Parse.UE4.Assets.Exports.Component.UArrowComponent {
    Name = "TemplatedArrow", ArrowSize = 3, ArrowLength = 90,
    Class = nativeArrow.Class, Template = new ResolvedLoadedObject(arrowTemplate),
};
templatedArrow.Properties.Add(BillboardFloat("ArrowSize", 0));
var plainArrow = new CUE4Parse.UE4.Assets.Exports.UObject { Name = "PlainArrow", Class = nativeArrow.Class };
((BillboardPackage)(object)billboardPackage).Exports = [nativeArrow, templatedArrow, plainArrow];
foreach (var genericRoute in new[] { false, true })
{
    var payload = mapExporter.Invoke(null, [provider, "Arrows.umap", billboardPackage, genericRoute, null]);
    var exported = JsonSerializer.SerializeToElement(payload).GetProperty("actors");
    Check(exported.GetArrayLength() == 3, "An arrow was dropped from a map export route");
    var nativeProps = exported[0].GetProperty("Properties");
    var templateProps = exported[1].GetProperty("Properties");
    var defaults = exported[2].GetProperty("Properties");
    Check(nativeProps.GetProperty("ArrowSize").GetSingle() == 2 &&
          nativeProps.GetProperty("ArrowLength").GetSingle() == 120 &&
          nativeProps.GetProperty("ArrowColor").GetProperty("G").GetInt32() == 20,
        "Native arrow size/length/color from the audit were lost");
    Check(templateProps.GetProperty("ArrowSize").GetSingle() == 0 &&
          templateProps.GetProperty("ArrowLength").GetSingle() == 150 &&
          templateProps.GetProperty("ScreenSize").GetSingle() == 0 &&
          !templateProps.GetProperty("bHiddenInGame").GetBoolean() &&
          templateProps.GetProperty("bTreatAsASprite").GetBoolean() &&
          !templateProps.GetProperty("bUseInEditorScaling").GetBoolean(),
        "Arrow instance/template settings did not override native fallbacks");
    Check(defaults.GetProperty("ArrowLength").GetSingle() == 80 &&
          defaults.GetProperty("ArrowSize").GetSingle() == 1 &&
          defaults.GetProperty("bHiddenInGame").GetBoolean(), "Plain UObject arrow defaults were lost");
}
Console.WriteLine("ARROW_MAP_NATIVE_AND_TEMPLATES_OK");
Check(ClassifyComponent("SceneCaptureComponent2D") == "SceneCaptureComponent2D" &&
      ClassifyComponent("SBSceneCaptureComponent2D") == "SceneCaptureComponent2D" &&
      ClassifyComponent("RSSceneCaptureComponent2D") == "SceneCaptureComponent2D" &&
      ClassifyComponent("SceneCaptureComponentCube") is null &&
      ClassifyComponent("UnknownSceneCaptureComponent2D") is null,
    "Capture camera routes must preserve the established 2D contract");
FPropertyTag CaptureInt(string name, int value) => new() {
    Name = new(name), PropertyType = new("IntProperty"),
    Tag = new CUE4Parse.UE4.Assets.Objects.Properties.IntProperty(value),
};
var renderTarget = new CUE4Parse.UE4.Assets.Exports.UObject {
    Name = "RT_Monitor", Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("TextureRenderTarget2D")),
};
renderTarget.Properties.Add(CaptureInt("SizeX", 1280));
renderTarget.Properties.Add(CaptureInt("SizeY", 720));
((BillboardPackage)(object)billboardPackage).References[50] = renderTarget;
var captureTemplate = new CUE4Parse.UE4.Assets.Exports.UObject { Name = "CaptureTemplate" };
captureTemplate.Properties.Add(BillboardFloat("FOVAngle", 60));
captureTemplate.Properties.Add(CaptureInt("ProjectionType", 1));
captureTemplate.Properties.Add(new FPropertyTag {
    Name = new("TextureTarget"), PropertyType = new("ObjectProperty"),
    Tag = new CUE4Parse.UE4.Assets.Objects.Properties.ObjectProperty(
        new CUE4Parse.UE4.Objects.UObject.FPackageIndex(billboardPackage, 50)),
});
captureTemplate.Properties.Add(new FPropertyTag {
    Name = new("bCaptureEveryFrame"), PropertyType = new("BoolProperty"),
    Tag = new CUE4Parse.UE4.Assets.Objects.Properties.BoolProperty(false),
});
var captureFixture = new CUE4Parse.UE4.Assets.Exports.UObject {
    Name = "Capture", Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("SceneCaptureComponent2D")),
    Template = new ResolvedLoadedObject(captureTemplate),
};
captureFixture.Properties.Add(BillboardFloat("FOVAngle", 75));
var nullCapture = new CUE4Parse.UE4.Assets.Exports.UObject {
    Name = "NullCapture", Class = captureFixture.Class, Template = captureFixture.Template,
};
nullCapture.Properties.Add(new FPropertyTag {
    Name = new("TextureTarget"), PropertyType = new("ObjectProperty"),
    Tag = new CUE4Parse.UE4.Assets.Objects.Properties.ObjectProperty(new()),
});
var captureAlias = new CUE4Parse.UE4.Assets.Exports.UObject {
    Name = "AliasCapture", Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("SBSceneCaptureComponent2D")),
};
((BillboardPackage)(object)billboardPackage).Exports = [captureFixture, nullCapture, captureAlias];
foreach (var genericRoute in new[] { false, true })
{
    var payload = mapExporter.Invoke(null, [provider, "Captures.umap", billboardPackage, genericRoute, null]);
    var exported = JsonSerializer.SerializeToElement(payload).GetProperty("actors");
    Check(exported.GetArrayLength() == 3, "Capture cameras were omitted from a map route");
    var props = exported[0].GetProperty("Properties");
    Check(props.GetProperty("FOVAngle").GetSingle() == 75 &&
          props.GetProperty("ProjectionType").GetInt32() == 1 &&
          !props.GetProperty("bCaptureEveryFrame").GetBoolean() &&
          props.GetProperty("TextureTargetSizeX").GetInt32() == 1280 &&
          props.GetProperty("TextureTargetSizeY").GetInt32() == 720 &&
          props.GetProperty("TextureTarget").GetProperty("ObjectPath").GetString()!.EndsWith("RT_Monitor"),
        "Capture template optics, render-target identity or dimensions were lost");
    Check(!exported[1].GetProperty("Properties").TryGetProperty("TextureTargetSizeX", out _),
        "Explicit null render target incorrectly inherited the template target");
    Check(exported[2].GetProperty("Type").GetString() == "SceneCaptureComponent2D" &&
          exported[2].GetProperty("SourceType").GetString() == "SBSceneCaptureComponent2D",
        "Capture alias lost its source class identity");
}
Console.WriteLine("SCENE_CAPTURE_MAP_TARGET_AND_TEMPLATES_OK");
Check(ClassifyComponent("HbkSkeletalMeshComponent") == "SkeletalMeshComponent",
    "Custom skeletal components were silently omitted");
  Check(ClassifyComponent("HbkSplineMeshComponent") == "SplineMeshComponent" &&
      ClassifyComponent("SplineMeshComponent") == "SplineMeshComponent",
    "Spline geometry was incorrectly exported as a rigid placement");
  Check(ClassifyComponent("SplineComponent") == "SplineComponent" &&
      ClassifyComponent("TngSplineComponent") == "SplineComponent",
      "Authored spline paths were silently omitted");
Check(ClassifyComponent("SQEX_SplineComponent") == "SplineComponent" &&
      ClassifyComponent("SQEX_SplineRootComponent") == "SceneComponent" &&
      ClassifyComponent("LevelStreamingKismet") == "LevelStreamingKismet",
    "SQEX spline hierarchy or legacy sublevel references were omitted");
Check(ClassifyComponent("PathComponent") == "SplineComponent" &&
      ClassifyComponent("PathFollowingComponent") is null &&
      ClassifyComponent("CustomPathComponent") is null,
    "Authored PathRuntime curves must import without treating pathfinding systems as splines");
Check(ClassifyComponent("EndSplineBrushComponent") == "SplineComponent" &&
      ClassifyComponent("EndStreamingVolume") is null,
    "Rebirth brush outlines must reach curve import without converting volume actors to paths");
Check(ClassifyComponent("CustomInstancedStaticMeshComponent") is null,
    "An unparsed native instance stream was collapsed to a single mesh");
Check(ClassifyComponent("PointLightComponentWithCullingSettings") == "PointLightComponent" &&
      ClassifyComponent("SpotLightComponentWithCullingSettings") == "SpotLightComponent" &&
      ClassifyComponent("RectLightComponentWithCullingSettings") == "RectLightComponent" &&
      ClassifyComponent("AnimatedLightComponent") is null &&
      ClassifyComponent("DayNightLocalLightControllerComponent") is null &&
      ClassifyComponent("CustomSpotLightComponentWithCullingSettings") is null,
    "Confirmed LightCulling subclasses must import without promoting light controllers or unknown classes");
Check(ClassifyComponent("HbkStaticMeshActor") is null &&
    ClassifyComponent("HbkGimmickAnimationComponent") is null,
    "Non-mesh actors or behavior components were classified as mesh components");
// Recognized capture subclasses share the existing probe converter. A name
// alone is insufficient when the parser did not establish that native base.
var titleBoxCapture = new CUE4Parse.UE4.Assets.Exports.Component.UBoxReflectionCaptureComponent
{
    Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("BoxReflectionCaptureSAComponent")),
};
var titleSphereCapture = new CUE4Parse.UE4.Assets.Exports.Component.USphereReflectionCaptureComponent
{
    Class = new ResolvedLoadedObject(new CUE4Parse.UE4.Objects.UObject.UScriptClass("TitleSphereCapture")),
};
Check((string?)componentClassifier.Invoke(null, [titleBoxCapture]) == "BoxReflectionCaptureComponent" &&
      (string?)componentClassifier.Invoke(null, [titleSphereCapture]) == "SphereReflectionCaptureComponent" &&
      ClassifyComponent("BoxReflectionCaptureSAComponent") is null,
    "Native capture subclasses were omitted or inferred from an unverified name");
Console.WriteLine("CUSTOM_MAP_COMPONENT_TYPES_OK");
Check(ClassifyComponent("HbkPointLightComponent") == "PointLightComponent" &&
      ClassifyComponent("HbkSpotLightComponent") == "SpotLightComponent" &&
      ClassifyComponent("HbkRectLightComponent") == "RectLightComponent" &&
      ClassifyComponent("HbkDecalComponent") == "DecalComponent" &&
      ClassifyComponent("SkyLightComponent") == "SkyLightComponent" &&
      ClassifyComponent("HbkGimmickVfxComponent") is null &&
      ClassifyComponent("UnknownSkyLightComponent") is null,
    "Skylights and confirmed Hibiki light/decal aliases must route without guessing unrelated classes");
Console.WriteLine("SKYLIGHT_HIBIKI_ROUTES_OK");

var destructionExporter = bridgeAssembly.GetType("DestructionGeometryExporter")!;
var globalsMethod = destructionExporter.GetMethod("GlobalTransforms", BindingFlags.NonPublic | BindingFlags.Static)!;
var rest = new[] {
    new FTransform(new FRotator(0, 90, 0), new FVector(100, 200, 300), new FVector(2, 3, 4)),
    new FTransform(new FRotator(0, 0, 0), new FVector(5, 0, 0), new FVector(1, 1, 1)),
};
var globals = (System.Numerics.Matrix4x4[])globalsMethod.Invoke(null, [rest, new[] { -1, 0 }])!;
var globalOrigin = System.Numerics.Vector3.Transform(System.Numerics.Vector3.Zero, globals[1]);
Check(System.Numerics.Vector3.Distance(globalOrigin, new(100, 210, 300)) < .001f,
    "Collection hierarchy lost its parent rotation, translation or nonuniform scale");
foreach (var parents in new[] { new[] { 1, 0 }, new[] { -1, 9 } })
{
    try { globalsMethod.Invoke(null, [rest, parents]); throw new Exception("Invalid collection hierarchy accepted"); }
    catch (TargetInvocationException error) when (error.InnerException is InvalidDataException) { }
}
var intactFixture = new Dictionary<string, object?> {
    ["weights"] = Enumerable.Range(0, 6).Select(i => new[] { new object[] { i < 3 ? 1f : 2f, 1f } }).ToArray(),
    ["indices"] = new[] { 0, 1, 2, 3, 4, 5 },
    ["positions"] = Enumerable.Range(0, 6).Select(i => new[] { (float)i, 0f, 0f }).ToArray(),
    ["normals"] = Enumerable.Range(0, 6).Select(_ => new[] { 0f, 0f, 1f }).ToArray(),
    ["uvChannels"] = new[] { Enumerable.Range(0, 6).Select(_ => new[] { 0f, 0f }).ToArray() },
    ["sections"] = new[] { new Dictionary<string, object?> {
        ["firstIndex"] = 0, ["triangleCount"] = 2, ["materialIndex"] = 3 } },
};
var intact = (Dictionary<string, object?>)destructionExporter.GetMethod("Apex")!.Invoke(null, [intactFixture])!;
Check((int)intact["vertexCount"]! == 3 && (int)intact["triangleCount"]! == 1 && !intact.ContainsKey("weights"),
    "Apex preview included broken chunks or retained skinning");
Check(ClassifyComponent("GeometryCollectionComponent") == "StaticMeshComponent" &&
      ClassifyComponent("DestructibleComponent") == "StaticMeshComponent" &&
      ClassifyComponent("PrefabComponent") == "SceneComponent" &&
      ClassifyComponent("UnknownDestructibleComponent") is null,
    "Authored destruction/prefab routes must be exact, without guessed game subclasses");
Console.WriteLine("DESTRUCTION_REST_GEOMETRY_OK");

public class EmptyPackage : DispatchProxy
{
    protected override object? Invoke(MethodInfo? method, object?[]? args) => null;
}

public class BillboardPackage : DispatchProxy
{
    public CUE4Parse.UE4.Assets.Exports.UObject[] Exports = [];
    public Dictionary<int, CUE4Parse.UE4.Assets.Exports.UObject> References = [];
    protected override object? Invoke(MethodInfo? method, object?[]? args) => method?.Name switch
    {
        "GetExports" => Exports.AsEnumerable(),
        "get_ExportsLazy" => Exports.Select(item => new Lazy<CUE4Parse.UE4.Assets.Exports.UObject>(() => item)).ToArray(),
        "ResolvePackageIndex" => args?[0] is CUE4Parse.UE4.Objects.UObject.FPackageIndex index &&
            References.TryGetValue(index.Index, out var item) ? new ResolvedLoadedObject(item) : null,
        _ => null,
    };
}

sealed class FixtureFile : GameFile
{
    public int ReadCount;
    public FixtureFile(string path, long size = 100) : base(path, size) { }
    public override bool IsEncrypted => false;
    public override CompressionMethod CompressionMethod => CompressionMethod.None;
    public override byte[] Read(FByteBulkDataHeader? header = null) { ReadCount++; return new byte[Size]; }
    public override FArchive CreateReader(FByteBulkDataHeader? header = null) => throw new NotSupportedException();
}
