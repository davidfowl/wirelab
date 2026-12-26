# How much of the first reply interval could the reader spend waiting for CPU?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Earlier write estimates](../cost/)

Keep the [listener contract](../../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)
and the original whole-response and last-handler checks. The server's
first write may resume after the reader has already seen the full reply.
Measure time spent runnable and CPU used by the reader around receipt.
Keep the two reader placements and report probe cost. Expect that
charging the entire time after write start to the server can overstate
server work. Counters spanning both sides of write start can bound a
contribution under clock assumptions. They cannot locate individual
descheduling events. Preserve any inconsistent samples.

## Follow-up before repeating

In the first comparison the sum of execution and runnable time from
`/proc/thread-self/schedstat` exceeded the entire outer sampling
window in 588 of 900 full-queue launches. Keep these rows. Test whether
reading `thread_time_ns()` on the same thread inside the same pair of
brackets reduces this count. Keep both readings. A fitting sum alone
cannot show that runnable time accrued within this window.

## Where the clocks sit

[Capture](capture.py) wraps [the same exchange](../../../placement.py)
and retains the original receive timestamp, complete reply check and EOF
check. Read `/proc/thread-self/schedstat` after queuing all requests
and before telling the server to start, then again after stamping the
front reply and before validating Date, reading followers or closing
sockets. There is no extra file read between the receive marker and
`recv`. The [server](../../../variants.py) records the start and resumption
of the one combined response write. Resumption and receipt can occur
in either order.

Each measured launch stores two `readerClock` samples. Fields are
monotonic nanoseconds before and after the probe relative to listener
start, cumulative thread execution and runnable wait in nanoseconds,
and cumulative timeslices. The paired run adds cumulative thread CPU
nanoseconds from `thread_time_ns()` after each file read. The window
runs from the first opening timestamp through the last closing timestamp.
It includes the probes, client signaling, listener setup, scheduling,
socket I/O and time blocked waiting for data. The server can run
concurrently with the client.

[Replay](replay.py) tests the accounting assumption separately for each
clock. If execution plus runnable wait exceeds that window, no additive
split exists. These samples remain in the archive and in all original
comparisons. For the rest, let the span run from write start to complete
receipt. The least runnable wait within the span is the total wait minus
all time outside, floored at zero. The most is the smaller of wait and
span. [Lean](Window.lean) proves the bounds and individual attainability
for CPU, wait and their sum under disjoint, additive accounting on one
thread. Different extreme values need not hold together. It assumes
that each charge belongs to this window. It cannot show when the kernel
updated a counter.

## What changed when we measured the same launches two ways?

[Original](first.jsonl) and [paired](thread.jsonl) each contain 1,800
measured launches. For the 900 launches with 128 requests queued, the
table pools both shipping controls and the experimental owner yield.
Each row covers 450 launches. The last two rows use the same requests,
timestamps and runnable counters as the preceding two. All durations
are medians in microseconds. Probe time is the sum of the two sampling
brackets, outside the write-to-receipt span. It excludes other overhead
such as decoding the counters.

| Run and CPU clock | Reader CPUs | Sum exceeds window | Wait observed | Wait required in span if feasible | Span | CPU | Wait | Probes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original schedstat | Shared | 313 | 380 | 29 | 218 | 1,841 | 289 | 167 |
| Original schedstat | Separate | 275 | 74 | 3 | 93 | 1,965 | 0 | 144 |
| Paired schedstat | Shared | 354 | 400 | 22 | 161 | 1,905 | 248 | 168 |
| Paired schedstat | Separate | 250 | 70 | 0 | 89 | 1,882 | 0 | 159 |
| Paired thread CPU | Shared | 0 | 400 | 141 | 161 | 133 | 248 | 168 |
| Paired thread CPU | Separate | 0 | 70 | 2 | 89 | 136 | 0 | 159 |

In the paired full queues, the execution counter alone exceeded wall
time in 490 launches. Using direct thread CPU made all 900 sums fit.
This does not establish that the runnable counter updated at either
endpoint. In the one-request controls the sums exceeded their windows
in 257 of 900 original launches and 302 of 900 paired launches using
schedstat, zero with the paired direct clock.

## Did the server spend all that time writing?

In paired process 28, full-queue sample 20 (both zero-based), the
candidate started writing at 0.429 ms and resumed at 0.449 ms.
The reader entered its receive at 10.054 ms and saw the full reply at
10.072 ms. Its runnable wait counter rose by 10.475 ms over a 10.730 ms
sampling window by the recorded counters. Under the additive assumption
at least 9.388 ms of the 9.643 ms span falls in reader wait. The
server-side timestamps alone already put the read more than 9 ms
after write resumption. They do not tell us when the bytes arrived.

With 128 queued requests the paired reader entered after write
resumption in 48 of 450 shared launches and zero of 450 separate
launches. In 47 of the same 900 launches the opposite extreme occurred.
The client saw the full reply before the server stamped resumption.
Do not infer a transport duration by subtracting one of these markers
from the other.

Using the [existing two-control rule](../../../placement.py), the
candidate accepted earlier in 3 of 12 full-queue comparisons in the
original series and 9 of 12 in the paired series. Complete front replies
improved in **zero** and regressed in four and five respectively.
Last handlers started later in three and four. Keep the shipping gate
and the [simulation failures](../). The reader probes themselves can
cost as much as the span, and other offline checks ran concurrently
on the host. This experiment cannot set a startup budget. Next test
an already waiting reader with independent capacity.

## Checks and reproduction

Reviewer native_build replayed both archives from a separate checkout
at [4a638c17](https://github.com/davidfowl/wirelab/commit/4a638c17)
and independently counted the infeasible sums and positive wait bounds.
The reviewer changed a whole-process CPU total to one nanosecond and
replay accepted it. A [regression](test_window.py) now requires that
total to cover the direct reader CPU delta from the first opening
through the last closing sample, including gaps between the 25 launches.
Assume consistent process and thread CPU clocks. This test cannot
authenticate plausible counter edits. The reviewer did no live repeat.

Use Linux with CPUs 0–3, SDK 11.0.101, Python 3.12, Lean 4.19 and
the pinned TLC jar. Both series used the same .NET library sources at
3754a5eb and Release builds with server GC. The listener uses CPUs 0–1.
The reader uses those CPUs or 2–3. The native captures ran serially
on ephemeral loopback ports because namespace creation was denied.
The second capture adds the direct clock and rebuilds both variants.
Compare clocks **within** this paired run.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.slot_start.front.first_accept.followers
r=tests/server/shutdown/slot_start/front/first_accept/followers/reader
python -B -m unittest "$p.reader.test_window" "$p.reader.test_capture"
python -B -m "$p.reader.replay" "$r/first.jsonl"
python -B -m "$p.reader.replay" "$r/thread.jsonl" --thread
python -B -m "$p.replay" "$r/first.jsonl"
python -B -m "$p.replay" "$r/thread.jsonl"
python -B -m "$p.model.check"
python -B tools/netns.py python -B -m "$p.reader.capture" > /tmp/reader-first.jsonl
python -B tools/netns.py python -B -m "$p.reader.capture" --thread > /tmp/reader-thread.jsonl
```
