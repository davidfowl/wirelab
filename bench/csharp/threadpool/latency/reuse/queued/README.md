# What can happen while a handler waits for a worker?

[CPU target #295](https://github.com/davidfowl/wirelab/issues/295) ·
[Producer progress](../exits/) · [Callback scheduling](../../)

**Keep the default scheduler.** Moving a callback off the socket thread
helped unrelated requests finish when a producer blocked. With a prompt
streaming producer, the version that handled both successful and failed
writes beat both stock p99s in only 1 of 8 rounds at 3 bytes and 3 of 8
at 1 KiB. It also allocated about 32–33 extra bytes per GET.

The experiment did yield a useful test. Two servers can close the
connection without sending a byte and both count one cancellation.
**Did either one call the application?** We could only tell by
observing handler entry.

## Stop a request at a known point

The [test app](Queue.cs.in) admits one buffered POST on a real loopback
socket and charges the decoded bytes against a 65,536-byte budget.
The [experimental dispatch](../Turn.cs.in) posts a worker after the
body has been read. Pause the worker just before it resumes the request.

```text
reserve → read body → post → [hold worker] → token check → elapsed check → call → cleanup
                                  ↑                                         ↑
                      stop or advance clock                       inject late abort
```

Our first attempt left the post conditional on the current thread and
timed out waiting for the barrier. A receive can already be on a worker.
The [test builds](hold.py) therefore always post this buffered request.
They use the real completion source and a test gate. These runs say
nothing about how often a post occurs. The performance runs below
retain conditional posting and have no test hooks.

| Action | Handler entries | Handler token | Peer | Metric | Listener |
|---|---:|---|---|---|---|
| Abort while held | 0 | — | EOF | Cancelled | Host cancellation |
| Drain while held | 1 | Live | 200, close, EOF | Completed | Drained |
| Drain and advance through the 1 s grace period | 0 | — | EOF | Cancelled | TimedOut |
| Abort at the call site after the checks | 1 | Cancelled | EOF | Cancelled | Host cancellation |
| Remove the token check, abort while held | 1 | Cancelled | EOF | Cancelled | Host cancellation |

The [original checks](../../../../../../src/csharp/Server.cs#L971-L997)
run after the experimental post. Removing only the token check also
allowed entry after grace expiry. Injecting cancellation immediately
before the [application call](../../../../../../src/csharp/Application.cs#L89-L94)
replayed the late-abort trace with the check intact. A check can reject
cancellation it has observed. It cannot make the call atomic with it.

### Does time in the queue count?

For a nonempty body the deadline here is 8 s plus one second for each complete 64 KiB
received. Advance the [manual clock](../../../../../../tests/library/csharp/ManualClock.cs)
without delivering timer callbacks. One tick is 100 ns.

| Bytes received | Elapsed | Guarded | Remove only the elapsed check |
|---:|---|---|---|
| 0 | 8 s | Completed | Completed |
| 65,535 | 8 s | BodyTimeout | Completed |
| 65,536 | 8 s | Completed | Completed |
| 65,536 | 9 s − 1 tick | Completed | Completed |
| 65,536 | 9 s | BodyTimeout | Completed |
| 65,536 | 9 s + 1 tick | BodyTimeout | Completed |

An expired request skipped the handler and ended at EOF. Every successful
handler saw the exact payload and returned `ok`. The driver checked one
outcome, the listener result and the reply through EOF. It sampled free
credit at the barrier, after the action and after shutdown. All 30
[observations](queue.csv) kept the charge at both barrier samples and
returned to full credit at shutdown. A second run matched byte for byte.
These samples cannot rule out a transient release between observations
or establish a bound on resident memory.

### What do the proofs cover?

[Lean](Decision.lean) characterizes permission to dispatch for arbitrary
event numbers and elapsed ticks. Admission precedes drain, the token
sample precedes visible cancellation and an armed clock stays strictly
below the earned deadline. Equality expires even with a delayed timer.
An absent or zero fixed body has no such elapsed check. All three
builds completed the empty POST with timer callbacks held at
8 s. A separate queue deadline would need its own rule.

The Lean replay maps each scripted action to an event order, uses the
recorded length and ticks and checks the handler count against the same
decision function as the theorem. It matched all ten guarded rows.
Substituting the no-token rows failed on abort. Substituting the no-clock
rows failed at 65,535 bytes and 8 s. The event ordering comes from the
test hooks. We trust the harness and the mapping. The Python replay
independently checks the schedule, the controls and the other columns.

[TLC](model/) explored 30 states of one admitted exchange. The worker,
token check and application call are separate steps. The model checks
credit ownership and eventual cleanup under weak fairness. Removing
the guard or returning credit early breaks an invariant. A stronger
claim forbidding entry after any abort fails even with the guard.
The model assumes other checks pass and the handler finishes. Neither
model proves the C# binary, timer delivery or worker availability.

## What happens to streaming latency?

[Build](build.py) one application with a fixed-length asynchronous
producer and use the [same checked client](../../../../../../bench/scale/main.go)
for all four launches in each round. Default and repeat use the same
stock binary and ordinary .NET settings. Success and both use one
inline socket thread and the reusable worker handoff. Success checks
the thread on successful writes. Both also checks before rethrowing.
All writes in this measurement succeeded. The [disconnect test](../exits/)
covers what happens when a write fails.

Each of [64 fresh processes](cost.csv) serves 12,000 warmup requests,
20,000 timed requests and a final sweep of all 1,000 original connections.
There were no reconnects. Four senders rotate across those connections.
The client times each exchange after taking a socket through checking the
body. That includes client scheduling during the exchange. Process CPU
is measured separately on the server. The table shows medians of eight
launches per row. PSS and RSS are post-measurement snapshots in MiB.

| Bytes | Build | CPU µs/GET | GET/s | p50 µs | p99 µs | B allocated/GET | PSS | RSS |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 3 | Default | 113.07 | 11,570 | 210 | 2,559 | 536 | 73.72 | 76.57 |
| 3 | Repeat | 92.67 | 14,924 | 171 | 2,162 | 536 | 73.38 | 76.25 |
| 3 | Success | 73.12 | 16,815 | 133 | 1,950 | 568 | 74.08 | 77.01 |
| 3 | Both | 114.24 | 11,686 | 193 | 2,765 | 568 | 76.35 | 79.23 |
| 1,024 | Default | 95.51 | 13,964 | 177 | 2,226 | 536 | 72.85 | 75.73 |
| 1,024 | Repeat | 100.19 | 13,493 | 166 | 2,666 | 536 | 73.55 | 76.42 |
| 1,024 | Success | 86.74 | 14,913 | 165 | 1,958 | 569 | 74.96 | 77.91 |
| 1,024 | Both | 123.34 | 10,700 | 212 | 2,560 | 569 | 78.52 | 81.29 |

Compare each round against the midpoint of its two controls before
taking the median. For both exits, p99 changed by −0.7% and +10.3%
at 3 and 1,024 bytes. CPU changed by −0.2% and +11.4%. Even identical
controls differed by up to 2.89× on p99. Comparing both directly to
success, each won four rounds on p99 and four on CPU at each size.
The data cannot isolate a cost for the extra catch. The faster-looking
success-only build failed the earlier progress check on a disconnect.

This is a short closed-loop experiment on a shared host. It leaves
sustained load, worker exhaustion, other handler APIs and the default
runtime comparison with nginx and Go open. A useful next measurement
would separate on-CPU work from runnable time waiting for a core.

## Reproduce

Use the [Linux environment and runtime settings](../../#reproduce)
with [af31bbde source](https://github.com/davidfowl/wirelab/tree/af31bbde/src/csharp),
.NET SDK 11.0.101, runtime 11.0.1, server GC, Go 1.27.5, Python 3.12,
Lean 4.19, Java 21 and TLC 2.19. From the repository root, replay with

```sh
source env.sh
m=bench.csharp.threadpool.latency.reuse.queued
k=bench/csharp/threadpool/latency/reuse/queued
python -m "$m.report"
python -m "$m.run"
python -m unittest "$m.test_report" "$m.test_queued"
lean -DwarningAsError=true --run "$k/Decision.lean" "$k/queue.csv"
bash "$k/model/check.sh" ../scratch/tla2tools.jar
```

To check sensitivity, substitute one control at a time for the guarded
rows. Each run must reject the observed count.

```sh
tmp=$(mktemp -d)
for variant in no-token no-clock; do
    sed -e '/^guarded,/d' -e "s/^$variant,/guarded,/" "$k/queue.csv" > "$tmp/$variant.csv"
    if lean -DwarningAsError=true --run "$k/Decision.lean" "$tmp/$variant.csv" > "$tmp/log" 2>&1; then
        exit 1
    fi
    grep 'handler entry disagrees' "$tmp/log" || exit 1
done
```

For new runs, use an empty work directory, at least four CPUs and a
file descriptor limit above 1,024. We used 16,384, CPUs 0–1 for the Go
client and 2–3 for the server. The queue test shares CPUs 2–3.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
python -m "$m.build" "$work/perf"
python -m "$m.hold" "$work/hold"
flock ../scratch/wire/timing.lock unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.measure" "$work/perf" > "$work/cost.csv"
flock ../scratch/wire/timing.lock taskset -c 2,3 unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.run" --collect "$work/hold" > "$work/queue.csv"
python -m "$m.report" "$work/cost.csv"
python -m "$m.run" "$work/queue.csv"
lean -DwarningAsError=true --run "$k/Decision.lean" "$work/queue.csv"
```
