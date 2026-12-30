using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using Http11;

if (args is not ["fixed" or "adaptive" or "paced", "cheap" or "costly"]) return 2;
var limits = new Pressure.Limits(600, 800, 950, 3);
var lifetime = TimeSpan.FromMilliseconds(600);
var pressure = args[0] == "fixed" ? null
    : new AdmissionPressure(limits.Low, limits.Drain, limits.Refuse, limits.RecoverySamples, lifetime);
var pacing = args[0] == "paced" ? new CpuPacing(limits, lifetime) : null;
var work = new Work(pacing, args[1] == "costly");
var budget = new RequestBodyBudget(8 * 1024 * 1024);
var options = new ServerOptions
{
    AdmissionPressure = pressure, MaxConnections = 8, Backlog = 128, MaxRequests = 1000,
    BodyBudget = budget, MaxBodyBytes = 1024 * 1024, ShutdownTimeout = TimeSpan.FromSeconds(2)
};
var app = new EndpointPlan(options, [
    Endpoint.Buffered("GET", "/", HeaderProjection.None, work.GetAsync),
    Endpoint.Buffered("POST", "/", HeaderProjection.None,
        static (request, _) => new(new HttpResponse(200, request.Body)))
]);

using var stop = new CancellationTokenSource();
using var listener = new TcpListener(IPAddress.Loopback, 18761);
listener.Start(options.Backlog);
var serving = app.ListenAsync(listener.Server, stop.Token);
Console.WriteLine("ready");
void Missing()
{
    pressure?.Unavailable();
    pacing?.Unavailable();
}

while (Console.ReadLine() is string line)
{
    switch (line.Split(' '))
    {
        case ["pair", var cpu, var memory]:
            uint cpuPressure = uint.Parse(cpu);
            uint memoryPressure = uint.Parse(memory);
            if (cpuPressure > 1000 || memoryPressure > 1000)
            {
                Missing();
                break;
            }
            // #444. In paced mode memory still gates admission. Only the
            // CPU cost of a GET is deferred, after it already owns its slot.
            pressure?.Publish(pacing is null ? cpuPressure : 0, memoryPressure);
            pacing?.Publish(cpuPressure);
            break;
        case ["missing"]:
            Missing();
            break;
        case ["stats"]:
            Console.WriteLine(work.Stats());
            continue;
        default:
            throw new InvalidDataException(line);
    }
    Console.WriteLine(line);
}
stop.Cancel();
try { await serving; }
catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
return budget.Available == budget.Capacity ? 0 : 1;
