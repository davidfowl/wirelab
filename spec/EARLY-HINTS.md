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

The [Blood API](../src/blood/README.md#sending-early-hints) puts the continuation on the application’s Handler implementation. It supplies a fresh response and the one-based index of the hint proposal. On HTTP/1.1 each admitted proposal must flush before the callback runs. A grant of 100 Continue affects the remaining allowance only. This distinction matters when the first hint selects the next resource by its index.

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

The [loopback observer](../tests/library/early_hints.py) withholds each next step until it has received a complete head. It checks HEAD, GET and a POST that waits for 100 Continue. The [controlled transport](../tests/library/csharp/EarlyHintsChecks.cs) also counts callbacks, flushes and outcomes, including a failed write after eight bytes. The C# test passes a [manual clock](../tests/library/csharp/ManualClock.cs) through ServerOptions and advances time during the final body writer while timers are held. Both HTTP/1.1 and HTTP/1.0 accept a write one tick early and refuse equality and one tick late. [Two altered builds](../evidence/check-early-hints.py) restart the deadline for the final response or bypass the limit on suppressed hints. The first fails at equality and the second invokes an extra callback.

## What did the Blood checks add?

The [native Blood host](../tests/server/hints/blood/main.blood) uses the same observer for GET, HEAD and POST. It also counts completed flushes before entering each continuation. On TCP the peer can see a write before the host flush reports failure. The handler must still stop. The [21 exchanges](../tests/server/hints/run.py) include 100 and 101 fields, lines of 8,192 and 8,193 bytes and sections of 65,536 and 65,537 bytes. A field that exceeds a limit invalidates the whole section before transmission.

The [virtual transport](../tests/server/hints/clock.py) charges a millisecond per accepted byte and one per continuation. Two hints and a successful final response take 184 bytes and two callbacks. The client has every byte at 186 ms. With a budget of exactly 186 ms, the server refuses the last flush and never serves the queued request. At 187 ms it can do both. Giving the final response a new budget incorrectly allows reuse at equality.

The first version of the test never asked for hints on a successor. A server that forgot to reset the counter could have passed. The new case uses both slots, then asks for another hint on the second request. A separate control lets the last continuation decline and checks the closing 500 against the original deadline. The failed callback already counts as an application failure. The expired flush cannot count it twice.

### What if the client cannot receive a 103?

[RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2) forbids sending any 1xx to an HTTP/1.0 client. In the example above, the final five bytes come from the second continuation. Returning early would lose the page. Blood instead counts proposals separately from writes.

| Same GET handler, two proposals | Callbacks | Status codes on the wire | Flushes |
|---|---|---|---|
| HTTP/1.1, two slots | 1, 2 | 103, 103, 200 | 3 |
| HTTP/1.0, two slots | 1, 2 | 200 | 1 |
| HTTP/1.0, one slot | 1 | 500 | 1 |

Suppressing a hint skips its encoding, write and flush. The continuation limit, shared deadline and closing 500 on exhaustion are local policy. One slot spent on an unsent proposal bounds application work even though the peer receives no hint. [GET, HEAD and POST tests](../tests/server/hints/run.py) also check that a legacy connection closes without serving a queued request.

The pinned [nginx filter](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L632-L650) skips hints before sizing the fields. Its [proxy test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/proxy_early_hints.t#L92-L94) checks forwarding and suppression with an [HTTP/1.1 request](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/proxy_early_hints.t#L131-L139). We read that test. The HTTP/1.0 cases above run against Blood.

[Lean](../lean/BloodEarlyHints.lean) relates the HTTP/1.1 decision to the history of grants and hints. For HTTP/1.0, any finite sequence of proposals produces zero hint writes and one callback per proposal up to the allowance in the model. This assumes timely successful callbacks. The [extractor](../tests/server/hints/ir.py) checks the admission branch in the host's pre-optimization Blood IR. It follows the legacy path to the counter increment and the ordinary path to refusal or transmission. Reversing the version test, the limit check or the encoder result fails the specification.

The proof assumes the caller decoded the version, deducted any 100 and passed the right inputs. It assumes accurate counter updates and a correct encoder. It does not verify transport, optimized code or scheduling. The [clock test](../tests/server/hints/clock.py) changes the caller's version argument independently of the checked branch and looks for both forbidden hints.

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

The [Rattle test host](../src/rattle/checks/hints.rs) takes the same modes as the Blood host. [One observer](../tests/library/early_hints.py) now runs against all three libraries. It checks the gated GET, HEAD and POST exchange with the same expected bytes for each. The [fault cases](../tests/server/hints/run.py) run against Blood and Rattle over a socket. They differ in one place. Blood writes `HTTP/1.1 500 ` with no reason phrase and Rattle writes `500 Internal Server Error`, as each does for every other refusal. Rattle adds four cases: a `Connection` field in a hint, trailers on a hint, a second request that uses its own full allowance, and a final body that arrives after the shared write budget has run out. C# checks the first two without a socket.

### What does an HTTP/1.0 client get from Rattle?

The same as from [C# and Blood](#what-if-the-client-cannot-receive-a-103). Rattle skips the check and the write of each hint, runs every step, and sends the final response alone with `Connection: close`. A dropped hint still spends one slot of `max_interim`, so one hint too many gets the closing 500. The steps and the final response share one write budget. The [observer](../tests/library/early_hints.py) sends `GET /hints HTTP/1.0` to all three and requires the same bytes apart from the date. The [GET, HEAD and POST cases](../tests/server/hints/run.py) with two slots and with one slot run against Blood and Rattle.

The first version of this check ran before Blood had that rule and showed Blood sending both 103s to HTTP/1.0. [#110](https://github.com/davidfowl/wirelab/issues/110) recorded it and Blood was fixed while this work was open.

### Which altered Rattle builds does the test catch?

[check-rattle-hints.py](../evidence/check-rattle-hints.py) builds the library and host with rustc, runs the test, then changes one rule at a time. The test caught all six changes: sending hints to HTTP/1.0, not counting a hint dropped for HTTP/1.0, writing a Link value without checking it, accepting any field name, removing the count limit, and giving the final response a new write budget. These builds have no native verdict. The native build passes the same test unaltered.

The [Rattle loop model](../tests/server/hints/rattle_model/) proves that counting remaining slots gives the same decisions as counting spent slots for any finite list of hints. For validated limits from 1 through 16, the preceding 100 and callbacks together fit the limit.

An admitted upload with a body and `Expect: 100-continue` can resume on a different worker. The first worker sends the 100. Each later worker skips that write. The worker that reaches the hint loop still counts the grant. At a limit of one, a single 103 offer must be refused even after a resume. [Lean checks this accounting](../tests/server/hints/rattle_model/#does-a-paused-upload-spend-a-second-slot) for any finite number of resumes, assuming one initial visit, the same parsed head and a successful grant when required.

Both modes of `verify.sh` check six decisions in the loop, the earlier grant guard and three limit and constructor fragments. This is a textual link to the model. The proof does not establish that the scheduler preserves the head or that the native compiler and transport implement those decisions.

Rattle still lacks a virtual clock for this test. The budget case uses real waits of 400 ms against a 600 ms budget. A partial hint write is not injected. Only a failed flush is.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
(cd tests/server/hints/blood && blood build -o hints)
dotnet build tests/library/csharp -c Release
python -m tests.library.early_hints csharp blood rattle
python evidence/check-rattle-hints.py
python -m tests.server.hints.rattle_model.run
```
