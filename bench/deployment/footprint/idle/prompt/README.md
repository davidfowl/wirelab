# Does returning buffers still cost CPU on the next GET?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8147966414) · [Measurements](trials.jsonl) · [Replay](report.py) · [Native controls](check.py)

**On this Native AOT workload, the zero-byte reader reduced paced
server CPU by 16.8% and end memory by 69.0%.** These are medians
of changes against the mean of two identical direct-read controls
in each of six batches. Keep the shipping reader. The memory target
against four-worker nginx remains open.

## What did each process cost?


| Reader | Ready MiB | 1,000 open MiB | After drain MiB | Server µs/GET | With setup µs/GET | Client µs/GET |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct | 4.61 | 54.77 | 55.76 | 15.33 | 18.07 | 17.86 |
| Shipping | 4.61 | 15.87 | 15.93 | 12.97 | 14.80 | 17.73 |
| Direct again | 4.59 | 50.48 | 51.38 | 16.45 | 18.38 | 18.26 |
| nginx ×4 | 8.16 | 8.75 | 8.76 | 19.23 | 19.58 | 22.63 |

Memory is median Linux PSS. The median two seconds into the pause
with all peers open matched the last-reply value in every row. After
drain we waited another two seconds. The shipping server used less
memory than nginx before traffic in all six batches and more at every
subsequent checkpoint. The median paired gap at the last timed reply
was 7.12 MiB. Of the measured categories, anonymous pages accounted
for the largest difference (5.54 MiB median), followed by file-backed
pages (1.59 MiB). Medians of components need not sum to the total.

CPU columns use total CPU divided by total GETs. Compared with the
mean of control totals, paced CPU fell **18.35%**, and CPU including
setup and drain fell **18.82%**. Shipping beat both controls on paced
CPU in five batches and their mean in all six. The identical controls
differed by up to 17.13% of their mean.

Four separate probe launches measured 411–412 B of managed allocation
per timed GET on shipping and 409–411 B on direct. After collection
with clients connected the managed heap was 3.07–3.08 MiB on shipping
versus 18.60–18.61 MiB on direct. The savings were in retained storage.
These probes cannot identify all the anonymous pages in the ordinary
processes. No ordinary run requested a collection.

## Did requests get faster?

| Reader | GET/s | Dispatch p99 ms | Exchange p99 ms | Scheduled p99 ms | Late waves / 576 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 20,137 | 18.48 | 19.03 | 48.60 | 11 |
| Shipping | 20,135 | 44.10 | 24.89 | 87.02 | 17 |
| Direct again | 20,135 | 35.85 | 33.21 | 103.33 | 30 |
| nginx ×4 | 20,115 | 38.79 | 31.59 | 127.10 | 38 |

No clear latency win. Each time is a median of six launch percentiles.
Dispatch starts at wave release and ends when the client begins its
write. Exchange starts at the write and includes reply validation.
Scheduled latency starts at the original target. Percentiles do not
add. Six of the 17 shipping misses had a release-to-finish time within
50 ms. The driver released those waves too late to fit the original
window. Offered load was fixed at 20,000 GET/s with 95 gaps for 96
waves. These results cannot rank maximum throughput.

## What connects the measurements to the code?

The [input check](input.py) matches the measured managed libraries by
digest. It checks the transport branches, incomplete-task branch, empty
read, discarded count and subsequent read in the normal path of
`Wire.Fill`. Swapping the builds or redirecting the branch that skips
release on immediate completion failed the check. This assumes valid
slot and token selection and successful awaits. It leaves cancellation,
the window getter and Native AOT code generation outside the check.
Both [native executables](check.py) passed 535 EOF cases and 45 field
and reuse GETs each.

All 2,744,000 GETs passed, including the four probe launches.
There were no reported quota throttles. Lean agreed with all 2,688
wave decisions and Vigil with all 2,660 adjacent pairs.

## What changed in the comparison?

The [shipping library](https://github.com/davidfowl/wirelab/blob/d406fc8e8695ca3d8b71b93bf72cc7c816d832a0/src/csharp/Wire.cs#L60-L114)
can start an empty read between requests when no buffered suffix remains.
If the operation suspends, it returns input, split-line and response
storage to the pool. It must still read a positive window to distinguish
data from EOF. An immediately completed wait can keep its leases.

In a [temporary control](build.sh), only the Linux watcher skips that
block. It goes straight to a positive receive. This measures the combined
cost of readiness, renting, returning, clearing and retaining buffers.
It cannot isolate one system call. The two controls are hard links to
one native file. The portable socket branch stays in both builds.

The [Native AOT size comparison](size/) keeps both readers identical.
A smaller executable still missed the open-connection memory target.

The [JIT repeat](jit/) uses the original unpaced three-cohort workload,
with the current reader and both directions of launch order.

The [older JIT run](../../../heap/sustained/) recorded **+2.7% total
server CPU** and **+14.3% in the first cohort**. That run used three
cohorts, smaller replies and a different arrival pattern. Keep its
regression visible. Neither run measures all deployments. The
[previous wait census](../duration/) also found two nonempty waits
among 10,000 stock sockets after the first GET. Process memory alone
cannot establish that every idle lease returned.

## How to read the checks

- [Lean](../../conserve/Gates.lean) recomputes the six-round decisions.
  Per round divide shipping CPU by the mean of the two direct controls.
  The median must be at most one. PSS must be strictly below **both**
  controls in every round. The two pairs are paced CPU with last-reply
  PSS and whole-group CPU with post-drain PSS.
- [Cost.lean](Cost.lean) shows why we also report total CPU. With
  controls at 100 units each, four rounds at 99 and two at 104 pass
  the median test while costing 604 units against 600. Reversing the
  changes fails the median even though the total falls. Swapping the
  controls preserves the ratio.
- [Vigil](../../../../../spec/vigil/pacing.vigil) checks adjacent
  wave boundaries against a fixed 50 ms grid. [Lean](../../first_fill/paced/Waves.lean)
  also checks each late decision. A successful replay includes the
  measured misses. Waiting for the preceding wave can consume the next
  wave's time before any request starts. The archive preserves wave
  times and latency summaries, so individual client timings cannot
  be reconstructed.
- [The driver](../../first_fill/writer/growth/body.patch) verifies
  every byte of each 1 KiB response and never replaces a peer. One
  process group handles 1,000 warmup GETs, 96,000 paced GETs and 1,000
  final GETs after at least two seconds of quiet. Whole-group CPU
  includes setup and drain across 98,000 GETs. It excludes host startup
  and the seed PUT. PSS excludes kernel socket memory.
- The four-worker nginx 1.31.12 reference uses a file and sendfile.
  The C# application reads memory and allows 1,024 connections.
  nginx runs before or after each permutation of the three C# launches,
  alternating by batch. The controller sums CPU and PSS for the master
  and all four workers. The nginx comparison includes these application
  and runtime differences.

## Reproduce

Run from the repository root. Replay first without a server. The
optional `--require-targets` exits 1 if a paired or total CPU check,
a paired memory check or either nginx memory target misses. It does
not certify throughput or tail latency.

```bash
set -e
source env.sh
p=bench/deployment/footprint/idle/prompt
m=bench.deployment.footprint.idle.prompt
bash scripts/ci/vigil.sh
python -B -m unittest "$m.test_report"
python -B -m "$m.report"

tmp=$(mktemp -d)
g=bench/deployment/footprint/conserve/Gates
mkdir -p "$tmp/$(dirname "$g")"
lean -DwarningAsError=true -o "$tmp/$g.olean" "$g.lean"
LEAN_PATH="$tmp" lean -DwarningAsError=true "$p/Cost.lean"
```

For fresh captures use Linux x64 with the pinned tools and nginx source.
Use a private network namespace where available. These trials used the
harness port lock on loopback. CPUs 0–3 served requests and CPU 4 ran
the Go driver under a shared four-CPU quota. The Native AOT applications
used SDK 11.0.101 and server GC. We reused the exact nginx executable
from the [paced comparison](../../budget26/paced/). Build paths can
change binary hashes. The local report hashes the freshly built files.
Archive replay also compares every recorded digest to the [pinned
manifest](report.py). The first replay accepted a changed driver digest
because individual rows identify only server executables. The regression
test now substitutes the driver and both managed inputs in turn. The
pins detect accidental drift. They do not authenticate the capture.

```bash
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
bash "$p/build.sh" "$out"
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
dotnet build verification/inspect -c Release --disable-build-servers
taskset -c 0-3 python -B -m "$m.run" "$out"
python -B -m "$m.report" "$out"
python -B -m "$m.input" "$out"
python -B -m "$m.check" "$out"
```
