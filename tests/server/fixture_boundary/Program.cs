using System.Reflection;

// #269. Inspect the assembly delivered to .NET 11 applications.
var library = Assembly.LoadFile(Path.GetFullPath(args.Single()));
if (library.GetName().Name != "Http11" || library.GetType("Http11.HttpServer") is not { IsPublic: true })
    throw new InvalidDataException("Expected the Http11 server library.");

var unexpected = new List<string>();
foreach (var type in library.GetTypes())
{
    if (type.Name.StartsWith("Fixture", StringComparison.Ordinal))
        unexpected.Add(type.Name);

    if (type.Name == "BodyHandling" &&
        (!type.IsEnum || !Enum.GetNames(type).Order(StringComparer.Ordinal).SequenceEqual(["Buffer", "Pull"])))
        unexpected.Add("BodyHandling must be absent or contain only Buffer and Pull");
}

// The client has its own HandoffAsync. Only the fixture hooks on the server
// application are out of place in this assembly.
var application = library.GetType("ServerApplication", throwOnError: true)!;
const BindingFlags declared = BindingFlags.DeclaredOnly | BindingFlags.Instance | BindingFlags.Static |
                              BindingFlags.Public | BindingFlags.NonPublic;
foreach (var method in application.GetMethods(declared))
    if (method.Name is "OpenBodyStreamAsync" or "HandoffAsync")
        unexpected.Add($"{application.Name}.{method.Name}");

if (unexpected.Count != 0)
{
    Console.Error.WriteLine($"Unexpected members in Http11.dll — {string.Join(", ", unexpected)}");
    return 1;
}

Console.WriteLine("Http11.dll has no fixture-only body modes or server hooks.");
return 0;
