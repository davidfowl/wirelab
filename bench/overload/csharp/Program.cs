using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using Http11;

if (args is not ["fixed" or "adaptive"]) return 2;
var pressure = args[0] == "adaptive"
    ? new AdmissionPressure(600, 800, 950, 3, TimeSpan.FromMilliseconds(600))
    : null;
var budget = new RequestBodyBudget(8 * 1024 * 1024);
var options = new ServerOptions
{
    AdmissionPressure = pressure, MaxConnections = 8, Backlog = 128, MaxRequests = 1000,
    BodyBudget = budget, MaxBodyBytes = 1024 * 1024, ShutdownTimeout = TimeSpan.FromSeconds(2)
};
var app = new EndpointPlan(options, [
    Endpoint.FixedText("GET", "/", "ok"),
    Endpoint.Buffered("POST", "/", HeaderProjection.None,
        static (request, _) => new(new HttpResponse(200, request.Body)))
]);

using var stop = new CancellationTokenSource();
using var listener = new TcpListener(IPAddress.Loopback, 18761);
listener.Start(options.Backlog);
var serving = app.ListenAsync(listener.Server, stop.Token);
Console.WriteLine("ready");
while (Console.ReadLine() is string line)
{
    // Keep parsing and acknowledgments in the fixed arm too.
    switch (line.Split(' '))
    {
        case ["pair", var cpu, var memory]:
            uint cpuPressure = uint.Parse(cpu);
            uint memoryPressure = uint.Parse(memory);
            pressure?.Publish(cpuPressure, memoryPressure);
            break;
        case ["missing"]:
            pressure?.Unavailable();
            break;
        default:
            throw new InvalidDataException(line);
    }
    Console.WriteLine(line);
}
stop.Cancel();
try { await serving; }
catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
return budget.Available == budget.Capacity ? 0 : 1;
