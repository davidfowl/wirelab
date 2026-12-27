# Would one immutable Date per process help the public writer?

## Before measuring

RFC 9110 §§5.6.7 and 6.6.1 require IMF-fixdate from the sender and the
best available approximation of generation time. Keep the [earlier
experiment's](../../../dotnet/date/) stronger local rule. Sample UTC
once per response. Send exactly the 29 bytes the current writer would
produce for that sample, including during rollback. Do not let one
writer overwrite a date in another response or a borrowed buffer.

A process-wide immutable value might avoid the previous thread-local
lookup cost. Expect fewer cycles on a hit but extra allocation on a
miss. Test both, including overlapping publication. Compare current C#
and this one edit in the same [paired host](../../../paired/), beside
terminal Kestrel. Repeat each binary within each round. Preserve the
host's server GC, tiering setting, every 64th close, four senders, 3 B
and 64 KiB cases and strict byte checks. Keep process CPU, client
dispatch, allocation, throughput, resident memory and latency separate.

Run six rotations. Keep the existing 10% tie range for paired CPU.
Require a reduction beyond both stock repeats and their spread in at
least five rounds per size before considering a speed claim. Retain
tail changes and sign reversals. No result waives the writer proof.

## What can the writers share?

Kestrel [publishes formatted bytes](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/DateHeaderValueManager.cs#L28-L58)
on a heartbeat. [Its tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/DateHeaderValueManagerTests.cs#L22-L100)
let the clock advance without refreshing the string until the next
heartbeat. We read those tests. We did not rebuild or run upstream tests.
[WireLab's policy](../../../../spec/DATE.md) requires sampling each final
response, including errors. All three languages do so. This experiment
changes only the disposable C# writer. Blood and Rattle have separate
calendar code and no dependency on the CLR's publication semantics.

[Stock](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/src/csharp/ResponseBuffer.cs#L90-L103)
formats UTC into reserved response space. [Shared](Stamp.cs.in) reads
one reference. A matching UTC second allows a copy of 29 bytes. A miss
builds the immutable stamp before publishing it. Writers never hold a
lock across a write. They can race to allocate and publish, even replace
a newer stamp with an older one. Only their *local* reference supplies
the copy. One stamp remains rooted by the static field. Older stamps
can survive while a writer still holds them or until collection.

### Checks that distinguish the two mistakes

All five Release builds passed the [800 status pairs](../../../dotnet/status_prefix/Check.cs.in)
including 426. That oracle checks syntax. It missed both bad dates.
[The probe](Probe.cs.in) uses the compiled helper from the measured
library for the sequential and concurrent clock checks. It also drives
two disposable libraries with a hook after publication.

| Change | Required witness |
|---|---|
| Copy a second read of the shared slot | A publishes, B replaces it and copies, A gets B's date |
| Reuse any equal or later key | One tick back across midnight on leap day leaves the next day's date |

The first rollback probe failed early because the status check had
already populated the slot with present time. Clearing only the probe's
initial slot forced the intended 2024 transition. The hook with the
correct local copy passed with B both ahead of and behind A. The
untouched shared helper and the hook control each passed six UTC
boundaries and 16,384 worker samples with destination guards.
The [model](model/) assumes coherent publication and a correct
formatter. It cannot verify emitted IL. The existing
[reader](../../../../verification/error_writer/) extracted the shipping
writer and rejected the candidate at `Start`. Its local and call layout
changed. Keep the compiled proof obligation open for this change.

Reviewer `shutdown_review` independently rebuilt [9a0ee120](https://github.com/davidfowl/wirelab/tree/9a0ee120)
from a sparse archive. Both named rejections, the passing controls and
the proof boundary reproduced. Clean build paths produced different
assembly hashes. Identity checks apply within each build. The reviewer
did not repeat the performance measurements.

### Hit versus miss

The [supplied-sample loop](cost.csv) calls two delegates, the direct
formatter and the compiled cache helper. Each cell uses the median
elapsed time per call across six rounds of 200,000 calls. The four
slots per round are direct then shared with the same second, then
direct and shared alternating seconds. The start rotates. Each row
records round, slot, count, Stopwatch ticks, frequency, allocated bytes
and first-byte checksum. One initial pass warms all four cases.

| Samples | Direct | Shared | Managed allocation per shared call |
|---|---:|---:|---:|
| Same second | 27.86 ns | 9.66 ns | 0 B |
| Alternating seconds | 26.99 ns | 70.32 ns | 88 B per miss |

The first alternating call hits, then 199,999 miss. The direct loop
allocated zero in both cases. The first pass after warmup was slow
and stays in the median. Supplied timestamps exclude reading UTC, HTTP
and network costs. They isolate reuse on one thread and do not count
how often real requests missed. An 18 ns saving would be under 0.2%
of a 10 µs GET if it transferred directly.

## Results from the matched host

**Keep direct formatting.** In [72 processes](trials.jsonl) the shared
entry cleared the CPU rule in **0/6 rounds at each size**. Even in the
one 3-byte round where both shared launches used less CPU than both
stock launches, the stock copies differed by more than the improvement.
These runs do not establish that a cache makes requests slower either.

| Body | Server | Server µs/GET | Managed B/GET | GET/s | p99 ms | Peak RSS MiB | Final PSS MiB |
|---|---|---:|---:|---:|---:|---:|---:|
| 3 B | C# stock | 44.37 | 672.38 | 15,122 | 1.90 | 49.71 | 46.54 |
| 3 B | C# shared | 44.04 | 669.97 | 15,068 | 2.69 | 49.76 | 46.61 |
| 3 B | Kestrel | 81.90 | 222.29 | 11,303 | 1.94 | 55.82 | 49.48 |
| 64 KiB | C# stock | 57.25 | 538.41 | 14,578 | 1.57 | 49.78 | 46.59 |
| 64 KiB | C# shared | 61.05 | 543.32 | 13,391 | 2.17 | 50.25 | 47.06 |
| 64 KiB | Kestrel | 128.86 | 1,302.64 | 7,530 | 3.58 | 58.72 | 52.43 |

These are medians of 12 process summaries per cell. Pairing within
each rotation gives a different view. For 3 B, shared CPU rose 29.81%
against stock in the first labels and 10.10% in the second. For
64 KiB the changes were +12.09% and +26.45%. Even identical Kestrel
launches differed by −21.49% and +13.42% respectively. With 64 KiB the
same shared binary's second p99 exceeded the first by 212% paired.
Cyclic order balances positions but adjacent launches often run in
the same order. Keep the reversals. No precise penalty or tail win
can be assigned to the edit.

Both unmodified C# copies used less CPU than both Kestrel copies in
every round. The closest small-response comparisons in rounds 3 and 6
were within the 10% tie range. Both also served more GETs/s than both Kestrel copies in
6/6 rounds for 64 KiB and 3/6 for the short reply. Kestrel used about
one third of the managed allocation at 3 B. This is a different
workload from the [stored GET](../). It adds fields to the short reply,
disables tiering for both servers and explicitly closes connections
at the same point. The smaller CPU figure here and the opposite result
on tiny stored replies cannot identify a cause by themselves.

### Measurement boundaries

The [driver](run.py) used 1,024 warmups then 4,096 measured GETs per
process, **294,912 checked replies** after 73,728 warmups. It used
the [existing exchange checks](../../../library.py) for status, Date,
framing, ordered Link values, label, exact body and final EOF. A
one-second Date tolerance on the wire cannot prove sample equality.
Each process ran the [same executable](../../../paired/Program.cs).
Only the private Http11.dll changes for the shared case. Kestrel ran
a terminal delegate from the stock host. The driver checks the loaded
Kestrel.Core against the recorded runtime hash. The upstream source
pin and the installed runtime are [different revisions](../#what-happens-to-one-get).

| Body | Server | Client µs/GET | Last lane start ms | First GET p99 ms | Reused GET p99 ms |
|---|---|---:|---:|---:|---:|
| 3 B | C# stock | 51.07 | 1.73 | 4.99 | 1.81 |
| 3 B | C# shared | 56.52 | 2.46 | 4.56 | 2.61 |
| 3 B | Kestrel | 61.55 | 2.17 | 6.41 | 1.91 |
| 64 KiB | C# stock | 59.60 | 1.29 | 3.96 | 1.40 |
| 64 KiB | C# shared | 59.97 | 2.29 | 5.33 | 1.93 |
| 64 KiB | Kestrel | 83.01 | 1.37 | 7.94 | 3.46 |

Client CPU sums four Python workers. Last lane start measures the latest
post-barrier start from parent dispatch, including work before the barrier.
First GET includes connecting. Nearest-rank p99 over 64 first GETs is the
maximum. The other 4,032 GETs include the closing request on each socket.
Latency includes client validation. Throughput includes dispatch and
collection of results. The Linux server clock covers all server threads
over that window. Managed allocation is a process-wide delta across
counter requests. RSS includes startup and warmup. PSS is sampled just
after the measured batch. Neither quantity isolates live cache storage.
Server and clients shared CPUs 0 and 1 under the host quota. Short
loopback batches do not measure steady-state capacity. Every timed batch
lasted less than one second (151 to 989 ms). A second boundary may or
may not occur. Repeated rollovers are tested only with supplied clocks.

Reviewer `shutdown_review` separately calculated CPU comparisons,
throughput counts, helper medians and the zero qualifying rounds from
[a505b7c2](https://github.com/davidfowl/wirelab/tree/a505b7c2/bench/scale/kestrel/dated).
[Replay tests](test_report.py) reject inconsistent assemblies, a different
Kestrel runtime, missing and reordered launches, impossible latency ranks
and a wrong helper checksum. A uniform host digest substitution and a
plausible edit to one CPU counter pass. Summaries cannot authenticate
clocks or reconstruct the original responses.

## Reproduce on Linux x86-64

From the repository root with the pinned .NET 11.0.101 SDK, ASP.NET
Core 11.0.1, Lean 4.19 and TLC 2.19. Keep the measured revision in Git.
[Build](build.py) extracts only private copies of
[a1b4e4ad](https://github.com/davidfowl/wirelab/tree/a1b4e4ad).
[Controls](controls.py) rerun the existing status and clock suites on
those assemblies, build the probe and leave the shared library beside it.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=bench.scale.kestrel.dated
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
python -B -m "$m.model.check"

out=$(mktemp -d)
python -B -m "$m.build" "$out/apps" --controls
python -B -m "$m.controls" "$out/apps"
mkdir -p ../scratch/wire
(
    flock 9
    taskset -c 0,1 dotnet "$out/apps/probe/Probe.dll" cost >"$out/cost.csv"
    taskset -c 0,1 python tools/netns.py python -B -m "$m.run" "$out/apps" >"$out/trials.jsonl"
) 9>../scratch/wire/timing.lock
python -B -m "$m.report" "$out"
```

Private network namespaces were unavailable here. We reserved the
existing paired ports on loopback under the timing lock. Use the
`--smoke` option for one pass of all six server and body combinations
before collecting results. Do not append smoke data to a rotation.
These manual runs add no CI or nightly workload.
