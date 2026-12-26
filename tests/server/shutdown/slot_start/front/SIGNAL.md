# Can a launch decision get lost during stop?

**Keep one shared task.** In the [C# listener](../../../../../src/csharp/Server.cs)
every connection slot awaits the same startup decision. In a private build,
each [idle slot](Signal.cs.in) instead implements a one-shot
`IValueTaskSource<bool>`. The launcher can signal each slot without building
a shared list of continuations. That did not make the first handler faster.
It also added an obligation to deliver the same decision to every worker
even when stop interrupts the loop.

## How the wrong decision can look correct

Consider a borrowed listener with two slots. Both workers have registered
and the launcher owns the aggregate task. The following execution is
possible in a deliberately altered per-slot build.

```mermaid
sequenceDiagram
    participant L as Launcher
    participant A as First worker
    participant B as Second worker
    L->>A: Start
    Note over L,B: Stop requested before either worker runs
    L->>B: Reject (altered build)
    A-->>L: Saw start, then stop. Exited.
    B-->>L: Saw rejection. Exited.
    Note over L,B: Both joined. Neither attempted an accept.
```

The caller sees a clean stop. Both workers are done. Yet they disagree on
whether registration succeeded. Checking the value returned by each await
catches the mistake. If the launcher instead skips the second signal, the
second worker stays pending. The test checks the exact missing worker,
then releases it for cleanup. A timeout cannot pass this check.

The [probe](Fanout.cs.in) queues callbacks on a controlled synchronization
context. For the shared gate it requests stop on the first Post. For the
per-slot build it requests stop immediately after signalling slot zero.
Only after publication does the test run the posted work. A separate
schedule makes aggregate construction fail. There every parked worker
must receive false and the caller must receive the original exception.

| Compiled check | Shared task | Per-slot signal |
|---|---:|---:|
| Stop during release, all workers see true | 10 passed | 10 passed |
| Failed aggregate, all workers see false | 10 passed | 10 passed |
| Ignore stop and call AcceptAsync once | 10 caught | 10 caught |
| Last worker sees false after success | — | 8 caught |
| Last worker left pending after success | — | 8 caught |

Both ordinary and graceful listeners ran with 1, 2, 3, 8 and 128 slots.
The last two rows require at least two slots. The late-attempt control
bypasses the loop guard once on slot zero with a cancelled token.
It must reach the accept site exactly once, even though no socket is
handed to the application. The first draft expected
one callback for every slot even in the missing-signal control. The probe
now expects one fewer callback there and verifies the remaining task,
listener and decision before and after cleanup.

After the message storage changes at [eb8d8eb](https://github.com/davidfowl/wirelab/commit/eb8d8eb)
we reran these 76 schedules. The measurements below and longer lifecycle
run stay tied to the earlier library revision.

The [model](model/#can-all-workers-exit-and-still-disagree) checks other
interleavings. The compiled probe assumes the pinned runtime posts the
continuations to the captured context, and that posting succeeds. A host
that runs Post inline, throws or stops servicing its queue is outside this
result. The per-slot source is never shared between workers or reused for
another launch. Its extra fields live for the lifetime of the idle slot.

## Did the change earn its cost?

[1,800 measured cycles](signal.jsonl) at [077ab86](https://github.com/davidfowl/wirelab/tree/077ab86)
used the [separate-process method](PLACEMENT.md) and the same timing probes
for both builds. Each three-process group compared the per-slot candidate
against two runs of one shipping binary. The candidate took each position,
in both orders. Each process ran one and 128 queued GETs, five warmups and
25 measured cycles each. CPU and managed allocations cover the server
process including instrumentation, setup and drain.

For the full backlog, the candidate reached the front handler earlier in
zero of twelve groups, later in four, and inconclusively in eight. It
delayed the last handler in six. The front reply improved in one group,
worsened in three and was inconclusive in eight. We required improvement
in both CPU placements without delaying the last handler. The candidate
failed that test. The old loop that accepts before registration played no
part in this comparison.

| CPUs | Signal | Front handler µs | Front reply p95 µs | Last handler µs | CPU ms/cycle | Managed bytes/cycle |
|---|---|---:|---:|---:|---:|---:|
| Shared | Shared task | 354.0 | 6,717.1 | 9,342.4 | 34.4 | 2,830,712 |
| Shared | Per slot | 385.2 | 5,821.3 | 10,703.2 | 43.1 | 2,836,612 |
| Separate | Shared task | 329.3 | 3,526.9 | 7,985.0 | 32.3 | 2,827,422 |
| Separate | Per slot | 332.2 | 5,439.6 | 7,797.0 | 36.6 | 2,827,616 |

Rows show medians across processes. Each process contributes its median
handler timestamps, 24th ordered reply time and mean CPU and allocation
per cycle. The p95 changed direction with placement. Keep the original
budget question in [#234](https://github.com/davidfowl/wirelab/issues/234)
open. These are startup observations on a shared Linux host.

## Reproduce

Use the [same setup](PLACEMENT.md#how-to-check-the-result), Java, the
pinned TLC jar and Lean. Run the last command separately on a quiet host.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
m=tests.server.shutdown.slot_start.front
d=tests/server/shutdown/slot_start/front
python -B -m "$m.placement" --signal --phases --replay "$d/signal.jsonl"
python -B -m "$m.model.check"
python -B -m "$m.check" --fanout
python -B -m "$m.check" --signal
python -B -m "$m.placement" --signal --phases > /tmp/signal.jsonl
```

The longer signal check includes the shorter fanout probe. Before adding
the late-attempt control, the candidate also passed
the [launch, join and replacement controls](../), 1,000 seeded listener
schedules including idle recovery, 48 live startup traces checked with
Lean and the extra-worker control. Only the placement of the publication
trace hook changes for the private per-slot listener. The Lean check
covers the observed schedules. It does not prove the runtime's task
scheduler or ValueTask implementation.
