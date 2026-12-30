# Can the port stay open and still lose a request?

Yes. Let A send `100 Continue` on its only connection slot. Before the client sends its body, another client connects and writes a GET. The kernel can queue the second connection while A is busy. Now stop A, start B and send a fresh GET. **A successful response to the fresh GET tells us nothing about the first GET.** Check the original socket without reconnecting.

```mermaid
sequenceDiagram
    participant P as Upload client
    participant A as Old process
    participant Q as Host TCP queue
    participant G as Second client
    participant B as Replacement
    P->>A: POST head with Expect
    A-->>P: 100 Continue
    G->>Q: Connect and send GET
    Note over A,Q: Stop accepts and keep the host descriptor open
    Q->>B: Accept the original connection
    B-->>G: 200 B and EOF
    P->>A: abc
    A-->>P: 200 Aabc and EOF
```

The upload client in this schedule waits for the other response. A supervisor that always waits for A to exit before starting B can stall both clients until a deadline fires. In a second schedule the upload finishes independently. That lets us exercise an interval with **no serving process**.

## Who owns what?

| State at handover | Obligation |
|---|---|
| Listening TCP socket | The supervisor keeps one descriptor open. Each generation gives up only its own access. Never call `shutdown` on the shared listener. |
| Established connection still waiting in the accept queue | Leave it for the replacement. Its client must receive the replacement's response on that same connection. |
| Connection already accepted | The accepting generation owns it. Idle sockets may close. A pipelined successor on this socket cannot move to the replacement. |
| Request already admitted by A | Apply A's [drain deadline and ordinary phase limits](SHUTDOWN.md). B must never take over a partially read message. |

[RFC 9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) governs persistence on one connection. [Section 9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6) governs teardown. Preserving an accept queue across a process change is an additional host policy. No HTTP rule returns an accepted socket to that queue. A successful accept can race a stop signal. The diagram excludes that race by occupying the only slot before the second client connects.

**One worker can serve several connections.** At `8059012a` the Blood
[activation host](../tests/library/activation/blood/main.blood) used one
worker with the default 512 connection slots. The upload could yield the
worker. With 250 ms before stop, A answered the GET in all three replays.
The [activation test](../evidence/check-listener-activation.py) now sets
one connection per host, checks queue readiness before and after stop,
and runs the delayed schedule alongside immediate stop. The extra delay
gives the worker a chance to run. It is not a protocol deadline.

## When can a proxy retire an origin?

If a proxy owns the public listener, a fresh GET proves the new route
works for that request. An older worker may still be sending a POST to
the previous origin. **Keep the old origin available until every worker
that could choose it has stopped routing new requests to it and finished
its outstanding exchanges.** Record an interrupted exchange as such.
Do not infer a successful drain from a timeout, crash or missing evidence.
This is a local supervisor policy.

A quiet HTTP/1.1 client need never send another request. The proxy may
close its idle connection ([RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)).
The old origin must still finish admitted work within its [ordinary
shutdown limits](SHUTDOWN.md). A worker can finish writing while the
client has yet to read. A missing reply cannot establish whether a POST
took effect. Check [application receipts](../bench/rollout/receipts/)
and apply [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2)
before any retry.

In the [single-worker nginx rehearsal](../bench/rollout/receipts/reload/),
the supervisor waited for the previous worker's graceful exit. No
other worker could reach that origin, no forced exit timer was set
and upstream retries were off. The [Vigil model](vigil/origin_retirement.vigil)
catches retiring on the first new GET and treating an abnormal exit as
success.

With [two nginx workers per generation](../bench/rollout/receipts/reload/workers/),
the first clean exit preceded the last by at least five seconds in
all six switches. A GET reached the replacement while the previous
origin still had an unfinished POST. Track worker identities for
each generation. Two exit notices about one worker cannot release
the other. [Vigil](vigil/worker_retirement.vigil) checks the rule
with either worker holding the POST. This supervisor allows only
one reload at a time. If reloads overlap, retain every earlier
generation that can still reach the origin.

## What happens to an endpoint limit during replacement?

Moving a listening socket moves no application counters. Suppose an import
endpoint has one slot. A accepts the request head, reserves that slot and
sends `100 Continue`. Can B admit another import?

* **Same C# plan, two listener calls.** No. The [overlap test](../tests/server/shutdown/handover/Plans.cs)
  expects 503 as B's first reply. After A finishes the upload, B grants a
  retry. Rebuilding the plan for each call would silently double capacity.
* **Separate processes.** Each builds its own table. The supervisor must
  account for the sum of their limits during overlap. A shared kernel
  queue does not enforce an application-wide limit.

[The three-library test](../tests/server/shutdown/handover/plans.py)
uses every ordered pair of C#, Blood and native Rattle. B must answer
the queued socket, apply its own three-byte endpoint limit before inviting
a body and dispatch a legal streamed upload. A still owes the first client
its buffered response after the stop signal. [Vigil](vigil/plan_handover.vigil)
checks the observed order and generation labels. The test deliberately
occupies A's only slot. It makes no claim about a spare worker racing to
accept or the time between events.

## Preparing a borrowed C# listener

[An accepted socket can lose its first GET](../bench/rollout/first_request/)
even when the client finishes writing before the stop signal. The host
can give that peer time to finish by separating two decisions. This is
an opt-in deployment policy for buffered, projected and streaming handlers
on a borrowed TCP listener. The single-signal overload stops both together.

A header projection belongs to the generation that accepted the socket.
An unfinished head on A still uses A's selection when it completes during
preparation. A queued socket accepted by B uses B's selection. Both
generations can use one explicit body budget in the same process.
[The projected listener test](../tests/server/shutdown/handover/Projected.cs)
checks that A still holds its reservation after stop while the body
is pending. Both listeners must return all credit by the end of drain.

| Phase | New accepts on A | New heads on A's existing sockets | What ends this phase |
| --- | --- | --- | --- |
| Serving | Yes | Yes | Prepare or stop |
| Preparing | Cancel pending accepts. An accept racing cancellation can still belong to A. | Yes, subject to all ordinary limits | Actual stop, delivery of the preparation timeout, or the last worker exiting |
| Draining | No | No | All workers exit or the single grace deadline cancels active work |

The host owns the queue. It can start B when it is willing to let A and
B overlap. Cancelling `stopAccepting` requests cancellation and arms
a timer. It does not acknowledge that all racing accepts have settled.
A successful accept transfers the peer to one generation permanently.
For an exclusive transfer, wait for A to finish before lending the
socket to B. Budget both generations' resources during overlap.

The interval is between 1 and 2,147,483,647 milliseconds inclusive.
The listener can finish early when no peer remains. If either signal
was already cancelled at entry, the listener returns drained without
accepting. A host can skip or interrupt preparation with `stopping`.
That signal and preparation expiry start ordinary shutdown at most
once. Neither a repeated signal nor a late timer can restart grace.
A pipelined request whose head has yet to pass admission at actual
stop cannot run.

The listener measures preparation and grace separately on the configured
monotonic clock. Each interval starts in the corresponding server
callback. A timer wake is a chance to check elapsed time.
With a working clock it cannot end either interval early. A positive
remainder requests another wake, rounded up to the next whole millisecond.
The original start stays fixed. For example, a callback at 10 ms of a
40 ms preparation requests 30 ms more. A host stop at 20 ms still starts
grace immediately and the pending preparation timer cannot restart it.

A late callback can delay the transition. The C# admission gate observes
the stop signal, so crossing the nominal preparation deadline alone does
not establish that admission has closed.

A clock can reject a timer by throwing or returning false.
If the initial preparation timer is rejected, ordinary stop begins and
the caller of cancellation sees the exception. A later failure to rearm
preparation starts shutdown. A failure to arm or rearm grace cancels
active work. In these latter cases the listener task reports the failure
after cleanup. No timer can preempt synchronous handlers.

[The model](../tests/server/shutdown/handover/model/) checks both
ownership and admission. The [live schedules](../tests/server/shutdown/handover/)
hold A's first head incomplete until B has served a queued GET.
A finite preparation interval cannot promise delivery of every first GET.

## Preparing an inherited Rattle listener

In [native Rattle](../src/rattle/README.md#serving-a-socket-opened-by-a-supervisor)
the host chooses a preparation interval separately from grace. Both must
fit in a positive count of nanoseconds in a u64. A bad duration or a
blocking listener fails setup before any accept. The supervisor keeps
its original nonblocking descriptor.

1. The [accept lock](../src/rattle/src/shutdown.rs) orders each nonblocking
   accept against preparation. After `prepare()` returns true, B can accept
   from the shared queue. A keeps the sockets it has already taken.
2. An empty worker table alone cannot establish retirement. An accept
   may have succeeded before the worker publishes its socket. A full
   [room](../src/rattle/src/room.rs) can also hold one accepted peer for
   the next available slot. Count the accept batch through publication,
   then the held peer and occupied slots, in that order. A peer still in
   B's queue no longer gives A a reason to yield a slot.
3. First and subsequent heads on A still need ordinary admission. The
   gate samples the monotonic deadline under the lock so a late wake
   cannot admit another head. Explicit stop, the monitor observing
   expiry or the last retirement starts ordinary shutdown once. A held
   or incomplete peer may then get no reply. Admitted work gets grace.
   A second preparation cannot move either deadline.

Without the opt-in interval, `prepare()` requests immediate stop and
returns false. `stop()` always skips any remaining preparation.
[Two-process tests](../tests/server/shutdown/handover/rattle/) check the
original sockets, including an accept waiting for a slot. The
[bounded model](../tests/server/shutdown/handover/rattle/model/) distinguishes
ownership from admission. It assumes ordered accept and eventual progress.
It cannot prove those properties of Linux or the compiled workers.

## Preparing an inherited Blood listener

Blood follows the same three phases, with an explicit acknowledgement.
[The supervisor](../src/blood/README.md#give-established-clients-time-to-finish-a-request)
uses a fresh `Shutdown.with_preparation(ms)` for each generation.
Setup requires an inherited descriptor and an interval from 1 through
2,147,483,647 ms. A failed setup releases the supplied descriptor and
returns false to the bound, prepared and draining waiters.

1. `prepare()` requests retirement. The controller starts one monotonic
   interval when it observes that request. Removing the descriptor takes
   the same mutex as nonblocking accept. A worker that won that race
   owns its peer, even if the worker resumes later.
2. The controller closes its copy and wakes accept pollers. Once
   `wait_prepared()` returns true, the old process cannot take another
   queued connection. The replacement can begin accepting. A peer
   that the old process owns can still complete a head under the usual
   admission and phase limits.
3. Explicit stop, preparation expiry or the last worker returning ends
   preparation. Actual stop closes request admission, wakes head and
   idle waits and applies [ordinary grace](SHUTDOWN.md). Repeating
   either signal cannot extend a deadline. A stop can skip preparation
   entirely. Acknowledgement still confirms handback on an opted-in
   listener, even if it is already draining.

With `Shutdown.new()`, `prepare()` requests ordinary stop and
`wait_prepared()` returns false. The original `stop()` and
`wait_draining()` sequence works with either control. The
[native tests](../tests/server/shutdown/handover/blood/) distinguish
queue ownership, handler entry and actual replies. The
[model](../tests/server/shutdown/handover/blood/model/) checks why
the accept wake has to be registered before inspecting the descriptor.

## How does the host pass a socket?

On Linux the supervisor binds and listens once, sets nonblocking mode and passes one duplicate to each child. Duplicates share the file status flags and the accept queue. Closing one descriptor leaves the others open. Changing the shared socket's state can affect all of them.

- [C#](../src/csharp/Http11/README.md#serving-a-listening-socket) borrows a listening TCP `Socket`. Keep it alive until the task finishes. The child then disposes its own handle. A managed `Blocking` value does not establish the kernel flags on the inherited descriptor.
- [Blood](../src/blood/README.md#serving-a-socket-opened-by-the-host) takes ownership of a dedicated descriptor. The host must supply a nonblocking listening socket. A blocking accept can prevent the worker from observing stop.
- [Native Rattle](../src/rattle/README.md#serving-a-socket-opened-by-a-supervisor) consumes a dedicated nonblocking TCP listener. A private bind wakes blocked accepts with read shutdown. Applying that operation to a shared listener would close the supervisor's queue too.

The comparison came from [nginx startup](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/nginx.c#L288), [Kestrel's ListenHandle](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/KestrelServerOptions.cs#L631) and its [open TCP socket test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/FunctionalTests/ListenHandleTests.cs). Ownership varies. [Go's Serve](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3711-L3722) accepts a listener and documents that it closes it. A supervisor intending to retain the endpoint needs its own copy. These are source comparisons only.

## What if an idle slot becomes busy during handover?

A full listener may close a quiet connection to make room for a waiting client. Start with room for one. Complete a GET and keep the connection open for 250 ms. Reuse it for the POST and wait for 100 Continue. The previous observation that it was idle is now obsolete. Connect a second client and send its GET.

The [Rattle listener](../src/rattle/src/room.rs) accepts only when a worker is free. With one worker busy, the second client stays queued in this schedule. The reverse check leaves the first connection idle and requires the new client to get a reply. A server that always waits for the client to disconnect would miss that one.

A successful accept before stop transfers ownership immediately. The old generation can still close an accepted peer before it admits an exchange. These tests deliberately distinguish that race from the case where an upload already has a grant and the peer is still in the kernel queue.

## What would catch a lost client?

Run the [Linux process checks](../tests/library/README.md#preserving-the-accept-queue). In the control, the supervisor deliberately accepts and closes the queued peer. The port still listens, the upload completes and both later GETs succeed. Only the original client observes the loss.

A second control changes only how Rattle acquires its shutdown descriptor. The altered process reports a clean drain after shutting down the shared socket. The parent checks the actual Linux `SO_ACCEPTCONN` value and catches zero. A separate check reads the descriptor flags after each generation. The [native proof](../src/rattle/proofs/Lib.antt) and default tactic discharge the preconditions on the poll entry and the flag-query command. They establish a single eight-byte entry with zero result bits and the permitted command number. They assume the runtime and kernel implement these operations. They do not prove queue survival.

In [TLA+](../tla/README.md#who-serves-the-queued-request-during-a-restart) a reset is terminal. Removing just `PreserveQueue` lets that same fault satisfy the other safety and progress checks. The bounded model also checks double admission, which a wire trace alone cannot exclude. Neither Lean nor Rattle currently proves the host descriptor lifecycle.

A finite backlog can fill. Client deadlines can expire. Overlapping processes need capacity for both generations. These checks use loopback, cooperative workers and a surviving supervisor. A and B identify processes running development builds. The [separate cross-version trials](../bench/rollout/README.md#what-changes-when-the-supervisor-owns-the-port) use 24 clients and a listener backport on the older build. The queue and failure tests below use a separate development pair.

## What if the supervisor exits between workers?

A system that promises to preserve queued connections must keep a reference to the original listening socket across the gap and pass it to the replacement. Test that promise by reading replies on the original connections without retrying. A successful connection to the same address only establishes that the new worker can accept fresh work.

In the [Linux experiment](../tests/library/activation/failover), a standby kept the socket through 32 supervisor exits. Both waiting clients got replies in each run. Closing the last copy reset both clients in all 32 controls. A fresh GET succeeded in every run. The [bounded model](../tla/activation_loss) shows why holding a copy also needs a progress condition. A standby that never hands it on leaves the clients waiting.

## What if the queue fills before the supervisor exits?

Once a client has received 100 Continue, the accepting worker still
owes that exchange a decision. Losing the supervisor need not interrupt
the upload. A queued connection depends on the original listening
socket. A client still connecting has no such place in the queue.

In [32 Linux upgrades and rollbacks](../tests/library/activation/failover/#what-survives-a-full-queue-and-a-supervisor-exit-during-a-post)
the primary exited during drain. All admitted uploads finished and
every fresh GET succeeded. A standby preserved all 32 queued GETs in
its trials. Closing the last copy reset all 32 in the controls.
[The bounded model](../tla/activation_loss/pressure/) checks both orders
in which the primary and worker can drop the listener. The observation
window for the additional connection ended before stop. These tests
cannot tell us when that client would have connected.

## What did the native run cover?

The [Linux replay](../tests/library/README.md#preserving-the-accept-queue) ran C#, Blood and native Rattle with each of its two handler APIs. All 16 ordered pairs passed both schedules, with and without process overlap. In a separate run each adapter handed off 20 times with eight connections queued per gap. All 640 received replies on the original connections. Deliberately closing a queued peer failed the client check on every adapter.

Both Rattle modes rejected a blocking listener, released an idle slot to a waiting client and preserved the queued GET when a stalled POST exceeded its 150 ms grace. The [first implementation](https://github.com/davidfowl/wirelab/commit/baf48c0) also exposed a different error. With no connections and one nanosecond of grace it reported a timeout in nine of ten stops. The [fix](https://github.com/davidfowl/wirelab/commit/9e4358f) reported ten clean drains using the same adapter, five per mode. These counts illustrate a scheduling race. A polling thread can still take time to join. [The deadline concerns the last occupied slot](SHUTDOWN.md), including a slot that retires late before the monitor wakes up.

The native run replayed audited Bazel actions for the library and probes with unchanged dependency artifacts on Linux x86-64. The published activation executable matched its verdict byte for byte. This run reused the compiler and dependency build.

| Executable | SHA-256 |
|---|---|
| Activation at 9e4358f | `72df1bb0ed0e80ea79ae72ee38c0e9435aaa726796f9144b39e67fac21fd7291` |
| Shared shutdown control built using the handler target | `175d73fde03f8aefed933af5dc6a658a696688edaeb453a4a1e4e0d080a5f303` |
