# Can a smaller set of idle waiters avoid later worker heap growth?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Cold GET control](../cold_get/)

## Plan before measurement

Keep 64 workers, all connection and credit limits, no warmup, the
cold 10% growth and startup plus 64 MiB peak limits. Preserve all
earlier failures, client and server clocks, reply checks, progress,
deadlines and drain. No change to framing, ordering or ownership.
A worker may block. An idle worker must still be able to receive
the next event, even when 63 other workers are busy.

In a disposable copy, limit entry to the shared epoll wait to indices
below busy + 2. Admit a further index on every event that takes a
worker away. Already waiting workers can still take events. Wake all
sleepers at final shutdown. Count only genuine event waiters as free
for the existing reader and writer patience checks. Compare cold
reused and fresh GETs and the one-byte upload control on the same
driver. Reject any loss of availability or missed limit. Leave
shipping code untouched.

## What changed in the disposable listener?

The [ordinary room](../../../../../src/rattle/src/room.rs) lets every worker
enter `epoll_wait`. First use of each task can add a thread heap,
stack pages and faults, including after quiet reading one. The
[earlier cleanup guard](../keep_one/) changed what a worker did
after serving a connection. Try limiting which idle workers enter
the wait in the first place. A hard cap of two workers would
strand other guests behind two blocked handlers.

[The patch](idle.patch) uses one mutex for the busy count and final
stop flag, and a condition variable per worker index. Increment on a
non-bell event before dispatch. Wake the newly eligible index under
the lock. Decrement on returning to the wait loop, including after
a stale event. A directly handed-over guest keeps the same busy
worker. Being eligible does not cancel an existing wait. Neither
the mutex nor a condition-variable wait spans a socket operation.
The final ring wakes sleepers and leaves the ordinary permanent
bell in epoll. It occurs after the normal stop and cleanup decision.

The cost includes two gate entries per dispatched event and a
possible futex wake, even when no task is asleep on that index.
The [pinned condition variable](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/lang/rust/sync/condvar.rt#L54-L74)
reads its notice counter before unlocking and rechecks a predicate
after relocking. Assume reliable notification, no counter wrap while
a waiter unlocks and sleeps, valid indices, successful startup and
no worker unwinding. The narrower actual `free` count can also
change when the existing [reader](../../../../../src/rattle/src/room.rs#L357)
and [writer](../../../../../src/rattle/src/lib.rs#L317) park.
This experiment cannot isolate the cost of notifications alone.

## Can blocked handlers still use all the workers?

[Lean](Eligible.lean) counts distinct registered busy indices. If
that count is accurate, the eligible prefix contains at least
min(2, total − busy) indices without a busy registration. Incrementing the count
opens at most one new index, the new count plus one. Such an index
can be checking the gate, already waiting on epoll or returning
from it. There is no promise of immediate CPU time.

[TLC](Gate.tla) visited 1,940 states allowing independent returns,
then 1,082 requiring all four workers to book an event before any
can return. Each falls asleep only outside the eligible set.
The model rechecks the count and eventual exit, including a final
ring racing pending events. Assume weak fairness for each worker's
next step and the final ring, sufficient events, eventual handler
completion once released and successful system calls. Returning
and rechecking are separate model steps. The model combines the
stop flag and its notifications. It omits I/O, the original room
ledger, deadlines, scheduling delays and memory.

[Faults](model.py) caught waking one index too late, skipping the
final wake and omitting the decrement. A stronger assertion fails
on the intended policy. After one event, two more workers enter
the wait. The first finishes and re-enters too. Three can then
be waiting. This rule governs entry only.

A [separate handler](hold.patch) uses a barrier for exactly the
configured worker count. The [driver](capture.py) sends requests on
one or 64 connections. For 64 it withholds the last send for a
50 ms check that none of the other sockets is readable. Verify a
single barrier leader, the exact markers, fixed lengths, two rounds
of ordered replies on those connections, EOF and graceful drain.
The barrier itself requires all workers to enter before any can
leave, assuming normal synchronous execution. A pause alone would
not prove 63 workers had reached the barrier. Neither measured
listener includes the barrier or its route.

## What repeated?

**Keep the existing listener.** Both [first](first.jsonl) and
[reverse](review.jsonl) captures exited 1. Codex root independently
ran the reverse order on [e4f2cf93](https://github.com/davidfowl/wirelab/commit/e4f2cf93)
with the same binaries. Both capacity checks drained. The leader
was connection 0 with one worker and connection 63 with 64 workers
in both waves of each run. Both timed builds passed the ordinary
route, credit, reuse and graceful stop preflight.

The [cold driver](../cold_get/) sends 320 checked GETs per period
on reused or fresh connections. Tiny keeps 40 GETs, eight one-byte
chunked uploads and eight refusals. Each row is a cold process
with three periods. Idle is the candidate. Readers count tasks
that have read bytes, including probes. CPU covers the whole
server process per success. Driver numbers measure thread CPU
and runnable wait during active traffic. Latency is the worst
period GET p99.

| Series | Work | Arm | Quiet KiB | Growth | Readers | Server µs | p99 ms | Driver CPU / wait ms |
|---|---|---|---|---:|---|---:|---:|---:|
| first | reuse | ordinary | 2764 → 2836 → 2908 | 5.2% | 21 → 22 → 23 | 206.0 | 27.11 | 118.8 / 40.8 |
| first | reuse | idle | 2620 → 2740 → 2804 | 7.0% | 18 → 20 → 21 | 106.2 | 10.93 | 73.1 / 3.4 |
| first | tiny | idle | 3636 → 3792 → 3824 | 5.2% | 36 → 38 → 38 | 1735.6 | 45.37 | 107.3 / 65.3 |
| first | tiny | ordinary | 3700 → 3872 → 3956 | 6.9% | 38 → 40 → 40 | 1349.0 | 72.94 | 138.9 / 33.3 |
| first | reconnect | ordinary | 3628 → 3688 → 4084 | 12.6% | 36 → 37 → 44 | 392.7 | 28.35 | 404.1 / 61.2 |
| first | reconnect | idle | 3240 → 3864 → 3864 | 19.3% | 28 → 39 → 39 | 278.2 | 25.0 | 381.7 / 37.8 |
| review | reconnect | idle | 3448 → 3792 → 3792 | 9.977% | 32 → 38 → 38 | 228.6 | 23.89 | 300.2 / 62.9 |
| review | reconnect | ordinary | 3540 → 4332 → 4840 | 36.7% | 34 → 48 → 57 | 247.5 | 28.07 | 297.8 / 60.8 |
| review | tiny | ordinary | 3648 → 3748 → 3780 | 3.6% | 37 → 37 → 37 | 463.0 | 19.58 | 39.5 / 19.4 |
| review | tiny | idle | 3284 → 3744 → 3820 | 16.3% | 29 → 37 → 38 | 938.2 | 25.69 | 55.1 / 41.8 |
| review | reuse | idle | 2440 → 2832 → 2900 | 18.9% | 14 → 21 → 22 | 123.7 | 9.92 | 52.5 / 10.0 |
| review | reuse | ordinary | 2712 → 3100 → 3108 | 14.6% | 21 → 28 → 28 | 119.7 | 46.85 | 159.8 / 16.4 |

The candidate had fewer first-period readers in every pair and
lower final RSS in five of six. A smaller starting footprint can
make relative growth worse. On fresh connections the candidate
added 11 readers in the second period of the first series and
six on repeat. The first missed even though the final reading
was 220 KiB lower than ordinary. The repeat passed by less than
one page. The raw increase was 344 KiB on 3,448 KiB, displayed
as 10.0% by the existing summary. Adding one 4 KiB page in a
[control](test_activation.py) caused replay to reject a missing
failure. Both arms missed in three of six starts.

Fresh-connection CPU and p99 decreased in both orders. Reuse CPU
changed direction. Tiny CPU increased in both orders and tiny p99
changed direction. There were 8,256 successes and 96 expected
refusals, zero observed reply errors and full credit at every quiet
check. All steady clients completed their expected work. The slowest
small GET took 72.94 ms. Sampled peaks stayed at or below 4,840 KiB
against allowances of at least 67,112 KiB. A gap of up to 35.93 ms
can hide a short peak.

[Replay](replay.py) checks order and executable identity before
applying the existing single-build checks to each arm. A changed
leader index within the valid range still passes. No per-handler
timeline was recorded. Only two pairs per workload on shared CPUs.
These observations cannot qualify the candidate or establish
sustained performance. The original partial, mixed and cold misses
remain open. A next experiment could reduce unnecessary wakeups by
checking which newly eligible workers actually went to sleep,
then measure whether that reduces tiny CPU without losing progress.

## Reproduction

Use Linux x86-64 and the native compiler at
[3237c149](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56).
The unmodified executable is the [previous build](../shared_stage/#reproduce-on-linux-x86-64),
same src/rattle tree `da4732ba31fa066cde30adc8c03626357a8a0e5d` as
17c0eade. The two new executables used the same audited cached
Bazel graph with fresh http11 Interface through Typing and soak
Bodies through Publish. The separate control reused the candidate
http11 results. An initial scratch copy stopped before typing
completed and was repeated after that stage. Reused component
libraries, graph extraction, compiler and host remain trusted.
No new bootstrap or upstream measurements. The [tests](test_activation.py)
pin the three archived executable digests. Live capture requires
a matching verdict before and after use.

| Build | Rebuilt file | SHA-256 |
|---|---|---|
| Both candidates | src/lib.rs | `b5ce94b14318fdb5fb3794aebc8afa7f08acf4b3dc9fc53c672cdd29070212e1` |
| Both candidates | src/room.rs | `7b575b4dd15ddb156f99c87e97d322a582cf800b1553451fbe64bd715b469a45` |
| Timed arms | checks/soak.rs | `8a01ba996035bbe15faa4dea96c31465bc33a6c1c9feb0294a673c02c1d1cafd` |
| Handler control | checks/soak.rs | `8c41344141956dc9a803fe1277eebc51910b5548a58d4f413092ecfef65b4609` |

```bash
source env.sh
d=bench/soak/rattle/worker_recovery/activation
m=bench.soak.rattle.worker_recovery.activation
lean -DwarningAsError=true "$d/Eligible.lean"
TLC_JAR="$PWD/../scratch/tla2tools.jar" python -B -m "$m.model"
python -B -m "$m.replay"
python -B -m unittest "$m.test_activation"

out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
apps=()
for arm in ordinary idle hold; do
    mkdir "$out/$arm"
    git archive 17c0eade src/rattle | tar -xC "$out/$arm"
    if [ "$arm" != ordinary ]; then git -C "$out/$arm" apply "$PWD/$d/idle.patch"; fi
    if [ "$arm" = hold ]; then git -C "$out/$arm" apply "$PWD/$d/hold.patch"; fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    apps+=("$out/$arm/src/rattle/bazel-bin/soak")
done
python tools/netns.py python -B -u -m "$m.capture" "${apps[@]}" > "$out/first.jsonl"
python tools/netns.py python -B -u -m "$m.capture" "${apps[@]}" --reverse > "$out/review.jsonl"
python -B -m "$m.replay" "$out"
```

This host denied network namespaces. Both runs used serial
ephemeral loopback under a common timing lock, pinned to CPUs 2–4.
A completed capture exits 1 on any missed limit. Replay checks both
archives and retains those outcomes.
