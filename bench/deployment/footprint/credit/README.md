# The upload budget is free. Where did the memory go?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8147268872) · [Ordinary runs](trials.jsonl) · [Weak references](lifetime.jsonl) · [Replay](report.py)

**The C# server restored every byte of credit in every wave.**
After four waves of eight 16 MiB chunked requests, its median process
memory was still 333 MiB. A second experiment tracked each application
array. None of the 512 weak references across those processes had a
live target after the requested collection. Process memory remained
high even then.

These observations answer different questions. A full budget lets a
new request in. A dead weak target tells us the application array was
collectible. Linux proportional set size (PSS) includes resident pages
the runtime can keep or reuse, including pages outside the managed
heap. Subtracting managed heap bytes from PSS cannot tell us which
component owns the difference.

The [idle and restart experiment](idle/) measures the next wave after
15 seconds without traffic and counts large array rentals separately.
The [incremental validation comparison](../consume/) tests when a handler
can skip staging while still checking every byte and limiting concurrency.

## How much did the four waves cost?

The [server library](../../../../src/csharp/Http11) came from
[a6cf60f9](https://github.com/davidfowl/wirelab/commit/a6cf60f98f1fde04cd06cb17a741d06237e10522).
Each row is the median of four fresh processes. All four combinations
ran once in each launch position. No forced collection in this table.

| Per upload | Framing | Initial PSS | PSS after wave 1 | PSS after wave 4 | Wave 4 allocation | Wave 4 CPU |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 MiB | Fixed | 33.17 MiB | 46.33 MiB | 59.09 MiB | 8.16 MiB | 88 ms |
| 1 MiB | Chunked | 33.15 MiB | 46.03 MiB | 58.73 MiB | 8.71 MiB | 42 ms |
| 16 MiB | Fixed | 33.16 MiB | 229.30 MiB | 252.71 MiB | 180.91 MiB | 123 ms |
| 16 MiB | Chunked | 33.21 MiB | 294.19 MiB | 333.28 MiB | 247.19 MiB | 328 ms |

PSS is sampled after drain and one second of quiet. CPU includes all
server threads from the initial sample through budget recovery, including
the 503 and health probes. Managed allocation counts new bytes in that
interval, including the observer. CPU varied from 108 to 281 ms on the
last large fixed wave and 219 to 475 ms on chunked. Neither a throughput
ranking nor a steady-state ceiling follows from four waves.

Both encodings reserve the same bytes here. [BodyBuffer](../../../../src/csharp/BodyBuffer.cs)
can switch a large fixed request to a private array once half the
declared length has arrived. Chunked waits for the end. That difference
makes [staging and pool reuse](../../../csharp/uploads/) worth measuring
before changing admission or the pool. This run did not attribute each
allocation to its call site.

## What was still reachable?

The [diagnostic build](diagnostic.patch) used the same HTTP library and
runtime configuration. It recorded a weak reference to the array behind
each verified body. After wave four, eight of 32 targets remained alive
in each of 16 processes. One blocking, noncompacting full collection
cleared every remaining target.

| Per upload | Framing | Managed heap before → after | PSS before → after |
| --- | --- | ---: | ---: |
| 1 MiB | Fixed | 12.17 → 3.87 MiB | 56.54 → 51.79 MiB |
| 1 MiB | Chunked | 16.30 → 7.99 MiB | 61.06 → 54.86 MiB |
| 16 MiB | Fixed | 187.14 → 10.10 MiB | 300.35 → 286.81 MiB |
| 16 MiB | Chunked | 238.94 → 9.82 MiB | 308.47 → 275.33 MiB |

Compare within this table. The observer and scheduling changed between
runs. The heap estimates come from `GC.GetTotalMemory(false)`. The
post-collection PSS sample follows immediately. It does not establish
how long the pages stay or whether later requests reuse them. The host
does not deliberately retain request data beyond the handler.

Across the two builds, 1,024 uploads passed byte checks, 128 extra
uploads got 503 and all 128 health probes succeeded. The slowest
refusal took 116.49 ms from starting a connection through EOF.
It completed with every handler still held. This demonstrates progress
without waiting for credit, with no upper latency guarantee. Neither
run reported quota throttling.

## What did the server actually do?

Each process receives four waves of eight uploads. We use the .NET 11
[buffered public API](Program.cs) on loopback with the default 128
connection slots. The large profile keeps the default 16 MiB limit
and 128 MiB shared budget. The smaller one sets 1 MiB and 8 MiB.
The driver warms the body-free path before measuring a first upload.

1. Send each request head and wait for the complete 100 response before
   starting another. Read the public [budget](../../../../src/csharp/RequestBodyBudget.cs)
   after each grant. All eight heads arrive before any body bytes.
2. Interleave eight distinct bodies in 64 KiB writes. For chunked,
   each write includes the chunk framing. The host validates every
   byte and holds the eight handlers at a common gate.
3. Ask for one more byte with Expect. Check the final 503, zero
   content and EOF. A separate health GET must return 200 and `ok`
   at zero available credit. The driver cannot release any handler
   until both probes have finished.
4. Release all handlers, check all eight replies and EOFs, then wait
   for the full budget. Check that all connections drain and sample
   again after one second of quiet. Gracefully stop after wave four.

The [Vigil scenario](../../../../spec/vigil/body_credit.vigil)
checks the admission sequence, every debit, the overload and health
responses, and the net return. All four mutants fail at both sizes.
The ticks only order observations. We cannot rule out an intervening
change between samples. The [separate write test](../idle/session/after_fields/vigil/)
checks ownership through the last transport write.

[Lean](Credit.lean) proves conservation for a list of equal debits of
any length and checks the observed balances. It also gives two possible
states with equal free credit and different retained bytes. This is
why the [allocator model](../../../../vigil/models/credit.vigil)
cannot tell us how long this process keeps its pages.

## Reproduce

Use the repository toolchains on Linux x64 with a four-CPU quota.
The driver runs on CPU 4 and the server on CPUs 0 and 1. This run
used SDK 11.0.101, server GC and the locked loopback fallback.
The [driver](capture.py) checks exact responses and the server's
socket table. Run the two captures sequentially without competing jobs.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/credit
m=bench.deployment.footprint.credit
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
python -B -m "$m.report" --diagnostic

out=$(mktemp -d)
dotnet build "$d/Credit.csproj" -c Release --disable-build-servers
bash "$d/diagnostic.sh" "$out/diagnostic"
taskset -c 4 python -B -m "$m.capture" "$out/trials.jsonl"
taskset -c 4 python -B -m "$m.capture" "$out/lifetime.jsonl" --diagnostic "$out/diagnostic"
python -B -m "$m.report" "$out/trials.jsonl"
python -B -m "$m.report" "$out/lifetime.jsonl" --diagnostic --build "$out/diagnostic"
```
