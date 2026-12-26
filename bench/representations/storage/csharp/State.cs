#:property PublishAot=false
// Run in a fresh process per library. The two assemblies share an identity.
using System.Reflection;
using System.Runtime.CompilerServices;

var assembly = Assembly.LoadFrom(Path.GetFullPath(args.Single()));
var wire = assembly.GetTypes().Single(t => t.Name == "Wire");
foreach (var name in new[] { "Session", "DispatchAsync" })
{
    var method = wire.GetMethod(name, BindingFlags.Instance | BindingFlags.NonPublic)!;
    var type = method.GetCustomAttribute<AsyncStateMachineAttribute>()!.StateMachineType;
    if (!type.IsValueType) throw new InvalidOperationException("Build a Release assembly");
    var bytes = typeof(Unsafe).GetMethod(nameof(Unsafe.SizeOf))!.MakeGenericMethod(type).Invoke(null, null);
    Console.WriteLine($"{name},{bytes}");
}
