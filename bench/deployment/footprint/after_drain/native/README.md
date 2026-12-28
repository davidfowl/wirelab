# Which sockets survive the next accept on Native AOT?

**The stock .NET 11 server kept the last socket served by each used
slot.** With eight slots that meant eight objects. With 1,024 slots
the same workload left 1,001. We checked the identity of each survivor
on Native AOT and JIT, including after graceful stop.

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Earlier JIT heap walk](../) · [Lean model](Slots.lean) ·
[Survival under ordinary traffic](natural/) ·
[Timing results](#what-did-the-change-cost) · [Reproduce](#reproduce)

## What would explain eight survivors?

A slot can accept another client once its previous connection ends.
Consider four accepts on three slots. The letters identify the sockets.

```text
                      A      B      C      D
slot 0                ·      B      B      B
slot 1                ·      ·      ·      D
slot 2                A      A      C      C
```

If each suspended accept remembers its previous result, we expect
B, C and D. A count of three would also fit A, B and D. The
[regression](test_report.py) swaps A for C and checks that the comparison
reports one missing peer and one unexpected peer.

[Slots.lean](Slots.lean) gives each peer a fresh ordinal at the start of
`Serve`. For any history of completed rearms on valid slot indices,
`census` and `count` prove the retaining model has one reference per
distinct visited slot. `distinct` proves two frames cannot name the same
peer. Both the slot limit and the number of accepts bound this count.
The `clear` model leaves no such references. This requires no fairness
assumption. The model makes no prediction about other GC roots.

## Does the model pick the right objects?

[The indexed probe](slots.patch) records a slot number and a weak
reference under one lock. A peer's ordinal is its position in that
recording, starting at zero for the setup PUT. Different slots can
run concurrently. Only the assignment order within a slot matters.

[The replay](indexed.py) feeds each actual slot sequence to Lean and
independently selects the last ordinal per slot in Python. It compares
their answer with a bit per weak target after collection. One process
per cell served 250 groups of four connections, two GETs per connection.
All 24,000 GETs passed. No client TCP socket remained established at
the drain samples.

| Slots | Last ordinals predicted on stock | Stock JIT and Native AOT | JIT with local cleared | Native AOT with local cleared |
| ---: | --- | --- | --- | --- |
| 8 | 993–1,000 | Exact match | 997 | None |
| 128 | 873–1,000 | Exact match | 1,000 | None |
| 1,024 | 0–1,000 | Exact match | 1,000 | None |

These are [observed assignments](indexed.jsonl). Different schedules
can visit different slots. In all three JIT experiments the single
remaining target on the changed build also survived graceful shutdown.
Stock JIT kept ordinal 1,000 after shutdown in each case. Neither native
build kept any. A managed socket can outlive its file descriptor.

**The evidence has two levels.** The [earlier ClrMD walk](../Previous.cs)
observed direct references in suspended JIT frames. Here the weak
handles identify survivors without identifying their owners. The
agreement with Lean leaves the compiler, runtime, instrumentation and
all other roots outside the proof. For that reason, we have not
treated these counts as direct frame marks for [Vigil](../../../../../vigil/models/previous_peer.vigil).

### What if we omit the slot recording?

In [48 separate launches](weak.jsonl) we recorded only weak references
and counts, reversing order for round two. Eight launches had no
traffic. The remaining 40 started with one PUT, collected with the
first group still connected and served another GET to every peer in
that group. All 80,000 GETs passed. The kernel socket counts bracket
each observation. Each sample follows two full collections.

| Slots | Clients × groups | Stock survivors on both runtimes | Changed JIT | Changed Native AOT |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 4 × 1 | 5 | 1 | 0 |
| 1,024 | 4 × 1 | 5 | 0–1 | 0 |
| 8 | 4 × 250 | 8 | 1 | 0 |
| 1,024 | 4 × 250 | 1,001 | 1 | 0 |
| 1,024 | 1,000 × 1 | 1,001 | 1 | 0 |

With 1,024 slots and 1,000 clients in one group the native managed
estimate after drain fell by 492,472 and 469,376 bytes. At eight slots
and 250 groups of four it fell by only 3,384 and 12,040 bytes.
The weak handles themselves cost memory. Compare the ordinary processes
below for physical memory. A smaller slot budget also changes how many
clients can be admitted at once.

## What did the change cost?

**Keep the current library.** [The one-line change](../clear.patch)
reduced resident memory consistently for fresh connections. All three
median CPU changes missed the no-increase target. The timings come
from [54 ordinary Native AOT launches](timing.jsonl) with no weak
references, diagnostic commands or forced collections.

The [same schedule as JIT](../#should-we-ship-the-change) rotates all
six orders of stock, changed and an identical stock repeat. Compare
the changed build to the mean of its two controls within each round.
These are medians of the six changes. PSS measures the process share
of resident pages, excluding kernel socket buffers.

| Clients | Server CPU | Client p99 | PSS with peers | PSS after drain | Lower PSS than both controls at both samples |
| --- | ---: | ---: | ---: | ---: | ---: |
| 4 persistent | +5.16% | +3.03% | −0.94% | −0.94% | 3/6 |
| 1,000 persistent | +4.44% | +15.76% | −1.08% | −1.94% | 1/6 |
| 4 fresh | +5.48% | +12.91% | −17.49% | −17.47% | 6/6 |

The driver verified 7,092,000 GETs including 1,512,000 measured GETs.
Four senders requested three-byte replies. Client p99 starts at the
write and includes response validation. This closed-loop workload
does not measure scheduled latency. The first PSS reading is at the
last client barrier. The second is at least 250 ms after the client
exits and the server returns to zero peers. No GC was requested.

Each cell shows medians in stock / changed / repeat order.

| Clients | CPU µs/GET | GET/s | p99 µs | Drained PSS MiB |
| --- | ---: | ---: | ---: | ---: |
| 4 persistent | 9.21 / 9.81 / 8.54 | 88,020 / 83,802 / 99,904 | 200 / 183 / 167 | 8.41 / 8.37 / 8.47 |
| 1,000 persistent | 11.33 / 11.81 / 11.64 | 69,682 / 67,441 / 71,395 | 204 / 214 / 185 | 14.54 / 14.54 / 15.19 |
| 4 fresh | 87.15 / 101.85 / 93.08 | 12,402 / 10,586 / 11,973 | 872 / 1,194 / 859 | 21.72 / 18.04 / 21.86 |

The identical builds differed by up to 29.51% of their mean on CPU
with four persistent clients. These measurements leave the size and
direction of the underlying CPU effect uncertain. The JIT results
come from a different run. They do not establish a runtime ranking.

## Reproduce

Run from the repository root on Linux x64. We used .NET SDK 11.0.101,
runtime 11.0.1, runtime async, server GC, g++, Go 1.27.5 and Lean 4.19.0.
Leave GC overrides unset. Choose four available CPUs. Use
`python tools/netns.py` for listener commands where available. This
host denied namespace creation, so we used the loopback port lock.
Finish timing before collecting diagnostic samples or running other tests.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
umask 077
ulimit -c 0
d=bench/deployment/footprint/after_drain/native
m=bench.deployment.footprint.after_drain.native

# Replay the committed samples and check the model.
python -B -m "$m.report"
python -B -m "$m.indexed"
python -B -m unittest "$m.test_report" bench.deployment.footprint.after_drain.test_report
lean -DwarningAsError=true "$d/Slots.lean"

# Collect new samples in a fresh directory.
work=$(mktemp -d)
root="$work/pair"
bash "$d/build.sh" "$root"
taskset -c 0-3 python -B -m "$m.timing" "$root"
taskset -c 0-3 python -B -m "$m.probe" "$root"
python -B -m "$m.report" "$root"
bash "$d/indexed.sh" "$root"
taskset -c 0-3 python -B -m "$m.indexed" --capture "$root/indexed"
python -B -m "$m.indexed" "$root/indexed"

# Reuse the consumer checks with their existing names.
mkdir "$root/checks"
ln -s ../stock "$root/checks/stock"
ln -s ../clear "$root/checks/scratch"
ln -s ../load "$root/checks/client"
python -B -m bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native.check "$root/checks"
python -B -m bench.deployment.footprint.idle.session.check "$root/checks"
```

[build.sh](build.sh) extracts [3623a499](https://github.com/davidfowl/wirelab/commit/3623a499)
to match the earlier study. The ordinary library inputs matched its
JIT builds. Each diagnostic build checks the Native AOT compiler's
library input against its JIT counterpart byte for byte. Run
[indexed.sh](indexed.sh) once per pair. It changes only temporary
sources and writes separate binaries. The [driver](timing.py) uses
`base`, `four` and `repeat` for stock, changed and stock again.
The consumer checks call the changed build `scratch`.

Both ordinary native builds passed 535 EOF cases and 45 field and
reuse GETs each. The changed build also passed the Early Hints,
socket watch, concurrent progress and four-slot control checks.
An initial wrapper returned a nonzero status despite printing the pass
lines. A direct rerun of both commands exited successfully.
An independent reviewer (`admission_gap_reviewer`) recomputed survivor
identities, request totals and paired changes from the archived rows
at [b2102dfa](https://github.com/davidfowl/wirelab/commit/b2102dfa).
That checks the analysis of these samples. A separate machine may
have different scheduling, memory use and CPU costs.
