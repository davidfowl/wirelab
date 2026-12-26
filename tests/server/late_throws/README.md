# Which failure ended the callback?

[#193](https://github.com/davidfowl/wirelab/issues/193) is a .NET
[metrics contract](../../../src/csharp/Http11/README.md) question. RFC 9112
§§7.1, 8 and 9.3 matter for the wire. An incomplete chunked response
cannot authorize a successor. Once a tunnel or upgrade starts, sending
another HTTP status would write into the switched protocol. The choice
of metric is local.

## Follow the clock

The 100 ms budget starts before writing the head. In the probe a head
takes 20 ms, and a switching flush takes another 20 ms. A CONNECT
callback that then spends 60 ms before throwing has reached the deadline.
The timer can still be waiting for a thread. Comparing only the live
token would report application failure. Conversely, a callback that
throws one tick earlier can leave a pending write whose cleanup runs
past the deadline. Sampling only after cleanup would report a timeout.

[The producer](../../../src/csharp/HttpResponseBody.cs) and
[the handoff](../../../src/csharp/ServerHandoff.cs) report ordinary
callback exceptions to [CallbackFailure](../../../src/csharp/ServerMetrics.cs).
Host cancellation observed at that point takes precedence. Otherwise a
delivered timer or elapsed budget selects the current phase timeout.
An earlier throw selects ApplicationFailed. The connection remembers
the decision and publishes one count after cleanup. The callback failure
is terminal, so no reset of that decision for a later request is needed.
The connection now carries a host token and an optional outcome. No
allocation or speed benefit is claimed.

This rule covers a callback's own IOException and InvalidOperationException.
A broken transport's IOException, cancellation exceptions and duplex
upload failures retain their separate paths. A stop racing the individual
clock and token reads is outside the atomic observation in the model.
Cancellation is cooperative. Neither the code nor the model guarantees
progress if a transport holds a lease forever.

## Reproduce on WireLab

Run from the root with the pinned .NET 11 SDK, Lean and TLC jar.

```sh
source env.sh
d=tests/server/late_throws
dotnet build "$d" -c Release
dotnet build "$d/drain" -c Release
out=$(mktemp -d)
dotnet "$d/bin/Release/net11.0/Probe.dll" > "$out/observed.csv"
python "$d/proof.py" "$out/observed.csv"
dotnet "$d/drain/bin/Release/net11.0/Drain.dll"
python "$d/controls.py"
python "$d/model.py"
```

[Probe](Program.cs) crosses producer, CONNECT and Upgrade with two
exception classes, synchronous throws and already-faulted ValueTasks,
both host-stop settings, and five timer schedules. Withhold delivery one
tick before, at and one tick after expiry. Also deliver at and after
expiry. Each tick is 100 ns. All 120 cases check the exact committed
head, no successor, token state and one outcome. The faulted ValueTask
covers the await path without racing a still-running task against a stop.
[Drain](drain/Program.cs) adds six schedules with genuinely pending I/O.
After the throw, advance two ticks and cancel the host. Inspect the lease
and counters before and after releasing the transport.

Reviewer replay151 independently rebuilt [57c838e](https://github.com/davidfowl/wirelab/commit/57c838ebbc99eed0f2bb26e3ffb11168fc04d0ba)
and reproduced all 126 results. The same probe with the parent a51d85a
library missed 24 held-timer outcomes. The reviewer then moved the
deadline origin past the flush. That change passed the original zero-time
heads. Spending 40 ms before the handler exposed 16 wrong handoff outcomes.
The current probe spends that time across the write and flush.

[Disposable builds](controls.py) must fail on these exact schedules.

| Change | Wrong Probe outcomes | Wrong Drain outcomes |
| --- | ---: | ---: |
| Rely on delivered cancellation alone | 24 | 3 |
| Require elapsed time strictly above the budget | 12 | 3 |
| Check elapsed time only after cleanup | 0 | 3 |
| Restart the elapsed clock after switching flush | 16 | 0 |

[Lean](Deadline.lean) proves the decision for arbitrary ordered samples
with a positive budget and no early timer. It also proves that folding
later causes preserves the first recorded one and that a live token
alone is insufficient. [Replay](proof.py) checks each observed row
against that specification. It trusts the driver, clock, exception
filters and runtime. The proof does not decode the compiled callback.

[TLC](Timer.tla) explores one producer or handoff with three clock
positions, optional timer delivery, an optional host stop, one catch,
cleanup and a second settlement attempt. Weak fairness applies to the
worker only. The timer may stay silent. [The runner](model.py) visited
158 distinct states, 318 generated, with no deadlock, invariant failure
or unfinished fair execution. The token-only trace advances before the
catch and misses expiry. The delayed-sample trace catches first, then
advances during cleanup and loses the application failure. Both traces
are checked on both paths and exercised by the two drivers above.
