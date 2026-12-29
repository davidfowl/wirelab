[Vigil](../README.md) / **The examples**

# The examples

## Which lesson does each model cover?

| Report lesson | Model | What the scenarios show |
| --- | --- | --- |
| 1. Multiple clocks | [clocks.vigil](../models/clocks.vigil) | A late server timer and a paused observer both break the end-to-end deadline by 400 ms. Two single-clock deadlines tell them apart. |
| 2. Several dimensions | [ninth.vigil](../models/ninth.vigil), [turns.vigil](../models/turns.vigil) | Every reply is correct and one client waits 111 ms outside. A busy client keeps the only worker while another is overtaken. |
| 3. Unspecified policy | every `policy` line | Places, budgets, who is evicted and how long a worker stays are named values. A scenario changes one and reruns. |
| 4. Keep-alive | [reuse.vigil](../models/reuse.vigil), [slow.vigil](../models/slow.vigil) | Three broken builds pass identical GETs. Each is caught by exactly one changed field or write boundary. Reversed eviction passes a count of survivors and fails on who survived. |
| 5. Ownership | [credit.vigil](../models/credit.vigil) | All upload credit is back while resident memory is over the ceiling. Gating on resident memory fixes that and refuses the next burst. |
| 6. Verification limits | [continue.vigil](../models/continue.vigil) | Neither side sends the next byte. With a client that gives up after a second, the exchange completes and still misses its deadline tenfold. |

[forever.vigil](../models/forever.vigil) has no end: three clients ask one worker again and again. With a line, everyone is served within 6 ms, for ever. Without one, a 4 ms loop serves two of them and never the third.

Two things came out of the tool that nobody put in. The first draft of the `100 Continue` client waited only for `100`, so a `408` left it waiting forever, and the check said so. In `turns.vigil`, limiting a worker to two requests per connection did not stop the overtaking: the busy connection handed the worker back and took it again before the waiting one ran. It needed the pool to serve waiters in arrival order (`fifo`).

## What does a correctness spec look like?

These four say what must be true, not how fast. Two are not about HTTP.

| Spec | The promise | What breaks it |
| --- | --- | --- |
| [shutdown.vigil](../models/shutdown.vigil) | When a server is told to stop, work in hand finishes if it can within the grace period, every other client is told, nothing new starts, and the listener returns within budget after any required joins | Cutting work short, starting late work, closing silently or skipping a required join. |
| [retry.vigil](../models/retry.vigil) | A request that changes something is done at most once, though its server may die at any moment | A client that hears nothing and sends it again. The shortest way: the work, the death, the timeout, the work again. It is safe once the server remembers what it has done. |
| [lease.vigil](../models/lease.vigil) | Only the holder of a lease writes | A 40 ms pause between checking the lease and writing, on a 20 ms lease. A store that checks a growing token refuses the late write. |
| [jobs.vigil](../models/jobs.vigil) | A job's effect is applied once | A worker slower than the visibility timeout: the queue hands its job to another worker and both finish it. A sink that remembers job ids applies it once. |

The shutdown spec, with stop at 10 ms and a 30 ms grace period:

```
  5ms  Conn(1)            mark started(1)                 a 20 ms request
  8ms  Conn(2)            mark started(2)                 a 100 ms request
 10ms  Shutdown(10)       mark stop_began
 15ms  Conn(3)            send down[3] <- "closing"       arrived after stop: told at once
 25ms  Client(1, 5, 20)   mark answered(1)                work in hand finished
 40ms  Shutdown(10)       stop Conn(2) in wait sleep, which held worker
 40ms  Shutdown(10)       send down[2] <- "closing"       could not finish: told, not dropped
 40ms  Shutdown(10)       mark stopped
```

Every one of these states its fix as a scenario that must hold and its mistake as one that must fail, so the spec cannot quietly stop checking either.
