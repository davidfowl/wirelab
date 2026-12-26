# Can one worker take the first connection before the others wake?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Local launch policy](../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)

The first queued GET waits for the .NET listener to register all
workers and own their aggregate before it can issue even one accept.
The [separate client](../PLACEMENT.md) measured a delay before that
first attempt. Splitting the workers into [groups of eight](../groups/)
still left the first attempt behind a queued continuation.

In this disposable build the launcher gives worker zero a separate
signal that permits inline continuation. On success the worker may
start its first accept immediately. It must yield before serving the
socket or calling the host timer for a retry. All other workers use
the ordinary asynchronous signal. The launcher publishes both decisions
even if stop races the first one. Failure must preserve the borrowed
backlog, join the registered workers and return the original error.

Expect earlier first acceptance. The change only helps a client if the
checked front reply improves without delaying the last handler. Use the
existing three-process rule, both placements, both queue sizes and the
same warmups, tails, CPU and allocation counts. Keep the shipping gate
unless the improvement repeats and the startup controls pass.

## What moved?

**Keep the shared signal.** With 128 queued GETs the experimental
listener accepted the front socket earlier in 14 of 24 comparisons.
The time between acceptance and entering the HTTP session increased in
all 24. Only two comparisons showed an earlier reply at the client.
The [original delay](../../#repeat-without-other-project-jobs) stays open.

The [first series](first.jsonl) used [the listener at 80c1d4a6](https://github.com/davidfowl/wirelab/blob/80c1d4a6/src/csharp/Server.cs#L97-L213).
An independent reviewer built [the experiment at 5cf717c2](https://github.com/davidfowl/wirelab/tree/5cf717c2/tests/server/shutdown/slot_start/front/first_accept)
in a separate checkout on the same host and [repeated it](independent.jsonl).
Each cell gives **lower / higher / unclear** for the candidate. A
difference must exceed the spread between two runs of the same shipping
build in both comparisons. The units of comparison are three processes,
not individual requests.

| Event, 128 queued | First | Independent |
| --- | ---: | ---: |
| Attempt on front socket | 9 / 0 / 3 | 10 / 0 / 2 |
| Accepted | 6 / 0 / 6 | 8 / 0 / 4 |
| Accepted to session | 0 / 12 / 0 | 0 / 12 / 0 |
| Front handler | 0 / 3 / 9 | 1 / 3 / 8 |
| Client received front reply | 0 / 4 / 8 | 2 / 3 / 7 |
| Last handler | 4 / 3 / 5 | 1 / 3 / 8 |

With one GET, both series gave 1 / 2 / 9 for the reply and 0 / 12 / 0
for acceptance to session. In each series, all 300 candidate attempts
per queue size preceded the return from publishing both decisions.
Another thread can win that race too. These timestamps alone cannot
tell which thread ran or isolate the cost of yielding.
A [follow-up on the actual front slot](handoff/) found the yield
interval took most of that time in 1,153 of 1,200 candidate launches.
The earlier accept still gave no repeatable improvement in client receipt.

### Who was waiting?

The [reader](../placement.py) queued every GET before signaling the
launcher, checked each response including Date and body, then checked
EOF. It ran on the server CPUs (0–1) or separately (2–3). Across 1,800
measured starts per series, the reader reached the receive call after
launch 202 and 177 times, including 87 and 66 after the write started.
It received the response before the writer resumed in 121 and 80 cases.
A late observation can include scheduling on either side.

Medians across processes for 128 queued requests show the reversal.
Times and bytes below are per launch, shipping → candidate. Replay
also prints the median of the within-process reply p95s.

| Series and reader | Reply µs | Server CPU ms | Managed bytes allocated |
| --- | ---: | ---: | ---: |
| First, overlap | 506.2 → 1,661.2 | 25.05 → 29.23 | 2,820,076 → 2,821,368 |
| First, separate | 540.4 → 502.5 | 35.84 → 27.10 | 2,817,849 → 2,815,317 |
| Independent, overlap | 822.5 → 701.1 | 21.51 → 21.91 | 2,826,119 → 2,817,850 |
| Independent, separate | 471.9 → 509.0 | 25.24 → 22.97 | 2,819,286 → 2,818,337 |

The registration bracket alone held at 41,104 bytes. It excludes
creation of the signals. Process allocations include the harness and
say nothing about retained memory. Each series rotated the candidate
through every position in each reader placement and reversed the order.
Each of 36 processes started a 128-slot listener five warmup and 25
measured times with one GET, then again with 128. That gives 116,100
checked replies per series excluding warmup. This measures instrumented
startup on Linux loopback. It gives no sustained throughput or release
budget. The [pinned Kestrel source](../../../../../../spec/ACTIVATION.md#how-does-the-host-pass-a-socket)
motivates using an existing listener. No external server was timed.
The experiment depends on .NET task continuations and does not apply
to the Rattle or Blood worker implementations.

## What catches a mistake?

* The [disposable variant](../variants.py) yields after acquiring the
  socket under disposal or before the first retry timer. The
  [thread check](stack.py) forces an already completed accept or a
  synchronous retryable exception with one worker. Removing the yield
  exposed inline admission and handler entry on success, or inline
  timer creation on retry, for ordinary and graceful startup. All eight
  processes checked the response and stop. This assumes the default
  scheduler. The [two-worker TLC model](model/) covers a stop between
  signals and retains five counterexamples.
* The existing startup checks covered launch and aggregate failures,
  held workers, rollback, queued replacements, 1,000 listener seeds
  and 48 live schedules. Releasing an extra worker before stop exposed
  a third handler. Waiting until after stop hid that worker.
* [Lean 4](Compare.lean) proves the strict lower bound for integer
  observations and gives an ordered example where earlier acceptance
  does not imply an earlier reply. Replay compares six metrics in
  each block against [the Python rule](../placement.py) and checks
  totals. The reviewer swapped two opposite decisions and the old
  totals still matched. The [regression test](test_measure.py) requires
  rejection at the first affected block. This checks classification,
  assuming the recorded timestamps and Python medians are correct.

## Reproduce

Use .NET SDK 11.0.101, Lean 4.19.0 and the [pinned TLC jar](model/).
Use fresh output paths for any new capture. The two archived runs
suffice for replay.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
f=tests/server/shutdown/slot_start/front
pkg=tests.server.shutdown.slot_start.front
python -B -m "$pkg.check" --first
python -B -m "$pkg.first_accept.stack"
python -B "$f/first_accept/model/check.py"
lean -DwarningAsError=true "$f/first_accept/Compare.lean"
python -B -m unittest "$pkg.test_report" "$pkg.test_placement" "$pkg.first_accept.test_measure"
for series in first independent; do
  python -B -m "$pkg.first_accept.measure" --replay "$f/first_accept/$series.jsonl"
done
out=$(mktemp)
python -B -m "$pkg.first_accept.measure" > "$out"
python -B -m "$pkg.first_accept.measure" --replay "$out"
```
