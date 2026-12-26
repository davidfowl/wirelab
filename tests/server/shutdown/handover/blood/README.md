# Can Blood finish the first GET while a replacement starts?

Yes, when the first connection belongs to the old process and the
client finishes before admission closes. In eight matched pairs the
new process answered a queued request first. The old process then
answered all eight incomplete GETs with preparation and none with
direct stop. Both used the same [native listener](../../../../../src/blood/shutdown.blood).

## Keep the original sockets

The supervisor retains one nonblocking listener and passes a descriptor
to each [child](host.blood). The [earlier observation](../../../../../bench/rollout/first_request/)
showed a completed send with no dispatch. Here we control the order
by leaving the final blank line unsent. The [supervisor](run.py)
checks that the queue empties with A as the only accepting process.
A has one worker. The next client connects and sends its complete GET.
It must stay in the queue until B starts.

| Step | Direct stop on A | Preparation on A |
| --- | --- | --- |
| Hand back the queue | Wait for draining | Wait for prepared |
| Allow B to serve | B answers request 3 | B answers request 3 |
| Try to finish request 1 | EOF, zero calls on A | A answers, then EOF and one call |
| Join both children | B reports one call | B reports one call |

The old client never reconnects. Its first GET requests connection
closure, so the client checks for server EOF before closing its end.
In the preparation case A retires when its last worker exits.
The supervisor observes draining without sending another stop.

## What did it cost?

[Eight blocks](samples.jsonl) ran the eleven schedules in alternating
order on shared Linux x86-64 with four CPUs of quota. The matched rows
are `direct-overlap` and `overlap`. All use a 10 s grace interval.
The opt-in preparation budget for overlap was 5 s. Both children
started before the clock. The replacement waited for permission to
serve. Times in ms are medians with observed ranges.

| Observation | Direct stop | Preparation |
| --- | ---: | ---: |
| B reply after signal | 3.32 (1.49–30.62) | 3.01 (1.82–8.80) |
| A reply after signal | No reply | 4.16 (2.18–13.30) |
| A exit observed after signal | 106.67 (101.84–116.23) | 7.91 (3.45–27.80) |
| CPU for both child lifetimes | 20.45 (15.80–81.61) | 13.82 (7.53–31.02) |
| A RSS before signal, KiB | 1,698 | 1,696 |
| B RSS after its reply, KiB | 1,698 | 1,696 |

These intervals include Python scheduling and pipe communication.
CPU includes process startup. The two RSS samples were taken at
different times and cannot establish a peak or count allocations.
A direct stop tears down an incomplete message. Preparation allows
a complete exchange. Different work and wide variation preclude a
speed ranking. An unresponsive peer can keep the old generation
alive for the preparation interval plus grace and cleanup.

## What else could go wrong?

* With a 150 ms interval, the earliest sign of expiry was 150.3 ms
  for a partial head and 151.2 ms for a silent client. We observe
  both the socket and the control pipe. The check allows 1 ms of
  quantization and 1 s of scheduling delay. Repeated preparation
  and stop must leave a pipelined successor undispatched.
* With spare workers and a racing connection, A accepted the racing
  GET once and B accepted it seven times. When A won, a further GET
  after acknowledgement had to reach B. The model checks the
  [registration and wake order](model/). The client cannot see the
  exact instant a worker takes the accept mutex.
* An invalid preparation interval must fail setup, release waiters
  and leave the queued peer for B. Requesting preparation on an
  ordinary control must perform a direct stop.
* Reviewer `async_load` rebuilt the same listener and passed both
  orders. A native control interrupting head waits immediately after
  retiring the descriptor lost the first reply in `overlap`. A separate
  repeat at 701.5 ms into a 1,200 ms budget reached drain at 1,207.9 ms.

See the [contract](../../../../../spec/ACTIVATION.md#preparing-an-inherited-blood-listener)
for the distinction between handing back the descriptor and stopping
admission. These are local, same-version trials. A release still needs
mixed versions, rollback and sustained traffic under a stated budget.

## Repeat

From the repository root with Blood 0.0.19, Python and the pinned TLC
jar, run the following on Linux. The supervisor uses ephemeral loopback
ports. Use a new output file for each run.

```sh
source env.sh
dir=tests/server/shutdown/handover/blood
pkg=tests.server.shutdown.handover.blood
(cd "$dir" && mkdir -p bin && blood check && blood lint && blood build -o bin/host)
python -B -m "$pkg.replay"
python -B "$dir/model/check.py"
out=$(mktemp)
python -B -m "$pkg.run" "$dir/bin/host" --blocks 8 > "$out"
python -B evidence/check-listener-activation.py --only blood
```

The measured build used the tree at 88b1f3c6 with this change.
The same native host rebuilt twice with SHA-256
`9af5a774b85f75364b03aca94720689538f6e38fc8e59a195ced2e97483a336e`.
The ordinary activation test passed 20 further swaps with 160
connections, zero refusals and zero retries. Its deliberate drop
control detected the missing queued reply.

## Did ordinary admission still work?

The separate [full-listener check](../../../admission/handover/check.py)
reported a silent close on this build during other builds and again
in isolation. A later run passed and detected all five deliberate
changes. The message combines a lost request on a new or reused
connection with a client noticing EOF before sending. Count these
separately. The ordinary example uses neither preparation nor shutdown.

[All 44 follow-up trials](admission.csv) used the first workload in
that check, with 16 clients sharing eight slots. Values below are
counts across runs. No fresh request was lost.

| Series | Trials per build | Reused GETs lost, baseline / candidate | EOF noticed before sending, baseline / candidate |
| --- | ---: | ---: | ---: |
| pairs + repeat | 10 | 0 / 1 | 0 / 1 |
| load + cpu | 8 | 0 / 0 | 0 / 0 |
| pin | 4 | 3 / 0 | 1 / 1 |

Build `examples/blood/hello` at 88b1f3c6 and a933bdc6 with
`blood build -o hello`. Pass the respective executable paths to
[trial](../../../admission/handover/run.py) in the order in the CSV.
Run one trial and then the full check from the repository root.

```sh
python -B -c 'from tests.server.admission.handover.run import trial
print(trial("examples/blood/hello", 16, 3, .05, 1))'
python -B -m tests.server.admission.handover.check blood --controls
```

The first two series used the shared machine with no competing jobs
started by this test. In `load` a cached Blood build exited before
a full trial could be measured. In `cpu` we ran two background loops of
`blood check` in the library and test adapter. Neither series establishes
a fixed CPU load. In `pin` the client and server inherited affinity to
the first allowed CPU during other build activity.

Median server CPU per reply in the first ten trials per build was
405 µs at baseline and 469 µs on the candidate. These short, paced
runs count process CPU ticks across different numbers of completed
requests. Both builds missed the admission target. The size and cause
of any change in cost or failure rate remain open. Keep this separate
from the [rollout experiment](#keep-the-original-sockets) above.

| Native example | SHA-256 |
| --- | --- |
| Baseline | `b4555e47d0690ae081661d2011c4bf17d4a571070eded5b47d1e1f0471f27ec3` |
| Candidate | `3a0198f2ab48c06c85232ca2517ed05f8bd62598e86fa36cd5d77bf7f8bde397` |
