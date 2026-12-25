# Can a healthy response last longer than 30 seconds?

Yes, with a longer write budget. A successful flush does **not** buy another 30 seconds. The [live examples](../examples/live) set one budget for the listener and optionally bound the number of events per response. The default stays at 30 seconds.

A subscriber can receive every numbered event and still have an incomplete HTTP message. Try the [original 33-second observation](../bench/live#the-failing-case). All three listeners later reported `Drained`. None sent the last chunk on the original connection.

## Which clock decides?

| Question | Decision |
| --- | --- |
| How long can this response occupy a slot? | The absolute write budget starts in the server write phase. Producer delays, transport writes and the last chunk consume it. |
| Is the reader keeping up? | Observe event delivery and outstanding bytes separately. Progress never resets the budget. These hosts have no independent rolling idle timer for this stream. |
| What happens on graceful shutdown? | Wake cooperative producers. Let them finish within the remaining write budget and shutdown grace. Cancel outstanding work when either expires. |
| When is reuse possible? | Only after the response has an unambiguous end, while the connection remains eligible for persistence. An interrupted response ends the connection. |

Time limits are local service decisions. [RFC 9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) defines the ending. With no trailers the examples send `0\r\n\r\n`. EOF after an ordinary data chunk is [incomplete under §8](https://www.rfc-editor.org/rfc/rfc9112#section-8). A client must consume the complete response before [reusing the connection under §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3).

### One tick makes a difference

Suppose the server completes three events at ticks 9, 19 and 29. Its budget is 30 ticks. With a monotonic clock the local rule accepts a last chunk completed at tick 29. A last write that reaches tick 30 is already too late. Testing the gap since the last event would also accept tick 31. That rule would let a regular producer hold the slot indefinitely.

```text
server clock    0        9         19        29 30 31           40
                |--------E----------E---------E--|--L------------|
30 ticks                                         ^ expired
40 ticks                                            ^ in time
40, stop at 28 with grace 3                         ^ too late
```

The check uses server observations. An already transmitted byte can reach the peer later, even after cancellation. A failed final write cannot be taken as evidence of exactly which bytes reached the peer. This is why the test reads the wire separately.

## Choose a policy for the application

For finite subscriptions, choose a count that leaves room for the last chunk, I/O and scheduling. The first event is immediate. At a 100 ms period, 316 events require at least 315 waits, or 31.5 seconds. The sample returns after event 315 without another wait. With 45 seconds configured there is nominally 13.5 seconds left for other work. A slow reader can still exceed it.

For an open subscription, omit the count and set an explicit lifetime. A cooperative stop can end it early and cleanly. Reaching the hard deadline can truncate it. Applications needing continuous service should arrange a clean end before expiry and define how a subscriber resumes. The sample restarts numbering on every request and offers no durable replay.

| Host | Configured by the example | Where to follow the write budget |
| --- | --- | --- |
| [.NET 11](../examples/live/csharp/Program.cs) | `ServerOptions.WriteTimeout` | [ResponseDeadline and the asynchronous body writer](../src/csharp/HttpResponseBody.cs) check elapsed time around writes. |
| [Blood](../examples/live/blood/main.blood) | `write_timeout_ms` | [Application dispatch](../src/blood/application.blood) passes the deadline through production and final flush. |
| [Native Rattle](../src/rattle/examples/live.rs) | `write_timeout` | [Output](../src/rattle/src/lib.rs) carries the write budget, including the last chunk. |

These examples use normal final responses. Grace assumes handlers cooperate with stop and transport cancellation works. A timer cannot preempt arbitrary application code. The listener setting also applies to other replies on that listener. A longer budget increases the time an unresponsive peer can keep a slot.

## What the checks establish

Run from the root after [toolchain setup](../README.md) and [building the examples](../examples/live).

```sh
source env.sh
lean lean/LiveResponses.lean
python tla/check-live-responses.py
python -m unittest bench.live.test_stream bench.live.test_deadline bench.live.test_options
python -m bench.live.lifetime --quick csharp blood rattle
python -m bench.live.lifetime csharp blood rattle
```

[Lean](../lean/LiveResponses.lean) defines completion independently over every prefix of nonnegative event gaps and a required final gap. `accepts_iff` proves that subtracting elapsed ticks from a single balance implements this predicate for any finite list. `noRenewal` rules out recovering from an expired prefix. The cutoff is the earlier of write expiry and stop plus grace. This proves the arithmetic given monotonic samples and successful writes. It does not establish that every native path takes the right samples.

[LiveResponses.tla](../tla/LiveResponses.tla) separates the producer from the reader. Two replies are admitted, each with one output slot. One peer has stopped reading with a full slot. The other can receive up to three events. The lifetime is four ticks and optional stop grace is two. Clock advance, terminal consumption and cancellation cleanup have weak fairness. No producer or ordinary reader is assumed to beat the deadline.

TLC explored 493 distinct states at depth 15. It checked deadline compliance, absence of false completion, safe reuse, eventual release and deadlock. The [checker](../tla/check-live-responses.py) also requires reachable successes and expiries. Two changes must fail.

| Deliberate mistake | Shortest trace seen | Wire check |
| --- | --- | --- |
| Turn cancellation into a last chunk | Stop, tick twice, cancel stalled writer | Read the interrupted prefix after grace and reject a last chunk. |
| Permit reuse before the terminal write | Finish in the initial state | Require the exact last chunk before sending the next POST on that connection. |

The bounded model assumes the stalled slot stays full. It abstracts TCP and scheduling. Its reuse check concerns eligibility, and the client replay checks one ordered exchange. Neither proves arbitrary pipelining or a wall-clock latency bound. See [measured outcomes and limitations](../bench/live#longer-subscriptions).
