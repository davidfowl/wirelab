#nullable enable
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading.Tasks.Sources;
using Http11;

// Only the private Store host sees this. Never export an object, address,
// connection identifier, operation version or payload from the process.
internal sealed class Observation
{
    const BindingFlags Fields = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;
    static readonly object Watch = typeof(HttpServer).Assembly.GetType("SocketWatch", true)!
        .GetProperty("Shared", BindingFlags.Static | BindingFlags.NonPublic)!.GetValue(null)
        ?? throw new PlatformNotSupportedException("Requires the Linux socket watch");

    static T Get<T>(object instance, string field, bool parent = false)
    {
        var type = instance.GetType();
        return (T)(parent ? type.BaseType! : type).GetField(field, Fields)!.GetValue(instance)!;
    }

    // The watch lock protects table membership only. Read each side twice
    // at the quiet barrier and reject visible changes during the inspection.
    static short Version(object reader) =>
        Get<ManualResetValueTaskSourceCore<int>>(reader, "Result", true).Version;

    sealed record Pending(short Version, WeakReference<byte[]>? Array);
    readonly Dictionary<object, Pending> baseline = new(ReferenceEqualityComparer.Instance);

    public string Sample(string command)
    {
        bool start = command switch
        {
            "start" => true,
            "check" => false,
            _ => throw new InvalidDataException()
        };
        bool reuse = start && baseline.Count != 0;
        int positive = 0, same = 0, retained = 0, advanced = 0;
        HashSet<object> readers = new(ReferenceEqualityComparer.Instance);
        HashSet<byte[]> arrays = new(ReferenceEqualityComparer.Instance);
        lock (Get<Lock>(Watch, "gate"))
        {
            foreach (var entry in Get<Array>(Watch, "table"))
            {
                object? stream = Get<object?>(entry!, "Item1");
                if (stream is null) continue;
                var socket = Get<Socket>(stream, "Socket");
                var reader = Get<object>(stream, "Reader");
                var version = Version(reader);
                var window = Get<Memory<byte>>(reader, "destination");
                if (!readers.Add(reader) || Get<int>(reader, "state", true) != 2 ||
                    socket.Available != 0 || Get<bool>(stream, "PeerEnded") ||
                    Get<int>(Get<object>(stream, "Writer"), "state", true) is not (0 or 1) ||
                    window.Length is not (0 or 8192) || Version(reader) != version ||
                    !window.Equals(Get<Memory<byte>>(reader, "destination")) ||
                    Get<int>(reader, "state", true) != 2)
                    throw new InvalidDataException("Expected a quiet pending receive");

                byte[]? buffer = null;
                if (!window.IsEmpty)
                {
                    if (!MemoryMarshal.TryGetArray<byte>(window, out var region) || region.Offset != 0 ||
                        region.Array is null || region.Array.Length != window.Length || !arrays.Add(region.Array))
                        throw new InvalidDataException("Expected distinct input arrays");
                    buffer = region.Array;
                    positive++;
                }
                else if (!window.Equals(default(Memory<byte>)))
                    throw new InvalidDataException("Empty receive held a backing object");

                if (reuse || !start)
                {
                    var first = baseline[reader];
                    if (first.Version != version) advanced++;
                    else
                    {
                        if (first.Array is null ? buffer is not null :
                            !first.Array.TryGetTarget(out var old) || !ReferenceEquals(old, buffer))
                            throw new InvalidDataException("Destination changed without a new operation");
                        same++;
                        if (buffer is not null) retained++;
                    }
                }
                if (start) baseline[reader] = new(version, buffer is null ? null : new(buffer));
            }
        }
        if (readers.Count != baseline.Count || reuse && advanced != readers.Count)
            throw new InvalidDataException("The original readers must advance on reuse");
        return JsonSerializer.Serialize(new { readers = readers.Count, positive, same, retained, advanced });
    }
}
