# What if the server stops reading?

The client had a complete 413 response in its socket. It was waiting for
the last request bytes to leave, while the server had stopped accepting
more. The parser could recognize the rejection perfectly once called.
The client never gave it a chance before the test deadline.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
recommends monitoring for an error response during transmission. A client
that sees a rejection indicating the server is closing and does not want
the body should stop transmitting and close its side. This is a SHOULD.
Our single-request clients always request connection closure. Their local
rule treats a final status of 400 or higher as the signal to stop sending.
They leave the read half open to check the response content. Informational
responses alone never stop the body. An unsolicited 101 fails the exchange.

## Replaying the failure

A loopback peer advertises a small receive buffer and reads 65,536 bytes of
an 8 MiB binary POST. It then chooses one of four schedules. The slow-reader
cases take 8 KiB per read with a 1 ms delay. This prevents the peer from
draining the full request in a single scheduling slice on the test host.

| Peer action | Original sender | Revised sender |
|---|---|---|
| Send 103, read the entire upload, then send 200 | Complete | Complete |
| Send 103 and a 413 head. Withhold the four response bytes until input stops | All 8 MiB sent | Stops early, returns 413 and the four bytes |
| Same schedule but send only three response bytes and close | All 8 MiB sent, no output | Stops early, no output |
| Send the complete 413, hold the connection open and stop reading | Still waiting at five seconds | Returns the complete 413 within five seconds |

[Original observations](duplex-before.log) · [Revised observations and
binary digests](duplex-native.log) · [Socket test](../tests/streaming/duplex_checks.py)

Already queued bytes can arrive after shutdown. In the slow-reader run the
peer received 3,604,480 bytes from C#, 3,555,328 from Blood and 3,366,912
from Rattle before EOF. These are observations under one schedule. Byte
counts can vary, and the test asserts a strict prefix under backpressure.
The five-second observation does not establish an infinite hang. The
original socket deadlines could eventually break the wait.

[C#](../src/csharp/RequestOnce.cs) starts a network write task.
[Blood](../src/blood/request_once.blood) forks a sender in a task scope.
[Rattle](../src/rattle/src/client.rs) uses a writer thread with a cloned socket.
The reader stops writes on the error head, before waiting for the error body.
A failed upload alone cannot justify success. The error reply still has to
pass response framing, and a truncated reply cannot release staged output.
The [Expect follow-up](STREAMING-REFUSAL.md) covers monitoring during streaming. Connection reuse and retries are outside
this one-shot command.

## Check the scheduling argument

[TLA+ model](../tla/Duplex.tla) · [TLC and Lean record](duplex-tlc.log) ·
[Lean projection](../lean/Duplex.lean) · [Graph conversion](../tla/duplex_bridge.py)

The model has two actors and one bounded request queue. A response head
can be observed independently of the sender. There is at most one optional
103, a decision to reject partway or accept after receiving all units, and
an abstract complete or short response. The server can wait for cessation
before releasing the error content. Explicit clock expiry and transport
failure are excluded. Weak fairness applies to the disjunction of work
actions. No fairness is assumed between individual actions.

At size four and capacity one, the serial control stops with two units
sent, one taken, one queued, 413 available and no reply observed. The
sender cannot write, the server will not read, and the serial client
refuses to read. A second control sees 413 but postpones stopping until
the response body arrives. That also deadlocks. Two other controls break
the hint and incomplete-publication invariants.

The corrected model reaches 80 distinct states. The graph converter
maps the stop flag to the observed 413, checks the projection is injective
on this run, and emits Lean terms for all 80 states, 138 work edges and
13 terminal self-loops. Lean checks each work edge against an independent
action constructor. This checks the exported graph in one direction. It
does not establish that every Lean transition occurs in TLC or that the
implementations refine the model.

For arbitrary natural request size and positive queue capacity, Lean
checks that every valid unfinished state permits work. Each work step
preserves the invariant and strictly increases a bounded sum of counters
and status codes. A sequence taking work at each pending step therefore
reaches a terminal outcome within 2 × size + 830 work events. This loose
bound counts events, not seconds. Scheduling pauses are outside the
Lean trace. In the model, no new writes occur after observing 413.
Kernel buffers, thread cancellation, exception propagation, real TCP and
the linkage from bytes to an observed status remain assumptions.

## Run it

From the project root with native builds available, run

```sh
source env.sh
python -u tla/check-duplex.py
RATTLE_EXE=src/rattle/bazel-bin/wire python -u -m tests.streaming.duplex_checks
```

The model check uses the pinned TLC jar installed by `python tla/check.py`.
The [serial control patch](duplex-serial.patch) restores the prior client
sources for a separate disposable copy. Apply it with `patch -p1`, rebuild
the three clients there and run the same socket command with `--old`.
