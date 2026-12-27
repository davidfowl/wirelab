# Give one returning Blood connection a chance to announce its close

## Expected behavior before measurement

[#303](https://github.com/davidfowl/wirelab/issues/303) uses a strict
local target. [RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
defines the announced close. Keep [the existing checks](../confirmed_queue/compressed.py)
on eight returning owners and eight queued GETs. Each owner gets its
complete reply and announced EOF. Each arrival must finish in under
one second from connect and support a second GET. Keep the delay at
owner five and both client write-side choices. Compare in both orders.

Start from the [§649](../drain_clock/) rearm build, with separate
confirmation for each vacancy. When a claimed connection is draining,
try deferring one readable idle owner in the watch until the vacancy
can be refilled. Retain its place and original deadline. No worker
sleeps for it. Subsequent reports cannot extend the wait. Keep the
existing handover checks, including the last receive before deciding
to close. Verify that a single waiter does not displace two owners
and that a pipelined request survives. No shipping changes.

A second build may defer up to seven readable owners under a single
750 ms cutoff starting with the first hold. Later arrivals can only
shorten the cutoff. Release one after a drain and check demand anew
at response time. Preserve active work above this prefix and bypass
the hold during abandonment. Expect the same checks with independent
writers, even if the original serial client paces its own sends.
This limits deliberate waiting and does not guarantee dispatch time.

Several independent replies arrived in pairs with the group.
Check one alternative explanation. A worker can take the watch
before its predecessor has even reached the reply decision. Try
allowing up to 10 ms for that seat to return to the table before
releasing another owner. Do not extend the group cutoff or wait on
a worker. A seat observation is a scheduling hint only, never
permission to close. The full reply checks remain mandatory.

## A passing reuse check can be paced by the server itself

Keep the shipping listener unchanged. In all three experiments,
the last owner in the original held-open workload sometimes wrote
more than **half a second late**. The driver waits for one owner's
reply and announced EOF before scheduling the next owner. A long
drain buys time for the listener by making the next request later.
The original checks still matter. A second schedule is needed.

[Independent writers](writers.py) keep the eight owner targets
120, 132, …, 204 ms after refresh, with the same optional extra
15 ms for the fifth. Threads on the client CPU send without waiting
for earlier replies and verify newcomers concurrently. They record
target, attempt, send completion, reply verification, announced EOF
and second GET separately. This also removes the serial client's
delay before reading arriving replies. The two workloads therefore
differ in more than just the time of the writes. An owner deadline
runs from its actual attempt through reply and announced EOF, a new
client's from before connect through verified reply. Neither is
server service time.

### Held-open results

Each serial row covers four bursts, half with the fifth-owner delay.
The baseline is [rearm](../drain_clock/build.py), built with the
same compiler and reused across comparisons. It announced 4 of 32 in each serial
comparison. The timing columns are worst elapsed milliseconds.
CPU is median process time per burst including reuse and cleanup.

| Candidate | Announced | New GETs on time | Reused | Worst new | Worst owner | Latest send attempt relative to target | Server / client CPU ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| [One held](dispatch/) | 32/32 | 32/32 | 32/32 | 948 | 198 | 614 | 39 / 28 |
| [Group](group/) | 32/32 | 32/32 | 32/32 | 928 | 109 | 538 | 68 / 78 |
| [Group with seat check](ack/) | 32/32 | 32/32 | 32/32 | 945 | 123 | 554 | 47 / 59 |

The independent writer results below include the first pair of
schedules while builds were active on other cores. Only the first
candidate had one order. Do not infer a speed ranking from them.

| Candidate | Announced | New GETs on time | Reused | Worst new ms | Worst owner ms | Latest send attempt relative to target ms |
|---|---:|---:|---:|---:|---:|---:|
| One held | 4/16 | 14/16 | 16/16 | 1059 | 93 | 1.42 |
| Group | 19/32 | 20/32 | 24/32 | 1196 | 396 | 1.77 |
| Group with seat check | 27/32 | 25/32 | 30/32 | 1462 | 1344 | 24.36 |

### Repeat with the compilers stopped

[First](ack/isolated_first.jsonl) and [reverse](ack/isolated_reverse.jsonl)
on reserved CPUs used the same listeners. All owner attempts started
within 2.15 ms of target. Rearm announced 4/32 and missed 10 arrival
deadlines. The seat check announced **32/32**, preserved **32/32**
second GETs and missed **2/32** deadlines. Three of four bursts
passed. In the fourth, the last owner to finish was owner two,
991.25 ms after its attempt. The slowest arrival took 1,148.27 ms.
A listener can protect reuse and still have too little time left to
admit everyone. Check the oldest wait as well as the stack size.

Other failures stay in [replay](replay.py). In the group matrix,
phase 20 with one returning owner, arrival eight took 1,052.81 ms.
The reverse passed. In the seat-check comparison, the baseline
also failed one prompt-close burst in reverse. Owner six did not
announce and newcomer one closed before reuse. The independent
writers remain an additional control. None of these cases changes
the original threshold. The two client designs use different numbers of threads. Only the serial trials record both process clocks.
No independent-writer CPU comparison or causal attribution from
timestamp clusters.

## Why the order matters

* [One held](build.py) uses the bottom entry in the existing watch's
  due stack. With only that entry, wait until the drain deadline,
  original deadline or 100 ms, whichever comes first. A changed
  claim or a vacancy ends the deliberate wait. A busy worker can
  take other jobs before revisiting the clock.
* [Group](group.py) keeps a prefix of at most seven. Above it the
  normal due stack can run. The watch releases one before waiting
  for another drain. A worker can pick up the watch before the
  released owner has decided how to respond. Several pairs of
  replies completed close together. We cannot identify the native
  interleaving from client clocks.
* [Seat check](group.py) remembers the released owner's actual
  place. First look for that seat to be occupied again, then check
  for a published drain. Within ten ms, an absent seat can hold
  the next release. The cutoff, a vacancy, stop or handback takes
  precedence. A reused seat is possible. The marker never grants
  a close. The original final read and queue checks decide.
  Both groups check the common cutoff before taking another job,
  leave the shutdown path's unconditional pop alone and do not
  hold any lock or worker while waiting for a return.

[Lean](Bound.lean) proves that a successful join never extends a
group past the initial cutoff or the joining guest's deadline.
[Native comparison](bridge.py) extracts the same function from
both generated sources. Thirty decisions matched and a mutant
renewing the cutoff differed twice. This assumes monotonic
nanoseconds and no u64 overflow. It bounds a requested delay.
A ready task can still be late. [TLC](model/) also reproduced a
counterexample when the lookups were reversed. The limited model
cannot exclude a release at timeout, unrelated seat reuse or
arbitrary scheduling delay.

## Reproduction

Linux x86-64, pinned Blood 0.0.19, Python 3.12, Lean 4.19 and the
pinned TLC jar. Use a temporary directory outside Git, full
history and the repository toolchain. The Blood input files
at 9eb7bbdd match 96e0be63. The generators apply the §649 rearm
edits first. The ordinary executable was rebuilt with that generator.
New builds ran Blood check, lint (unused-effect advice) and build.
No external compiler overrides here. The rearm digest differs
from the earlier compiler setup. Compare only within these runs.
The [manifest in replay](replay.py) binds each listener to its rows.

Codex reviewer `blood_progress` challenged the serial schedule and ran
the original four independent cases. From separate archives of
67f5e5cc, 6f0aab83 and 8bc634ad the reviewer ran the three reversed
serial orders, then the two grouped reversed writer and matrix orders.
The reviewer also wrote and checked the model. The main reviewer
reran TLC and both isolated writer orders. Both used the same host and binaries. These are example
listeners. No public adapter qualification or full server gate here.

```bash
source env.sh
export TLC_JAR=/path/to/tla2tools.jar
export TMPDIR=$(mktemp -d /tmp/dispatch.XXXXXXXX)
m=bench.blood.drain_dispatch
python -B -m "$m.bridge"
python -B -m "$m.model.model"
python -B -m unittest "$m.test_dispatch"
python -B -m "$m.replay"  # bundled cases retain 39 failed bursts or matrix rows
```

Run fresh trials separately. Use the namespace launcher where available.
It returned EPERM here, so every run took the shared loopback lock.
Listener CPU 1 and client CPU 0 for the eight-owner schedules.
Keep stdout and the exit code of every command. A failed workload
can still produce complete rows. Other schedules can differ.

```bash
bin=$TMPDIR/listeners
python -B -m "$m.build" "$bin"
python -B -m "$m.group" "$bin" group
python -B -m "$m.group" "$bin" ack
run_dispatch() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$m.$1" "$bin" "${@:2}"
}
run_dispatch capture first
run_dispatch capture reverse
run_dispatch writers initial
for mode in controls matrix paused gap; do
    run_dispatch capture "$mode"
done
for candidate in group ack; do
    for order in first reverse; do
        run_dispatch writers "$order" "$candidate"
    done
    for mode in first reverse controls matrix back paused gap; do
        run_dispatch capture "$mode" "$candidate"
    done
done
```
