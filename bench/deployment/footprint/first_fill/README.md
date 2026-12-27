# What does one fewer async call buy us?

**About 25% less allocation per GET. Keep the current C# server for now.**
Moving the first read into the connection loop cut process memory in
every paired round. At four senders it missed our CPU target. The
experimental build also lost three links to the C# proofs. A separate
[compiled comparison](checked/) now replays them for the pinned JIT
libraries with additional assumptions. The CPU result still stands.

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Ordinary runs](trials.jsonl) · [Allocation probes](probe.jsonl) ·
[Replay](report.py)

[A paced repeat with four-worker nginx](paced/) put the client on a
separate core. The memory saving repeated and the four-sender CPU gate
still failed. Half the missed wave deadlines were hidden by measuring
only from actual release.

## A request after an idle interval

The [earlier JIT heap walk](../idle/) found a 104-byte continuation for
`Fill` on each of 1,000 waiting sockets. The previous response had
finished. Wire had returned its buffers. It still needed to resume the
read and then return to `Session`. Does this cost us on every wakeup?

The [private edit](edit.py) puts the first wait directly in
[Session](https://github.com/davidfowl/wirelab/blob/caf0ee68/src/csharp/Server.cs#L740-L772).
It copies the [read, cancellation filter and cleanup](https://github.com/davidfowl/wirelab/blob/caf0ee68/src/csharp/Wire.cs#L60-L117)
from the pinned source. Both versions use runtime async, the same head
deadline, zero-byte readiness and the same pool. A buffered successor
skips the read and continues to the request line. An inlined return
there would end the session. The optional empty line still uses a
second call to Fill so that EOF at that point remains an idle close.

Kestrel's [receive loop](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L144-L158)
also lets the socket wait before renting. Its [mock reader test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/RequestTests.cs#L79-L107)
covers a different layer. We reused the [source comparison](../../../csharp/first_window/)
and tested actual sockets here. No upstream execution in this experiment.

## Where did the bytes go?

The eight Native AOT probes counted total allocated bytes across
96,000 GETs per launch without forcing collection. Each pair ran
in both orders. These are process-wide deltas, including background work.
They cannot identify a particular AOT object or tell us what stayed live.

| Senders | Stock B/GET | Inline B/GET | Stock / inline gen 0 collections |
| ---: | ---: | ---: | ---: |
| 4 | 410.57, 411.06 | 304.74, 305.62 | 5 / 4, 5 / 4 |
| 1,000 | 412.71, 413.75 | 309.98, 311.96 | 5 / 4, 5 / 5 |

**3,456,000 measured GETs** in 36 separate uninstrumented launches.
Each row below shows medians of six launches. Repeat starts a new
process from the stock file. PSS is proportional set size, excluding
kernel socket buffers. All three use Native AOT and server GC defaults.

| Senders | Build | Warm → end MiB | Server / client CPU µs/GET | GET/s | Dispatch / exchange / release p99 ms |
| ---: | --- | ---: | ---: | ---: | ---: |
| 4 | Stock | 8.23 → 15.06 | 14.26 / 18.96 | 56,111 | 31.51 / 0.39 / 31.61 |
| 4 | Inline | 8.24 → 14.45 | 14.38 / 20.19 | 54,369 | 35.83 / 0.41 / 35.93 |
| 4 | Repeat | 8.24 → 15.08 | 13.45 / 16.80 | 61,302 | 27.34 / 0.30 / 27.43 |
| 1,000 | Stock | 8.23 → 16.48 | 14.03 / 16.64 | 90,452 | 8.07 / 12.82 / 17.34 |
| 1,000 | Inline | 8.24 → 14.61 | 14.28 / 17.43 | 88,864 | 9.52 / 14.04 / 17.92 |
| 1,000 | Repeat | 8.25 → 18.10 | 14.53 / 16.95 | 88,983 | 9.54 / 15.37 / 19.28 |

Each wave releases 1,000 requests on 1,000 persistent sockets. Four
senders take 250 turns each. With 1,000 senders each takes one turn.
Dispatch includes client queuing until write start. Exchange ends on
the checked reply. Release covers both intervals. Their p99s need
not describe the same GET. A final GET on each original socket
checks reuse after the end sample.

[Before timing](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8125728250)
we kept the [previous decision rule](../conserve/#why-launch-the-default-twice).
Run every permutation once per sender count. Compare inline with
the mean of both controls **within** each round, then take the median.
Require end PSS below both controls every time and median paired
server CPU no higher at either sender count.

| Senders | End PSS | Below both | Server CPU | Release p99 |
| ---: | ---: | ---: | ---: | ---: |
| 4 | −3.99% | 6/6 | +3.25% | +28.64% |
| 1,000 | −15.70% | 6/6 | −2.13% | −11.67% |

The largest gap between two stock CPU readings was 37.27% of their
mean. The failed CPU threshold stands. Timing is too noisy to attribute
a speed change to this edit. The next useful test is to isolate the
driver on separate cores and repeat both builds with a fixed request
rate. No new nginx comparison or live traffic here.

## Which checks survived?

* Both [ordinary AOT hosts](native.py) passed split and pipelined
  reuse, 100 Continue, trailers, field and length checks, replacement
  and 16 Lean-generated store histories. Lean rejected keeping the old
  value after a replacement.
* Each [JIT library](check.py) passed 13 scripted schedules and 49
  progress requests including 16 held handlers and a queued handover.
  Limiting slots to four stalled both builds at 4/16. Removing the
  retry after the empty line turned idle EOF into 400 in both.
* On a [traced inline build](leases.py), default and portable sockets
  each returned all five rentals over three idle waits. Both caught
  skipping the clear request. This check uses the checkout's C# source.
* [Extraction](extract.py) passed all four checks on stock. Inline
  retained the request-line caller check. The first wait flag became
  false, the EOF extractor saw an extra cancellation filter and the
  head graph rejected a direct call to Arrive. The [follow-up](checked/)
  checks the inlined region and its exits before folding it into one
  Fill operation. The original checks still reject the edited build.
* [Lean](../conserve/Gates.lean) and Python agreed on both decisions
  from the recorded integers. That checks arithmetic assuming correct
  counters and pairing. It proves no performance property of the server.

Codex reviewer `admission_gap_reviewer` independently replayed
9aefafd1, checked the arithmetic from JSON and found that a copy of
the first run relabelled as the repeat still passed. The new regression
failed on that version. Replay now rejects duplicate wave timing
sequences across all 44 launches. All recorded sequences are distinct.
This catches a copied observation, but cannot reconstruct the original
per-request timestamps from the published summaries. Only 77 of 576
inline waves with 1,000 senders reached 1,000 overlapping waits for a
reply. Process snapshots cannot establish peak usage.

## Repeat

Use this checkout for replay and retain caf0ee68 for
the archived source. Linux 6.18.64 x64, AMD EPYC 9V74, four shared CPUs
of quota, SDK 11.0.101, runtime 11.0.1, Go 1.27.5 and Lean 4.19.0.
For a recount, run the first block only.

```bash
set -e
source env.sh
m=bench.deployment.footprint.first_fill
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```

```bash
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
bash bench/deployment/footprint/first_fill/build.sh "$out" "$(mktemp -d)"
python -B -m "$m.check" "$out"
python -B -m "$m.leases"
python -B -m "$m.native" "$out"
taskset -c 0-3 python -B -m "$m.run" "$out" probe
taskset -c 0-3 python -B -m "$m.run" "$out" trials
python -B -m "$m.report" "$out"
dotnet build verification/inspect -c Release
# Expected to exit 1 with three BLOCKED lines for inline.
python -B -m "$m.extract" "$out"
```
