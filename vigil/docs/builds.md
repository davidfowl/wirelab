[Vigil](../README.md) / **Holding a real build to a scenario**

# Holding a real build to a scenario

## Can it judge a run recorded elsewhere?

Yes. `judge` applies a model's `deadline`, `fair`, `leads` and `order` properties to marks from any source, and any `always` or `finally` that reads only marks. A property that reads the model's own state, such as a pool, cannot be asked of a recorded run. `judge` lists it as not judged. A trace file is plain text.

```
trace "trial 2, held: observer"
  expect violates observed_on_time, seen_soon
  armed(1) 296939381262371
  cancelled(1) 296941789207549
  seen(1) 296942243592655
```

```
$ bin/vigil judge models/clocks.vigil traces/reader_clock.trace --unit ns
ok   trial 2, held: observer: violates observed_on_time, seen_soon (as recorded)
       seen_soon: cancelled(1) at 2407.9ms → seen(1) must take at most 300.0ms; it took 454.4ms
ok   trial 3, held: server: violates observed_on_time, server_on_time (as recorded)
       server_on_time: armed(1) at 0.0ms → cancelled(1) must take at most 2450.0ms; it took 2822.6ms
```

[traces/reader_clock.trace](../traces/reader_clock.trace) holds three timestamps from each of 27 recorded .NET trials in WireLab. The three deadlines in [clocks.vigil](../models/clocks.vigil) give the expected verdict on all of them: nine clean, nine with the observer held, nine with the server timer held. The model's two lag scenarios violate the same pairs.

A second trace holds a server we wrote to a whole scenario. [A host for the C17 listener](../../tests/server/shutdown/vigil/README.md) records the marks of [shutdown.vigil](../models/shutdown.vigil) through the listener's public API, and a trace names the scenario whose policies it ran with.

```
trace "stop 1, wl_serve returned 1"
  from scenario 2 seed 0
  asked(1) 2620786932441
  started(1) 2620787399040
  ...
```

```
$ bin/vigil judge models/shutdown.vigil traces/shutdown_c17.trace --unit ns
ok   stop 1, wl_serve returned 1: no violations observed (3 of 4 properties judged)
     gone_in_time, at most 2s
       model: 1 waits; median 1s, p90 1s, p99 1s, longest 1s
       trace: 1 waits; median 1050.6ms, p90 1050.6ms, p99 1050.6ms, longest 1050.6ms
     not judged, reads the model's own state: workers_return
ok   control, handler ignores cancellation 1, wl_serve returned 1: violates gone_in_time (as recorded) (3 of 4 properties judged)
```

The first line shows how much the trace can establish. Here three properties use recorded marks. Only the model can inspect the worker pool. A trace with no observable property reports `no properties judged`. The `ok` prefix says the observed violations matched the expectation.

In all five stops the request in hand got its 200, the one that could not finish was cut at the end of the grace period and its client told, the late client was refused, and nobody was left waiting. The listener reported 1,050 ms after stop with a 1,000 ms grace, each time. That is inside the 1,000 ms allowance of [SHUTDOWN.md](../../spec/SHUTDOWN.md) and outside the model's own figure of exactly the grace period, which is why the allowance is now a named policy. [The same host exists for Blood and C#](../../tests/server/shutdown/vigil/README.md), and their stops meet the scenario too, returning 1 to 8 ms after the grace period. Two things are not shown: that no worker was left behind, which is the pool property `judge` cannot ask, and that nothing started after stop under schedules other than this one.

A third holds servers to a scenario that is about bytes. [This driver](../../tests/framing/marks/README.md) sends the two requests of [framing.vigil](../models/framing.vigil) to our C#, Blood, Rattle and C17 servers, cut at each of the 112 places. `judge` asks for the order of the replies, both of them, and an empty buffer. The two properties that read the model's variables are not judged. The driver covers what they and the client's `assert` say by comparing the method, target and body that each handler saw.

## How do we use it in WireLab?

Alongside the others. [Lean](../../lean) and [Rattle's contracts](../../evidence/NATIVE.md) prove a decision for every input. [TLC](../../tla) explores orders of events. Vigil is for rules about what happens while something waits, where the server's choices need a name, a value and a consequence. [CONTRIBUTING.md](../../CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) says how to add one and what it counts as, and it runs in [the fast checks](../../docs/guide.md#fast-checks-on-main).

| WireLab asks | In | Vigil scenario | Checked against a build? |
| --- | --- | --- | --- |
| When must a reader stop, on whose clock? | [SHUTDOWN.md](../../spec/SHUTDOWN.md), [reader_clock](../../tests/server/shutdown/reader_clock/README.md) | [clocks.vigil](../models/clocks.vigil) | Yes: 27 recorded .NET trials |
| What is each client owed when a server stops? | [SHUTDOWN.md](../../spec/SHUTDOWN.md) | [shutdown.vigil](../models/shutdown.vigil) | Yes: [five recorded stops each of C17, Blood, C# and Rattle](../../tests/server/shutdown/vigil/README.md), and five controls each. |
| Who takes the next event if a C handler blocks? | [C17 listener](../../src/c/core/listener.c) | [c17_watch.vigil](../models/c17_watch.vigil) | Model checked with two workers. A [separate socket test](../../src/c/tests/watch.py) checks reply order with seven of eight handlers blocked. No timing trace. |
| Which request survives when the listener fills up? | [CONNECTIONS.md](../../spec/CONNECTIONS.md), [first_accept](../../tests/server/admission/handover/window/first_accept/README.md) | [ninth.vigil](../models/ninth.vigil), [slow.vigil](../models/slow.vigil), [workload.vigil](../models/workload.vigil) | Compared with two traced Blood runs |
| Can one arrival close two idle connections? Can an owner return after a handover? | [CONNECTIONS.md](../../spec/CONNECTIONS.md) | [refill.vigil](../models/refill.vigil), [return_window.vigil](../models/return_window.vigil) | Yes, [12 counts and 16 client timelines from native Blood builds](../../bench/blood/current_refill/). |
| How much body may a listener admit, and does the memory come back? | [CONNECTIONS.md](../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) | [credit.vigil](../models/credit.vigil) | No |
| May another upload use the credit while a final write is pending? | [C# shared budget](../../tests/library/csharp/BodyBudgetChecks.cs) | [response_credit.vigil](../models/response_credit.vigil) | [C# completion and cancellation](../../bench/deployment/footprint/idle/session/after_fields/vigil/) on stock, a split loop and an early-release control. |
| Does rearming an accept release the previous socket reference? | [C# after drain](../../bench/deployment/footprint/after_drain/) | [previous_peer.vigil](../models/previous_peer.vigil) | [Sixteen traces](../traces/previous_peer.trace) from three heap snapshots per process. Stock restores admission but misses the reference target. |
| Can a server skip the drain after sending FIN? | [C# close probes](../../bench/deployment/footprint/after_drain/eof/) | [drain_eof.vigil](../models/drain_eof.vigil) | [Six sequences](../../bench/deployment/footprint/after_drain/eof/trials.jsonl) distinguish confirmed receive EOF from readiness. A mistaken skip fails the required drain. Ticks encode order. |
| Can a producer retry after a failed write? | [Response writers](../../tests/library/writer_retry/) | [writer_retry.vigil](../models/writer_retry.vigil) | Four traces each from [native Rattle](../traces/writer_retry.trace), [Blood](../traces/writer_retry_blood.trace) and [C#](../traces/writer_retry_csharp.trace) check both retry orders, transport calls, completion, reuse and the original outcome. |
| Which failures trigger an accept retry? | [C# slot handoff](../../bench/deployment/footprint/after_drain/handoff/) | [accept_retry.vigil](../models/accept_retry.vigil) | [Counters at drain](../../bench/deployment/footprint/after_drain/handoff/retry.trace) for a session setup failure, stock, scoped local and missing filter. The pre-accept case is model-only. |
| Does a readiness report require an idle buffer? | [C# idle waits](../../bench/deployment/footprint/idle/retry/) | [idle_retry.vigil](../models/idle_retry.vigil) | [Linux watch traces](../traces/idle_retry.trace), [reload](../traces/idle_retry_reload.trace) and [shared wait](../traces/idle_retry_common.trace) for reuse, EOF and graceful stop. Stock misses the empty destination target in all three. |
| Did the reader need help to answer the next GET? | [TLC schedule on loopback](../../bench/deployment/footprint/idle/retry/race.py) | [idle_race.vigil](../models/idle_race.vigil) | [Sixteen runs](../traces/idle_race.trace) returned 200. Only the eight altered readers needed a second notification. [Two inductive checks](../../bench/deployment/footprint/idle/retry/model.md#what-about-repeated-notifications) cover any number of notifications in the model. |
| Can a short wave miss its target because the previous one ran late? | [Driver clock and GC observations](../../bench/deployment/footprint/residency/pauses/) | [pacing.vigil](../models/pacing.vigil) | [Three driver traces](../traces/pacing.trace) from the Native AOT trial. The [replay](../../bench/deployment/footprint/residency/pauses/pacing.py) checks all 1,140 adjacent pairs. |
| Where did the last wave get by its deadline? | [Dispatch, handler entry and reply checks](../../bench/deployment/footprint/residency/progress/) | [wave_progress.vigil](../models/wave_progress.vigil) | [Four measured waves](../traces/wave_progress.trace) at both clock bounds. [Replay](../../bench/deployment/footprint/residency/progress/replay.py) checks all 1,152 waves at both bounds. |
| Does a client need to wait for the server to record its send return? | [Reply timing](../../bench/deployment/footprint/residency/reply/) | [reply_progress.vigil](../models/reply_progress.vigil) | [Paired GETs](../traces/reply_progress.trace) include a client checking a reply first. [Replay](../../bench/deployment/footprint/residency/reply/replay.py) checks 2,554 endpoint judgments. |
| Where was the server when a task board GET ran late? | [Client and server marks](../../bench/deployment/footprint/board/marks/) | [board_progress.vigil](../models/board_progress.vigil) | [Replay](../../bench/deployment/footprint/board/marks/replay.py) judges 2,137 waiting GETs at both clock bounds. Two have different outcomes at those bounds. |
| Who sends the next byte? | [ContinuePipeline.md](../../tla/ContinuePipeline.md) | [continue.vigil](../models/continue.vigil) | No |
| Where does a request end, and whose reply is this? | [FRAMING.md](../../spec/FRAMING.md), [PIPELINING.md](../../spec/PIPELINING.md), [REQUEST-END.md](../../spec/REQUEST-END.md) | [framing.vigil](../models/framing.vigil), [reuse.vigil](../models/reuse.vigil) | Framing: [every cut, in C#, Blood, Rattle and C17](../../tests/framing/marks/README.md). Reuse: [four schedules in C#, Blood and C17](../../tests/framing/reuse/README.md) and [native Rattle](../../src/rattle/README.md#checking-connection-reuse). |
| Who holds a worker while a client is slow to take a large reply? | [CONNECTIONS.md](../../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) | [pieces.vigil](../models/pieces.vigil) | No |
| Who holds a worker while a handler takes a slow upload? | [CONNECTIONS.md](../../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) | [uploads.vigil](../models/uploads.vigil) | No |
| Is a remembered socket timeout the real one? | [CONNECTIONS.md](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) | [timeouts.vigil](../models/timeouts.vigil) | No |
| When does the memory of large messages go back? | [CONNECTIONS.md](../../spec/CONNECTIONS.md#does-returning-the-charge-return-the-memory) | [large_blocks.vigil](../models/large_blocks.vigil) | No |
| Is the last worker available again? | [WORKER-RECOVERY.md](../../spec/WORKER-RECOVERY.md) | [crash.vigil](../models/crash.vigil), [restart.vigil](../models/restart.vigil) | No |
| When can a client send again? | [CLIENT-EOF.md](../../spec/CLIENT-EOF.md), [CLIENT-POOL.md](../../spec/CLIENT-POOL.md) | [retry.vigil](../models/retry.vigil) | No |

The scenarios were written from [the 27 December report](../../docs/reports/2026-12-27/README.md), not derived from those pages line by line. The connection scenarios (`ninth`, `slow`, `credit`, `workload`) now carry the limits of [CONNECTIONS.md](../../spec/CONNECTIONS.md), or say why a number differs. The others still have round numbers in places. Bringing those into line, and recording marks from a build so that the last column says yes, is the work that makes this evidence about WireLab's servers and not only about the design.
