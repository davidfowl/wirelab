# Does the final response inherit the 103 deadline?

A client pipelines two GETs. The first response starts with a 103 and
has three ticks to finish. Suppose writing the hint takes one tick,
flushing it takes another and generating the final body takes two.
At tick four, the correct wire image contains only the 103.
A server that renews the clock after the flush would still send
both finals and enter the second handler.

| Event | Elapsed | Time left on shared clock | Time left if renewed after flush |
|---|---:|---:|---:|
| Start 103 | 0 | 3 | 3 |
| Finish hint write | 1 | 2 | 2 |
| Finish flush | 2 | 1 | 3 |
| Return from callback | 2 | 1 | 3 |
| Finish generating the first final | 4 | Expired | 1 |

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

[Deadline.tla](Deadline.tla) bounds each run to two GETs, one 103 and a
FIFO proxy in each direction. Each of one or two early steps costs a
tick. Generation takes 1–3 ticks for one delay and 0–3 for two. The
zero-cost control finishes one tick before expiry. The three-delay case
would expire before generation and is outside this model.

Relay and receive steps can interleave with the callback. Messages are
atomic. The proxy forwards EOF and the client consumes it. The model
checks when the second handler may run and assumes its reply is immediate.
It omits network timing, retries, partial writes and proxy timeouts.

TLC found 882 distinct states with unrestricted forwarding and 546 with
both requests buffered before the hint. Both shared-clock runs passed
deadline, actor order, successor, exact terminal sequence, deadlock and
progress checks. Every work step advances a finite schedule. Weak fairness
of their union excludes indefinite idling. Removing it lets stuttering
violate progress.

For the example above TLC violates `NoLateWrite` at elapsed 4, origin 2.
The runner checks this action sequence, both clock values at all three
early stages and the generation cost from the failing state.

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
charges its tick before appending the hint bytes. A separate table in
the probe checks elapsed time after each stage, including schedules
with the same total time spent at different stages.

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
With a single delay, at generation cost one every run completes.
At cost three every run times out. That gives six late writes across
the original 36 runtime observations.

## When two delays add up

At generation cost zero every run completes. At cost three every run
times out. The table shows which **other** generation costs allow the
first final to start late, with the second request then dispatched.

| Clock policy | Write + flush | Write + callback | Flush + callback |
|---|---|---|---|
| Shared | None | None | None |
| Renew after write | 1 | 1 | None |
| Renew after flush | 1 and 2 | 1 | 1 |
| Renew after callback | 1 and 2 | 1 and 2 | 1 and 2 |

A reset discarding one tick masks expiry at elapsed three. Discarding
two masks it at elapsed four as well. Treating both resets as equivalent
would miss four counterexamples. TLC runs each expected violation alone
and checks the remaining costs together for that schedule. The runner
then compares the observed .NET output against the on-time cases and
the exact set of late writes witnessed by TLC.

The paired delays add 48 observations and 12 late writes. Across all
84 observations the shared clock had no late writes. The three altered
builds allowed 3, 6 and 9 respectively after a write, flush or callback
reset. These are controlled changes to temporary copies of the library.

Timeout requires one handler, one response timeout and no final bytes.
Success requires both handlers and two completed exchanges. At entry
to the second handler the stream must already contain the complete hint
and first final response, with no other bytes. The probe also
checks the flushed hint, complete bytes apart from the date value, and
the exception while the token is still live. The borrowed stream records
output and dispatch. It does not exercise a real proxy or TCP close.
