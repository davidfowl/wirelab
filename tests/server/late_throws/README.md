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
The connection now carries a host token and an optional outcome.

There is a measured allocation cost. Using the [generated chunk
driver](../../../bench/dotnet/chunk_reserve) with 16 requests per
connection, both parent runs allocated 695.5 B/request and both changed
runs allocated 696.5 B/request on the calling thread at all six sizes.
That is **16 B more per connection** in this workload. To reproduce,
build the driver once with its Program.cs.in as Program.cs, build
src/csharp/Http11 in Release at a51d85a and 07fa9f3, then substitute only
Http11.dll in the driver's output. Run
`DOTNET_PROCESSOR_COUNT=2 DOTNET_TieredCompilation=0 taskset -c 2 dotnet Http11.Benchmarks.dll sample`
in parent, changed, changed, parent order. Divide bytes by count for
each row. This checks successful synchronous connections, without
quantifying exception costs or speed.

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
expiry. Each tick is 100 ns. Those 120 cases check the exact committed
head, no successor, token state and one outcome. The faulted ValueTask
covers the await path without racing a still-running task against a stop. Another 18 cases
require a suspended callback and zero published outcomes before resuming
it. They keep the token live to isolate elapsed time. Lean checks all
138 observations. [Drain](drain/Program.cs) adds six schedules with genuinely pending I/O.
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
| Rely on delivered cancellation alone | 36 | 3 |
| Require elapsed time strictly above the budget | 18 | 3 |
| Check elapsed time only after cleanup | 0 | 3 |
| Restart the elapsed clock after switching flush | 24 | 0 |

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

## Results by server

The public [late-failure schedules](../../library/outcomes.py) exercise
the same local reporting rule on servers with different callback APIs.
The .NET-specific token race cannot be reproduced literally on the other
two servers. Their application callbacks signal failure by return value.
Use [native.py](native.py) to check the observable distinction on loopback.
Each pair uses a disposable build, the original published requests and
the adapter's own counters. A sentinel checks that the server can handle
a subsequent connection.

```sh
source env.sh
python -m tests.server.late_throws.native blood
python -m tests.server.late_throws.native rattle
```

* **.NET 11** at c209b40 passed 138 observations and six cleanup cases.
  Swapping in the a51d85a library missed 36 deadlines with the expanded
  probe. Both single-CPU runs of the original 68 metrics schedules and
  the two-CPU control passed with the fix.
* **Blood** at 9c97f98 passed both failure schedules and all 54
  outcome schedules. Removing the elapsed check in
  [failure](../../../src/blood/outcomes.blood) changed both timeout
  counts to ApplicationFailed. No Blood implementation change was needed.
* **Native Rattle** checks elapsed time in
  [the producer](../../../src/rattle/src/lib.rs) and
  [the switch](../../../src/rattle/src/server_handoff.rs). Source review
  alone leaves this result open. The native build and the two removed
  checks still need execution with the pinned compiler. The driver
  requires both executables to match their Bazel verdicts.

The cross-language release gate remains open. The test only covers
ordinary callback failures on these two native paths.
