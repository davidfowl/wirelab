[Examples](../) / C# / Blocking dependencies

# Keep the health endpoint responsive

If a dependency has an asynchronous API, await it directly. For a
synchronous dependency, [this handler](BlockingApplication.cs) gives two dedicated
threads the blocking calls. An extra request gets **503** immediately.
The handler awaits the result, leaving the shared pool available for
socket reads, health checks and other requests.

Run this self-checking example from the repository root with .NET 11.

```sh
dotnet run -c Release --project examples/blocking
dotnet run -c Release --project examples/blocking -- --on-demand
dotnet run -c Release --project examples/blocking -- --workers 32 --on-demand
```

[The program](Program.cs) starts a WireLab listener on a temporary
loopback port. WireLab's client runs this batch twice over separate
HTTP/1.1 connections. The table shows the default of two workers.

| Request | Expected behavior |
|---|---|
| Two concurrent `GET /work` requests | Both enter a simulated synchronous dependency and wait |
| Third `GET /work` | 503 with `busy` |
| `GET /health` | 200 with `ok` while both calls are pending |
| `POST /release` | 204 and both earlier requests return 200 with `done` |

Use `--workers` to choose a limit from 1 to 32. Each batch fills the
chosen number of slots before trying one extra job. The program closes
the gate between batches and requires every slot again. One successful
follow-up could miss a lost slot. After both batches the listener drains.
The release route and 15-second watchdog belong to the demonstration.

The [32-worker load test](../../bench/csharp/cpu/readiness/standby/saturation/)
uses this same application and checks reuse across 503 and 200 replies.

## When should the threads start?

The default starts both threads when the application creates the pool.
Use this if the dependency sees traffic immediately. The second command
defers creation until a job reserves a slot. For example, a host with a
large budget but little blocking work can use the following pattern.

```csharp
using var workers = new BlockingWorkers(capacity, startOnDemand: true);
```

At two simultaneous jobs the host needs two threads, even if several
other endpoints are busy. The first submission at each new peak pays
for thread startup. Workers stay alive until disposal, so the high
water mark matters. See [the measured tradeoff](../../bench/csharp/cpu/readiness/standby/).

The worker starts with a clean execution context and restores it after
each call. Pass needed state explicitly. Jobs run synchronously and
should use the supplied token. Avoid passing an async lambda as an
`Action` because the worker would return the credit at its first await.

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
