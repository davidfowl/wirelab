# Who owns the bytes after a final response?

A client sends HEAD, GET and OPTIONS on one connection. The origin sends a 103, then a 200 with Content-Length 900. The very next bytes spell HTTP/1.1. Should the client read 900 bytes, close the connection or start another response?

```mermaid
sequenceDiagram
    participant C as Client
    participant P as Ordered intermediary
    participant S as Origin
    C->>P: HEAD /1, GET /2, OPTIONS *
    P->>S: Forward all three in order
    S-->>P: 103 Early Hints
    P-->>C: 103 leaves HEAD outstanding
    S-->>P: 200 with Content-Length 900
    S-->>P: 200 chunked with ab and one trailer
    P-->>C: Both finals in one read
    Note over C: HEAD ends at the blank line
    Note over C: GET ends after the trailer section
    S-->>P: 204 No Content
    P-->>C: 204 completes OPTIONS
```

[§9.2 of RFC 9112](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) assigns the response to the oldest outstanding request without a final response. [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) gives a HEAD response no content, regardless of the advertised length. The next status line belongs to GET. Consuming the 103 as a final would shift the method used to frame every later response.

## The same bytes change meaning

In the [single-request experiment](CLIENT-EOF.md#when-798-passing-tests-miss-one-byte), buffered bytes after the only final prevent reuse. Applying that rule in the middle of a batch loses valid responses. There is an additional input to the decision. **Has the client already sent another request?**

| After publishing one complete final | More outstanding | Already buffered | Action |
|---|---|---|---|
| Persistent | Yes | Either | Advance and parse with the next method |
| Closing | Yes | Either | Report a short batch and retire |
| Closing | No | Either | Report success and retire |
| Persistent | No | Yes | Report success and retire because the suffix has no owner |
| Persistent | No | No | Return the connection to idle |

The last row describes eligibility at the observed boundary. The client cannot know that the peer will remain open or that no more bytes will arrive later. The [controlled .NET test](../tests/library/csharp/PipelineChecks.cs) places one extra byte in the same read as the last final. All callbacks succeed, but a further send is disallowed.

## What should the application do after a short batch?

If the first final is a closing 204, the application receives that 204. The remaining methods have no answer. An incomplete second response leaves the same one-element prefix. A valid close-delimited second response completes at orderly EOF, so that prefix contains **two** replies. A callback failure can leave its own application effects.

[RFC 9112 §§9.3.1–9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.1) places constraints on retries. The [public libraries](../examples/client#pipeline-a-batch) keep recovery with the application and make no automatic retry. The [fixture retry experiment](../evidence/RETRY.md) explores a separate policy. Connection closure does not establish whether the server processed an unanswered request.

The library policy permits bounded batches of GET, HEAD and OPTIONS without bodies or protocol switches. It validates and serializes the whole batch before writing, with a default limit of 16 requests and a total head limit of 64 KiB. It buffers one final response for delivery at a time. C# awaits the callback and uses one exchange deadline. Blood checks one exchange deadline during I/O. Rattle uses the configured write timeout and shares a read deadline across finals. Application callbacks and custom transports must cooperate. Writing the complete batch before reading replies can stall against a peer that stops reading. Neither this design nor the model proves progress under arbitrary flow control.

### Did the server process the unanswered requests?

We connected each public client to each example server through a [test relay](../tests/library/pipelines.py). The relay waits for the three requests, forwards them and reads three complete 404 responses. The first is a HEAD reply with a declared length of nine and no content. The other two each carry `Not found`. Only after the origin completes all three does the relay select a prefix, add Connection close to the last forwarded response and send that prefix together.

| Origin finals received by relay | Finals delivered to client | Batch result | Reusable |
|---|---|---|---|
| 3 | 1 | Short | No |
| 3 | 2 | Short | No |
| 3 | 3 | Complete | No |

All nine pairs passed each row. In the first row two requests have no answer **at the client**, yet the relay observed both answers. This is a controlled loss of delivery on the downstream connection. The bounded TLC origin can itself stop early. These two histories explain why counting replies alone cannot reconstruct upstream execution. This experiment uses a local test relay, with no claim about deployed proxy behavior.

## What if the write stops at byte 32?

The first request occupies exactly 32 bytes. The second adds 31. Suppose the transport accepts the first 32 and the next write fails.

```text
HEAD /1 HTTP/1.1\r\nHost: test\r\n\r\n|GET /2 HTTP/1.1\r\nHost: test\r\n\r\n
          32 bytes accepted       |       31 bytes unsent
```

The origin might already have executed HEAD. It might never see the bytes. Both histories give the sender the same observations. [RFC 9112 §§9.3.1–9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.1) constrains retries. This library takes the conservative option of leaving retry decisions to its caller. [§9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) leaves timeout duration to the implementation.

The [portable observer](../conformance#stop-a-pipeline-write) puts two responses in a test transport before calling the client. That makes an unintended early read observable. At cut 32 the wire log must contain exactly the first request. The client must report failure, deliver no callbacks, fetch zero bytes and refuse a follow-up GET. This covers all 63 proper prefixes at two write widths, plus 63 successful widths. Controlled reads here reveal a client decision. They say nothing about when a real origin sent its responses.

### Can cancelling a write still start a flush?

```mermaid
sequenceDiagram
    participant A as Application
    participant C as Client
    participant T as Transport
    C->>T: Write batch
    A->>C: Cancel while write is pending
    T-->>C: Write completed successfully
    alt Check cancellation after the await
        C->>T: Dispose
    else Only pass the token to the next operation
        C->>T: Flush on a cancelled connection
    end
```

The .NET stream can finish successfully after cancellation. The [client](../src/csharp/ClientPipeline.cs) checks the token after both awaits. A token that was already cancelled during local preflight leaves the connection reusable. Once writing starts, cancellation retires it. If cancellation races the check itself, the next operation still receives the token. There is no promise to preempt an uncooperative stream.

| Implementation | Evidence | Remaining assumption |
|---|---|---|
| [.NET 11](../tests/library/csharp/PipelineWriteChecks.cs) | Hold a write or flush pending. Either let cancellation interrupt it or release it with success after cancellation. Check disposal and calls to subsequent operations. | The stream eventually completes the pending operation. Partial progress inside a failed Stream write is visible only to the test peer. |
| [Blood](../tests/library/blood/pipeline.blood) | Charge one virtual millisecond per accepted byte. Under a three millisecond exchange deadline a one-byte sender stops at three, before response reads. | The network effect reports true progress. The application closes the retired descriptor. |
| [Native Rattle](../src/rattle/src/connection.rs) | The previous per-call socket timeout allowed another full wait after each short write. One monotonic write budget now spans partial writes, interruptions and flush. The [probe](../src/rattle/checks/pipeline.rs) checks zero writes, late success, flush errors and timeout restoration. | A custom transport must honor the requested wait. The separate response budget starts after sending. |

[Lean](../lean/PipelineWrite.lean) proves that arbitrary accepted counts produce the exact prefix, and that replaying the batch after any positive valid prefix changes the byte sequence. That statement alone cannot tell us whether a retry changes an application's state. The time proof assumes the list of gaps includes the full phase. The [Rattle contract](../src/rattle/clock/src/lib.rt) checks the remaining-time subtraction given those inputs. Neither proof establishes how long a kernel call can block.

[The model](../tla#writing-a-batch) distinguishes starting a flush from starting a response read. A faulty client can do the first, then correctly refuse the second. Omitting the flush obligation lets this mutation pass the rest of the model. The [compiled-code check](../evidence/check-pipeline-write.py) inspects the instructions at each await completion and removes each check in a temporary build. This inspection assumes the .NET awaiter and token semantics. The shared reader now checks the token before fetching another buffer. [Removing the flush check alone](RETIREMENT.md#how-do-we-tell-whether-the-fix-works) still passes the transport test. Removing both checks exposes a read after cancellation.

### What was still in TCP?

We stalled a real socket until the client retired it. When the next connection delivered a fresh GET, the old peer could read one complete request. After draining, it had two. [Follow the queued bytes](DELAYED-DELIVERY.md) through the observation, two possible store values and a false conjecture about cancellation.

## Can we switch after a batch?

Consider just HEAD and GET. Both replies start with 103. The HEAD final advertises 900 bytes and ends at the blank line. The GET final contains a two-byte chunk and a trailer. Here are two views of the **same final trailer**. The vertical bar marks the end of the last transport read.

```text
X-End: yes\r\n\r\n|      two callbacks, batch complete, ready
X-End: yes\r\n\r\nH|     two callbacks, batch complete, retired
```

The extra `H` could begin a perfectly formed HTTP response. Which request could it answer? The method queue is empty. [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) forbids treating data received without an outstanding request as a valid response and recommends closing in this case. Our client retires the connection. Issuing CONNECT now cannot retroactively assign the byte to that request.

```mermaid
flowchart LR
    A[Last callback returns] --> B{Persistent and no surplus?}
    B -->|No| C[Retire without writing]
    B -->|Yes| D[Send CONNECT or Upgrade]
    D --> E{Complete accepted head?}
    E -->|Yes| F[Transfer buffered suffix to new owner]
    E -->|EOF| G[Retire without an owner]
```

Now suppose a valid CONNECT request **has** been sent. After a complete successful head, the byte following the blank line belongs to the tunnel, even if it arrived in the same read. Discarding it also fails the check. [The observer](../conformance#switch-after-a-pipeline) records the count of delivered responses, whether the batch succeeded, permission to send, the switch outcome, read position, opaque payload and every outbound byte.

| Per public client | Schedules | Expected behavior |
|---|---:|---|
| Last read ends exactly at batch boundary | 250 | Switch and preserve the opaque prefix |
| Surplus already buffered | 250 | Complete the batch, refuse to write |
| EOF within the two replies | 398 | Report the completed prefix, refuse to write |
| EOF within the switch response | 190 | Send the switch request, publish no owner |
| Short batch, explicit close or EOF-delimited last body | 6 | Retire, distinguishing batch success from reuse |

The scripted transport measures fetched bytes. Bytes queued in the operating system are invisible to this check. Separately, [loopback](../tests/library/handoff.py) exercised both operations after a batch across all nine public pairs. Each new owner echoed 262,171 bytes, including an HTTP-looking prefix.

## What did we verify?

| Evidence | Claim | Assumption or gap |
|---|---|---|
| [Outstanding](../lean/Outstanding.lean) and [ClientPipeline](../lean/ClientPipeline.lean) | For arbitrary queues and event lists, a hint preserves the queue. A closing final consumes exactly the oldest pending method and preserves the unanswered suffix. | A final event means the *whole* framed response was decoded. |
| [Three decision checks](../evidence/check-pipeline.py) | Lean compares all eight Boolean combinations against [Rattle postconditions](../src/rattle/outbound/src/lib.rt), the [Blood IR template](../verification/ir/pipeline_action.template) and the inspected .NET Release CIL. | The extractor and the small instruction translations are trusted. The calling loops and compiler back ends remain outside the proof. |
| [Caller arguments](../verification/pipeline_caller.py) | Lean relates `i + 1 < length` to the nonempty suffix and bounds the increment for any representable queue with a valid current index. Release CIL and the emitted Blood IR callers match the checked argument patterns. | Assumes the index, close flag, buffer and layouts are correct. No loop induction over emitted instructions. The native Rattle caller is exercised by the observer. |
| [Switch permission](../tla#switch-after-a-pipeline) | A model with two pending requests checks permission, completed acceptance and useful reuse. Removing `Permission` lets a write after surplus pass. | Outcome classes abstract over the actual decoder. |
| [Native Rattle](../evidence/check-native-grant.py) | Removing the advance clause admits dropping a buffered successor. Restoring it rejects this change. The contract also rejects treating a short batch as complete. | This checks the helper given its three arguments. |
| [Client, proxy and server model](../tla#client-pipeline) | The bounded run checks ownership, draining, short-batch reporting and idle eligibility. Four altered behaviors are linked to portable examples. | Ordered channels abstract away bytes, application failures and transport backpressure. |
| [Portable socket adapter](../conformance#pipeline-requests-on-one-connection) | The peer waits for all three requests. It checks the published prefix after every possible early EOF in the sample and tests a subsequent GET on reusable streams. | TCP can combine separate writes. The controlled .NET tests vary actual read widths. |

### A correct helper can receive the wrong question

The [changed build](../evidence/check-pipeline.py) passes `false` for “more outstanding” in [the .NET caller](../src/csharp/ClientPipeline.cs). The tool verifies that the compiled helper bytes stay identical. The observer then sends a closing 204 as the first of three responses.

| Build | First reply | Whole batch succeeded | Can send again |
|---|---|---|---|
| Original | 204 | No | No |
| Changed caller | 204 | **Yes** | No |

A test checking only the delivered status and socket closure would pass both builds. Adding a batch result makes the difference observable. The same gap appears when TLC omits the `Reported` property. This is why we keep the application result in the portable adapter.

The [caller check](../verification/pipeline_caller.py) now rejects the changed Release assembly before any TCP exchange. A separate in-memory mutation changes Blood's unsigned comparison from `<` to `≤`, inventing another request after the last one. The [IR pattern](../verification/ir/pipeline_caller.template) rejects that change. These are narrow regression checks tied to compiler output. A new instruction sequence requires review even when behavior is unchanged.

### What did 160 passing tests miss?

In a second temporary .NET build we kept the same decision function and changed only its last argument. The caller always reported an empty buffer. **All 160 ordinary pipeline schedules passed.** They tested input through the last final and waited for the next request before sending its reply. They never placed an extra byte in the last read.

The new observer delivered 199 bytes for the batch plus the first byte of the next head. The client should have stopped at 200 fetched bytes without writing anything else.

| .NET build | Bytes fetched by decision | Extra request written | Switch result |
|---|---:|---|---|
| Original, either operation | 200 | None | Blocked locally |
| Changed, CONNECT | 290 | CONNECT | Failed after sending |
| Changed, Upgrade | 358 | GET /chat | Failed after sending |

A test that checked only for the absence of a tunnel would have missed both writes. The regression checks capture the request bytes, so the failure remains visible even if both APIs report an error. The CIL argument check also rejected this build. The experiment uses a scripted peer and a deliberate change in a temporary directory.

## Reproduce

After [building the adapters](../tests/library#streaming-server-input), run the [three observers](../tests/library#client-pipelines). From the repository root run the following checks.

```sh
source env.sh
dotnet build verification/inspect -c Release
python -m tests.library.pipelines
python -m tests.library.handoff
python evidence/check-pipeline.py
python evidence/check-pipeline-write.py
python evidence/check-native-grant.py --clock
python evidence/check-native-grant.py --outbound
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
```
