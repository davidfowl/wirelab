# Who owns a queued GET when a slot fails to start?

[Issue #231](https://github.com/davidfowl/wirelab/issues/231) tested
the C# part of [the startup rule](../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
A TCP handshake can complete before all workers exist. A host that lends
its socket needs to know whether the failed generation can still accept
connections when a replacement starts.

**The replacement gets the queued request.** In
[#233](https://github.com/davidfowl/wirelab/issues/233) the
[C# listener](../../../../src/csharp/Server.cs) uses one shared task
to release the workers after every slot registers and the launcher
owns the aggregate wait. The default .NET scheduler queues the continuations
so an immediately available request cannot take over the launcher's call
stack. A worker on another thread can run before the launcher returns.
The await preserves the host's scheduling context. A custom context must
eventually run posted work. A context that executes Post inline can also
run application code during publication.

The records keep their original names. `async` now runs the library
gate directly. `inline` changes its continuation option. `stock`
restores the [previous loop](https://github.com/davidfowl/wirelab/blob/cc5cbd1/src/csharp/Server.cs#L137-L139)
as a failing control. Only the test builds gain observation hooks.

## Two failure points

[Start](Start.cs.in) starts a real loopback listener with three slots
and no arrivals. A separate token replaces the accept token solely to
release outstanding test accepts after the observation. The test does
not wait for a timeout to infer that tasks are pending. It checks the
listener task, slot tasks and count of calls into AcceptAsync.

| Injected exception | Previous launch loop | Both gated variants |
|---|---|---|
| Before slot invocation at zero-based index i | Original error returned with i earlier accepts pending | i earlier tasks settled, original error returned |
| Inside the async method just before idle registration | Faulted task returned, remaining slots launched, aggregate pending with two accepts | Failed task observed immediately, earlier tasks settled, original error returned |

Each row ran at indices 0, 1 and 2, with ordinary and graceful entry
points. Across three builds this gives 36 checks. The test always
releases any remaining workers and observes the original error.
The stock outcomes are expected controls and fail the proposed
all-or-nothing ownership rule.

[Live](Live.cs.in) tests both gates with the original stop tokens. It
queues a complete GET before startup on a borrowed socket. In each of
24 failures the caller observed the injected exception object, all
created tasks had completed and no accept or handler ran. With the
first token still live, a replacement on the same socket served the
queued request exactly once, sent a complete reply and stopped. A
settled task at observation time alone cannot establish that the caller
awaited it. The [instrumentation](Hooks.cs.in) injects exceptions at
specific statements. It does not force actual OS or CLR resource failure.

For each gate, Live also injects failure while constructing the aggregate
wait in both modes. Then it runs 30 stop schedules. Stop can arrive before
invocation, during idle registration or before aggregate construction,
alone or immediately followed by failure. Two more stop points in that
total are immediately before publication. A stop alone must produce
cancellation in ordinary mode and a drained result in these graceful
runs. With a simultaneous setup failure the caller must receive the
original exception. All 44 trials per gate require zero accept attempts
and exactly one successful replacement.

## Did the listener actually wait?

At `c28503a`, reviewer `recheck231` independently reproduced the 24 Live
cases. Then they removed the wait **only when one earlier slot existed**.
All 12 inline cases still passed in three runs. The earlier worker could
exit inside the call that released the gate.

The Join probe pauses an earlier slot just before it returns from a
failed launch. Once that slot signals the pause, the caller samples
the listener task and the borrowed queue before releasing the slot.
This forces the ordering that the first test left to the scheduler.

```mermaid
sequenceDiagram
    participant H as Host
    participant L as Listener
    participant W as First worker
    H->>L: Start with a queued GET
    L->>W: Wait for the launch decision
    L->>W: Second launch failed, exit
    W-->>H: Paused before exit
    Note over H,L: Is the listener task still pending?
    H->>W: Release
    W-->>L: Exit
    L-->>H: Original exception
```

Each build runs both entry points and both failure types. For a failure
at index 1 the probe holds slot 0. At index 2 it holds 0 and 1 in
separate runs. A broken build must return early at the expected pause
and expose the same exception object. The probe then waits for cleanup
itself before starting a replacement. A timeout never counts as detection.

| Launch code | Listener returned while worker paused | Queued GET served by replacement |
|---|---:|---:|
| Inline gate | 0/12 | 12/12 |
| Async gate | 0/12 | 12/12 |
| Inline without joins | 12/12 | 12/12 |
| Async without joins | 12/12 | 12/12 |
| Inline skipping just the one-worker wait | 4/12 | 12/12 |

The four early returns in the last row are exactly the four failures
at index 1. Every replacement sent a valid response, even in those
four cases. Checking the client's reply alone misses the difference.

Join now also holds each of the three workers in turn when aggregate
construction fails. The two entry points add six schedules per build.
The two controls without joins must return early in all six. The
one-worker omission must wait in all six since three workers started.

## Implementation and model

The [listener](../../../../src/csharp/Server.cs) uses one shared TaskCompletionSource per
listener launch. Each slot registers its idle state and awaits the
decision once, outside the connection loop. Successful setup cannot
complete that task. The caller observes any already completed fault
before launching the next slot. It constructs the aggregate wait
before publishing true. On failure it publishes false, awaits the
earlier slots and rethrows. Inline permits synchronous continuations.
Async requests RunContinuationsAsynchronously. The library has no new
per-request check for startup. The [comparison builder](variant.py)
changes only temporary copies. Keep the gate as the first suspension
point. Otherwise an incomplete task might still be setting up.

[Lean](Gate.lean) checks arbitrary successful prefixes followed by each
failure and an arbitrary remaining plan. No accept appears in that
failure trace. The earlier slots are joined in order before the original
error escapes. For aggregate failure the proof splits the trace at
any chosen worker's join and rules out a rethrow in the earlier prefix.
The ungated traces distinguish the two exception paths.

[TLC](Startup.tla) explores competing slot exits, joins and inheritance
of one queued GET. Pool sizes 1, 2 and 3 produced 12, 25 and 50 distinct
states respectively (15, 30 and 65 generated). No invariant violation,
deadlock or progress failure occurred. Weak fairness on Next excludes
permanent stuttering in the finite startup protocol. After service the
model permits stuttering. The premature accept control violates Committed
after Launch then Accept. Skipping joins violates Drained after Launch,
Fail, Publish and Rethrow. [The runner](model.py) checks both traces.

With three slots, TLC can also restrict the missing-join control to
executions where every worker has already exited at rethrow. The
weaker `Settled` invariant passes all 66 distinct states. `Drained`
rejects the trace Launch → Fail → Publish → ExitSlot → Rethrow because
the join is missing. Allow rethrow before exit and both invariants fail.
The paused worker test observes that last ordering. It cannot identify
the exact wait instruction or prove every scheduling choice.

The extended model allows stop at any point before publication and
failure during aggregate construction. With the same weak fairness
assumption, TLC checked 39, 83 and 187 distinct states at one, two and
three slots respectively. Its three one-slot controls catch accepting
after stop, publishing success after aggregate failure and returning a
stop result in place of the setup error. The [runner](model.py) requires
the expected counterexample actions, so a tool failure cannot count.

These models assume functioning task and gate primitives, eventual
resumption, no error while releasing the gate, and earlier slots that
return normally on false. They do not verify the compiler, scheduling
under resource exhaustion, actual socket teardown, an application that
blocks synchronously or cancellation after publication. Blood task creation
and native Rattle worker startup require separate evidence.

## Build boundary

Each probe is a separate console project that references the temporary
[Http11 project](../../../../src/csharp/Http11/Http11.csproj). The runner
copies only its explicitly listed C# sources. The CLI and fixture routes
are absent. Only fault builds reference a separate Hooks assembly.
The [cost probe](Cost.cs.in) runs without these hooks. The repository's
[binary and routing check](../../../library/separation.py) separately
compares the standalone fixture and ordinary consumer.

## Startup cost

Each capture runs stock, inline and async, then reverses that order.
Each process tests 3 and 128 slots with zero, one and a full queue of
GETs, with 5 warmups and 25 measured cycles per group. The table gives
the range across the two process medians in each capture, in microseconds
at 128 slots. The last two columns give the range of process averages
per full cycle across both captures.

| Launch | One GET | One GET repeat | Full | Full repeat | CPU ms | Managed MB |
|---|---:|---:|---:|---:|---:|---:|
| Stock | 84–100 | 89–91 | 241–838 | 174–182 | 36.8–99.0 | 3.07–3.08 |
| Inline | 190–216 | 233–247 | 273–346 | 376–441 | 30.0–38.9 | 3.07–3.08 |
| Async | 180–207 | 271–286 | 1129–1217 | 292–449 | 34.0–95.1 | 3.07–3.09 |

Latency runs from calling ListenGracefullyAsync until the first queued
client reads its full reply. That read is armed before startup. Another
client may finish first. The probe checks the reply after timestamping.
The last handler in the full group witnesses all slots having accepted
because clients stay connected until every reply arrives. A handler can
run before the listener call returns, so return time cannot measure
readiness. Join time includes client half-close and graceful stop.

The [first](results.jsonl) and [repeat](repeat.jsonl) captures on
`5a8eb65` both showed a single-client delay with either gate. The
[recheck](recheck.jsonl) with library sources at `38687bf`, .NET SDK
11.0.101 and `DOTNET_PROCESSOR_COUNT=2` changed that picture. It used
the same warmups, cycles and ordering. Times below are in microseconds
for 128 slots. CPU and allocation figures cover a full 128-client cycle.

| Launch | One GET | Full | CPU ms | Managed MB |
|---|---:|---:|---:|---:|
| Stock | 433–458 | 477–742 | 127.0–188.0 | 3.08–3.09 |
| Inline | 239–473 | 994–1168 | 50.5–105.2 | 3.08–3.08 |
| Async | 616–650 | 1133–1702 | 88.6–101.5 | 3.06–3.09 |

The two inline medians for one GET landed on opposite sides of stock.
For a full queue, both gates reached the last handler sooner in both
passes, yet the first queued client read its reply later. These measure
different events. The host was shared. CPU and allocations include loopback clients,
setup and teardown. In empty runs a stop can precede gated accepts,
so lower allocations there can reflect less work. These results do
not establish steady-state throughput or a preferred implementation.
The first capture staged the source directory and built only the
library project and probe. The repeat staged only library inputs and
the probe. Both use the same library source list.

## Is the first client waiting for the server or for a thread?

[The first measurement on the shipping gate](shipping.jsonl) used the
same Cost command as before with the listener at `802c477`. During
concurrent builds, the two 128-client runs gave these process medians.
Durations are in ms. CPU and allocation cover the entire cycle, including
the clients, as above.

| Launch | Front reply | Last handler | CPU ms | Managed MB |
|---|---:|---:|---:|---:|
| Previous loop | 0.24–0.26 | 19.98–25.21 | 94.0–102.0 | 3.05–3.06 |
| Inline | 3.08–3.82 | 9.93–11.19 | 69.6–105.0 | 3.06–3.07 |
| Async | 2.87–3.74 | 12.04–16.32 | 67.3–93.7 | 3.06–3.07 |

The front client completed later even when the last handler ran sooner.
The [observer comparison](readers.jsonl) tags only that client's Host
with a different four-byte name. It records entry to its own handler.
One arm uses the usual asynchronous read. The other arms a blocking
read on a dedicated client thread before timing the launch. Both
timestamp the complete reply before checking the bytes. The server
still uses asynchronous I/O in both arms.

With 128 queued clients, the async gate's two shared-reader medians
were 0.35 and 1.33 ms. The dedicated reader recorded 0.87 and 1.95 ms.
The old loop ranged from 0.26 to 0.27 ms shared and 0.30 to 2.57 ms
dedicated. Moving the read off the pool did not consistently recover
the delay. The interval after handler entry includes response production,
transport and reader scheduling. Its median is computed from paired
observations in each cycle. These timings cannot isolate a kernel send
time or establish a steady-state throughput change.

### Repeat without other project jobs

At [6c3dbdd](https://github.com/davidfowl/wirelab/commit/6c3dbdd) we
paused our other builds and checks. The host still had shared resources.
One earlier Cost capture crossed a merge during compilation and was
discarded. Both repeats below use a single revision and the same .NET
settings. Values are ranges over two process medians in **ms** with
128 slots and 128 clients waiting. CPU is the mean process time per
cycle in each process. Managed MB use decimal units.

| [Cost](merged.jsonl) | Front reply | Last handler | CPU ms | Managed MB |
|---|---:|---:|---:|---:|
| Previous loop | 0.31–0.59 | 7.90–10.35 | 60.2–90.1 | 3.08–3.09 |
| Inline | 1.66–1.67 | 5.42–7.31 | 50.2–80.9 | 3.06–3.07 |
| Async | 0.90–1.51 | 6.09–7.33 | 73.9–74.5 | 3.08–3.09 |

| [Tagged observer](merged-readers.jsonl) | Front handler | Front reply | Entry to reply |
|---|---:|---:|---:|
| Previous loop, shared | 0.12–0.15 | 0.29–0.63 | 0.13–0.48 |
| Async, shared | 0.23–0.26 | 1.13–1.32 | 0.73–0.82 |
| Previous loop, dedicated | 0.13–0.14 | 0.28–0.32 | 0.14–0.19 |
| Async, dedicated | 0.24–0.25 | 0.54–0.69 | 0.17–0.36 |

The async gate delayed the first handler with either observer. It
also reached the last handler sooner than the old loop in both Cost
passes. With one queued GET the Cost medians rose from 0.11–0.21 ms
to 0.23–0.42 ms. Those delays remain a performance cost. We retain the
gate because the old loop can give two generations access to the same
backlog after a setup failure. The inline gate also protects the
backlog, but permits a synchronous handler to run on the launch stack.

[Follow the first reply through the write](front/) for the #234
comparison of three private alternatives, the two CPU placements and a
cancellation schedule that stranded a worker in an altered build.

## Run the slot startup checks from the repository root

Use the pinned .NET and Lean tools, Java and the TLC jar checked by
[model.py](model.py). Set TLC_JAR if necessary. Allow local sockets.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=tests/server/shutdown/slot_start
m=tests.server.shutdown.slot_start
lean -DwarningAsError=true "$d/Gate.lean"
python -B -m "$m.model"
python -B -m "$m.run" Start
python -B -m "$m.run" Live
python -B -m "$m.run" Join
python -B -m "$m.report"
python -B -m "$m.report" "$d/repeat.jsonl"
python -B -m "$m.report" "$d/recheck.jsonl"
python -B -m "$m.report" "$d/shipping.jsonl"
python -B -m "$m.report" --observers "$d/readers.jsonl"
python -B -m "$m.report" "$d/merged.jsonl"
python -B -m "$m.report" --observers "$d/merged-readers.jsonl"
out=$(mktemp -d)
python -B -m "$m.run" Cost >"$out/cost.jsonl"
python -B -m "$m.report" "$out/cost.jsonl"
python -B -m "$m.run" Observe >"$out/readers.jsonl"
python -B -m "$m.report" --observers "$out/readers.jsonl"
```

## Did shutdown still work after a successful launch?

One portable .NET server run at `6c3dbdd` failed
[`shutdown.mixed.expire`](../../../../conformance/cases.json#L100-L102)
during concurrent native builds. The host reported `interrupted 3`
while the test expected `written 2`. That observation gives no timestamp
for either write. [#235](https://github.com/davidfowl/wirelab/issues/235)
remains open.

At `793dc6a` the same server code and a newer request-line check passed
all 24 shutdown schedules in isolation. We also ran the
[mixed schedule](../../../../conformance/shutdown.py) ten times per loop,
alternating the order in each pair. The [20 observations](mixed.jsonl)
use `old` for the restored pre-gate loop and `gated` for the library.
Both resumed readers received all 16 MiB, the blocked writer sent only
a prefix and every restart worked. The gated host reported stop in
1,011.8–1,137.9 ms and the previous loop in 1,013.5–1,140.7 ms.
The grace period stayed at 1,000 ms with 1,000 ms scheduling allowance.
These are isolated observations. No cause for the loaded failure was
established.

To repeat, build `tests/library/csharp` in Release in two clean checkouts
of the same revision. In the old copy first apply the `stock` transformation
from [variant.py](variant.py) to a temporary copy of Server.cs and use that
file in the disposable project. From the root of the gated checkout, with
the other checkout at `../old`, run the following after sourcing env.sh.

```sh
export DOTNET_PROCESSOR_COUNT=2
PYTHONPATH=conformance python -B - <<'PY'
from shutdown import schedule
dll = "tests/library/csharp/bin/Release/net11.0/Checks.dll"
for trial in range(10):
    paths = ["", "../old/"]
    for root in (paths if trial % 2 == 0 else paths[::-1]):
        command = ["dotnet", root + dll, "--shutdown"]
        print(trial + 1, root or "gated", schedule(command, "mixed", True, resume=[2, 3]))
PY
```
