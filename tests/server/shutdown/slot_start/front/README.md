# Where did the first queued reply spend its time?

[Can the first reply and last handler both be prompt?](budget/) ·
Both original runs failed the memory check. Two [follow-up runs](budget/accounting/)
met the timing targets and strict .NET peak check. Keep the registration gate.

[Does it help to start on a pool thread?](caller/) · Timing from the
listener call can hide the time the host spent waiting to invoke it.
None of 24 full-queue comparisons improved both the first reply and
last handler entry.

[Fresh processes](cold/) · One private GET moved work ahead of the first
client. Across 24 comparisons it always shortened the client wait and
never clearly reduced total time from process launch to first reply.

**Keep the current C# gate.** None of the experiments reduced front
latency consistently across both orders and readers. The [earlier delay](../#repeat-without-other-project-jobs)
remains visible. [#234](https://github.com/davidfowl/wirelab/issues/234)
accepts the local startup cost under a reviewed budget.
These are listener startup costs. They do not measure steady-state throughput.

[Separate-process comparison](PLACEMENT.md) · With 128 queued requests
the gate delayed front handler entry in all 12 repeated comparisons.
Only four showed a clear delay at the client. The other eight remained
inconclusive against the variation between identical binaries.

[Per-slot ValueTask experiment](SIGNAL.md) · In 12 full-queue comparisons
the candidate never clearly improved front handler entry. The useful
result was a new check for disagreement during stop. It runs on the
shared gate and the candidate in the native verification suite.

[Pooled workers](POOL.md) · A single owner joined each worker exactly once
in the model. The private build allocated more bytes in all four comparisons
and did not consistently improve first-handler latency.

[Worker registration](REGISTRATION.md) · Passing the index and slot
explicitly saved 40 bytes per worker at startup. Across two series
with 128 queued requests it never clearly improved front reply time.
An [ownership check](identity/) also caught the wrong slot and index
even when both arguments agreed with each other.

[First accept on the launcher](first_accept/) · The first socket arrived
earlier in 14 of 24 full-queue comparisons. The next step to session
entry took longer in all 24. Only two replies clearly improved.

[Groups of eight](groups/) · Releasing 16 groups from the launcher
improved three of 24 full-queue reply comparisons and regressed five.
Swapping two groups exposed a gap in tests that checked only the final
decision. We now check which signal each worker awaited.

## A write and a read can finish in either order

The front connection is the first one the client queued. It may reach a
handler after another connection. In [the CPU-pinned run](pinned.jsonl),
the shipping gate recorded these process medians with 128 queued GETs.
Times are in ms from the call to ListenGracefullyAsync.

| Reader and order | Aggregate starts | Release starts | Front handler | Begin write | Write await returns | Client sees full reply | Last handler |
|---|---:|---:|---:|---:|---:|---:|---:|
| Shared, forward | 0.073 | 0.075 | 0.199 | 0.214 | 0.257 | 2.899 | 6.216 |
| Shared, reverse | 0.093 | 0.097 | 0.262 | 0.278 | 0.299 | 5.499 | 8.468 |
| Dedicated, forward | 0.089 | 0.092 | 0.237 | 0.252 | 0.297 | 0.481 | 6.473 |
| Dedicated, reverse | 0.088 | 0.090 | 0.223 | 0.238 | 0.277 | 0.366 | 6.129 |

In the second row the median **paired** interval from write resumption to
client observation was 4.298 ms. Subtracting column medians gives a different
answer. This interval includes transport and scheduling. We cannot recover
kernel send time from either sample.

Across all 2,000 measured cycles the reader recorded a full response before
the server resumed its write in 122. In 314 of 1,400 gated cycles a handler
entered before the launcher finished signalling. A test that ordered these
events would reject valid executions. [Replay](report.py) checks only the
required order, including publication beginning before the first handler.

## Which change helped?

[The first comparison](first.jsonl) split slot zero onto a separate signal
or moved Serve outside the worker to pass its state explicitly. Neither
beat the shipping gate in both shared-reader passes with a full backlog.
The [grouped comparison](wave.jsonl) released one worker, then two, then
four and so on. Each group leader signalled the next before testing for
stop. Here are median front reply times in ms, forward / reverse.

| CPU placement | Reader | GETs | Shipping | Grouped |
|---|---|---:|---:|---:|
| Inherited | Shared | 1 | 0.772 / 0.357 | 0.548 / 0.641 |
| Inherited | Shared | 128 | 1.810 / 0.412 | 0.936 / 0.966 |
| Inherited | Dedicated | 1 | 1.135 / 0.311 | 1.215 / 0.594 |
| Inherited | Dedicated | 128 | 1.134 / 0.362 | 0.638 / 0.397 |
| CPUs 0 and 1 | Shared | 1 | 0.378 / 0.459 | 0.693 / 0.744 |
| CPUs 0 and 1 | Shared | 128 | 2.899 / 5.499 | 3.712 / 3.343 |
| CPUs 0 and 1 | Dedicated | 1 | 0.184 / 0.646 | 0.361 / 0.325 |
| CPUs 0 and 1 | Dedicated | 128 | 0.481 / 0.366 | 2.333 / 2.310 |

With affinity restricted, grouped release delayed the last handler in
all four full-backlog comparisons. In the forward shared-reader pass
the p95 front reply rose from 5.89 to 10.78 ms and mean CPU per cycle
rose from 38.8 to 66.1 ms. Allocations averaged 3.071 and 3.063 MB.
Each p95 is the 24th of 25 ordered samples. Treat these small samples
as diagnostics. They do not establish a tail budget or a minimum cost.
The [previous loop](../#two-failure-points) lacks startup ownership
and remains a negative control even when it is faster.

## The stop rule a speed test missed

[The model](model/) predicts a stranded second slot if the leader checks
cancellation before waking its followers. [Wave.cs.in](Wave.cs.in) stops
the listener immediately before publication. When slot zero exits, the
next decision must already be visible. In all 14 multi-slot trials of
the altered build it was absent and the listener was pending. The test
then released the waiting groups for cleanup. Both one-slot trials passed.
The unaltered candidate passed all 16. No timeout counts as detection.

Reviewer `first_checks` independently replayed 600 recorded cycles and
reran 32 stop schedules at [2ac486a](https://github.com/davidfowl/wirelab/commit/2ac486a).
Resolving the final group **false** still passed all 16 positive stop
schedules there. The test now checks the decision value too. The
`wave-falseLast` control must fail at two slots.

The grouped candidate also passed 1,000 seeded listener schedules including
idle recovery, 48 startup traces with Lean checks, and the extra-worker
control. Launch failures and pre-publication stops left the backlog for a
replacement. Holding a worker delayed return in all 18 schedules. Removing
the joins exposed all 18 early returns. These checks do not prove scheduler
fairness or validate arbitrary host synchronization contexts.

## Reproduce

Linux x86-64, .NET SDK 11.0.101, four CPUs of quota on a shared host,
inherited affinity 0–4. All measurements used the library at dd38c20.
[Variants](variants.py) change disposable builds only. Use ephemeral
loopback ports, source `env.sh` and run from the root. Run measurements
separately from the correctness checks.

```sh
export DOTNET_PROCESSOR_COUNT=2
probe=tests.server.shutdown.slot_start.front
python -B -m "$probe.run" first > /tmp/first.jsonl
python -B -m "$probe.run" wave > /tmp/wave.jsonl
taskset -c 0,1 python -B -m "$probe.run" wave > /tmp/pinned.jsonl
python -B -m "$probe.report" wave /tmp/pinned.jsonl
python -B -m unittest "$probe.test_report"
python -B -m "$probe.model.check"
python -B -m "$probe.check"
```

Each [process](Front.cs.in) uses 128 slots with one GET and then 128 GETs,
five warmups and 25 measured cycles per queue size. The clients and server
share a process. One reader shares the thread pool. The other uses a
dedicated thread. Both are armed before launch. All sockets stay open until
all replies arrive. The process CPU and managed allocation deltas include
clients, setup, instrumentation and drain. Processes run in both orders.
Each row stores raw monotonic offsets in ns, including the start of slot
setup, aggregate creation, publication and return. Grouped publication
measures only the initial signal. No artificial delay or change to the
shipping library is used to improve timing.
