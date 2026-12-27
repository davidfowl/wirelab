using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Diagnostics.NETCore.Client;
using Microsoft.Diagnostics.Runtime;
using Microsoft.Diagnostics.Runtime.DataReaders.Implementation;

// The parent reads smaps before launching this helper. A second .NET process
// would otherwise change the server's share of the runtime's resident pages.
// Input ranges stay private. Return only row numbers and lengths.
if (!OperatingSystem.IsLinux() || RuntimeInformation.ProcessArchitecture != Architecture.X64)
    throw new PlatformNotSupportedException();
var maps = JsonSerializer.Deserialize<ulong[][]>(Console.ReadLine()!)!;
new DiagnosticsClient(int.Parse(args[0])).WriteDump(DumpType.WithHeap, args[1]);
using var target = DataTarget.LoadDump(args[1]);
var clr = target.ClrVersions.Single();
string dir = RuntimeEnvironment.GetRuntimeDirectory();
// As in heap/Reader, Linux can report 0.0. Require the exact runtime ELF ID.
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
if (!heap.CanWalkHeap) throw new InvalidOperationException("cannot walk managed heap");

var stacks = new List<ulong>();
byte[] context = new byte[AMD64Context.Size];
var data = target.DataReader;
foreach (uint tid in ((IThreadReader)data).EnumerateOSThreadIds())
{
    if (!data.GetThreadContext(tid, 0x10001f, context)) throw new InvalidDataException("missing context");
    stacks.Add(MemoryMarshal.Read<AMD64Context>(context).Rsp);
}

var gc = heap.Segments.Where(s => s.Kind != GCSegmentKind.Frozen).Select(s => s.CommittedMemory).ToArray();
var code = runtime.EnumerateClrNativeHeaps()
    .Where(h => h.Kind is NativeHeapKind.LoaderCodeHeap or NativeHeapKind.HostCodeHeap)
    .Select(h => h.MemoryRange).ToArray();
static long Overlap(ulong[] map, MemoryRange[] regions)
{
    // Union clipped intervals. The runtime can return overlapping ranges.
    ulong end = map[0];
    long total = 0;
    foreach (var region in regions.OrderBy(r => r.Start))
    {
        ulong lo = Math.Max(end, region.Start), hi = Math.Min(map[1], region.End);
        if (hi <= lo) continue;
        total += checked((long)(hi - lo));
        end = hi;
    }
    return total;
}
var overlaps = maps.Select((map, i) => new
{
    i, gc = Overlap(map, gc), code = Overlap(map, code),
    threads = stacks.Count(sp => sp >= map[0] && sp < map[1])
}).Where(m => m.threads + m.gc + m.code > 0).ToArray();
Console.WriteLine(JsonSerializer.Serialize(new
{
    threads = stacks.Count, overlaps, serverGC = heap.IsServer, heaps = heap.SubHeaps.Length,
    buffers = Buffers.Count(heap)
}));
