# Which request owns this response?

[RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2)
associates a response with the oldest outstanding request. The status
line alone does not identify it. [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3)
assigns no body to replies to HEAD, 1xx, 204 and 304. A length can be
representation metadata on HEAD or 304. It can exceed our body limit
without requiring an allocation. A successful CONNECT or a 101 changes
protocol ownership and needs its own handling. Our GET and HEAD commands
reject an unexpected 101.

## A counterexample that passes a proof

Start with two requests A (HEAD) and B (GET). Receive a 103 followed
by a 200 with Content-Length 5. The 200 belongs to A and has no body.
Suppose the client incorrectly retires A on 103. It can still maintain
the invariant that the retired prefix followed by the unanswered suffix
equals the original queue. But it now expects five bytes after the 200
and can consume the beginning of B's status line as data.

[AnTT](../antt/src/Lib.antt) proves conserve and noticeKeepsFront.
[The control](check-antt.sh) changes both output lists to advance on a
notice. It adjusts the inductive step of the conservation proof to match
the new implementation. The checker still proves conservation. The
unchanged noticeKeepsFront theorem fails. This identifies a missing
requirement in that first theorem. The RFC already states the rule.

[Lean](../lean/Outstanding.lean) uses an independent count of complete
final replies up to a terminal event. The emitted identities must be
exactly the corresponding prefix. The remainder is exactly the suffix.
It also proves that splitting an event stream between arbitrary events
preserves both lists and that a stopped connection ignores later input.
A [control](check-outstanding.sh) retires the front on an informational
event and breaks ordered. The identities can include arbitrary application
context. Here delivery denotes a complete final message and peerClose
denotes one complete final followed by closure. A truncation yields fault.

These proofs assume correctly classified messages. They do not by themselves prove
queue index arithmetic in a particular binary or show that the transport
detects all unsolicited data. They do not authorize application retries.

## Source comparison

* [Go net/http](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L1898-L1944)
  checks whether a response is expected before claiming a request from
  the channel. It separately considers method and body delivery.
* [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/client.js#L1081-L1088)
  directs the parser to skip a body on HEAD or 304.
* [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_proxy_module.c#L2088-L2117)
  tests upstream response status and the correlated HEAD flag before
  choosing the chunked filter. These observations inform the properties.
  They do not establish pipeline support in every referenced client.

## Local policy and experiments

[The scripted origin](../tests/client/client_pipeline.py) waits for six requests
before writing a response. Three write schedules exercise coalesced and
fragmented data. Two hints precede the HEAD response with a 100-digit
length. A binary chunked response with a trailer follows. A 304, 204,
HEAD with transfer metadata and a closing fixed response complete the batch.
Separate cases test an 18-request run with a window of 16, an incomplete
trailer, a close before outstanding requests are answered and a status
line embedded inside a close-delimited payload.

The clients only pipeline GET and HEAD. They drain each batch before
issuing another. On a complete closing response they discard buffered
surplus and send unanswered safe requests serially on a fresh connection.
A truncated message aborts the command after the completed output prefix.
The pipeline command also allows one [bounded retry](RETRY.md) after
clean EOF before the first byte of a reply. A failed automatic retry
stops the command. See [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
and [§9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) on closing.

For a sequential exchange, buffered surplus after the last outstanding
message makes the connection ineligible for reuse. A socket that has bytes
queued outside the application buffer still requires idle monitoring.
The test suite samples TCP write schedules. Delivery to the parser can
be coalesced. [C#](../src/csharp/FixtureExchange.cs) ·
[Blood](../src/blood/exchange.blood) · [Dialect](../src/rattle/src/client.rs).

## Body length and field validity

An earlier dialect run accepted a 103 with Content-Length 0. The other
two direct implementations rejected it. A correct empty-body decision
cannot by itself establish validity of the fields. [RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6)
and [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1)
prohibit a sender from generating those framing fields on 1xx or 204.
Our ordinary-response clients choose strict rejection. The rule also
rejects concurrent length and transfer coding. Switching protocols and
successful CONNECT have separate handling. The rule says nothing about
whether a server reporting metadata on HEAD or 304 computed that metadata
from the correct representation.

[ReplyGuard.gap](../lean/ReplyGuard.lean) exhibits that distinction.
A generated six-cell table tests a status class and the number of distinct
framing field kinds after field parsing. [GuardIL.correct](../lean/GuardIL.lean)
matches the direct C# lookup against the declarative policy. Changing one
cell and rebuilding fails the proof. The row and column expressions,
classification and correct calls remain assumptions. The other targets
consume generated tables but lack compiled-code proofs for this guard.

[Ten direct cases](../tests/client/reply_errors.py) exercise prohibited fields,
invalid lengths, ambiguous framing, malformed chunk endings, a forbidden
trailer, a body exceeding the local allowance, 17 hints and an unexpected
101. In each case only the first complete response is committed.
The 16-hint positive control uses equal decimal length values. See
[the run](direct-responses.log) and [the compiler checks](direct-proof.log).

## Before the client reports failure

Consider a pair of pipelined requests. The first response contains
Content-Length 5. The next response starts with `HTTP/1.1 204 No Content`.
Pause after sending only `HTTP/` from that next response.

| Requests | First final status | Changed decision | Original payload | Changed payload |
|---|---|---|---|---|
| HEAD, GET | 200 | Select the latest method sent | empty | `HTTP/` |
| HEAD, GET | 200 | Compare the method with GET for the HEAD flag | empty | `HTTP/` |
| GET, GET | 304 | Compare status with 305 instead of 304 | empty | `HTTP/` |

All three .NET 11 controls published the five bytes **while the peer was
paused**. We read stdout before sending the rest of the line. Completion
then failed in the changed builds. Each original published an empty record
and preserved the 204. Blood and Rust compatibility builds with the first
change also published the five bytes and failed. Those two results were
checked after exit. These are deliberate local changes. The 304 fixture
isolates the recipient's framing rule, independent of whether a real
origin should send a conditional response for that request.

The [Go response tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/response_test.go#L265-L289)
retain chunked metadata on HEAD and [retain Content-Length on HTTP/1.1 HEAD](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/response_test.go#L320-L345).
[h11 tests the sender](https://github.com/python-hyper/h11/blob/db194cfc436a6f803cc5f0640029f5453d025f0e/h11/tests/test_connection.py#L1046-L1069)
by comparing metadata for GET and HEAD. Our receiver obligation follows
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3).
The next status line must remain intact even if the advertised length is
positive. A terminal error by itself is insufficient evidence.

### From request position to framing mode

1. [DispatchIL](../lean/DispatchIL.lean) recognizes the instructions at
   the send and receive call sites, the interpolated request write, HEAD
   argument, index initialization, connection restart and increment on
   successful completion. The [extractor](../verification/dispatch_path.py)
   checks that there are only two direct stores per counter and no
   address-taking of those slots. It rejects jumps into the interior of
   the straight-line fragments.
2. For any preceding requests, active window, later requests and classified
   event trace, assume there is a first unanswered method after dropping
   the independent count of finals. The compiled increment model reaches
   that position. The modeled sender selects that method and its one-based
   request number. The reader passes true exactly for HEAD. This covers a
   window starting at a nonzero offset and signed array bounds.
3. [ReaderIL](../lean/ReaderIL.lean) follows the ordinary response guard,
   the conditional branches computing the empty flag, and the use of that
   slot in the call to the compiled Policy.Select lookup. Given a valid
   HTTP status other than 101 and arrival at the selector with classified
   fields, the result agrees with the independent response role and
   framing policy. Unsolicited 101 is separately refused. The changed
   status constant yields fixed-length mode on a GET with a 304 and
   valid length, even though the policy table itself stayed correct.
4. [AnTT](../antt/src/Lib.antt) checks readerAfter for an arbitrary method
   classifier on identities after a completed prefix and any number of
   notices. A change retiring a request on a notice still satisfies
   conservation. It now breaks both noticeKeepsFront and readerAfter.

**Proof limits.** These are restricted interpretations of reflected code.
The model assumes sound metadata and extraction, stable arrays, correct
parameter capture, field storage across awaits, .NET formatting and normal
callback scheduling. In particular, it assumes a successful final callback
per completed response and no such callback on a notice. It does not
establish those conditions for every runtime path. Actual socket writes,
body delivery and publication remain live checks. The theorem concerns
the selector result before later capability and body checks.

### Reproduce the experiment

Build the direct targets and inspector as in [the direct guide](../src/README.md).
Use port 18093 exclusively. The five method patterns assign distinct
five-bit labels to all 32 slots over two windows. Any fixed reassignment
to another slot disagrees in some run. This does not enumerate all possible
request lists. Further runs close at five positions and require serial
recovery, checking the verb and request number on the new connection.

```sh
source env.sh
bash verification/prove.sh
python -m tests.client.dispatch_checks
python evidence/check-dispatch.py compat
bash evidence/check-antt.sh
```

[Compiled controls and socket observations](dispatch.log) ·
[Standalone AnTT run](dispatch-antt.log) · [Interactive replay, page 33](../walkthrough.html)
