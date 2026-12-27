# Refill the just-released Blood seat before polling again

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
In [§665](../drain_events/) the revised watch prevented a successor
overtaking the delayed worker, yet the last drain crossed the group
deadline. When the clock finds a vacancy with held reports, try one
ordinary nonblocking accept on the same watch. Avoid a poll if the
table is full again and there is already one grant to dispatch.
Expect less delay from vacancy to refill and more time left before
the last protected pop. Verify that with native timestamps. No
prediction about speed from the number of calls alone.

Retain the guard at reply time, the original 100 ms drain, the
750 ms cutoff and every local test. Each owner must get a verified
response, [announced close](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
and EOF. Keep one second strictly from each connect attempt through
response verification, and require reuse on every replacement.
Keep the 35 ms delayed worker, independent sends, serial tests and
ordinary examples without logging. No change to shipping code.

## Where did the saved time go?

The watcher admitted the new peer a little sooner. Its first worker
started just as late. Four traced bursts per listener without a forced
delay gave these medians in microseconds, pooling both orders. Each
row measures its own interval. The medians do not add.

| Interval | Count per listener | §665 fence | Inline |
| --- | ---: | ---: | ---: |
| End of drain to new admission | 32 | 57.49 | 46.05 |
| New admission to first worker | 32 | 58.79 | 71.40 |
| End of drain to first worker | 32 | 122.32 | 123.41 |
| End of drain to held pop | 28 | 62.17 | 68.59 |
| End of drain to returning worker | 28 | 399.09 | 403.86 |

The last vacancy has no held successor. Both arms served and reused
all 32 new arrivals in those traces. Maximum return launch lag was
43.32 ms on fence and 3.13 ms inline. Median process CPU for
server/client was 78.86/98.50 ms and 48.67/63.50 ms respectively.
Different schedules, logging and four starts cannot establish a gain.

**Reject promotion.** In the [independent reverse run](backwards.jsonl)
without logging or a forced delay, the last arrival took 1,401.35 ms,
the last owner had no close announcement and the first newcomer lost
reuse. Maximum return launch lag in that burst was under 0.43 ms.
The client can establish those outcomes. It cannot identify the
internal sequence. The same candidate passed all eight serial bursts,
including one with 543 ms of launch lag. Serial sends can mask overlap.

[Forward](events.jsonl), both unlogged delay builds missed at the
15 ms phase. They cannot confirm the pause ran. In the traced inline
zero-phase trial only six reports joined. The 35 ms pause never fired.
One owner had no announcement and the last newcomer took 1,263.09 ms.
Retain this as a failed trial outside the delay comparison. All three
confirmed inline pauses and all four traced fence pauses passed the
client check. One fence pop ran 3.153 ms past cutoff. The older
[§665 counterexample](../drain_events/) still stands.

The [pinned nginx comparison](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/known/)
sets a useful production baseline. Under idle pressure it served
the slowest of eight arrivals within 4.561 ms in both orders.
In a separate returning-client workload nginx completed 2,197 GETs
to shipping Blood's 1,481. Blood saw zero empty reuse attempts
in 1,120 tries and nginx saw 61 in 81. Each listener created different
reuse opportunities. An empty attempt does not prove the server
received the request. Neither workload is the held-return schedule
here. Comparing inline with nginx requires a fresh matched run.

The next opportunity is in the repeated 100 ms waits. Measure whether
independent drains can overlap while each keeps its whole interval,
its own owner and its reserved place until release. Check the cases
where two owners return together and where the group expires first.
Saving a few microseconds in a single turn cannot pay for another drain.

## What the checks can see

[Build](build.py) changes only temporary Blood trees. The watch calls
the existing nonblocking accept once on a vacancy, preserves the
ordinary grant rule and refreshes both clock and table. A successful
fill can skip one poll only with an existing grant and no intervening
work. [Replay](replay.py) checks the observed successful inline turns.
I records held count, old and new clock, retry, cutoff, old and new
table deadlines and fullness. K records a skipped poll. Require an
admission inside the interval, the earlier of the previous deadline
and the new default header timeout and a fresh grant before dispatch.
Use drain completion as the vacancy timestamp. The old clock can
predate completion. Join each visit by slot and admission generation.
A retirement is a different source of vacancy.

[Tests](test_refill.py) catch a too-early retry, missing watch records,
a stale first deadline, a bad skip clock and a removed pause.
On 5a5b6175 the independent reviewer could replace one owner with
another and invent an earlier timer without changing the verdict.
Replay now checks unique joins, their order relative to pops and the
exact clock and deadline for all 55 fills. This assumes one timer
transition per captured turn. A concurrent timer change would need
its own trace. An earlier live deadline can mask a stale table. The trace does not see
all poll inputs or failed accepts. [TLC](model/) checks those abstract
branches and six faulty variants. [Lean](Window.lean) proves the
retry bounds and the cost condition for earlier service. The
[bridge](bridge.py) compiled the actual helper and matched all 27
boundary decisions. The two altered predicates differed on three
and six. The source-order check is syntactic. No scheduling or
elapsed-time guarantee follows.

## Reproduce

Blood 0.0.19, Lean 4.19, TLC 2.19, Python 3.12 on Linux x86-64.
The [four builds](hashes) passed check, lint with unused effect
advice and native compilation. Codex `blood_progress` ran backwards,
reverse and back from a separate archive of d7663f84 on this host
with the same binaries. The two independent-writer orders and both
serial captures returned 1. All 36 matrix rows, five controls, two
gap and two paused cases passed. Replay exits 1 with the four misses
above and four earlier rearm failures. The original §665 replay
retains its 18 misses.

```bash
source env.sh
export TMPDIR=$(mktemp -d)
export TLC_JAR=/path/to/tla2tools.jar
k=bench.blood.drain_refill
python -B -m "$k.bridge"
python -B -m "$k.model.model"
python -B -m bench.blood.drain_events.model.model
python -B -m unittest "$k.test_refill" bench.blood.drain_events.test_events bench.blood.drain_budget.test_budget bench.blood.drain_dispatch.test_dispatch
python -B -m "$k.replay"
```

For fresh captures, save stdout and status separately for each mode.
The host denied network namespaces. We omitted the namespace launcher
and serialized runs with the timing lock. The client and listener used
CPUs 0 and 1 respectively for the independent writers.

```bash
bin=$(mktemp -d)
python -B -m bench.blood.drain_dispatch.build "$bin"
python -B -m bench.blood.drain_events.build "$bin" fence fence_trace fence_wait fence_delay
python -B -m "$k.build" "$bin"
for mode in events first controls matrix gap paused backwards reverse back; do
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$k.capture" "$bin" "$mode"
done
```
