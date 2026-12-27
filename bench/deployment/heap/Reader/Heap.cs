using Microsoft.Diagnostics.Runtime;
using System.Text.Json;
using System.Diagnostics;
using System.Runtime.InteropServices;

internal static class Heap
{
    // Only publish counts. A process dump may contain application data.
    internal static void Read(string path, bool methods = false)
    {
        using var target = DataTarget.LoadDump(path);
        var clr = target.ClrVersions.Single();
        // The Linux heap dumps here report runtime version 0.0. Match the
        // exact ELF build ID before using the companion DAC from this SDK.
        string dir = RuntimeEnvironment.GetRuntimeDirectory();
        var info = new ProcessStartInfo("readelf") { RedirectStandardOutput = true };
        info.ArgumentList.Add("-n");
        info.ArgumentList.Add(Path.Combine(dir, "libcoreclr.so"));
        using var elf = Process.Start(info)!;
        string notes = elf.StandardOutput.ReadToEnd();
        elf.WaitForExit();
        string id = Convert.ToHexString(clr.ModuleInfo.BuildId.AsSpan());
        if (elf.ExitCode != 0 || id.Length == 0 ||
            !notes.Split('\n').Any(line => line.Trim().Equals("Build ID: " + id, StringComparison.OrdinalIgnoreCase)))
            throw new InvalidOperationException("runtime build mismatch");
        using var runtime = clr.CreateRuntime(Path.Combine(dir, "libmscordaccore.so"),
            ignoreMismatch: clr.Version == new Version(0, 0));
        var heap = runtime.Heap;
        if (!heap.CanWalkHeap) throw new InvalidOperationException();
        if (methods)
        {
            Continuations.Read(runtime, target.DataReader);
            return;
        }
        HashSet<ulong> blocks = [], inputs = [], outputs = [], splits = [], pool = [], receives = [];
        int sockets = 0, disposed = 0, wires = 0;
        foreach (var item in heap.EnumerateObjects())
        {
            switch (item.Type?.Name)
            {
                case "System.Byte[]" when item.AsArray().Length == 8192:
                    blocks.Add(item.Address);
                    break;
                case "System.Net.Sockets.SocketAsyncContext+BufferMemoryReceiveOperation":
                    foreach (var entry in item.EnumerateReferences()) receives.Add(entry.Address);
                    break;
                case "Wire":
                    wires++;
                    inputs.Add(item.ReadObjectField("input").Address);
                    splits.Add(item.ReadObjectField("splitLine").Address);
                    outputs.Add(item.ReadValueTypeField("output").ReadObjectField("storage").Address);
                    break;
                case "System.Net.Sockets.Socket":
                    sockets++;
                    if (item.ReadField<int>("_disposed") != 0) disposed++;
                    break;
                case "System.Buffers.SharedArrayPoolThreadLocalArray[]":
                    foreach (var entry in item.EnumerateReferences()) pool.Add(entry.Address);
                    break;
                case "System.Buffers.SharedArrayPoolPartitions+Partition":
                    foreach (var array in item.EnumerateReferences())
                        if (array.IsArray)
                            foreach (var entry in array.EnumerateReferences()) pool.Add(entry.Address);
                    break;
            }
        }
        HashSet<ulong> accounted = [];
        int Count(HashSet<ulong> refs)
        {
            refs.IntersectWith(blocks);
            if (accounted.Overlaps(refs)) throw new InvalidOperationException("overlapping owners");
            accounted.UnionWith(refs);
            return refs.Count;
        }
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            wires, sockets, disposed, buffers = blocks.Count,
            inputs = Count(inputs), outputs = Count(outputs), splitLines = Count(splits),
            receiveInputs = inputs.Count(receives.Contains),
            pooled = Count(pool), other = blocks.Count - accounted.Count
        }));
    }
}
