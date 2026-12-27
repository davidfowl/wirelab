[Blood admission](../confirmed_queue/) / [Issue #303](https://github.com/davidfowl/wirelab/issues/303)

# Which client waited 50 ms?

**Overlapping observations recovered all 12 late replies in the held-open
comparison. Keep the shipping listener unchanged.** Seven of eight original
clients still saw EOF without an announced close in each held-open burst.
We also reproduced a schedule where the decision for a new arrival used
observations made before that client connected.

## Where did the second go?

[The existing client](../confirmed_queue/compressed.py) refreshes eight
owners, queues eight GETs, then sends another request on each owner. On
an announced final reply the client reads EOF. It either closes promptly
or leaves its own write side open through the reuse check. Half the runs
delay owner five by 15 ms. The local deadline is **under 1,000 ms** from
each connect attempt through verification of the whole response. The
client defers reading queued replies until it has tried all eight returns.

The first owner received an announced close. With the write side held open
its place remained occupied until the 100 ms drain expired. All seven
other owners refreshed their idle stamps during that drain. They received
ordinary replies. Their new idle stamps and the release clock delayed the
first eligible retirement. Seven individual decisions still had to follow.

Milliseconds from the last connect in one diagnostic burst per build
without the delayed fifth return. These are separate executions.

| Event | [Prior timer](control.jsonl) | [Overlap](candidate.jsonl) |
|---|---:|---:|
| Start draining the first owner | 106.17 | 109.06 |
| Next oldest owner becomes idle | 117.82 | 120.81 |
| First place released | 206.33 | 209.23 |
| First positive scan | 717.91 | 720.94 |
| First retirement decision | 768.07 | 771.22 |
| Seventh decision | 1,070.84 | 923.75 |
| Eighth reply verified | 1,071.80 | 924.36 |

[Lean](Drain.lean) proves a conditional lower bound. For one released
place, seven separate decisions, no further voluntary departures and
a stable move stamp, the last decision is no earlier than

    max(oldest idle stamp + 600 ms, release + 400 ms) + 50 ms + 6 × spacing

With 50 ms spacing, even the lower bound reaches one second when the
idle stamp is at least 50 ms after the latest connect or release is at
least 250 ms after it. In both prior traces, idle age determined the
bound. Changing the drain timeout alone would not recover the time if
those stamps and the number of handovers stayed fixed.

## Change one part of the schedule

[The experiment](overlap.py) samples pressure in the protected group
at least 25 ms apart. At the third positive sample the first is at least
50 ms old. After a successful single refill, continued demand can keep
the last two samples. Each further decision requires another positive
sample. It checks the selected owner's age against the earlier sample,
the departure count and move stamp, table occupancy, claim and socket
readiness. An observed empty queue discards the pair.

This keeps the 600 ms idle and 400 ms release guards and the configured
drain. It changes the [previous rule](../confirmed_queue/) requiring a new
50 ms confirmation after each refill. The protected path also limits each
turn to one retirement. Wider tables where the prior budget was larger
still need qualification. The [local retirement policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
and announcement test are stricter than RFC 9112 §§9.5–9.6.

[Replay](replay.py) matches the owner, slot and admission generation at
close, expiry, retirement and refill. It checks the clock samples and
compares Lean's floor with the last decision. The overlap floors were
920.81 and 920.48 ms. Those floors permit success. They do not guarantee it.
The stamps precede the actual queue polls. Their spacing does not prove
continuous demand or a minimum separation between the system calls.

## What did the native builds do?

[Forward](first.jsonl), [reverse](reverse.jsonl) and an [independent rebuild
and repeat](review.jsonl). Each cell covers six ordinary bursts. All 192
newcomers answered a second GET on the same connection.

| Client after EOF | Listener | Late / 48 | Worst ms | CPU ms server / client | PSS KiB before / after |
|---|---|---:|---:|---:|---:|
| Holds | Prior | 12 | 1,124.68 | 17.99 / 22.37 | 1,882.5 / 1,994 |
| Holds | Overlap | 0 | 953.07 | 21.37 / 14.83 | 1,891 / 2,006.5 |
| Closes | Prior | 0 | 195.28 | 7.45 / 7.81 | 1,880 / 1,966 |
| Closes | Overlap | 0 | 235.57 | 11.73 / 14.18 | 1,887.5 / 2,004.5 |

CPU is median process time per burst from before the first owner connects
through reuse and client cleanup. PSS is the median server sample around
that interval. Costs varied substantially on this host. The higher CPU
medians need replication. The prompt-close trials passed. **All 12
ordinary held bursts still failed the original announcement check.**
The first owner announced its close and the seven others were retired
silently. The four held diagnostic bursts also failed. A silent close can
be legal and still miss the local goal.

The candidate passed the [full range](matrix.jsonl) and [reverse
order](back.jsonl) of zero to eight owner returns with prompt close.
All 288 arrivals and 288 follow-ups succeeded. [Single-waiter, full,
crowded and pipelined controls](controls.jsonl), [client pauses](paused.jsonl.gz)
and [two isolated arrivals](gap.jsonl) passed too.

## A queue can empty between positive observations

The [TLA+ model and TLC checks](model/) distinguish a replacement
that arrives before the post-refill poll from one arriving after the
watcher sees the queue empty. We translated both traces into a [native
test](replacement.py). A diagnostic build inserts a 90 ms pause after
refill and before checking demand. The client waits for a marker and
connects near the end of that pause or after it. No ordinary timing
measurement uses this build.

| [Four observed schedules](replacement.jsonl) | Next decision after new connect |
|---|---:|
| Arrival before poll, earlier observations retained | 40.22 and 40.31 ms |
| Empty poll before arrival, fresh observations | 50.77 and 53.97 ms |

The ordinary [gap diagnostic](gap_trace.jsonl) also showed two separate
confirmation sequences. The experiment can establish 50 ms of sampled
queue pressure while the replacement itself has waited less. An
individual-wait guarantee would need a different design. Resolve this
distinction, the missing announcements and the CPU cost before integration.

## Repeat

Use Linux x86-64 with CPUs 0 and 1, a full-history checkout, Python
3.12.14, Blood 0.0.19 at 5e13f0cd, Clang and LLD 19, Lean 4.19.0 and the
pinned TLC jar. Set BLOOD_CC to the absolute Clang 19 path and BLOOD_LD
to lld. A different compiler can change the pinned executable digests.
The [builder](build.py) uses isolated copies at 9eb7bbdd. Blood check,
lint and build succeeded with unused-effect advice. All five binaries
rebuilt byte for byte. The independent reviewer rebuilt the ordinary
overlap arm and reused the checked control binary.

```bash
source env.sh
m=bench.blood.drain_clock
python -B -m unittest "$m.test_replay"
python -B -m "$m.model.model"
python -B -m "$m.replay"  # exits 1 with the 16 failed bursts
out=$(mktemp -d)
python -B -m "$m.build" "$out/bin"
set -o pipefail
run_drain() { python tools/netns.py taskset -c 0,1 python -B -m "$m.$1" "${@:2}"; }
for order in control candidate first reverse; do
  run_drain capture "$out/bin" "$order" > "$out/$order.jsonl" || echo "Review $order"
done
for mode in controls matrix back gap gap_trace; do
  run_drain qualify "$out/bin" "$mode" > "$out/$mode.jsonl"
done
run_drain qualify "$out/bin" paused | gzip -n > "$out/paused.jsonl.gz"
run_drain replacement "$out/bin" > "$out/replacement.jsonl"
python -B -m "$m.build" "$out/repeat"
run_drain capture "$out/repeat" first > "$out/review.jsonl" || echo "Review repeat"
python -B -m "$m.replay" "$out"
```

The host denied network namespaces here. Agents serialized loopback
runs with a shared lock. The client used CPU 0 and the listener CPU 1
in the timed comparison. Fresh schedules can fall outside the replay
assumptions. Preserve the raw rows and investigate any difference.
