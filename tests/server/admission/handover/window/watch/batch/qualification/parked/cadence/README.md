# Can eight idle places turn over in less than one second?

**The new schedule met the deadline in all five 8/8 bursts.** A
reviewer received an announced close on a new connection during a
smaller burst, so the listener still fails qualification. Keep the [earlier
lost requests](../) and [#303](https://github.com/davidfowl/wirelab/issues/303)
open. Both builds are disposable.

## What should change?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows asynchronous closure. The [local policy](../../../../../../../../../../spec/CONNECTIONS.md)
limits how many idle connections can be sacrificed at once. At eight
places a scan has one attempt. Compare the previous [refill trial](../../../)
with one change to the time of the next observation. Require a complete
correct response in **less than one second** for each arrival. Retire
exactly as many originals as arrivals, oldest first. Every newcomer
and surviving original must answer again on its original connection.

The earlier rule schedules a fresh observation 100 ms after a decision
and asks for 50 ms of confirmation before acting. With a persistent
queue and no voluntary departures, eight arrivals need eight turns.
Starting with no pending confirmation, the last decision is at least
50 + 7 × 150 = **1,100 ms** after the first positive turn's clock
sample. Closing the new clients after their first reply can hide this
problem. This bound concerns server turns. It does not predict the
exact delay on any socket. The client sends in sequence, and
`keep_watch` reads its clock before checking the table and queue.

[The candidate](build.py) counts successful refills. After every
attempt has restored full occupancy, check for a stop, a new handover
or an active claim. If none intervened and the queue still looks
readable, schedule the next observation 50 ms **after finishing** the
turn. The extra 50 ms of confirmation remains. The next first look
and next decision then each follow their respective predecessors by
at least 100 ms. A poll cannot guarantee that the queue stays nonempty.
Each later decision still needs full occupancy, a waiting peer and
the ordinary eligibility, handover and final readiness checks.

[Lean](Scan.lean) proves that spacing, the previous lower bound and
a conditional budget. If the first decision takes at most 150 ms,
seven more intervals leave **less than 150 ms** for all additional
work and delays combined. This assumes one successful refill per
turn. An announcement can free a place independently. A rescued peer
can consume an attempt without freeing a place. TLC checked the
[admission model](../../../departures/Admission.tla) again including
the stale and batch counterexamples. Its four places and three arrivals
check the vacancy rule independently of time. It cannot establish
the eight-place deadline. The arithmetic assumes a monotonic clock
and timestamps sufficiently below the unsigned 64-bit limit.

## What happened on ordinary binaries?

The [28 launches](bursts.jsonl) reverse the two builds within every
pair in the second block. Each cell shows the maximum from a client's
connection attempt through receipt, in ms for block 1 / block 2.
The client sends the whole burst before verifying replies.

| Places | New clients | Previous refill | New schedule |
|---:|---:|---:|---:|
| 8 | 0 | No closures | No closures |
| 8 | 1 | 60 / 152 | 151 / 154 |
| 8 | 6 | 826 / 907 | 713 / 655 |
| 8 | 7 | **1,065** / 956 | 766 / 757 |
| 8 | 8 | **1,117 / 1,110** | 756 / 762 |
| 16 | 3 | 206 / 303 | 253 / 156 |
| 512 | 65 | 186 / 287 | 246 / 242 |

Each build retired 180 original peers for 180 arrivals. Each verified
1,136 subsequent replies. The 16/3 and 512/65 comparisons reversed
between blocks. One arriving client never needs a second turn. Its
timing shows how much the phase of the first poll can matter.

| Seven cases per block | Server CPU, ms | Client CPU, ms | Largest sampled PSS, KiB | Peak RSS, KiB |
|---|---:|---:|---:|---:|
| Previous refill | 43.68 / 34.16 | 828 / 454 | 2,194 / 2,117 | 2,808 / 2,752 |
| New schedule | 82.32 / 25.95 | 799 / 490 | 2,178 / 2,158 | 2,808 / 2,808 |

Server CPU covers pressure through the last verified new reply. Client
CPU covers the whole trial, including launch, warmup and survivor
requests. PSS samples bracket pressure and settling. The high-water
mark includes warmup and reuse. These intervals differ. The CPU
comparison also reversed. The elapsed time alone cannot identify
which process delayed the reply.

All [26 unchanged controls](controls.jsonl) passed on the new schedule.
All ten returning clients got replies. All twelve second waiters finished
within 661 ms. Two crowded tests completed 636 and 616 replies. Both
paired cases, the busy and split tests and both 2,048-request cost
runs passed. [The prior admission failures](../) still count.

## Which checks failed independently?

Reviewer `root` replayed [f77321a0](https://github.com/davidfowl/wirelab/tree/f77321a0)
and reproduced the three missed deadlines. The reviewer's first
[independent run](interrupted.jsonl) on the same binaries completed
eleven cases. At 8/8 the worst reply took 1,205.81 ms before and
987.63 ms after. In that earlier-policy burst **two** clients missed
the deadline. Checking only the maximum hides one of them.

The next case, the new schedule at 16/3, stopped at
`keep(newcomers[key.data].reply())` with `unexpected announced close`.
The client got a reply, but the test required reuse. No row exists
for that case. The reviewer's terminal retained only the final stack
frames. [The application](../../../../../../../../../../src/blood/application.blood)
can [announce a handover](../../../../../../../../../../src/blood/idle.blood)
if an accepted connection has aged at least 100 ms, the listener is
still full and another client waits. Two initial places can turn
over at 16/3 with a third client still waiting. We have no server
clock for the interrupted case, so that explanation remains unconfirmed.

A [second independent run](repeat.jsonl) completed all 28 cases.
At 8/8 the worst replies took 1,202.91 / 1,295.68 ms on the previous
schedule and 792.80 / 853.37 ms on the candidate. The previous
schedule missed six individual deadlines in four bursts at 8/7
and 8/8. The candidate met all deadlines in this run. The repeat
leaves the announced close unexplained. Neither repeat included
the separate 26 controls.

Replay pairs the builds by digest across all three captures. It
rejects a switch between recorded binaries, extra closures, missing
reuse, a final receipt beyond the capture and a reply at exactly
one second. It cannot authenticate a rewritten capture. Replaying
a prefix identifies the first missing case, without inferring how
or why it stopped.

A [controlled pause after acceptance](first/) later produced
the announcement four times. Offering a readable refill directly
to a worker kept the client in all four matched runs. A late
worker can still lose that opportunity. The original interruption
had no service clock, so its exact cause remains open.

[A bounded offer on ordinary builds](dispatch/) kept all expected
connections in 60 bursts, including clients waiting on a partial
head. Direct dispatch lost all four latency comparisons at the
default 512 places. Split and crowded controls still had waits
over a second.

## How can a short polling interval change the answer?

The measured source assumed the ordinary 100 ms interval exceeds the
50 ms grace. The [10 ms negative control](../../../../../../../../../../evidence/check-idle-slots.py)
would invalidate that unsigned subtraction if it reached this path.
The guarded follow-up uses the previous full interval instead when
the interval is at most the grace. [Native samples](boundary.py)
compiled the actual helper for both source versions, checked 14
timestamps against Lean, exercised 10 and 50 ms alternatives and
distinguished early and late schedules. Reviewer `root` reproduced
the native check and four Python tests at
[66358a78](https://github.com/davidfowl/wirelab/tree/66358a78).
This tests the helper alone. The two binaries differ. The timings
apply only to the first. Full server mutation checks and public
release qualification remain outstanding.

## Reproduce

Linux x86-64, Blood 0.0.19, Python 3.12, Lean 4.19. Start at the
repository root. Replay exits 1 on the preserved misses.

```sh
source env.sh
t=tests.server.admission.handover.window.watch.batch
f=$t.qualification.parked.cadence
python -B -m unittest "$f.test_cadence"
python -B -m "$f.boundary"
TLC_JAR="$PWD/../scratch/tla2tools.jar" python -B -m "$t.departures.model"
python -B -m "$f.replay"
```

For a fresh comparison use new directories. Both builds use the same
minimal workspace. The earlier arm used watcher `0eaca9e9` and
executable `17eaef36`. The measured arm used `8ce326f6` and
`0480e809`. Omit `--measured` to build the guarded alternative
(`cc6ee3db`, executable `a015c442`). Keep its records separate.
The host denied network namespaces, so we reserved the timing lock
and used private ephemeral loopback. CPU 0 drove clients, CPU 1
ran the burst server, and the controls retained their original
placements. CPU quota was shared with concurrent builds.

```sh
w=$(mktemp -d)
python -B -m "$t.build" "$w" --wide
python -B -m "$f.build" "$w/cadence" --measured
mkdir -p ../scratch/wire
measure_burst() {
  flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -u -m "$f.run" "$w" "$@"
}
measure_burst >"$w/bursts.jsonl" || echo 'Preserve missed or incomplete cases'
measure_burst --controls >"$w/controls.jsonl" || echo 'Preserve control failures'
python -B -m "$f.replay" "$w"
```
