# Can a larger worker minimum help release 128 queued slots?

## Decision before measurement

Follow [borrowed-listener startup ownership](../../../../../../../spec/SHUTDOWN.md)
and preserve [the fresh-process comparison](../). In the unchanged
[listener](../../../../../../../src/csharp/Server.cs#L90-L104) all 128
slots await one asynchronously completed task. Allowing two additional
pool workers to start on demand could get work to a free worker earlier,
or increase contention on two CPUs. The host owns this process-wide
setting. The library cannot choose it.

Test a minimum of four versus the ordinary two after clients have queued
one or 128 GETs. Leave the I/O minimum and both maxima alone. Count the
call to configure the pool in the decision-to-handler and decision-to-reply
clocks. Keep the separate Listen boundary to expose work shifted before it.
Check the effective minimum at drain and sample the worker count on return
and after drain. A higher minimum does not guarantee four active workers.

Use the same executable per runtime with server GC, two processors and
no warmup. Each candidate faces two default batches within the same
runtime. Rotate the batches and reverse the order, alternating JIT and
Native AOT. Retain the two reader placements, five launches per batch
and six triples per queue and placement. Require earlier complete front
reply from send and spawn, and earlier last handler from Listen, by more
than both controls' spread on each clock. Also require both front reply
and last handler to improve from the host decision in that same triple.
Judge repeatability on both full-queue placements. Keep CPU, memory,
tail and client scheduling visible. This is a startup experiment only.

Require exact 200, Date, two payload bytes under RFC 9112 §6.3 and EOF
on each socket, one front handler, the expected total calls and drain.
A host that advertises four but omits the setter must fail even when
it returns correct replies. Use the original gate, launch ownership
controls and TLC bounds unchanged.

## First series

Keep the host default. Across [720 fresh processes](first.jsonl), raising
the minimum cleared all five clocks in two of 24 full-queue comparisons,
one per runtime. None cleared them for one GET. All 46,440 responses
passed. One apparent improvement illustrates why we require several
clocks. With the reader sharing CPUs, the Native AOT
front reply median fell from 7.59 to 3.53 ms. The last handler went
from 42.11 to 42.07 ms. Two triples cleared the original three-clock
test and only one also cleared both clocks from the host decision.

For 128 queued GETs each cell shows default / four in ms. We measure both reply and
last handler from the host decision before the setter. CPU covers
the whole startup through the close handshake. Client CPU ends at the
handshake, separate from the server. Use medians over 60 default and
30 candidate processes per row. The p95 is the nearest rank and is
descriptive only. The decision itself compares five-process batches
within each of the six triples.

| Runtime | Reader | Reply | Reply p95 | Last handler | Server CPU | Client CPU |
|---|---|---:|---:|---:|---:|---:|
| JIT | Shared | 104.33 / 131.48 | 187.09 / 407.18 | 143.12 / 155.61 | 314.21 / 319.59 | 13.68 / 14.46 |
| JIT | Separate | 98.24 / 106.01 | 261.69 / 255.41 | 139.17 / 131.10 | 285.07 / 275.01 | 15.48 / 14.04 |
| Native AOT | Shared | 7.59 / 3.53 | 22.33 / 14.59 | 42.11 / 42.07 | 50.48 / 41.48 | 11.95 / 10.10 |
| Native AOT | Separate | 6.84 / 5.61 | 20.14 / 27.80 | 43.06 / 41.83 | 47.29 / 51.22 | 14.10 / 15.91 |

Four workers cost more managed allocation in 19/24 full-queue triples
and more RSS in 18/24. Neither improved in any triple. With a separate
reader the median managed KiB rose from 768 to 804 for JIT and 669 to
710 for AOT. Median RSS in KiB rose from 39,910 to 40,226 and 8,986
to 9,074 respectively. Allocation is cumulative, RSS includes shared
pages and the measurements precede JSON output. They cannot identify
bytes kept alive by an individual worker.

The JIT shared-reader p95 runnable delay over the first read and
validation rose from 4.15 to 7.22 ms. The corresponding separate-reader
values were 0.28 and 1.21 ms. In 13 launches, reader CPU plus runnable
time exceeded the wall interval. We kept the overages. These
counters and wall times have different boundaries. Subtracting them
would give an unreliable estimate of blocking.

## Did the improvement repeat?

No. Codex reviewer root ran [the comparison in reverse](review.jsonl)
from 5a13d0d3 using the same apphosts on the same machine. The repeat
reversed the order of position, runtime and queue size. Each batch
still contained five fresh launches.
Each runtime faced its own two controls. All 46,440 GETs passed.
No full-queue triple cleared even the original three-clock rule.
Two one-client JIT triples cleared all five clocks, one per reader.
The 26 reader accounting overruns remain in the archive.

| Runtime | Reader | Reply | Reply p95 | Last handler | Server CPU | Client CPU |
|---|---|---:|---:|---:|---:|---:|
| JIT | Shared | 120.13 / 151.79 | 431.68 / 410.78 | 164.87 / 182.12 | 364.99 / 373.17 | 15.91 / 12.77 |
| JIT | Separate | 108.77 / 115.35 | 301.53 / 261.68 | 151.06 / 135.87 | 311.25 / 276.32 | 16.72 / 15.22 |
| Native AOT | Shared | 5.29 / 6.98 | 15.82 / 20.50 | 38.42 / 38.43 | 47.59 / 48.86 | 11.50 / 10.89 |
| Native AOT | Separate | 5.31 / 9.26 | 18.38 / 35.04 | 42.09 / 42.91 | 46.71 / 58.11 | 11.53 / 16.25 |

Full-queue managed allocation increased in 16/24 and decreased in
none. RSS rose in 18/24 and fell in one. The worker setting did take
effect. Yet in 125/240 candidate launches in the first series and
135/240 in reverse, the pool still contained only two workers when
the listener call returned. It reached at least four by the final
snapshot in 239 and 240 respectively. We cannot tell from these
two snapshots which part of the first response they helped.

The extra clock matters even in the first series. In shared-reader
AOT triple two, the candidate took 7.03 ms from send versus 12.97
and 13.51 ms. From the host decision it took 2.81 versus 4.70 and
8.91 ms. The gap to the closer control was smaller than the 4.21 ms
difference between controls. A win on the send clock can include time
the client spent queuing the other 127 requests.

Keep [#234](https://github.com/davidfowl/wirelab/issues/234) open.
This machine had a four-CPU quota and other builds ran concurrently.
Both series include cold runtime initialization and JIT CPU where
applicable. They establish neither a minimum listener cost nor an
acceptable production deadline. A follow-up could count pool
workers at the first and last handlers in an untimed instrumented host
to distinguish changes in initial concurrency from changes after dispatch.

## Why try a host setting?

[Scheduling the call](../../caller/) had no clear joint wins in 24
full-queue comparisons. Here the same thread enters the listener in
both arms. The minimum controls how many workers the pool
can supply on demand before it starts tuning concurrency. The change
affects every user of the pool. It neither reserves nor caps workers.

[Kestrel at the pinned revision](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/ConnectionDispatcher.cs#L27-L68)
queues an accept loop and registers an accepted connection before
queuing it for execution. Its [throwing listener test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/ConnectionDispatcherTests.cs#L57-L70)
awaits the loop and checks a critical log. WireLab first registers
every slot with a single owner. An earlier handler on its own cannot
replace that requirement. These source comparisons explain why we
leave both dispatch and registration untouched. We did not time
Kestrel here.

## Evidence and limits

We built [both hosts](build.py) at 5a13d0d3. They share the
runtime-async library from 6027e479 and server GC settings. The host's command line
and loopback client are unchanged. The candidate first reads the
current minima. Only it pays for the read and setter inside the clock.
Both settings are checked after the peer closure handshake. A zero in
the control's before and oldIO columns means the probe deliberately
skipped this pre-launch read.

The [smoke run](smoke.jsonl) checked 16 listeners. All eight
[omitted settings](omit.jsonl) still passed the wire checks. All eight
reported a minimum of two, which the worker check rejected. In these
runs a minimum of four sometimes coincided with two workers when the
call returned and five after drain. Both are snapshots of pool size.
They say nothing about which thread ran a handler or how many
workers ran simultaneously.

The [replay](replay.py) checks every median decision for the five
clocks against [Launch.lower](../../watch/Launch.lean) and the three
original clocks together against the [prior rule](../../watch/replay.py).
This assumes correctly labelled rows and clocks. [The tests](test_workers.py)
expose two limits. A consistent digest rewrite can pass, and a worker
setting alone cannot establish concurrent work. The client checks
response bytes live. The archive holds timestamps and counts. The
aggregate and distinguished front handler checks could miss two
interchanged followers.

The [launch model](../../../Startup.tla) starts at registration and
covers up to three slots, including partial startup, original errors
and joining. The [release models](../../model/) check additional orderings
of worker notification. No model predicts elapsed time or thread pool
policy. The models assume weak fairness and do not model .NET worker counts.
The application setting introduces no new registration step.
The earlier [native ownership controls](../ownership.py) still apply
to their own binaries. We do not infer rollback correctness in every
worker configuration from successful launches.

## What changed at integration?

The timed build used the earlier SocketWatch. After merging 6300dd02,
including #295's different handoff threshold and read notification,
we published both apphosts again at f8cf604f. All 16 [smoke launches](integration-smoke.jsonl)
passed. The pool check again rejected all eight [omitted settings](integration-omit.jsonl).
We did not retime that version. The two 720-process series apply
only to 5a13d0d3.

The two startup TLC suites replayed 23 configurations including
12 deliberate counterexamples. All 27 worker, cold and watch tests
passed. The replay checked 240 Lean decisions per series. These
targeted checks leave the full release suite and sustained runs separate.

## How to reproduce

Linux x64, SDK 11.0.101, runtime 11.0.1, server GC, [Native AOT
prerequisites](../), Lean 4 and the pinned TLC jar. Build and collect
with CPUs 0 through 3 available. The server uses 0 and 1, the reader
uses the same CPUs or 2 and 3. This host denied network namespace
creation. We serialized the runs under a shared timing lock on
ephemeral loopback ports.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
q=tests.server.shutdown.slot_start
m=$q.front.native.workers
p=tests/server/shutdown/slot_start/front/native/workers
out=$(mktemp -d)
python -B -m "$m.build" "$out/tree"
python tools/netns.py python -B -m "$m.capture" "$out/tree" --smoke > "$out/smoke.jsonl"
python tools/netns.py python -B -m "$m.capture" "$out/tree" --omit > "$out/omit.jsonl"
python tools/netns.py python -B -m "$m.capture" "$out/tree" > "$out/first.jsonl"
python tools/netns.py python -B -m "$m.capture" "$out/tree" --reverse > "$out/review.jsonl"
python -B -m "$m.replay" "$out/first.jsonl"
python -B -m "$m.replay" "$out/review.jsonl" --reverse
python -B -m "$m.replay"
python -B -m "$m.replay" "$p/review.jsonl" --reverse
python -B -m unittest "$m.test_workers" "$q.front.cold.test_replay" "$q.front.watch.test_watch"
python -B -m "$q.model"
python -B -m "$q.front.model.check"
```
