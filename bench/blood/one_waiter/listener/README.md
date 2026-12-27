# One arrival needs one place

At a full Blood listener, an idle peer can be old enough to close even
after the last waiting client has been served. With 24 eligible peers
the old turn could close three for that one client. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits an idle close. Our [local rule](../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
requires demand for each one. Expect exactly the oldest eligible owner
to go, a complete reply in under one second, then another GET on every
survivor and the newcomer. With no waiter expect no retirements.

[The watch](../../../../src/blood/room.blood) counts only eligible peers,
keeps the one-eighth budget (minimum one if eligible, maximum 64),
checks the oldest peer for input, then attempts one refill. Another
iteration needs fresh demand. The scan stops on a vacancy or a competing
departure or claim. [A worker](../../../../src/blood/idle.blood) samples
the departure count before checking the queue. It checks the count and
fullness again under the table lock before claiming a final reply.
A refill can restore fullness but cannot undo a departure.

## What changed on real sockets?

At 24 places with one arrival, [3d50286b](stock-guard.jsonl) lost three
and reused 22. [79bc6b98](new-guard.jsonl) lost one and reused 24.
Reviewer blood_progress [reproduced the guard](independent-guard.jsonl)
and ran the reverse order independently with the same executable hashes.
The new public test in [idle_slots.py](../../../../tests/library/idle_slots.py)
also failed on stock for an extra retirement and passed on the change.
An eight-place test alone misses this mistake because its entire budget
is one. [Omitting the last demand check](../) previously cost two peers
at 24 places.

Both orders also tested 8, 16 and 24 places with zero, one and two
arrivals. All 18 candidate runs closed exactly as many owners as there
were arrivals. Each order includes a separate old-build failure.

| Order | Reuse GETs | Worst complete reply ms | Longest connect through send ms | Client CPU ms | Server CPU ms | Max PSS KiB |
|---|---:|---:|---:|---:|---:|---:|
| [Forward](forward.jsonl) | 144 | 349.298 | 6.169 | 58.146 | 31.313 | 1,929 |
| [Independent reverse](independent-reverse.jsonl) | 144 | 214.673 | 0.731 | 15.825 | 6.690 | 1,945 |

The client stamps start before connect, after send and after reply
verification. They include scheduling delays. Separate process clocks
total the burst through verification across nine candidate runs per
order, excluding setup and reuse. PSS samples bracket the burst and
settling. Concurrent builds shared this host. No speed ranking follows.

## What the checks cover

[Replay](check.py) requires the original failure and checks both socket
orders against [Turn.lean](../Turn.lean). It compiles the actual budget
and compares 204 points with Batch.lean. The worker predicate must equal
the [native fixture](../../return_seat/decision.py). Its 36 decisions
agree with Seat.lean. Omitting the counter or fullness changes 11 or 7.
The [worker model](../../return_seat/MODEL.md) and [departure model](../../../../tests/server/admission/handover/window/watch/batch/departures/)
cover 68 and 146 distinct states and retain the counterexamples.

Assume stable demand, successful refills, no counter wrap, distinct
move stamps and quiet peers through commitment. The turn calculation
excludes competing departures. The models abstract poll and scheduling.
The socket can change after the last read. No proof covers the compiled
loop, fairness or time to service. The [busy return misses](../../poll_pair/)
and [streaming progress requirement](https://github.com/davidfowl/wirelab/issues/291)
remain separate. Keep #303 open.

## Reproduce

Use Linux x86-64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0, the pinned
TLC_JAR and assertions enabled. Historical watch fixtures require Git
history including 3d50286b. The [preimage loader](../../../../tests/server/admission/handover/window/preimage.py)
checks the old source hashes. It never replaces the live listener.

```sh
source env.sh
(cd examples/blood && blood check && blood lint && blood build -o hello)
taskset -c 0,1 python -B -m bench.blood.one_waiter.guard examples/blood/hello
python -B -m tests.library.idle_slots blood
python -B evidence/check-idle-slots.py blood
python -B -m bench.blood.one_waiter.listener.check
python -B -m bench.blood.return_seat.model
python -B -m tests.server.admission.handover.window.watch.batch.departures.model
```

Run listeners with exclusive ports or through tools/netns.py. For the
negative guard, build the same example in a separate checkout of
3d50286b and pass that binary to the guard above. Expect exit 1.

## After merging the client changes

[The next run](merged.jsonl) used the native example at a320b0ec
including #342. The small cases and six of eight default-capacity cases
passed. Keep two distinct failures on this loaded host.

* With eight arrivals planned, an incumbent had ended before pressure.
  This run never reached the admission measurement.
* With 65 arrivals, 65 incumbents closed and 512 GETs succeeded on
  reuse. The slowest arrival completed in 220.14 ms. Index 65 closed
  instead of 63, failing the original order check. The client observes
  replies in sequence. Blood records idle time after checking for more
  input in [idle.blood](../../../../src/blood/idle.blood). Those orders
  can differ. These samples have no internal idle timestamps to tell us
  whether they did here.

[Separate repeats](repeat.jsonl) on the same executable passed both cases.
At eight arrivals, the slowest complete reply took 143.192 ms. At 65
it took 286.040 ms. Both retired the expected prefix and verified 512
reuses. The 65-arrival setup took 1.110 s compared with 6.579 s in the
first run. Other work shared the machine. The repeats do not establish
the cause of either miss.

Removing just the in-loop queue check in the
[controlled build](../../../../evidence/check-idle-slots.py) passed the
eight-place cases, including eight arrivals behind eight idle owners.
The 24-place test then failed for an extra retirement. The unaltered
build admitted one arrival in 188 ms and verified all 24 reuses.

The [live driver](live.py) runs the same cases and exits unsuccessfully
on any miss. Use one process per isolated repeat. The source checks
also require the locked claim from the worker model fixture and the
turn budget at its call site. Removing either was caught in memory.
These source checks cannot show how many accepts ran in a turn.

```sh
module=bench.blood.one_waiter.listener.live
taskset -c 0,1 python -B -m "$module" examples/blood/hello
taskset -c 0,1 python -B -m "$module" examples/blood/hello --case 512 8
taskset -c 0,1 python -B -m "$module" examples/blood/hello --case 512 65
```

## One idle waiter does not predict busy reuse

The [crowded phase](crowded.jsonl) of the public handover check lost
one reused request on the merged example. It served 531 replies,
announced 99 closes and lost no fresh requests. This remains a failure.
It ran on CPUs 0 and 1 while other work shared the host.

For a diagnostic repeat, put the client and server together on CPU 4.
Run the same three-second phase with 16 clients, eight places, seed 1,
batch 1 and 5% slow clients. Both orders had zero lost or noticed
closes on both builds. The stock binary predates #342. These runs
cannot attribute the difference to the code or scheduler. They give
no timestamp for the next write relative to the last empty read.
Keep the busy-return gate open.

```sh
python -B -m tests.server.admission.handover.check csharp blood rattle --controls
# OLD is the path to the 3d50286b examples/blood/hello binary.
taskset -c 4 python -B - "$OLD" <<'PY'
import sys
from tests.server.admission.handover.check import trial, violation
current = "examples/blood/hello"
for program in (current, sys.argv[1], sys.argv[1], current):
    row = trial(program, clients=16, seconds=3, slow=.05, seed=1, batch=1)
    print(row, violation("crowded", row))
PY
```

The [combined checks](handover.jsonl) stopped at different places.
The first record is the same Blood loss as above. On CPU 4 alone C#
lost 15 fresh requests. With CPUs 2, 3 and 4 C# and Blood passed and
a Rattle client saw EOF before trying its next request. All three
events fail the same check for different reasons. Independent runs
passed each ordinary server and caught all five Blood alterations.
One separately compiled Rattle compatibility control announced a
close after only 1.24 ms but also lost a reused request. The checker
reported that loss first, so the control failed its expected verdict.

## Branch verification at 5f873f63

On Linux x86-64 the exclusive repeat of the combined check passed
all three native baselines and caught all 11 alterations. The six
altered Rattle builds use rustc for compatibility. The seven unaltered
Rattle targets used the audited native build actions at 050fed0e and
matched their verdicts. The merged Blood build passed 31 native tests
and all eight idle controls. The handover suite ran 220 tests, with
one loopback calibration skipped and then run separately on Linux.

The portable server run passed 374 schedules, 3,486 server handoffs
and 48 request-body schedules per language. It did not run the client
profiles. The separate public idle-slot repeat passed after a C#
descriptor-check EOF. A .NET shutdown fixture build hit its 180 s limit
and passed on repeat. The protocol runs also needed the compiled Lean
chunk modules and exclusive use of the shared client port.

```sh
python conformance/suite.py conformance/project.json --servers-only ".NET 11" Blood "Native Rattle"
python -u -m tests.library.isolation
python -u -m tests.library.isolation_control
python -u -m tests.library.idle_slots
python -u -m tests.library.head_timeline
```

Of 143 test command lines in verify.sh at this revision, 136 passed
including repeats. The [Rattle prompt trace](https://github.com/davidfowl/wirelab/issues/348)
failed twice. Six lines remain outside this run, covering the public
security tests, the combined Native AOT block and differential fuzzing.
The prior busy-return failures remain open. The run predates the
later #340 client fixture changes. No production qualification follows.
