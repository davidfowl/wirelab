# Why did the same 550 ms return sometimes work?

The experimental Blood rule [starts its 400 ms wait at handover](../).
The returning client starts its clock at its **own first reply**.
In [the first series](identity.jsonl.gz), one of eight candidate returns
scheduled at 550 ms succeeded. In that run, the first worker logged
its closing reply at 242.8 ms and released its slot by 244.4 ms. The
returning GET reached its handler at 550.2 ms, about 306 ms later.

We kept the return target fixed and inserted a 200 ms pause before
connecting client nine. [The controlled repeat](shifted.jsonl.gz)
used the same four binaries. Each cell includes two launch orders,
with and without a competing task, with and without tracing.

| Rule | Pause | Checked replies on the returning socket | Tenth client wait |
|---|---:|---:|---:|
| Current | 0 ms | 0/8 | 150–153 ms |
| Current | 200 ms | 0/8 | 146–154 ms |
| Candidate | 0 ms | 0/8 | 449–458 ms |
| Candidate | 200 ms | 8/8 | 331–345 ms |

In the traced candidate runs the first handover fell within 11.8–17.5 ms
without the pause and 214.6–219.6 ms with it. Delaying the handover
also delayed the arrival of client ten. Its shorter measured wait says
nothing about overall throughput. We do not know why the first series
included an unusually late handover.

## Follow the connections

[Capture](capture.py) keeps one listener alive across four waves in
the first series and two waves in the repeat. Each wave opens ten new
loopback sockets. The client checks the response status and body through
the [shared reader](../../../../../../library/idle_slots.py).

1. Fill eight slots. Client two gets its initial reply before clients
   three through eight connect. It will be the oldest of the seven.
2. Client nine sends half a GET. Client one makes a second request,
   receives `Connection: close` and leaves its slot to nine.
3. Client ten connects and sends a GET. Client two either stays idle or
   attempts one more GET at the scheduled time. A successful return must
   announce close. If reuse fails, check the original socket has ended.
4. Only after the tenth reply and the return outcome, finish nine's
   request and check a second GET on every surviving peer.

The [probe](../../../clock/probe.py) records both successful selections
and brackets the final read. The [join](streams.py) matches each of ten
distinct client ports to one accept within its wave, replaces the port
with a client number and follows that slot through release. A missing
release or ambiguous match invalidates the trace. Slot numbers alone
would conflate successive owners. Replaying saved records trusts the
original port mapping and the clock shared by the two processes.

Across 96 waves, all 96 tenth clients finished within one second.
Of 80 attempted returns, 55 failed. Every missed return was due at least
72 ms **after** the tenth client had verified its reply. The first series
kept 16/16 candidate returns at 350 or 400 ms. With no return, the
candidate made client ten wait 452–459 ms versus 148–158 ms today.

Half the waves recorded worker events. All 480 traced sockets matched.
Client ten used client two's former slot after 35 empty final reads and
13 announced replies. The actual close time remains unobserved. A
`leave` sample follows slot release and an `accept` sample follows the
OS accept call. The partial request completed on its original socket.
That does not establish when the worker first read its prefix.

## Which checks survived contact with the implementation?

[Lean](Return.lean) proves the timing rule for every handover stamp
inside a closed interval. Before 700 ms idle, all possible stamps
block selection strictly before the lower endpoint plus 400 ms. All
permit selection from the upper endpoint plus 400 ms. We use the first
worker's closing reply and release logs as those bounds, assuming its
claim remains in force through release. The actual move load is
recorded on both successful selections in the 35 retirement traces.
[Replay](replay.py) checks all 70 against the Lean thresholds. On a
successful return, the interval argument is conditional since no scan
reports a move value. Eligibility alone never guarantees a close.

Nine times, worker eight recorded its idle start after worker one
logged its closing reply. Requiring every idle stamp before that reply
rejected real executions. We check that all seven are idle by the
first selection or the returning handler entry. We also reject swaps
of the two replacement connections, misattributed reads and a handler
starting before the missing suffix could be sent.

Reviewer `admission_gap_reviewer` independently replayed `856bbd95` and
confirmed the 550 ms comparison. Moving the client's connect and send
completion timestamps past the tenth handler entry still passed.
[The regression](test_replay.py) now checks the timestamp just before
the client calls `sendall`. Its return can follow handler entry.
In 17 of 48 traces, the client finished reading before the worker
logged its completed write. The reviewer did not rerun live traffic.

[TLC](model/Tenth.tla) explored 24 distinct states (37 generated)
for one departing peer and one successful replacement. Eleven events
can each occur once. Weak fairness of their union rules out infinite
inaction. TLC found no deadlock, overlap or admission before send
began. Both client verification and server release eventually finish
under those assumptions. No time bound follows.

Three stronger ordering rules produced counterexamples. Accept can
precede the client's observation of connect completion. A handler can
run between send start and return. Verification can occur after write
but before the server logs it. Removing the send prerequisite also
allowed `Start → OldLeave → Accept → Admit` before the client observed
connect completion. The timestamp regression exercises both the
permitted preemption and the impossible admission. The model excludes
retries, cancellation, multiple waiters and transport failures.

## Do we see the same difference in mixed traffic?

[The longer runs](cost.jsonl) use the same two ordinary binaries as
the socket tests. Each listener serves 16 clients on eight slots. A
client waits 30 ms after each response, with a 5% chance of waiting
100–400 ms instead. Each seed fixes the requested pauses per client.
It cannot fix when the operating system wakes that client.

Each client must complete 320 GETs within the same 60 s process
budget. We retain [the crowded checks](../../../check.py) for lost
requests, unexpected EOF and the 100 ms minimum service interval.
The CPU columns report microseconds per checked reply. The p99 columns
measure milliseconds from connect start for fresh sockets and send
start for reuse. Peak resident memory is in KiB.

| Seed | Rule | Seconds | Replies/s | Server CPU | Client CPU | Fresh p99 | Reuse p99 | Peak RSS | Reconnects |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | Current | 23.73 | 215.7 | 154.5 | 517.0 | 230.07 | 8.52 | 2,264 | 1,016 |
| 1 | Candidate | 23.24 | 220.3 | 143.7 | 460.2 | 250.30 | 4.52 | 2,268 | 1,008 |
| 2 | Candidate | 22.89 | 223.6 | 137.2 | 433.9 | 240.47 | 3.90 | 2,260 | 1,011 |
| 2 | Current | 23.34 | 219.3 | 143.5 | 434.1 | 282.21 | 5.29 | 2,272 | 982 |

All 20,480 replies passed, with 4,017 reconnects after announced closes.
The candidate used 7.0% and 4.4% less server CPU per reply in these
pairs. Fresh p99 went up by 20.23 ms in one pair and down by 41.74 ms
in the other. Seed and order changed together. The shared CPU also ran
the client, whose CPU cost exceeded the server's in all four processes.
Two pairs give no reliable speed ranking. RSS includes the whole process
and cannot tell us how many bytes were allocated per request.

Each binary ran for under 24 seconds at a time. This workload never
schedules a pause above 400 ms and never directly checks the forced
550 ms case. Its clean results leave the controlled reuse losses open.

## Reproduce

Linux x86-64, Blood 0.0.19, Lean 4.19.0 and Python 3.12.14. The builds
use the server at `8e07dced`. Source ports were local to each wave.
These short runs shared CPU 0. The host did not allow a separate
network namespace. A competing process, when enabled, inherited that
CPU. The records include binary hashes, server CPU and peak RSS.
These are diagnostic runs with idle pauses and probes. They cannot
establish sustained recovery, fairness, allocation cost or speed.

```sh
source env.sh
p=tests.server.admission.handover.window.gap.identity
python -B -m unittest "$p.test_streams" "$p.test_replay"
python -B -m "$p.replay"
# Set TLC_JAR if the pinned jar is outside ../scratch.
python -B -m "$p.model.check"

work=$(mktemp -d)
python -B -m "$p.build" "$work" current
python -B -m "$p.build" "$work" gap
python -B -m "$p.capture" "$work" > "$work/identity.jsonl"
python -B -m "$p.capture" "$work" --shifted > "$work/shifted.jsonl"
python -B -m "$p.replay" "$work"
python -B -m "$p.cost" "$work" > "$work/cost.jsonl"
```

Run the two captures separately. Both exited 1 on the original runs
because several returning GETs failed. Replay validates the records
and reports those failures. Keep [#303](https://github.com/davidfowl/wirelab/issues/303)
open for sustained mixed traffic and matched costs under declared limits.
