using System.Runtime.Loader;

// Load the same send loop three times. Each context owns one client and
// one independent copy of its library. Scheduling and GC are process-wide.
var loops = new List<Func<int, Task>>();
foreach (var path in args.Skip(1))
{
    var context = new AssemblyLoadContext(loops.Count.ToString());
    var library = context.LoadFromAssemblyPath(path);
    var driver = context.LoadFromAssemblyPath(Path.Combine(AppContext.BaseDirectory, "Loop.dll"));
    var open = driver.GetType("Loop")!.GetMethod("Open")!;
    var factory = open.CreateDelegate<Func<string, Task<Func<int, Task>>>>();
    var send = await factory(args[0]);
    if (!context.Assemblies.Contains(library) || context.Assemblies.Count(a => a.GetName().Name == "Http11") != 1)
        throw new InvalidOperationException("Expected separate library instances");
    loops.Add(send);
}

while (true)
{
    Console.WriteLine("ready");
    string command = Console.ReadLine();
    if (command == null) throw new EndOfStreamException();
    if (command == "stop") break;
    var parts = command.Split(' ');
    await loops[int.Parse(parts[0])](int.Parse(parts[1]));
}
