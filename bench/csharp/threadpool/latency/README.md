# Can we give a callback its own turn without losing the latency gain?

[CPU target #295](https://github.com/davidfowl/wirelab/issues/295) ·
[Earlier scheduling experiment](../) · [How we match requests](../../idle_buffers/input/adaptive/latency/)

Keep the current dispatch defaults. One inline socket thread often made
a tiny GET much faster, but a single blocking callback held up every
unrelated request in our progress check. A [temporary build](handoff.py)
moved two callback entry points onto the pool with `await Task.Yield()`.
That got the other requests through in this test. It also made the
server allocate more on every GET.

A [follow-up with backpressure](reuse/) forced the producer to suspend
during an 8 MiB write. The entry handoff alone then stalled all eight
independent requests during a synchronous pause. A check after the
write let all eight complete.

## What happens when one application waits?

We reused the [existing fixture](../../DISPATCH.md) with a two-second
window and eight independent connections. A callback waits for a
signal on stdin either inside the handler or after the response
producer writes its first byte. Entries count complete, checked
replies including EOF **before** that signal.

| Configuration | Async handler | Blocking handler | Async producer | Blocking producer |
|---|---:|---:|---:|---:|
| Default | 8 | 8 | 8 | 8 |
| Zero spins | 8 | 8 | 8 | 8 |
| Inline, one socket thread | 8 | 0 | 8 | 0 |
| Inline with callback handoff | 8 | 8 | 8 | 8 |

All pending responses completed after release. Each cell is one fresh
process. [Stock observations](dispatch.csv) and [handoff observations](handoff-dispatch.csv)
record the managed thread and pool flag at the point of waiting.

A handler handoff alone would leave the producer unaccounted for.
[Application.cs](../../../../src/csharp/Application.cs) can await a
response head write before [HttpResponseBody.cs](../../../../src/csharp/HttpResponseBody.cs)
calls the producer. The experiment yields before the buffered handler
and again at producer entry, with the original deadline still running.
The client can still make a later body write suspend. Under inline
dispatch its continuation could run on the socket thread. These
observations give no guarantee of isolation or pool availability.
The experiment does not cover borrowed or streaming request handlers.

## How much time did it save?

The [first series](plain.csv) rotates four senders through 1,000
persistent sockets. At most four requests are outstanding. Each GET
returns three bytes. These runs use the stock 8 KiB reader with no
per-request probes.

| Setting | CPU µs/GET | GET/s | p50 µs | p99 µs | B/GET | PSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| Default | 93.85 | 13,666 | 158 | 2,180 | 384 | 68.91 |
| Same build again | 96.58 | 13,449 | 171 | 2,301 | 384 | 68.40 |
| Zero spins | 78.72 | 16,406 | 147 | 1,914 | 384 | 68.38 |
| Inline, one thread | 37.61 | 28,752 | 106 | 722 | 384 | 66.76 |

Inline reduced CPU by 61.3% and p99 by 69.4% at the median of the
eight paired changes. Both beat both controls in seven rounds. In
round two CPU **rose 76.5%** and p99 **rose 120.7%**. Zero spins
reduced paired CPU by 23.0% and p99 by 24.3%, beating both controls
in four and five rounds respectively. Even the two defaults differed
by up to 2.63× on p99. These numbers depend on host scheduling.

### What survived the handoff?

The [second uninstrumented series](handoff.csv) replaced zero spins
with the temporary build. Only the buffered handler yield runs on
the measured GET. The producer yield is exercised by the separate
progress check.

| Setting | CPU µs/GET | GET/s | p50 µs | p99 µs | B/GET | PSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| Default | 70.62 | 18,496 | 143 | 1,569 | 384 | 68.46 |
| Same build again | 111.52 | 12,036 | 190 | 2,605 | 384 | 68.90 |
| Inline with callback handoff | 100.71 | 13,021 | 162 | 2,328 | 720 | 81.17 |
| Inline, one thread | 46.12 | 24,583 | 108 | 859 | 384 | 66.81 |

The handoff raised paired CPU by 5.3% and p99 by 8.3%. It beat both
defaults once on CPU and twice on p99. Inline alone still reduced
paired CPU by 45.6% and p99 by 61.1%. A yield on every handler call
gave up the measured benefit and added about 336 allocated bytes per
GET. The allocation counter includes diagnostics and does not name the
allocating method. Keep the handoff out of the shipping library.

### Which part changed?

A separate [instrumented series](timed.jsonl.gz) ran the four original
settings. The table reports medians of per-launch p99 bounds in µs.
The three percentiles can describe different requests. Do not add them.

| Setting | Client starts write to first observed read | Read to reply submission | Submission to checked reply |
|---|---:|---:|---:|
| Default | 1,448–1,462 | 286 | 727–741 |
| Same build again | 1,293–1,306 | 257 | 802–815 |
| Zero spins | 955–969 | 223 | 517–530 |
| Inline, one thread | 626–637 | 94 | 536–545 |

The inline upper bound on time to first read was below both default
lower bounds in four of eight rounds. Zero spins cleared that bar in
five. This interval includes client execution, transport and runtime
scheduling on both sides. The middle interval includes any time the
server spent descheduled. The clocks cannot attribute a delay to a
specific thread. Instrumented and ordinary clients differ in timing,
bookkeeping and the final sweep. Compare settings within each series.

The [clock model](../../idle_buffers/input/adaptive/latency/Span.lean)
bounds each duration under the assumption of matched turns and
equal-rate clocks with one constant offset per process pair. The
[rank proof](Rank.lean) checks that a common shift preserves sorted
order and the same bounds hold at any rank, even if the minimum is
from a warmup turn. The [report](report.py) uses rank
floor(99 × (n − 1) / 100) before conversion to µs. The proof does
not validate the compiled probes, pairing, clocks or Python. Reviewer
`allocation_review` independently calculated the first series' CPU
and p99 changes and the instrumented inbound bounds from the archives.

## Reproduce

Recorded on Linux x86-64 with the [6d0ee54b server](https://github.com/davidfowl/wirelab/tree/6d0ee54b/src/csharp),
.NET SDK 11.0.101, runtime 11.0.1, server GC, Go 1.27.5, Lean 4.19 and
Python 3.12. Shared host with a four-CPU quota, client on CPUs 0–1,
server on 2–3. The callback fixture shared CPUs 2–3 with its driver.
No forced GC. The [launcher](run.py) rejects inherited dispatch
overrides. Zero spins sets `DOTNET_ThreadPool_UnfairSemaphoreSpinLimit=0`.
Inline sets both `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` and
`DOTNET_SYSTEM_NET_SOCKETS_THREAD_COUNT=1`. This is a combined
process-wide setting. We did not independently fix the default socket
thread count or measure individual thread assignments.

Each series has eight rounds of four fresh processes. Each treatment
occupies each position twice. Every ordered pair of neighbors occurs
twice within rounds. Each process serves 12,000 warmups, 20,000 timed
GETs and a final GET on every original connection. All 3,168,000 replies
passed, including 1,920,000 timed requests. Each paired change compares
one launch with the arithmetic mean of the two defaults in that round.
The tables show medians of absolute values. The percentages are medians
of paired changes.

[Ordinary counters](../../idle_buffers/capacity/run.py) cover server CPU
and .NET allocated bytes over the measured batch plus control overhead.
PSS apportions shared pages and is sampled before the final sweep.
Latency starts after taking a socket from the queue. The compressed
archive stores round, position, setting and [normalized socket groups](../../idle_buffers/input/adaptive/latency/#replay-and-reproduce).

Replay from the repository root with

```sh
source env.sh
q=bench.csharp.threadpool.latency
python -m unittest "$q.test_report" bench.csharp.idle_buffers.input.adaptive.latency.test_report
lean -DwarningAsError=true bench/csharp/threadpool/latency/Rank.lean
lean -DwarningAsError=true bench/csharp/idle_buffers/input/adaptive/latency/Span.lean
python -m "$q.report"
python -m "$q.report" --timed
python -m "$q.report" --handoff
python -m "$q.dispatch"
python -m "$q.dispatch" --handoff
```

To generate fresh samples, use a new directory, at least 1,024
descriptors per process and an isolated Linux loopback network.
Coordinate concurrent measurements with the same lock file.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
lock=../scratch/wire/timing.lock
python -m "$q.build" "$work"
for mode in plain timed
do
    args=()
    if test "$mode" = timed; then args+=(--timed); fi
    flock "$lock" unshare --user --map-root-user --net python tools/netns.py python -m "$q.run" "$work" "${args[@]}"
done
dotnet build tests/library/csharp/Checks.csproj -c Release --disable-build-servers \
    --artifacts-path "$work/artifacts" -o "$work/publish"
flock "$lock" unshare --user --map-root-user --net python tools/netns.py \
    taskset -c 2,3 python -m "$q.dispatch" "$work/publish/Checks.dll" > "$work/dispatch.csv"
python -m "$q.handoff" "$work"
flock "$lock" unshare --user --map-root-user --net python tools/netns.py \
    taskset -c 2,3 python -m "$q.dispatch" --handoff "$work/plain/handoff/publish/Checks.dll" > "$work/handoff-dispatch.csv"
flock "$lock" unshare --user --map-root-user --net python tools/netns.py python -m "$q.run" "$work" --handoff
python -m "$q.report" "$work"
python -m "$q.report" "$work" --timed
python -m "$q.report" "$work" --handoff
```
