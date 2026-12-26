[Connection progress](../../../../spec/CONNECTIONS.md) / [#161](https://github.com/davidfowl/wirelab/issues/161)

# How much time should a connection get after a reply?

**Keep the default unchanged.** The private 300-tick floor passed every measured check in this comparison. Stock lost two replies. But giving the previous client more time also delayed the next one. With one newly idle peer, the extra wait was **178 ms** at the median of eight paired differences.

The decision to yield a slot under pressure is [local policy](https://www.rfc-editor.org/rfc/rfc9112#section-9.5). The [worker's last queue check](../recheck) can recover bytes already present. It cannot help a client whose next send starts after receive shutdown.

## What changed?

The [private build](variant.py) marks a slot after a completed exchange and clears that flag on release. A connection that has never sent anything becomes eligible after 100 whole millisecond ticks in both builds. After a reply the candidate requires 300 ticks. Both watchers still poll every 100 ms, use the original idle stamp for ordering and compare-exchange, freeze the cutoff across a sweep and examine up to 32 sockets per poll. The original 100-tick minimum and one-second idle admission target apply throughout.

## One occupied slot, one waiting client

The [scripted listener](Schedule.cs.in) starts both the idle wait and the queue at tick zero. The existing client would like to send a GET every 150 ticks.

| Tick | Stock | Private |
|---:|---|---|
| 0 | First reply | First reply |
| 100 | Retire the idle peer and serve the waiter | Keep the slot |
| 150 through 1,050 | Original connection already closed | Answer seven more GETs. Each completion restarts the wait |
| 1,300 | | Only 250 ticks since the last reply |
| 1,400 | | Retire and serve the waiter |

This peer is busy. The one-second target applies to idle admission. [Lean](ReplyFloor.lean) shows that **the floor alone** gives no uniform bound on how long a waiter can wait. At d4fbb2f, idle_design independently reproduced eight schedules per policy and the Lean check, then spotted an omitted premise. The [server](../../../../src/csharp/Server.cs) enforces a separate [100-request quota](../../../../src/csharp/ServerOptions.cs).

We added the quota to the proof assumptions and checked two more schedules with the actual listener, a manual clock and substituted transport.

* **Stop after 99 replies.** One warm reply plus 98 follow-ups gives a final stamp at tick 14,700. The private build retires at 15,000. Lean checks eligibility by this poll for all counts that permit reuse in this schedule and shows why 14,900 can be too early.
* **Send request 100.** At tick 14,850 the private build sends the final response with Connection: close. We supply EOF immediately and check that the waiter finishes without an idle retirement. Stock already gave up the slot at 100.

The model assumes a single slot, a fresh scan, no counter overflow and instantaneous replies exactly 150 ticks apart. At a tie the poll sees the earlier stamp. Lean checks eligibility, leaving quota enforcement, drain, worker scheduling and network timing outside the proof. The 15,000-tick result is specific to these inputs. It gives no general bound on admission.

The other seven scripts check exact eligibility, one tick too early, mixed ages, ties and slot reuse. At bee501f, observer_review reproduced all seven on both builds in a separate checkout. Removing the reset of Replied made the replacement inherit protection and failed at tick 400.

## What happened on TCP?

The [paired runs](summary.jsonl) used the same [application and meter](builds.json), 128 threaded clients and one waiter. Each client verified an initial reply and attempted 40 follow-ups with 30 ms requested sleeps. In the split control the previous write already included the first byte of the next GET. Each pair reversed the preceding pair's launch order within its write pattern. Every workload started a new listener. No retries.

| Writes | Floor | Verified | Lost | Unattempted | Pauses ≥100 ms | Median run p99 pause | Median run p99 reply |
|---|---:|---:|---:|---:|---:|---:|---:|
| Whole, six runs | 100 | 31,450 | 2 | 36 | 142 | 79.97 ms | 37.41 ms |
| Whole, six runs | 300 | 31,488 | 0 | 0 | 99 | 64.80 ms | 29.90 ms |
| Split, two runs | 100 | 10,496 | 0 | 0 | 5 | 70.43 ms | 57.27 ms |
| Split, two runs | 300 | 10,496 | 0 | 0 | 0 | 56.08 ms | 63.20 ms |

Both losses were EOF. Client 98 paused 174.018 ms before follow-up 35. Client 13 paused only 30.680 ms before follow-up 9, with 130.309 ms between send attempts. The [idle stamp can precede client verification](../busy_gap). There are no worker timestamps in these runs. Neither EOF can be attributed to a particular retirement. Split reply timing starts at the suffix write.

All 16 busy waiters got replies in 23–1,347 ms. They started 226–371 ms after the last initial reply with all clients active and 870–1,289 follow-ups already attempted. CPU 2 ran the driver and CPU 4 the server. Neither was reserved. The cgroup throttle count never rose.

| Whole GETs, median per launch | Client CPU | Server CPU | Managed bytes | Peak RSS | Busy waiter |
|---|---:|---:|---:|---:|---:|
| Stock | 1,131 ms | 721 ms | 6,308,632 | 41.67 MiB | 1,047 ms |
| Private | 1,108 ms | 683 ms | 6,309,424 | 41.65 MiB | 1,109 ms |

The [meter](../metrics/monitor.py) includes runtime and observer costs. Peak RSS includes startup. Scheduling and completed work differed. These samples establish neither a CPU improvement nor a general reduction in loss.

## How long did idle admission take?

Each busy launch was followed by two independent [admission checks](admission.py). All 32 passed.

| Occupants | Stock median / max | Private median / max | Median of paired changes |
|---|---:|---:|---:|
| 127 partial requests, one fresh reply | 187 / 252 ms | 386 / 422 ms | +178.44 ms |
| 128 silent connections | 59 / 82 ms | 65 / 184 ms | −0.23 ms |

The first check observes EOF before verifying the waiter and completes the other 127 requests. Its time from the old client's send to EOF only bounds the server's idle time from above. The silent connections have already waited 600 ms. Scripted time checks the exact first-wait boundary. Live silence timings varied in both directions.

## Reproduce on Linux

Sources at 5afc2ef, .NET SDK 11.0.101, Python 3.12.14 and Lean 4.19.0. Run from the repository root. Use two CPUs available to the process and isolate the fixed loopback port. The saved report checks order, counts, builds and admission thresholds. Raw replay additionally checks each client history and process measurements. Raw files stay in the chosen work directory.

```sh
source env.sh
pkg=tests.server.admission.reply_floor
lean tests/server/admission/reply_floor/ReplyFloor.lean
python -m "$pkg.schedule"
python -m unittest "$pkg.test_report"
python -m "$pkg.report"
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/pairs" --cpus 2 4
python -m "$pkg.run" --replay "$work/pairs" > "$work/summary.jsonl"
```

If namespaces are unavailable, coordinate exclusive use of the port and omit the launcher. Both capture and replay now return nonzero on a loss or incomplete workload in either arm. The published raw replay returned 1 for ordinary-1-100 and ordinary-6-100. The report lists failures in each policy separately. [#4](https://github.com/davidfowl/wirelab/issues/4) stays open.
