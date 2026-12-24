# Which requests may be sent again?

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
recommends retrying unanswered pipelined requests. After a failed
connection it forbids pipelining immediately on the replacement connection.
[RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2)
distinguishes idempotence from knowledge that a request was never applied
and recommends against automatically retrying a failed automatic retry.

[Go's transport tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport_test.go#L3800-L3883)
vary how many bytes were written, the error, method and ability to rewind.
[Its retry decision](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L823-L865)
also considers whether a connection was fresh. Our command allows a
single retry even on the first connection when its narrow conditions
hold. A lack of response bytes cannot tell us whether the server executed
the request.

## Local contract

Only the pipeline command issues a batch of up to 16 bodyless GET and
HEAD requests. The queue identifies each by position, even if methods
repeat. After a complete closing response, retire its request. After
a clean EOF **before the first byte** of a response, retain its request.
In both cases abandon the connection, preserve completed output and start
the unanswered suffix serially on a fresh connection. Remain serial for
the rest of this invocation.

A partial status line, an interim followed by EOF, a truncated framed
body, a client timeout, a reset or a write failure ends the operation.
This deliberately conservative policy avoids replaying after a partial
response or an ambiguous write. A close-delimited body uses EOF as its
normal terminator. The extra probe only occurs at a new response boundary.
Uploads, handoffs, sequential exchange and streaming download do not
acquire this retry behavior.

## The shorter window

| Connection | What the client sends | What returns | Largest request ID sent before reconnect |
|---|---|---|---|
| A | 1, 2, 3, 4 | Complete 1, then EOF | 4 |
| B | 2 | Complete 2 with close | 4 |
| C | 3 | EOF before status | 4 |

ID 3 has already been sent on A and C. Stop with the first two completed
responses. Replacing 4 with 2 after B would admit a third send of 3.
The clients store an exclusive end using their respective index bases.
They retain the maximum across losses. A new ID beyond this end still
has its own retry available.

## What is verified

* [RetryIL](../lean/RetryIL.lean) evaluates the two actual C# Release
  methods in [RetryWindow](../src/csharp/RetryWindow.cs) with a
  restricted unsigned instruction interpreter. It proves equivalence
  to membership in the union of earlier issued prefixes and proves a
  shorter later window cannot forget a previously covered identity.
* [RetryPlan](../lean/RetryPlan.lean) connects the range of unanswered
  identities to [Outstanding](../lean/Outstanding.lean)'s count of
  completed final replies. Under serial recovery, a later complete
  closing reply has no outstanding suffix. The theorem bounds permission
  to retry each identity to one across an arbitrary window history.
  [Proof output](retry-plan.log).
* [AnTT](../antt/src/Lib.antt) proves the two-window union rule on unary
  counts. [A mutation](retry-antt.log) discards an older end and fails.
* [Loopback](../tests/client/retry_checks.py) covers all four nonempty suffixes of a
  mixed batch, repeated losses, both explicit and silent close, fresh
  IDs beyond the original 16 and EOF at each of 86 incomplete nonempty
  prefixes of a 103 followed by a fixed response. [Results](retry-live.log)
  and [related regressions](retry-regression.log) include native Blood,
  .NET 11 and rustc compatibility execution. The short waits sample
  whether another request was issued while the first reply was withheld.

The proof assumes correct issuance and retirement counts, serial fallback,
and classification of the loss. It does not prove the async caller,
socket observations, output writes, or program-level refinement for
Blood and Rattle. A client can limit its own transmissions while still
being unable to guarantee exactly-once application execution.

From the project root after building the three targets, with port 18093
free, run the following. The compiled control builds a separate C# binary
that forgets the original window. [The proof run](retry-proof.log)
checks the binary and replays the four-request scenario on loopback.

```sh
source env.sh
bash verification/prove.sh
bash evidence/check-antt.sh
python -m tests.client.retry_checks
python -m tests.client.client_pipeline
python -m tests.client.reply_errors
```
