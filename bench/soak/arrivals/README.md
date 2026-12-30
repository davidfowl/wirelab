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
