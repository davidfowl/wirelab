# Can a new client get a last reply first?

RFC 9112 §9.6 permits a server to announce closure. Our
[local handover policy](../../../../../../../../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
asks even the first reply to make room when a connection has held
a place for at least 100 ms, the listener remains full, more clients
wait, no further input arrived and the worker wins the claim.
The [burst check](../) has a stricter goal. Every new client must
receive a complete response in under one second and get another on
the same connection. Keep both requirements, including the earlier
16/3 failure.

## Prediction

Start with 16 settled connections. Three new clients each send a GET.
Two places can turn over on the first scan. Pause the watch for 130 ms
either just before or just after the first acceptance. Only the latter
counts toward service time. If the queued third arrival persists when
the first worker decides, the first connection can get a last reply.
A 30 ms pause or no third arrival should keep the connection. Try
dispatching a newly readable refill directly to a worker before the
same pause. Keep the 100 ms rule, 50 ms confirmation, final input
check and claim unchanged. Reverse the order for the second block.

## Which clock crossed 100 ms?

**A pause after acceptance reproduced the announced close four times.**
The corresponding pause before acceptance produced no announcement.
A prompt worker preserved all three new connections through the same
stall, at the cost of a longer wait for the third reply. These are new,
controlled runs. The [earlier interrupted run](../#which-checks-failed-independently)
has no server timestamps to identify which event delayed that request.

The [first capture](first.jsonl) and [independent repeat](repeat.jsonl)
used the same executable. Each row below covers four fresh processes.
Age runs from the first newcomer's admission stamp to the service
clock sampled by `hand_over`. Worst wait runs from each client's
connect attempt through receipt and validation of its entire first
reply. Times are ranges in milliseconds across the four runs.

| Mode | Arrivals | Pause and dispatch | First service age | Worst wait | Announced |
|---|---:|---|---:|---:|---:|
| 0 | 3 | Ordinary poll, no pause | 0.064–1.397 | 234–253 | 0 |
| 1 | 3 | 130 ms before acceptance | 0.150–0.885 | 322–470 | 0 |
| 4 | 3 | 30 ms after acceptance | 30.528–42.441 | 204–290 | 0 |
| 2 | 2 | 130 ms after acceptance, queue drained | 130.524–142.320 | 281–323 | 0 |
| 2 | 3 | 130 ms after acceptance, third waiting | **130.475–132.065** | 183–280 | **4** |
| 3 | 3 | Dispatch, then 130 ms pause | 0.052–0.243 | 373–392 | 0 |
| 5 | 3 | Dispatch, no pause | 0.053–0.071 | 157–249 | 0 |

In mode 2 with three clients the first two admissions replaced
the two oldest idle peers. The first worker sampled the listener
while a third client waited. It saw no further request bytes and won
the claim. The reply carried `Connection: close`. Obeying that
announcement let the third client in without another forced retirement.
All three got a reply, but one could not reuse its connection.
All four such cases **fail** the original burst requirement. Sixteen
verified subsequent replies alone would miss this. Fourteen came from
surviving original peers and only two from the three newcomers.

In mode 2 with two clients the worker reached the same age gate.
The pending queue test returned false each time. Mode 1 counted
the pause against the client's wait, while the new connection's
service clock began after the pause. This separates the two causes.

## What changed in the server?

[The diagnostic](build.py) applies the guarded schedule (`cc6ee3db`)
to a fresh copy of Blood. It uses the [watch trace](../../trace/)
to identify accepted clients by TCP port and each visit by slot and
admission stamp. A fresh poller with no registrations supplies a
timed wait outside the table lock, once per process. Mode 1 pauses
between vacancy and inline accept. Modes 2–4 pause after the first
replacement returns to the watcher. The first client's GET can be
waiting unread during that pause.

Modes 3 and 5 also try a readiness poll on each inline replacement.
Under the table lock, `call` takes the guest just as it would on a
readable event. After releasing the lock the watch calls `send_job`.
This separates worker dispatch from the next watch turn. It does
not guarantee prompt service. The existing `ready_now` treats poll
failure as ready. Generalizing this trial would require checking empty
sockets, unavailable workers, simultaneous wakeups and queue capacity
as well as the existing tests for partial heads, uploads and replies.
No live listener changed.

At the worker, [hand_over](../../../../../../../../../../../src/blood/idle.blood)
returns a reason and the actual clock operands to the disposable
[response path](../../../../../../../../../../../src/blood/application.blood).
The diagnostic adds a timestamp after the queue test and prints after
the handover decision. It keeps the original final read and conditional
claim. Code 1 stops before the age test. Code 2 is too young, 3 skips
a repeated poll in the same millisecond, 4 sees a live claim and 5
gets a negative queue result. Code 6 stops at the final read, 7 loses
the claim and only 8 announces closure. The queue poll is a sample.
The operating system can change readiness before the next instruction.

[Replay](replay.py) checks both clocks on one Linux host. It joins
`A` admission, `R` retirement, optional `D` direct dispatch and
`H` handover events by slot and admission stamp, then joins to the
client's port. `M` selects the mode and `P` brackets the pause.
Client stamps record the attempt, send return and verified receipt.
The first admission belongs to the startup check. It has no request.
The traces confirm order and closure for these GETs. They cannot
reconstruct unobserved client scheduling or authenticate the archive.

## Limits and costs

[Lean](First.lean) checks 278 age samples per capture, including
second requests, plus one nanosecond below, at and above the threshold.
A shift of both clock readings leaves age unchanged. A complete
100 ms suspension between them suffices for the age test. We assume
a common monotonic clock and no unsigned wrap.

[TLC](First.tla) considers the first two admissions A and B, end
of the long pause P and first handover test H. There are five states
in each serial case and ten for direct dispatch. [The check](model.py)
matches 16 complete native orders to the corresponding terminal states.
The before case produced PABH. The after cases produced APBH, with
a close only for three arrivals. Direct dispatch produced AHPB.
A late worker can still run in order APHB or APBH. Both admit a
close. TLC rejects unconditional reuse, closing early and ignoring
the drained queue.

The model treats the pause as the only way to cross the age threshold.
It assumes a full listener at H, no queued request on the first socket,
no competing claim, no unrelated departures and no third admission
before H. It abstracts the time during the pause. In particular,
a worker could run after 100 ms but before the end of the pause.
The age replay would see the difference. The model proves no
scheduler guarantee or upper bound on client delay.

| Three arrivals | Server µs/arrival | Client µs/arrival | Settled PSS KiB |
|---|---:|---:|---:|
| Ordinary poll, no pause | 963 | 1,083 | 1,996 |
| Dispatch, no pause | 562 | 986 | 1,993.5 |
| Pause after acceptance | 939 | 649 | 1,987.5 |
| Dispatch, then pause | 2,493 | 1,446 | 1,998 |

These are medians of four short samples. CPU covers the first
connection attempt through the last verified new reply. PSS is
sampled after a 300 ms wait, before the follow-up requests.
The interrupted and rescued schedules do different work. The
unpaused CPU comparison also reversed within the first capture.
No general performance claim follows from the diagnostic.

## Reproduce

Reviewer `root` independently rebuilt
[fe113f7b](https://github.com/davidfowl/wirelab/tree/fe113f7b)
and reproduced both failures at 130.540 and 130.850 ms in the
[repeat](repeat.jsonl). Both builds yielded SHA-256
`66f7f4692854c7c1a10fbfa351692641cd6c8bbc2f7090a4b86bd0eae0db76a0`.
Linux x86-64, Blood 0.0.19, Python 3.12, Lean 4.19 and TLC 2.19.
Start at the repository root. Capture and replay return 1 if a
burst fails. Keep the failures. Check the printed cases as well as
the status, since a command error can also return 1.

```bash
source env.sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
z=tests.server.admission.handover.window.watch.batch.qualification.parked.cadence.first
python -B -m unittest "$z.test_first"
python -B -m "$z.model"
python -B -m "$z.replay"

w=$(mktemp -d)
python -B -m "$z.build" "$w/native"
mkdir -p ../scratch/wire
flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py \
    python -B -u -m "$z.capture" "$w/native/examples/blood/probe" >"$w/trials.jsonl"
python -B -m "$z.replay" "$w/trials.jsonl"
python -B -m "$z.model" "$w/trials.jsonl"
```

This host denied network namespaces. We used exclusive ephemeral
loopback under the timing lock with CPU 0 for clients and CPU 1
for the server, sharing the host quota. The previous ordinary misses
remain open in [#303](https://github.com/davidfowl/wirelab/issues/303).

Reviewer `root` also checked [273321c2](https://github.com/davidfowl/wirelab/tree/273321c2)
in a separate archive. All eight tests passed. TLC reproduced the
late-worker counterexample and the two altered rules. Replay matched
the native handover clocks and retained all four failed reuse cases.
