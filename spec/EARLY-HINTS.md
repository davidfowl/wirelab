# Who owns a response after two hints?

A client sends `HEAD /hints` and immediately queues `GET /next`. The server has a stylesheet URL now, learns about a script a little later and needs more time to prepare the page. It can send each URL in a 103 while the page is still being prepared.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as HTTP/1.1 server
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

The [Blood API](../src/blood/README.md#sending-early-hints) puts the continuation on the application’s Handler implementation. It supplies a fresh response and the number of 103s already flushed for this request. A grant of 100 Continue affects the remaining allowance only. This distinction matters when the first hint selects the next resource by its index.

The [pinned Go writer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1306-L1320) flushes informational heads before returning to the handler. Its [Early Hints test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L7251-L7269) keeps a shared header map. We adopted the flush boundary. Our API gives each response its own fields, so the application repeats any desired Link explicitly. This comparison is from source review. We did not run the Go test.

| Situation | Local behavior |
|---|---|
| Valid hint | Emit only ordered Link fields, then flush and call the continuation. An ordinary 103 cannot serve as a final response. |
| 100 Continue already sent | Charge one slot against `ServerOptions.MaxInterim` in C# or `ServerOptions.max_interim` in Blood and Rattle. The default and ceiling are 16. |
| Bad metadata, too many hints or a failing callback | At a complete boundary with time left, send one closing 500. |
| Failed hint write or flush | Stop. Never start a callback, final response or queued request after an uncertain write. |
| Expired write budget | Stop. Hints, callbacks, final content and trailers share one clock. |
| Unfinished callback at cancellation | Keep any buffered request reservation until the callback completes. A late result cannot restart output. |

The API deliberately excludes CONNECT and following a hint with a protocol switch. Upload reads must finish inside the original handler. A continuation cannot borrow a retired request reader. The server can only interrupt cooperative code.

## How would we catch a missing hint?

Checking just the queue after the final response lets a server silently skip every hint. The [Lean counterexample](../lean/EarlyHints.lean) shows that the same queue and stop result can accompany different output. The `pipeline` theorem instead compares every emitted section, its fields and its owner over arbitrary finite exchanges. The other theorems check the interim allowance, exhaustion and terminal failure after a partial write. They assume valid section events. A full mapping from either implementation and its transport completions to these events is still unproved.

The [loopback observer](../tests/library/early_hints.py) withholds each next step until it has received a complete head. It checks HEAD, GET and a POST that waits for 100 Continue. The [controlled transport](../tests/library/csharp/EarlyHintsChecks.cs) also counts callbacks, flushes and outcomes, including a failed write after eight bytes. A [temporary clock build](../evidence/check-early-hints.py) advances time during the final body writer. It accepts a write one tick early and refuses equality and one tick late. Restarting the timer for the final response fails at equality.

## What did the Blood checks add?

The [native Blood host](../tests/server/hints/blood/main.blood) uses the same observer for GET, HEAD and POST. It also counts completed flushes before entering each continuation. On TCP the peer can see a write before the host flush reports failure. The handler must still stop. The [17 exchanges](../tests/server/hints/run.py) include 100 and 101 fields, lines of 8,192 and 8,193 bytes and sections of 65,536 and 65,537 bytes. A field that exceeds a limit invalidates the whole section before transmission.

The [virtual transport](../tests/server/hints/clock.py) charges a millisecond per accepted byte and one per continuation. Two hints and a successful final response take 184 bytes and two callbacks. The client has every byte at 186 ms. With a budget of exactly 186 ms, the server refuses the last flush and never serves the queued request. At 187 ms it can do both. Giving the final response a new budget incorrectly allows reuse at equality.

The first version of the test never asked for hints on a successor. A server that forgot to reset the counter could have passed. The new case uses both slots, then asks for another hint on the second request. A separate control lets the last continuation decline and checks the closing 500 against the original deadline. The failed callback already counts as an application failure. The expired flush cannot count it twice.

[Lean](../lean/BloodEarlyHints.lean) compares the next admission decision against the entire sequence of grants and hints. The [extractor](../tests/server/hints/ir.py) matches the test host’s pre-optimization Blood IR from the comparison of the two counters to refusal or the call to transmit. Reversing either the equality comparison or the interpretation of encoder success fails the theorem. This assumes the counter equals the number of flushed hints, the caller deducted any 100 and the encoder’s answer is correct. It leaves the initialization and updates, transport, optimized executable and scheduler outside the proof.

### Run the Blood checks

```sh
source env.sh
(cd tests/server/hints/blood && blood check && blood lint && blood build -o hints)
python -m tests.server.hints.run tests/server/hints/blood/hints
python tests/server/hints/clock.py
python -m tests.server.hints.ir
```

[Run the C# checks](../tests/library/README.md#server-early-hints). A successful transport flush alone cannot guarantee that a proxy will forward the hint.

## What did the Rattle checks add?

The [Rattle API](../src/rattle/README.md#sending-early-hints) is `Response::early_hints(link, next)`. It has the C# shape. The step `next` is a closure that returns another hint or the final response. The server follows the rules in the table above. It sends only Link fields, counts a 100 Continue against `ServerOptions.max_interim` (1 to 16, default 16), answers a bad hint with one closing 500 and stops after a failed write or flush. One `write_timeout` covers the first hint through the final flush.

The [Rattle test host](../src/rattle/checks/hints.rs) takes the same modes as the Blood host. [One observer](../tests/library/early_hints.py) now runs against all three libraries. It checks the gated GET, HEAD and POST exchange with the same expected bytes for each. The [fault cases](../tests/server/hints/run.py) run against Blood and Rattle over a socket. They differ in one place. Blood writes `HTTP/1.1 500 ` with no reason phrase and Rattle writes `500 Internal Server Error`, as each does for every other refusal. Rattle adds four cases: a `Connection` field in a hint, trailers on a hint, a second request that uses its own full allowance, and a final body that arrives after the shared write budget has run out. C# checks the first two without a socket. An HTTP/1.0 request runs against all three.

### What does an HTTP/1.0 client get?

[RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2) says a server must not send a 1xx response to an HTTP/1.0 client. [nginx skips the 103](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L646-L648) below HTTP/1.1. The [Go writer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1306-L1320) has no such check in the lines we read. We read both and ran neither.

| Library | Reply to `GET /hints HTTP/1.0` |
|---|---|
| C# | The final 200 alone, then close. The hint steps still run. |
| Rattle | The same. |
| Blood | Two 103s, then the 200. This breaks the rule. [#110](https://github.com/davidfowl/http11/issues/110) tracks the fix. |

The test records the Blood reply as an expected difference. It fails when Blood stops sending the 103, so the entry cannot go stale.

C# and Rattle do not check or count a hint that they drop for HTTP/1.0. A bad hint or a seventeenth hint therefore gets the final response there, where an HTTP/1.1 client gets a 500. We read this in both sources. No test sends a bad hint to HTTP/1.0.

### Which altered Rattle builds does the test catch?

[check-rattle-hints.py](../evidence/check-rattle-hints.py) builds the library and host with rustc, runs the test, then changes one rule at a time. The test caught all five changes: sending hints to HTTP/1.0, writing a Link value without checking it, accepting any field name, removing the count limit, and giving the final response a new write budget. These builds have no native verdict. The native build passes the same test unaltered.

Not covered for Rattle: there is no Lean model of the Rattle hint loop and no virtual clock. The budget case uses real waits of 400 ms against a 600 ms budget. A partial hint write is not injected. Only a failed flush is.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
(cd tests/server/hints/blood && blood build -o hints)
dotnet build tests/library/csharp -c Release
python -m tests.library.early_hints csharp blood rattle
python evidence/check-rattle-hints.py
```
