# Did the JIT reader’s CPU regression repeat?

[Timed trials](trials.jsonl) · [Idle checks](idle.jsonl) · [Report](report.py) · [Issue 296](https://github.com/davidfowl/wirelab/issues/296)

**The first group of connections still cost more CPU.** Over all three
groups, the .NET 11.0.1 zero-byte reader used 1.05% less server CPU than
the direct reader and passed both combined checks. Dropping just one
batch moves the total anywhere from −4.83% to +3.23%. Keep the reader
for the memory savings. The CPU question remains open.

The [same binaries on separate CPU pairs](separate/) reversed the
first-group result. The server saw two CPUs in that run. The pooled
CPU saving survived removing any one batch there.

## Where did the CPU go?

Each percentage compares shipping server CPU with the mean of two
direct reads of the same workload. Positive means more CPU. The last
column gives each batch equal weight. The other columns sum CPU first.

| Connection groups | Earlier total | First three batches | Reverse three | All six | Median paired change |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | +2.7% | +4.20% | −5.73% | −1.05% | −3.39% |
| First | +14.3% | +1.89% | +1.33% | +1.58% | +12.01% |
| Second and third | −8.3% | +5.85% | −12.01% | −3.15% | −5.71% |

Both halves put the shipping build in each launch position once.
The other two labels run the same binary. The sign change between
halves shows how much the result can vary. It cannot isolate the
effect of launch order.

All 5,184,000 timed GETs passed. CPU per GET uses totals. Throughput
and p99 columns show medians across 18 groups per row. The two direct
runs bracket shipping on release latency, while shipping has the
highest p99 from write to checked reply. No speed ranking follows.

| Reader | Server µs/GET | Client µs/GET | GET/s | Release p99 ms | Dispatch p99 ms | Exchange p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct | 21.72 | 16.04 | 91,093 | 24.84 | 8.05 | 15.26 |
| Shipping | 20.95 | 15.81 | 92,999 | 21.38 | 7.88 | 16.66 |
| Direct again | 20.62 | 15.79 | 96,244 | 19.91 | 8.30 | 14.68 |

## How much memory stayed resident?

Median process proportional set size (PSS) in MiB. The first three
columns come from 36,000 separate idle checks across 18 fresh
processes. The last two come from the timed runs with 1,000 clients
and again one second after they disconnected.

| Reader | Ready | Before first GET | Between GETs | Last reply | After close |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 33.29 | 47.83 | 60.08 | 99.29 | 101.30 |
| Shipping | 33.32 | 44.75 | 46.74 | 81.19 | 82.16 |
| Direct again | 33.28 | 58.68 | 70.37 | 99.24 | 99.97 |

At the end of the third group, shipping occupied less memory than
both controls in every batch. Returning buffers to the pool lets
other requests reuse them. The process can retain those pages after
close. The [Native AOT comparison](../) used paced 1 KiB replies
and still missed the open-connection memory target against nginx.

## What did we repeat?

The [original experiment](../../../../heap/sustained/) served three
successive groups of 1,000 connections per .NET process. This repeat
keeps that sequence, including the seed PUT and its two replacements.
The same [Go client](../../../../../scale/active/main.go) warms each
connection once, then runs 96 waves of 1,000 GETs on those sockets.
It checks every three-byte reply before starting the next wave. No
retries, redials or fixed release targets. Each active process served
288,000 timed GETs. The quiet launches checked two GETs per connection
separately.

- Both builds come from [2f56e30b](https://github.com/davidfowl/wirelab/commit/2f56e30bf7b2ad4cc33511fbcb2a7696146351e3).
  The direct control skips the empty read and associated buffer return
  on the Linux watcher. Unlike the historical baseline it keeps the
  current lazy rental code. In the raw data `stock` and `repeat` are
  the same direct build. `lazy` is the shipping library.
- Each build runs first, second and third in the original three orders.
  The next three reverse each order. The same process remains alive
  between cohorts. The driver and server share CPUs 0–4 under a four-CPU
  quota. Release p99 includes dispatch. Exchange p99 starts when the
  client initiates its write and includes checking the response.
  Percentiles of different intervals cannot be added.
- The [optional client clock](../../../../../scale/active/run.py)
  measures the Go process separately, just outside the server CPU
  interval. Both cover the go signal through the driver's done signal.
  This includes work during measurement such as compilation and
  collection. Connection setup, warmup, transfer of the full trace
  to the parent and closing the connections are outside that window.
  Whether JIT compilation caused the first-cohort difference is unknown.
- [The recorded builds](builds.json) have identical app host, store,
  runtime settings, dependency metadata and driver. Only Http11.dll
  differs. The live replay [checks the compiled branches](../input.py)
  through the normal read. It assumes successful awaits. It cannot
  prove the instructions the JIT eventually executes.

## How to check the result

[Lean](../../../conserve/Gates.lean) checks the paired CPU decision
using the six exact ratios of shipping CPU to the mean of the two
controls. It also checks whether PSS after the last selected cohort
was strictly lower than both controls in every batch. The combined
CPU test requires both the median ratio and the ratio of totals to
be at most one. [These can disagree](../Cost.lean). The report shows
the first and later cohorts separately even when the combined check
passes.

[Vigil](../../../../../../spec/vigil/unpaced.vigil) checks the actual
release times and the last checked reply in each wave. They come from
one client clock. The replay preserves program order for equal times.
A release one nanosecond early must fail. This establishes an ordering
of observations. The client cannot distinguish [serial and parallel
handlers](../../../../../scale/active/Overlap.lean) from that alone.

Replay from the repository root. Add `--require-cpu` to fail on a
combined CPU miss. It does not decide the memory or latency goals.

```bash
set -e
source env.sh
d=bench/deployment/footprint/idle/prompt/jit
m=bench.deployment.footprint.idle.prompt.jit
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/unpaced.vigil
python -B -m unittest "$m.test_report" bench.scale.active.test_active bench.deployment.heap.sustained.test_sustained
python -B -m bench.deployment.heap.sustained.report
python -B -m "$m.report" --require-cpu
```

For a new run, use Linux x64 with the pinned tools, SDK 11.0.101,
server GC, default tiering and no processor-count overrides.
Use a network namespace where available. This run used ephemeral
loopback ports. The live replay checks the new build identities
against the files on disk.

```bash
unset DOTNET_PROCESSOR_COUNT GOMAXPROCS
out=$(mktemp -d)
bash "$d/build.sh" "$out"
dotnet build verification/inspect -c Release --disable-build-servers
taskset -c 0-4 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
```
