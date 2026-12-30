[Overload experiments](../) / [Useful service](../../../spec/USEFUL-SERVICE.md) / [#444](https://github.com/davidfowl/wirelab/issues/444)

# How much service does pacing buy?

**Decision — keep fixed admission.** The alternative to closing an overloaded
connection was to hold its existing slot briefly before starting a GET.
That kept clients working, but fewer offers could be sent and checked.
The CPU-heavy handler still exceeded the trial CPU trigger. There is no
reason here to change the library defaults or to pick a new delay.

## What did we trade?

Each row covers 15 seconds, 72,000 scheduled GETs, eight client lanes.
Round two reversed the order. The entries show round one / round two.
p99 measures successful GETs from the scheduled instant through the
checked body, including connection setup. A dash means no successes.

| Work | Mode | 200/s | CPU cores | Peak RSS MiB | 200 p99 ms | Skipped | Fewest successes on one lane |
|---|---|---:|---:|---:|---:|---:|---:|
| Cheap | Fixed | 4,650 / 4,465 | 0.26 / 0.37 | 62.9 / 69.4 | 2.81 / 3.57 | 2,243 / 5,026 | 8,525 / 7,888 |
| Cheap | Adaptive | 0 / 0 | 0.59 / 0.70 | 59.5 / 60.0 | — / — | 4,429 / 18,519 | 0 / 0 |
| Cheap | Paced | 1,524 / 1,174 | 0.17 / 0.19 | 66.4 / 63.4 | 16.06 / 15.16 | 49,134 / 54,396 | 2,806 / 2,171 |
| Costly | Fixed | 4,632 / 4,431 | 1.78 / 1.95 | 83.8 / 73.4 | 4.01 / 5.32 | 2,523 / 5,539 | 8,522 / 8,169 |
| Costly | Adaptive | 0 / 0 | 0.68 / 0.66 | 59.7 / 59.4 | — / — | 8,248 / 8,055 | 0 / 0 |
| Costly | Paced | 676 / 703 | 0.47 / 0.41 | 69.6 / 68.9 | 22.15 / 17.96 | 61,857 / 61,455 | 1,204 / 1,295 |

[All phases](results/phases.csv) · [Every lane and sample](results/windows.csv) · [Queue, build and callback evidence](results/trials.json)

A skip means the lane was already a full scheduling interval late. It
never sent that request. The same eight clients can generate less traffic
when a server makes them wait. An apparent reduction in CPU can therefore
come at the cost of throughput. Serving more concurrent clients could
change both numbers, subject to the same eight server slots.

Across the four sustained phases per mode, fixed admission delivered
272,668 verified replies. Pacing delivered 61,158 and the closing policy
delivered zero. The corresponding reconnect counts were 285, 57 and
248,749. The second cheap fixed trial had one client timeout. It remains
a miss. Two sample pairs were invalidated in a fixed burst and two more
after resuming publication in a paced trial. No sustained phase had a gap
in the readings.

All four paced trials completed all 800 scheduled GETs after the demand
drop. They met the [stable recovery criterion](../#did-service-come-back)
in 601–607 ms, close to its 600 ms observation floor. Three of four
fixed trials and one of four closing trials met it within four seconds.
Even a routine connection close at the request quota interrupts the clean
window. This measures uninterrupted service on the wire. The CPU controller
may still be delaying work.

## Which client got a turn?

The load generator retains each lane's checked successes in every 200 ms
window. The `min_lane` column reports the least served lane across the
whole phase. `empty_windows` is the longest consecutive run of buckets
without success for any one lane. It includes skipped work. Responses
belong to the original scheduled offer. These counts cannot measure the
precise time between completions or establish FIFO ordering.

Two separate [queue checks](run.py) bracket each trial. First, without
readings, eight granted uploads hold every slot until the first owner sends
its final byte. A ninth GET must receive 200. After the load ends, the
driver repeats with CPU at 950 and memory at zero, supplied only after
the grants. All eight owners must finish. The service clock starts
before the first release attempt. The full clock includes setup and
the 200 ms hold. The injected reading must still be fresh after the
probe. This tests the controller separately from the CPU consumed during
the timed phase.

All 192 granted uploads across the 24 probes finished. With CPU held
high, each fixed waiter received 200 with a service upper bound of
1.386–1.849 ms. The paced waiters also received 200, with service bounds
of 9.665–14.093 ms and full waits of 210.119–214.565 ms. All four
closing-policy waiters received 503 within 1.997 ms of the release
attempt. None earned service credit.

During sustained traffic, the longest empty streak for one client reached
four 200 ms windows in both fixed and paced modes. The closing policy
left every lane empty for all 75 windows.

An independent reviewer reproduced these probes at
[13f6bed8](https://github.com/davidfowl/wirelab/commit/13f6bed8) in a separate
checkout with the same two DLLs. The reviewer also showed that checking
a counter alone admitted a fictitious 100 µs service time despite a
reported 8 ms delay. [Replay](report.py) now rejects that observation.

## How was the decision made?

* The [same host](csharp/Program.cs) uses fixed limits, the #443 combined
  CPU and memory policy (`adaptive`), or a memory gate with CPU pacing
  (`paced`). The GET always uses the same buffered endpoint. The
  [costly variant](csharp/Work.cs) performs 300,000 dependent integer
  operations and checks the result before returning the same two bytes.
  This is synthetic work. Compare modes within each cost.
* The [#443 schedule and sampling rules](../) are unchanged. A fresh
  process runs each trial. Every process has eight slots, an 8 MiB
  body budget and the same 200 millicore and 128 MiB thresholds. These
  controller inputs do not enforce CPU or RSS caps. The machine
  shared four CPUs. Linux x86-64, .NET 11.0.1, SDK 11.0.101 and Python 3.12.
* CPU pacing reads an independent snapshot at callback entry. The memory
  decision was already made at admission. The readings can straddle a
  publication. Counts of short and long waits describe decisions only.
  The [Vigil recording](../../../spec/vigil/traces/service.trace) uses
  controlled readings, unlike the two live load rounds. It checks eight
  client lanes in one observed order. Replaying the closing policy must
  fail the useful service rule.
* The cost of doing less work is acceptable only against an explicit
  deployment budget with a minimum useful rate and an acceptable tail.
  Reopen this choice if that requirement or the mechanism changes.
  These results apply to the .NET 11 example alone. They provide no
  performance or scheduling guarantee for Blood or native Rattle.

## Verify or repeat

From the repository root, with the project toolchains and Vigil built,
check the recorded results and proof, then the two live controls.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
lean -DwarningAsError=true lean/Service.lean
vigil/bin/vigil check spec/vigil/service.vigil
vigil/bin/vigil mutants spec/vigil/service.vigil
vigil/bin/vigil judge spec/vigil/service.vigil spec/vigil/traces/service.trace --unit ns
python -B -m bench.overload.service.report bench/overload/service/results
python -B -m unittest discover -s bench/overload -t .
dotnet build bench/overload/service/csharp -c Release --disable-build-servers
python tools/netns.py python -Bu -m bench.overload.service.observe
```

For a new build or a changed deployment question, collect a separate
recording. The reporter checks the trial order, build identity, matched
offers, pressure inputs, lane counts, callbacks, queue clocks and recovery.
It cannot recreate p99 from individual request latencies, which are
summarized in memory.

```sh
out=$(mktemp -d)
python tools/netns.py python -Bu -m bench.overload.service.run "$out/raw.jsonl"
python -B -m bench.overload.service.report "$out/results" --save "$out/raw.jsonl"
```
