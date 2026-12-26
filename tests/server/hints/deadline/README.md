# Does the final response inherit the 103 deadline?

A client pipelines two GETs. The first response starts with a 103 and
has three ticks to finish. The callback consumes one tick. If generation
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
selects the model's clock rule. Review each range before refreshing its
digest. This manual mapping does not establish native execution, clock
accuracy or equivalence of the complete writers. The model charges work
after the clock choice. In Rattle this can represent time in a streaming
producer after the head, so the same decision does not imply the same
wire prefix as the .NET replay.

[Deadline.tla](Deadline.tla) bounds the run to two GETs, one 103, a FIFO
proxy in each direction and generation costs 1, 2 or 3. Relay and receive
steps can interleave with the callback. Messages are atomic and only
callback and generation steps advance time. The successor has a fresh
budget. The proxy forwards EOF and the client consumes it. No real network,
retries, partial writes or proxy timeouts are modeled.

TLC found 129 distinct states with unrestricted forwarding and 81 with
both requests buffered before the hint. Both shared-clock runs passed
deadline, actor order, successor, exact terminal sequence, deadlock and
progress checks. Every work step advances a finite schedule. Weak fairness
of their union excludes indefinite idling. Removing it lets stuttering
violate progress.

With both requests buffered and the clock reset, TLC violates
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
committing the final head. The runner builds the original and two temporary variants. The first
starts a new deadline just before final response preparation. The table
shows the modeled schedule and this first control.

| Generation ticks | Shared clock | Reset control |
|---|---|---|
| 1 | 103, 200, 200 | 103, 200, 200 |
| 2 | 103, timeout | 103, 200, 200 |
| 3 | 103, timeout | 103, timeout |

A second control resets the clock immediately after flushing the hint,
before the callback. This escapes all three modeled schedules because
the flush takes no time. In an extra .NET schedule the same one-second
delay moves from the callback to the flush. Only then does this second
control change the cost-two outcome. The original and first control
still give the outcomes above.

Timeout requires one handler, one response timeout and no final bytes.
Success requires both handlers and two completed exchanges. At entry
to the second handler the stream must already contain the complete hint
and first final response, with no other bytes. The probe also
checks the flushed hint, complete bytes apart from the date value, and
the exception while the token is still live. The borrowed stream records
output and dispatch. It does not exercise a real proxy or TCP close.
