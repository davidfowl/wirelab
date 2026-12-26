# Does the final response inherit the 103 deadline?

A client pipelines two GETs. The first response starts with a 103 and
has three ticks to finish. One tick goes to the hint write, its flush or the callback. If generation
takes another two ticks, the first final write is already too late.
Renewing the deadline at the end of the callback would let the server
send both finals and enter the second handler.

The [shared write budget](../../../../spec/EARLY-HINTS.md) is local policy.
[RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2) keeps the
103 associated with the first request until its final response.
[RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) covers
persistence.

From the repository root, with Java, the pinned TLC jar and .NET SDK installed, run

```sh
source env.sh
python -m tests.server.hints.deadline.run
```

[The runner](run.py) checks the jar digest and uses one TLC worker.
Set `TLC_JAR` to override the default path in the sibling scratch directory.

## From source to a model counterexample

[Rattle](../../../../src/rattle/src/lib.rs) saves the budget after the last
hint and passes it to the output helper for normal and refused responses.
[The source check](rattle.py) recognizes the carry and the
[documented reset control](../../../../evidence/check-rattle-hints.py).
It pins four source ranges, rejects bypassing the normal handoff and
selects carry or renewal after the callback in the model. The two earlier
renewals are additional .NET controls. Review each range before refreshing its
digest. This manual mapping does not establish native execution, clock
accuracy or equivalence of the complete writers. The model charges work
after the clock choice. In Rattle this can represent time in a streaming
producer after the head, so the same decision does not imply the same
wire prefix as the .NET replay.

[Deadline.tla](Deadline.tla) bounds the run to two GETs, one 103, a FIFO
proxy in each direction and generation costs 1, 2 or 3. Relay and receive
steps can interleave with the callback. Messages are atomic. Exactly one of the three
early steps advances time by one tick before generation. The successor has a fresh
budget. The proxy forwards EOF and the client consumes it. No real network,
retries, partial writes or proxy timeouts are modeled.

TLC found 387 distinct states with unrestricted forwarding and 243 with
both requests buffered before the hint. Both shared-clock runs passed
deadline, actor order, successor, exact terminal sequence, deadlock and
progress checks. Every work step advances a finite schedule. Weak fairness
of their union excludes indefinite idling. Removing it lets stuttering
violate progress.

With both requests buffered and a reset after the charged step, TLC violates
`NoLateWrite` at elapsed 3, origin 1. The runner checks this action sequence
and takes the generation cost from the failing state.

```text
Pipeline → ForwardRequest → ForwardRequest → WriteHint → FlushHint
         → Callback → Generate → WriteFinal
```

## Runtime regression

[The probe](Program.cs.in) supplies both requests on an in-memory stream
to the public .NET server. One tick is one second on a manual clock with
timer callbacks held. The response writer generates the body before
committing the final head. The runner builds the original and three
temporary variants. Each variant renews the deadline at a different
point. The write-delay schedule yields during the first write and
charges its tick before appending the hint bytes. All schedules require
one tick elapsed at entry to the final body generator.

At generation cost two, only a reset that discards the early tick lets
both GETs complete. Each cell gives the outcome observed in .NET and
checked against TLC. Timeout leaves just the 103. Completion sends
103, 200, 200.

| Clock policy | Delay in write | Delay in flush | Delay in callback |
|---|---|---|---|
| Shared | Timeout | Timeout | Timeout |
| Renew after write | Complete | Timeout | Timeout |
| Renew after flush | Complete | Complete | Timeout |
| Renew after callback | Complete | Complete | Complete |

The reset immediately before the flush escaped the earlier schedules
in revision `344672e`. Charging the write exposes it. TLC checks each
altered pair separately so one counterexample cannot hide another.
The runner checks elapsed time and clock origin at each early stage
of all six counterexamples. At generation cost one every run completes.
At cost three every run times out, for 36 runtime observations in total.

Timeout requires one handler, one response timeout and no final bytes.
Success requires both handlers and two completed exchanges. At entry
to the second handler the stream must already contain the complete hint
and first final response, with no other bytes. The probe also
checks the flushed hint, complete bytes apart from the date value, and
the exception while the token is still live. The borrowed stream records
output and dispatch. It does not exercise a real proxy or TCP close.
