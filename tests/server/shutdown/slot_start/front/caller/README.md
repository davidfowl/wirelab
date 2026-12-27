# Does starting the listener on a pool thread help the front client?

## Contract and decision before capture

Keep the [borrowed listener contract](../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
All slots must register and belong to the aggregate before any accept.
The host must own the returned task through drain. No worker waits for
another handler to release it. Retain the existing [first-client
comparison](../PLACEMENT.md), with both queue sizes, both reader
placements, five warmups, 25 measured cycles and both process orders.
Every queued GET needs the exact HTTP/1.1 reply and EOF.

The .NET host normally invokes the listener on its main thread. What
if it schedules the same call on the thread pool? The publishing thread
can then become available for dispatch when the call returns. That may
change which continuation gets to the front of the queue. It costs an
extra hop before the first accept. Charge that time to the client.

Measure from the host decision, retaining the subsequent call boundary,
accept, session, handler, write, checked reply and last handler.
Use an artificial delay before the call to challenge both timers.
Report server and client CPU separately and keep reader scheduling
visible. Compare each candidate with two direct processes using the
existing rule that both gaps must exceed their spread. Recommend a
change only for a repeatable earlier full-queue reply without loss of
dispatch progress or ownership. Keep launch failures and tail costs.

## Keep the direct call

A client can already have a complete reply while the host is still
waiting to get the listener task back. In the [first series](first.jsonl.gz)
that happened in 188 of 300 scheduled launches with 128 clients.
The [independent run](review.jsonl.gz) saw it in 242. Starting a timer
when the host gets the task back would put those replies before time zero.

There is a subtler problem with starting at the call itself. In the
repeat with a separate reader, scheduling the call on a pool worker
appeared to cut the median client wait from **2.36 to 1.06 ms**.
From the host decision, the same samples went from **2.36 to 4.03 ms**.
The time to enter the call had risen from 4.5 µs to 2.03 ms.
These are medians of process medians. Adding separate medians will
not reconstruct the original clocks.

The [control](build.py) asks the scheduled caller to sleep 25 ms
before invoking the listener. In that one extra process per series,
the full queue saw 28.14 and 30.80 ms to the front reply from the host
decision, and 2.39 and 3.68 ms from the call. Replay requires at least
20 ms inside the delay bracket on every launch, including warmups.
This is a clock check, not an application deadline.

### Did the first and last clients both benefit?

Each cell gives earlier / later / unclear for the scheduled caller.
Each series rotates six triples per reader and queue size, including
the reverse order. Compare **within** series. The second capture
overlapped heavy compilation on this shared four-CPU-quota machine.

| Queue | Clock | First | Independent |
|---|---|---:|---:|
| 1 | Front reply from decision | 0 / 3 / 9 | 1 / 3 / 8 |
| 128 | Front reply from decision | 2 / 2 / 8 | 2 / 4 / 6 |
| 128 | Front reply from call | 2 / 2 / 8 | 5 / 1 / 6 |
| 128 | Last handler from decision | 1 / 1 / 10 | 0 / 1 / 11 |

**None of the 24 full-queue triples improved both the front reply and
the last handler.** The last handler is the latest entry across all
clients, regardless of accept order. The two earlier full-queue replies
in the first series used separate reader CPUs. Both earlier replies
in the second series used overlapping CPUs. Keep [#234](https://github.com/davidfowl/wirelab/issues/234)
open. This host cannot establish a repeatable minimum or release budget.

With 128 clients, the server used CPUs 0 and 1. The reader shared them
or used 2 and 3. Times below are medians of process summaries, direct
then worker. CPU is per listener cycle, including setup and drain.
The p95 is the 24th of 25 replies in each process. Reader wait is
runnable delay around the first receive and its validation.

| Series | Reader | Reply p95 ms | Last handler ms | Server CPU ms | Client CPU ms | Reader wait µs |
|---|---|---:|---:|---:|---:|---:|
| First | Shared | 5.86 / 5.33 | 7.35 / 6.19 | 24.03 / 23.04 | 8.99 / 8.68 | 123 / 0 |
| First | Separate | 4.17 / 4.95 | 6.78 / 7.34 | 30.80 / 31.91 | 11.76 / 12.02 | 0 / 0 |
| Repeat | Shared | 23.00 / 25.40 | 16.16 / 17.88 | 27.81 / 27.48 | 10.72 / 9.63 | 1368 / 195 |
| Repeat | Separate | 11.72 / 14.93 | 21.02 / 30.75 | 29.37 / 33.44 | 16.72 / 20.12 | 0 / 0 |

## What we checked

Each [capture](capture.py) checks 119,325 measured GETs and 23,865 warmup
GETs including the control. The unchanged [reader](../placement.py)
uses the timestamp after receiving the expected response length and
then validates every reply, including Date. The host requires a clean
drain and exactly as many handler calls as clients. Its timestamps use
the same Linux monotonic nanoseconds as the client. The request with
authority `head` identifies the front slot. The reader's scheduler
counters have different sampling boundaries. We preserve all cases
where CPU plus runnable delay exceeds the elapsed bracket. The
difference cannot identify blocked time. Neither a write resumption
nor the host getting its task back has to precede client receipt.

[Replay](replay.py) checks order, duplicates, queue sizes, placements
and the build manifest in each series. It uses the [Lean comparison](../watch/Launch.lean)
on seven clocks for every triple and checks the number of individual
cycles beating both reply and last-handler thresholds against the
[paired proof](../native/repeat/Joint.lean). These results assume the
timestamps and labels describe the execution. A consistently changed
digest can pass. The raw rows do not contain response bytes.

[Ownership checks](ownership.py) schedule the original live test's
listener invocation and return the inner task. The host waits for the
listener lifetime separately. All 44 failure and stop cases and 18
held-slot cases kept the borrowed backlog available for the replacement.
Omitting the failed-launch join returned early in all 18 held controls.
The [startup model](../../Startup.tla) still starts at slot registration.
TLC checked one to three slots with the existing failure variants and
the [admission schedules](../../../../admission/startup/). The model
assumes dispatch eventually runs. It puts no bound on waiting for the
caller, and the new probe does not exercise a custom scheduler.

## Reproduce

The builds at a7c0daec used the shipping gate at 9957beed, SDK
11.0.101 and runtime 11.0.1 on Linux x86-64. The temporary console
project uses its runtime defaults, with no explicit server GC setting.
Codex shutdown_review independently built and measured the second
series and recomputed the comparisons. Both series predate the AOT
project settings in #295. Neither publishes an AOT application.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=tests.server.shutdown.slot_start
p=tests/server/shutdown/slot_start
g=$m.front.caller
out=$(mktemp -d)
python -B -m "$g.build" "$out/tree"
python tools/netns.py python -B -m "$g.capture" \
    "$out/tree/Listener/bin/Release/net11.0/Listener.dll" > "$out/run.jsonl"
python -B -m "$g.replay" "$out/run.jsonl"
python -B -m "$g.replay"
python -B -m unittest "$g.test_caller" "$m.front.test_placement"
DOTNET_PROCESSOR_COUNT=1 python -B -m "$g.ownership" "$out" --build
python tools/netns.py python -B -m "$g.ownership" "$out"
lean -DwarningAsError=true "$p/Gate.lean"
python -B -m "$m.model"
python -B -m tests.server.admission.startup.model
```

This host denied network namespaces. We serialized local traffic
with a common lock on ephemeral loopback. The first ownership build
timed out after 180 seconds in the sandbox. The separate build with
one processor completed. A test using a local socket pair needed
socket permission too. The timing series both used two processors.
