# Does the buffered request cost persist after warmup?

The [first 16-request comparison](../README.md) saw higher buffered CPU after the cancellation check in all four groups, a median increase of 16.738 µs/request with ordinary .NET tiering. Only two increases exceeded the difference between identical launches. [#24](https://github.com/davidfowl/wirelab/issues/24) asks whether the effect persists.

**The buffered increase did not persist consistently.** In the extended run the change went from +15.943 µs/request in the first five trials to −0.127 in the last five. Two launches of identical code differed by a median 1.808 µs/request in that last window. Comparing each launch separately to Base even changes the sign (+0.734 and −0.838). The experiment gives no reason to relax the cancellation check and cannot establish a zero cost.

## Buffered CPU after the cancellation check

Each row compares the same builds within the same five-trial window. CPU changes and control gaps are in µs/request. **Higher** counts groups with an increase. **Above gap** counts groups where the increase exceeded that group's control gap. **JIT active** counts processes recording any compilation time or newly compiled methods during either handler's intervals.

| Run | Tiering | Trials | #19 change | Higher | Above gap | Control gap | JIT active |
|---|---|---|---:|---:|---:|---:|---:|
| Original | Default | 1–5 | +16.738 | 4/4 | 2/4 | 14.252 | Unmeasured |
| Longer | Default | 1–5 | −1.136 | 4/8 | 2/8 | 7.981 | 32/32 |
| Longer | Default | 11–15 | +0.146 | 4/8 | 1/8 | 8.128 | 31/32 |
| Longer | Off | 1–5 | +0.564 | 5/8 | 1/8 | 3.948 | 0/32 |
| Longer | Off | 11–15 | −0.035 | 4/8 | 1/8 | 1.612 | 0/32 |
| Extended | Default | 1–5 | +15.943 | 7/8 | 1/8 | 27.210 | 32/32 |
| Extended | Default | 6–10 | +5.938 | 5/8 | 4/8 | 7.068 | 32/32 |
| Extended | Default | 11–15 | −3.657 | 4/8 | 2/8 | 7.340 | 32/32 |
| Extended | Default | 16–20 | −1.697 | 3/8 | 0/8 | 3.392 | 32/32 |
| Extended | Default | 21–25 | +0.585 | 4/8 | 1/8 | 2.399 | 13/32 |
| Extended | Default | 26–30 | +2.386 | 6/8 | 3/8 | 2.828 | 0/32 |
| Extended | Default | 31–35 | +1.944 | 6/8 | 3/8 | 2.354 | 32/32 |
| Extended | Default | 36–40 | −0.127 | 3/8 | 2/8 | 1.808 | 0/32 |

### When is warmup over?

All 32 extended processes recorded zero compilation activity in trials 26–30. **Every one recorded activity again in trials 31–35.** Stopping at the first quiet window would have missed that. The final five intervals were quiet again. We cannot infer permanent steady state from any one window, or attribute a particular CPU change to compilation. The windows share processes.

In the extended run's final five trials per handler, the GC reported 80–81 generation-zero collections during buffered intervals and 0–1 during streaming intervals. Neither path recorded a generation-one or generation-two collection then. The median cumulative pause in the buffered intervals was 32.39 ms per process. The counters record when collections occurred. Other allocations in the same process could contribute to them.

Every sample retained the [earlier allocation pattern](../README.md#managed-bytes-per-request). Signal and Base allocated 66,395.5 managed bytes per buffered request and 739 per streamed request. Clock added one byte per request in both paths with 16 requests per connection.

### What about streaming and the clock?

In trials 36–40 the streaming CPU change after #19 was +0.386 µs/request and after #22 it was +0.469. The median gap between identical launches was 1.004. Three increases in each comparison exceeded their own group's gap.

An **exploratory** comparison taking the median of all 15 trials per process with tiering off found higher streaming CPU after #22 in eight of eight groups. Five increases exceeded the control gap. The median change was +1.265 µs/request and the median gap was 0.767. [#26](https://github.com/davidfowl/wirelab/issues/26) asks how this changes with the size of each application read. The [streaming reader](https://github.com/davidfowl/wirelab/blob/b0b11ad/src/csharp/Server.cs#L255-L263) samples time on both sides of the await. This comparison cannot isolate the cost of those samples.

## What stayed the same?

We reused the [three library revisions and benchmark](../README.md#what-changed-between-runs) from #21. One connection serves 16 fixed-length POSTs in sequence. Each handler validates all 64 KiB, then returns an empty 200. The transport checks the response before releasing the next request. All reads and writes finish inline. A buffered handler receives the whole body. A streaming handler reads into an existing 8 KiB array.

Each process warms up with 16 connections per handler, or 256 requests each. It then alternates which handler goes first. One trial for one handler covers 256 connections, 4,096 requests and 256 MiB. We changed the number of trials and added [counter snapshots](Interval.cs.in) outside the timed block. The same compiled harness runs against all library variants within each experiment.

| Run | Groups per tiering mode | Tiering | Trials per handler | Processes | Raw intervals |
|---|---:|---|---:|---:|---:|
| [Original reuse control](../samples.csv) | 4 | Default and off | 5 | 32 | 320 |
| [Longer run](samples.csv) | 8 | Default and off | 15 | 64 | 1,920 |
| [Extended run](extended.csv) | 8 | Default | 40 | 32 | 2,560 |

The original CSV also contains the one-request workload. Filter it to `batch=16`. We added the extended run after observing JIT activity in trials 11–15 of the longer run. We [chose the last five trials](https://github.com/davidfowl/wirelab/issues/24#issuecomment-8050537269) before starting that run. Every group is included. None of the comparisons uses a threshold to throw out slow trials.

### How to read the numbers

Each group runs four fresh processes sequentially in [balanced order](../run.py). Base comes before the cancellation change, Signal includes it, Repeat launches the identical Signal binary from the same path, and Clock adds the elapsed-time check. We divide process CPU ticks by 10 and then by 4,096 to get µs/request. Take the median of the five trials for a handler, separately in each process. Within each group calculate

- **#19** as the average of Signal and Repeat minus Base
- **#22** as Clock minus that same average
- **Control gap** as the absolute difference between Signal and Repeat

Positive changes mean more CPU. We report the median of eight within-group changes. The two comparisons share an estimate. The gap describes variability between two launches and carries no statistical guarantee.

The GC counts, total pause duration, JIT method count and compilation time cover the whole process. Each snapshot brackets the CPU and allocation measurements. Events between intervals can escape observation. Work on other threads may overlap the handler. Subtracting compilation or pause time from process CPU would mix different kinds of time. Allocations count only managed bytes on the calling thread. The probe does not measure socket throughput, tail latency or memory retained after a collection.

## Reproduce

Use a checkout with the [three pinned revisions](../run.py) available. This run used .NET SDK 11.0.101, runtime 11.0.1, Linux x86-64, AMD EPYC 9V74 and a four-CPU quota without pinning. Stop other benchmarks and builds. Each run builds its own harness. The driver checks matching application and runtime files and prints their hashes. Absolute build paths are embedded in the binaries, so compare hashes within a run.

```sh
source env.sh
bench=bench/csharp/request_cost/steady
work=$(mktemp -d)
python "$bench/measure.py" "$work/short"
python "$bench/measure.py" "$work/long" --extended
python "$bench/summarize.py" "$work/short/samples.csv"
python "$bench/summarize.py" "$work/long/samples.csv" --extended
```

To inspect the recorded results without rebuilding, run

```sh
bench=bench/csharp/request_cost/steady
python "$bench/summarize.py" "$bench/samples.csv"
python "$bench/summarize.py" "$bench/extended.csv" --extended
```

The [report](summarize.py) validates process order, handler alternation, trial counts and workload size. It shows every five-trial window, including separate comparisons against each Signal launch. For counters, it sums the five intervals per handler per process before reporting the median and range. All duration columns ending in `_ticks` use 100 ns units.
