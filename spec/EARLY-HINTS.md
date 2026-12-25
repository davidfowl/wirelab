# Who owns a response after two hints?

A client sends `HEAD /hints` and immediately queues `GET /next`. The server has a stylesheet URL now, learns about a script a little later and needs more time to prepare the page. It can send each URL in a 103 while the page is still being prepared.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as C# server
    participant A as Application
    C->>S: HEAD /hints followed by GET /next
    S->>A: Handle HEAD
    A->>S: Hint about style.css
    S->>C: 103 with Link for style.css
    S->>A: Start first continuation after flush
    A->>S: Hint about app.js
    S->>C: 103 with Link for app.js
    S->>A: Start second continuation after flush
    A->>S: Final representation, five bytes
    S->>C: 200 with Content-Length 5, no body for HEAD
    S->>A: Handle GET
    S->>C: 204 and close
```

The first three statuses all belong to HEAD. A client that retires HEAD on the first 103 can misinterpret the five-byte length as a promise of content for GET. It could then consume the first five bytes of the next status line, `HTTP/`, as content.

## Which rules come from the protocol?

* [RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2) and [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) end each informational response at the empty line. It has no content or trailers. A 101 transfers protocol ownership through a different API.
* [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) associates responses with the earliest outstanding request. A 103 leaves that request outstanding. [RFC 9110 §9.3.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.2) keeps the final HEAD response bodyless.
* [RFC 8297 §2](https://www.rfc-editor.org/rfc/rfc8297#section-2) permits multiple 103s. A resource hint is provisional. The final response can have different fields. [Section 3](https://www.rfc-editor.org/rfc/rfc8297#section-3) discusses clients that mistake a hint for a final response. Enable this feature only where the client and intermediaries support informational responses.

## What did we choose?

The [public .NET 11 API](../src/csharp/Http11/README.md#sending-early-hints) takes a Link value and a callback. Each callback can return another hint or a final response. The [writer](../src/csharp/Application.cs) validates a whole head before sending it. It checks field syntax and size. The application is responsible for the Link target and its semantics.

The [pinned Go writer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1306-L1320) flushes informational heads before returning to the handler. Its [Early Hints test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L7251-L7269) keeps a shared header map. We adopted the flush boundary. Our API gives each response its own fields, so the application repeats any desired Link explicitly. This comparison is from source review. We did not run the Go test.

| Situation | Local behavior |
|---|---|
| Valid hint | Emit only ordered Link fields, then flush and call the continuation. An ordinary 103 cannot serve as a final response. |
| 100 Continue already sent | Charge one slot against `ServerOptions.MaxInterim`. The default and ceiling are 16. |
| Bad metadata, too many hints or a failing callback | At a complete boundary with time left, send one closing 500. |
| Failed hint write or flush | Stop. Never start a callback, final response or queued request after an uncertain write. |
| Expired write budget | Stop. Hints, callbacks, final content and trailers share one clock. |
| Unfinished callback at cancellation | Keep any buffered request reservation until the callback completes. A late result cannot restart output. |

The API deliberately excludes CONNECT and following a hint with a protocol switch. Upload reads must finish inside the original handler. A continuation cannot borrow a retired request reader. The server can only interrupt cooperative code.

## How would we catch a missing hint?

Checking just the queue after the final response lets a server silently skip every hint. The [Lean counterexample](../lean/EarlyHints.lean) shows that the same queue and stop result can accompany different output. The `pipeline` theorem instead compares every emitted section, its fields and its owner over arbitrary finite exchanges. The other theorems check the interim allowance, exhaustion and terminal failure after a partial write. They assume valid section events. The mapping from C# instructions and transport completions to these events is still unproved.

The [loopback observer](../tests/library/early_hints.py) withholds each next step until it has received a complete head. It checks HEAD, GET and a POST that waits for 100 Continue. The [controlled transport](../tests/library/csharp/EarlyHintsChecks.cs) also counts callbacks, flushes and outcomes, including a failed write after eight bytes. A [temporary clock build](../evidence/check-early-hints.py) advances time during the final body writer. It accepts a write one tick early and refuses equality and one tick late. Restarting the timer for the final response fails at equality.

These checks cover the public C# origin. The Blood and native Rattle servers still need equivalent sender support. A successful transport flush alone cannot guarantee that a proxy will forward the hint.

[Build and run the checks](../tests/library/README.md#server-early-hints)
