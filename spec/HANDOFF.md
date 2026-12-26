# Crossing the HTTP/1.1 boundary

The [public clients](../examples/client) can give the application a stream after CONNECT or a successful single-layer Upgrade. The [status 299 experiment](#what-did-841-handoff-tests-miss) shows how to test that decision in a new implementation. All three [public servers](#when-may-a-server-publish-the-channel) expose scoped callbacks. The [portable checks](../conformance#transfer-a-server-connection) let another server test the same boundary.

A switch can follow an ordinary [client pipeline](CLIENT-PIPELINE.md#can-we-switch-after-a-batch). One byte of surplus after the final reply rules out reuse. One byte after the accepted switch head must reach the new owner.

The direct client and server support a local echo protocol named
`fixture/1` and a CONNECT endpoint that terminates at the listener itself.
The allowed CONNECT authority is exactly localhost with the port of the
current listener. No request can choose an outbound destination. This
tests the protocol transition without providing a general-purpose proxy.

## Two different transitions

| Case | Rule | Local behavior |
|---|---|---|
| CONNECT | [RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) and [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) transfer ownership immediately after the head for a successful 2xx response. | The listener requires the allowlisted target and matching Host. Its success reply omits Content-Length and Transfer-Encoding. The receiving client ignores both on success, including when present together. A non-2xx reply does not create a tunnel. |
| Upgrade | [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) requires the Upgrade connection option and a protocol the client offered. | GET /handoff offers fixture/1. The listener permits other offered protocols but selects only this one. The client requires 101 with exactly this selection and a Connection option naming Upgrade. It refuses duplicate selections. |
| Other 1xx | [RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2) leaves a final reply pending. | The ordinary client never grants an unexpected switch. The handoff client skips up to 16 valid informational responses before the decision. |

The fixture declines switching when the request includes a positive
length, chunked coding, a close option or Expect. It also declines on the
last admission of the connection. These are local choices. In particular
an origin accepting both Upgrade and Expect 100-continue would have to send
100 before 101. This endpoint declines that combination before commitment.
The new protocol on /handoff fulfills a request for an echo stream.
It does not implement WebSocket or any second HTTP version.

## Ownership

[What if the last read fails or completes too late?](SWITCH-FAILURE.md) A reset after `HTTP` tells us nothing about whether the peer would have granted the switch.

[The cancellation race](RETIREMENT.md#when-does-the-switch-take-effect) starts with a valid switching response. A transport can return that response after the caller has cancelled. The C# client checks cancellation again before attempting to transfer ownership.

1. A bounded HTTP reader may receive bytes beyond the header terminator.
2. Validate the transition and finish writing the switching head before
   starting the new protocol. A failed write cannot authorize another HTTP
   response. A rejected client handshake emits no opaque data.
3. Give the new owner the suffix already buffered, then subsequent reads
   in order. The HTTP loop must never be entered again on that connection.
4. A local client pumps stdin and stdout concurrently, half-closing its
   write side on local EOF. The listener echoes until EOF or timeout.
   The five-second fixture limit is a test choice. Local blocking standard
   IO can outlive the socket deadline. The Rattle client uses per-operation
   timeouts. This is not a general tunnel cancellation contract.

| Path | Code |
|---|---|
| C# | [Server](../src/csharp/Server.cs) and [handoff](../src/csharp/Handoff.cs) share the same buffered cursor. |
| Blood | [Server](../src/blood/server.blood) passes the receive buffer to [handoff](../src/blood/handoff.blood). The client joins the sender on the receive error path too. |
| Native Rattle | [Handoff](../src/rattle/src/handoff.rs) retains the same BufReader. The [response parser](../src/rattle/src/message.rs) ignores framing field semantics on successful CONNECT. The [native decision](#can-refusing-every-upgrade-pass-verification) is verified separately from the live parser and transport. |

### How each public client transfers the same bytes

A reader fetches the last two HTTP bytes and the first two protocol bytes in one operation. The peer sends another byte later.

```mermaid
flowchart TD
    A["HTTP buffer contains CR LF 00 FF"] --> B{"Does the response authorize a switch?"}
    B -->|No| C["Retire HTTP and return no stream"]
    B -->|Yes| D["C# copies 00 FF before returning the pool buffer"]
    B -->|Yes| E["Blood moves the descriptor and unread Bytes"]
    B -->|Yes| F["Rattle moves the buffered reader"]
    D --> G["First application read of 1 byte returns 00"]
    E --> G
    F --> G
    G --> H["FF is still pending when 80 arrives"]
    H --> I["Remaining bytes arrive in order FF 80"]
```

With [Blood](../src/blood/client_handoff.blood), the original variable is consumed even when local validation fails. That exit returns the original connection in `.Invalid`. With [C#](../src/csharp/ClientHandoff.cs) and [Rattle](../src/rattle/src/client_handoff.rs), the caller keeps an HTTP object that rejects new requests once a write has started. The [portable checks](../conformance#transfer-a-client-connection) observe the same outcome through each language's API.

## When may a server publish the channel?

A client can send the head and the first bytes of the new protocol in one read. Suppose those bytes happen to form a second GET. Whether that GET belongs to HTTP depends on the outcome of the first request. The public [.NET](../src/csharp/Http11#accepting-a-protocol-switch), [Blood](../src/blood#accepting-a-protocol-switch) and [Rattle](../src/rattle#accepting-a-protocol-switch) servers make three decisions in order.

```mermaid
flowchart LR
    A[Validated request] --> B{Eligible?}
    B -->|Yes| C{Handler accepts?}
    B -->|No| D[HTTP handling or rejection]
    C -->|No| D
    C -->|Yes| E[Write switching head]
    E --> F[Flush]
    F -->|Success| G[Owner reads buffered suffix first]
    E -->|Failure| H[End connection]
    F -->|Failure| H
    G --> H
```

1. **Eligibility.** [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) requires Connection to nominate Upgrade. The server can select a protocol from a longer offer. Compare names without ASCII case and versions exactly. [CONNECT](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) uses the destination instead. We restrict CONNECT to one configured authority with matching Host. The common Upgrade profile selects one configured layer on GET. It excludes pending Expect, positive content length and transfer coding. [Separate opt-ins](#can-a-post-become-a-protocol-switch) cover other methods and completed uploads. A close decision or an exhausted request budget always rules out a switch.
2. **Consent.** An eligible request can still get a 403. Only an explicit acceptance supplies an owner. We validate the status and extra fields before starting the write. The server emits 200 for a tunnel and 101 for Upgrade. Neither response has HTTP content or framing fields. [RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) puts the boundary at the end of the head.
3. **Commitment.** A buffered write can succeed while a flush fails. Our library requires both to finish before the callback runs. A flush is a local transport observation. It says nothing about delivery to the peer. Once writing starts, a failure cannot produce a second status. After transfer the callback reads the buffered prefix before any further socket input. HTTP never resumes.

### Can a POST become a protocol switch?

The server has seen `Connection: Upgrade` and a matching `Upgrade: chat/Ab`. It has read the last content byte of a chunked POST. Can it send 101 now?

**It still owes the HTTP reader the chunk terminator and trailers.** Consider the following bytes, with the last blank line split between reads.

```text
1\r\na\r\n0\r\nX-End: yes\r\n\r
\n
```

If the protocol callback reads that last LF, it starts one byte too soon. If HTTP reads the first byte of the new protocol, it starts one byte too late. Even an empty chunked upload has a trailer section to finish.

```mermaid
sequenceDiagram
    participant C as Client
    participant H as HTTP reader
    participant A as Application
    participant P as Protocol owner
    C->>H: POST with Upgrade and Expect
    H->>C: 100 Continue, flush
    C->>H: One chunk, zero chunk and trailer
    H->>A: Streaming read or drain still pending
    C->>H: Last blank line
    H->>A: Request complete, trailers available
    A->>H: AcceptUpgrade
    H->>C: 101 Switching Protocols, flush
    H->>P: Transfer unread bytes
    C->>P: Protocol data
```

[RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) requires the client to finish the request before using the new protocol. A server receiving both Upgrade and a 100-continue expectation must send 100 before 101. [RFC 9112 §§6.3 and 7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) determine where the upload ends. We require local flush completion at both transitions. A write to a buffering stream can finish while the peer still waits for permission to upload.

[Kestrel's reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1MessageBody.cs#L144-L153) explicitly leaves upgrades with a body to ordinary HTTP. Its [fixed-length tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/UpgradeTests.cs#L159-L223) distinguish zero from one byte. Its [chunked test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/UpgradeTests.cs#L228-L263) checks that the normal reader wins. We used those distinctions in the [.NET](../tests/server/upgrade/Methods.cs) and [Blood](../tests/server/upgrade/blood/run.py) tests. This comparison is from source review.

| Situation | Server decision in all three libraries |
|---|---|
| Default options with a configured protocol | Only GET with absent or zero length and no transfer coding or Expect can qualify. |
| [Opt-in methods and uploads](../src/csharp/Http11/README.md#upgrading-after-a-post) | Require exact method, nomination and matching offer. A streaming handler can see the candidate before the upload finishes. |
| Buffered handler accepts | The normal reader has already consumed and validated the entire request. |
| Streaming handler accepts too early | Closing 500. Even a fully buffered unread body belongs to HTTP. |
| EOF inside framing when reading | Closing 400. A handler cannot convert a failed read into a switch. |
| Handler declines after consuming the request | Ordinary HTTP response. A queued request can still be served if the connection is reusable. |
| Flush fails | End the exchange. No protocol callback. |

These choices are local policy. [Native Rattle](../src/rattle/README.md#accepting-a-protocol-switch), [Blood](../src/blood/README.md) and [.NET](../src/csharp/Http11/README.md#upgrading-after-a-post) require separate opt-ins for methods and uploads. A zero Content-Length with Expect receives no grant, so the server withholds the offer. The public clients have separate handshake APIs.

### What does checking the final switch decision buy us?

[Lean](../lean/UpgradeAfterBody.lean) interprets the two Release CIL helpers that close an incomplete request and decide whether it may switch. For all 64 combinations of closing, complete, draining, tunnel acceptance, CONNECT and protocol selection, the result must equal an independent predicate. If completion exactly marks the encoded boundary, any segmentation that passes leaves precisely the new protocol suffix. The [checker](../verification/upgrade_after_body.py) compares the library bytes used in the tests with those it inspects.

Remove the final close check and every open, complete request still gets the right answer. The altered binary sends 100 followed by 101 even when the streaming handler accepts without reading a single byte. The new theorem separates the two decisions for any missing nonempty suffix. The [transport tests](../tests/server/upgrade/Transport.cs) catch that change and check 1,612 splits. Another 482 schedules vary where a three-byte chunked upload splits and whether the limit is two or three bytes. Even when the handler catches the failed drain and returns an acceptance, exceeding the limit yields a closing 413 and no new owner. A separate [TCP peer](../tests/server/upgrade/Loopback.cs) waits for 100, withholds the final blank line, then checks the switched channel or a closing error.

The old eight-input helper checks offer eligibility under the common profile. The new theorem assumes accurate classification, reader completion and caller wiring. Neither proof covers transport flushes, scheduling, the JIT or delivery to a peer. A second control removed only the 100 flush. The buffered transport check caught a read before the grant was flushed even though the ownership helpers were unchanged.

```sh
source env.sh
dotnet build verification/inspect -c Release
dotnet run --project tests/server/upgrade -c Release
python -u verification/upgrade_after_body.py
python -u tests/server/upgrade/check_model.py ../scratch/tla2tools.jar
```

### Does the last data byte finish the upload in Blood?

The same handler reads `abc` and calls `accept_upgrade()`. What the [streaming reader](../src/blood/request_body.blood) consumed on the wire decides whether the next byte belongs to HTTP.

| Handler returns after | HTTP still owns | Normal server | Temporary build ignoring closure |
|---|---|---|---|
| Reading `a` of a three-byte fixed body | `bc` | Closing 500 | 101, then the owner echoes `bc` |
| Reading `abc` of that fixed body | Nothing | 101 | 101 |
| Reading the last data in a chunked body | `\r\n0\r\nX-End: yes\r\n\r\n` | Closing 500 | 101, then the owner echoes those exact bytes |
| Draining through the trailer terminator | Nothing | 101 | 101 |

The [negative control](../tests/server/upgrade/blood/mutation.py) builds a temporary copy and checks the extra bytes **before** the intended protocol suffix. Both completed-upload cases pass with the check removed. This is why the [TCP suite](../tests/server/upgrade/blood/run.py) also stops the reader early. A separate exchange withholds the final blank line until after the streaming handler reports its first read. The quiet interval is a timed observation. It cannot cover every schedule.

The [native host](../tests/server/upgrade/blood/main.blood) runs 39 TCP exchanges and seven method configuration checks. It checks the buffered reservation during the callback and full release on return, including failed flushes. Streaming leaves the budget free. In a [40th exchange](../tests/server/upgrade/blood/stop.blood) the handler calls `stop()` after reading the trailers and immediately accepts. Shutdown wins. The listener sends a closing 500, skips the queued GET and drains without calling an owner.

#### One rule for two compilers

Both proofs import the same [eligibility rule](../lean/UpgradeRule.lean). The [Blood checker](../tests/server/upgrade/blood/proof.py) uses the library test program's pre-optimization LLVM output. It checks a call to `request_close` in nine handler definitions, matches argument loads and the refusal branch in three `prepare_switch` definitions, and decodes the 15 blocks of `server_handoff_ready`. Blood folds the stop decision into the close flag. C# passes it separately.

[Lean](../lean/BloodUpgradeAfterBody.lean) checks the composed decision on all 64 inputs. If completion is the exact encoded boundary, every segmentation admitted by that decision leaves precisely the new protocol suffix. Redirecting the closing branch to the open path makes an otherwise eligible Upgrade succeed for **any** nonempty missing suffix. This graph change and the live control above are separate experiments.

The proof assumes correct field offsets, offer classification, reader completion and propagation of close and stop. It trusts extraction and the restricted instruction semantics. It does not verify the optimizer, I/O, scheduling or runtime. The TCP host is compiled separately. Its tests check observable behavior, including flush order.

```sh
source env.sh
(cd tests/server/upgrade/blood && blood check && blood lint && blood build -o upgrade)
python -m tests.server.upgrade.blood.run tests/server/upgrade/blood/upgrade
python -m tests.server.upgrade.blood.stop tests/server/upgrade/blood/upgrade
python -m tests.server.upgrade.blood.proof
python -m tests.server.upgrade.blood.mutation
```

### When can native Rattle send 101?

The [handler](../src/rattle/checks/server_handoff.rs) reads exactly three bytes, `abc`, and accepts. With `Content-Length: 3` the server sends 101. With chunked framing the same handler gets a closing 500. Draining the remaining framing first lets both requests switch. The [TCP peer](../tests/server/upgrade/rattle/run.py) waits for 100 and holds back the last LF of the trailer section. It then checks that the new owner receives exactly the bytes after that LF.

We found a second difference while testing a two-byte body limit. The chunk reader recorded 413, but the buffered path replaced it with 400. [Both paths](../src/rattle/src/lib.rs) now preserve the reader's verdict. The tests distinguish this limit from truncated framing, which still returns 400.

[Rattle](../src/rattle/outbound/src/lib.rt) checks two contracts. An incomplete request forces retirement. Retirement or shutdown prevents publication. [Lean](../lean/RattleUpgradeAfterBody.lean) composes their translated clauses and proves a unique result for all 64 input combinations against the [same rule](../lean/UpgradeRule.lean) used for C# and Blood. Given an accurate completion flag, the proof applies to arbitrary lists of reads. The compiled caller, flag, shutdown sampling and transport remain separate obligations.

**Remove the closing clause.** Rattle then accepts a helper that ignores the close decision. Lean shows why. For any nonempty missing suffix of an otherwise eligible upload, the weakened clauses permit both acceptance and refusal. Restoring the clause makes the [native control](../evidence/check-native-grant.py) fail verification.

The scripted checks repeat each chosen read width on every refill. They cover every first split of these examples. The 13 TCP exchanges use the hosted protocol over sockets and do not exercise a listener shutdown race.

```sh
source env.sh
src/rattle/bazel-bin/handler_checks --upload-upgrade
python -m tests.server.upgrade.rattle.run src/rattle/bazel-bin/handler_checks
python -m tests.server.upgrade.rattle.proof
python evidence/check-native-grant.py --outbound
```

### What can a proxy observe?

A local write can finish before a proxy has anything to forward. The [TLA+ model](../tla/UploadUpgrade.tla) represents writing, flushing, relaying and observing each response as separate steps. A client either sends eagerly or waits for 100. A cooperating proxy forwards one ordered unit at a time. The client waits for 101 before sending its first opaque unit. The protocol callback can start after a local flush, even if the client has yet to see the response.

| TLC run | Result | Corresponding server check |
|---|---|---|
| Both barriers present | 390 distinct states, no deadlock, eventual first opaque read | TCP test with a peer that waits for each response |
| Skip the grant flush | Deadlock with 100 written but invisible, no upload sent | The transport refuses the first body read before the grant flush |
| Permit 101 with one unit unread | Boundary invariant fails | Early acceptance with unread fixed bytes, EOF while waiting for the final LF |
| Publish after writing 101 but before flushing | Publication invariant fails | Callback checks the complete flushed prefix. A failed flush must leave zero owners. |
| Same early callback, omit Publication | 398 states pass all remaining properties | Eventual byte delivery alone misses an early callback |

The [runner](../tests/server/upgrade/check_model.py) checks both the failure kind and the relevant trace state. The bounds are one POST, two fixed content units or those units followed by a zero chunk, one trailer and the final blank line. The model starts with a matching offer already at the server. The proxy forwards both responses. No timeouts, disconnects, flow-control limits or second HTTP requests are modeled here. Weak fairness of the combined work action suffices because every step advances a bounded counter or publishes once. Only the terminal state permits a self-loop in the explicit transition relation. These are bounded model results. The real TCP peer connects directly to the server.

### Can both peers wait after the server writes 100?

Yes, if the transport buffers the grant. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) allows a client to wait before sending the upload. For a qualifying HTTP/1.1 request, an origin must send a final response it can determine from the head or send 100 immediately. It may omit 100 if it has already received some or all of the content. A local write can succeed while the bytes remain in a user-space buffer.

| Step | Server | Transport | Client |
|---|---|---|---|
| 1 | Admits the POST | Delivers the request head | Waits for 100 |
| 2 | Writes the grant | Holds 25 bytes | Still waiting |
| 3 without flush | Requests the body | Has no input | Still waiting |
| 3 with flush | Releases the grant, then requests the body | Can forward 100 | Can send the body |

This is the missing-grant trace from the [proxy model](#what-can-a-proxy-observe), replayed directly with a [buffering Rattle transport](../src/rattle/checks/server_handoff.rs). At [05a77b4](https://github.com/davidfowl/wirelab/blob/05a77b4/src/rattle/README.md#supplying-a-transport), the public contract required ordinary writes to become visible immediately. The scripted peer deliberately steps outside that assumption. Linked to that library, the new native check stops at the read with `read before flushing "HTTP/1.1 100 Continue\r\n\r\n"`. No timing threshold is needed.

[Go's reader](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1077-L1092) sends and flushes the grant on the first body read. Its [expectation test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L2134-L2179) withholds the upload. Go also [finishes the chunk writer and flushes the connection](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1803-L1814) [before reuse](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L2255-L2268). This comparison is from source review.

[Rattle](../src/rattle/src/lib.rs) sends 100 on admission. Our local transport policy checks a flush before reading the body and after completing every final response, including a rejection. Each flush spends the remainder of that response's [write budget](TEARDOWN.md). A failure or late return ends the exchange. The grant has its own budget. A successful flush means the transport released its buffer. It cannot establish receipt at a peer.

The test withholds the next request until the preceding final response is visible. It covers a buffered reply, fixed and chunked producers, trailers, HEAD, a closing reply and a separate rejection. A second handler uses the streaming request API, drains a chunked upload and writes two chunks. It requires one grant flush and one final flush. The clock contract checks arithmetic. Correct placement of these calls remains a test obligation.

To replay the comparison, build the new test against both versions in separate checkouts with the same [toolchain layout](../scripts/setup-toolchains.sh). For the old library, start at `05a77b4` and take only `src/rattle/checks/server_handoff.rs` from `63c8875`. For the new library use `63c8875` throughout. Use [783fb6b](https://github.com/davidfowl/wirelab/commit/783fb6b) for the additional streaming request case.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
cmp src/rattle/bazel-bin/handler_checks.verdict src/rattle/bazel-bin/handler_checks
src/rattle/bazel-bin/handler_checks --server-write-budget
```

### How could the proof pass with a missing flush?

[Lean](../lean/ServerHandoffIL.lean) interprets the same 26 bytes of Release CIL in the standalone and library builds. `ServerHandoffIL.complete` checks all 256 combinations of eight Boolean inputs without axioms. It proves the helper returns the specified answer, including the cases that must succeed. [The ownership theorem](../lean/ServerHandoff.lean) composes that result with arbitrary lists of classified offers and a segmented, well-formed field block. It gives the owner exactly the early suffix followed by subsequent bytes if eligibility, acceptance, write and flush all succeed.

| Change in a temporary build | What Lean saw | What the [portable observer](../conformance#transfer-a-server-connection) saw |
|---|---|---|
| Ignore Connection nomination | An offer alone changed the compiled answer from false to true. | A callback ran for a GET with only `Upgrade: ChAt/Ab`. |
| Remove the flush | The eligibility instructions stayed identical. The ownership theorem still assumes accurate completion events. | At entry the callback saw zero flushed bytes, even though the complete 200 head was in the write buffer. |

Run [the experiment](../evidence/check-server-handoff.py) after building the Release [test programs](../tests/library#public-server-handoff). The proof trusts the extractor, the CIL interpretation and the classified inputs. It does not establish that the caller passed the right arguments or waited for the right operations. The [lifetime checks](../tests/library/csharp/ServerHandoffLifetime.cs) exercise cancellation and revocation. The [switch model](../tla/Switch.tla) studies client ownership. Neither verifies live server transport scheduling. The [Blood server checks](#can-a-server-select-an-unoffered-protocol) cover its own adapter.

### Which decisions can a new server test on the wire?

[Native Rattle](../src/rattle/src/server_handoff.rs), [Blood](../src/blood/server_handoff.blood) and [.NET](../src/csharp/ServerHandoff.cs) use the same eight classified inputs. Their implementations reach the rule in different ways. Lean interprets the .NET helper's instructions and the Blood helper's Boolean control flow. Rattle checks the native function against [nine postconditions](../src/rattle/outbound/src/lib.rt). [Lean](../lean/ServerHandoffGate.lean) proves that every natural number satisfying those translated clauses equals the required answer, including every case where a switch must be allowed. That also rules out stray result codes.

Eight Boolean inputs give 256 combinations. Some are impossible on the wire. A request cannot be both GET and CONNECT. Others collapse several encodings into the same decision. The [observer](../conformance/server_handoff.py) sends 288 combinations of method, close, Expect, framing, Host, nomination and offer. It varies framing even when the decoded body is empty. [Lean](../conformance/ServerHandoffStatus.lean) projects the same choices through a proven adapter and compares the expected final status of every row. The application in this test accepts every eligible request.

| Request variation | Eligible | What the adapter must observe |
|---|---|---|
| GET with a nominated matching offer and no framing | Yes | 101, then exactly one new owner |
| Same GET with Content-Length zero | Yes | Same boundary, covered by the read-width sweep |
| Same GET with a zero chunk | No | Ordinary HTTP dispatch, then 403 |
| Same chunked GET with Expect | No | 100, consume the chunk terminator, dispatch, then 403 |
| CONNECT to the configured target with another valid Host | No | 400 before dispatch, even if the offer also matches |

The last row is a local destination policy. The request target already passed the allowlist. We changed the helper to disregard the Host comparison. Rattle rejected the change. We then removed just the clause for a mismatched destination. Rattle proved the altered function against that weaker contract, and Lean showed that **both answers** satisfy it for the very same input. The wire case survives either change to the contract because its expected rejection is specified independently.

To reproduce, build the [native adapters](../tests/library#public-server-handoff), then run `python evidence/check-native-grant.py --outbound` for the native mutations and `python evidence/check-handoff-gate.py` for the translation and ambiguity proof. The result assumes faithful extraction of the clauses and the supplied classification. The [scripted transport](../src/rattle/checks/server_handoff.rs) tests the actual parser, dispatch and borrowed channel. It cannot establish that every caller computes the eight inputs correctly.

### Can a server select an unoffered protocol?

Here are two GET requests to the same endpoint. Each line ends with CRLF, including the final blank line.

```http
GET /chat HTTP/1.1
Host: origin.test:443
Connection: keep-alive, Upgrade

```

```http
GET /chat HTTP/1.1
Host: origin.test:443
Connection: keep-alive, Upgrade
Upgrade: ChAt/Ab

```

The connection option tells the next hop how to handle a field. Only the second request actually offers a protocol. Under [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8), only the second permits a switch to `chat/Ab`. The test application returns 403 for an ineligible GET and accepts an eligible one. The RFC does not prescribe that 403.

We changed the [Blood decision](../src/blood/server_handoff.blood) from `method_ok && nominated && offered` to `method_ok && nominated && nominated`. Both versions accept the second request. The first separates them.

| Check | Evidence |
|---|---|
| [Extracted decision](../verification/blood_server.py) | Both versions have 25 blocks. Two branches now read the same nomination slot. Counting branches misses the change. |
| [Lean agreement](../lean/BloodServerAgreement.lean) | With the GET input interpreted as method eligibility and Expect and payload as outstanding blockers, the original graph terminates and agrees with the [server rule](../lean/ServerHandoff.lean) for all 256 Boolean tuples. For GET with nomination alone, Lean evaluates the changed graph to true and the original to false. |
| [Portable observer](../conformance/server_handoff.py) | With one byte per read, the changed server invoked a protocol owner where none was permitted. This check runs the library's parser, handler and writer. |

Run `python evidence/check-blood-server.py` with Blood and Lean. The [experiment](../evidence/check-blood-server.py) rebuilds both programs in a temporary workspace. A separate control replaces the offer argument with a constant at the call site. The [caller check](../verification/ir/classify_switch_call.template) rejects it even though the decision helper is unchanged.

For a new server, keep nomination and membership separate all the way from the parser to the [portable adapter](../conformance/ServerHandoffAdapter.lean). Run the same [wire schedules](../conformance#transfer-a-server-connection) before and after changing one input. A proof over classified inputs assumes the parser computed those inputs correctly. The Blood result also trusts the extractor and its [instruction semantics](../lean/BloodServerIR.lean). The optimizer, callback timing, descriptor lifetime and actual network writes remain outside the theorem.

## Why transfer the buffer?

* [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L2204-L2236)
  keeps a buffered reader until its outstanding bytes have been delivered.
* [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/client.js#L905-L934)
  passes a slice beginning at bytesParsed to the new handler and removes
  the socket from the agent.
* [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_upstream.c#L3639-L3651)
  disables keep-alive and changes handlers. The [upgraded data path](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_upstream.c#L3756-L3768)
  checks the request header buffer for unread bytes.
* [Kestrel](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.FeatureCollection.cs#L259-L296)
  rejects a second upgrade, reserves connection capacity, flushes the
  response and releases the reservation on failure. Capacity accounting
  beyond the fixed fixture worker limits remains future work.

## Evidence and limits

[Handoff.lean](../lean/Handoff.lean) starts after the status or request
line. It proves that arbitrary nonempty lines free of CR and LF, each
terminated by CRLF, followed by one blank line and any binary payload,
deliver exactly the payload. The scanner has identical results under
any two-way byte split, including splits inside CRLF. A malformed blank
line cannot transfer any suffix. This delimiter proof assumes eligible
switch semantics and a separate field grammar check. The live readers
use different code. It does not prove their equivalence or scheduling.

The [AnTT model](../antt/src/Lib.antt) abstracts complete field lines as
events but keeps the final CR and LF distinct. Both [Lean](../evidence/check-handoff.sh)
and [AnTT](../evidence/check-antt.sh) reject handoff at CR. The
[local socket tests](../tests/streaming/handoff_checks.py) pause after CR and then send
LF with a suffix containing HTTP-like bytes. No bytes observed during
the quiet interval is evidence for that schedule only. The client also
receives a 201 CONNECT response deliberately carrying prohibited framing
fields to check the receiver rule. Tests cover all nine direct pairings
in both modes, nine server rejections and ten client refusals per path. Higher minor versions exercise the same opaque suffix transfer for both modes.
[Socket results](../evidence/handoff.log) · [AnTT results](../evidence/handoff-antt.log).

## Offers and selections

Read the same field twice, first in a request and then in a 101 response.

    Connection: Upgrade
    Upgrade: other, FiXtUrE/1

A server supporting only fixture/1 can pick it from this offer. A client
that offered only fixture/1 must refuse this selection. The response would
also install a layer named other. [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8)
allows multiple layers in ascending order and prohibits switching to an
unoffered protocol. The one-layer limit belongs to this application.

The [Go reverse proxy test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy_test.go#L1373-L1385)
answers [a lowercase offer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy_test.go#L1414-L1433)
with WebSocket in mixed case. Go also [buffers bytes after the 101](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport_test.go#L5898-L5926).
[Node's test matrix](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/test/parallel/test-http-upgrade-advertise.js#L9-L14)
varies nomination, advertisement and handler behavior independently.
These observations motivated the following rules.

* Follow the SHOULD for case-insensitive protocol names. Check token
  syntax on every member and require exact version 1 for the local match.
* [§5.6.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1.2)
  requires recipients to ignore a reasonable number of empty members.
  Allow 16 per list across repeated lines, independently for Connection
  and Upgrade. This number and refusing malformed offers on ordinary
  request paths are local policy. Ordinary response advertisements grant
  no switch and are ignored.
* After removing empty members, let each remaining value be a Boolean
  indicating a match. The server requires membership of true. The client
  requires equality to the list [true]. Both require nomination and check
  the other transition conditions above.

[Lean](../lean/Upgrade.lean) proves these predicates over arbitrary lists,
including splitting and empty-member accounting. The emitted transition
table summarizes four cases, no members, one match alone, misses only,
or a match among several. [UpgradeIL](../lean/UpgradeIL.lean) checks
the Release C# table lookup and an ideal fold using those instructions.
[AnTT](../antt/src/Lib.antt) checks a separate model of empty padding and
duplicate rejection. The folds assume classified input.

[SwitchIL](../lean/SwitchIL.lean) goes one step further for C#. Under a
restricted CIL interpretation it checks the exact instructions of the
Selected getter and the 46-byte decision in AcceptSwitch. The offsets
below come from an earlier build with generated state machines.
In this build the block starts at 585. The call at 609 must reference
Selected on the same negotiation slot used to read Nominated. All four
conditional branches skip to 631 on failure. Success leaves at 629 for
the SetResult epilogue at 732. The [extractor](../verification/switch_path.py)
uses .NET reflection for metadata, checks the epilogue shape, and exports
branch and exceptional entries into the block interior for Lean to reject.
The proof trusts extraction and the semantics of that instruction pattern.

Given entry at this block with the fold result stored, the success edge
is taken exactly for a non-CONNECT 101 with nomination and one matching
layer. This says nothing about paths that never reach this block, including
the earlier framing check and the CONNECT exit. Raw field parsing, quotas,
storage of the summary across awaits, stream transfer and emitted Blood
and Rattle code remain outside these proofs.

Run `python -m tests.streaming.upgrade_checks` and `python evidence/check-upgrade.py`
after building the direct targets. Changing a table entry breaks the
Lean proof. Changing the client to ask the server's membership question
preserves the lookup snapshot and lets the wrong layers through.
The stronger caller check rejects the substituted method token.
[Recorded checks](../evidence/upgrade.log) include both controls. TCP
write splits exercise the sockets without prescribing read boundaries.

## Can a line break change the decision?

We gave a .NET reader a fresh empty-member allowance for each Upgrade field. It passed the **1,841 client and 1,522 server handoff schedules** we had at the time. The compiled server decision and the protocol lookup table were unchanged. A counter that belongs to the message had become local to one field.

Consider these two lines in a GET with `Connection: Upgrade`, or in an otherwise eligible 101 response.

```http
Upgrade:,,,,,,,
Upgrade:,,,,,,,,,chat/Ab
```

Seven commas on the first line make **eight** empty members, including the one after the final comma. The second line adds nine empty members and one matching protocol. [RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) describes combining field lines in order with a comma. [§5.6.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1.2) requires recipients to ignore a reasonable number of empty elements. We chose 16 across the list. Rejecting the seventeenth is project policy.

```mermaid
flowchart LR
    A["16 slots"] --> B["First line uses 8"]
    B --> C["Carry 8 forward"]
    B --> D["Reset to 16"]
    C --> E["Second line needs 9"]
    D --> F["Second line uses 9"]
    E --> G["Reject before switching"]
    F --> H["7 left, switch incorrectly"]
```

The changed reader rejected the comma-joined equivalent and accepted the two lines. On a GET this let the request reach the application instead of returning 400. On a 101 the client took ownership instead of refusing the switch. The [experiment](../evidence/check-server-handoff.py) rebuilds the change in a temporary copy. It requires both earlier suites to pass and both new checks to catch the difference at `fields.empty.17.split width=1`.

### What had to change in the proof?

| Question | Check and scope |
|---|---|
| Is each field handled correctly in isolation? | [UpgradeControl.fresh](../conformance/UpgradeControl.lean) proves the reset reader satisfies this weaker contract. Every test of that contract starts with the full allowance. |
| Does a line preserve the state of earlier lines? | [UpgradeFields](../lean/UpgradeFields.lean) starts with the raw values after the colon. A replacement reader must handle **any** incoming summary and allowance. Lean proves that joining adjacent lines preserves rejection or the exact summary and remaining allowance for arbitrary surrounding lines. |
| Does the same input mean the same thing to both peers? | The field grammar is shared. The [roles theorem](../lean/UpgradeFields.lean) proves that a nominated bodyless GET needs a matching member and the corresponding unframed 101 needs exactly one matching layer. The [334 lists](../conformance/upgrade_fields.py) exercise both public APIs in all three languages. |
| Did the compiled change affect the counter? | [The extractor](../verification/upgrade_quota.py) found the same 33-byte increment, comparison and throw sequence in both .NET builds. The changed method gained seven bytes at entry to store zero. [Lean](../lean/UpgradeQuotaIL.lean) interprets these fragments together with the [compiled lookup](../lean/UpgradeIL.lean). Given the reference classifier, the original model agrees across arbitrary field lists. Lean also evaluates the changed model on both spellings above. |

The .NET check trusts metadata extraction, the instruction patterns and delivery of each member to the right branch. It does not prove the span enumerator, trimming, token comparison, calling loops or runtime. The native checks below make the corresponding assumptions explicit.

### Can a proved helper get the wrong count?

Yes. In a temporary [Rattle caller](../evidence/check-rattle-upgrade.py), we moved the initialization inside the loop over field lines. The [proved helper](../src/rattle/upgrade/src/lib.rt) still computed the right answer for its argument. On the second line the caller supplied zero when it owed eight. The changed program received a native verdict.

| Change in a temporary build | What detected it? |
|---|---|
| Make every permitted Rattle increment return 1 | The exact increment clause failed. Without that clause Rattle accepted the change. [Lean](../lean/NativeUpgrade.lean) shows the weaker contract permits both 1 and 2 for an input of 1. |
| Allow a seventeenth member, accept a duplicate selection, or forget a match after a nonmatch | Each of the three separate changes failed a Rattle postcondition. |
| Reset the count at field entry in C#, Blood or Rattle | Each changed build passed the original 3,363 schedules. [Both public observers](../verification/upgrade_quota.py) caught the split list of 17. Both forms of 16 and the single line of 17 still behaved correctly. |

[NativeUpgrade](../lean/NativeUpgrade.lean) relates a count of used slots to the portable reader's remaining allowance. For Rattle it uses the [translated postconditions](../verification/native_upgrade.py) and assumes the caller carries the count. For Blood the same extractor checks pre-optimization LLVM fragments for the entry store, counter, lookup and summary update. Lean checks the reachable arithmetic and array bounds and evaluates the changed Blood model on the joined and split inputs. The agreement proofs cover arbitrarily many fields **given the reference classifier and iteration order**. Neither proves the complete compiled loop, compiler or runtime. The [.NET field reader](#does-the-order-of-connection-and-upgrade-matter) now has a separate check for classification.

[Reproduce all three comparisons](../verification#upgrade-across-field-lines). For a separate example of which answers an independent HTTP test permits, see [Http11Probe and HTTP Arena](../comparison/VALIDATION.md).

For a new implementation, start with the [portable reader contract](../conformance#check-the-same-upgrade-fields-in-both-roles). To reproduce the .NET comparison, [build the inspector and test programs](../tests/library#public-server-handoff) and run `python evidence/check-server-handoff.py`.

## Does the order of Connection and Upgrade matter?

Take this response to a client that offered `chat/Ab`.

```http
HTTP/1.1 101 Switching Protocols
Connection: Upgrade
Upgrade: ChAt/Ab

```

Now move `Connection` below `Upgrade`. [RFC 9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) says order among **different field names** is insignificant. Preserve order among lines of the **same name**. In this profile both responses must transfer ownership and preserve exactly the same bytes after the head.

| Field order | Correct reader | Temporary reader that clears Upgrade state on Connection |
|---|---|---|
| Connection, Upgrade | Record nomination, then match | Reset an empty accumulator, then match |
| Upgrade, Connection | Match, then record nomination | Match, then erase the match |

[Lean](../lean/UpgradeMember.lean) proves why adding more protocol strings in the first order cannot expose this reset. For any reader and any list of lines, the reset starts with precisely the state already in memory. Put Connection last and a single matching member distinguishes the readers. For arbitrary placements, the `delivery` theorem requires a separate obligation. Every successful Connection update must preserve both the summary and the allowance. This theorem assumes valid nominations and correct identification of the fields.

We made that change inside the [Connection reader](../src/csharp/Negotiation.cs) of a temporary .NET build. **All 2,509 earlier client schedules passed.** The previous server suite already caught it at `mixed empty`. The new `fields.list.m.0.at1 width=1` check caught it on both sides. The changed client refused the 101. The changed server never called the protocol owner.

The [shared generator](../conformance/upgrade_fields.py) now places Connection in every gap around 334 lists. Two read widths across 982 layouts give 1,964 checks per role. A new server or client can run these through the [portable kit](../conformance#check-the-same-upgrade-fields-in-both-roles).

### What has to match?

[Section 7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) recommends case-insensitive name comparison. We follow that SHOULD and require the version to match exactly. The [reference grammar](../lean/UpgradeFields.lean) splits on every slash. [C#](../src/csharp/Negotiation.cs) finds the first and checks every other character. The second slash in `chat/Ab/c` cannot survive token validation. [Lean proves](../lean/UpgradeMember.lean) agreement for arbitrary members and shows that comparing slash offsets first preserves the result.

In a temporary .NET build we changed the versioned name comparison from `OrdinalIgnoreCase` to `Ordinal`. One byte changed from `1b` to `1a` in the method. The unversioned comparison, quota, lookup and eligibility gate stayed the same. [Lean](../lean/UpgradeMemberIL.lean) computes a match for `ChAt/Ab` in the original model and a miss in the changed model. Both public observers check the same example.

[Reproduce the comparison](../verification#classifying-an-upgrade-member-in-net-11). The check recognizes the .NET field method and extracts the comparison modes and token punctuation. It checks that both async methods use a shared accumulator and inspects the separate Connection method's field accesses. The agreement proof begins with ordered field values and a configured, valid protocol. It trusts metadata extraction, the mapping from CIL to the model, span and ASCII comparison semantics, and correct delivery across awaits. It does not verify the runtime or the complete control flow. The corresponding Blood and Rattle classifier proofs remain open.

## Which owner gets the suffix?

[h11's state tests](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/tests/test_state.py#L131-L181)
separate pending offers from the chosen transition. They include a CONNECT
request with an Upgrade offer. Our fixture allows that combination and
chooses the local CONNECT tunnel. All three direct listeners returned 200,
omitted Upgrade and framing fields, and echoed the exact prefix after LF.
The direct clients issue one proposal each. They refuse a 101 in answer
to CONNECT alone and refuse a plain 200 as an Upgrade handoff.

[SwitchBoundary](../lean/SwitchBoundary.lean) composes the compiled 101
branch model with the independent delimiter scanner. For any finite list
of read buffers, including empty reads in the model, flattening preserves
both final state and output trace. Starting after the 101 status line,
given a well-delimited field block, arbitrary suffix and correctly stored
summary, the new owner receives exactly the suffix if nominated and
selected for the single-layer Upgrade request. A refusal yields no owner,
even when the suffix is empty. The lists of classified members and raw
lines are still separate inputs. No theorem ties them together yet.
The live dual-proposal server tests are independent of this client proof.

During `bash verification/prove.sh`, the [empty-stream control](../evidence/check-switch-boundary.sh)
grants an empty stream on every refusal. Lean rejects both the complete
message contract and the incomplete-CR case. Checking only the sequence
of bytes delivered would miss this change.

## What if the first byte has already arrived?

For an ordinary GET, receiving an extra byte beyond the complete response may force [connection retirement](CLIENT-EOF.md#when-798-passing-tests-miss-one-byte). For a successful CONNECT, that byte belongs to the tunnel. Returning the original socket can lose it.

Consider a 19-byte CONNECT response followed immediately by two opaque bytes. A reader taking two bytes at a time sees the last LF and the first tunnel byte together.

```text
Byte number        16  17  18  19 │ 20  21
Wire                CR  LF  CR  LF │ 00  ff
                                └─────┘
                              one read
```

The [C# handshake reader](../src/csharp/SwitchReader.cs) copies the unread slice before the pooled HTTP buffer is cleared. The [new stream](../src/csharp/ClientHandoff.cs) drains it first. An atomic transition ends HTTP ownership. If disposal already claimed the stream, the pending handshake cannot publish a new owner. After a successful transfer, disposing the HTTP client leaves the stream open.

We replaced that slice with an empty array in a [temporary client build](../evidence/check-client-boundary.py). The two-byte read lost `00`. A single read containing the complete 21-byte input lost both bytes. The status was still 200. The [TLA+ discard trace](../tla/Switch.tla) ends with a successful handoff and an empty output. The [portable observer](../conformance#transfer-a-client-connection) replays it as `switch.discard`. Removing the exact-output invariant lets the faulty model finish.

| Evidence | What it establishes | Open assumption |
|---|---|---|
| [UpgradeIL](../lean/UpgradeIL.lean) and [SwitchIL](../lean/SwitchIL.lean) | The [checker](../evidence/check-upgrade.py) extracts the table and 101 branch from the consumer's Http11.dll and separately checks the direct fixture. | Classified inputs, reflected metadata and restricted CIL semantics. This decision does not cover CONNECT or the stream wrapper. |
| [Release CIL copy check](../verification/client_reuse.py) | The success path passes a copy of `input[pos..end]` and the transport to the new stream. Replacing the slice with an empty array fails this check. | This is a structural instruction check. Cursor correctness, runtime semantics and the constructor implementation remain assumptions. |
| [HandoffReads.ownership](../lean/HandoffReads.lean) | For arbitrary HTTP read boundaries and application read sizes, bytes delivered so far, bytes still buffered and later bytes reconstruct the original payload in order. | The handoff was authorized and supplied the correct unread bytes. |
| [Public client checks](../tests/library#public-client-handoff) | All three public client adapters each exercised 3,805 schedules. Each client also echoed 262,171 bytes in both modes with each of three direct servers and three public servers. | These are sampled executions. Disposal, scheduling and pool lifetime remain outside the proof. |

## What does a 426 say?

A handler can answer 426 (Upgrade Required). [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) requires an `Upgrade` field on it that names the acceptable protocols, and a sender of `Upgrade` must also list it in `Connection`. The library writes both, as it does for a 101.

| Listener | Handler returns 426 | The client gets |
|---|---|---|
| Has an upgrade protocol | on a connection that stays open | 426 with `Connection: Upgrade` and `Upgrade: <that protocol>` |
| Has an upgrade protocol | on a connection that closes | 426 with `Connection: close, Upgrade` and `Upgrade: <that protocol>` |
| Has none | any | 500 and a close. There is nothing to name, so the reply is invalid like any other the writer cannot frame. |

- **A 426 is an ordinary final reply.** It has content and framing like a 200, the connection can be reused, and nothing is switched. It does not matter whether the client offered the protocol or which method it used.
- **Every kind of reply follows the rule:** buffered, streamed, duplex, and the final reply after [Early Hints](EARLY-HINTS.md). Without a protocol the client gets the hints it was already sent and then the 500.
- **HEAD** gets the same fields without content.
- **HTTP/1.0** gets the same two fields and a close. A client of that version cannot upgrade, but the RFC makes no exception for the field.
- **Limits.** The two lines count toward the 100 fields and 64 KiB of the section. A 426 leaves room for 96 fields from the handler.
- **The name stays reserved.** A handler that writes `Upgrade` itself gets the 500, on a 426 too, so nothing it writes can look like a switch.
- **Other statuses** never carry `Upgrade`. RFC 9110 allows it there, and we do not support it.

nginx knows the status and has [no text for it](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L113). It writes [its own `Connection`](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_header_filter_module.c#L386-L390) and adds the upgrade option only to a 101. Kestrel [knows the status](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/ReasonPhrases.cs#L62) and sends the fields the application sets. In Go the status is [a constant](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/status.go#L60) and the fields are the handler's too. In all three the application adds `Upgrade`. We read those sources and did not run them.

The [public test](../tests/library/upgrade_required.py) covers each row and point above on all three servers. [Altered builds](../evidence/check-targets.py) that leave out the field, its connection option, the 500 or the field count fail it.

## Can refusing every Upgrade pass verification?

Suppose the client offered `chat/Ab` and the peer sent this head, followed immediately by two binary bytes.

```http
HTTP/1.1 101 Switching Protocols
Connection: Upgrade
Upgrade: CHAT/Ab

```

The name matches without regard to case. The version matches exactly. There is one layer, an explicit nomination, no close option and no framing field. In this client profile the caller must receive a stream, even if the peer sends no further bytes.

| Experiment | Native Rattle | Independent Lean check |
|---|---|---|
| Delete the requirement to accept a matching 101. Keep the refusal rules. | A function that declines every Upgrade verifies. | `bothAnswers` proves results 0 and 1 each satisfy the remaining clauses for this very head. |
| Restore the positive requirement. | The same function fails clause 11. Accepting an advertisement fails clause 6. Accepting an extra layer fails clause 10. | [HandoffGate.exact](../lean/HandoffGate.lean) proves all eleven clauses together fix the result for every input. |

The [native helper](../src/rattle/outbound/src/lib.rt) also covers CONNECT. Changing it to accept only 200 fails clause 4. A 201 after CONNECT starts a tunnel even with framing fields, subject to the [default refusal of a close option](CONNECT.md). A 201 after GET with the same fields never authorizes an Upgrade.

Run `python evidence/check-handoff-gate.py` with Lean available. The [checker](../evidence/check-handoff-gate.py) translates the actual postconditions, rejecting unrecognized syntax. It compares the complete contract with the [portable rule](../lean/HandoffDecision.lean) and constructs the ambiguous case in a temporary copy. The [native controls](../evidence/check-native-grant.py) separately change the implementation and rerun the Rattle prover. For another client, [supply its own decision](../conformance#transfer-a-client-connection) and show how the code implements that decision.

**Where the proof ends.** Lean relates the selection state to arbitrary lists of classified protocol items. Given a valid field block and a function satisfying the rule, the model transfers exactly the buffered suffix followed by subsequent bytes, or transfers nothing on refusal. The parser must classify the actual fields correctly. The translator, native toolchain and live transport remain trusted. The [Rattle channel](../src/rattle/src/client_handoff.rs) moves the original buffered reader and exposes only a write handle for concurrent sending. This keeps the application from skipping ahead through a cloned socket. The [TCP and scripted checks](../tests/library#public-client-handoff) exercise that implementation.

## What did 841 handoff tests miss?

We changed one comparison in a temporary Blood build.

```diff
-    if tunnel { return status >= 200 && status < 300 }
+    if tunnel { return status >= 200 && status < 299 }
```

All 841 boundary and refusal cases passed. They exercised hundreds of ways to split successful CONNECT responses but used just two success codes, 200 and 201. Moving a read boundary could never expose the missing status.

Consider these bytes, with the line endings shown explicitly.

```text
HTTP/1.1 299 Status\r\n
\r\n
00 ff …  (binary data)
```

[RFC 9110 §9.3.6](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.6) says **any** successful 2xx CONNECT response establishes a tunnel. An unassigned status still belongs to its class. The client must expose `00 ff` to the next reader. The altered implementation closed the connection. No ambiguity in the RFC was involved.

| Evidence | Result |
|---|---|
| [Original boundary cases](../conformance/handoff.py) | Missed the change. The 200 and 201 byte boundaries were still correct. |
| [Blood IR check](../verification/blood_handoff.py) | Matched the same branches and extracted an exclusive upper bound of 299. Structural agreement alone permits the changed number. |
| [Lean agreement](../lean/BloodHandoffAgreement.lean) | The original rule agrees for all classified inputs. For the changed build, `omitted299` proves that agreement is false using a concrete 299. |
| [Expanded observer](../conformance#transfer-a-client-connection) | Reports `status.connect.299: expected 299, got failed`. Each of the three unmodified clients passes the original 1,841 schedules and the [668 field schedules](#can-a-line-break-change-the-decision). |

### Reproduce the experiment

With Blood and Lean on the path, run the following from the repository root.

```sh
python evidence/check-blood-handoff.py
python conformance/check.py --lean
```

The [first command](../evidence/check-blood-handoff.py) checks the [complete helper template](../verification/ir/handoff_gate.template) in the public probe's pre-optimization IR. It also checks the [immediate argument loads and result branch](../verification/ir/accept_switch_call.template) for three specializations covering the host and scripted transports. It rejects a caller that always passes selection state 1. The checker rebuilds the changed client in a temporary directory and runs both groups of tests. A separate compile check tries to query the consumed HTTP client after handoff. Blood rejects it with `use_after_move`.

The [second command](../conformance/check.py) works in the standalone kit. [Lean](../conformance/HandoffStatus.lean) and Python independently compute the expected result for every status from 100 to 599 under both request intents. A 101 is decisive. After any other 1xx the observer sends one more head, so treating a hint as a refusal will fail. A 299 advertised alongside a matching Upgrade is still an ordinary response to GET.

**What remains trusted.** The IR check depends on the pinned field layout and the [interpretation of the instruction template](../lean/BloodHandoff.lean). Lean assumes correct input classification and models byte ownership. The checks leave the optimizer, host I/O, actual cursor and concurrent channel lifetime outside the proof. The test matrix covers every status under two specific field patterns. It does not cover every combination of fields, timing and status.

## Replaying two hops

The [TLA+ model and relay experiment](../tla/README.md#who-owns-bytes-after-a-switch)
cover ordinary, CONNECT and Upgrade intents. The
[Lean theorem](../lean/Relay.lean) composes two field-block boundaries
under explicit authorization and segmentation assumptions.

[Does the return path stay open after FIN?](UPGRADE-RELAY.md) A 101 can transfer the reader correctly while the application still loses the last bytes of an echo. We measured this with nginx and Go after two pipelined requests.
