#:property PublishAot=false
// One process per Release assembly. Both libraries share an assembly name.
using System.Reflection;
using System.Runtime.CompilerServices;

var wire = Assembly.LoadFrom(Path.GetFullPath(args.Single())).GetType("Wire", throwOnError: true)!;
foreach (string name in new[] { "Session", "ReadLineBytes", "ReadMore", "RequestLine", "Fill" })
{
    var method = wire.GetMethod(name, BindingFlags.NonPublic | BindingFlags.Instance);
    var type = method?.GetCustomAttribute<AsyncStateMachineAttribute>()?.StateMachineType;
    if (type == null) continue;
    if (!type.IsValueType) throw new InvalidOperationException("Expected Release state machine");
    var bytes = typeof(Unsafe).GetMethod(nameof(Unsafe.SizeOf))!.MakeGenericMethod(type).Invoke(null, null);
    Console.WriteLine($"{name},{bytes}");
}
