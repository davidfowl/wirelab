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
session. A 100 ms budget starts at output shutdown. EOF or a socket
error ends the loop earlier. The time is a local choice. A slow peer can
outlast them. Handoff traffic stays with its new
owner until that handler finishes. Failed writes or an unsuccessful
shutdown can still lead to an immediate close.

* [Blood worker](../src/blood/listener.blood) calls
  [finish_output](../src/blood/transport.blood) with one deadline.
* [C# worker](../src/csharp/Server.cs) uses cancellation and rents a
  separate discard buffer after normal return. Exceptions may skip staged shutdown.
* [Rattle library and fixture](../src/rattle/src/phase.rs) share one loop that recomputes the time remaining
  before each read. Kernel timeout rounding and scheduling affect timing.

## Why is there no byte limit?

All three servers used to stop after eight reads as well. A client that was
still sending a refused upload then got a reset, and the reset could
destroy the 413 before the client read it. Behind Apache up to 22 of 40
refused uploads arrived as a 502. A longer wait did not help. Without the
byte limit none of 960 were lost ([#51](https://github.com/davidfowl/wirelab/issues/51)).

nginx [discards until a time limit](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c)
and counts no bytes. We read that code and did not run its tests.

A slot is held no longer than before, because a silent client could
already keep it for the whole wait. A client that keeps sending can make
the server read for that long. An upload that takes longer than 100 ms to
arrive can still lose its reply. Raise `DrainTimeout` or `drain_timeout_ms`
if your clients send large uploads over slow links. Each such client then
holds its slot for longer.

The [wire test](../tests/library/teardown.py) sends 1 MiB late and requires
the reply and a clean EOF. It then sends without stopping and requires the
connection to end. In Rattle we ran only this test, not the proxy.

## What if we give up on a reply?

**Reset a connection when the server abandons a partial reply.** C#, C17 and
native Rattle do this. A Blood listener needs its host to lend the call.

An ordinary close asks the kernel to deliver what we have already handed over. If the client has stopped reading, the kernel keeps those bytes and tries for minutes, and the client never hears that the rest will not come. We measured this on all three servers ([#436](https://github.com/davidfowl/wirelab/issues/436)): each closed on time, and 36 to 212 KB was still in the kernel 150 s later. No limit of ours counted that memory.

- **We gave up** when a reply had begun and its write or body deadline passed, the grace period of a stop ended, or the listener evicted the reply to reclaim memory. A reset frees the bytes at once, and the client's next read fails.
- **An HTTP/1.0 client gains most.** A reply of unknown length ends with the close there, so an ordinary close makes half a reply look whole.
- **A reply handed over in full** keeps the ordinary close, however slowly the client reads. That holds if its deadline passes just as the last byte goes out. C# and native Rattle used to reset such a reply. Tests in [C#](../tests/library/csharp/ReplyEndChecks.cs) and [Rattle](../src/rattle/src/room.rs) now end the time at that exact byte, and just before it.
- **A refusal, a request that timed out and a producer that failed** keep the ordinary close too. There the client is still reading.
- **C#** closes with no time to linger. **Rattle** has no stable call for that in its standard library, so it connects the socket to no address family, which on Linux ends the connection the same way.
- **Blood** makes the same disconnect through a [layer that the host supplies](../src/blood/#resetting-an-abandoned-reply), because only a host may call C. Every listener asks for it. A host lends the typed standard library call or names the ordinary close. The worker tracks the first accepted byte across [parked replies](../src/blood/idle.blood) and clears that state after the last byte, before checking the deadline again. It [disconnects](../src/blood/shutdown.blood) only after any duplex tasks have joined. The programs that we ship or offer to copy lend it. With ordinary close, four of 42,694 earlier trials still held 102 or 164 KB seven seconds later. The [duplex check](../tests/library/duplex.py) now fails that observation on all three hosts.
- **C17** closes with no time to linger, like C#. [The connection](../src/c/core/connection.c) notes after each write whether the rest is still owed, before it looks at the clock. It was the last to change: it left 36 KB in the kernel in the same test. [Its unit test](../src/c/tests/test_connection.c) ends the time at every byte of ten kinds of reply. An HTTP/1.0 reply of unknown length counts as unfinished until the handler ends it.

[The test](../tests/library/cut_replies.py) fills a client that has stopped reading, then looks in the kernel's table for the server's end. The builds before this change fail it. Blood's inherited and address-limited listeners had no way to reset at first, so it covers them too. [The live examples](../tests/library/live_cut.py) stream to such a client too: with the ordinary close Blood's left 3.3 MB in the kernel for one stalled client. [The stores](../tests/library/store_cut.py) send 6 MiB to one and wait for the default deadline. Blood's left 2.8 MB. [Another](../tests/server/writer_pressure/mixed/stop.py) pauses a reply that waits without a worker in Rattle and ends the grace period. Our first Rattle version closed that one in the ordinary way. [reply_cut.vigil](vigil/reply_cut.vigil) states the rule. nginx has the same reset as an option, [`reset_timedout_connection`](https://nginx.org/en/docs/http/ngx_http_core_module.html#reset_timedout_connection), off by default.

**A proxy gives up in the same way.** The time for the origin's exchange can end while the client is not reading. C# counted that as a failed producer, and Blood did not record that a forwarded reply had begun. Both closed in the ordinary way and left 3.9 and 4.1 MB in the kernel for one client. [The proxy test](../tests/library/proxy.py) now covers this in all three.

## When is a bad request refused?

When the line that shows the fault has arrived. The server does not wait for the rest of the head. A client learns of its mistake at once, and the request stops holding a slot.

Rattle used to read the whole head first. A client that sent `GET ? HTTP/1.1` and nothing more kept a worker until the 10 second deadline. C# and Blood answered at once. Now all three do ([#230](https://github.com/davidfowl/wirelab/issues/230)). Trailers follow the same rule.

- **The first bad line decides** when a request has several faults. A length that no server of ours can take, above 16 MiB, gets its 413 at its own line.
- **Some answers need the whole head**, because a later line can outrank them. In order: a missing `Host`, a coding we do not support (501), an unknown expectation (417), CONNECT with no tunnel (501), a body over the listener's own limit (413), a tunnel destination that is not allowed (403) and an `https` target (421).
- **Rattle used to check the listener's body limit before the coding and the expectation.** It now follows the order above, as C# and Blood did.
- **The client may still be sending.** The refusal is followed by the same [100 ms of discarding](#why-is-there-no-byte-limit) as any other close, so a client that sends more in that time can still read it.

The [public test](../tests/library/early_refusal.py) sends 30 requests that stop at the bad line, and the same 30 with 32 KiB more behind it. It checks the order of 17 double faults and that four unfinished heads get no answer yet. [Altered builds](../evidence/check-targets.py) that read one more line first fail it, one for each server.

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
count. For our servers it shows that time alone decides. The [negative controls](../evidence/teardown.log) admit a read at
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
and trailers. Both clocks continue across refills. Received content
[moves the second one](#how-long-may-an-upload-take). The Rattle reader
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

## How long may an upload take?

A fixed 30 s for 16 MiB refuses an honest client below about 4.5 Mbit/s ([#101](https://github.com/davidfowl/wirelab/issues/101)). Renewing the deadline on every read lets a client hold a connection with one byte at a time (CVE-2018-12122). So a body earns time by arriving.

**The body deadline is the body timeout, 30 s by default, plus one second for every 65,536 bytes of body content received so far.** It is counted from the same start as before. Each server checks it after every read.

| What the client does | Result with the defaults |
|---|---|
| Sends one byte a second | Cut off at 30 s |
| Declares 16 MiB and sends little | Cut off at 30 s. A declared length earns nothing |
| Sends many tiny chunks | Only the content counts. Size lines, delimiters and trailers earn nothing |
| Sends 64 KiB in one read or in 65,536 | The same deadline, 31 s |
| Sends the byte that completes 64 KiB exactly at the deadline | Refused. Late bytes earn nothing |
| Sends at least 64 KiB in every second | Always served |
| Sends 32 KiB a second | A body up to about 1.9 MiB is served. A larger one is cut off at 60 s |

The longest a body can hold a connection is the timeout plus the body limit divided by 64 KiB. That is 30 + 256 = **286 s** by default. A buffered body also holds its [reservation](CONNECTIONS.md#how-much-body-data-may-a-listener-admit) that long. A 16 MiB upload needs about 0.47 Mbit/s. Raising `MaxBodyBytes` raises the bound, and lowering `BodyTimeout` lowers it.

| Path | What happens |
|---|---|
| Buffered body | The handler runs after the whole body arrived in time. Its own limits are unchanged |
| Streaming handler | Each read earns time for the content it takes. In Blood the whole handler call runs under the body deadline, so it gets the earned time too. In Rattle only the reads do. In C# the handler deadline does not move. With the default `HandlerTimeout` of 30 s a streaming C# upload still ends at 30 s. Raise it for slow uploads |
| Handler that drains the rest | The same rule. Drained content is received content |
| Handler that returns with input unread | The reply says close. After the reply the server [discards late input for 100 ms](#protocol-requirement-and-local-choices), as before. That input earns nothing |
| Duplex reply | The reply starts under the deadline the upload has earned at that moment, or the write deadline if that is earlier. It stays fixed. The rest of the upload earns no more |

The rule is in the three servers. The Blood and Rattle test fixtures and all our clients keep fixed deadlines. The C# fixture shares the server's reader, so it follows the rule.

### What do other servers do?

We read this code at the pinned commits. We did not run it or its tests.

| Server | Rule for a body | Longest a 16 MiB body can take |
|---|---|---|
| Apache | [20 s, plus one second for every 500 bytes](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/filters/mod_reqtimeout.c#L35-L40), added [as bytes arrive](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/filters/mod_reqtimeout.c#L74-L89). No cap by default | 9.3 hours |
| Kestrel | An average of [240 bytes a second after 5 s](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerLimits.cs#L353-L366), [counted only while it waits for data](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Infrastructure/TimeoutControl.cs#L115-L127). No cap. [Its test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/TimeoutControlTests.cs#L104-L163) averages over the whole body | 19.4 hours |
| nginx | [60 s](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_core_module.c#L3938-L3939), [started again at each wait](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L436-L439). No total | No useful limit |
| Go | [One fixed total for head and body](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1120-L1124). [Off by default](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3258-L3266) | The host's choice, or forever |

[Caddy](../evidence/CADDY.md#how-long-should-a-progressing-upload-get) can add a rate and a hard cap. Ours is closest to Apache with a rate 131 times higher and a cap that follows from the body limit. A client slower than 64 KiB a second with a large body is served by the others and refused by us.

### How is this checked?

| Check | What it covers |
|---|---|
| [C# simulation](../tests/library/csharp/SimulationChecks.cs) | A manual clock. 48 uploads cut off one tick after the deadline they earned, a trickle, a steady and a half-rate upload, a large declared length, chunk framing, late timers, the handler deadline and a duplex reply |
| [Blood schedules](../tests/library/blood/body_rate.blood) | A virtual clock. 60 schedules for buffered, streamed and drained bodies, and four for a duplex reply |
| [Rattle schedules](../tests/library/rattle/body_rate.rs) | The same 60 schedules against the native library with a scripted clock |
| [Socket test](../tests/library/deadlines.py) | One byte a second is cut off after about 30 s. A 35 s upload at 80 KiB a second is echoed. All three examples |
| [Lean](../lean/PhaseClock.lean) | `bodyBound` gives the longest time. `bodyTrickle` says that a body under 64 KiB has the fixed deadline. `bodyPieces` says that splitting a read changes nothing. `bodySteady` says that the full rate always finishes. `bodyMonotone` says that the deadline never moves closer |

Each language has altered builds: any progress renews the deadline, no extension, and an extension from the declared length. C# and Blood also have one where a duplex reply keeps earning. All must fail. The proofs are about the rule as written in Lean. Nothing connects them to the compiled servers, and they assume an accurate clock.

```sh
python evidence/check-simulation.py
python evidence/check-blood-body-rate.py
python evidence/check-rattle-body-rate.py
python evidence/check-clock.py
python -m tests.library.deadlines
```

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

## What if the last write succeeds too late?

Imagine a server with a 10 ms write budget. It spends 3 ms on the head and 4 ms on the body. The last write starts with 3 ms left and returns success exactly 3 ms later. The entire response may be on the wire. Can the server invoke a handler for a second request it already has in memory?

**No.** We expire the budget at equality. The server releases the write lease after the transport returns, then retires the connection. It cannot retract bytes, resume an interrupted response or send an error status after commitment. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) leaves timeout policy to implementations. This is a local rule about connection ownership.

| Elapsed at entry | Last call | Transport result | Can the clock permit a successor? |
| ---: | ---: | --- | --- |
| 7 ms | 2 ms | Success | Yes, if framing and all other reuse rules allow it |
| 7 ms | 3 ms | Success | No, even if every byte was sent |
| 7 ms | 2 ms | Success after cancellation | No |
| 7 ms | 1 ms | Failed after a prefix | No, regardless of remaining time |

The budget starts at the first write of an ordinary final response. The head, any streaming producer, body, terminal framing and final flush share it. A short write, a retry and a new chunk each consume time. None can renew it. Handler preparation and a [protocol switch](HANDOFF.md) have separate rules.

| Public server | Implementation and regression test |
| --- | --- |
| [C#](../src/csharp/HttpResponseBody.cs) | A cancellation timer wakes cooperative I/O. The writer checks both elapsed time and cancellation around each write. [32 cases](../tests/library/csharp/ResponseDeadlineChecks.cs) let a transport return normally after cancellation or deadline expiry. The 100 Continue write uses the body budget. |
| [Blood](../src/blood/application.blood) | One deadline includes the host flush. [23 cases](../tests/library/blood/response_writes.blood) use a virtual clock, exact expiry, short writes and cuts around a borrowed 4 KiB body. The body need not fit in the reusable head buffer. The CRLF and zero chunk precede the trailer section and do not consume its field budget. |
| [Native Rattle](../src/rattle/src/lib.rs) | Each blocking wait is capped at the remaining time. A successful return gets another check. [18 cases](../src/rattle/checks/server_handoff.rs) include one interrupted retry, 13 late completions and four flush failures. A [buffered peer](HANDOFF.md#can-both-peers-wait-after-the-server-writes-100) requires a visible response before it releases more input. Both Rattle and Blood give 100 Continue a separate budget. |

[Lean](../lean/PhaseClock.lean) proves `finishWrite_iff` for any finite list of elapsed gaps, positive limit and last elapsed interval. Time permits reuse exactly when total elapsed time is strictly below the limit and cancellation is absent. The [Rattle contract bridge](../lean/ClockBridge.lean) checks the remaining-time calculation. Neither proves that a program samples every completion or that the kernel wakes a blocked thread. A custom transport must honor its timeout. A synchronous callback can still stall a worker.

[Removing the last interval](../evidence/check-clock.py) breaks the theorem. The equivalent change in C# removes the check after the transport returns. At [66fa798](https://github.com/davidfowl/wirelab/commit/66fa798) a cancelled HEAD then reached a second handler. Keeping the second request in memory prevented a new transport read from masking the mistake.

At [791fba7](https://github.com/davidfowl/wirelab/commit/791fba7) both builds passed all 32 schedules. A later [guard before dispatch](../src/csharp/Server.cs) can stop that second handler even when the first exchange was counted as successful. The [updated control](../evidence/check-response-deadline.py) also checks the recorded outcome. A cancelled HEAD must count once as `Cancelled`. A timer expiry must count once as `ResponseTimeout`, or `BodyTimeout` for 100 Continue. Removing the completion check now fails on `Completed=1` for the cancelled HEAD.

```sh
python evidence/check-clock.py
python evidence/check-clock-bridge.py
python evidence/check-response-deadline.py
tests/library/blood/checks --response-writes
src/rattle/bazel-bin/handler_checks --server-write-budget
```

## What if a cancelled read returns bytes?

A handler is waiting for the last byte of a trailer section. The host cancels the connection. The next read returns that byte and a complete second request. The socket can close without sending a response in either of these cases.

* The handler observes cancellation and cannot read the trailers.
* The handler receives the trailers, acts on them and only encounters cancellation on its next write.

An observer at the socket cannot tell which occurred. [Issue #19](https://github.com/davidfowl/wirelab/issues/19) reproduced the second behavior in C# with a controlled stream.

```mermaid
sequenceDiagram
    participant H as Host
    participant S as Server
    participant T as Transport
    participant A as Handler
    S->>T: Read into server-owned storage
    H->>S: Cancel the connection
    T-->>S: Return bytes normally and release storage
    S->>S: Sample the request token
    alt Cancellation is visible
        S-->>A: Fail an outstanding pull without publishing its result
        Note over S,A: No buffered dispatch or successor
    else Still live
        S-->>A: Deliver the validated result
    end
```

[RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) defines message completeness. [Section 9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires consuming the request or closing before reuse. **Cancellation visibility is local policy.** A complete wire message alone does not authorize delivery.

For a successful input operation the server waits until the transport releases the read buffer, then samples cancellation before publishing the result. A cancellation observed at that sample wins. The server keeps earlier results intact, publishes no new bytes or trailers from that operation, starts no buffered handler and never reuses the connection. A later signal cannot retract a result already authorized by the sample. An admitted exchange under [graceful shutdown](SHUTDOWN.md) may still finish. Only actual cancellation triggers this rule.

| Observation in C# | Where the server samples |
|---|---|
| Buffered request | After the body pump returns or the complete fixed body advances in the input window, before replacing the deadline and dispatching |
| Handler reading or draining | After decoded input becomes available, before copying, advancing or returning end-of-body |

[ReadCompletion.lean](../lean/ReadCompletion.lean) interprets the two small instruction sequences extracted from the Release library. Its independent rule keeps the prefix of sampled results preceding the first cancellation. For arbitrary finite sequences under one sticky signal, the modeled checks produce exactly that prefix. Removing either check still permits every live read. The cancelled cases distinguish that weaker rule.

[Reproduce the checks](../tests/library/README.md#request-cancellation-at-completion). The inspector identifies the normal await continuation and resolves metadata. Lean assumes those inputs and the documented token behavior. This leaves the surrounding control flow, exceptional returns, buffer ownership, runtime and ordering of real callbacks outside the proof. A deadline whose timer has yet to signal needs [a second check](#can-the-last-byte-be-too-late-before-the-timer-fires). This proof covers C# only.

## Can the last byte be too late before the timer fires?

Yes. A timer wakes a blocked read. A successful read can finish before the callback runs, even though the last byte consumed the rest of the budget. The [C# server](../src/csharp/Server.cs) now samples a monotonic clock after decoding, before either returning bytes or trailers to the caller or dispatching a buffered request.

Suppose the deadline is tick 30 and the token remains live. The input contains the final trailer delimiter followed by a complete GET.

| Clock at the sample | Handler observing the trailer | Successor |
|---|---|---|
| 29 | Can see the validated trailers | Eligible if the response completes and reuse is allowed |
| 30 | Read fails | Never dispatched |
| 31 | Read fails | Never dispatched |

In C#, the body clock starts before any 100 Continue. The buffered handler has a separate handler budget after input finishes. A streaming handler shares the shorter of the handler and body budgets. A tie is counted as a body timeout. Both limits are the ones [in force at that moment](#how-long-may-an-upload-take). This is a local choice under [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5). The monotonic check governs publication. It cannot force a transport to return or preempt synchronous code.

### Which clock check can the C# reader skip?

The handler reads `a` from a three-byte fixed-length body. The deadline expires while it is processing that byte. Its second read asks for `bc`. The answer depends on the deadline even when all three bytes arrived together.

| Input at the second pull | Before requesting decoded data | Before copying into the handler's buffer |
|---|---|---|
| `bc` already in memory | No wait possible, skip the first clock check | Check cancellation and elapsed time |
| Input exhausted | Check before starting a transport wait | Check again after a successful refill |
| Chunked body with unread input | Keep the check because completing a chunk or trailers can require a refill | Check again before publishing data or completion |

In all three cases the application keeps `a`. At expiry it gets no more bytes and cannot authorize a reply or a successor. A decision to publish uses the **later** observation. Moving the check to the start of the call would lose that guarantee.

[The entry schedules](../tests/library/csharp/RequestDeadlineChecks.cs) put the clock one tick before, exactly at and one tick after expiry, with either a shorter body budget, a shorter handler budget or a tie. They track transport reads and the handler's destination separately. A reply alone cannot reveal whether the server began a late wait or copied late bytes.

The [deadline driver](../evidence/check-request-deadline.py) checks all 18 entry schedules and builds two controls. Changing `pos >= end` to `pos > end` starts an expired transport read in six empty-buffer schedules. Removing the clock check after decoding copies `bc` in six schedules with buffered input. Both changes also fail their corresponding Lean checks.

[ReadCompletion.skipOnlyBuffered](../lean/ReadCompletion.lean) interprets the branch instructions from [the Release assembly](../evidence/check-request-deadline.py). It identifies the only skipped case as fixed mode with an unread input byte. `publication` checks that the call to the same clock helper remains after the cancellation guard. `bufferedDecision` proves that with monotone observations and a fixed limit, testing both times gives the same admission decision as testing just the later time **at the same publication instant**. This does not predict how long either implementation runs.

The extractor resolves the receiver, fields, branch targets and normal await continuation. We trust that mapping, the value of [Mode.Fixed](../src/csharp/Policy.g.cs) and the [payload routine](../src/csharp/Server.cs) returning from existing fixed input without waiting. The [measurement](../bench/csharp/request_cost/buffered_clock/README.md) counts clock observations and transport reads independently.

### Does Blood follow the same rule?

Yes. [One function](../src/blood/request_body.blood) samples cancellation and the clock after a successful body read, before the server publishes bytes or trailers or dispatches a buffered request. A tie is late and counts as a body timeout. Blood handlers have no deadline of their own, so only the body budget applies. [36 schedules and six altered builds](../tests/library/README.md#late-body-reads-in-blood) test this. No proof connects it to the compiled code. For the separate budgets used to send 100 Continue, see [write completion](#what-if-the-last-write-succeeds-too-late).

### How does a Rattle listener sample cancellation?

A streaming handler has already read `abc`. The transport returns `d`.
Before the reader publishes that result, the host calls stop. An admitted
request may finish during grace. If the host's cancellation signal has
already been set when the worker checks it, the read fails, the destination
stays unchanged, and the handler keeps only `abc`. The same decision
applies to a refill that would finish a trailer section. In either case
a pipelined GET must stay outside the stopped listener.

The [listener](../src/rattle/src/shutdown.rs) sets one sticky flag at
forced cancellation. The [body phase](../src/rattle/src/phase.rs) samples
it on success after checking the transport result and deadline. This
keeps the listener lock off the refill path. Data brought in by an earlier
successful read is already authorized. An independent worker check can
also prevent buffered dispatch. Checking only whether that handler ran
would miss the streaming case.

See the [two orders on a real listener](../tests/library/rattle/#what-if-the-listener-stops-after-a-successful-read)
and [Vigil model](vigil/read_cancel.vigil). This rule concerns observable
cancellation. The check does not promise that the monitor sets the flag
at a particular wall-clock instant. A caller-owned transport without a
listener has no such signal.

### Can the correct remaining time give the wrong answer?

Yes, if it was correct **before** the read. The [native Rattle reader](../src/rattle/src/phase.rs) computes the remaining budget twice. Its first result caps the socket wait. Its second decides whether the caller can see the result. Bytes that an earlier read brought in time wait for nothing, so the parser takes them without asking again, as Blood's does. Bytes of a late read stay refused, though they are in the same buffer. [A scenario](vigil/at_hand.vigil) states the rule, and [a test](../evidence/check-rattle-startup.py) catches three altered readers. The [clock contract](../src/rattle/clock/src/lib.rt) can validate the calculation for either sample.

Suppose a chunk contains `abcd`. The handler already read `abc`. The next successful transport read returns `d`, the end of the chunk, trailers and the next request exactly at the deadline.

```mermaid
sequenceDiagram
    participant H as Streaming handler
    participant R as Body reader
    participant T as Transport
    H->>R: Read the next bytes
    R->>T: Read with time remaining
    T-->>R: d + framing + successor at expiry
    alt Check time again
        R-->>H: Error, destination unchanged
    else Reuse the earlier sample
        R-->>H: d
        H->>R: Read to the end
        R-->>H: Complete, and the next request runs
    end
```

The check after the read is the only one that can tell. Until we stopped asking the time for bytes at hand, the next line of framing caught this mistake too, after the handler had already seen the late byte.

**What Lean establishes.** For any representable budget `L`, elapsed time `t` before the read and wait `w`, [ClockBridge.staleSample](../lean/ClockBridge.lean) proves the earlier result admits a read that the later one rejects exactly when `t < L ≤ t + w`. Both results must satisfy the translated Rattle contract. With time left, `needCompletion` shows that a fixed decision based on the earlier observation cannot classify both an immediate success and a tie correctly.

**What we tested.** The [native test](../tests/library/rattle/README.md) checks 45 schedules with a controlled clock. Using the earlier value at the second check still passes the native theorem and verdict steps. It breaks all 30 late schedules. These cases use a body clock already in progress. As in Blood, Rattle starts that clock after any 100 Continue write.

**Which sample does the binary use?** We [traced the compiled reader](../evidence/REFILL.md) from each clock call to the branch that tests its result. In both native versions of `Phase::fill_buf`, every modeled successful refill uses the second observation to decide whether to return success. Lean rejects a change that keeps both calls but reloads the first value. This checks the return decision under the stated ABI and clock assumptions. The handler test above checks which bytes actually arrive.

### Is a socket error enough to identify a body timeout?

Suppose the body has 300 ms to arrive. The first two bytes of a four-byte upload arrived with the headers. The next operation fails with Linux `EAGAIN` at 300 ms. Which outcome should the server report?

* **Setting the socket timeout failed.** Rattle reports `TransportFailed`. No read took place.
* **The read failed.** Rattle checks the phase clock at completion. It reports `BodyTimeout` at equality. One nanosecond earlier it would report `TransportFailed`.

This is a local choice under [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5). It applies after a live pre-check, with no forced shutdown. [Lean](../lean/ClockBridge.lean) proves that a classifier given just the error number and elapsed time cannot satisfy both rules (`operationMatters`). Given a result satisfying the translated Rattle clock contract, `failureAgreement` relates the modeled rule to debiting the gaps between successive events for any positive 64-bit budget. The operation and the timing of the sample are inputs to the proof. The [native experiment](../tests/library/rattle/README.md#which-upload-operation-failed) exercises those choices in the reader.

### What did the reference implementations contribute?

These are source observations at the [pinned revisions](../evidence/sources.lock). The four engines use different timeout policies.

| Reference | Observation | Consequence for this test |
|---|---|---|
| Kestrel | Its [fixed reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ContentLengthMessageBody.cs#L58-L93) and [chunk pump](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1ChunkedEncodingMessageBody.cs#L100-L120) check timeout state after a read. A [test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/MessageBodyTests.cs#L883-L905) advances the reader before timing out. | Exercise fixed data, chunks and a trailer after prior progress. |
| Go | [net/http sets a connection deadline](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1176-L1189). Its [test handler](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L928-L944) attempts a reply after a timeout. | Let the handler catch the error and try to succeed. Our policy suppresses that response. |
| nginx | The [request-body loop](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L432-L461) arms a timer while waiting and preserves pipelined input before invoking the completion callback. | Put the successor in the same read so another wait cannot mask a missing check. |
| Node | A [periodic check](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L896-L916) inspects expired connections. | Separate the instant a deadline expires from the instant code receives a timeout signal. |

### Evidence and limits

Run `dotnet build verification/inspect -c Release` and `python evidence/check-request-deadline.py` after sourcing `env.sh`. The [driver](../evidence/check-request-deadline.py) keeps the twelve cancellation cases and substitutes a controlled monotonic clock and disabled timer wakeup in temporary builds. Across three input cuts and five budget configurations it checks one tick before, exactly at and one tick after expiry. The buffered cases vary which limit is shorter. The streaming trailer cases advance the clock after reading data and again at the trailer boundary. An inclusive comparison fails all fifteen equality cases. Ignoring elapsed time fails those fifteen and all fifteen later cases.

[Lean](../lean/ReadCompletion.lean) checks the signed comparison extracted from the compiled library. It relates a successful pull to cancellation state and the sum of elapsed gaps being strictly below both limits. The inspector checks that both normal continuations call the clock helper. Clock accuracy, the helper's argument selection, callback behavior and actual runtime scheduling remain assumptions or test evidence. We have not run these controlled-clock schedules against the four reference engines.
