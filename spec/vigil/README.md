[Specification guide](../README.md) / **WireLab's Vigil scenarios**

# What do our servers promise, in a form that runs?

[Vigil](../../vigil) is a language for specifications that run. This folder is WireLab's use of it: the scenarios written for our servers, the runs recorded from our builds, and the checks that hold one to the other. The tool, its library and its general examples are in [vigil](../../vigil), which is kept as a repository of its own would be and needs nothing from here.

| Here | What it is |
| --- | --- |
| `*.vigil` | Scenarios and proofs about our servers. The general ones, such as [shutdown](../../vigil/models/shutdown.vigil), [framing](../../vigil/models/framing.vigil) and [reuse](../../vigil/models/reuse.vigil), are Vigil's own examples and stay there. |
| [traces](traces) | Marks recorded from our builds, for `vigil judge` |
| [vectors](vectors) | What a function of a spec returns, for our servers' own tests |
| [check.py](check.py) | What each recording must show, and wrong recordings that must not pass |
| [check.sh](check.sh) | All of it. `scripts/ci/vigil.sh` builds the tool and then runs this. |

```sh
vigil/check.sh        # builds the tool and checks it
spec/vigil/check.sh   # our scenarios and recorded runs
```

A new scenario about our servers goes here. A fact about machines in general goes in `vigil/std`. [How to check a rule about waiting](../../CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) has the steps.

## How do we use it in WireLab?

Alongside the others. [Lean](../../lean) and [Rattle's contracts](../../evidence/NATIVE.md) prove a decision for every input. [TLC](../../tla) explores orders of events. Vigil is for rules about what happens while something waits, where the server's choices need a name, a value and a consequence. [CONTRIBUTING.md](../../CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) says how to add one and what it counts as, and it runs in [the fast checks](../../docs/guide.md#fast-checks-on-main).

| WireLab asks | In | Vigil scenario | Checked against a build? |
| --- | --- | --- | --- |
| When must a reader stop, on whose clock? | [SHUTDOWN.md](../SHUTDOWN.md), [reader_clock](../../tests/server/shutdown/reader_clock/README.md) | [clocks.vigil](../../vigil/models/clocks.vigil) | Yes: 27 recorded .NET trials |
| What is each client owed when a server stops? | [SHUTDOWN.md](../SHUTDOWN.md) | [shutdown.vigil](../../vigil/models/shutdown.vigil) | Yes: [five recorded stops each of C17, Blood, C# and Rattle](../../tests/server/shutdown/vigil/README.md), and five controls each. |
| Can B answer before A has a complete request head? | [C# buffered, projected and streaming handlers](../../tests/server/shutdown/handover/process.py) | [partial_handover.vigil](partial_handover.vigil) | On a one-slot overlap B answers the queued GET first. The client then completes its original head and A replies on the original socket. Ticks record order only. |
| Which generation answers a queued GET while an upload is in progress? | [C#, Blood and Rattle endpoint plans](../../tests/server/shutdown/handover/plans.py) | [plan_handover.vigil](plan_handover.vigil) | The replacement answers the queued socket, refuses an oversized upload before sending 100 and echoes a valid stream. The old plan finishes its buffered upload after stop and before drain. |
| When can a Blood generation publish readiness and take the first GET? | [Blood listener startup](../../src/blood/shutdown.blood) | [blood_start.vigil](blood_start.vigil) | Model only. Two workers and the guard must arrive before the startup cutoff. A pre-start stop or expiry leaves the queued GET with the host. |
| Which request survives when the listener fills up? | [CONNECTIONS.md](../CONNECTIONS.md), [first_accept](../../tests/server/admission/handover/window/first_accept/README.md) | [ninth.vigil](../../vigil/models/ninth.vigil), [slow.vigil](../../vigil/models/slow.vigil), [workload.vigil](../../vigil/models/workload.vigil) | Compared with two traced Blood runs |
| Can one arrival close two idle connections? Can an owner return after a handover? | [CONNECTIONS.md](../CONNECTIONS.md) | [refill.vigil](refill.vigil), [return_window.vigil](return_window.vigil) | Yes, [12 counts and 16 client timelines from native Blood builds](../../bench/blood/current_refill). |
| Did the listener fail or did a request fail? | [Shutdown reporting](../SHUTDOWN.md#did-the-listener-fail-or-did-a-request-fail) | [listener_outcomes.vigil](listener_outcomes.vigil) | [Seven C# listener calls](traces/listener_outcomes.trace) include a failed handler and a timer disposal failure after drain. |
| Can a listener drain after a handler failure? | [Native listener reporting](../SHUTDOWN.md#which-results-agree-across-the-native-listeners) | [native_listeners.vigil](native_listeners.vigil) | [C#, Blood and native Rattle](traces/native_listeners.trace) each report three results across bind failure, drain and grace expiry. |
| Can a replacement spend a stopped handler’s upload credit? | [SHUTDOWN.md](../SHUTDOWN.md#may-the-replacement-spend-a-stopped-handlers-upload-budget) | [generation_credit.vigil](generation_credit.vigil) | [16 C# restarts](traces/generation_credit.trace) check cancellation, EOF, refusal, health and refunds. [Repeat the run](../../tests/library/README.md#upload-credit-across-restarts). |
| How much body may a listener admit, and does the memory come back? | [CONNECTIONS.md](../CONNECTIONS.md#how-much-body-data-may-a-listener-admit) | [credit.vigil](../../vigil/models/credit.vigil), [body_credit.vigil](body_credit.vigil) | [128 C# upload waves](../../bench/deployment/footprint/credit/) check debits, 503 while held, health and full credit return. [Eight restarts](../../bench/deployment/footprint/credit/idle/) check the pause and resumed budget with [upload_idle.vigil](upload_idle.vigil). Process memory and weak references are separate measurements. |
| May another upload use the credit while a final write is pending? | [C# shared budget](../../tests/library/csharp/BodyBudgetChecks.cs) | [response_credit.vigil](response_credit.vigil) | [C# completion and cancellation](../../bench/deployment/footprint/idle/session/after_fields/vigil) on stock, a split loop and an early-release control. |
| Do all first reads wait before the first GET? | [C# task board](../../bench/deployment/footprint/board/park) | [park.vigil](park.vigil) | [48 cohorts](traces/park.trace) of 1,000 sockets each. The supervisor waits for the pending read count before releasing the driver. Ticks encode observation order. |
| When can the benchmark start its first GET? | [Listener backlog](../../bench/deployment/footprint/board/park/backlog/release/) | [dial_release.vigil](dial_release.vigil) | [54 groups](../../bench/deployment/footprint/board/park/backlog/release/trials.jsonl) from the Go driver. Permission and three seconds from dial start must both precede or coincide with release. This checks the driver clock only. |
| Does rearming an accept release the previous socket reference? | [C# after drain](../../bench/deployment/footprint/after_drain) | [previous_peer.vigil](previous_peer.vigil) | [Sixteen traces](traces/previous_peer.trace) from three heap snapshots per process. Stock restores admission but misses the reference target. |
| Can a server skip the drain after sending FIN? | [C# close probes](../../bench/deployment/footprint/after_drain/eof) | [drain_eof.vigil](drain_eof.vigil) | [Six sequences](../../bench/deployment/footprint/after_drain/eof/trials.jsonl) distinguish confirmed receive EOF from readiness. A mistaken skip fails the required drain. Ticks encode order. |
| Can a drain return an array while the read still owns it? | [C# listener and experiment](../../bench/deployment/footprint/board/drain) | [drain_window.vigil](drain_window.vigil) | [32 sequences](traces/drain_window.trace) cover both socket paths, EOF and cancellation. Ticks encode lease order. |
| Does a half-closed socket hold a discard buffer while waiting? | [C# discard loop](../../tests/server/drain_window/) | [discard_window.vigil](discard_window.vigil) | A full 8 KiB read and queued bytes permit another read on the same lease. The order check requires return before a fresh wait and after EOF or read cancellation. |
| Can a producer retry after a failed write? | [Response writers](../../tests/library/writer_retry) | [writer_retry.vigil](writer_retry.vigil) | Four traces each from [native Rattle](traces/writer_retry.trace), [Blood](traces/writer_retry_blood.trace) and [C#](traces/writer_retry_csharp.trace) check both retry orders, transport calls, completion, reuse and the original outcome. |
| Can another GET finish while a response waits for its reader? | [Writer pressure](../../tests/server/writer_pressure/README.md) | [writer_pressure.vigil](writer_pressure.vigil) | The [loopback driver](../../conformance/writer_pressure.py) checks ordered replies on resume or a strict prefix on expiry, then EOF and recovery. Queue samples bracket the independent GET. Ticks encode order only. |
| Can a reused probe finish 1,000 exchanges before a stalled writer expires? | [Native Rattle writer reuse](../../bench/rattle/writer_reuse/) | [writer_reuse.vigil](writer_reuse.vigil) | Connected to [native outcomes](../../bench/rattle/writer_reuse/). A sole worker misses `progress` in push mode or when a piece exceeds the holding budget. Recovery and drain still pass. Python checks bytes and times, Vigil judges order. |
| What happens when both blocked producers exit? | [Writer pressure](../../tests/server/writer_pressure/README.md) | [producer_exit.vigil](producer_exit.vigil) | The driver checks retry refusal for each writer, then two concurrent replacements after timeouts or an expired stop after cancellations. Marks record order only. |
| Does recovery leave any of the paused sockets open? | [Occupancy experiment](../../bench/occupancy/) | [occupancy_memory.vigil](occupancy_memory.vigil) | Connected to [two recordings](../../bench/occupancy/#what-memory-remains-after-refill). Zero or six paused readers, then eight replacements answering twice. Checks observation order, counts and surviving sockets. Memory and elapsed time are checked separately. |
| Can the first send finish without creating a writer? | [C# candidate](../../bench/csharp/lazy_send/) | [lazy_send.vigil](lazy_send.vigil) | Model only. One buffer, cancellation at entry, exact suffix delivery and one registration across two blocked retries. A report can arrive before the wait. |
| Which failures trigger an accept retry? | [C# slot handoff](../../bench/deployment/footprint/after_drain/handoff) | [accept_retry.vigil](accept_retry.vigil) | [Counters at drain](../../bench/deployment/footprint/after_drain/handoff/retry.trace) for a session setup failure, stock, scoped local and missing filter. The pre-accept case is model-only. |
| Does a readiness report require an idle buffer? | [C# idle waits](../../bench/deployment/footprint/idle/retry) | [idle_retry.vigil](idle_retry.vigil) | [Linux watch traces](traces/idle_retry.trace), [reload](traces/idle_retry_reload.trace) and [shared wait](traces/idle_retry_common.trace) for reuse, EOF and graceful stop. Stock misses the empty destination target in all three. |
| Did the reader need help to answer the next GET? | [TLC schedule on loopback](../../bench/deployment/footprint/idle/retry/race.py) | [idle_race.vigil](idle_race.vigil) | [Sixteen runs](traces/idle_race.trace) returned 200. Only the eight altered readers needed a second notification. [Two inductive checks](../../bench/deployment/footprint/idle/retry/model.md#what-about-repeated-notifications) cover any number of notifications in the model. |
| Did every client finish before the next unpaced wave? | [Three JIT connection groups](../../bench/deployment/footprint/idle/prompt/jit/) | [unpaced.vigil](unpaced.vigil) | [Release and completion times](../../bench/deployment/footprint/idle/prompt/jit/orders.py) from 54 cohorts of 96 waves. |
| Can a short wave miss its target because the previous one ran late? | [Driver clock and GC observations](../../bench/deployment/footprint/residency/pauses) | [pacing.vigil](pacing.vigil) | [Three driver traces](traces/pacing.trace) from the Native AOT trial. The [replay](../../bench/deployment/footprint/residency/pauses/pacing.py) checks all 1,140 adjacent pairs. |
| Where did the last wave get by its deadline? | [Dispatch, handler entry and reply checks](../../bench/deployment/footprint/residency/progress) | [wave_progress.vigil](wave_progress.vigil) | [Four measured waves](traces/wave_progress.trace) at both clock bounds. [Replay](../../bench/deployment/footprint/residency/progress/replay.py) checks all 1,152 waves at both bounds. |
| Does a client need to wait for the server to record its send return? | [Reply timing](../../bench/deployment/footprint/residency/reply) | [reply_progress.vigil](reply_progress.vigil) | [Paired GETs](traces/reply_progress.trace) include a client checking a reply first. [Replay](../../bench/deployment/footprint/residency/reply/replay.py) checks 2,554 endpoint judgments. |
| Where was the server when a task board GET ran late? | [Client and server marks](../../bench/deployment/footprint/board/marks) | [board_progress.vigil](../../vigil/models/board_progress.vigil) | [Replay](../../bench/deployment/footprint/board/marks/replay.py) judges 2,137 waiting GETs at both clock bounds. Two have different outcomes at those bounds. |
| Who sends the next byte? | [ContinuePipeline.md](../../tla/ContinuePipeline.md) | [continue.vigil](../../vigil/models/continue.vigil), [continue_order.vigil](continue_order.vigil) | [288 exchanges](continue/) on C#, Blood and native Rattle check the complete grant before content and the no-Expect controls. The worker and deadline rules remain model-only. |
| Where does a request end, and whose reply is this? | [FRAMING.md](../FRAMING.md), [PIPELINING.md](../PIPELINING.md), [REQUEST-END.md](../REQUEST-END.md) | [framing.vigil](../../vigil/models/framing.vigil), [reuse.vigil](../../vigil/models/reuse.vigil) | Framing: [every cut, in C#, Blood, Rattle and C17](../../tests/framing/marks/README.md). Reuse: [four schedules in C#, Blood and C17](../../tests/framing/reuse/README.md) and [native Rattle](../../src/rattle/README.md#checking-connection-reuse). |
| Who holds a worker while a client is slow to take a large reply? | [CONNECTIONS.md](../CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) | [pieces.vigil](../../vigil/models/pieces.vigil) | No |
| Can a larger reply allowance free one worker without enlarging upload credit? | [Native Rattle reply handling](../../src/rattle/src/lib.rs) | [reply_budget.vigil](reply_budget.vigil) | Model only. A subsequent 64 KiB chunk needs 65,545 bytes including framing. A push callback keeps the worker. A five-byte request still exceeds four bytes of credit. |
| Does a forced stop return credit before replacement? | [Repeated shutdown](../../tests/server/writer_pressure/mixed/#does-the-next-listener-get-the-upload-credit-back) | [mixed_stop.vigil](mixed_stop.vigil) | Sixteen expirations per library and a final drain. The judge checks balances, cancellation counts and socket retirement. The driver checks the one-to-two-second window. |
| Can two parked downloads leave four bytes of upload credit usable? | [Mixed workload](../../tests/server/writer_pressure/mixed/) | [mixed_replies.vigil](mixed_replies.vigil) | Blood, Rattle and C# traces check a 100 grant, a competing 503, completion and credit reuse before either download resumes. Byte balances are modeled. |
| How many waiting replies are ended to make room for new ones? | [CONNECTIONS.md](../CONNECTIONS.md#what-if-the-client-reads-slowly) | [make_room.vigil](make_room.vigil) | No. [A test](../../tests/library/slow_replies.py) brings eight replies at once to a full room in Blood and Rattle. |
| Who holds a worker while a handler takes a slow upload? | [CONNECTIONS.md](../CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) | [uploads.vigil](uploads.vigil) | No |
| Is a remembered socket timeout the real one? | [CONNECTIONS.md](../CONNECTIONS.md#who-waits-for-a-quiet-connection) | [timeouts.vigil](timeouts.vigil) | No |
| When does the memory of large messages go back? | [CONNECTIONS.md](../CONNECTIONS.md#does-returning-the-charge-return-the-memory) | [large_blocks.vigil](large_blocks.vigil) | No |
| Is the last worker available again? | [WORKER-RECOVERY.md](../WORKER-RECOVERY.md) | [crash.vigil](../../vigil/models/crash.vigil), [restart.vigil](../../vigil/models/restart.vigil) | No |
| When may a client say that a failed request was not sent? | [CLIENT-POOL.md](../CLIENT-POOL.md#is-it-safe-to-send-again) | [client_failure.vigil](client_failure.vigil) | No. [A test](../../tests/library/client_interrupt.py) compares the answer with what the peer received, in all five clients. |
| When may a client pool send a request a second time? | [CLIENT-POOL.md](../CLIENT-POOL.md#can-the-pool-send-it-again) | [client_again.vigil](client_again.vigil) | [Eight exchanges](traces/client_again.trace) of each of the five pools, with what the peer received. [The recorder](../../tests/library/client_again.py) also judges a fresh run. |
| When does an interrupted request give its pool place back? | [CLIENT-POOL.md](../CLIENT-POOL.md#what-if-a-request-is-interrupted) | [client_places.vigil](client_places.vigil) | No. [A test](../../tests/library/client_interrupt.py) interrupts all five clients at every byte of a reply. |
| Who holds the pool place while a caller takes a stream? | [CLIENT-POOL.md](../CLIENT-POOL.md#how-does-it-stream) | [client_streams.vigil](client_streams.vigil) | No. [A test](../../tests/library/client_pool.py) streams through all five pools. |
| Who writes to the client while a proxy streams both ways? | [PROXY.md](../PROXY.md#what-if-both-sides-write-at-once) | [proxy_writes.vigil](proxy_writes.vigil) | No. [A test](../../tests/library/proxy.py) sends interim replies during an upload through all three, and stops reading in the middle of one. |
| When does a proxy give the origin's place back if its client leaves? | [PROXY.md](../PROXY.md#what-if-one-side-leaves-or-is-slow) | [proxy_leaves.vigil](proxy_leaves.vigil) | No. [A test](../../tests/library/proxy.py) closes, resets and half-closes the client of all three, before and during the reply and in the queue. |
| Who closes the file that a reply is made from? | [CONNECTIONS.md](../CONNECTIONS.md#can-a-handler-reply-with-a-file) | [file_reply.vigil](file_reply.vigil) | No. [A test](../../tests/server/file_replies/checks.py) counts the open files of all three servers. |
| Can a caller that resumes a stream be missed? | [CLIENT-POOL.md](../CLIENT-POOL.md#how-does-it-stream) | [client_resume.vigil](client_resume.vigil) | No. The same test pauses and resumes both async pools. |
| Does one limit hold while a client tries several addresses, and is the one it dials the one it checked? | [CLIENT-CONNECT.md](../CLIENT-CONNECT.md) | [client_connect.vigil](client_connect.vigil) | No. [A test](../../tests/library/client_connect.py) runs the same cases on all three libraries and their pools. |
| When can a client send again? | [CLIENT-EOF.md](../CLIENT-EOF.md), [CLIENT-POOL.md](../CLIENT-POOL.md) | [retry.vigil](../../vigil/models/retry.vigil) | No |

The scenarios were written from [the 27 December report](../../docs/reports/2026-12-27/README.md), not derived from those pages line by line. The connection scenarios (`ninth`, `slow`, `credit`, `workload`) now carry the limits of [CONNECTIONS.md](../CONNECTIONS.md), or say why a number differs. The others still have round numbers in places. Bringing those into line, and recording marks from a build so that the last column says yes, is the work that makes this evidence about WireLab's servers and not only about the design.

## Are our recordings runs of their scenarios?

`vigil judge` can [replay a recording](../../vigil/docs/builds.md#is-a-recording-a-run-of-the-model-at-all): is there a run of the scenario that gives exactly these marks in this order? That asks more than the properties do. [check.py](check.py) holds the answers below.

| Scenario | Real runs that are runs of the scenario | Controls refused |
| --- | --- | --- |
| [reuse](../../vigil/models/reuse.vigil) | 25 of 25: C#, Blood, C17, Rattle and the control server's passing schedules | 3 of 3, each at the mark that betrays it |
| [framing](../../vigil/models/framing.vigil) | 448 of 448: every cut of C#, Blood, Rattle and C17 | 4 of 4 swapped replies |
| [shutdown](../../vigil/models/shutdown.vigil) | C17 5 of 5. Blood 5 of 5. Rattle 3 of 5. C# 0 of 5. | 20 of 20: a handler that never notices is never a run of it |

For framing this settles what the marks could not: `every_byte_accounted_for` and `each_request_seen_whole` hold on each matching run. Reuse has no property that the marks leave unanswered.

**Shutdown is where a scenario and two servers disagree.** The scenario ends the work in hand and then tells its client. C17 and Blood do that: the handler learns of expiry and its reply or the close follows. Rattle and C# close the connection themselves, and the handler notices in its own time. In two Rattle stops the client was told 196 and 653 µs before the handler noticed. In every C# stop the client was told 3.7 to 5.1 ms before, and the handler noticed 2.1 to 2.9 ms after the listener had returned. Every property still holds for all four, and no client was left waiting. What the scenario should say about a handler that outlives its client being told is open in [#419](https://github.com/davidfowl/wirelab/issues/419).

If a stamp may be written up to 1 ms after what it records, the two Rattle stops are runs too, and all five are. C# is unchanged at none: no tolerance of that size puts 3.7 ms out of order. The 1 ms is a round figure and not a measured one, so the table keeps the strict counts.

The replay also corrected the scenario. It had the server report `stopped` in the same step as ending the work, so no client could hear in between. Every recorded stop of C17, Blood and Rattle shows the client hearing first.

Only [reuse.trace](traces/reuse.trace) says what it observes in the file. The others are replayed by `check.py`, which adds the line, until #419 settles what `cut` means.

## What do the recorded runs look like?

A second trace holds a server we wrote to a whole scenario. [A host for the C17 listener](../../tests/server/shutdown/vigil/README.md) records the marks of [shutdown.vigil](../../vigil/models/shutdown.vigil) through the listener's public API, and a trace names the scenario whose policies it ran with.

```
trace "stop 1, wl_serve returned 1"
  from scenario 2 seed 0
  asked(1) 2620786932441
  started(1) 2620787399040
  ...
```

```
$ ../../vigil/bin/vigil judge ../../vigil/models/shutdown.vigil traces/shutdown_c17.trace --unit ns
ok   stop 1, wl_serve returned 1: no violations observed (4 of 5 properties judged)
     gone_in_time, at most 2s
       model: 1 waits; median 1s, p90 1s, p99 1s, longest 1s
       trace: 1 waits; median 1050.6ms, p90 1050.6ms, p99 1050.6ms, longest 1050.6ms
     not judged, reads the model's own state: workers_return
ok   control, handler ignores cancellation 1, wl_serve returned 1: violates gone_in_time (as recorded) (4 of 5 properties judged)
```

The first line shows how much the trace can establish. Here four properties use recorded marks. Only the model can inspect the worker pool. A trace with no observable property reports `no properties judged`. The `ok` prefix says the observed violations matched the expectation.

In all five stops the request in hand got its 200, the one that could not finish was cut at the end of the grace period and its client told, the late client was refused, and nobody was left waiting. The listener reported 1,050 ms after stop with a 1,000 ms grace, each time. That is inside the 1,000 ms allowance of [SHUTDOWN.md](../SHUTDOWN.md) and outside the model's own figure of exactly the grace period, which is why the allowance is now a named policy. [The same host exists for Blood and C#](../../tests/server/shutdown/vigil/README.md), and their stops meet the scenario too, returning 1 to 8 ms after the grace period. Two things are not shown: that no worker was left behind, which is the pool property `judge` cannot ask, and that nothing started after stop under schedules other than this one.

A third holds servers to a scenario that is about bytes. [This driver](../../tests/framing/marks/README.md) sends the two requests of [framing.vigil](../../vigil/models/framing.vigil) to our C#, Blood, Rattle and C17 servers, cut at each of the 112 places. `judge` asks for the order of the replies, both of them, and an empty buffer. The two properties that read the model's variables are not judged. The driver covers what they and the client's `assert` say by comparing the method, target and body that each handler saw.
