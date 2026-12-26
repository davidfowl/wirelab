# Is the first request waiting on the server or the reader?

**There is a server cost before the first write.** With 128 requests waiting
at startup, the gated listener reached the front handler and began its
write later in all 12 comparisons. It reached the last handler earlier in
11. A benchmark that observed only the client would have detected a clear
delay in four. Keep the [startup ownership rule](../). [#234](https://github.com/davidfowl/wirelab/issues/234)
remains open for performance work. These results do not set a release budget.

The [earlier experiment](README.md) used one .NET process. Here a
[Python client](placement.py) drives a separate [.NET listener](Listener.cs.in).
The listener always has CPUs 0 and 1. The client shares those CPUs
or runs on 2 and 3. Both processes still share a host and four CPUs of
quota. Different placement does not guarantee timely scheduling.

## What we measured

The client queues one or 128 complete GETs on a borrowed loopback listener
before signalling the server to start. The first connection has a distinct
Host so the server can track it even if another handler runs first.
Every response must have the expected status, a valid IMF-fixdate in Date,
the exact length and body, and no bytes before EOF beyond that response.
All connections stay open until every reply arrives. The client then
half-closes the connections and signals completion. The server must drain.

The [initial run](placement.jsonl) covered 400 cycles in eight processes.
For the [repeat](repeat.jsonl), each group has three fresh listener
processes. One runs the old loop as a failing control. Two use **the same
instrumented shipping binary**. Each runs five warmups and 25 measured
cycles per queue size. The control runs first, middle and last with each
CPU placement. Then the whole sequence runs in reverse. That gives six
groups per placement, 36 processes and 1,800 measured cycles.

The [rule recorded before the repeat](https://github.com/davidfowl/wirelab/issues/234#issuecomment-8089488470)
uses the median of 25 observations in each process. Count a delay only
when both shipping medians exceed the control and even the smaller gap
exceeds the distance between the two shipping medians. Reverse the
inequalities for an improvement. Other outcomes stay inconclusive.
This is a check against run variation, without a confidence level.

| Requests | Event | Later | Earlier | Inconclusive |
|---:|---|---:|---:|---:|
| 1 | Front handler | 5 | 0 | 7 |
| 1 | Complete reply observed | 4 | 0 | 8 |
| 128 | Front handler | 12 | 0 | 0 |
| 128 | Front write starts | 12 | 0 | 0 |
| 128 | Complete reply observed | 4 | 0 | 8 |
| 128 | Last handler | 0 | 11 | 1 |

## Where to look next

Below are medians of process medians in microseconds from the call to
ListenGracefullyAsync with 128 queued GETs. Each control row covers six
processes and each shipping row covers twelve.

| CPUs | Loop | Release begins | Front handler | Write begins | Reply observed | Last handler |
|---|---|---:|---:|---:|---:|---:|
| Shared | Old | — | 185.6 | 199.4 | 320.8 | 15,273.1 |
| Shared | Gated | 93.9 | 295.5 | 313.0 | 563.2 | 8,101.0 |
| Separate | Old | — | 171.3 | 186.6 | 325.9 | 15,414.7 |
| Separate | Gated | 94.2 | 319.7 | 334.5 | 1,203.2 | 7,390.3 |

Compute intervals within each cycle before taking medians. From the start
of slot setup to release took 61.8 and 63.1 µs. From release to the front
handler took another 195.9 and 207.8 µs. That second interval includes
worker scheduling, acceptance, request reading and dispatch. The next experiment
separates those stages. Reverting to
the old loop would allow an accept before registration succeeds.

The client recorded the start of its read after server launch in 180 of
1,800 cycles and after write start in 88. It observed the complete reply
before the server resumed its write in 110. We kept every sample. The
timestamp before recv does not prove the thread entered the kernel then.
Neither side timestamps the kernel send. The synchronous launcher,
different client and extra control pipe also preclude subtracting results
from the earlier single-process run to estimate scheduler cost.

## Was the socket slow to accept?

We [added three timestamps](variants.py) to another pair of disposable
builds and [repeated all 1,800 cycles](phases.jsonl). Each slot records
when it calls AcceptAsync, when its await returns and when it enters
the HTTP session. Only the slot writing the tagged reply contributes
these times. This avoids assuming that the first worker to wake serves
the first connection. The extra probes change the builds. Keep these
measurements separate from the preceding table.

The delay was already visible **before calling AcceptAsync** in all 12
full-queue groups. The duration of the accept itself was longer in two,
shorter in one and inconclusive in nine. Time in the await includes
continuation scheduling. The measurements do not isolate kernel time.

| CPUs | Loop | Setup to release | Release to attempt | Accept | Accepted to session | Session to handler |
|---|---|---:|---:|---:|---:|---:|
| Shared | Old | — | — | 47.6 | 7.7 | 62.7 |
| Shared | Gated | 67.3 | 70.0 | 55.4 | 8.1 | 66.0 |
| Separate | Old | — | — | 53.4 | 7.9 | 66.8 |
| Separate | Gated | 58.1 | 66.2 | 52.3 | 8.2 | 61.8 |

All values are medians of process medians in µs for 128 requests.
The old loop went straight from setup to the attempt in 3.4 and 3.5 µs.
The gated listener registers all workers and owns the aggregate wait
before signalling them. The interval from release to attempt includes
the work to dispatch the front worker. These results point to setup and
dispatch as the next optimization targets. They do not establish that
all of this cost is unavoidable.

## How to check the result

Linux x86-64, .NET SDK 11.0.101, library at [b473c0d](https://github.com/davidfowl/wirelab/tree/b473c0d/src/csharp).
Use a Linux host with CPUs 0 through 3 available, taskset and local TCP.
From the repository root, replay first. To remeasure, run the last six
commands on an otherwise quiet host.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
m=tests.server.shutdown.slot_start.front
d=tests/server/shutdown/slot_start/front
python -B -m unittest "$m.test_placement" "$m.test_report"
python -B -m "$m.placement" --replay "$d/placement.jsonl"
python -B -m "$m.placement" --repeat --replay "$d/repeat.jsonl"
python -B -m "$m.placement" --repeat --phases --replay "$d/phases.jsonl"

python -B -m "$m.placement" > /tmp/placement.jsonl
python -B -m "$m.placement" --repeat > /tmp/repeat.jsonl
python -B -m "$m.placement" --replay /tmp/placement.jsonl
python -B -m "$m.placement" --repeat --replay /tmp/repeat.jsonl
python -B -m "$m.placement" --repeat --phases > /tmp/phases.jsonl
python -B -m "$m.placement" --repeat --phases --replay /tmp/phases.jsonl
```

The process totals separate client CPU from listener CPU and managed
allocations. They include each side's instrumentation, setup and drain.
The reported p95 is the 24th ordered observation of 25. Neither these
tails nor the loopback results qualify sustained traffic.

Linux Stopwatch and monotonic_ns must share the monotonic clock. We
check the order of messages in both directions each cycle. The server
offers its port before the client signals readiness. Every handler must
start before the client signals it has all replies, and the listener must
join after receiving that signal. At [a668f58](https://github.com/davidfowl/wirelab/commit/a668f58)
reviewer `placement_review` reproduced the counts from the raw data and
found that moving the last handler past client completion still passed.
The [regression](test_placement.py) now rejects even a one-nanosecond
violation. This review covered replay only.
