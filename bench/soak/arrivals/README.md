[Mixed soak](../) / [Sustained load #9](https://github.com/davidfowl/wirelab/issues/9)

# What if the next request is due before the previous reply arrives?

**Every steady client made progress and all three trials failed.**
Across 1,800 scheduled requests the driver checked 1,686 replies,
saw three upload refusals and missed 111 start windows. A client
waiting for its reply cannot issue another request on its lane.
A driver scheduled late can also miss a window. We cannot separate
the two causes from the totals.

| Older soak adapter | Scheduled | Started | Checked | Refused | Skipped | Start lag p99, ms | Due to checked p99, ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| [C#](csharp.jsonl) | 600 | 523 | 520 | 3 | 77 | 94.9 | 341.4 |
| [Blood](blood.jsonl) | 600 | 584 | 584 | 0 | 16 | 76.7 | 166.6 |
| [Native Rattle](rattle.jsonl) | 600 | 582 | 582 | 0 | 18 | 88.5 | 148.1 |

Each driver [exited 1](status.txt) with one missed limit. No attempted
steady request failed its exchange checks. Each server returned all
32 MiB of upload credit. The load generator and server shared CPUs
0 and 1. These are short checks of the [driver](../paced.py) on
older [#440](https://github.com/davidfowl/wirelab/issues/440) programs
identified by [hash](SHA256SUMS). They cannot qualify RC4, establish
a steady memory level or rank servers. Codex reviewer `rc4_pair_audit`
independently reconciled all 60 lanes. Only the aggregate latency
percentiles were retained, so replay cannot recompute them.

## How does the schedule work?

At 200 requests per second across 20 clients, a new request is due every
5 ms. Each lane gets a turn every 100 ms. Its first request might take
199 ms. Then its second starts 99 ms late. If the first takes 200 ms,
the second expires and the third can start immediately. The last
window ends at the end of the period. No new attempt starts then.
Outstanding work can still finish. A ten-second driver timeout bounds
each steady exchange.

Each group of 20 scheduled requests has 14 small GETs, three downloads
and three uploads. The slot determines the work even if earlier slots
were skipped. Only these 20 lanes use fixed arrival times. Slow heads,
stalled readers, resets and bursts retain their [usual behavior](../#workload).
The clients wait for replies individually. This design bounds pending
work and makes unsent demand visible. It does not force a constant
rate of writes into the server.

Each period writes two records.

* `offers` counts only steady requests. Scheduled equals attempted plus
  skipped plus work left unattempted after a lane error. Attempted
  equals checked plus refused plus failed. Attempt starts before any
  connection setup. Start lag covers all attempts. Due-to-check covers
  successful replies of every steady size and includes start lag.
  Neither value measures server processing alone.
* `recovery` includes burst work in the service counters. Its p99
  covers only small GETs from actual start. Its errors include a
  missed schedule once per period, even if many windows expired.
  A period with no checked small GET records the offer counts and
  fails before computing a latency.

The last record gives the missed limit count after shutdown. Require
a successful exit, every expected period and a complete report. Keep
incomplete files. Refusals remain separate from errors and successes.

## Which start windows expired?

New records retain each lane's `turns`. A turn is
`[ordinal, outcome, decision_ns, finish_ns]`. Ordinals start at zero
across the whole period, so lane 1 has 1, 21, 41 and so on. Both
times are offsets from the common period start. The driver timestamps
the decision to start or skip. A checked, refused or failed attempt
also has a finish time. A skip has no finish. After failure every
remaining turn is unattempted with both times null.

At 200 offers/s the first three turns on lane 0 are due at 0, 100 and
200 ms. Suppose the first attempt finishes at 250 ms and the driver
next runs at 310 ms.

| Due | Expires | What the driver can establish |
|---:|---:|---|
| 100 ms | 200 ms | **Busy.** The previous attempt was still outstanding at expiry. Equality also counts as busy. |
| 200 ms | 300 ms | **Late.** The previous attempt had finished before expiry. The driver missed the remaining 50 ms. |

The [replay](../origin/replay.py) uses the actual window end for
the last turn. It counts an initial skip as late and keeps the last
attempt's finish through consecutive skips. Busy includes setup, waiting
for the driver to run again and checking the body. Neither label
identifies a server or scheduler fault. The 111 historical skips lack
individual timings and cannot be divided this way.

A [simulated driver window](../test_paced.py) at 200/s checked 5,997
of 6,000 offers. Replay counted both skips during a 300 ms exchange and
one late first start on another lane. [Controls](../origin/test_replay.py)
reject a changed percentile, a missing or reordered turn, overlapping
attempts and a refusal on a GET. This checks the records without
sending traffic. Retaining one record per offer costs driver memory
and time. Measure those costs on the separate driver before qualification.

## Reproduce

On 30 December 2026 [0b9117fb](https://github.com/davidfowl/wirelab/commit/0b9117fb0cf8007d8ba4984aa46fad0eeebe3d6e)
ran one three-second period per adapter on private Linux loopback,
Python 3.12.14 and .NET 11.0.1. The harness used the [existing
programs](SHA256SUMS) from another build directory. To use your own
[soak builds](../progress/#repeat), substitute their paths in the
usual checkout and record new hashes. Use a new output file for
each of `C#`, `Blood` and `Rattle`.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.soak.paced \
  "$server" --rate 200 --seconds 3 --periods 1 --output "$out"
```

[Deterministic tests](../test_paced.py) cover the 199/200 ms boundary,
lost offers, an empty period and refusal versus failure. The [Vigil
model](../../../spec/vigil/steady_arrivals.vigil) checks one lane's
first three slots at 1 ms resolution. Moving the due time or omitting
a skip breaks the model. It assumes no scheduling jitter and has no
connection to the observed builds.

```sh
python3 -B -m unittest bench.soak.test_paced
vigil/bin/vigil check spec/vigil/steady_arrivals.vigil
```
