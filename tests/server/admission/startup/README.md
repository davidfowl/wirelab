# Can a queued pipeline run before the second worker starts?

[Local progress policy](../../../../spec/CONNECTIONS.md#must-every-slot-start-before-the-first-handler)
· [#174](https://github.com/davidfowl/wirelab/issues/174)

**Yes.** With 99 GETs waiting on A, all 99 callbacks ran before B's first
callback in each of three public trials. Holding A's first callback on an
incomplete task let B receive its complete response and EOF before A was
released. Each peer received its own numbered responses in order.
[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires that order within a pipeline. The service guarantee across peers
is local. We retain eventual service under the stated assumptions. A finite
synchronous prefix needs no new scheduling rule.

## What took time?

The [probe](Program.cs) queues A and B on one borrowed loopback socket,
starts both readers and calls the public .NET 11 listener with two slots.
B's client interval runs from completion of its request write through
verification of its 204 head and request identifier. Dispatch runs from the
listener call to B's handler entry. The separate traced build also records
the time from the listener call to entry into the second ConnectionSlot.

Medians of three trials in [the capture](results.jsonl) at 0aa610e, in ms.
The first trial includes cold startup. Each arm uses one process.
The compiler bootstrap shared this host. No performance threshold applies.

| A replies | A handler | Public B client | Public B dispatch | Traced second slot |
|---:|---|---:|---:|---:|
| 1 | Immediate | 0.617 | 0.278 | 0.735 |
| 16 | Immediate | 1.492 | 0.402 | 0.600 |
| 99 | Immediate | 4.496 | 4.204 | 1.809 |
| 1 | Hold first | 1.693 | 0.161 | 0.178 |
| 16 | Hold first | 0.184 | 0.075 | 0.137 |
| 99 | Hold first | 0.183 | 0.090 | 0.125 |

[RunSlots](../../../../src/csharp/Server.cs) invokes ConnectionSlot in
a loop. Each invocation runs until an incomplete await or termination.
The [private trace](run.py) marks slot entry before idle registration and
accept completion before Serve. It matches simultaneous loopback clients
by port because IPv4 and IPv4-mapped addresses can represent the same peer.
An earlier endpoint equality check mislabeled A as C and replay rejected it.
These markers add overhead and cannot timestamp kernel arrival. Slot zero
itself accepted B in two one-request immediate trials after draining A.
The second slot started after all A callbacks in every immediate trace.
A second handler entry alone cannot identify which slot took it.

## Stop and admission

With A1 requesting graceful stop before yielding, the next owner accepted
B and read the entire prequeued request. Holding both A1 and B1 until the
listener call returned, then stopping, left C intact. The callback peak
was two. The [control](control.py) increases the private idle table and
worker array to three. Stopping inside the second callback hid that change
in all 24 trials. Waiting for return exposed three simultaneous callbacks
in the first three-peer trial. This detects that schedule, without proving
a bound for arbitrary traffic or a worker delayed until after stop.

## What do the models establish?

* [Lean](Startup.lean) inserts B after any finite prefix of A while
  preserving A's order. Replay checks the counts extracted from all 48
  rows, including the snapshot at listener return, and instantiates
  `compatible` for the rows serving B. This gives a compatible abstract
  history, assuming the recorded callback identities and stamps are correct.
  The live program checks actual response IDs. The proof does not execute
  the assembly or establish that a worker will run.
* [TLC](Startup.tla) starts with A accepted and B queued. The combined
  worker is weakly fair and every step advances a finite history. For
  1, 16 and 99 requests, immediate schedules reached 14, 44 and 210
  distinct states and held schedules reached 11, 41 and 207. A partial
  prefix at length four reached 364. Stopping from A1 reached five and
  stopping with two callbacks held reached twelve. A two-request pipeline
  refutes a proposed one-turn bound. The runner also requires witnesses
  for reversed replies, ignoring stop, a third slot and removing fairness.
  The model assumes successful I/O, no new arrivals and no address pressure.
  It omits socket timing, listener implementation details and cancellation
  races outside these schedules.

## Reproduce

Use Linux, .NET SDK 11.0.101, Lean 4.19 and the pinned TLC jar. The
recorded run used exclusive ephemeral ports because unshare was denied.
Keep new captures separate. A partial capture is retained on probe failure.
The recorded full synchronous prefixes are observations. Fresh schedules
may yield earlier. Replay checks the recorded ordering and counts, but
cannot authenticate the file or prove that unobserved events never occurred.

```sh
source env.sh
pkg=tests.server.admission.startup
d=tests/server/admission/startup
python -m unittest "$pkg.test_run"
python -m "$pkg.run" --replay "$d/results.jsonl"
python -m "$pkg.model"
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/new.jsonl"
python tools/netns.py python -m "$pkg.control"
```

## Independent reproduction

At 04d03c9, `blood`, the C# probe author, replayed the Python checks in a
separate checkout. All 48 fresh rows passed, both assembly hashes matched
in each arm, and the Lean, TLC and extra-worker controls reproduced. Slot
one took B on every traced run in that repeat. Review exposed two replay
gaps. A reader could appear before connection and a slot could accept
another peer inside a callback. The revised replay rejects both altered
records and accepts the original, integration and reviewer captures.
