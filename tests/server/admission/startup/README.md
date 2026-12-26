# Can a queued pipeline run before all workers register?

[Local progress policy](../../../../spec/CONNECTIONS.md#must-every-slot-start-before-the-first-handler)
· [#233](https://github.com/davidfowl/wirelab/issues/233)
· [Original experiment #174](https://github.com/davidfowl/wirelab/issues/174)

**Every slot now registers before the first accept attempt.** That still
allows one peer to finish a pipeline before the other peer runs.
[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
orders responses on a connection. The startup rule and service across
connections are local choices.

The [probe](Program.cs) sends a numbered pipeline on A and a single
request on B before starting the borrowed listener. With 99 GETs on A,
B entered its handler after 2, 32 and 1 callbacks on A in the public
build. In a separate build with slot tracing the counts were 8, 99
and 3. In that middle trial both slots had registered before any
callback, yet all 99 callbacks on A ran before the caller recorded
return from ListenAsync. No trial establishes a bound on turns or
wall time.

## What can run concurrently?

[The private trace](run.py) marks each registration after idle state
exists and publication immediately before the gate opens. Each worker
records its first attempt just before calling AcceptAsync. A separate
marker identifies each accepted socket by the client's loopback port.
Every trace checks that the full pool registered before publication,
publication preceded attempts, and each accept preceded its handler.
A worker might receive no socket. Worker 0 served B in 17 of the 21
traced trials serving B. Either worker is allowed to do so.

* **Held callback.** A1 waits for B's complete response and EOF. If B
  enters first it waits until A1 has entered. Both callbacks overlap,
  irrespective of which worker resumed first.
* **Stop from A1.** One slot keeps B in the queue until the next owner.
  With two slots B could already have been accepted before A1 cancels.
* **Stop with two active callbacks.** A1 and B1 wait together. Stop
  after both have entered and the public call has returned. A new
  owner reads C's original request from the borrowed queue.

The [extra-worker control](control.py) holds a third worker in a private
build. Releasing it after stop hid the extra capacity from the public
callback checks. Releasing it before stop and awaiting C's entry exposed
three simultaneous handlers on the same build. The control requires
that exact peak and all three request IDs.

## Measurements with the gate

The [capture](gated.jsonl) used the #233 listener on top of cc5cbd1
(Server.cs Git blob `386d80d235cfaff2a855f61788e0a2c2e52e2269`).
The host was shared with builds. Each arm used a single process with
`DOTNET_PROCESSOR_COUNT=2`. These medians cover three trials in ms,
including the cold launch in each arm. Client time starts after B's
request write finishes and ends when B's 204 head and ID are verified.
Dispatch and registration start at the listener call. Instrumentation
changes scheduling, so the two arms are separate observations.

| A requests | A handler | Public B client | Public B dispatch | Traced last registration |
|---:|---|---:|---:|---:|
| 1 | Immediate | 14.999 | 0.377 | 0.015 |
| 16 | Immediate | 1.035 | 0.751 | 0.008 |
| 99 | Immediate | 3.906 | 0.247 | 0.007 |
| 1 | Hold first | 0.704 | 0.368 | 0.014 |
| 16 | Hold first | 0.511 | 0.256 | 0.011 |
| 99 | Hold first | 0.328 | 0.177 | 0.010 |

## What do the models establish?

[Lean](Startup.lean) checks the extracted prefix and return counts
from both sets of 48 trials. B may precede A1. For each row that
serves B, a compatible history preserves A's order. Replay checks
actual callback and reply IDs separately.

[TLC](Startup.tla) starts with successful pool publication as one step.
[The failure model](../../shutdown/slot_start/) examines that step in
detail. Listener return can precede or follow dispatch. The drain
schedule delays B until A's replies finish. The partial schedule
allows interleaving at any prefix. The held schedule allows B's handler
to enter first, then delays its reply until A1 enters. The finite
model assumes weak fairness of combined worker steps, successful I/O
and no later arrivals. It omits transport timing and arbitrary user code.

| Schedule | GETs on A | Distinct states |
|---|---:|---:|
| Drain A before B | 1, 2, 16, 99 | 18, 29, 393, 10,602 |
| Hold A1 | 1, 16, 99 | 29, 149, 813 |
| Any prefix | 4 | 353 |
| Stop from A1 | 1 | 8 |
| Stop with A1 and B1 active | 1 | 35 |

The 99-request drain check first exceeded its 90-second runner limit
at reduced process priority during concurrent builds. Rerunning at
normal priority with the original limit explored all 10,602 states.
Publishing the full pool still permits the two-request trace
`Publish → CallA → ReplyA → CallA → ReplyA → AcceptB → CallB`. This
refutes a one-turn bound. Allowing B to be accepted before publication
violates `Ready` in the first step. The altered event tests in
[test_run.py](test_run.py) put an attempt before publication and put
publication before registration finishes. Replay rejects both.

## Reproduce

Use Linux, .NET SDK 11.0.101, Lean 4.19 and the pinned TLC jar. The
recorded run used exclusive ephemeral ports because unshare was denied.
Keep new captures separate. A partial capture is retained on probe failure.
Replay checks the recorded ordering and counts, but
cannot authenticate the file or prove that unobserved events never occurred.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
pkg=tests.server.admission.startup
d=tests/server/admission/startup
python -m unittest "$pkg.test_run"
python -m "$pkg.run" --replay "$d/results.jsonl"  # historical two-slot stop
python -m "$pkg.run" --replay "$d/gated.jsonl"
python -m "$pkg.model"
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/new.jsonl"
python tools/netns.py python -m "$pkg.control"
```

## Historical evidence before #233

These are [the original schedules and controls](https://github.com/davidfowl/wirelab/tree/cc5cbd1/tests/server/admission/startup).
The archived capture keeps the old stop trial and its two-slot assumption.

Before the gate the answer was **yes**. With 99 GETs waiting on A,
all 99 callbacks ran before B's first callback in each of three
public trials. Holding A's first callback on an
incomplete task let B receive its complete response and EOF before A was
released. Each peer received its own numbered responses in order.
[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires that order within a pipeline. The service guarantee across peers
is local. We retain eventual service under the stated assumptions. A finite
synchronous prefix needs no new scheduling rule.

### Original timings

The [probe](https://github.com/davidfowl/wirelab/blob/cc5cbd1/tests/server/admission/startup/Program.cs) queues A and B on one borrowed loopback socket,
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

[RunSlots](https://github.com/davidfowl/wirelab/blob/cc5cbd1/src/csharp/Server.cs) invoked ConnectionSlot in
a loop. Each invocation runs until an incomplete await or termination.
The [private trace](https://github.com/davidfowl/wirelab/blob/cc5cbd1/tests/server/admission/startup/run.py) marks slot entry before idle registration and
accept completion before Serve. It matches simultaneous loopback clients
by port because IPv4 and IPv4-mapped addresses can represent the same peer.
An earlier endpoint equality check mislabeled A as C and replay rejected it.
These markers add overhead and cannot timestamp kernel arrival. Slot zero
itself accepted B in two one-request immediate trials after draining A.
The second slot started after all A callbacks in every immediate trace.
A second handler entry alone cannot identify which slot took it.

### Original stop and admission checks

With A1 requesting graceful stop before yielding, the next owner accepted
B and read the entire prequeued request. Holding both A1 and B1 until the
listener call returned, then stopping, left C intact. The callback peak
was two. The [control](https://github.com/davidfowl/wirelab/blob/cc5cbd1/tests/server/admission/startup/control.py) increases the private idle table and
worker array to three. Stopping inside the second callback hid that change
in all 24 trials. Waiting for return exposed three simultaneous callbacks
in the first three-peer trial. This detects that schedule, without proving
a bound for arbitrary traffic or a worker delayed until after stop.

### Original models

* [Lean](Startup.lean) inserts B after any finite prefix of A while
  preserving A's order. Replay checks the counts extracted from all 48
  rows, including the snapshot at listener return, and instantiates
  `compatible` for the rows serving B. This gives a compatible abstract
  history, assuming the recorded callback identities and stamps are correct.
  The live program checks actual response IDs. The proof does not execute
  the assembly or establish that a worker will run.
* [TLC](https://github.com/davidfowl/wirelab/blob/cc5cbd1/tests/server/admission/startup/Startup.tla) starts with A accepted and B queued. The combined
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

### Original independent reproduction

At 04d03c9, `blood`, the C# probe author, replayed the Python checks in a
separate checkout. All 48 fresh rows passed, both assembly hashes matched
in each arm, and the Lean, TLC and extra-worker controls reproduced. Slot
one took B on every traced run in that repeat. Review exposed two replay
gaps. A reader could appear before connection and a slot could accept
another peer inside a callback. The revised replay rejects both altered
records and accepts the original, integration and reviewer captures.
