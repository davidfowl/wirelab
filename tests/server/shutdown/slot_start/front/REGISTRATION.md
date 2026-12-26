# How much does registering a worker cost?

**The explicit arguments saved 40 bytes per registered slot.** The
saving comes once per listener launch. With 128 slots it reduced
registration allocations from 38,032 to 32,912 bytes. A long-lived
server does not save another 5 KiB on every request.

The [listener](../../../../../src/csharp/Server.cs) registers each worker
behind a shared decision. Its nested `Serve` uses the index and idle slot
of the worker that accepted the socket. The [private variant](variants.py)
moves the function out one level and passes those two values explicitly.
Both builds keep the same gate, asynchronous publication, aggregate wait
and rollback. The [earlier comparison](README.md#which-change-helped)
tested response latency. This time we also measured what changed before
a single accept could run.

## Where the 40 bytes came from

The [counter](registration.py) brackets the synchronous registration
loop with `GC.GetAllocatedBytesForCurrentThread()` and checks the
managed thread ID. Both the slot task array allocation and construction
of the aggregate wait are outside the bracket. It measures all managed
allocations in that interval. It cannot identify the object type,
count retained bytes or measure process RSS.

| Workers | Shipping bytes | Explicit bytes | Saved bytes |
|---:|---:|---:|---:|
| 1 | 280 | 240 | 40 |
| 2 | 648 | 568 | 80 |
| 3 | 928 | 808 | 120 |
| 8 | 2,416 | 2,096 | 320 |
| 32 | 9,568 | 8,288 | 1,280 |
| 128 | 38,032 | 32,912 | 5,120 |
| 512 | 151,744 | 131,264 | 20,480 |

[Five launches per size and build](scale.jsonl) after one warmup, without
any clients. Every sample within a cell agreed. Both library revisions
below produced identical output. With one or 128 queued GETs the same
128-slot difference appeared in every cycle.

## Which worker owns the socket?

Passing the index and slot as separate arguments creates a new way to
make a mistake. A test that only checks whether those arguments belong
together can pass when both refer to the next worker.

The [ownership check](identity/) records the accepting worker independently
for each socket. Four workers each took two successive connections. Across
four processes, 20 requests received the expected replies. On the second
wave three altered calls rotated the index, the slot or the pair. The
observer caught all 12 mismatches before admission. The test checks the
argument transfer and successful releases. It does not prove arbitrary
worker lifetimes or interrupt a production handler.

## How we measured time

We used the [same three-process comparison](PLACEMENT.md) with the
candidate in each position and a reverse pass. Every group has two
launches of one shipping binary. Each process ran one and 128 queued
GETs on a borrowed loopback listener, five warmups then 25 measurements
per queue size. The client checks all replies and EOF. The server checks
the handler count and graceful drain. The front GET is tagged, since
handler callbacks can run out of accept order.

The server used CPUs 0 and 1. The reader shared those CPUs or ran on 2
and 3. The Linux host was shared, with four CPUs of quota. The experiment
used SDK 11.0.101 and DOTNET_PROCESSOR_COUNT=2. We count a difference when
the candidate beats or trails both shipping runs by more than the distance
between them. Otherwise the result is unclear. For timestamps we compare
process medians. For CPU and allocations we compare whole processes over
the same number of cycles, including instrumentation and drain.

## Did less allocation buy a faster reply?

**Keep the current implementation.** In 24 comparisons with a full
backlog, the candidate never delivered a clearly earlier front reply.
In four it delivered a clearly later one. The other 20 were inconclusive.
The table gives counts of lower / higher / unclear for the candidate,
out of 12 groups per column. Each series measured 1,800 cycles.

| Measure | First, 1 GET | First, 128 GETs | Repeat, 1 GET | Repeat, 128 GETs |
|---|---:|---:|---:|---:|
| Registration time | 1 / 3 / 8 | 1 / 2 / 9 | 3 / 3 / 6 | 6 / 1 / 5 |
| Front handler | 1 / 1 / 10 | 2 / 3 / 7 | 2 / 3 / 7 | 2 / 1 / 9 |
| Front reply at client | 2 / 0 / 10 | 0 / 4 / 8 | 2 / 3 / 7 | 0 / 0 / 12 |
| Last handler | 1 / 1 / 10 | 3 / 5 / 4 | 2 / 3 / 7 | 6 / 0 / 6 |
| Server CPU | 3 / 1 / 8 | 2 / 5 / 5 | 3 / 3 / 6 | 4 / 2 / 6 |
| Total managed allocation | 3 / 0 / 9 | 3 / 4 / 5 | 3 / 0 / 9 | 2 / 2 / 8 |

For example, with 128 waiting clients and separate CPUs, median front
reply time rose from 583 to 772 µs in the first series and fell from
855 to 561 µs on repeat. The p95 moved from 3,354 to 3,392 µs and from
4,925 to 3,781 µs. Server CPU went from 34.37 to 31.88 ms per cycle
and from 43.98 to 30.10 ms. These are medians across processes, with
each process contributing its median, 24th ordered reply of 25 or mean
CPU per cycle. The pooled medians hide variation between identical
builds. The registration saving remained exact while total allocations
changed direction. Neither result establishes a steady-state gain.

The [first series](registration.jsonl) used the server at
[8dcbc11](https://github.com/davidfowl/wirelab/commit/8dcbc11).
The [repeat](registration-repeat.jsonl) used
[0d00f7e](https://github.com/davidfowl/wirelab/commit/0d00f7e). The
first build after #262 failed because the request variable went out of
scope before the write probe. The probe now reads the authority from
the parsed head supplied to the handler. Each comparison uses identical
probes for both builds. Other code changed between series, so a reversal
cannot be attributed to the probe or the endpoint change.

## What the checks cover

The first revision passed 1,000 seeded listener schedules, 48 startup
traces, 30 decision checks, launch faults and queued replacement,
pre-publication cancellation, 18 held-worker checks and the extra-worker
control. Skipping the rollback join exposed all 18 early exits. Releasing
the extra worker only after stop still hides it from the public schedule.
Both revisions passed the socket ownership and no-arrivals checks.
The [Lean launch argument](../Gate.lean) and [TLC checks](model/) still
check the startup decisions under their existing assumptions. They have
no allocation or elapsed-time guarantee.

## Repeat

Run the timed comparison alone on a host with CPUs 0 through 3 available.
The console report includes both placements, p95, CPU and bytes. The
[earlier method](PLACEMENT.md) explains how the host and client clocks
are related. Keep [#234](https://github.com/davidfowl/wirelab/issues/234)
open for a repeatable improvement or a reviewed deployment budget.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
pkg=tests.server.shutdown.slot_start.front
dir=tests/server/shutdown/slot_start/front
python -B -m unittest "$pkg.test_report" "$pkg.test_placement"
python -B -m "$pkg.registration" --replay "$dir/registration.jsonl"
python -B -m "$pkg.registration" --replay "$dir/registration-repeat.jsonl"
python -B -m "$pkg.registration" --replay-scale "$dir/scale.jsonl"
python -B -m "$pkg.registration" --scale
python -B -m "$pkg.registration" > new-registration.jsonl
python -B -m "$pkg.registration" --replay new-registration.jsonl
python -B -m "$pkg.identity.run"
python -B -m "$pkg.check" --lift
```
