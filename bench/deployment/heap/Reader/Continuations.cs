using Microsoft.Diagnostics.Runtime;
using System.Runtime.InteropServices;
using System.Text.Json;

// Only inspect a matching .NET 11 JIT dump. The runtime layout is private.
// A continuation's size alone does not tell us which method suspended.
internal static class Continuations
{
    internal static void Read(ClrRuntime runtime, IDataReader reader)
    {
        const string continuation = "System.Runtime.CompilerServices.Continuation";
        Type info = typeof(object).Assembly.GetType("System.Runtime.CompilerServices.ResumeInfo", true)!;
        ulong offset = checked((ulong)Marshal.OffsetOf(info, "DiagnosticIP"));
        var methods = new Dictionary<ulong, string>();
        var objects = new Dictionary<ulong, (string Name, ulong Size, ulong Next)>();
        foreach (var item in runtime.Heap.EnumerateObjects())
        {
            // The runtime gives different layouts different derived types.
            if (item.Type?.GetFieldByName("ResumeInfo")?.ContainingType.Name != continuation) continue;
            ulong resume = item.ReadField<ulong>("ResumeInfo");
            if (resume == 0) continue;
            if (!methods.TryGetValue(resume, out var name))
            {
                if (!reader.ReadPointer(checked(resume + offset), out ulong ip))
                    throw new InvalidDataException("Missing runtime resume metadata");
                name = Identify(runtime.GetMethodByInstructionPointer(ip));
                methods.Add(resume, name);
            }
            if (name.Length != 0)
                objects.Add(item.Address, (name, item.Size, item.ReadObjectField("Next").Address));
        }

        var linked = new HashSet<ulong>();
        foreach (var item in objects.Values)
            if (objects.ContainsKey(item.Next) && !linked.Add(item.Next))
                throw new InvalidDataException("Shared caller in parked chains");

        // Do not write addresses, raw type names or arbitrary data from the dump.
        var counts = objects.Values.GroupBy(o => (o.Name, o.Size,
            Next: objects.TryGetValue(o.Next, out var next) ? next.Name : "outside"))
            .OrderBy(g => g.Key.Name, StringComparer.Ordinal).ThenBy(g => g.Key.Size)
            .ThenBy(g => g.Key.Next, StringComparer.Ordinal)
            .Select(g => new { g.Key.Name, g.Key.Size, g.Key.Next, Count = g.Count() });
        Console.WriteLine(JsonSerializer.Serialize(counts));
    }

    static string Identify(ClrMethod? method)
    {
        if (Path.GetFileName(method?.Type.Module.Name) != "Http11.dll") return "";
        return method!.Name switch
        {
            "Session" or "RequestLine" or "Fill" or "RunSessionAsync"
                when method.Type.Name == "Wire" => method.Name,
            string n when n.StartsWith("<RunSlots>g__ConnectionSlot|", StringComparison.Ordinal) => "ConnectionSlot",
            string n when n.StartsWith("<RunSlots>g__Serve|", StringComparison.Ordinal) => "Serve",
            _ => ""
        };
    }
}
