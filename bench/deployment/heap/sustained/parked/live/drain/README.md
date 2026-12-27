# Why does a waiting connection pay for shutdown?

The .NET 11 JIT reserves space in a suspended method for work it will
do later. [Serve](https://github.com/davidfowl/wirelab/blob/c49d9c92/src/csharp/Server.cs#L151-L195)
waits for the HTTP session. Only after that does it send FIN, rent a
buffer and discard late input under one deadline (RFC 9112 §9.6).

**Moving the discard loop into an awaited helper saved 72 live bytes
per waiting peer.** The effect on process memory and CPU varied. Keep
the shipping code unchanged and [#296](https://github.com/davidfowl/wirelab/issues/296)
open. Both builds already wait with zero-byte reads and return their
buffers. Neither changed the buffer size, timer, abort registration,
slot count or clearing policy.

## What stayed live?

[Eight captures](heap.jsonl) used fresh public stores. Each served
20,000 verified GETs on 1,000 warmed connections. The second pair
reversed the launch order. Each row below compares two processes.

| At collection | Stock live bytes | Split live bytes | Difference |
|---|---:|---:|---:|
| Open, first pair | 3,081,513 | 3,010,885 | −70,628 |
| Open, reverse pair | 3,081,757 | 3,010,021 | −71,736 |
| Closed, first pair | 1,699,343 | 1,699,969 | +626 |
| Closed, reverse pair | 1,722,933 | 1,697,707 | −25,226 |

The [method reader](../methods/) followed 1,000 distinct chains from
Fill to Session to RunSessionAsync to Serve. Only Serve changed size,
from 160 to 88 bytes. The four frames together went from 824 to 752
bytes. The 1,024 slot frames remained at 128 bytes each. After the
clients disconnected only those slot frames remained among the named
methods. The reader recognizes a fixed list of methods. It cannot
identify arbitrary new helpers.

Each diagnostic has three independent [kernel observations](sockets.py),
before the GC graph, between the graph and heap dump, and after the dump.
All 24 found one listener, 1,000 established peers when open and none
after disconnect. Managed socket counts less disposed instances agreed.
All 8 KiB arrays in the snapshots were pooled. No Wire held one. These
are separately sampled counts at quiet points. They cannot explain the
[earlier discrepancies](../methods/#what-did-not-repeat) or establish
continuous ownership.

## Where does the CPU go?

The [timed runs](timing.jsonl.gz) used no heap tools. Six rounds covered
every launch order of stock, split and a second launch of the stock
binaries. Each process served three successive groups. The table uses
total process CPU divided by verified GETs and medians of individual
group rates, end-of-traffic proportional set size and p99s. CPU includes
kernel work on server threads. Both processes shared four CPUs.

| Workload | Build | CPU µs/GET | GET/s | PSS MiB | p99 ms |
|---|---|---:|---:|---:|---:|
| 1,000 open | Stock | 16.67 | 98,953 | 80.44 | 21.31 |
| | Split | 15.44 | 107,410 | 77.90 | 18.30 |
| | Stock repeat | 17.01 | 108,317 | 80.19 | 18.72 |
| Fresh, short | Stock | 318.85 | 3,317 | 36.37 | 1.68 |
| | Split | 354.59 | 3,309 | 36.69 | 1.49 |
| | Stock repeat | 328.25 | 3,248 | 36.83 | 1.71 |
| Fresh, warm | Stock | 255.08 | 3,825 | 48.94 | 1.50 |
| | Split | 251.41 | 3,972 | 48.72 | 1.55 |
| | Stock repeat | 251.29 | 4,138 | 49.28 | 1.38 |

- **Persistent** covers 96 waves per group, 5,184,000 replies. p99
  starts at release. Median client dispatch p99 was 7.80, 7.01 and
  7.65 ms in table order. From the start of the write through reply
  verification it was 16.98, 14.33 and 15.32 ms. Quantiles need not
  describe the same request. Split PSS rose against the paired mean
  in two rounds. First-group CPU rose 25% in round six.
- **Fresh** includes dialing and EOF for each GET. The original 80
  operations per group (4,320 total) put p99 at the maximum. CPU was
  9.6% above the pooled controls. In the [longer repeat](warm.jsonl.gz)
  each process warmed 1,000 connections sequentially, then measured
  4,000 more, 72,000 total. The split CPU relative to that round's
  control mean ranged from −20.2% to +19.4%. Three rounds rose.
- The driver can see EOF before the server finishes cleanup. A second
  process CPU window includes warmup, traffic and one second of recovery.
  The long runs averaged 1,500, 1,472 and 1,488 ms CPU per cycle.
  The window includes work outside the discard loop.

The [first timing attempt](stopped.jsonl) checked 96,000 replies but
could not see the required HTTP watch thread names in the sandbox.
We excluded it and repeated the complete series in a Linux network
namespace. An exploratory eight-graph series without this thread check
also saw the 72-byte difference. The tables use the verified repeats.

## Does the extra call allocate on close?

A [single-slot application](allocated.py) loaded the same library DLLs.
It measured process-wide managed allocations between handler entries,
including the preceding responses, cleanup and new accepts. The first
1,000 calls warmed each process. The next two intervals covered 1,000
connections each. All 12,004 responses passed. In [bytes per closing
GET](allocated.jsonl), stock measured 2,380 and 2,354 against split
2,419 and 2,399. Reversing the order gave stock 2,537 and 2,734 against
split 2,423 and 2,423. Allocation direction reversed.

## Can the slot be reused too early?

[Both builds](teardown.py) delivered a full reply and EOF on 16 late-input
cases each, cut off continuous input within two seconds and left the late
PUT unapplied. We then held the client's write half open after FIN. A
second GET waited behind the only slot for 25 ms, then completed after
the first client sent EOF. A run crossing the 100 ms budget before the
observation finishes is inconclusive and fails.

A disposable control discarded the helper task. The first attempt broke
the pipe during the large-tail setup. We isolated the slot check using
empty-tail warmups. It caught the second reply arriving early. A short
silence alone cannot prove all schedules.

[Lean checks](proof.py) use the measured DLLs for HeadEOF, EOFIL and
WriterIL. They cover request-head EOF and error replies. The [teardown
model](https://github.com/davidfowl/wirelab/blob/c49d9c92/lean/Teardown.lean)
uses one absolute cutoff. Connecting that model to the compiled drain,
runtime cancellation and TCP delivery remains open.

## Reproduce

From the repository root, replay the data without launching a server.

```sh
m=bench.deployment.heap.sustained.parked.live.drain
python -B -m "$m.report"
python -B -m unittest "$m.test_drain" "$m.test_sockets" "$m.test_allocated"
```

For fresh trials use the [parent setup](../#reproduce) through the
two diagnostic reader builds. Use a fresh private directory, Linux,
.NET SDK 11.0.101, runtime 11.0.1, server GC, four CPUs, Go 1.27.5
and Lean 4.19.0. Allow space for a private heap dump. Run each command
separately from other benchmarks. Keep only aggregate data. Use a
different work directory if a trial fails.

```bash
m=bench.deployment.heap.sustained.parked.live.drain
out="$work/drain"
python -B -m "$m.build" "$out"
local_run() {
  unshare --user --map-current-user --keep-caps --net python tools/netns.py \
    taskset -c 0-3 python -B -m "$m.$1" "$out"
}
local_run teardown
local_run timing
local_run heap
local_run allocated
local_run warm
python -B -m "$m.report" "$out"
python -B -m "$m.proof" "$out"
lean -DwarningAsError=true lean/Teardown.lean
```

Timing, heap and allocation runs used isolated loopback. The separate
teardown controls used local loopback. This comparison covers one
Linux JIT host. Native AOT, sustained pressure and the nginx footprint
target need separate evidence.
