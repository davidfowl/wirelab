# What does a quiet C# connection keep?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) started with
an 8 KiB input buffer. **A three-byte response keeps another 8 KiB on
that connection.** The [reader](../../../src/csharp/Wire.cs) owns its
buffer until disposal. The [writer](../../../src/csharp/ResponseBuffer.cs)
starts at the line limit and keeps that bucket across resets. At 1,000
peers, the writer alone accounts for about 7.8 MiB of array capacity.

The [input experiment](input/) returned the reader's array during a
suspended socket wait. PSS fell across 12 steady comparisons and six
bursts with 1,000 open connections. Prompt CPU parity remains open.
The writer and reader experiments ran separately.

## Would giving the writer less space help?

We tested two isolated changes. Start with 256 bytes and retain the normal
growth and reset rules, or start at 8 KiB and dispose the writer on each
reset. Both use the existing clear-on-return path. Neither changes the
input rent or the parser limit. The second saves another 0.22 MiB of
managed storage over the first, at the cost of clearing and renting again.
A returned array can still live in the pool.

Medians of [six rounds](trials.csv) after the small reply reuse stage,
with all 1,000 sockets still open. A full GC preceded these samples.
Occupied heap is the last heap size less fragmentation. PSS apportions
shared pages across mappings. RSS counts each resident mapping.

| Writer | Occupied heap, MiB | PSS, MiB | RSS, MiB | PSS after close and GC, MiB |
|---|---:|---:|---:|---:|
| Current | 19.39 | 78.94 | 81.82 | 71.65 |
| Same binary again | 19.39 | 78.64 | 81.54 | 72.20 |
| Start at 256 bytes | 11.82 | 63.22 | 66.20 | 65.07 |
| Return on reset | 11.60 | 61.82 | 64.73 | 64.48 |

Both alternatives lowered PSS versus current in all six pairs. **Keep
the shipping writer for now.** A 1 KiB body fits beside the head today.
With 256 bytes the [write decision](../../../src/csharp/Application.cs)
sends it separately. A 64 KiB body already takes a separate write.
The smaller writer used more CPU for 1 KiB in five of six pairs. Even the
identical control varied too much to establish the CPU cost.

Median process CPU in µs per checked reply. Percentage changes use the
median of ratios against current in the same round.

| Reply | Current | Same binary again | Start at 256 bytes | Return on reset |
|---|---:|---:|---:|---:|
| 3 B | 172.3 | 206.2 (+16%) | 137.8 (−23%) | 112.9 (−28%) |
| 1 KiB | 108.5 | 112.2 (−2%) | 146.1 (+32%) | 158.5 (+61%) |
| 64 KiB | 103.9 | 93.9 (−10%) | 125.4 (+14%) | 151.3 (+40%) |

The two launches of the same binary differed by −62% to +340% for
1 KiB. An isolated CPU run without forced collections and with steady
traffic around the combined-write boundary is still needed.

[The follow-up](capacity/) keeps the 256-byte first rent and grows
on demand so the 1 KiB body can still use one write. It checks the
exact fit and the next byte, then measures CPU without forced GC.

## What stays after close?

On the current build the occupied heap fell from 19.39 to 2.22 MiB.
The process still had 74.57 MiB resident 100 ms after the final replies
and a collection. This short observation cannot establish a leak or a
recovery time. The rise in PSS between the first 1,000 replies and reuse
also occurred with little change in occupied heap.

| Current, MiB after collection | PSS | RSS | Occupied heap | GC committed | Allocated since launch |
|---|---:|---:|---:|---:|---:|
| Listening, no requests | 29.56 | 32.26 | 1.03 | 2.29 | 1.08 |
| Four clients, 256 requests | 33.51 | 36.27 | 1.12 | 3.36 | 1.24 |
| First sweep of 1,000 | 56.48 | 59.34 | 19.38 | 25.34 | 20.43 |
| After 24 more sweeps | 78.94 | 81.82 | 19.39 | 29.83 | 26.66 |
| Closed after all sizes | 71.65 | 74.57 | 2.22 | 20.87 | 30.23 |

At startup the median RSS in selected CLR and host libraries was
8.64 MiB, DLL images 13.40 MiB and double-mapped runtime storage
2.53 MiB. At reuse those were 8.71, 16.27 and 4.78 MiB. These are
[mapping labels](resident.py). Double mappings include stubs and aliases.
The stack label covered only about 0.05 MiB. Worker stacks can share the
anonymous category with GC and native allocations. Only anonymous,
file and other sum to RSS within a sample. Never add GC counters to RSS.
A precise stack, pool and JIT breakdown remains open.

## Reproduce

Use Linux with readable child smaps, server GC, .NET SDK 11.0.101
(runtime 11.0.1), Python 3.12 and room for at least 1,024 descriptors
per process plus runtime overhead. The recorded run used four logical
CPUs on a shared AMD EPYC 9V74 host. The probe at
[022d9cb8](https://github.com/davidfowl/wirelab/commit/022d9cb8)
used library sources from 2f4b3459. Run from the repository root.

```sh
mod=bench.csharp.idle_buffers
work=$(mktemp -d)
python -m "$mod.build" "$work"
taskset -c 0-3 python -m "$mod.run" "$work" > "$work/trials.csv"
python -m "$mod.report" "$work/trials.csv"
python -m "$mod.resident"
python -m unittest "$mod.test_report"
```

Choose four available CPUs. The listener binds an ephemeral loopback port.
The host denied network namespaces. Each round shuffles four fresh
processes. Each serves 34,256 checked GETs with at most four in flight.
The original four peers stay when 996 more join. The first sweep, warmup
and reuse send 1, 12 and 12 requests per peer. Then come six 1 KiB, two
64 KiB and one closing GET per peer. The client checks status, length,
body, Date, close and final EOF. The host checks outcome counts and drain.
No reconnects are allowed. Identical payloads cannot detect swaps between
peers. This workload leaves simultaneous slow writes and cancellation open.

Both rows for a stage share one CPU and elapsed interval. It covers the
send and read loop, excluding connects and sampling. After 100 ms we
sample the server, force a blocking full GC and sample again. Each later
stage inherits earlier collections. This diagnoses retention. It changes
the workload from the [scale comparison](../../scale/), which uses a
different handler, warmup and client. Do not rank servers across the two.
The unchanged input buffer, a clearing control, trimming and Native AOT
remain open in #296.

## Did another run agree?

The independent reviewer `admission_gap_reviewer` rebuilt 022d9cb8 in a
separate tree on the same host. All 137,024 responses and four drains
passed. The [review round](review.csv) reproduced the occupied heap
result at reuse (19.39, 19.40, 11.82 and 11.59 MiB in table order).
Both alternatives **used more CPU** for the small reply in this round,
129.9 and 263.4 µs against the two controls at 111.7 and 91.0 µs.
The reviewer also confirmed that rotating extra peer identifiers among
otherwise identical synthetic replies passed the driver. Use a distinct
expected payload per exchange to test attribution. Keep this check
scoped to storage, response shape and reuse.

```sh
python -m bench.csharp.idle_buffers.report bench/csharp/idle_buffers/review.csv --rounds 1
```

The [integration round](integration.csv) after merging #299 at 41e79bbd
also passed all 137,024 responses. Run the same report with
`integration.csv` and `--rounds 1`. Neither additional round contributes
to the original six-round medians.
