# When can we close the socket?

A framing decision answers which message owns the bytes. It does not tell
the transport when the peer has read the response. This distinction showed
up in a [local run](../evidence/regroup-before.log). Blood sent the expected
error status and headers. The client then got a reset while checking for
EOF. We observed the reset once. We did not record a packet trace or the
exact split in that run, so the precise timing remains unknown.

## Protocol requirement and local choices

[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
requires a server that sends a close option to initiate closure after the
response and prohibits processing further requests on that connection.
It describes a staged TCP close to avoid a reset obscuring a response.
A parser may reject a field before the rest of the head arrives. Closing
a socket with unread input can send a reset. The status alone misses this.

Our direct listeners end HTTP processing, shut down the TCP write side,
then discard late input. Already buffered data is abandoned with the
session. The discard loop can perform at most eight successful reads of
up to 8,192 bytes each. A 100 ms budget starts at output shutdown. EOF
or a socket error ends the loop. These numbers are local choices. A slow
or prolific peer can outlast them. Handoff traffic stays with its new
owner until that handler finishes. Failed writes or an unsuccessful
shutdown can still lead to an immediate close.

* [Blood worker](../src/blood/listener.blood) calls
  [finish_output](../src/blood/transport.blood) with one deadline.
* [C# worker](../src/csharp/Server.cs) uses cancellation and rents a
  separate discard buffer after normal return. Exceptions may skip staged shutdown.
* [Rattle library and fixture](../src/rattle/src/phase.rs) share one loop that recomputes the time remaining
  before each read. Kernel timeout rounding and scheduling affect timing.

## Why test the public listener separately?

At `e479c1f`, the Rattle fixture called the drain loop. The application library
dropped its socket as soon as the request loop returned. Both could deliver
the correct status, fields and body.

The [regression](../tests/library/teardown.py) sends a closing GET followed
in the same write by a second request. With a 56-byte successor, all three
libraries returned a single response and clean EOF. A 32,833-byte successor
exceeds the read-ahead buffer. On Linux the old Rattle example returned the
correct body, then a reset. C# and Blood ended with EOF. TCP segmentation and
kernel buffering affect whether the reset occurs.

The [public Rattle listener](../src/rattle/src/lib.rs) now runs the same
teardown as the fixture on both success and early return. After the fix all
three examples passed four trials per tail size, including the empty control.
Build the [native examples](../tests/library) and run
`python -m tests.library.teardown`. Use `RATTLE_EXAMPLE` to replay an earlier binary.
A reset after the discard budget runs out remains possible.

## What the checks establish

[Lean](../lean/Teardown.lean) models read admissions with elapsed time,
positive sizes, and EOF. It checks the exact prefix and byte bound for any cutoff and read
count, then specializes to 65,536 bytes and the default 100 ms. The [negative controls](../evidence/teardown.log) admit a read at
the cutoff or an extra byte per read. Each violates the bound. The
model assumes correct clock samples. No wall-clock scheduling guarantee
or proof of TCP behavior follows.

Run these commands from the project root with the pinned tools.

```sh
source env.sh
./verify.sh native
bash evidence/check-regroup.sh
```

The [wire test](../tests/framing/regroup_checks.py) checks 697 coding cases and each
two-write split of 18 requests per listener. It checks the response
status, absence of an interim grant on error, zero Content-Length, close
and EOF. TCP may combine writes. A separate check keeps nine client write
sides open, sends two requests per socket with close on the first and
requires exactly one reply. It checks worker recovery with a generous
timeout. [Staged runs](../evidence/regroup-staged.log) used separate
builds, including a C# version with a dedicated discard buffer.

## Separate deadlines for incoming messages

The read clock starts afresh for each request head. It runs across the
request line and all fields. The next clock covers the payload, chunks
and trailers. Both clocks continue across refills. The Rattle reader
borrows the existing buffer for each phase so buffered bytes remain
available to the next phase or handoff. The write side still uses
operation timeouts in Rattle. Local scheduling and processing between
reads can extend observed wall time.

The [previous Rattle build](../evidence/phase-before.log) left an
unfinished field open for more than 13 seconds. One write five seconds
in was enough to expose the distinction between an idle timeout and a
ten-second deadline. [The phase test](../tests/server/phase_checks.py) splits start lines,
fields, fixed bodies and trailers, keeps each client write side open,
then checks EOF and a fresh request. [Staged results](../evidence/phase-staged.log)
cover four workers in C# and Blood and eight in native Rattle.

```sh
source env.sh
RATTLE_EXE=src/rattle/bazel-bin/wire python -u -m tests.server.phase_checks
```

The checks use generous wall-clock tolerances. They cannot prove a
scheduler bound or a guarantee under arbitrary load.

## Screening for missing requirements

[Node's keep-alive test](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/test/parallel/test-http-server-headers-timeout-keepalive.js#L45-L99)
expects a successful first exchange followed by a 408 when a subsequent
head takes too long. Our listeners close silently on these read timeouts.
[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
leaves the timeout length to implementers.
[RFC 9110 §15.5.9](https://www.rfc-editor.org/rfc/rfc9110#section-15.5.9)
describes what 408 means. Sending that response is a separate policy.

[Three historical Node.js records](../evidence/CASES.md) informed the
clock requirements. CVE-2018-12122 and CVE-2019-5737 distinguish receiving
a head from receiving a subsequent head. CVE-2020-8251 describes delayed
submission and loss of availability. The [fresh-connection check](../evidence/phase-main.log)
is a local worker recovery criterion. No one-to-one mapping to that
incident's implementation is claimed.

The [Lean model](../lean/PhaseClock.lean) consumes elapsed gaps. For any
positive budget the result depends only on total elapsed time within a
phase. Once it expires no suffix restores it. The next head starts with a
fresh budget if the prior request completed and reuse was permitted.
[The changed model](../evidence/clock-proofs.log) keeps the entire budget
on each progress event. Lean checks the witness in which two five-second
gaps pass but one ten-second gap fails. The [second request test](../evidence/persistent-phase.log)
checks actual local connections. The model assumes complete accounting
of elapsed time. The [native arithmetic check](#one-budget-across-many-reads) assumes that the OS samples represent those gaps.

The [additional metadata screen](../evidence/phase_screen.py) uses five
case-insensitive expressions on CNA titles and English descriptions in
the pinned archive. Among 433,205 published records, [75 matched](../evidence/phase-screen.json).
Three overlapped the earlier 1,402 candidates. The resulting 1,474 are
review candidates, including unrelated products and protocols. The
expressions reflect known cases and cannot measure recall. The screen
can miss descriptions without explicit timing language.

```sh
source env.sh
python evidence/phase_screen.py ../scratch/cves.zip
python evidence/case_index.py --check
python evidence/check-clock.py
```

## One budget across many reads

A head starts at time 0 with a ten-second allowance. The reader receives more of the Host field after six seconds. How long may the next read wait? The first Rattle library gave it another ten seconds. The fixture gave it four. Both versions had passed the same request splitting tests because those tests sent the two pieces immediately.

Both paths now borrow the same [buffered reader](../src/rattle/src/phase.rs). They start a clock once per phase. Before a refill the reader arms the socket for the remaining time. After the refill it checks the clock again because the OS can round up a timeout. At equality the phase has already expired. Timeout closes the connection silently. A complete request can start a new head budget only if reuse is allowed.

The [Rattle contract](../src/rattle/clock/src/lib.rt) computes the remaining nanoseconds from the time since entry. The [Lean model](../lean/PhaseClock.lean) subtracts one gap at a time. [ClockBridge.agreement](../lean/ClockBridge.lean) proves that the translated clauses give the same decision for every finite list of gaps and every positive budget that fits in 64 bits. Elapsed values above the representable range count as expired. This assumes an accurate monotonic clock and correct placement of samples. It gives no scheduling guarantee.

The [native controls](../evidence/native-clock.log) reject renewing the budget and returning a positive wait at equality. Removing the clause for time before expiry lets an implementation always return zero. [Lean checks](../evidence/clock-bridge.log) that the weaker contract allows both 0 and 6 after four of ten units. A rule that only forbids waiting too long can still reject every timely request.

After [building the examples](../tests/library), run from the project root

```sh
python evidence/check-native-grant.py --clock
python evidence/check-clock-bridge.py
python -m tests.library.deadlines
```

The [socket test](../tests/library/deadlines.py) spends part of the first head's budget, completes it, and makes progress inside the second head. It separately crosses from chunk data into trailers and checks a fresh connection after expiry. Its timing windows allow scheduler variation. The tests use the default 10 and 30 second settings.
