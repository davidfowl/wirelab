# Can a server send a large reply while the client is still uploading?

The first byte and the last byte answer different questions. A client waits
for a response chunk before sending any body. A server that drains first
never sends it. A server that writes first can send that byte, fill its
socket and stop reading while the client fills the other socket.

The [shared peer](wire.py) makes those waits visible on three public listener
APIs, [.NET 11](Program.cs), [Blood](../../../bench/blood/duplex/main.blood)
and [native Rattle](../../../src/rattle/checks/duplex_progress.rs).
It requests 128 KiB send and receive buffers and sends an 8 MiB request
while reading a single 8 MiB response chunk.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: POST head, Content-Length 8388608
    S->>C: 200, chunk size 800000 (hex), first x
    Note over C: Pause response reads
    par Upload
        C->>S: Send all 8 MiB of y
    and Reply
        S-->>C: Write as much as fits
    end
    Note over C: Resume reads after sendall returns
    S->>C: Remaining x bytes, chunk end, terminal zero and EOF
```

## Run the same test on three listeners

From the repository root after toolchain setup, use ephemeral loopback ports.

```sh
source env.sh
dotnet run --project tests/server/duplex_progress -c Release -- --lease
python -m tests.server.duplex_progress.run tests/server/duplex_progress/bin/Release/net11.0/Progress --controls

(cd bench/blood/duplex && mkdir -p bin && blood check && blood lint && blood build -o bin/progress)
python -m tests.server.duplex_progress.run bench/blood/duplex/bin/progress

(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :duplex_progress)
cmp src/rattle/bazel-bin/duplex_progress.verdict src/rattle/bazel-bin/duplex_progress
python -m tests.server.duplex_progress.run src/rattle/bazel-bin/duplex_progress
python -m tests.server.duplex_progress.rattle_checks src/rattle/bazel-bin/duplex_progress
python tests/server/duplex_progress/model/check.py ../scratch/tla2tools.jar
```

Each row starts a new process. The three-second observations and the
six-second client I/O timeout are local test limits. The server normally
has 30 seconds. The driver checks the raw bytes, EOF and host counters.

| Schedule | What the peer does | Required evidence |
| --- | --- | --- |
| overlap | Wait for the first x, send the entire upload and only then read the rest | All 8 MiB of x, one terminal zero, EOF and a clean stop |
| blocked | Supply both upload bytes, hold back response reads and complete an independent echo | One response timeout at the one-second budget, only a partial chunk and EOF |
| shutdown | Pause a two-byte echo after the first byte. Complete another echo and request stop. | Grace expires after 250 ms, one cancellation and no terminal zero for the paused client |
| incomplete | After the first x, half-close the upload. Wait for rejection before reading the response again. | One rejected exchange, a prefix of the chunk and EOF |

The [bounded queue model and five controls](model/) show how the write-first error
can disappear when either queue grows. The .NET `--controls` option also
runs real read-first and write-first producers. A startup failure, a bad
head or a timeout in the wrong operation fails the check. Socket buffer
requests do not guarantee an effective window. If the whole transfer fits,
the write-first control must fail the test.

## What does a Rattle writer cost?

[Issue #175](https://github.com/davidfowl/wirelab/issues/175) used the same
peer against a native adapter on the original library at `fd87908`.
Reading first stalled before the first response chunk. Writing first
stalled during upload. A second connection completed in both cases.
The current adapter retains both orders as controls.

The [TCP implementation](../../../src/rattle/src/duplex.rs) keeps the
connection worker reading and starts one scoped writer. It duplicates
the socket once. Calls that alternate on the connection worker avoid
both costs. In the [two-slot check](rattle_checks.py), Linux
`/proc` reported these counts for the graceful listener.

| Point | Threads | Open descriptors |
| --- | ---: | ---: |
| Warm, no connections | 4 | 4 |
| One blocked writer | 5 | 7 |
| Two blocked writers | 6 | 10 |
| Both connections released | 4 | 4 |

Each occupied slot accounts for a connected socket, a graceful-stop
handle and the duplicate for the writer. These are samples at the
specified waits. They do not establish a peak memory or throughput bound.

A second check queues 13 requests behind a chunked upload with a trailer.
All 14 replies must finish in order. Another withholds response reads
until the server has stopped and joined a blocked writer. The three
error checks cover a writer failing during an unfinished read and the
producer ignoring a callback error from either side after a full upload.
Each requires exactly one application failure, no late write and no
terminal chunk. The earlier EOF check requires rejection instead.

### Does cancellation reach the other operation?

Run `python -m tests.server.duplex_progress.rattle_controls` for three
disposable rustc builds. These checks change the TCP shutdown call in
the shared library. Only a 500 on the observer connection in place of
the expected 204 counts as the intended failure.

| Directions interrupted | Upload ends early | Writer returns an error |
| --- | --- | --- |
| Both | Rejected | Application failure |
| Read only | Writer still pending at observer deadline | Application failure |
| Write only | Rejected | Reader still pending at observer deadline |

These controls check observations within three seconds. A 500 records
a missing outcome by that point. It cannot distinguish a stuck thread
from a late one. The signal in the writer-error adapter precedes the
read call, so a scheduler can also let cancellation win before the
reader enters the kernel. A missed control stays a test failure.
The native binary is checked separately on both success and failure
paths. Neither altered build has a Rattle verdict.

## Why did the original C# producer miss the last check?

At [efbe8af](https://github.com/davidfowl/wirelab/commit/efbe8affd2ba6cfe5e678ddf040f990cec6b19a8)
`Task.WhenAll` waited for both operations. The peer waited for the
exchange outcome before reading again. After three seconds the observer
on a **second connection** returned 500. The original producer is retained
as the third control. Its observer checks that the drain saw EOF, the
write is still pending and no outcome has been counted. This interval
starts in the observer handler. The test does not put a hard time bound
on the period from the TCP half-close to the server outcome.

An application can pass its own cancellation token to
[`WriteAsync`](../../../src/csharp/HttpResponseBody.cs). The producer
cancels the pending write on a read failure and still awaits both operations.
The server combines the token with its existing deadline. The upload keeps
its original token and outcome. The existing one-argument overload continues
to allow an admitted write to finish. Cancellation cannot recall bytes
already delivered.

The [controlled stream](Lease.cs) holds a borrowed payload across EOF and
ignores cancellation. It checks that the exchange stays open until the
transport returns, records one rejection and emits no trailing CRLF or
terminal zero. This tests cooperation and lifetime separately. A transport
that never returns can still prevent completion. The [lease model](model/Lease.tla)
shows the separate roles of cancellation, completion and publication.

## Which token owns the timeout?

The [first overload](https://github.com/davidfowl/wirelab/commit/8a2255aa715d8a1ce8ca8918c91eba86529e6a25)
passed the TCP and lease checks. It also used the combined token for the
elapsed-time exception. At the exact deadline with the timer callback
still pending, that exception looked like a producer cancelling its own
operation. The counter recorded an application failure.

The [clock check](WriteClock.cs) advances time one tick before, exactly
to and one tick past the limit, both before a fixed-length write and
inside the transport. Only the first offset should complete. The writer
uses the original token when its clock expires and passes the combined
token to the transport. Elapsed time can therefore end a write before
the first byte or after the transport accepted it.

The [allocation probe](allocations/) tracks the cost for a caller that
does not provide a token. Consume each returned `ValueTask` once. The
server can then reuse its suspended state for the next write.

[RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) defines
the last chunk and [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8)
defines incomplete messages. Overlap, cancellation and waiting for the
upload before finishing the reply are [local policies](../../../spec/DUPLEX-RESPONSE.md).
The [Lean check](../../../verification/duplex_response.py) covers the compiled
reader binding and admission of new writes. It does not prove cancellation
of a pending write, TCP progress or the runtime scheduler.

## Add a server

Pass an executable path in place of the Blood binary. Bind two slots on
IPv4 loopback, print the assigned port and flush. The adapter owns all
routes. Match the fixture's head order, chunk sizes and closing responses
in [wire.py](wire.py). The normal suite needs four launch modes.

| Argument | Handler work | Expected remaining stdout, one line per entry |
| --- | --- | --- |
| `overlap` | POST /overlap, drain and write concurrently | `drained 2 0` |
| `blocked` | POST /blocked, same write with a two-byte upload and one-second write limit. GET /timeout waits for that outcome. | `ResponseTimeout 1`, `drained 3 0` |
| `incomplete` | POST /overlap. GET /rejected waits for the failed transfer to retire. | `Rejected 1`, `drained 2 0` |
| No argument | Hold the first echo open across stop | `expired 2 1` |

POST / echoes each byte as a flushed chunk. Successful control GETs
return 204. GET /stop initiates graceful shutdown. The last two counts
are completed and cancelled exchanges, including the stop request.
The optional `--controls` switch is specific to the C# adapter.
