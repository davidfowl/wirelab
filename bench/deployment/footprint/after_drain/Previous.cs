using Microsoft.Diagnostics.Runtime;
using System.Runtime.InteropServices;

// Matching .NET 11 Linux dump and DAC only. Observe direct references,
// without following the slot's closure or attributing transitive sizes.
internal static class Previous
{
    internal static object Count(ClrRuntime runtime, IDataReader reader)
    {
        const string Socket = "System.Net.Sockets.Socket";
        var info = typeof(object).Assembly.GetType("System.Runtime.CompilerServices.ResumeInfo", true)!;
        ulong offset = checked((ulong)Marshal.OffsetOf(info, "DiagnosticIP"));
        Dictionary<ulong, bool> methods = [];
        HashSet<ulong> held = [];
        int frames = 0, holding = 0, sockets = 0, disposed = 0, peers = 0, pending = 0;
        ulong bytes = 0;
        foreach (var item in runtime.Heap.EnumerateObjects())
        {
            if (!item.IsValid) throw new InvalidDataException("Incomplete heap");
            if (item.IsFree) continue;
            switch (item.Type?.Name)
            {
                case Socket:
                    sockets++;
                    if (item.ReadField<bool>("_disposed")) disposed++;
                    continue;
                case "IdleSlots+Slot":
                    if (!item.ReadObjectField("Peer").IsNull) peers++;
                    if (!item.ReadObjectField("pending").IsNull) pending++;
                    continue;
            }

            if (item.Type?.GetFieldByName("ResumeInfo")?.ContainingType.Name !=
                "System.Runtime.CompilerServices.Continuation") continue;
            ulong resume = item.ReadField<ulong>("ResumeInfo");
            if (resume == 0) continue;
            if (!methods.TryGetValue(resume, out bool slot))
            {
                if (!reader.ReadPointer(checked(resume + offset), out ulong ip))
                    throw new InvalidDataException("Missing runtime resume metadata");
                var method = runtime.GetMethodByInstructionPointer(ip);
                slot = method?.Name?.StartsWith("<RunSlots>g__ConnectionSlot|", StringComparison.Ordinal) == true
                    && Path.GetFileName(method.Type.Module.Name) == "Http11.dll";
                methods.Add(resume, slot);
            }
            if (!slot) continue;
            frames++;
            bool found = false;
            foreach (var target in item.EnumerateReferences())
            {
                if (target.Type?.Name != Socket || !target.ReadField<bool>("_disposed")) continue;
                found = true;
                if (held.Add(target.Address)) bytes = checked(bytes + target.Size);
            }
            if (found) holding++;
        }
        return new { frames, holding, previous = held.Count, bytes, sockets, disposed, peers, pending };
    }
}
