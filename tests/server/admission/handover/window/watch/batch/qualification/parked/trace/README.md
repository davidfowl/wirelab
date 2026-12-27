# Did the client try to return before the watcher gave up its place?

Two control clients each sent a GET at about 950 ms and lost the
connection. One was due to send at 350 ms and deliberately held back.
The other was due at 950 ms, after the watcher had already retired
its connection. **The same failed GET can have different explanations.**

This diagnostic does not explain the [two ordinary losses](../).
The new crowded and fixed-count runs observed neither a loss nor a
forced retirement. Keep the original no-loss and one-second targets
and the failed qualification in [#303](https://github.com/davidfowl/wirelab/issues/303).

## What should the trace distinguish?

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits asynchronous closure. For this experiment, check that the
watcher's real selection satisfies the [local eligibility gate](../../../../Wait.lean).
A successful send alone must never count as a reply. Match the slot
and its original acceptance timestamp to the client's source port.
If a retirement interval overlaps a send, leave that order unresolved.
In particular, a client timestamp cannot establish that the server
read a byte.

## What did each clock show?

Eight connections have replied. A ninth sends half a GET. One of
the eight announces a close and leaves. The second oldest now has
the longest idle wait. A tenth client wants a place. It must get a
complete reply in under one second. Complete the partial request
and check the other six survivors on their own sockets.

Times in ms from the client verifying the returning peer's initial
reply. The last column instead measures from the tenth client's
connection attempt. The server clock starts counting idle time
independently of when the client verified the reply.

| Return schedule | Target | Actual send attempt | Final poll through vacancy | Returning GET | Tenth reply, ms |
|---|---:|---:|---:|---|---:|
| Ordinary | 350 | 350.21 | None | Announced last reply at 350.95 | 329.64 |
| Held after wake | 350 | 952.55 | 699.25–700.94 | Lost | 709.79 |
| Scheduled later | 950 | 950.15 | 670.98–671.04 | Lost | 653.02 |

The held client woke at 350.44 ms. Its extra 600 ms pause is an
intentional control, so it cannot measure involuntary scheduler delay.
The two retiring choices sampled idle ages of 708.26 and 670.05 ms.
Both satisfied the 600 ms protection after the earlier handover.
Both client sends returned successfully, even though the server
had already given the slot to the tenth client.

[Fresh captures](diagnostic.jsonl.gz) reused the existing 16-client
driver. CPU measurements cover the measured client loop, excluding
process startup. Wake delay measures actual client resumption after
the scheduled end of each sleep on a kept connection.

| Diagnostic | Checked replies | Forced retirements | Server CPU, ms | Client CPU, ms | Elapsed, ms | Largest wake delay, ms |
|---|---:|---:|---:|---:|---:|---:|
| Crowded | 585 | 0 | 187 | 442 | 3,461 | 84.44 |
| 128 per client | 2,048 | 0 | 852 | 1,474 | 10,414 | 113.56 |

The client and server shared CPU 0 for the first three waves and
crowded case. The fixed-count server used CPU 1. Other processes
shared the host quota. The output changes scheduling and adds work.
These are observations of this run alone.

## Which checks would fail?

[The build](build.py) changes only a disposable copy. It starts with
the exact refill watcher used in the failed trial, SHA-256 prefix
`0eaca9e9`. The example supplies its own address provider with the
per-address limit still off. A successful registration logs the
slot, start time, source port and admission time. Each last readiness
check records the actual guest's idle stamp and start time, last
handover, turn time, recheck deadline and timestamps before the
poll and after rescue or release. No diagnostic output intervenes
between the final poll and vacating the slot.

[Replay](replay.py) requires ordered monotonic timestamps on one
Linux host. It joins each decision to the latest admission of that
slot and rejects ambiguous ports. It sends actual clock triples to
Lean. [Tests](test_trace.py) remove an admission, change a slot
generation, drop a client wake and make an idle age one nanosecond.
All are rejected. Touching intervals remain unresolved. The trace
assumes correct timestamps and intact output. A binary digest does
not authenticate either clock. The [existing bounded model](../../../departures/Admission.tla)
checks admission and departure ordering under a single accepting
watch. Neither check proves that the longest eligible peer always
wins or guarantees a wall-clock bound.

## Reproduce

From the repository root, with Blood 0.0.19 and Lean 4.19.0, replay
the evidence or build and capture five fresh launches.

```sh
source env.sh
t=tests.server.admission.handover.window.watch.batch.qualification.parked.trace
python -B -m "$t.replay"
python -B -m unittest "$t.test_trace"
w=$(mktemp -d)
python -B -m "$t.build" "$w/diagnostic"
mkdir -p ../scratch/wire
set -o pipefail
flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py \
  python -B -u -m "$t.capture" "$w/diagnostic/examples/blood/probe" | gzip -n > "$w/run.jsonl.gz"
python -B -m "$t.replay" "$w/run.jsonl.gz"
```

The host denied network namespaces. The recorded run used exclusive
ephemeral loopback under the timing lock. Preserve the raw file on
any failure. Do not credit either deliberate loss unless its measured
order matches the intended control.

Reviewer `root` replayed a separate archive at
[7dc7722f](https://github.com/davidfowl/wirelab/tree/7dc7722f).
All five original tests passed, **but adding an unanswered send to
the end of a cost stream still passed**. Replay now checks the last
event on every connection. The timed driver may stop after a wake.
The fixed-count driver must account for each client's final reply.
The reviewer reran [3fcd159f](https://github.com/davidfowl/wirelab/tree/3fcd159f).
All seven tests passed and the extra send failed both schedules.

The reviewer then [repeated all five captures](repeat.jsonl.gz)
with the same native diagnostic binary. The ordinary return got its
announced reply at 351.08 ms. The two retiring polls ended by 682.50
and 667.89 ms, respectively, with the same order relative to each
send target. Both decisions agreed with Lean. The fresh crowded and
fixed-count runs served 670 and 2,048 replies without any forced
retirement or loss, even with a 206.15 ms wake delay in the latter.
This independently repeated the controls. It did not reproduce either
ordinary loss. The tests replay both archives.
