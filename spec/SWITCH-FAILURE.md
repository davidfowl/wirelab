# Was the switch refused, interrupted or too late?

Consider a CONNECT request with a valid authority and port. The client writes the whole request, then reads the four bytes `HTTP`. The next read reports a connection reset.

Can the application conclude the proxy refused the tunnel? **No.** The response ended before we even saw a status code. Retiring the connection was correct, but we lost information if the API reported a protocol rejection.

## Three ways to get the same close

| What happened | What we used to report | What the caller can observe now |
|---|---|---|
| Reset after `HTTP` | Rattle returned InvalidData | ConnectionReset, one transport drop |
| Complete 403 followed by a failing close | Blood returned the close error | Refused with the cleanup diagnostic, one close attempt |
| Complete 200 at the deadline | Blood handed out a live tunnel | Timeout and one close attempt |

We reproduced each on a native build using a controlled transport. No real proxy or packet timing was involved. A close attempt alone would have missed the first two defects. A status-only test would have missed the third.

[RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) covers incomplete messages. [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) puts a successful CONNECT boundary immediately after the response head. [RFC 9110 §7.8](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) requires agreement on the upgraded protocol. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) leaves the duration of timeouts to the implementation. The exact clock boundary and how to report simultaneous errors are project policy.

## The 19-byte counterexample

```text
HTTP/1.1 200 OK\r\n\r\n
|------- 19 bytes -----|
```

A Blood test clock starts at zero and charges one millisecond per byte fetched. The scripted transport can finish a read after it started within budget. With a single read the parser sees identical bytes in these three runs.

| Deadline | Last read completes | Expected result |
|---:|---:|---|
| 20 ms | 19 ms | Transfer the reader |
| 19 ms | 19 ms | Retire at equality |
| 18 ms | 19 ms | Retire after expiry |

The original code checked the time before starting the read. We added a check before releasing a successful switch to its new owner. If the same read also fetched three opaque bytes, the sample is at 22 ms. With one-byte reads those extra bytes stay in the transport and the sample is at 19 ms. Segmentation preserves the protocol boundary. It can change when the client reaches it.

```mermaid
sequenceDiagram
    participant App
    participant HTTP
    participant Peer
    App->>HTTP: Open a tunnel
    HTTP->>Peer: CONNECT origin.test:443
    Peer-->>HTTP: Complete 200 and optional opaque bytes
    HTTP->>HTTP: Check authorization, cancellation and time
    alt Still eligible
        HTTP-->>App: Transfer stream with unread prefix
        App->>Peer: Dispose when finished
    else Deadline reached
        HTTP->>Peer: Attempt close once
        HTTP-->>App: Timeout
    end
```

## What each implementation guarantees

* [Blood](../src/blood/client_handoff.blood) consumes the descriptor on an attempted switch. Local validation can return the original connection. A transport error keeps precedence over an automatic close failure. In that case the secondary error is discarded. On a protocol refusal the **public pattern changed** from `.Refused` to `.Refused(cleanup)`. The optional I/O error records a failed close. Explicit protocol disposal still reports its own result. [Updated example](../examples/client#taking-ownership-in-blood).
* [Native Rattle](../src/rattle/src/phase.rs) now keeps the read error kind across a parser that returns an optional result. A reset is distinct from a syntax error. An expired phase still takes precedence. [Ordinary request heads, batches](../src/rattle/src/connection.rs) and [switch requests](../src/rattle/src/client_handoff.rs) share a write loop that charges interruptions, short writes and flush to one budget. The read phase has a separate budget. The test transport detects a repeated drop. Drop cannot return a close error.
* [.NET 11](RETIREMENT.md) checks cancellation before claiming the protocol stream. The adapter injects an additional failure during disposal, checks the original exception by identity and checks the separate diagnostic. Caller cancellation can still race the ownership claim.

The common observer names a complete 403 outcome `refused`. This fixture has only valid response prefixes. The libraries need not distinguish every malformed head from every negative HTTP status to pass. Neither a release count nor a timeout proves a kernel resource was reclaimed.

## What escaped which check?

1. [The portable observer](../conformance#fail-a-client-switch) checks 874 schedules per client. It detects lost error classes, extra reads, wrong bytes and incorrect release counts. The reset and cleanup cases replay [TLC counterexamples](../tla#retirement-and-handoff). Removing the Primary invariant lets both model changes through.
2. We changed only the final Blood comparison from `>=` to `>`. **All 874 schedules still passed.** The [clock experiment](../evidence/check-switch-deadline.py) caught the change at byte 19. The normal build passed 48 additional cases covering both operations, optional 103, optional read-ahead, two widths and three time boundaries.
3. [Lean](../lean/SwitchDeadline.lean) composes the protocol gate, unread suffix and elapsed intervals. Its second theorem shows how ignoring the last interval can release the correct bytes too late. [The Blood bridge](../lean/BloodSwitchClock.lean) checks the comparison extracted from all three compiler specializations against the elapsed-time rule. For the mutation Lean proves that equality is accepted. The [extractor](../verification/blood_switch_clock.py) checks a local instruction pattern. It trusts slot meanings, clock monotonicity, arithmetic without wrap and the compiler after this stage.
4. The [Rattle contract](../src/rattle/clock/src/lib.rt) specifies saturating subtraction. [Fifteen local checks](../src/rattle/checks/handoff.rs) exercise late writes, late flushes, flush failures, zero writes and late reads on CONNECT, Upgrade and an ordinary GET. Neither the contract nor the timing tests verify all I/O loops or guarantee real-time completion.

[Reproduce the native checks](../tests/library#client-switch-failures) and [inspect the measurement window](../bench/SWITCHES.md).
