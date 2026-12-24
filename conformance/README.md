# Bring your own HTTP/1.1 server or client

Take one rule from the specification, make it observable at the application boundary, and run it against your own implementation. The [wire cases](cases.json) need Python 3.10+ and a loopback TCP adapter. The [Lean contracts](../lean/StreamLength.lean) and [TLA+ model](../tla/Reuse.tla) run separately. None of these steps imports the project's server or client code.

This is a starter suite. It checks sixteen behaviors across six profiles. It does not certify general HTTP conformance or establish production readiness.

## 1. Choose a profile

From the root of the repository or extracted kit, replace the executable after `--` with your own program and any fixed arguments. Run the observer controls first.

```sh
python conformance/test_runner.py
python conformance/run.py server -- ./my-echo-server
python conformance/run.py storage -- ./my-echo-server
python conformance/run.py stream -- ./my-streaming-server
python conformance/run.py admission -- ./my-buffered-server
python conformance/run.py client -- ./my-client
python conformance/run.py --port 0 client-api -- ./my-client '{port}'
```

The runner appends arguments, launches the adapter directly without a shell and confines the test traffic to IPv4 loopback. Only run adapters you trust. Output is one JSON object per case. A failed observation reports the case ID and exits nonzero. Capture stderr separately for adapter diagnostics. To isolate a failure, run

```sh
python conformance/run.py --case server.chunk-trailer-reuse server -- ./my-echo-server
```

### Server adapter

Start listening on `127.0.0.1` at the decimal port appended to your command. The runner reserves an ephemeral port, releases it for startup and makes a readiness connection that closes without a request. It stops the process after the last case. Each schedule gets a new connection. Implement the application behavior in a test handler. The library under test must own HTTP parsing, framing and persistence.

| Method and target | Application behavior |
| --- | --- |
| GET / | Return 200 and the twelve ASCII bytes `Hello World!` |
| HEAD / | Return the metadata of that GET, including its length, without content |
| POST /echo | Return 200 with the decoded bytes and exact length. Add `X-Observed-Note: yes` if a separate X-Note trailer has value `end` |
| Incomplete POST | For this buffered adapter return 400, zero length and close |

The server profile sends an echo and a successor at every body split. Then it half-closes the input at every incomplete prefix. The client still reads the server's answer. These are **60 schedules**. The exact choice of 400, HEAD length and trailer marker are adapter requirements. RFC 9112 §8 requires treating an incomplete message as incomplete. TCP can combine writes. A separate deterministic segmented reader is needed to force individual read boundaries.

### Storage and reuse

Use the same echo server with a request limit of at least 524,307 bytes. The storage profile sends sizes just below, at and above 8 KiB and 128 KiB, followed by a 524,307-byte body. Each size runs fixed and chunked, once complete and once cut short by a single content byte. That makes **28 schedules**. Successful echoes must preserve a following GET. An incomplete upload must yield 400 and close.

The expected octet at zero-based offset `i` is `(127*i + floor(i/8192)) mod 256`. A repeating 256-byte pattern alone can hide a duplicated block. Here adjacent 8 KiB blocks differ. The first chunk has `floor(size/3) + 1` bytes. Adjust the `sizes` in [cases.json](cases.json) to include your allocation boundaries.

For your implementation, record which blocks are full, the number of valid bytes in the final block and when ownership passes to the application. A wire test cannot tell whether a later request overwrote memory retained by a handler. Keep the first body across a second request and check it after the connection closes. Count outstanding rentals before and after cancellation. See the [C# tests](https://github.com/davidfowl/http11/blob/main/tests/library/csharp/BodyLifetime.cs) for the lifetime check.

### Streaming server adapter

Use the same process convention and implement these test routes. The stream profile checks exact chunk boundaries as a local policy so coalescing a pair of writes into one legal HTTP chunk would fail this particular profile.

| GET target | Producer behavior |
| --- | --- |
| /stream/fixed | Declare length 3. Write `a`, await completion, then write CR LF |
| /stream | Same writes without a known length. Emit a chunk per write |
| /stream/fail | Fail after committing the first chunk. Close without the zero chunk or a second status |
| /ok | Return 200 and zero length |

The runner queues /ok behind each first request. Success must preserve that request. Failure must prevent a response to it. A correct byte sequence cannot establish that the producer really suspended. In your own transport tests, stall a write, force cancellation, and check that memory stays valid and the next request cannot run until the lease ends.

### Buffered admission adapter

Use the same port convention. Give the listener at least three available connections, a **three-byte** decoded request limit and a **four-byte** shared budget. GET and POST to `/ok` return 200, exact Content-Length and a copy of the decoded body. Configure the library to make the admission decision. A handler that makes it after reading the body is too late.

For this optional policy, reserve the declared length for fixed uploads and three bytes for chunked uploads. Refuse individual oversize declarations with 413. If the charge would exceed the shared budget, send 503 immediately, even without Expect. Both refusals require zero length and connection close. A grant with Expect sends 100 before reading the body. Keep the reservation through response completion or abort. Return 400 and close on incomplete input or decoding failure.

Each step in [cases.json](cases.json) sends bytes to a named peer. The first occurrence opens a socket. `endInput` half-closes its sending side. A 100 keeps the socket open for a later step. A final reply must be followed by EOF. All observations happen before the next step, so no sleeps determine who obtained capacity. The first schedule has 16 steps and the second has 10. A server can implement RFC 9110 with another overload policy. Report that choice separately.

### Client adapter

The runner starts a local origin on port 18093 by default. Use `--port 0` before the profile to allocate a free port. The runner replaces a standalone `{port}` argument with its number. A new adapter process gets `HTTP11_PORT` and arguments such as `exchange HEAD GET GET`. Send requests sequentially on one connection to /1, /2, /3 with Host equal to `127.0.0.1:PORT`. Publish each complete final response to stdout as ASCII `STATUS SPACE BYTE_COUNT LF` immediately followed by exactly that many raw content bytes. Skip interim responses. Do not add a newline after the body.

Exit 0 on success. For either incomplete case exit 1, publish nothing, and do not issue another request. This is the buffered completion contract. A streaming consumer may already have observed a prefix and must report failure separately. The runner sends each reply whole and bytewise for **ten schedules**. This includes a binary reply terminated by EOF and an empty chunked 205 followed by a 204. Read the entire zero chunk and trailer terminator before sending the next request.

### Client library adapter

Run `client-api` against the same executable for **six additional schedules**. Drive one public connection object. Let the library serialize, parse and decide whether another send is allowed. The adapter must attempt every method listed until a send fails. Do not reconnect or implement a second HTTP parser in the adapter. See the [three adapter implementations](https://github.com/davidfowl/http11/tree/main/examples/client).

| Arguments | Observation |
| --- | --- |
| `sections POST` | Send the five octets `61 00 ff 0d 0a` and two X-Test fields in order, one then two. The runner checks the method, target, Host, Content-Length, absence of Transfer-Encoding and the exact bytes against `request`. |
| `exchange GET GET` with a closing 200 | Publish the first result, refuse the second send and exit 1. The origin holds its side open (`holdOpen`) until the client closes. Waiting for EOF cannot pass. |
| `exchange GET GET` with content on 205 | Exit 1 with empty stdout and no successor. This profile rejects content instead of exposing it to the application. |

In `sections` mode, precede the normal stdout record with the final header section, then the trailer section. For each, write every field in order as lowercase name, colon, value stripped of leading and trailing SP and HTAB, then CR LF. Finish **each** section with an empty CR LF line. Keep repeated names separate. The 103 field must disappear, both final X-Note fields must survive and the trailing X-Note must stay in the second section. [cases.json](cases.json) gives the complete octet strings.

## 2. Connect each rule to evidence

| Case | Source and observable invariant | Reusable evidence and its boundary |
| --- | --- | --- |
| server.chunk-trailer-reuse, client.short-trailer | [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires a complete trailer section. The suffix belongs to the next message. | [TrailerBody.complete](../lean/TrailerBody.lean) and [InterruptedTrailers.everyCut](../lean/InterruptedTrailers.lean) cover the modeled encoding. [Reuse](../tla/Reuse.tla) distinguishes the zero chunk from the final blank line. |
| storage.echo-boundary | [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) and [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) require the full content. Staging and allocation are local decisions. | [BodyStorage.exact and segmented](../lean/BodyStorage.lean) prove copy order and independence from unused bytes under the full-block assumption. The same file gives an optional growth policy. |
| server.fixed-binary-reuse, client.short-fixed, stream.fixed | [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) and [§8](https://www.rfc-editor.org/rfc/rfc9112#section-8) require the exact declared size. | [StreamLength.exact](../lean/StreamLength.lean) applies to completed fixed-length writes. The receive side needs its own evidence. |
| stream.chunked, stream.abort | [§7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) gives zero a special role. An aborted producer cannot signal success. | [Writes.streamRoundTrip and interruption](../lean/Writes.lean) model segmented output. TCP completion and application cancellation are assumptions. |
| client.hints-head-chunks | [§9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) associates responses with requests. A 103 leaves HEAD outstanding. | [Outstanding.ordered](../lean/Outstanding.lean) assumes the caller classifies events correctly. |
| client.reset-reuse, client-api.nonempty-reset | [RFC 9110 §15.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-15.3.6) prohibits content on 205. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) still determines the end of the response. | These cases distinguish empty framing from forbidden content. The event model assumes this classification. |
| client-api.sections | [RFC 9110 §§5.3 and 6.5.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.5.1) govern field order and trailer handling. | Separate sections are a local API choice. The observer checks the recorded order, including duplicates. |
| client.close-delimited, client-api.close | [RFC 9112 §§9.3 and 9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) govern persistence and closure. A delivered reply can still end the connection. | [ClientReuse.exactly](../lean/ClientReuse.lean) characterizes reuse after one outstanding request. |
| admission.overlap, admission.release | [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) permits an immediate final response. [§15.6.4](https://www.rfc-editor.org/rfc/rfc9110#section-15.6.4) describes temporary overload. Exact charging is local policy. | [BodyBudget.fits](../lean/BodyBudget.lean) assumes atomic debits and one release per live charge. [Admission](../tla/Admission.tla) tests what happens if a caller breaks those assumptions. |

## 3. Connect an implementation to a proof

```sh
python conformance/check.py --lean
python conformance/check.py --adapter conformance/Adapter.lean
python conformance/check.py --client-adapter conformance/ClientAdapter.lean
python conformance/check.py --tlc /path/to/tla2tools.jar
```

Lean 4.19.0 with Std suffices. The [sample adapter](Adapter.lean) defines a candidate debit operation. Replace it with a model justified by your implementation. Prove `Candidate.refines` for every remaining count and segment size. The checker specializes the shared exact-length and segmentation theorems to that candidate and reports axioms. It allows only propext, Classical.choice and Quot.sound in these conclusions. The same arithmetic also applies to admission. `candidateFits` shows that the debit succeeds exactly when all current charges plus the new charge fit. For a concurrent server, identify the atomic step that commits a charge. Relate every outstanding request to one charge and show how each completion or failure removes it. Review the adapter and extraction independently. A restatement of the specification can trivially pass.

As a negative control, replace `left < n` with `left ≤ n` in a copy. The proof must reject it because the last write can fit exactly. As a specification control, drop the final equality and try two one-byte writes against length three. Every debit succeeds, yet a receiver is still waiting. See [the .NET artifact check](https://github.com/davidfowl/http11/blob/main/evidence/check-stream-length.py) for a compiled example.

For a client, replace the state, initial state, transition and reuse query in [ClientAdapter.lean](ClientAdapter.lean). Prove `refines` against [Allowed](../lean/ClientReuse.lean) for all lists of events. The checker derives agreement with the independent outstanding-request queue and proves that appending another event before sending a new request rules out reuse. The `--lean` command also changes the bundled example to accept `.peerClose` as reusable. It requires Lean to refute the one-event example. An empty outstanding queue alone accepts that mistake.

Start each trace after taking one request. Classify a permitted informational reply as `info`, a complete persistent response as `final`, a complete closing one as `peerClose`, and failure including an exceeded interim limit as `fault`. A buffered unsolicited suffix is another event. A switch is outside this profile. Prove or test that the parser emits these events at the right boundaries and that the send path obeys the result. A successful model check alone says nothing about bytes still in a socket or a race with a second caller.

The TLC command needs Java and the jar pinned by SHA-256 in [check.py](check.py). The [configuration](../tla/Reuse.cfg) covers a producer, forwarder and consumer with zero through four abstract input events. Weak fairness applies to work as a whole. The normal model must finish with no deadlock or invariant failure. Three altered models finish early, reuse after one data event or ignore close. The checker requires the corresponding invariant failures. No network timing or unbounded queue behavior follows.

[Admission.cfg](../tla/Admission.cfg) checks three peers with charges 2, 3 and 2 against capacity 4. Weak fairness applies to the finite set of work as a whole, including completion or failure. The normal model visits 469 states. The controls use an old balance, free capacity before output completes or leak it on abort. Drop the accounting invariant and the leaking model passes in 712 states. An upper bound alone permits a server to exhaust its own capacity. Neither model proves the synchronization or cleanup of a compiled implementation.

## 4. Add a rule without changing the candidate

1. Write a stable case ID, RFC references, the observable obligation and any stricter local policy in a copy of [cases.json](cases.json). Use `--vectors path/to/cases.json` before the profile to run it. Each JSON character U+0000 through U+00FF represents exactly one octet. Use escapes for binary data. Each server `data` is the literal wire body, including chunk framing. The client `stdout` is the decoded application record.
2. Include a successful exchange, a boundary case and a failure. Check the exact successor or EOF. Keep expected bytes independent of the candidate's encoder. Add a test in [test_runner.py](test_runner.py) showing that the observer rejects incorrect output.
3. State the invariant over inputs beyond those examples. Write down what is assumed about the caller, transport, time, intermediaries and ownership. Weaken one requirement, then break one implementation decision separately. Record what escapes each check.
4. Save the revision, artifact hashes, profile, command, JSON results, proof assumptions and uncovered paths. A skipped profile is an open obligation. Repeat the same observations against a second independent implementation.

Use `python conformance/check.py --export kit.zip` to create a deterministic source archive including the runner, vectors, observer controls, Lean sources and TLA+ models. It excludes compilers, the TLC jar and server binaries.
