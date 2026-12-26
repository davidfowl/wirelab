# When may the next GET use a fresh connection?

[Issue #253](https://github.com/davidfowl/wirelab/issues/253) uses a local
one-call policy. A single caller has fully verified the previous response.
No request is outstanding. [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2)
governs response association and [§9.3.1](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.1)
covers retry after closure. This experiment forgoes even a retry of an
idempotent GET so a second submission cannot hide the first failure.

| Observation before submission | Decision |
|---|---|
| Quiet transport | Submit once on the existing connection |
| Prior clean close or an idle EOF | Discard and connect once. Submit only if connected |
| Unexpected data or observation error | Stop without submitting |

In [GetSession.GetAsync](../../../../examples/client/reuse/GetSession.cs),
`markedClosed` means that the previous exchange explicitly announced
`Connection: close` and the caller already dropped its transport after
clean retirement. An unusable connection still present at entry is an
error. Otherwise `IdleEndAsync` samples readiness and, when readable,
peeks one byte. Only a successful zero-byte result indicates idle EOF.

The boundary is the call to [ClientConnection.SendAsync](../../../../src/csharp/ClientConnection.cs).
Its internal check for unread bytes occurs after that boundary, even when
the request has not reached a socket. A failure there also ends the attempt.

## Why a verified reply count is insufficient

[Lean](Renew.lean) checks the possible observation, connection and outcome
classes. It bounds calls and replacements by one each and excludes a
connection attempt after submission. Two histories look identical to the
caller when EOF arrives with zero response bytes. The server may have
processed the GET or never received it. Appending a successful retry to
the first history gives one verified reply for two server completions.

Run from the repository root with Lean 4.19.0 and the pinned TLC 2.19 jar.

```sh
source env.sh
python -B -m tests.server.admission.renew.model
```

[TLC](Renew.tla) checks one logical GET and at most one fresh connection.
It explores 35 states with the policy. Even so, the trace
`Quiet → Fin → Submit → EOF` loses the GET. A quiet sample says nothing
about a later close. Here EOF represents observing the closure after
invocation, possibly before any write.

The control reconnects on EOF after submission if it has seen no response
byte and has not yet reconnected. Requiring a verified reply to have a
server completion still passes in 64 states. The following trace violates
both the processing bound and, after verification, the stronger requirement
that a verified reply correspond to exactly one server completion.

```text
Quiet → Submit → Process → Fin → EOF → Connect → Submit → Process → FirstByte → Verify
```

[The driver](run.py) checks the previous reply before offering the next
path. The source mapping is manual. A submission can be lost, processed once,
or fail. A first response byte is distinct from complete verification.
The model abstracts the stream, timing, partial writes and socket errors.
It assumes exclusive use, no retries below the caller and no more than one
server execution per submission. No fairness or progress guarantee is
assumed. These checks cannot establish delivery or native behavior.
