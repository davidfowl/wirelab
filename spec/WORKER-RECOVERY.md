# What if a worker fails after startup?

**A live process can still have a smaller worker pool than the host asked for.** In a four-worker test, we let one worker retire silently. Four new TCP connections succeeded. Only three clients could begin uploading. The fourth received permission as soon as another finished. A probe that serves one client at a time would miss the loss.

This is local availability policy for [#47](https://github.com/davidfowl/wirelab/issues/47). [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) defines what an incomplete response means on the wire. It does not require a particular worker model or restart strategy. We want the host to distinguish three cases.

| What happened | Evidence the host should require | Recovery |
|---|---|---|
| A response producer reports failure after writing a prefix | Incomplete reply, closed connection, every configured slot still serves | Retire the exchange and return its reservation. Keep serving. |
| An application callback terminates the process | Child exit status and the diagnostic for that callback | Reap the child, replace it and exercise all slots on the original port. |
| One worker silently exits | A full set of simultaneous requests cannot advance, even though one can | Flag lost capacity. A live PID or a successful TCP connection is insufficient evidence of readiness. |

Compare the [C# slot checks](../tests/library/README.md#c-slots-after-an-unexpected-error) and the [TLA+ model of a reporting callback](../tla/README.md#can-a-reporter-cost-a-listener-slot). Those examine an exception that a running process can catch. Here an application can report a producer failure or terminate the entire process.

## A four-client check

The [driver](../evidence/check-worker-recovery.py) launches separate processes on Linux loopback. The [Blood](../tests/library/worker_recovery/main.blood) and [native Rattle](../tests/library/worker_recovery/handler.rs) adapters use public graceful listeners because both put application callbacks on workers distinct from the supervisor. Each has four slots, a one-byte request limit and a four-byte shared reservation limit.

1. The parent selects fatal mode **at process start**. After a client gets 100 Continue and sends its byte, the application deliberately fails an assertion in Blood or panics in Rattle. The driver requires EOF before any final response, waits for the specific exit and diagnostic, then starts the same binary in normal mode on the same port. These callbacks exist only in the isolated test applications.
2. Four clients send request heads with `Expect: 100-continue` and `Content-Length: 1`. Each must get 100 while all earlier clients still withhold their bodies. No worker can serve a second connection yet. The four simultaneous grants also spend the whole request budget.
3. Each client completes its upload. Every producer promises two bytes, writes `x`, then reports failure. The test requires exactly that one body byte followed by EOF, with no second status or replacement reply.
4. A second group repeats the four grants and checks four complete, distinct echoes. Returning all four reservations matters here. Missing one can produce 503 even if all four workers are alive.

For a negative control the driver changes just the test copy of each graceful listener. Worker zero returns after its first exchange. The fourth client of the second group must wait five seconds with three uploads outstanding. The driver then finishes **one** of those uploads and requires the fourth grant and the remaining echoes. It rejects a crash, an unresponsive pool or a spurious 503 as explanations for that observation. The five-second window applies only to this test.

## What if the wait before a retry fails?

When an accept fails, a slot waits for the accept retry delay and tries again. **No failure of that wait may end a slot while the listener is running.** The slot must try again, and may not do so at full speed.

In C# the wait is a timer from the host's `TimeProvider`, which is host code and can throw. Before [#240](https://github.com/davidfowl/wirelab/issues/240) nothing caught that. The slot ended, the listener went on with one slot fewer, and nobody heard of it before shutdown. The [watch over idle connections](CONNECTIONS.md#what-if-idle-clients-hold-every-slot) made the same mistake with its own 100 ms timer. An idle client could then hold a full listener's slot until its own limit.

Now both fall back to a pause that needs no timer. It first gives its thread to other work, then sleeps for at most 10 ms, and tries the timer again on the next round. The sleep holds a pool thread, so it is kept short. A stop is still seen between rounds. With a clock that never gives a timer, a slot can therefore retry after 10 ms even if the host asked for a longer delay.

| Listener | The wait | Can it end a slot? |
|---|---|---|
| C# | A timer from the host's clock, then the pause above | No. It could before this change |
| [Blood](../src/blood/shutdown.blood) | A timed wait on the stop flag. It has no error result | No |
| [Rattle](../src/rattle/src/shutdown.rs), both pools | A timed wait on the listener's condition variable, or a thread sleep. Neither has an error result, apart from a lock poisoned by a panic, which ends the process here | No |

We read the Blood and Rattle loops and did not inject a failure into them, because their waits take nothing from the host. The Blood research fixture ignores an error from its sleep, so it would retry at once. It is not part of the public server.

[The C# test](../tests/library/csharp/AcceptRetryChecks.cs) makes every accept fail at the socket and refuses every retry timer. All four slots must keep trying at a bounded rate, serve four clients at once after the fault, and drain if the stop comes during it. It also refuses the watch's timer and requires an idle client to make room. `python evidence/check-accept-retry.py` requires three altered builds to fail it. The test uses Linux socket behavior.

## What the listeners supervise

### Blood

[The listener](../src/blood/listener.blood) checks a runtime thread ceiling before launching. [Graceful serving](../src/blood/shutdown.blood) forks a tree of indexed workers. Each worker handles a connection, finishes output, closes the descriptor and loops. The coordinator waits for a stop request. Joining the tree at shutdown does not replace a child that has already returned.

[The producer](../src/blood/response_stream.blood) returns false after a partial write. [The exchange](../src/blood/application.blood) leaves the response incomplete and releases the reservation on scope exit. A production [Blood assertion](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/std/asserts.blood#L1-L7) instead lowers to a trap. The pinned [native executable trap path](https://github.com/anomalyco/blood/blob/2d107f137191b2c89b36998034017627a48fbf34/compiler/llvm/llvm_rt_prelude.blood#L677-L730) emits a diagnostic and calls `_exit(101)`. This test uses a standalone executable. A library exported through a foreign calling convention can have other trap handling.

### Native Rattle

[The ordinary pool](../src/rattle/src/phase.rs) gives the caller one worker slot. [The graceful pool](../src/rattle/src/shutdown.rs) gives it the monitor instead. Each worker ignores a failed connection result and accepts another peer. Dropping a worker decrements the active count and wakes the monitor. The monitor waits for shutdown or the count to reach zero. It does not restore a partially depleted pool.

[The exchange](../src/rattle/src/lib.rs) propagates a producer error before finishing the response. Dropping the reservation returns the debit. A panic has different semantics. The pinned [panic implementation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/panic.rt#L71-L77) cannot catch an unwind. [The runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/rt.rt#L31-L49) reports the panic and aborts. [Linux thread creation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/thread.rt#L27-L29) places all workers in one thread group. The test checks the observed Linux x64 signal separately from the presence of a panic diagnostic.

The [idle-slot change](https://github.com/davidfowl/wirelab/commit/04b6e15) added a slot argument to the call into the server and made the old source mutation stop matching. The control now retires worker zero **after it returns its slot**. Retiring earlier could also leak the slot and give us a second explanation for the missing grant. At [9e4358f](https://github.com/davidfowl/wirelab/commit/9e4358f) the native worker restart and both four-grant waves passed. In the altered build only three grants arrived before the first client finished. The fourth arrived on release. The spare worker can replace an idle connection, but every admitted upload in this test is busy.

## Reproduce

From the project root with the [pinned tools](../scripts/setup-toolchains.sh) installed, run the two checks separately.

```sh
source env.sh
python -B evidence/check-worker-recovery.py --only blood
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -B evidence/check-worker-recovery.py --only rattle
```

By default the driver queries Bazel for the action graph and reads dependencies from `src/rattle/bazel-out`. For a replay with an existing native execution root, supply `--rattle-base PATH` and, if needed, its matching trusted `--rattle-graph PATH` from the same revision. The driver audits the graph and executes its native build actions against temporary source copies. The printout includes each probe's SHA-256. These test applications and temporary changes do not ship in the servers.

## Results and limits

At [7b202a5](https://github.com/davidfowl/wirelab/commit/7b202a5) on Linux x64, the parent saw an exit code of 101 and an assertion diagnostic from Blood. Native Rattle emitted the panic marker and terminated with SIGILL (Python return code −4). The test checks both observations to distinguish these cases from startup failure or an unrelated signal.

| Probe | Same-port restart | Simultaneous grants after producer failures | Worker-zero control |
|---|---|---:|---|
| Blood | 4 grants | 4 | 3, then the fourth on release |
| Native Rattle | 4 grants | 4 | 3, then the fourth on release |

| Probe | Original SHA-256 | Altered SHA-256 |
|---|---|---|
| Blood | `1c30e92b22a3f35488aa01ce5b5af0a8c3ed2b19fa27b4ebf8a6afb121945b6d` | `3f5d77ad5ec8ab140476c04bca59ca2ca82aa9a05f647b4b86cdcc9b98b05af6` |
| Native Rattle | `e6d4b54513335a935956a16868729f2c2b81e24ce7576a17bcf0caa018a03c83` | `4971b3c0ce47da59d8147531375b2a84cdbb7b905b3793f3e7a087197f5fc63a` |

Reviewer `root` independently replayed the four binaries with the driver from that revision. Blood reported 0.0.19 (#5e13f0cd). Its release tag v0.0.19 resolves to the [comparison pin](../evidence/sources.lock). The native Rattle compiler matched the [pinned SHA-256](../scripts/setup-toolchains.sh). That build reused an audited Bazel action graph and previously built native dependencies. The clean build remains open in [#14](https://github.com/davidfowl/wirelab/issues/14).

To check the cited source lines, run `python evidence/check-citations.py --rattle ../.tools/rattle` after [fetching the comparison trees](../comparison/README.md#production-server-sources). In a sparse checkout the two Blood runtime files lie outside the HTTP directory. Git can fetch those individual blobs on demand. A locally deleted file within the checkout still fails the check.

The test parent performs a single supervised restart. The libraries themselves have no process supervisor. Only the deliberately altered listeners lost a worker silently. A blocked callback could also reduce observed capacity, so a shortfall in a deployed service needs diagnosis. We did not exercise crash loops, multiple replicas, process-wide memory exhaustion, loss of already committed requests on process death, or [cross-version rollback under traffic](https://github.com/davidfowl/wirelab/issues/44). The checks establish a finite recovery example. They cannot establish general liveness or authorize deployment.

[crash.vigil](../vigil/models/crash.vigil) and [restart.vigil](../vigil/models/restart.vigil) state what a client is owed and what a server must have back when a worker dies before, during or after its work, with and without a restart. They are models, and no build is checked against them yet.
