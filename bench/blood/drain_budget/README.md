# Which Blood owner waits longest?

Expected before measurement for [#303](https://github.com/davidfowl/wirelab/issues/303).
Keep the [§656](../drain_dispatch/) seat check and 750 ms group cutoff.
Keep its single claim, final read, two queue checks, oldest eligible
idle selection and full configured drain. Each returning owner must
get a complete response, [announced close](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
and EOF. Require all eight new connections to get their verified reply
in strictly less than one second from their own connect attempt and
serve a second GET. These are local targets. No shipping edits.

In the reverse delayed burst the second owner started near 132 ms
and finished last around 1,109 ms. The last two arrivals missed.
Try serving held reports in the order the watch takes them. A later
join must never move ahead of an earlier join. This should reduce the
longest return wait if reports arrive in send order and service times
stay the same. It cannot shorten eight consecutive 100 ms drains.
Keep the original client and independent writers. Separate scheduled
sends, kernel receipt of the first reply byte and user verification.
Measure remaining time on each arrival and the worst owner wait.

## What changes in the watcher?

The [temporary build](build.py) keeps the seat check and all queue
decisions from [§656](../drain_dispatch/group.py). Only change the
push when every due entry is a held return. Swap the incoming guest
through the stack from bottom to top, then push the last displaced
guest. At most six swaps per new hold. The next protected pop still
takes the top guest and marks that guest's place. Ordinary work above
the prefix retains priority. No second queue or sleeping worker.

This is order of admission to the held group. The watcher can walk
a batch backwards. Socket arrival, client send, admission to the group
and completion on a worker can all occur in different orders.
The idle retirement path is separate. No change to C# or Rattle.

[Lean](Order.lean) proves the shift preserves all previous pop positions.
Exchanging inverted finishes cannot increase the maximum of two waits
if both reports are already present and finish times are fixed.
The second assumption is particularly strong here. [Native tests](bridge.py)
compile the actual loop over integer identities, on the same seven
nonconsecutive places as the [bounded model](model/). All 28 positions
matched. Appending differed at 24. This leaves guest ownership, teardown
and native interleavings to the server checks. The prior 30 cutoff
decisions and 1,264-state publication model still passed their checks,
including the expiry witness. Codex `blood_progress` supplied the new
model and Codex `root` reproduced the 5,760 states and all controls.

## What do the clocks measure?

Use the [unchanged writers](../drain_dispatch/writers.py) first.
A [separate run](capture.py) peeks at the first byte of each final
owner reply and first newcomer reply before verifying the whole
response. Convert Linux receive timestamps into the client monotonic
clock using brackets around the peek. This assumes the clock offset
stayed within those bounds from receipt through observation. Reading
a timestamp adds work. A packet can arrive before sendall returns.
The socket timestamp is neither a server dispatch time nor a timestamp
of the last byte. A late first byte rules out an on-time reply under
the clock assumption. An early one cannot establish success.

[Replay](replay.py) keeps signed time remaining at first byte and
verification for each newcomer. Zero fails. The owner deadline runs
through announced EOF. Keep the client launch lag separate. For
diagnostic bursts both process CPU clocks span the first connect
through reuse and cleanup. PSS samples bracket this work and can
miss transient allocations.

## One return as a control

In the forward matrix with a 20 ms phase and one return, newcomer
eight missed the limit. Its first byte was already 8.74 ms past
the deadline. With a single returning owner there cannot be a pair
of such owners to reorder. Before interpreting that miss, repeat
zero and one return at 20 ms for both builds and reverse the order.
Keep the same matrix checks and every outcome. This can show timing
variation outside FIFO. It cannot establish why a worker waited.

## The order changed. Deadlines still failed.

Each line covers four bursts in two orders. Eight requests of each
kind per burst. Times are worst milliseconds. The prior seat check
takes the newest held report first. Both use the same listener limits.

| Writers | Watch | Announced | Reused | Late arrivals | Arrival | Owner | Send lag |
|---|---|---:|---:|---:|---:|---:|---:|
| [Plain](plain.jsonl) and [reverse](plain_reverse.jsonl) | Prior | 31 | 31 | 2 | 1307.33 | 758.98 | 112.16 |
| Plain | FIFO | 32 | 32 | 0 | 973.62 | 685.76 | 6.59 |
| [Timestamped](clock.jsonl) and [reverse](clock_reverse.jsonl) | Prior | 31 | 31 | 1 | 1314.12 | 729.31 | 2.94 |
| Timestamped | FIFO | 30 | 30 | 2 | 1307.50 | 770.17 | 0.93 |

FIFO verified replies in target order in all eight bursts, including
six before five when five was delayed. The closest ordinary pass left
26.385 ms. In the timestamped reverse burst without the extra delay,
all owner attempts began within 0.33 ms of target. Owners seven and
eight renewed instead of announcing. Newcomers one and two were closed
before reuse. Newcomers seven and eight were already late at the first
byte, after at least 1,260.42 and 1,305.19 ms respectively. Newcomer
five had the largest estimated gap between that byte and verification
(up to 256.81 ms) and still passed at 915.36 ms. The same control on
the prior listener places its late first byte at 1,313.17 ms or later.

Median server / client CPU per timestamped burst was 58.43 / 90.50 ms
on the prior listener and 25.96 / 27.69 ms on FIFO. Server PSS before
and after was 1,868 / 1,994 KiB and 1,874.5 / 2,000 KiB respectively.
The failed FIFO burst alone cost 288.58 / 400.66 ms. These are short
shared-host observations. The results cannot establish a speedup,
blame the peek, identify an interleaving or measure allocation volume.

* The original [serial](first.jsonl) and [reverse](reverse.jsonl)
  schedules kept the §649 rearm control. FIFO passed all four held
  and four prompt-close bursts. Its held attempts could start 540.50 ms
  late. Rearm missed eight arrivals in four held bursts.
* The [matrix](matrix.jsonl) and [reverse](back.jsonl) reused 288/288.
  The forward miss above took 1,014.095 ms. All eight [focused
  controls](narrow.jsonl) passed. For zero returns the eighth reply
  took 763.69–794.72 ms. For one, it took 948.95–957.27 ms. Keep the
  original failure. The single-return case barely has 50 ms to spare.
* [Idle, one waiter, crowded, full and paired](controls.jsonl),
  [pauses](paused.jsonl.gz) and [gap checks](gap.jsonl) passed.
  This is an experimental example listener. No public adapter or
  release qualification. Keep #303 open. Next correlate the last
  positive queue checks and dispatches with the two late first bytes
  on the same execution. Client observations cannot identify the cause.

## Reproduce

Linux x86-64, Blood 0.0.19, Python 3.12, Lean 4.19 and pinned TLC.
Blood sources and example at 9eb7bbdd match 4fb95d99. FIFO passed
native check, lint (unused effect advice) and build with no external
compiler override. We reused the exact §656 rearm and seat binaries.
[Replay](replay.py) pins the binary digests. Codex `blood_progress`
ran all four reverse modes from a separate archive of aae635fb on
the same host and binaries, and checked the late first bytes.
Run commands independently. Plain, clock and serial captures in both
orders and the forward matrix exited 1. Keep all nine failed bursts
or rows. Each capture is a fresh workload and outcomes can vary.

```bash
source env.sh
export TLC_JAR=/path/to/tla2tools.jar
export TMPDIR=$(mktemp -d)
m=bench.blood.drain_budget
prior=bench.blood.drain_dispatch
python -B -m "$prior.bridge"
python -B -m "$prior.model.model"
python -B -m "$m.bridge"
python -B -m "$m.model.model"
python -B -m unittest "$prior.test_dispatch" "$m.test_budget"
python -B -m "$prior.replay"  # 39 previous failures
python -B -m "$m.replay"     # 9 failures
```

For fresh captures use a full repository with history. This host denied
network namespaces, so we omitted the namespace launcher and held the
shared timing lock. Listener CPU 1, client CPU 0 for the eight-owner
tests. To retain stdout redirect each command to its own file.

```bash
bin=$TMPDIR/listeners
python -B -m "$prior.build" "$bin"
python -B -m "$prior.group" "$bin" ack
python -B -m "$m.build" "$bin"
for mode in plain clock first controls matrix gap paused plain_reverse clock_reverse reverse back; do
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$m.capture" "$bin" "$mode"
done
flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -m "$m.narrow" "$bin"
```
