using System.Diagnostics.Tracing;
using System.Globalization;
using System.Text.Json;
using Microsoft.Diagnostics.NETCore.Client;
using Microsoft.Diagnostics.Tracing;

if (args.Length != 1 || !int.TryParse(args[0], out int pid) || pid <= 0)
    return 2;

const string Meter = "System.Runtime";
const string Instrument = "dotnet.gc.heap.total_allocated";
string id = Guid.NewGuid().ToString();
var provider = new EventPipeProvider("System.Diagnostics.Metrics", EventLevel.Informational, 0x2,
    new Dictionary<string, string>
    {
        ["SessionId"] = id,
        ["Metrics"] = $"{Meter}\\{Instrument}",
        ["RefreshInterval"] = "0.25"
    });

try
{
    var client = new DiagnosticsClient(pid);
    using var session = client.StartEventPipeSession(provider, requestRundown: false, circularBufferMB: 1);
    using var source = new EventPipeEventSource(session.EventStream);
    var first = new TaskCompletionSource<long>(TaskCreationOptions.RunContinuationsAsynchronously);
    source.Dynamic.All += e =>
    {
        if (e.ProviderName != provider.Name || e.EventName != "CounterRateValuePublished" ||
            e.ProcessID != pid || e.PayloadByName("sessionId") as string != id ||
            e.PayloadByName("meterName") as string != Meter ||
            e.PayloadByName("instrumentName") as string != Instrument ||
            e.PayloadByName("unit") as string != "By" || e.PayloadByName("tags") as string != "")
            return;

        // The first rate is empty. The value is approximate managed bytes
        // allocated since process startup, including meter overhead.
        if (long.TryParse(e.PayloadByName("value") as string, NumberStyles.None,
                          CultureInfo.InvariantCulture, out long bytes))
            first.TrySetResult(bytes);
    };

    var processing = Task.Run(source.Process);
    var winner = await Task.WhenAny(first.Task, processing, Task.Delay(TimeSpan.FromSeconds(5)));
    session.Stop();
    if (!await processing || source.EventsLost != 0 || winner != first.Task)
        return 1;
    Console.WriteLine(JsonSerializer.Serialize(new { pid, allocated = await first.Task }));
    return 0;
}
catch (Exception)
{
    // Never include trace payloads or paths in a benchmark record.
    return 1;
}
