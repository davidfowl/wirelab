[Examples](../) / C# / Blocking dependencies

# Keep the health endpoint responsive

If a dependency has an asynchronous API, await it directly. For a
synchronous dependency, [this handler](Program.cs) gives two dedicated
threads the blocking calls. An extra request gets **503** immediately.
The handler awaits the result, leaving the shared pool available for
socket reads, health checks and other requests.

Run this self-checking example from the repository root with .NET 11.

```sh
dotnet run -c Release --project examples/blocking
```

The program starts an ordinary WireLab listener on a temporary loopback
port. WireLab's client runs this batch twice over separate HTTP/1.1 connections.

| Request | Expected behavior |
|---|---|
| Two concurrent `GET /work` requests | Both enter a simulated synchronous dependency and wait |
| Third `GET /work` | 503 with `busy` |
| `GET /health` | 200 with `ok` while both calls are pending |
| `POST /release` | 204 and both earlier requests return 200 with `done` |

After both responses complete, the program closes the gate again.
The second batch must enter both workers before the HTTP release.
One successful follow-up could miss a lost slot. The release route
and the 15-second watchdog belong to this demonstration. After ten
checked responses the listener drains. Concurrent responses may
print in a different order.

## Where the bound comes from

[BlockingWorkers](BlockingWorkers.cs) takes a credit **before** enqueueing.
Both queued and running operations count against the same limit. The
worker returns that credit when the call exits, including cancellation
and exceptions. The awaiting handler resumes asynchronously. A synchronous
call inside `Task.Run` would still occupy a shared pool worker.

Choose a capacity that the dependency and the host's thread budget can
support. A dependency must honor its cancellation token or supply a
finite timeout of its own. Drain the listener before disposing the
workers. Disposal joins the threads and can wait forever for a stuck
call. This sample bounds admitted jobs only. Connections and application
memory need separate budgets.

[Run the cancellation and exception checks](../../bench/csharp/cpu/readiness/worker)
or [compare the three wait strategies](../../bench/csharp/cpu/readiness/).
