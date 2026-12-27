# Where did the slow streaming requests spend their time?

[CPU and runnable wait](../) · [Earlier buffered GETs](../../../idle_buffers/input/adaptive/latency/) ·
[Performance target #295](https://github.com/davidfowl/wirelab/issues/295)

**Start with the interval before C# observes the first read.** In
34 of 36 windows that interval accounted for more than half the
combined elapsed time of the slowest 200 GETs, even at the lower
bound. It includes Go's write, loopback delivery and the server
resuming the read. It cannot tell us which of those took longest.

The [follow-up](RECEIVE.md) adds timestamps around the Go write and
the C# read. With four senders, about 52% of tail time fell inside
the read after the client recorded Write returning.

## Follow one request

The 100th slowest GET in the first window of round one with one
sender took **1,048.626 µs**. Its own timing tells a different story
from the majority of the tail. The largest part came after the server
started sending the body.

| From | To | µs |
|---|---|---:|
| Sender takes a socket | Just before the Go write | 1.012 |
| Go write stamp | First positive read observed by C# | 334.314–344.785 |
| First read stamp | Buffered handler entry | 7.101 |
| Handler entry | Body submission, including the header write | 120.533 |
| Body submission | Client verifies the last byte | 575.195–585.666 |

The two ranges share one unknown clock offset. Choose the low end of
one and the high end of the other to recover the total. Adding both
upper ends would charge the uncertainty twice.

## Compare the same 200 GETs throughout

The [driver](capture.py) ran six pairs of launches in alternating order.
Each kept 1,000 connections, with one or four requests in flight at most.
Each connection carried only one request at a time. There were 12,000
warmup GETs, three windows of 20,000 and a final sweep of all original
connections. All 720,000 timed GETs returned three checked bytes.

Within each window, rank by client elapsed time and keep the slowest
1%. For each stage divide the sum of those 200 durations by the sum of
the same 200 client times. The table gives medians across six launches.
The p99 column is the client percentile across all 20,000 GETs.
The percentages are shares of total tail time. Each column has its
own median, so the percentages need not sum to 100%.

| Senders | Window | p99 µs | Before read | Read to handler | Handler to body | Body to verification |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 625 | 60.0–60.8% | 3.8% | 11.0% | 19.9–20.7% |
| 1 | 2 | 741 | 70.0–70.4% | 2.1% | 10.7% | 15.6–16.0% |
| 1 | 3 | 1,559 | 69.0–69.3% | 4.7% | 10.9% | 13.8–14.2% |
| 4 | 1 | 2,449 | 56.8–57.3% | 8.5% | 8.3% | 26.3–26.5% |
| 4 | 2 | 974 | 59.0–59.5% | 9.1% | 10.3% | 21.0–21.7% |
| 4 | 3 | 979 | 65.1–65.8% | 4.7% | 6.7% | 18.7–19.2% |

With one sender, 16/18 windows had a majority before the read at the
lower bound. The lowest was 39.69%. With four senders, all 18 did,
with a minimum of 50.80%. At the individual request level, 2,493 of
3,600 and 2,209 of 3,600 respectively had a definite majority there.
These runs used extra timestamps and storage in temporary binaries.
Do not compare their absolute p99 to uninstrumented runs as a speedup.

## Why stop at body submission?

The [probe](build.py) records the first read in the server's arrival
callback, after the read continuation and any idle slot bookkeeping.
The next stamp precedes the handler. The response has a known length.
C# sends the head, invokes the producer and records a third stamp just
before calling the writer's segment method with all three bytes. A
last stamp follows the return from `ProduceAsync`.

**At least 5,382 of 720,000** client verifications preceded that last
stamp. The upper bound is 81,862. The client can receive and check
the bytes while the server still has a continuation to run. Using
the post-producer stamp as the end of a nested server interval could
give a negative duration for the remaining leg.

## What the clock bounds establish

The [join](../../../idle_buffers/input/adaptive/latency/capture.py)
matches the socket port and ordinal in private scratch files after
shutdown. It subtracts the smallest raw read-minus-send difference
in each launch. The [archive](turns.jsonl.xz) keeps only anonymous
peer groups of ordered integer rows. Each row contains phase, setup,
exchange, read to handler, handler to body submission, submission to
producer return and the normalized gap, with durations in nanoseconds.

Let `outside = exchange − (read to handler) − (handler to submission)`.
For a single launch define `width = min(outside − gap)` across all
73,000 requests, including warmup and sweep. The largest width observed
was 11.576 µs. For one shared offset x between 0 and width,

- Time before the read is `gap + x`.
- Time after submission is `outside − gap − x`.
- A producer stamp is definitely later than verification if its
  duration since submission exceeds `outside − gap`. It is possibly
  later if that duration exceeds `outside − gap − width`.

[Span.lean](../../../idle_buffers/input/adaptive/latency/Span.lean)
derives the per-request bounds. [Bound.lean](Bound.lean) proves
that changing x moves exactly K × x ticks between the two sums for a
fixed set of K requests, conserves the total and gives the two strict
overlap tests. It assumes clocks with equal rates and one constant
offset per launch. Correct matching, instrumentation, tail selection
and the two runtimes remain trusted.

In a [separate control](check.py), the client paused 25 ms before
writing one request and 25 ms after checking another in the final
sweep. The corresponding lower bounds were 25.654 and 25.933 ms.
Both exceeded the original 20 ms requirement.

Reviewer `allocation_review` independently recomputed the 34/36
window result and the overlap bounds from the cc0694d5 archive and
checked the Lean proof in a separate export. This review used the
same observations and did not repeat the socket traffic.

## Reproduce

Use the [parent environment](../#reproduce) on Linux with the
[16a7fa05 server](https://github.com/davidfowl/wirelab/tree/16a7fa05/src/csharp)
and Lean 4.19. From the repository root, replay all observations with

```sh
source env.sh
m=bench.csharp.cpu.runnable.tail
python -m "$m.report"
python -m unittest "$m.test_tail"
lean -DwarningAsError=true bench/csharp/idle_buffers/input/adaptive/latency/Span.lean
lean -DwarningAsError=true bench/csharp/cpu/runnable/tail/Bound.lean
```

For fresh loopback runs use an empty work directory. The regular client
and the two-delay control have separate binaries.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
lock=../scratch/wire/timing.lock
python -m "$m.build" "$work"
flock "$lock" unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.capture" "$work" "$work/turns.jsonl.xz"
flock "$lock" unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.check" "$work"
python -m "$m.report" "$work/turns.jsonl.xz"
```
