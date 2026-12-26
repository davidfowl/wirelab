# How many connections should one waiter displace?

[One earlier scan](../driver_retirement/) selected 15 connections for
one waiter. Twelve clients lost their next reply. Would stopping at one
selection help? In [#210](https://github.com/davidfowl/wirelab/issues/210)
we tried both policies on .NET 11, with fresh processes for each launch.

**Keep the current limit for now.** Selecting one saved 15 silent peers
per isolated arrival. In a burst, 29 of 64 clients waited at least one
second just to reach server acceptance. The busy runs saw too few
selections to establish whether the change would prevent lost replies.
[Busy-client progress](https://github.com/davidfowl/wirelab/issues/4)
remains open.

## Where did the waiter spend its time?

All 128 slots held silent peers. We connected the last one separately,
waited 600 ms, then sent either one GET or 16 GETs. For a burst, each
client also sent the first byte of its next GET. This kept its slot
busy while others waited. We held the sockets open and verified
complete replies in readiness order. Each row combines four launches.

| Policy | Arrivals per launch | Peers closed per launch | Positive polls | Median accept | Median verified | Slowest verified | Verified ≥1 s |
|---|---:|---:|---|---:|---:|---:|---:|
| Stock | 1 | 16 | 1 each | 19 ms | 54 ms | 89 ms | 0/4 |
| Single | 1 | 1 | 1 each | 36 ms | 89 ms | 142 ms | 0/4 |
| Stock | 16 | 16 | 1 each | 65 ms | 95 ms | 320 ms | 0/64 |
| Single | 16 | 16 | 16, 16, 16, 17 | 953 ms | 955 ms | 1,887 ms | 29/64 |

Each clock starts just before that client's connect. The
[server marker](../busy_probe.py) records acceptance by the worker.
The last column measures through client verification. All 29 slow
replies had **already crossed one second by acceptance**. All burst
sends returned before the first positive poll in their launch. These
observations cannot date the arrival of bytes at the server.

Every waiter verified a reply. No original connection closed early.
After settling, all 1,852 remaining original clients also verified a
GET, including the youngest in each launch. The [original target](../../../library/idle_slots.py)
of strictly under one second applies to an isolated arrival at a
silent listener. The burst comparison uses that line for context.
[Idle data](idle.json) records each accepted slot, poll, retirement,
release and completion. In the isolated launches, stock used slots
1, 1, 1 and 0. Single used 2, 1, 2 and 1.

## Why did one burst need a seventeenth poll?

The [C# watcher](../../../../src/csharp/IdleSlots.cs) can tell that
someone is queued. It cannot count the queue. Stock permits one eighth
of the eligible population, rounded down and clamped to 1–32.
[The experiment](run.py) changes only that budget to one in a disposable
copy. Both keep the 32-candidate search, 100-tick floor, readable skips,
cursor and worker rechecks. These are [local choices under RFC 9112 §9.5](../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot).

[Lean](Policy.lean) models successful scans. Start full, with eligible
silent peers and an already waiting queue. Every selected peer leaves
and every available vacancy fills from that queue before the next scan.
Admitted clients stay ineligible. Under those assumptions, after
`p` scans both policies admit at least the minimum of `p`, the initial
queue and capacity. Single displaces exactly that many. With 128 peers,
stock displaces 16 on the first scan even if there is only one waiter.

In the fourth single burst the second retirement was logged at 155.8 ms
after the first connection attempt. The next positive poll came at
265.4 ms, with release logged at 299.8 ms. That poll recorded no claim.
The model explains the 16 successful scans. It gives no bound on how
many timer ticks, positive polls or milliseconds they take. It also
assumes successful claims and does not verify the compiled watcher.

## What happened to busy clients?

Each arm ran [the earlier workload](../driver_retirement/) 16 times.
128 clients each sent an initial GET and 40 follow-ups with 30 ms
requested pauses before follow-ups 2–40. The split driver sends the
first byte ahead of the suffix. The waiter starts after a 200 ms delay.

| Policy | Attempted | Verified | Failed | Unattempted | Pauses ≥100 ms | Waiter verified | Waiter ≥1 s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Stock | 83,968 | 83,968 | 0 | 0 | 129 | 16/16 | 15 |
| Single | 83,968 | 83,968 | 0 | 0 | 256 | 16/16 | 14 |

All 32 launches confirmed queue pressure. In the first whole-request
threaded stock run, client 33 sent follow-up 13. Its worker read
bytes before candidate selection and resumed afterwards. It verified
another reply on slot 34. The waiter took slot 33. That was the only
selection across both arms. [Busy data](busy.json) includes each
waiter's slot, timing, pause and reply percentiles. Neither these zero
loss counts nor the difference in long client pauses resolves the
[23 earlier losses](../driver_retirement/).

## What did each process cost?

Medians of four launches per cell. Each pair is **client / server**.
CPU covers the measured workload, including observation. Peak RSS
includes startup and client trace recording. Managed allocation covers
the server including instrumentation. The isolated candidate had 15
more original clients to verify. Times and costs include different
amounts of work when the number of surviving clients differs.

| Workload | Policy | CPU ms | Peak RSS MiB | Managed bytes |
|---|---|---:|---:|---:|
| Silent, 1 | Stock | 31 / 355 | 22.0 / 41.3 | 2,787,860 |
| Silent, 1 | Single | 36 / 360 | 22.0 / 40.7 | 2,902,292 |
| Silent, 16 | Stock | 68 / 445 | 22.1 / 41.6 | 3,218,516 |
| Silent, 16 | Single | 54 / 1,003 | 22.1 / 45.1 | 3,135,416 |
| Whole, threads | Stock | 1,025 / 1,173 | 25.9 / 49.2 | 11,342,584 |
| Whole, threads | Single | 995 / 1,237 | 25.9 / 49.1 | 11,245,676 |
| Split, threads | Stock | 947 / 1,121 | 26.0 / 47.8 | 9,628,668 |
| Split, threads | Single | 1,096 / 1,305 | 26.1 / 47.7 | 9,610,592 |
| Whole, event loop | Stock | 918 / 1,102 | 24.8 / 49.6 | 11,539,060 |
| Whole, event loop | Single | 934 / 1,011 | 24.8 / 49.1 | 11,509,592 |
| Split, event loop | Stock | 1,075 / 1,199 | 25.0 / 47.6 | 9,668,632 |
| Split, event loop | Single | 1,104 / 1,185 | 25.1 / 47.9 | 9,552,304 |

## Reproduce on Linux

The captures used server source at d17bc96, the harness in eec95d8,
Python 3.12.14, .NET SDK 11.0.101 and a shared monotonic clock. Run
from the repository root with the project toolchains.

```bash
source env.sh
d=tests/server/admission/batch_limit
m=tests.server.admission.batch_limit
lean "$d/Policy.lean"
python -B -m unittest "$m.test_idle" "$m.test_report" tests.server.admission.driver_retirement.test_{loss,order,report,survivors}
for kind in busy idle; do
  python -B -m "$m.report" "$kind" "$d/$kind.json"
done
```

To take new measurements, choose two available CPUs. Run sequentially
with exclusive use of the example port and a fresh folder outside Git.

```bash
export DOTNET_PROCESSOR_COUNT=2
out=$(mktemp -d)
for kind in busy idle; do
  python -B -m "$m.run" "$kind" --keep "$out/$kind" --cpus 2 4
  python -B -m "$m.report" "$kind" "$out/$kind"
done
```

Each workload builds its own pair. Within a pair the example, meter
and busy drivers have identical hashes. Only Http11.dll differs among
the five recorded inputs. Each block reverses policy order. Replay
checks those controls, launch order, counters and retained event
relationships. Busy replay also invokes Lean on measured intervals.
Raw replay joins worker events with client observations. Compact
replay trusts extraction for omitted events and the initial idle counts.

Reviewer `observer_review` independently replayed both summaries at
8c9baa0 and reproduced the counts. Changing the eligible count to zero
still passed then. The [control](test_idle.py) now requires full initial
eligibility and all writes completed by the first positive poll for a
conclusive comparison. Missing observations, lost replies and isolated
deadline misses keep the report unsuccessful. An independent live
recapture remains outstanding.
