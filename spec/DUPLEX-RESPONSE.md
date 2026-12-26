# Can a client wait for a reply before finishing its upload?

A client sends `a` and waits for an acknowledgement before sending `b`. The application wants to acknowledge each record as it arrives. If the server drains the upload before starting the response, each side waits for the other. A buffered transport creates the same wait if the application writes the acknowledgement and forgets to flush.

The [.NET 11 server](../src/csharp/Application.cs) supports this exchange through [`HttpResponse.Duplex`](../src/csharp/Messages.cs). Return it directly from a three-argument request handler. One read and one write or flush can overlap. Each direction has one owner. The server flushes the head before calling the producer.

```csharp
using System.Buffers;
using Http11;

await HttpServer.ListenAsync(new ServerOptions(), (request, body, cancellation) =>
{
    if (request.Method != "POST") return ValueTask.FromResult(new HttpResponse(405)
    {
        Headers = { new("Allow", "POST") }
    });

    return ValueTask.FromResult(HttpResponse.Duplex(async (input, output, token) =>
    {
        byte[] block = ArrayPool<byte>.Shared.Rent(8192);
        try
        {
            int count;
            while ((count = await input.ReadAsync(block)) > 0)
            {
                await output.WriteAsync(block.AsMemory(0, count));
                await output.FlushAsync();
            }
        }
        finally { ArrayPool<byte>.Shared.Return(block, clearArray: true); }
    }));
});
```

This example echoes bytes. An application that acknowledges records needs its own record boundaries. TCP read sizes and HTTP chunk sizes can change in transit. The server borrows each outgoing slice until its write completes.

## Who can finish the exchange?

The [socket check](../tests/server/duplex/Loopback.cs) consumes the first byte in the handler, then transfers the remaining request to a producer. The old reader expires. The new one keeps the original content length and resumes at the existing cursor. It can read trailers after completion.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    participant P as Producer
    C->>S: POST head with Expect
    S->>C: 100 Continue
    C->>S: First request byte
    S->>C: 200 head, chunked
    S->>P: Transfer reader and writer
    P->>S: Start read for next byte
    P->>C: Write and flush first response chunk
    C->>S: Second byte, zero chunk and trailer
    alt Final blank line and queued GET
        S->>P: Return end of request and trailers
        P->>S: Finish both directions
        S->>C: Last response chunk and trailers
        S->>C: 204 for queued GET
    else EOF before final blank line
        S->>P: Read fails
        S->>C: Close with incomplete response
    end
```

[RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) puts the trailer section after the zero chunk. Its final empty line matters. [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) defines incomplete messages. [§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires consuming the request or closing before reuse. [§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) discusses monitoring responses during transmission.

Our **local rule** requires a complete request even to finish a closing duplex response. Always read to the end or call `input.DrainAsync()`. Only a successful producer with both handles retired can release the staged terminal zero and negotiated response trailers. A failed final flush might already have delivered those bytes. It still prevents reuse. No failure after commitment can start another status line.

| Situation | Decision |
|---|---|
| Normal streaming handler returns a regular response | Retire its reader. Unread input forces close. |
| Buffered handler, HEAD, CONNECT or a hint continuation selects duplex | Reject before the duplex head. A duplex response must carry content and uses chunked framing. |
| A producer catches a request read failure | Refuse new writes and flushes. An operation admitted before the failure can still finish. |
| A producer abandons a read or flush | Retire both handles, cancel and join the pending operation before returning pooled memory. |
| Host cancels or time runs out | Stop output. A borrowed transport must support a concurrent read and write and cooperate with cancellation. |

In .NET the reader retains the original shorter body or handler budget, starting before any Continue. The body deadline includes [the time the upload earned before the transfer](TEARDOWN.md#how-long-may-an-upload-take). After it the deadline stays fixed. Output, including the final flush, has the earlier of that deadline and the write deadline starting at transfer. The earlier timer signals both directions. The read publication check still uses the original read clock. If the write timer callback is late, a read can succeed after the write budget expires. An elapsed write check still blocks subsequent output. [Read publication](READ-PUBLICATION.md) explains why a count already granted to the application stays valid.

## What does Blood guarantee?

The [Blood handler](../src/blood/README.md#replying-during-an-upload) chooses duplex in two steps. The listener first budgets a writer alongside each worker with `allow_duplex`. Then `handle_stream` calls `res.duplex()` for an individual exchange. Only a streaming request can transfer its cursor. A disabled server, a fixed response length, HEAD, CONNECT, switching protocols or mixing Early Hints with duplex cannot enter this producer.

The [producer](../src/blood/duplex.blood) gets a single scoped operation. It can read, drain or write. Supplying outgoing bytes to a read or drain pairs the operations. There are two execution paths.

| Host | Order | What a test can establish |
|---|---|---|
| [Listener](../src/blood/shutdown.blood) | Fork one writer, advance the sole input cursor, join before returning. | The client can wait for output before uploading and defer reading the rest until its upload finishes. |
| [Hosted connection](../src/blood/listener.blood) | Write, call the host's flush hook, then read. | Each acknowledgement crosses the flush boundary. A large paired write can still block input until its deadline. |

In Blood the body clock starts **after** flushing any 100 Continue. As in .NET, it includes the time earned before the transfer and then stays fixed. The write clock starts when the server prepares the final response. The earlier deadline governs the duplex head, both directions, the terminal chunk and the final flush. The producer must cooperate. Neither clock can interrupt arbitrary handler computation.

If a paired write fails after a successful read, the caller's destination is truncated to its previous length. Bytes already sent cannot be recalled. The input cursor cannot be retried, output stays failed and the connection closes. A final flush failure can leave a complete-looking response on the wire and still prohibit reuse.

### Why test both directions?

The [hosted cases](../tests/server/duplex/blood/run.py) hold back the last byte of a trailer delimiter, observe flush calls and check what happens to a queued GET. They cannot establish that the listener schedules simultaneous work. The [listener cases](../bench/blood/duplex/) require an 8 MiB transfer each way. The peer waits for the first response byte before sending its body, then withholds the rest of its reads until the upload is sent. A drain-first implementation cannot send that byte. A write-first implementation stalls when the socket queues fill.

The [compiled check](../tests/server/duplex/blood/proof.py) decodes the pre-optimization Blood control flow for `duplex_end` and checks the result branch in the producer. [Lean](../lean/BloodDuplex.lean) compares all 16 inputs to the four conditions for finishing, then relates that decision to the shared framing rule for arbitrary event traces. The proof assumes an accurate completion bit and latched failures. It does not verify the socket scheduler, argument provenance, the final write or later compiler stages.

In a [changed build](../tests/server/duplex/blood/mutation.py) we removed just the request completion requirement. Complete uploads still passed. Returning after the first byte emitted a premature terminal chunk and trailers. With chunked input the unread data delimiter then became an empty request line and produced an extra 400. The test checks both effects. The common TLC model below covers delayed forwarding and ownership, but has no model of Blood's carrier limit.

## Why opt in?

The [Go HTTP/1 writer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1522-L1536) explains the opposite deadlock. Some clients send the whole body before reading any response. Large simultaneous writes can fill both sockets. Go lets a handler enable duplex and [tests per-byte progress](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/responsecontroller_test.go#L295-L343) with explicit flushes. This is a source comparison. We did not run that test.

Here the application elects duplex by returning a distinct response. Choose it only for peers and intermediaries that can read and forward while uploading. A buffering proxy can defeat the acknowledgement protocol. A 200 head alone cannot tell a client whether the server consumed its last byte.

## What escaped the first checks?

At [c1678da](https://github.com/davidfowl/wirelab/commit/c1678da) the server withheld the terminal zero after a failed read. The producer caught EOF and returned. All tests passed. An independent reviewer changed the catch block to call `WriteAsync` with `after`. The client received `5\r\nafter\r\n` before EOF. **An incomplete response can still contain a chunk that should never have been sent.**

The [fix](https://github.com/davidfowl/wirelab/commit/3df3ac8) checks the reader's failure at admission of each new write and flush. The TCP test now tries both after EOF. Fixed length and chunked uploads exercise different boundaries. The [controlled transport](../tests/server/duplex/Controlled.cs) separately checks flush ordering, three competing clocks, cancellation, failure, one abandoned operation in either direction and the outcome counters.

The [Lean model](../lean/DuplexResponse.lean) compares finite traces against a separate grammar for fixed and chunked input. It preserves ordered chunks on success, excludes later output after failure and requires a successful terminal write before reuse. It assumes validated events and a truthful report of producer and handle retirement. It orders a concurrent write admitted before failure ahead of the failure if that write completes.

The [compiled check](../verification/duplex_response.py) resolves metadata in the Release assembly and extracts the volatile failure getter and the guard in the asynchronous writer. Lean checks the null, healthy and failed reader decisions and rejects two inverted instructions. That still left a missing assumption. In a temporary build we replaced `upload = input;` in [HttpResponseBody.cs](../src/csharp/HttpResponseBody.cs) with `upload = null;`. The [first compiled check](https://github.com/davidfowl/wirelab/blob/1307c7e/verification/duplex_response.py) passed. The writer correctly allowed an ordinary response and the TCP test saw the extra chunk again.

The inspector now also extracts the store, null test and callback invocation in `ProduceAsync`. It checks that all three loads name the same input field and that the writer reads the upload field the producer stored. Lean rejected the null store from the altered DLL. This check assumes control reaches the extracted blocks with stable receiver and input references. It does not prove every caller goes through the blocks, the timing of concurrent memory accesses or the correctness of the runtime.

The [TLA+ model](../tla/DuplexResponse.tla) explores one request through a FIFO proxy with two payload units, fixed or chunked framing, one optional sequence of zero, trailer and blank line, and a response head, one data chunk and a terminal chunk. It checks permission to reuse. It assumes weak fairness of advancing actions, reliable forwarding of flushed bytes and cooperative joins. The bounds exclude socket capacities and real timers.

TLC explored 27,204 distinct states. Hiding the head or the first flushed chunk deadlocked the waiting client. Premature completion, ignoring a producer failure, reuse on close and skipping handle retirement each failed a separate invariant. Removing just the ownership invariant let the cleanup error pass in 39,576 states. The wire checks alone cannot establish buffer ownership.

## Repeat from the repository root

```sh
source env.sh
dotnet run --project tests/server/duplex -c Release
dotnet build verification/inspect -c Release
python verification/duplex_response.py
python tests/models/duplex_response.py /path/to/tla2tools.jar
(cd tests/server/duplex/blood && mkdir -p bin && blood build -o bin/duplex)
python -m tests.server.duplex.blood.run tests/server/duplex/blood/bin/duplex
python -m tests.server.duplex.blood.proof
python -m tests.server.duplex.blood.mutation
(cd bench/blood/duplex && mkdir -p bin && blood build -o bin/progress)
python -m bench.blood.duplex.run
```

Use the [pinned TLC build](../scripts/setup-toolchains.sh). The [runner](../tests/models/duplex_response.py) checks its digest, the passing model, six faults and the weakened specification. The public API checks cover .NET 11 and Blood. Native Rattle still needs duplex server responses. The bounded model does not establish progress for arbitrary proxies or prove an end-to-end implementation.
