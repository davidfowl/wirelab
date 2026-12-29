# Who can still run when the listener stops?

A client sends two requests in one write. The server begins streaming the first response. An operator asks the server to stop. The client sees the last chunk, then EOF. Did the second handler run?

**Both answers fit those bytes.** In a [temporary C# build](../evidence/check-shutdown.py) we removed two checks. The second handler ran once. Its write failed on a canceled connection, so the peer saw exactly the same response as before. An application could already have updated a record.

```mermaid
sequenceDiagram
    participant C as Client
    participant S as HTTP server
    participant A as Application
    C->>S: GET /stream and GET /next
    S->>A: Dispatch /stream
    S-->>C: 200 and first chunk
    Note over S: Stop admission and start one grace period
    A-->>S: Finish the current response
    S-->>C: Last data chunk, zero chunk and FIN
    Note over S,A: Count /next calls independently of socket output
```

## May a handler outlive its connection?

**Yes, if the host says who still owns its work.** This is a local
lifecycle contract. HTTP/1.1 cannot tell a client whether a callback
returned. A closed socket gives the client no assurance that retrying
an operation with side effects is safe.

On expiry, revoke the unfinished exchange's right to send a reply.
The handler may still need to unwind. Retain its data and charge any
outstanding leases until their owners finish, even across a restart
([upload credit](#may-the-replacement-spend-a-stopped-handlers-upload-budget)).
An application requiring all callbacks to finish before disposing shared
state needs a joining listener or its own completion barrier.

Choose both lifecycle policies **before** recording a stop. They are independent
of the grace period and the deadline for reporting the listener result.

| [Scenario](../vigil/models/shutdown.vigil) | `independent_close` | `join_handlers` | What the application can rely on |
| --- | --- | --- | --- |
| 2 · C17 and 5 · Blood | false | true | The cancelled handler returns before this close path tells the client. |
| 3 · Native Rattle | true | true | The listener can interrupt the socket first. It waits for the handler before returning. |
| 4 · C# asynchronous handler | true | false | The listener can return while the cancelled callback is still unwinding. |

`cut` records the application side noticing cancellation. `told` records
the client observing a refusal, a close or a non-200 reply in this test.
`stopped` records listener return. Only the model marks the cancelled
handler's actual return as `returned`.

Blood uses `watch_expiry` for a separate polling task. Its `watch_cut`
can come **after EOF**. The [listener](../src/blood/shutdown.blood)
signals expiry and cancels the task scope. Cancellation can wake the
handler before the watcher polls. The [test host](../tests/server/shutdown/vigil/blood/host.blood)
now checks the handler's own acknowledgement at listener return. The
watcher's timestamp alone cannot establish that fact.

One C# recording ends with `told(2) → stopped → cut(2)`. The same order
would violate a joining listener's contract. The [replay checks](vigil/check.py)
try both contracts against the same bytes. The `skip_join` mutant also
tests the smaller interval between noticing cancellation and returning.
Neither the model nor the recordings establish a bound on arbitrary
application cleanup. A synchronous callback can still block shutdown.

## Did the listener fail or did a request fail?

A handler throws. The client receives 500. The operator stops the server
and it drains. That gives one `ExchangeOutcome.ApplicationFailed` and one
`ListenerOutcome.Drained`. Conversely, binding an occupied port fails
before there is a request to count.

Our [C# rule](../src/csharp/ServerMetrics.cs) for [#10](https://github.com/davidfowl/wirelab/issues/10)
counts the result of the outer listener task once, after cleanup. During
[handover](../src/csharp/Server.cs) the inner drain can finish before
the host timer is disposed. If disposal then fails, only the listener
failure counts. A stop already requested at handover entry returns
`Drained` without starting workers. These are local operational decisions.

The [public API check](../tests/library/csharp/ListenerStopChecks.cs)
shares one set of counters across seven invocations. Two bind failures,
one immediate stop, three drains and one disposal failure produce seven
listener results. Only three requests ran. Counting the inner drain as
well failed the handover check in a temporary build.

```sh
dotnet build tests/library/csharp -c Release
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll listener-stop > listener.trace
vigil/bin/vigil check spec/vigil/listener_outcomes.vigil
vigil/bin/vigil judge spec/vigil/listener_outcomes.vigil listener.trace --unit ms
```

The [Vigil scenario](vigil/listener_outcomes.vigil) checks the order and
values of seven [recorded observations](vigil/traces/listener_outcomes.trace)
from a single driver. Each mark lists drains, immediate cancellations,
listener failures and handler failures. Ticks indicate order only. Changing
the failure category, counting a nested stop or publishing a drain before
cleanup breaks the check. Separately the [restart test](../tests/library/csharp/GenerationCreditChecks.cs)
checks one listener timeout per wave of eight cancelled handlers across
16 waves, then a clean drain. These checks leave simultaneous counter
reads and arbitrary cancellation races open. [Requests that arrive as the
stop is given](../tests/server/shutdown/vigil/#what-if-a-request-and-the-stop-collide)
and [requests that end as the grace period
does](../tests/server/shutdown/vigil/#what-if-the-grace-period-runs-out-just-then)
have checks of their own.

### Which results agree across the native listeners?

[Blood](../src/blood/README.md#did-the-listener-finish) and
[native Rattle](../src/rattle/README.md#did-the-listener-finish)
let the host observe a listener result independently of request outcomes.
One terminal callback follows a failed startup or a completed graceful
serve. A successful bind alone has no result. Reader and writer failures
remain exchange outcomes. A process killed before it returns cannot
deliver the callback.

The [C# adapter](../tests/library/csharp/ListenerOutcomes.cs) reads public
counters and the graceful listener task separately. It can attribute each
change to a request because the driver waits for its report before sending
the next request. At expiry it also waits for the handler to observe
cancellation. The listener task can finish before the handler resumes.

| [Driver action](../tests/library/outcomes.py) | Request observation | Listener result |
| --- | --- | --- |
| Keep the port occupied through startup | No request | One failure |
| Return an invalid response, serve a second GET, stop | One application failure and one completion | One drain |
| Hold a handler across a 300 ms grace period | One cancellation and EOF | One timeout |

Each row starts a fresh process. The adapters compare the counters with
the public result. The driver checks the request reports and their totals
and records the three listener counts followed by the relevant request
count (none, application failures or cancellations). The [Vigil scenario](vigil/native_listeners.vigil)
checks the three observations in order. Its ticks order the driver.
It cannot establish clock accuracy or the order of callbacks inside
a worker. The ordinary listener APIs differ. Blood has a `Stopped`
result and Rattle's ordinary serving loop has no stop signal.

After building the three [library adapters](../tests/library/README.md) and Vigil, run

```sh
python -u -m tests.library.outcomes --listener-trace ".NET 11" Blood "Native Rattle" > native.trace
vigil/bin/vigil check spec/vigil/native_listeners.vigil
vigil/bin/vigil judge spec/vigil/native_listeners.vigil native.trace --unit ms
```

## When is a listener ready?

Suppose a server binds its port, starts one worker and fails to start the second. The kernel can already complete a TCP handshake. A client might still wait forever for an HTTP response if the first worker is blocked in `accept` and its owner waits for it to exit. RFC 9112 does not define worker creation. Our local rule for a fallible worker pool is **start all the workers before any can accept**.

| Observation | Conclusion | Still unknown |
| --- | --- | --- |
| The port is listening | The OS can queue connections | Whether the whole pool started |
| Startup fails and a worker enters `accept` | A partial pool started serving | Whether any handler ran |
| The library returns a launch error | Its caller regained control | Whether teardown depended on host exit |
| While the host stays alive, only the caller task remains and another socket can listen on the same port | Workers retired and the listener was released in that trial | Whether the same holds for other failure mechanisms |

In [Rattle](../src/rattle/src/shutdown.rs) all workers are children. The caller keeps the deadlines of quiet connections and, in graceful mode, of the shutdown. It holds a mutex across launch. Each child reads the flag once and releases the mutex before doing any work. If a launch fails, the caller unlocks with the flag still false **before joining**. Reversing those two operations makes every earlier child wait for the caller while the caller waits for them.

### Does the calling thread count as a worker?

For the public listeners, no. With one worker configured, the [ordinary
listener](../src/rattle/src/lib.rs) starts one child and the caller manages
waiting connections. The [graceful listener](../src/rattle/src/shutdown.rs)
also starts one child and its caller monitors shutdown. The separate
[protocol fixture](../src/rattle/src/fixture_server.rs) still counts the
caller as a worker. It uses the earlier convention called `legacy` in the models.

[Lean](../lean/Pressure.lean) checks all three roles for any positive
worker count. The success theorem specifies the number of launches and
the caller's role independently of the modeled launch loop. With the
ordinary listener changed back to one fewer child, the theorem fails.
After any prefix of successful launches followed by failure, the model
unlocks false and joins exactly those children before reporting the
error. This assumes mutual exclusion and runnable children.

[TLC](../tla/Startup.tla) checked competing callback orders with one to
eight workers and weak fairness on finite startup steps. It generated
55,305 states, 14,242 distinct, depth 24. The controls show what each
rule contributes.

| Change | First failure | If the relevant rule is removed |
|---|---|---|
| Give the ordinary caller a worker slot | `Roles` at one configured worker and zero children | Passes in 10,436 distinct states |
| Let a worker in before publication | `Ready` | |
| Return before joining every child | `Joined` | Passes in 25,610 distinct states |
| Join while holding the gate after the second launch fails | Deadlock with one child | |

Neither model proves OS task retirement or file descriptor cleanup.
[The live test](../tests/library/README.md#when-a-worker-cannot-start)
checks those separately on Linux.

### Who owns a queued GET if C# startup fails?

A host lends a listening socket with one GET already queued. Slot 0
registers. Slot 1 fails. Returning the error while slot 0 is accepting
would let the failed generation compete with its replacement. Waiting
for slot 0 without first telling it to stop can strand the caller.

The [C# listener](../src/csharp/Server.cs) makes one decision for the
whole pool. Each slot registers synchronously and waits before its first
accept. The launcher checks for a faulted task after each call and creates
the aggregate wait before giving permission to accept.

| Outcome before permission | Required behavior on a borrowed socket |
|---|---|
| Invocation, setup or aggregate creation fails | Release earlier workers with a refusal, wait for them to exit, return the original error |
| Stop completes before permission and setup succeeds | Enter no accepts. Ordinary mode reports cancellation. Graceful mode drains within its grace period or reports expiry |
| Stop and a setup error both occur | Preserve the setup error after cleanup |

All three outcomes leave the queued request available to the next owner.
After permission, stop can race an outstanding accept. The ordinary
[handover rules](ACTIVATION.md) apply then. These obligations assume
the runtime can resume waiting workers and execute cleanup.

[Held-worker tests](../tests/server/shutdown/slot_start/) distinguish
a worker that happens to finish from a caller that waits for it.
[Lean](../tests/server/shutdown/slot_start/Gate.lean) checks the failure
trace for any pool size. [TLC](../tests/server/shutdown/slot_start/Startup.tla)
checks interleavings before publication for up to three slots.

### What if permitting workers takes several steps?

A worker responsible for waking the next group must finish that duty
before it can leave on stop. [A two-slot model](../tests/server/shutdown/slot_start/front/model/)
shows the first worker exiting on cancellation with the second still
waiting for permission. The [compiled control](../tests/server/shutdown/slot_start/front/Wave.cs.in)
checks that the second decision is present and has the right value when
the first worker exits. Waiting only for zero accepts misses this error.

The shipping C# launcher signals one shared decision. The [grouped
experiment](../tests/server/shutdown/slot_start/front/) did not consistently
reduce the first reply delay. The observer measures permission, handler
entry, transport write and client read separately. The first handler may
run while the launcher is still signalling, and the full response can reach
the client before the server resumes from the write.

### How long can startup delay a queued request?

For a borrowed C# listener, measure from the listener call to the
complete front reply and to the last handler entry on the **same**
launch. Keep client send time separate. A small first-reply median
alone can hide slow progress for the other requests. Neither clock
can waive registration, cancellation, rollback or drain requirements.

The [local repeated-start screen](../tests/server/shutdown/slot_start/front/budget/)
uses 3 ms for the front reply and 10 ms for last entry together
on at least half of starts. It also limits the slower clock at p95,
p99 and maximum. The first two runs failed the memory check. Two
[follow-up runs](../tests/server/shutdown/slot_start/front/budget/accounting/)
passed both timing and the strict .NET peak check. Accept the ordinary
128-slot JIT gate for this exercise. No deployment deadline or memory
ceiling follows from these measurements.

### What does joining a thread actually guarantee?

During a native run we saw three workers launch before a fourth stack reservation failed. Two workers called `exit(0)`. Then the host entered `exit_group(1)` before we observed the third worker's exit. Explicit joins still allowed that ordering. Rattle's [join implementation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/lang/rust/thread.rt#L65-L78) waits for [thread-local cleanup](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/thread/ending.rt#L24-L32). Its [scoped callback](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/thread/scoped.rt#L275-L296) signals completion before returning to the runtime. In our model `Exit` ends the callback. Linux can still be retiring the task.

The [native check](../tests/library/rattle_startup.py) keeps the host alive at the error boundary and waits for the OS task list to shrink to the caller. It also checks each worker's exit call before allowing the process to finish. Denying the second stack replays the shortest TLC deadlock schedule. The [six-host check](../tests/library/startup.py) covers a different failure, an occupied address, in C#, Blood and Rattle. It does not establish a worker launch guarantee for the C# async slots or Blood fork tree.

### Can a Blood listener accept with a missing worker?

A supervisor has a GET queued on a listening socket. It lends a duplicate to a process with two request workers. Both enter, but the task that watches the connections has yet to run. Should the host send traffic to this generation?

With [`Shutdown.with_startup`](../src/blood/shutdown.blood), **all three tasks must enter first**. The default `Shutdown.new` still reports listener setup. This is a host policy outside RFC 9112 §§9.3 and 9.6.

| First decision | What the host observes | Who can take the GET? |
| --- | --- | --- |
| Last arrival samples the clock before the deadline and wins the decision | `wait_bound()` succeeds | This generation may accept |
| Deadline reached while waiting | Startup fails with `ETIMEDOUT` | The supervisor can give its queued socket to a replacement |
| Stop, preparation or observed scope cancellation wins during startup | Startup fails with `EAGAIN` | Same as expiry |

One monotonic deadline starts after socket setup. Every worker leaf and the guard signals entry once. Only the last arrival can publish success. A single atomic decision prevents a late arrival from reversing failure. A waiter can expire the attempt even if the runtime [runs a fork inline](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/tasks.blood#L1987) before the coordinator gets to wait. The clock sample and the atomic decision are separate operations. Scheduling can delay publication after the sample.

On failure the three readiness, preparation and drain waits return false. The generation skips poll registration and accepts nothing. The serving call still joins its tasks before releasing its descriptor. The supervisor must keep its own descriptor open to preserve the queue.

**What if the OS refuses a thread?** The [Linux startup check](../tests/server/shutdown/blood_start/)
observed two paths on a borrowed listener. A refusal at host launch gave
an invalid-input error. A refusal after the outer task was launched
led to startup expiry. Neither path entered accept. The failed process
let go of its listener before exit and a replacement served the queued
GET without asking the client to reconnect.

**What remains unknown?** Blood 0.0.19 exposes [no recoverable task creation error](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/tasks.blood#L453-L480) on this fork. Entry says nothing about successful poll registration, dedicated OS threads or continued service. The deadline requires a runnable observer. A stalled runtime can delay both notification and join.

The [Vigil model](vigil/blood_start.vigil) explores two workers, a guard, one queued GET and a four-tick deadline. It treats the last clock check and decision as one step. Six schedules include a tie at expiry. The checks reject dropping the guard, allowing the tie, reversing failure and taking the GET after failure. This is a bounded model without a recorded runtime trace.

The [native check](../tests/server/shutdown/blood_start/check.py) queues a GET before launch. In a temporary build it holds the guard or one worker before entry, then checks the queue at failure and after join. A replacement must serve the very same connection. Lowering the required arrivals by one makes the test see a false ready signal. Run both checks from the repository root.

```sh
scripts/ci/vigil.sh
python -u -m tests.server.shutdown.blood_start.check
```

## Where the RFC ends

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) orders pipelined responses. [Section 9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) requires closure after sending a close option and prohibits processing subsequent requests on that connection. [Sections 7.1 and 8](https://www.rfc-editor.org/rfc/rfc9112#section-8) distinguish complete chunked output from a truncated message. A process shutdown signal, request admission point and grace duration are host choices.

We serialize exchanges on a connection. A request crosses the shutdown gate after validation of its whole head and before reserving bytes or sending 100 Continue. An admitted request can still fail the resource check or its ordinary phase deadline. The host starts **one** grace period for all connections. No arrival, progress event or phase transition restarts it.

| At the gate | During grace | At expiry |
|---|---|---|
| Listening, idle, partial head | Close the listener and retire waiting slots. | No handler may start for these requests. |
| Sent 100 Continue | Accept the promised body and permit its handler. | Cancel an incomplete read. |
| Handler awaiting a result | Allow completion. Include `Connection: close` when selecting the final head during drain. | Cancel the wait. |
| Committed response | Preserve the existing framing and allow writes to finish. | Cancel pending output. Never add a success marker after a failed write. |
| Buffered successor | Leave it unprocessed even when a complete request is in memory. | Zero dispatches. |

The [C# listener](../src/csharp/Server.cs) registers cancellation while reading each head. It removes the callback before the final admission check. A concurrent stop either wins that check or permits the current exchange to finish. The session loop checks again before reading a successor. [Serialization](../src/csharp/Application.cs) samples the stop flag before preparing a new final head. A stop racing after that sample can leave the original head on the wire. The client must handle closure even without an explicit close field.

The [Blood listener](../src/blood/shutdown.blood) checks the stop flag before reservation. Stop wakes tasks blocked on accept or an incomplete head. The coordinator starts the grace clock when it observes the request, closes the listener and acknowledges draining. Expiry cancels the worker scope. The [native Rattle listener](../src/rattle/src/shutdown.rs) uses the same lock for stop and admission. A stop closes [quiet connections](CONNECTIONS.md#who-waits-for-a-quiet-connection) at once and does not start a request that still waits for a worker. It duplicates socket handles so a different thread can interrupt I/O without taking ownership from the worker. A private listener is shut down for reading. A [supervisor-owned listener](ACTIVATION.md) gives up the child's descriptor and leaves the host's copy alone. In both, workers wait for an event outside the lock, and the last event sends them all home.

[Optional Rattle preparation](ACTIVATION.md#preparing-an-inherited-rattle-listener)
only closes the accept gate. The old generation must count sockets from
successful accept through publication before deciding it can retire.
Its separate deadline bounds head admission. Grace still starts at
actual stop, and cancellation still occurs at grace expiry.

**Do idle acceptors count against grace?** The Rattle monitor used to time all workers until the last one retired. A worker waiting in a 10 ms readiness poll could consume a 1 ms grace with no connections left. The opposite error was possible too. A late worker could leave before the monitor looked at the clock. The revised monitor checks occupied slots under the stop lock. Retiring a slot at or beyond the deadline records expiry under that same lock. No slot can be admitted once stop has won it. The enclosing scope still joins every worker before returning.

[Lean](../lean/ListenerDrain.lean) checks an independent requirement over arbitrary finite retirement histories. Every peer present at stop must retire strictly before grace expires. Empty cleanup events leave the recorded expiry unchanged. The proof assumes closed admission, one retirement per occupied slot, serialized observations under the lock and a monotone clock. It does not prove thread termination or the lock implementation.

The public result describes **connection slots**. A normal drain can include an ordinary request error. A timeout requests cancellation and waits for slots to exit. A synchronous callback can prevent exit. A handler ignoring cancellation can continue application work after its connection closes. A closed socket cannot undo side effects. The shorter [TCP teardown budget](TEARDOWN.md) runs after FIN and also observes the shared deadline.

### Why can a drained listener still wait for grace?

An idle peer sees EOF when the server sends FIN. The peer can leave its
own write side open. After the short [TCP teardown budget](TEARDOWN.md),
the server can release that connection without hearing from the peer.
**After retiring the last quiet connection during stop, recheck active
work before waiting again.** No client action or later timer should be
necessary to report an already drained listener.

The [Rattle keeper](../src/rattle/src/room.rs) can itself retire that last
connection. It returns to the monitor once on the transition to zero
occupied seats. The monitor still checks worker slots and the original
deadline. Returning every time the seats are empty would spin while an
admitted handler is waiting. The [paired test and model](../tests/server/shutdown/quiet/)
distinguish these cases. This is a local progress rule, separate from
whether a given retirement was on time.

### May the replacement spend a stopped handler's upload budget?

Only after that handler finishes. A C# host can pass the same listening
socket and [request body budget](../src/csharp/RequestBodyBudget.cs) to the
next listener. At grace expiry, closing a connection frees a connection
slot. An asynchronous handler that ignored cancellation can still read
its request. The [reservation](../src/csharp/ServerApplication.cs) waits
for that task before returning its bytes.

With every byte reserved, the replacement must still serve a bodyless
GET. A new buffered upload gets 503 before any 100 Continue. Once the
old handlers finish, the replacement can admit the entire next wave.
[The restart check](../tests/library/README.md#upload-credit-across-restarts)
holds the handlers at each boundary. A callback that never returns can
hold its charge indefinitely. Giving the replacement a separate budget
would let the two generations together exceed the intended limit.

### Who owns an upload while it changes hands?

A worker takes a waiting connection out of the room before registering
it in its own slot. In the opposite direction the slot can be cleared
before the connection is parked again. Both tables may be empty even
when a request still has a byte to receive.

**An admitted exchange keeps its place throughout both transfers.**
After admission closes, the [native Rattle monitor](../src/rattle/src/shutdown.rs)
checks the room's open count under the stop lock and requires every
worker slot to be empty before concluding that work has ended. The
[room](../src/rattle/src/room.rs) counts the connection from admission
through final release. A handoff neither increments nor decrements it.
This also covers the final release after a worker drops its slot.
A worker polling without a connection contributes nothing. The grace
period and the rules for cancellation at expiry are unchanged.

[An exact schedule, a bounded model and a Lean proof](../tests/server/shutdown/quiet/transfer/)
check complementary parts of this rule. The model includes an upload
that must wait twice. Lean allows arbitrary interleavings of counted
transfers. Both assume that the implementation maintains the charge.
Neither establishes the clock at which every live connection retires.

## Evidence for the stop rule

| Check | What would falsify it? |
|---|---|
| [Lean](../lean/Shutdown.lean) | Over any finite post-stop history, an exchange remains live exactly when it started live, has no retirement and elapsed time is less than the original grace. A step that grants a new ID or renews time violates the adapter laws. |
| [TLA+](../tla/Shutdown.tla) | One active exchange, one idle slot, one queued successor, two ticks and a new generation. Weak fairness applies to work as a whole. TLC visits 45 states and checks progress and deadlock. Late dispatch, a fabricated terminator, immediate abort, renewed grace, early restart and missing close each fail a separate property. Remove `NoSuccessor` and the late dispatch passes in 45 states. |
| [Loopback](../conformance/shutdown.py) | 24 schedules per public listener, including [three readers with different time left](READER-DEADLINES.md). Include completion and both timeout orders for application reads and trailer drains. Stop an empty listener, release or expire one of four active phases alongside two waiting slots, release or expire three paused producers together, then test three concurrent writes under three different reading schedules. Check response boundaries, the application counter, connection refusal and same-process restart on the same address. |

The [Lean sample](../conformance/ShutdownAdapter.lean) uses an absolute clock, fresh exchange IDs and an admitted set. Neither its step laws nor the model's atomic actions have been proved against the implementation. The model omits phase failures and abstracts cancellation as immediate at expiry. A restart on the same binary leaves rollout, rollback and external resource ownership open.

### Did the server take two seconds to stop?

For `shutdown.stream.expire`, the two-second limit covers the observer's whole
exchange from sending stop through reading the stop report. The server has one
second of grace. Compare the unrounded elapsed time to the limit.

On success or a stop overrun, `streamStop` records the draining reply, the start
and end of the EOF check, and the stop reply in milliseconds since stop.
If EOF was observed in time, the stream was already closed for reading.
A late EOF observation alone cannot date the close. In the
[delayed observer control](../tests/server/shutdown/stream), even the complete
stop reply was waiting in the pipe over a second before the test read it.

## Can an early timer end grace?

A timer wake asks the listener to recheck elapsed time. Under a working
monotonic clock, cancelling admitted work for grace expiry requires
elapsed time at least equal to the original timeout. If time remains,
request the remainder rounded up to a whole millisecond. Keep the original
start instant across every wake. A server whose last slot retires before
expiry can still drain immediately.

The [C# listener](../src/csharp/Server.cs) implements that rule once per
graceful listener, on the thread described next or with a timer. The [controlled clock](../tests/server/writer_pressure/mixed/csharp/EarlyGrace.cs)
exercises two early callbacks. The [mixed stop schedule](../tests/server/writer_pressure/mixed/#does-the-next-listener-get-the-upload-credit-back)
checks the observable lower bound, the two-second stop target, cancellation
counts and reservation return on all three servers. The time the client
sees a stop report is an upper bound on when cancellation happened.

## What if handlers block every thread?

.NET runs a timer on the thread pool, where C# handlers run too. If handlers
block every thread there, the end of the grace period has to wait until the pool adds one. In
4 of 16 stops with at least as many blocked handlers as threads, the other requests were cancelled
about a second late. With a free thread it was at most 10 ms.

The end of the grace period now has a thread of its own, which starts at the
stop and ends with it. The same 16 stops were then at most 11 ms late. Blood and Rattle never
needed a thread of the handlers for this. [A test](../tests/library/blocked_stop.py) blocks a
pool that may not grow, and [a scenario](vigil/stop_blocked.vigil) states the rule.

Three limits remain.

- The listener returns when the last handler does. One that blocks and ignores
  its cancellation still holds it.
- A cancelled handler learns of it on time through its token. Code after an `await` needs a
  thread of the pool to go on.
- The deadlines of a single request, such as the handler's, still use .NET's timers. So does the
  grace period if the host brings its own clock, or if the system cannot start another thread.

## How can a timed-out writer miss the stop budget?

[The .NET 11 trace](../tests/server/shutdown/README.md#did-socket-disposal-consume-the-missing-time) follows a paused reader by TCP port from the end of the pending transport write through session exit, disposal, worker release, join and the client's stop observation. A producer continuation can run concurrently with buffer cleanup. A late report alone can make a timely listener look late. A separate delayed-release control shows how the same symptom can occur before the listener returns.

The [Lean classifier](../lean/StopPhases.lean) identifies the first marker strictly past the budget. This diagnostic uses the 1,000 ms grace plus the original 1,000 ms scheduling allowance. A report at exactly 2,000 ms passes the observation check. That is separate from the rule that an exchange must finish **before** grace expires to count as drained. The two earlier timing misses remain recorded. The 36 ordinary trials with the extra markers passed. These observations cannot establish a worst-case bound.

## Can a failed upload count as drained?

Yes. The host reports whether its workers retired within grace. The handler reports whether a particular message completed. [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) requires treating an unfinished message as incomplete. Our local policy suppresses the handler's success response on either timeout. The timing and silent close are policy choices.

Start an upload of `done` and consume `d` in the handler. A second variant delivers `1\r\nd\r\n0\r\nX-End: y`. The application has seen all the content but cannot see the unfinished trailer. It calls drain. The peer can now finish, send one more byte or remain silent.

| Peer action | What the handler observes | HTTP result | Host result |
|---|---|---|---|
| Finish after stop and queue another GET | Exact fixed body or one completed trailer | One 200 with close, no successor dispatch | Drained |
| Progress halfway through one second of grace | Read fails, retry fails | EOF without a response | TimedOut |
| Progress halfway through a one-second body budget, then stop with five seconds of grace | Read fails, retry fails | EOF without a response | Drained |

```mermaid
sequenceDiagram
    participant P as Peer
    participant A as Handler
    participant H as Host
    P->>A: Start body, application reads d
    P->>A: More input around 500 ms
    H->>A: Stop admission, grace ends around 5500 ms
    A-->>H: Body read fails around 1000 ms
    H-->>P: EOF, suppress handler success
    Note over H: All slots retired within grace
```

We made a [temporary C# build](../evidence/check-shutdown.py) grant a fresh body timeout at stop. **Both completion and grace expiry still passed**, for both input forms. With the earlier body timer the altered reads lasted about 1,545 ms. The original six body-first trials across [the three hosts](../tests/library) took 993–1,008 ms from observing the first byte in the handler. All six reported Drained. A status check alone misses this difference.

[Lean](../lean/ReadShutdown.lean) composes the phase clock and host admission laws over arbitrary finite traces. Elapsed time since stop must be strictly less than both remaining budgets. This assumes both clocks account for the same gaps. [TLC](../tla#which-timer-ends-the-read) accepts a reset when we remove the original-budget invariant. The runner checks the resulting trace against a portable schedule. The socket probe observes handler entry after a byte, not the exact instant a worker blocks in the kernel. A wall clock cannot establish exact equality, all cancellation races or the behavior of an application that never returns.

## What did the native proof miss?

The [Rattle function](../src/rattle/outbound/src/lib.rt) selects read shutdown for a waiting slot, preservation for an active exchange during grace, or cancellation of both directions at expiry. With the complete contract, Rattle rejected both premature cancellation and ignored expiry. We removed just the preservation clause and tried the premature cancellation again. Rattle accepted it. Both remaining obligations were true.

The [independent check](../evidence/check-shutdown-action.py) translates the actual postconditions to Lean. [ShutdownDecision](../lean/ShutdownDecision.lean) relates **every allowed result** to the operation table and proves that preservation agrees with the live set after any finite history. The weakened contract fails for an active exchange before expiry. The caller must still supply an accurate admission and retirement history and an accurate expiry bit. This leaves the synchronization, clock sampling, mapping to OS calls and effect of cancellation outside the proof.

## What did the host retain?

On Linux we sampled the adapter process before connecting, once three clients were paused and after the stopped report, before rebinding. The 19 occupied schedules per adapter in the original run gave the same counts. That run predates the four staggered reader schedules. Cells show socket descriptors followed by distinct sockets in parentheses.

| Public listener | Ready | Paused | Stopped |
|---|---:|---:|---:|
| Blood | 1 (1) | 4 (4) | 0 (0) |
| Native Rattle | 2 (1) | 8 (4) | 0 (0) |
| .NET 11 | 2 (2) | 5 (5) | 1 (1) |

All three additional socket identities disappeared in every occupied run. Rattle's duplicates explain its extra descriptors. One socket remained in the .NET process. These counts cannot establish its purpose or account for non-socket resources.

In the 16 MiB write case the peer withholds reads. The .NET adapter checks a pending asynchronous operation. Blood and Rattle mark entry and completion around a worker write. The host checks the operation spans stop and checks its outcome. The expiry case requires a nonempty incomplete prefix. The three-producer case pauses between writes. The following experiment stops during the writes themselves.

## Can the second client finish first?

Start three 16 MiB fixed-length responses. Each body repeats the ASCII digit of its connection, so delivering another client's bytes fails even if lengths match. Each request has a queued successor. Wait for every host write to start and peek at one body byte per connection. Request stop and run one of three schedules.

| Readers resumed in order | Expected response bodies by connection ID | Host result |
|---|---|---|
| 3, 2, 1 | Complete, complete, complete | Drained |
| None | Prefix, prefix, prefix | TimedOut |
| 2, 3 | Prefix, complete, complete | TimedOut |

A prefix must be nonempty and strictly shorter than the declared length. The observer waits for the entire body, EOF and matching completion event before resuming the next reader. It keeps blocked windows closed through the stopped report. Interrupted writes may report in any order at expiry. Count successor entries even if their responses never reach the client.

### Why both timeout cases matter

In a [temporary C# build](../evidence/check-shutdown.py), each socket sends its first byte and then waits for a shared semaphore before writing the rest. The single-writer drain passes. The three-writer expiry also passes because every peer gets a proper prefix and every pending operation is cancelled. In the mixed case reader 2 gets **one byte** instead of 16,777,216. A timely shutdown can hide starvation.

The [Writers model](../tla/Writers.tla) reaches the same problem after just one action. Reader 2 opens its window while 1 and 3 remain blocked. Its finish action must be enabled. Without this requirement the serialized variant passes all remaining properties in 130 states. The [checker](../conformance/check.py) compares this first failed state with the initial reader in the [mixed vector](../conformance/cases.json).

[Lean](../lean/Shutdown.lean) proves that retiring one exchange cannot change another exchange's permission in an otherwise identical history. This follows from the one-step laws, for any finite history and distinct IDs. The model adds scheduling constraints. The socket runner measures a stronger requirement on this host, where clients 2 and 3 must finish within one second.

### What reached the clients?

One Linux loopback replay of `shutdown.mixed.expire` gave the following observations. Queue bytes are sampled on the server side after clients 2 and 3 finish and before client 1 reads. The first three columns count body bytes received after the entire test.

| Listener | Client 1 | Client 2 | Client 3 | Queue 1 after both finishes |
|---|---:|---:|---:|---:|
| Blood | 4,014,080 | 16,777,216 | 16,777,216 | 3,965,010 |
| Native Rattle | 4,046,848 | 16,777,216 | 16,777,216 | 3,997,778 |
| .NET 11 | 4,014,080 | 16,777,216 | 16,777,216 | 3,965,010 |

All three send queues were nonempty before stop and again after drain began in each numbered case. Queue sizes and prefix lengths depend on buffering and timing. They are observations, never expected constants. Two snapshots cannot prove continuous blockage. The temporary shared-lock control runs without queue sampling so the observer must detect serialization through the mixed response itself.

### Does a complete body and EOF establish writer success?

No. Keep the receiver's byte count, the transport result, the application
write result and the host report separate. When cancellation races a final
write, [C#](../src/csharp/HttpResponseBody.cs) checks the token after the
transport returns. The listener joins an outstanding buffer lease before
closing the socket. It can stop waiting for a producer whose report is
still pending.

In [two controlled schedules](../tests/server/shutdown/mixed_clock/) reader 2
got all 16 MiB and EOF, then saw `interrupted 3`. One task succeeded and
reported late. The other observed cancellation after sending. Both fail
the mixed progress rule because reader 3 needs the previous report to resume.
The [bounded model](../tests/server/shutdown/mixed_clock/model/) admits both
orders. Neither identifies the cause of the concurrent-build failure.

The [portable observer](../conformance/shutdown.py) now keeps the first
status mismatch as a failure. It records the writer, body byte count,
EOF time and any subsequent reports it can read within the original stop
allowance. Each report pairs a line with elapsed client milliseconds since
stop. A later success cannot turn the failure into a pass. Missing reports
leave the writer outcome unknown. The observer never resumes another reader
after the mismatch.

[Two matched build runs](../tests/server/shutdown/mixed_clock/BUILD-LOAD.md)
passed all 32 schedules. Runnable delay on the client increased during
compilation. The latest observed EOF came after the builds. This evidence
does not explain the earlier failed schedule.

[Heavier contention](../tests/server/shutdown/mixed_clock/CONTENTION.md) failed
151 of 460 stops at the original limits, all at writer 3 or later. In two
traced failures writer 3 succeeded before cancellation and reported after
writer 1. No response ended before 1,000 ms. Run qualification on CPUs that
are not shared with builds. Keep any failure, and treat an EOF inside the
grace as unexplained.

### Did the server cancel a readable writer early?

One [native Rattle run](https://github.com/davidfowl/wirelab/issues/97) at [9e4358f](https://github.com/davidfowl/wirelab/commit/9e4358f) received 8,847,360 bytes on a connection that should have received 16,777,216. The old observer discarded the reader ID and timing on failure. A short body alone cannot tell us whether the server cancelled before grace, the reader resumed too late or progress was too slow.

The [portable observer](../conformance/README.md#graceful-shutdown-adapter) now records which writer fell short, when reading resumed and when the reader saw EOF. On Linux, trace only the local test adapter's shutdown calls to compare the client observations with the host's actions. Run the schedule alone. The tracer can change timing.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python conformance/run.py --case shutdown.mixed.expire shutdown -- \
  strace --kill-on-exit -f -qq -ttt -T -e trace=shutdown -o ../scratch/mixed.trace \
  src/rattle/bazel-bin/handler_checks --shutdown
```

On this private listener the first `SHUT_RD` wakes acceptors just after the server starts its timer. The first `SHUT_RDWR` interrupts a remaining connection at expiry. Compare their timestamps **within the trace**. Client times start earlier, on the observer's monotonic clock. The two clocks have different origins. Do not apply the listener timestamp rule to inherited sockets.

Ten unchanged replays passed. In ten more with the new observer, reader 2 saw EOF 31.6–67.6 ms after stop and reader 3 saw EOF 59.6–117.9 ms after stop. Both received 16 MiB in every run. The grace period remained 1,000 ms.

Twenty more traced replays passed on the same shared Linux x86-64 host with a four-CPU quota. From listener shutdown to the first interrupted connection the trace intervals ranged from 999.336 to 1,011.790 ms. The listener syscall occurs **after** the server starts its timer. These intervals omit that initial delay and cannot establish sub-millisecond accuracy or rule out an intermittent failure.

In a separate control we delayed the observer by 1.1 s immediately after sending the host's `wait` command. The trace showed the first interruption 1,002.8 ms after listener shutdown. Reader 2 resumed at 1,110.4 ms and saw EOF at 1,125.5 ms with 4,014,080 bytes. The schedule failed as required. This shows how a late reader can produce a short body even when the server waits for grace. The original failure remains unexplained.

### What if both readers and the server share a CPU?

The [paired schedule](../tests/server/shutdown/rattle_pairs.py) runs the original `shutdown.mixed.expire` case. Reader 1 remains paused. Reader 2 must consume its entire 16 MiB before reader 3 resumes. Both must finish within 1,000 ms and the listener must restart. Each pair uses one CPU for the observer and native adapter, adding one other runnable process for one trial. The [shared driver](../tests/server/shutdown/competition.py) alternates which trial goes first. It bounds that process to 30 seconds and ends it after the trial.

Build `:handler_checks` as above. Run these separately on Linux. The second command needs `strace` and a fresh output directory. Keep any failure line with its matching trace. Each file name includes the pair number and a 1 when the competitor ran.

```sh
python -m unittest tests.server.shutdown.rattle_pairs_test
python -m tests.server.shutdown.rattle_pairs
python -m tests.server.shutdown.rattle_pairs --traces ../scratch/mixed-pairs
```

All 32 trials passed on shared Linux x86-64, CPU 0, four-CPU quota. The native verdict matched the adapter (SHA-256 `4c64fcca0a3ee320b530cee69dd1b3edfec722d0d3abb255fbbfcb29102f2cf7`) built at `dcbaf0c`. The library and handler sources were unchanged at `aaecd69`. Each row shows the range in milliseconds across four trials at `720ccb7` and four more after sharing the CPU driver with the C# probe. Both EOF columns start at the observer's stop command. The last column measures the interval from the first listener `SHUT_RD` to the first `SHUT_RDWR` in that trial.

| Trace | Competitor | Reader 2 EOF | Reader 3 EOF | Interruption interval |
| --- | --- | ---: | ---: | ---: |
| Off | Off | 21.0–48.4 | 42.1–147.7 | — |
| Off | On | 40.9–98.0 | 89.0–214.7 | — |
| On | Off | 21.1–39.0 | 45.9–67.3 | 995.793–1,002.565 |
| On | On | 41.6–129.7 | 80.7–176.8 | 1,000.075–1,128.027 |

[The Rattle stop path](../src/rattle/src/shutdown.rs) starts its timer before shutting down the listener. An observed interval below 1,000 ms can omit time already charged. The trace does not timestamp the timer's origin. The short body in [#97](https://github.com/davidfowl/wirelab/issues/97) remains unexplained. The next experiment records both observations in failing trials.

Review found two ways the observer could mislead us. A missing trace or malformed timestamp could hide a short write. A wall clock that moved backward on restart could make the restarted listener look first. The [observer tests](../tests/server/shutdown/rattle_pairs_test.py) check that we keep the original result, report trace errors separately, use the first calls in file order and reject reversed timestamps. Reprocessing the 16 saved traces left every interval above unchanged. All 16 fresh trials passed. The slowest readable peer took 468.1 ms without tracing or an added competitor. The eight new traces measured 999.760–1,010.710 ms.

### Can the client run often enough to finish two reads?

**A reader can start promptly and still spend nearly the entire grace period waiting for CPU.** On the original [#97](https://github.com/davidfowl/wirelab/issues/97) binary, reader 2 resumed at 22.3 ms and received 11,108,352 of 16,777,216 bytes. Its own socket received `SHUT_RDWR` 1,000.604 ms after listener shutdown. The reader saw EOF at 1,416.6 ms. These observations rule out early interruption of that socket in this trial, within trace precision. The original 8,847,360-byte failure had no such trace.

The [driver](../tests/server/shutdown/mixed.py) runs the portable mixed schedule with a one-second grace period. Reader 1 stays paused. Readers 2 and 3 share one thread and drain in order. Only after all three responses have started do we lower the priority of that thread. When enabled, one normal-priority competitor shares the **client** CPU. The server stays at normal priority on another CPU. No sleeps or smaller payloads.

| Client nice | Competitor | Complete trials | Short reader 2 | Short reader 3 | Inconclusive |
| ---: | :--- | ---: | ---: | ---: | ---: |
| 0 | No | 8 | 0 | 0 | 0 |
| 0 | Yes | 8 | 0 | 0 | 0 |
| 16 | No | 8 | 0 | 0 | 0 |
| 16 | Yes | 0 | 4 | 4 | 0 |
| 19 | No | 8 | 0 | 0 | 0 |
| 19 | Yes | 0 | 7 | 0 | 1 |

In the inconclusive trial the observer did not reach the first read before expiry. All 16 failed schedules remain failures. The driver may close the adapter's input before restart on failure, so the adapter can also report a missing restart command.

#### Which clock supports each conclusion?

* **Server interruption.** The bind-mode [server](../src/rattle/src/shutdown.rs) starts the timer **before** listener shutdown. Match both endpoints of each accepted socket at the barrier, then use that socket's inode in the Linux trace. Reader 1's interruption cannot explain a short body on reader 2. In all seven traced short reads, the affected socket's first shutdown was `SHUT_RDWR` at 1,000.288–1,018.309 ms after listener shutdown. Each trace records syscall entry and requires success. Tracing can change scheduling.
* **Client delay.** The [adapter](../src/rattle/checks/shutdown.rs) signals draining after starting the timer. From just before reading body 2 through the last attempted read, the client's Linux `schedstat` queue counter increased by 1,374.080 ms in the example above. The last sample ended 1,416.826 ms after a timestamp **before** stop. Even if all 416.826 ms beyond the first second were spent queued, at least 957.253 ms of waiting fell within grace. Subtract before rounding.
* **Proof boundary.** [Lean](../lean/ReaderProgress.lean) proves the lower bound for any cumulative waiting counter that never decreases or advances faster than real time. The proof assumes the samples bracket the right events. Linux counter accounting, timestamp accuracy, trace completeness and CPU scheduling remain outside it. The lower bound exceeded 782 ms in all seven traced short reads. It does not assign every remaining millisecond to the server or establish why the historical run failed.

#### Repeat on Linux

The [two blocks and extra nice-19 controls](../tests/server/shutdown/results/mixed) came from [1a12655](https://github.com/davidfowl/wirelab/commit/1a12655) on Linux 6.18.64 x86-64 with a four-CPU quota. The native adapters from [9e4358f](https://github.com/davidfowl/wirelab/tree/9e4358f) and [dcbaf0c](https://github.com/davidfowl/wirelab/tree/dcbaf0c) matched their verdict files. The latter's library and handler sources match [7fd0494](https://github.com/davidfowl/wirelab/tree/7fd0494). No fresh compilation. Each profile ran twice per build with tracing and twice without. The second block reversed the order. The nice-19 runs without competition were added separately in both orders.

```sh
source env.sh
python -m unittest tests.server.shutdown.test_mixed
adapter=src/rattle/bazel-bin/handler_checks
cmp "$adapter" "$adapter.verdict"
out=$(mktemp -d)
taskset -c 2,3 python -m tests.server.shutdown.mixed "$adapter" --compete --trace "$out/control"
taskset -c 2,3 python -m tests.server.shutdown.mixed "$adapter" --compete --nice 19 --trace "$out/slow"
```

Use two available CPUs and a fresh trace path per trial. Omit `--trace` for a run without strace, omit `--compete` for no competitor and vary `--nice` between 0, 16 and 19. A portable failure or trace error exits nonzero. The live command uses dynamic loopback ports. This host denied network namespaces. The trace decoder expects strace 6.13's `TCP:[inode]` form with monotonic relative timestamps. A different format gives a trace error alongside the portable result.

The JSON stores reader samples as elapsed, CPU and queued nanoseconds relative to the pre-stop sample. Each event gives elapsed nanoseconds since listener shutdown, the writer number (0 for the listener) and direction. [Replay tests](../tests/server/shutdown/test_mixed.py) check all 48 rows and compare the 47 available queue calculations with Lean when installed. Independent review caught a listener-only trace that once passed. Replay now requires all three socket histories and rejects duplicate calls. A listener-to-interruption interval below one second is inconclusive unless even adding the entire time to the first reader sample leaves it short.

## Does the existing Continue proof still hold?

We reran [the compiled admission check](../lean/CallerIL.lean) after changing the lifetime of a request. A second compiler-generated entry into the region before the 100 write broke the previous proof. [The investigation](../docs/JOURNAL.md#117--a-cleanup-block-changed-the-compiled-proof) explains how changing the scope of reservation cleanup restored it. This check covers the transfer-coding decision on the path to Continue. The independent question of whether the exchange crossed the shutdown gate remains open at the compiled level.

## Reproduce

```sh
source env.sh
dotnet build tests/library/csharp -c Release
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel build :handler_checks)
python conformance/shutdown.py --sockets -- dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --shutdown
python conformance/shutdown.py --sockets -- tests/library/blood/checks --shutdown
python conformance/shutdown.py --sockets -- src/rattle/bazel-bin/handler_checks --shutdown
python evidence/check-native-grant.py --outbound
python evidence/check-shutdown-action.py
python evidence/check-shutdown.py
python conformance/check.py --shutdown-adapter conformance/ShutdownAdapter.lean --tlc ../scratch/tla2tools.jar
```

The admission control requires the pipelined successor to arrive in the same read. A missing witness fails the experiment. A compiler failure, unrelated error or extra response also fails it. To bring another server, implement the [portable control protocol](../conformance#graceful-shutdown-adapter) and count handler invocations before doing any application work.

The [shutdown policies](#may-a-handler-outlive-its-connection) admit all
[20 recorded stops](../tests/server/shutdown/vigil/README.md). All 20
noncooperative controls miss the listener deadline and fail replay.

[clocks.vigil](../vigil/models/clocks.vigil) states the reader's deadline on each clock, and its three deadlines give the recorded verdict on the [27 reader-clock trials](../tests/server/shutdown/reader_clock/README.md).
