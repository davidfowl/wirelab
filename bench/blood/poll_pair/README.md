# Can two reports bypass one close claim in one poll?

Expected before measuring [#303](https://github.com/davidfowl/wirelab/issues/303).
[§677](../drain_overlap/) protects a second return after the first
worker hands off the watch. If the poll already has both reports,
the watch can give both to workers before anyone announces a close.
Record the poll and its iteration order. Require evidence that at
least two owners were actually collected together before using the
result to judge that case. Keep all outcomes.

Try marking the first eligible owner when collecting it. Keep it on
top of the due stack and insert each further eligible report at the
bottom. Preserve ordinary work, the seven held entries limit, the
750 ms cutoff, all reply-time checks, single claim and 100 ms drain.
Compare both normal dispatch and a one-job limit at collection.
Keep the watchdog's zero limit. Test ordinary schedules too.

The [local policy](../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
requires a queued client before warning an owner. In the eight-for-eight
fixture, require all eight complete owner replies, announced closes
and EOF under one second per attempt. Require a verified reply in
under one second from each connect and successful second GETs.
[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
covers closing. The timing bounds are local. Only disposable native
Blood listeners change here.

## Holding seven followers still leaves very little time

At one close claim at a time, the seventh follower normally waits
through seven drains. That takes at least 700 ms. The 750 ms group
limit starts when the first follower joins. If it joins before
the leader starts draining, **at most 50 ms** remain for all the
other work and wakeups before the last protected dispatch. This
bound assumes continued demand and a full 100 ms for every drain.

In both orders at full capacity and zero offset, the collection
change held seven followers. The watch then dispatched the last
one past the cutoff without a grant. Both bursts lost a close
announcement and retired newcomer one. Newcomer eight waited
1,427 and 1,326 ms just for admission, with less than 2 ms worst
owner launch lag. In forward order two pops escaped. For slot five the watch dispatched at
+677.20 ms, the worker entered at +711.09 ms, and the 100 ms
drain started at +807.69 ms. The last two intervals alone took
130.49 ms. In reverse order slot three completed its drain 35.24 ms
past due. The last pop at +888.75 ms preceded the previous owner's
drain due at +902.39 ms. These are elapsed times. They cannot
distinguish CPU work from preemption. Keep #303 open. Separate
wake delays from reply work before changing scheduling.
Do not extend the cutoff or shorten a drain to pass.

### What actually arrived together?

In [forward](events.jsonl) and independent [reverse](backwards.jsonl)
order, pause only the disposable listener from about +90 to +138 ms.
The first two scheduled writes at +120 and +132 ms completed while
it was stopped. Check the stop acknowledgement and both send clocks.
One sample per watch turn plus the iteration indices identify the
pair. Match each slot **and admission time** to its original owner.
A reused slot can produce another report when its new client closes.

Of 24 traces, 23 started with adjacent reports for owners 1 then 0
(zero based). With marking on pop their worker visits were less than
1 ms apart and six followers joined. With marking during collection
the second visit followed by 100.49–105.41 ms and seven joined.
The remaining pop control collected **five** reports in order
4, 3, 2, 0, 1. It failed the socket test and separately missed the
requested pair at the front. The [pilot](pilot.jsonl) used the
one-job path, motivating the forced capacities.

Each row below covers four bursts with eight owners and eight new
clients per burst. The offset moves the fifth return by 0 or 15 ms.
Times are maxima in ms. Lag is the time from a scheduled owner send
to its actual attempt. The newcomer clock starts at connect and
ends after response verification. Plain builds omit per-turn traces.

| Dispatch | Mark | Passing bursts | Announced | Reused | Newcomer | Owner | Lag |
|---|---|---:|---:|---:|---:|---:|---:|
| Plain | Pop | 2 | 29 | 29 | 1517.60 | 793.47 | 0.81 |
| Plain | Collect | 3 | 31 | 31 | 1430.75 | 708.75 | 38.27 |
| Plain paused | Pop | 0 | 27 | 31 | 1555.26 | 721.62 | 10.45 |
| Plain paused | Collect | 3 | 31 | 32 | 1344.15 | 648.45 | 76.53 |
| Adaptive paused | Pop | 0 | 27 | 31 | 1457.36 | 694.15 | 2.27 |
| Adaptive paused | Collect | 4 | 32 | 32 | 957.12 | 684.51 | 1.16 |
| One paused | Pop | 0 | 28 | 32 | 1408.51 | 682.82 | 10.84 |
| One paused | Collect | 3 | 32 | 32 | 1056.22 | 679.34 | 2.80 |
| Full paused | Pop | 0 | 25 | 32 | 1492.96 | 629.40 | 11.25 |
| Full paused | Collect | 1 | 30 | 30 | 1457.19 | 728.80 | 1.23 |

Two other forward collection failures had first-byte upper bounds
of 962.75 and 968.88 ms. Verification ended at 1,056.22 and
1,021.70 ms. The first timestamp cannot tell when the full body was
ready. The pauses, tracing and shared host all affect scheduling.
The plain runs cannot identify a turn. The [plain repeat](repeat/ordinary.jsonl)
passed all four candidate bursts, even with 73.72 ms maximum send
lag. Both paused controls still missed.

The [serial](first.jsonl) [reverse](reverse.jsonl) comparison kept
all candidate announcements and reuses. One open burst took
1,014.31 ms. The [repeat](repeat/reverse.jsonl) passed both open
candidate bursts. Serial writes can slip by hundreds of milliseconds
while waiting for earlier replies. All explicitly closing controls,
36 matrix cases, gap, paused reuse and single-waiter checks passed.
Replay prints separate median server and client CPU and PSS samples.
The small runs support no throughput ranking.

## What the checks cover

[Build](build.py) modifies the §677 fixture. Mark an eligible owner
while the due stack is empty. Use its existing clipped deadline and
queue check. For an adjacent eligible return swap through the entire
stack. Displacing only the held entries would put the follower on
top. [Lean 4](Batch.lean) proves pop order and capacity for one
leader and up to seven followers. [Native bridge](bridge.py) checks
the source digests and compiles that loop over integer identities.
Two schedules matched all 70 positions. The short loop differed at
16. This assumes exclusive watch access and the guest move semantics.

[TLC](model/) covered 854 states and seven controls and witnesses.
It shows how unrelated work between reports or an expired marker can
still permit bypass. The [previous model](../drain_overlap/model/)
also passed its 346 states and retained its witnesses. Neither model
proves an elapsed-time guarantee. No shipping server changed. The
watch and its due vector are specific to Blood.

At 22d61dc0 independent review could alter old marker identities,
move a join across turns or forge a grant clock. [Tests](test_pair.py)
now reject those changes. Match explicit grants to the watch sample
on a preceding drain and require completion before dispatch. On the
pop control either ordinary worker can win the first claim. The
collection path checks the exact predecessor. Replay checks these
observed schedules. It cannot detect deletion of every unrelated
later report or reconstruct events absent from a trace.

## Reproduction

Linux x86-64, Blood 0.0.19. [Seven native builds](hashes) passed
check, lint with advice and build. Temporary storage exhaustion
interrupted a compilation. Only completed builds were used after
retry. Codex `blood_progress` supplied the model and reproduced
the reverse runs from a separate 8ae2469c archive on the same host
and binaries. Codex `root` repeated TLC and ran forward and repeat.
Network namespaces were unavailable here. We omitted the namespace
launcher and serialized local loopback runs with a shared lock.

```bash
source env.sh
export TMPDIR=$(mktemp -d)
export TLC_JAR=/path/to/tla2tools.jar
l=bench.blood.poll_pair
python -B -m "$l.bridge"
python -B -m "$l.model.model"
python -B -m bench.blood.drain_overlap.model.model
python -B -m unittest "$l.test_pair" bench.blood.drain_overlap.test_overlap bench.blood.drain_refill.test_refill bench.blood.drain_events.test_events bench.blood.drain_budget.test_budget bench.blood.drain_dispatch.test_dispatch
python -B -m "$l.replay"
```

Replay exits 1 with 34 failed bursts including the pilot, repeats
and rearm controls, plus the missing pair witness. To capture fresh
data, save stdout and status separately per invocation. Put the last
two under repeat and gzip paused.jsonl. Keep the originals.

```bash
bin=$(mktemp -d)
python -B -m bench.blood.drain_dispatch.build "$bin"
python -B -m bench.blood.drain_overlap.build "$bin" fence_lead
python -B -m "$l.build" "$bin"
for mode in pilot events first controls gap matrix paused backwards reverse back ordinary reverse; do
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$l.capture" "$bin" "$mode"
done
```
