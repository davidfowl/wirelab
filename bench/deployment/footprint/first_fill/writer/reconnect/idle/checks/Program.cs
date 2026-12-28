using System.Text;
using System.Text.RegularExpressions;
using Http11;
using Simulation;
using static Http11.ExchangeOutcome;

const string A = "GET /a HTTP/1.1\r\nHost: a\r\n\r\n";
const string B = "GET /b HTTP/1.1\r\nHost: a\r\n\r\n";
const string Partial = "GET /b HTTP/1.";
const string Bad = "HTTP/1.1 400 \r\nDate: *\r\nConnection: close\r\nContent-Length: 0\r\n\r\n";
int passed = 0;
var failures = new List<string>();
foreach (bool split in new[] { false, true })
{
    await Check("idle", "", "");
    await Check("reuse", A, "a");
    await Check("pipeline", A + B, "ab");
    await Check("leading blank", "\r\n" + A, "a");
    await Check("partial", Partial, "", Rejected);
    await Check("partial reuse", A + Partial, "a", Rejected);
    // The blank-line retry is a Fill outside RequestLine. EOF here counts
    // as a transport failure with no reply, unlike a truncated request line.
    await Check("blank", "\r\n", "", TransportFailed);
    await Check("blank reuse", A + "\r\n", "a", TransportFailed);

    async Task Check(string name, string input, string replies, ExchangeOutcome? last = null)
    {
        using var peer = new ScriptedStream { WriteAbandoned = () => throw new InvalidDataException(name) };
        var metrics = new ServerMetrics();
        var bytes = Encoding.ASCII.GetBytes(input);
        if (!split) { peer.Feed(bytes); peer.End(); }
        var serving = HttpServer.ServeConnectionAsync(peer, new ServerOptions { Metrics = metrics },
            (request, _) => ValueTask.FromResult(new HttpResponse(200, Encoding.ASCII.GetBytes(request.Target))));
        if (split)
        {
            // Force a pending read at every boundary, including before FIN.
            for (int i = 0; i <= bytes.Length; ++i)
            {
                if (!SpinWait.SpinUntil(() => peer.Waiting || serving.IsCompleted, 3000) || !peer.Waiting)
                    throw new InvalidDataException($"{name} did not wait at byte {i}");
                if (i < bytes.Length) peer.Feed(bytes.AsSpan(i, 1));
            }
            peer.End();
        }
        await serving.WaitAsync(TimeSpan.FromSeconds(3));
        string expected = string.Concat(replies.Select(id =>
            $"HTTP/1.1 200 OK\r\nDate: *\r\nContent-Length: 2\r\n\r\n/{id}")) + (last == Rejected ? Bad : "");
        var actual = Regex.Replace(Encoding.Latin1.GetString(peer.Written), @"Date: [^\r\n]{25} GMT\r\n", "Date: *\r\n");
        if (actual != expected) throw new InvalidDataException($"{name}, split={split}: {actual}");
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        {
            int count = outcome == Completed ? replies.Length : outcome == last ? 1 : 0;
            if (metrics[outcome] != count)
                failures.Add($"{name}, split={split}: {outcome} expected {count}, got {metrics[outcome]}");
        }
        passed++;
    }
}
if (failures.Count != 0)
{
    foreach (var error in failures) Console.Error.WriteLine(error);
    return 42;
}
Console.WriteLine($"{passed} EOF schedules passed");
return 0;
