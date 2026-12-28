# Can the stock server use a smaller Gen 0 budget?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8144042296) ·
[36 ordinary launches](three-confirm.jsonl) · [8 probes](three-probe.jsonl)

**The 3 MiB budget saved about 7 MiB after two rounds of replacement.**
It used less memory than both controls in all 12 rounds, with 1,000
connections open and again after all clients disconnected. It also
missed the whole-run CPU target at both sender widths. Keep the defaults.

| Senders | Runtime | Open group 1 MiB | Group 2 | Group 3 | Empty MiB | Whole CPU µs/GET | Scheduled p99 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | Stock | 12.80 | 16.49 | 23.01 | 23.06 | 18.73 | 25.01 |
| 4 | 3 MiB | 10.33 | 15.73 | 16.25 | 16.70 | 20.39 | 19.94 |
| 4 | Stock again | 12.80 | 16.55 | 23.10 | 23.12 | 20.95 | 23.62 |
| 1,000 | Stock | 12.89 | 16.58 | 23.15 | 23.15 | 20.52 | 23.86 |
| 1,000 | 3 MiB | 10.31 | 15.70 | 16.23 | 16.60 | 20.83 | 29.11 |
| 1,000 | Stock again | 12.88 | 16.58 | 23.07 | 23.07 | 18.13 | 26.17 |

These are medians across six launches. PSS measures the process share
of resident pages, excluding kernel socket memory. For a decision we
use **paired changes** within rounds. Bold values missed their target.

| Measure | 4 senders | 1,000 senders |
| --- | ---: | ---: |
| Final open PSS | −29.35% | −29.59% |
| Empty PSS | −27.65% | −28.03% |
| Whole CPU per GET | **+0.22%** | **+6.17%** |
| Final timed CPU per GET | −3.90% | **+2.10%** |
| Paced GET/s | +0.17% | +0.18% |
| Release p50 | **+1.17%** | −4.95% |
| Release p99 | −13.13% | **+10.86%** |
| Exchange p99 | −1.01% | **+14.56%** |
| Scheduled p99 | −13.66% | **+11.64%** |

Identical controls differed by as much as 30.72% on whole CPU and
77.54% on scheduled p99. A miss rules out adopting this setting on
these results. The trials cannot establish a precise CPU penalty.

## What did the last group hide?

With four senders the 3 MiB setting missed the 50 ms deadline on
7,129 GETs out of 288,000 timed across six launches. All those misses
came in the first two groups, even though the final scheduled p99
improved. The controls missed 973 and 3,069. With 1,000 senders the
counts were 3,790 versus 3,724 and 2,884. Final dispatch p99 rose
20.43% with 1,000 senders. Part of the observed delay preceded the
first write attempt. We cannot attribute all of it to the server.

The separate probe builds reported the requested 3,145,728 bytes
instead of 209,715,200. By the end of the three timed groups their
Gen 0 counts were 3, 7 and 10, versus 2, 3 and 4. They reached 11
versus 4 after the last release. Both recorded one Gen 1 and no Gen 2
collections. Allocations stayed close at 10.80–10.85 kB per connection
including 18 GETs and a share of setup and counter costs. The smaller
budget changed how often the GC ran. No collection was forced.

All 1,944,000 ordinary GETs passed validation, including 1,728,000
timed replies. No ordinary group recorded throttling. Both settings
passed the store checks, 535 EOF cases, 45 field and reuse GETs and
64 GETs with both shutdown orders. Including the probes, Lean
replayed 2,112 wave decisions and 132 miss counts. Vigil checked
1,980 adjacent pairs. These checks retain every observed deadline miss.

## What changed?

The [earlier 2 MiB setting](../#what-passed-the-first-comparison)
reduced empty PSS by 39.8% and missed timed CPU by 1.67%.
The [earlier 3 MiB trial](../../) also changed the application and
the library. This time the only change is a process environment variable.

```bash
DOTNET_GCGen0MaxBudget=0x300000
```

This is a budget for young-generation allocation. It cannot cap process
RSS. The application owner controls it. All ordinary runs execute the
same .NET 11 Native AOT binary. The driver and executable hashes match
the stock [release-window experiment](../../../after_drain/eof/native/).
The experimental EOF shortcut is absent. No library or GC default changed.

## What counts as a win?

Each round uses a fresh process per setting, with two copies of the
default as controls. We run the six permutations once per sender
width, alternating which width goes first. Each process serves three
successive groups of 1,000 new connections. After one warmup GET per
socket, the client schedules 16 waves of 1,000 GETs at 50 ms intervals.
It checks each 1 KiB response and a final GET on every original socket
before closing all sockets. The next group waits for zero peers.

Apply the [same decision](../#what-passed-the-first-comparison)
separately at each width. Final open PSS and PSS after at least 250 ms
empty must each beat both controls in every round. Other measures
compare against the mean of both controls within each round, then take
the median change across rounds. Timed CPU, whole CPU and latency may
not rise. Paced GET/s may not fall. GET/s includes scheduled gaps and
does not measure saturation. The final timed group supplies the open,
timed CPU, latency and rate readings. Whole CPU includes the full
54,000 GETs per process, connection setup, shutdown and sampling gaps.

The original four-sender case uses four serial streams of 250 requests
per wave. The other case assigns one sender to each socket. All senders
share CPU 4 with one Go execution slot. Server threads run on CPUs 0–3
under the same four-CPU quota. Dispatch timing includes waiting for a
previous request on the same sender. Exchange starts just before writing.
Scheduled latency starts at the original due time even when release is
late. Keep all three to distinguish sender delay from time in flight.

## Reproduce

Linux x64, .NET SDK 11.0.101, runtime 11.0.1 and Go 1.27.5, with Lean
and Blood available. Run from the repository root. Here the loopback
namespace launcher was unavailable and the tests used shared port locks.

```bash
set -e
source env.sh
d=bench/deployment/footprint/after_drain/eof/native
m=bench.deployment.footprint.budget26.factors.stock3
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"

umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
out=$(mktemp -d)
bash "$d/build.sh" "$out"
bash "$d/build.sh" "$out" probe
bash "$d/client.sh" "$out"
taskset -c 0-3 python -B -m "$m.capture" "$out" confirm
taskset -c 0-3 python -B -m "$m.capture" "$out" probe
python -B -m "$m.report" "$out"
taskset -c 0-3 python -B -m "$m.check" "$out"
```
