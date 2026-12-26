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

## Public client connections

The one-shot clients above had a regression test for a blocked upload. The first public libraries still wrote the whole request before starting the response reader. We reproduced the same wait in three new entry points. A shared parser and a passing fixture did not cover the public send loop.

The [portable profile](../conformance#uploads-with-simultaneous-responses) takes a normal public POST, checks the exact prefix and asks the client for its reuse decision. For the baseline, we built the new example drivers with the library sources at [9142c50](https://github.com/davidfowl/wirelab/commit/9142c50). All three passed the hint control. All three exceeded the eight-second observation limit with a complete 413 on the socket and an origin that stopped reading. This is an observation deadline. A library exchange timer could eventually abort the call.

| Profile | C# | Blood | Native Rattle |
| --- | --- | --- | --- |
| 103, complete upload, 200 | 200, ready | 200, ready | 200, ready |
| Early 200 and a chunk, then upload completion and last chunk | 200, ready | 200, ready | 200, ready |
| Complete 413 while the origin stops reading | 413, closed | 413, closed | 413, closed |
| 103 then 413, four response bytes after FIN | 413, closed | 413, closed | 413, closed |
| 413, only three of four response bytes after FIN | Failed, no output | Failed, no output | Failed, no output |

We repeated the five schedules three more times in each language. All 45 passed. In an initial unpaced test a receiver could drain the entire upload before the reply reader ran. The FIN tests now meter reads at up to 8 KiB per millisecond. They check the exact prefix, require it to be shorter than the body and withhold response content until EOF. The stalled origin independently checks that the response can arrive with no further reads at all. These are local socket observations. Different kernel queues and scheduling can change the race.

### Where the implementation enters the proof

[UploadPolicy.Refines](../lean/UploadPolicy.lean) uses the status class, computed by division by 100, and the presence of a concurrent writer. The [agreement check](../lean/UploadDecision.lean) covers validated statuses 100 through 599. The reader handles informational replies and protocol switches separately.

| Library | Evidence | Negative control |
| --- | --- | --- |
| [Rattle](../src/rattle/src/connection.rs) | Native proof of [stop_upload](../src/rattle/outbound/src/lib.rt). Lean checks that its translated implications specify exactly one result for every input in scope. | Native Rattle rejects missing 400 or stopping on 200. Delete the positive obligation and Rattle proves a function returning zero for every input. Lean rejects that weakened contract. |
| [C#](../src/csharp/ClientWire.cs) | Decode the entire Release StopUpload method, including the branch, signed comparison and negation. | Change the extracted cutoff to 401. Lean rejects the missed 400. |
| [Blood](../src/blood/connection.blood) | Match every emitted copy of the [LLVM decision](../verification/ir/stop_upload.template) before optimization and check references from both client routines. | Change the extracted unsigned cutoff to 200. Lean rejects stopping on success. |

The [native controls](check-native-grant.py) change source and invoke the compiler. The [cross-language controls](check-upload-decision.py) change extracted evidence in a temporary directory. A threshold of 401 would still pass all five socket schedules. The socket tests catch a different mistake, starting the reader too late to ever use the correct threshold.

[Duplex](../tla/Duplex.tla) models a one-shot upload with four units and one unit of queue space. Its 80-state baseline checks progress with weak fairness for work. The serial and late controls deadlock on opposite sides of observing the error head. [Lean](../lean/UploadPolicy.lean) connects the stop classifier to the model's no-further-writes rule. The model assumes that the sender honors the stop. It does not describe an early 200, the task scheduler, half-close implementation or cancellation. The public API adds the separate [reuse decision](../spec/CONNECTIONS.md#what-if-the-upload-is-still-running).

### Reproduce the public checks

Build the [client examples](../examples/client) and run the `duplex` profile there. With the [native toolchain](../docs/guide.md#toolchains) and Bazel outputs in place, run these from the repository root.

```sh
source env.sh
dotnet build verification/inspect -c Release
dotnet run --project tests/library/csharp -c Release -- client
python evidence/check-upload-decision.py
python evidence/check-native-grant.py --outbound
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
```

The native development run reused cached Rattle dependencies and rebuilt the changed targets using the Bazel action graph. The executable matched its verdict. The .NET checks used the same Http11.dll as the client example. Blood IR comes from a separate build of the same client project. None of these checks establishes the correctness of the compiler, transport or surrounding I/O loop.

The [24 deterministic C# schedules](../tests/library/csharp/ClientUploadChecks.cs) hold the write pending across a complete response, including after cancellation. Both bytewise and single-buffer reads cover 200, 399, 400, 413, 500 and 599 with either successful or failed writes. No call may release borrowed memory early. A general Stream must cooperate with cancellation and may lack a way to send FIN. Monitoring starts after writing the request head. Simultaneous stalled heads, large numbers of writer tasks, redirects, streaming request producers and pooled retries remain outside this check.
