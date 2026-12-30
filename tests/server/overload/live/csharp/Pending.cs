using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Http11;

static class Pending
{
    // A host can stop waiting for a handler that still owns the buffered
    // request. Returning to fixed admission must not return either grant.
    internal static async Task CheckAsync()
    {
        var pressure = new AdmissionPressure(600, 800, 950, 3, TimeSpan.FromMinutes(1));
        var budget = new RequestBodyBudget(1);
        var entered = new TaskCompletionSource<CancellationToken>(TaskCreationOptions.RunContinuationsAsynchronously);
        var finish = new TaskCompletionSource<HttpResponse>();
        var options = new ServerOptions { AdmissionPressure = pressure, BodyBudget = budget, MaxBodyBytes = 1 };
        var plan = new EndpointPlan(options, [
            Endpoint.Buffered("POST", "/", HeaderProjection.None, (_, token) =>
                entered.TrySetResult(token) ? new(finish.Task) : new(new HttpResponse(204)), maxConcurrentRequests: 1),
            Endpoint.FixedText("GET", "/", "ok")
        ]);

        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();

        async Task<int> Send(string request, CancellationToken stop = default)
        {
            using var peer = new TcpClient();
            await peer.ConnectAsync((IPEndPoint)listener.LocalEndpoint, limit.Token);
            using var server = await listener.AcceptTcpClientAsync(limit.Token);
            await peer.GetStream().WriteAsync(Encoding.ASCII.GetBytes(request), limit.Token);
            await plan.ServeConnectionAsync(server.GetStream(), stop).WaitAsync(limit.Token);
            using var reader = new StreamReader(peer.GetStream());
            var line = await reader.ReadLineAsync(limit.Token);
            if (line == null || !line.StartsWith("HTTP/1.1 ", StringComparison.Ordinal))
                throw new InvalidDataException($"Missing hosted response: {line}");
            return int.Parse(line.AsSpan(9, 3));
        }

        const string head = " / HTTP/1.1\r\nHost: a.test\r\nConnection: close\r\n";
        const string get = "GET" + head + "\r\n";
        const string post = "POST" + head + "Content-Length: 1\r\n\r\na";
        using var stop = new CancellationTokenSource();
        pressure.Publish(800, 0);
        var active = Send(post, stop.Token);
        var handler = await entered.Task.WaitAsync(limit.Token);
        pressure.Publish(0, 950);
        if (await Send(get) != 503 || active.IsCompleted || handler.IsCancellationRequested || budget.Available != 0)
            throw new InvalidDataException("Pressure must refuse new work and preserve the pending callback");

        stop.Cancel();
        try { await active; throw new InvalidDataException("Host cancellation ignored"); }
        catch (OperationCanceledException) when (handler.IsCancellationRequested && !limit.IsCancellationRequested) { }

        pressure.Unavailable();
        // GET can run now. The empty POST needs the same slot but no bytes.
        if (await Send(get) != 200 || await Send("POST" + head + "Content-Length: 0\r\n\r\n") != 503 ||
            budget.Available != 0)
            throw new InvalidDataException("Fallback lost the callback's slot or byte reservation");

        finish.SetResult(new HttpResponse(204));
        // The grant is returned by a continuation after the callback completes.
        int recovered;
        while ((recovered = await Send(post)) == 503) await Task.Delay(1, limit.Token);
        if (recovered != 204 || budget.Available != budget.Capacity)
            throw new InvalidDataException("Completing the pending callback did not restore both grants");
    }
}
