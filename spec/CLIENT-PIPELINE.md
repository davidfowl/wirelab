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

## What did we verify?

| Evidence | Claim | Assumption or gap |
|---|---|---|
| [Outstanding](../lean/Outstanding.lean) and [ClientPipeline](../lean/ClientPipeline.lean) | For arbitrary queues and event lists, a hint preserves the queue. A closing final consumes exactly the oldest pending method and preserves the unanswered suffix. | A final event means the *whole* framed response was decoded. |
| [Three decision checks](../evidence/check-pipeline.py) | Lean compares all eight Boolean combinations against [Rattle postconditions](../src/rattle/outbound/src/lib.rt), the [Blood IR template](../verification/ir/pipeline_action.template) and the inspected .NET Release CIL. | The extractor and the small instruction translations are trusted. The calling loops and compiler back ends remain outside the proof. |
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

## Reproduce

After [building the adapters](../tests/library#streaming-server-input), run the [three observers](../tests/library#client-pipelines). From the repository root run the following checks.

```sh
source env.sh
dotnet build verification/inspect -c Release
python -m tests.library.pipelines
python evidence/check-pipeline.py
python evidence/check-native-grant.py --outbound
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
```
