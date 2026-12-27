[Batch experiment](../) / [#303](https://github.com/davidfowl/wirelab/issues/303)

# Does a returning client keep its socket as other clients leave?

**Refilling one vacancy at a time kept 1,032 more GETs on existing
connections in every 30-wave run.** The candidate used more server CPU
per GET in all four comparisons at 512 slots. Keep the current listener
while we investigate that cost and measure longer runs with independently
paced senders.

[Separating admission from reuse](phases/) changed the CPU result
when we shortened the runs. A native trace also checked that the
watcher refilled each slot before the next retirement in five bursts.

## Eight new clients at a full listener

Our [first experiment](../) held every original connection open. Here
[one native server](run.py) stays up for six cycles of five waves. Each
wave begins with 512 live clients that have already completed a GET.
The newest clients in the original group can leave while newcomers wait.
Both listeners produced the following counts on every cycle.

| Arrivals | Voluntary departures after last send | Current retired | Refill retired | Extra connections needed with refill |
|---:|---|---:|---:|---:|
| 0 | None | 0 | 0 | 0 |
| 8 | None | 64 | 8 | 0 |
| 8 | 4 after 20 ms | 64 | 4 | 0 |
| 8 | 8 after 20 ms | 0 | 0 | 0 |
| 8 | 8 after 220 ms | 64 | 8 | 8 |

In the last row **every newcomer already had its complete response
before the first voluntary departure**. The listener had to make eight
places. The eight subsequent departures left another eight openings.
Moving the same departures earlier let both servers avoid any retirement.

After the replies and departures, the driver waits 80 ms, counts EOF
or reset on the remaining original sockets, then verifies a GET on each
survivor and newcomer. It opens as many extra connections as needed
to get back to 512, verifying a GET on each. No reconnect counts as
reuse. This gives 15,552 timed GETs per run, excluding initial warmup.

| Per 30 waves | Current | Refill 64 |
|---|---:|---:|
| Server retirements observed | 1,152 | 120 |
| Extra connections to restore occupancy | 1,080 | 48 |
| Verified GETs on existing sockets | 14,280 | 15,312 |

## How much does the pause matter?

With a [fixed 180 ms pause](traffic.jsonl), the current server had a
lower worst wait both times. We then [varied the pause](vary.jsonl)
across six cycles from 138 to 222 ms, still averaging 180 ms. The
ordering changed. The watcher checks pressure every 100 ms, so when the
next wave begins may matter. These measurements cannot isolate that cause.

| Pause | Listener | Slowest arrival ms | GET/s | Server µs/GET | Server PSS KiB |
|---|---|---:|---:|---:|---:|
| Fixed | Current | 103.82 | 1,340 | 34.57 | 1,879–1,903 |
| Fixed | Refill | 148.62 | 1,232 | 56.90 | 1,886–1,895 |
| Fixed | Refill | 152.72 | 1,278 | 35.19 | 1,887–1,895 |
| Fixed | Current | 102.37 | 1,353 | 31.64 | 1,859–1,899 |
| Varied | Current | 155.03 | 1,311 | 30.73 | 1,884–1,900 |
| Varied | Refill | 144.32 | 1,290 | 34.15 | 1,800–1,895 |
| Varied | Refill | 152.69 | 1,258 | 46.19 | 1,863–1,899 |
| Varied | Current | 148.38 | 1,259 | 38.31 | 1,879–1,895 |

All 1,536 arrivals finished in under one second. Each timestamp triple
covers start before connect, send completion and verified response.
The largest delay between the planned departure and the client beginning
to close sockets was 3.58 ms. Wall time includes client scheduling,
network and verification. CPU uses the process clock across all server
threads. PSS samples cover warmup completion and the end of each cycle.
The pauses and client checks are part of this workload.

## Sixteen active clients and eight slots

The [crowded workload](steady.py) uses the existing [client loop](../../../../run.py)
and [verdict](../../../gap/identity/cost.py). Each of 16 clients completes
320 GETs. It normally pauses 30 ms between replies and requests. Five
percent of pauses are 100–400 ms. A client honors announced closes and
reports EOF before reuse separately from a request that gets no reply.

| Seed | Listener | GET/s | Server µs/GET | Peak RSS KiB | New p99 ms | Reused p99 ms |
|---|---|---:|---:|---:|---:|---:|
| 1 | Current | 224.9 | 210.26 | 2,464 | 254.51 | 13.06 |
| 1 | Refill | 217.0 | 221.53 | 2,484 | 238.48 | 14.80 |
| 2 | Refill | 226.1 | 160.90 | 2,472 | 230.06 | 6.06 |
| 2 | Current | 222.7 | 195.72 | 2,464 | 279.23 | 7.07 |

[All 20,480 replies](steady.jsonl) completed without a lost request or
unexpected EOF. Fresh p99 improved twice. CPU, throughput and reused p99
changed direction. The client pauses limit throughput. Neither workload
measures peak capacity, allocations or behavior over hours.

The [26 smaller controls](controls.jsonl) include ten planned returns
and twelve second waiters. All passed. When nobody returned, the second
waiter needed 652 and 729 ms. The strict limit remains one second.

## Count sockets, then check what the counts can establish

[Lean](Churn.lean) starts with 512 original sockets. All A new arrivals
stay. Only original clients can depart voluntarily (D) or be retired by
the listener (R). These sets are disjoint. After the wave, F extra
connections restore full occupancy. With D ≤ A and no other changes,

```text
R = A − D + F
```

With one retirement per full-room observation followed by a refill,
R cannot exceed A. If all arrivals are admitted before any departure
frees a slot, R equals A and F equals D. The two-client examples show
why counting extra connections alone can blame a necessary retirement.

[Replay](replay.py) uses the stronger late-departure rule only when
every arrival already had a verified reply before the client began
closing sockets, or when nobody departed. It checks necessary counts.
Client observations cannot establish the exact order of slot releases,
which waiter took which slot, or the absence of unrelated server events.
A client close also takes time to reach the server.

The [TLC model](model/) interleaves offers, departures and watcher work
on a smaller listener. With weak fairness all 83 reachable states satisfy
the checked invariants and every run eventually restores occupancy.
Removing the full-room recheck allows two closures for a single offer.
The [negative tests](test_traffic.py) pass those counts to Lean and
require a rejection. Neither model proves latency or the native code.

Reviewer `progress_review` reproduced all seven archived tests and both
TLC outcomes from a separate checkout at `b0713241`. They identified a
blind spot. Closing eight sockets and then admitting eight clients gives
the same totals as alternating one closure and one admission. Only a
server trace could establish the order in the running implementation.

## Reproduce

The recorded native server is from `7425e677`, including the slow-head
change in [#291](https://github.com/davidfowl/wirelab/issues/291).
The first attempt with the previous experimental transform produced no
complete eight-slot control row. Its separate preliminary wave run also
exited 1 on current's excess retirements. We excluded that build from
the comparison. The [updated transform](../build.py) counts only peers
eligible for the ordinary idle scan. We reran the comparison and kept
the same binary for each policy across the recorded workloads. The
shipping code is unchanged.

Use Linux, Python 3.12, Blood 0.0.19, Lean 4.19 and the pinned TLC jar.
Replay the saved evidence from the repository root.

```bash
source env.sh
m=tests.server.admission.handover.window.watch
b=$m.batch
t=$b.traffic
python -B -m unittest "$t.test_traffic"
python -B -m "$t.replay"
bash tests/server/admission/handover/window/watch/batch/traffic/model/check.sh "${TLC_JAR:-../scratch/tla2tools.jar}"
```

To capture fresh results, build first. The client uses CPU 0 and the
listener CPU 1 in the two new workloads. The [controls](../controls.py)
retain their original placement. For each wave series the driver exits 1
on any arrival taking at least one second or more retirements than
arrivals. Both recorded series exited 1 because current exceeded the
retirement bound. The controls and crowded workload exited 0. Replay
checks the records separately from the experimental verdicts.

```bash
work=$(mktemp -d)
python -m "$m.build" "$work" current
python -m "$b.build" "$work" --wide
mkdir -p ../scratch/wire
traffic_run() {
  flock ../scratch/wire/timing.lock taskset -c 0,1 \
    unshare --user --map-root-user --net python tools/netns.py "$@"
}
for name in current wide; do
  BLOOD_EXAMPLE="$work/$name/examples/blood/probe" traffic_run python -B -m tests.library.slow_heads blood
done
traffic_run python -B -m "$b.controls" "$work" --wide > "$work/controls.jsonl"
traffic_run python -B -m "$t.run" "$work" > "$work/traffic.jsonl" || echo "Inspect fixed waits and closures"
traffic_run python -B -m "$t.steady" "$work" > "$work/steady.jsonl"
traffic_run python -B -m "$t.run" "$work" --vary > "$work/vary.jsonl" || echo "Inspect varied waits and closures"
python -B -m "$t.replay" "$work"
```
