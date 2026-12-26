[Connection progress](../../../../spec/CONNECTIONS.md) / [#155](https://github.com/davidfowl/wirelab/issues/155)

# Does the load generator change the result?

**Two threaded runs lost a reply. All 16 event-loop runs completed.** Both failures occurred in the first capture. All four threaded whole-GET runs in the repeat also completed. The original [busy-client requirement](https://github.com/davidfowl/wirelab/issues/4) stays open.

Each launch runs the same public .NET 11 example, 128 persistent clients and a separate waiter. After one verified GET on each connection, every client issues 40 more, with no delay before the first follow-up and a requested 30 ms sleep after each. In the split control each write except the last includes the next GET's first byte. That gives the server active work during the pause.

| Capture | Writes | Client driver | Verified / 20,992 | Failed | Unattempted | Pauses ≥100 ms | Median run p99 pause, ms |
|---|---|---|---:|---:|---:|---:|---:|
| First | Whole | Threads | 20,948 | 2 | 42 | 141 | 88.02 |
| First | Whole | Loop | 20,992 | 0 | 0 | 0 | 57.73 |
| First | Split | Threads | 20,992 | 0 | 0 | 212 | 111.07 |
| First | Split | Loop | 20,992 | 0 | 0 | 0 | 58.25 |
| Repeat | Whole | Threads | 20,992 | 0 | 0 | 0 | 49.53 |
| Repeat | Whole | Loop | 20,992 | 0 | 0 | 0 | 42.95 |
| Repeat | Split | Threads | 20,992 | 0 | 0 | 201 | 198.82 |
| Repeat | Split | Loop | 20,992 | 0 | 0 | 0 | 53.39 |

All 32 waiters got a verified reply. Client-observed waiter durations ranged from 203 to 1,336 ms with threads and 1,128 to 1,465 ms with the loop. The separate one-second idle admission target still applies to idle slots. A busy connection can keep its slot. No changes to the 100-tick idle floor or the [original test](../../../library/idle_slots.py).

## When was the waiter present?

The driver waits 200 ms **after submitting all clients**. With threads the waiter started 231–605 ms after the last initial reply. With the loop the range was 201–208 ms. By then the drivers had issued 468–1,190 and 640–795 follow-ups respectively. All clients had attempted at least one and none had finished when the waiter started.

We intersected each pause from verified reply to next attempt with the interval from waiter start through its verified reply. We exclude the first unslept follow-up and the final sleep. This is an upper bound on overlap with time in the accept queue.

| Pauses ≥100 ms across both captures | Before waiter | After reply | Overlap under 100 ms, positive | Overlap ≥100 ms |
|---|---:|---:|---:|---:|
| Whole | 106 | 0 | 1 | 34 |
| Split | 174 | 22 | 43 | 174 |

Neither missing reply followed a 100 ms client pause. Client 83 paused 37.853 ms before follow-up 12, with 149.205 ms between attempts. Client 116 paused 76.219 ms before follow-up 26, with 128.036 ms between attempts. We saw EOF on both. No worker events were recorded in these runs. The [idle mark can precede verification](../busy_gap), and a [GET can arrive after cancellation](../cancel_window). We cannot attribute either loss to a particular worker decision.

## What did the server spend?

Medians per launch for whole GETs. The [meter](../metrics/monitor.py) includes runtime and observer costs. Peak RSS includes startup. Delay measures the longest completed managed callback probe per run. No callback was pending at the final sample. Worker-specific waits were unavailable. All 32 cgroup throttle deltas were zero. The CPUs were shared.

| Capture | Driver | Client CPU, ms | Server CPU, ms | Managed bytes | Peak MiB | Callback delay, ms |
|---|---|---:|---:|---:|---:|---:|
| First | Threads | 1,145.69 | 823.55 | 6,304,696 | 41.64 | 80.33 |
| First | Loop | 978.75 | 547.92 | 6,307,748 | 41.69 | 69.08 |
| Repeat | Threads | 928.61 | 627.62 | 6,312,872 | 41.63 | 74.77 |
| Repeat | Loop | 799.81 | 552.22 | 6,318,356 | 41.51 | 88.95 |

Server CPU was higher with threads in six of eight whole-GET pairs. The two drivers change the timing and grouping of requests, socket buffering and client CPU use. Blocking sendall and asynchronous drain give different completion signals. Neither records arrival at the server. These figures cannot establish a server speedup or isolate a scheduling cause.

## Reproduce on Linux

[First launches](results/paired.jsonl) at 70014ef and [repeat](results/repeat.jsonl) at 063e0e8 used Python 3.12.14 and .NET SDK 11.0.101. The [first](results/builds.json) and [repeat](results/repeat-builds.json) application and library hashes matched. The meter was rebuilt. The repeat included #150's optional send hook, left disabled. Each write schedule has four pairs in each capture. We balanced driver order and alternated which write schedule ran first. The client process stayed on CPU 2. Each fresh server used CPU 4. Substitute two available CPUs.

Run from the repository root with assertions enabled. Python 3.11 or newer is required for the event loop. The tests include changed bodies on both a busy client and the waiter, an early EOF and verification of the split GET bytes before each reply. Setup errors prevent a complete comparison. There are no retries.

```sh
source env.sh
dotnet build examples/csharp -c Release
pkg=tests.server.admission.drivers
python -m unittest "$pkg.test_event_loop" "$pkg.test_timing"
python -m "$pkg.report"
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/raw" --cpus 2 4
python -m "$pkg.run" --replay "$work/raw" > "$work/results.jsonl"
```

This host denied network namespaces. We used the shared port lock on 18096 and ephemeral loopback ports for the unit tests. The final replay command works after a workload loss. It prints every launch and exits nonzero on any miss or incomplete observation. Both captures reproduced their original summaries when replayed, with the new overlap counts added afterwards. The published extracts support checking the counts and computing the tables. They omit individual successful requests. Full timing checks require a fresh capture.
