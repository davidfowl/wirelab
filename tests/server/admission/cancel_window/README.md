# Can a complete GET be waiting when the server shuts down receiving?

**Yes, even when the worker followed the idle policy.** A GET sent after the worker observed cancellation can reach the socket before the worker calls receive shutdown. That worker has already left the HTTP read path. The original client sees EOF and the waiter receives its reply. This is a controlled example for [#151](https://github.com/davidfowl/wirelab/issues/151). It cannot identify what happened in the ordinary [#150 runs](https://github.com/davidfowl/wirelab/issues/150).

Since [#157](../recheck), the C# worker checks the receive queue once after idle cancellation. This experiment still holds the worker **after its final empty sample**, just before receive shutdown. In fresh traces `read_cancel` marks that branch. The original captures predate the extra check. Run [the complementary schedule](../recheck) to send a GET before the worker samples the queue.

## Three orders on the same code

The [driver](run.py) compiles a private copy of the C# example with one slot. Each case starts a new process. One client verifies a reply and a second client queues. The local [idle policy](../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) still requires 100 whole ticks and a waiting peer. RFC 9112 §9.5 permits idle closure.

| When the next request starts | Worker observation | Outcome |
| --- | --- | --- |
| [Before selection](fixtures/ready.log) | The watcher sees the first byte. The worker reads it and receives the suffix. | Two replies, then retirement on a fresh wait after 196 ticks. |
| [After cancelled read](fixtures/window) | The watcher saw zero bytes and claimed the wait at 162 ticks. The worker peeks all 37 bytes before shutdown. | One reply, then EOF. The waiter completes in 171.232 ms. |
| [After send shutdown](fixtures/late) | The worker retired after 157 ticks. The client waits for its close marker before writing. | One reply, then EOF. The waiter completes in 164.156 ms. |

The retained captures use 62a6b57. The repeat at 8ef1c4a served the waiter in 180.982 ms and 176.327 ms for the last two cases. These runs measure deliberately controlled schedules. They give no estimate of how often a production listener encounters them.

## What the observations establish

[IdleSlots.Close](../../../../src/csharp/IdleSlots.cs) samples availability before it tries to claim the idle stamp. [Wire.Fill](../../../../src/csharp/Wire.cs) protects a successful HTTP read even if cancellation races it. Our probe pauses only in the catch block for a cancelled idle read, after that distinction is known. It waits for a complete GET, peeks without consuming it, compares the bytes, logs the result and only then calls EndIdleRead. A [different Host](fixtures/altered) of exactly the same length fails that comparison. This is a probe read. The parser never receives the second GET.

The [validator](validate.py) checks the socket, slot, last uninterrupted wait, queue poll, claim, cancellation, dispatch counts, release and waiter response. The worker can log before the client's sendall returns. The watcher can finish cancelling after the worker sees cancellation. Neither ordering changes the result.

[Lean](Window.lean) checks bounds for every compatible arrival and shutdown time. In the retained window the last byte arrived between 1.141159 and 4.012713 ms after the cancelled read marker. The receive shutdown call falls between 4.012713 and 4.236401 ms. Without the peek both orders fit the other observations. The proof assumes a common Linux monotonic clock, one isolated write, faithful byte comparison and marker placement on the right socket. It does not verify .NET, TCP or the compiled observer.

## From model to loopback

[CancelWindow.tla](CancelWindow.tla) starts with one eligible slot, a pending read and a queued waiter. It represents one whole follow-up GET. Weak fairness on Work excludes infinite stuttering while a step is enabled. There are finitely many advancing steps. After a reply the model collapses the next eligible retirement, with no third request, unrelated timeout or competing reader. It abstracts release and waiter service. It has no real-time bound.

TLC explored 75 distinct states with deadlock checking enabled. A positive read survives, a readable request before the sample survives, and the waiter progresses. Requiring the new GET to survive even after cancellation produces this trace.

```text
Sample → Claim → Cancel → ReadCancelled → Send → Arrive → Shutdown → ServeWaiter
```

The live driver waits for ReadCancelled before Send and holds Shutdown until the exact peek witnesses Arrive. The model's Cancel represents the request to cancel, whose return log need not precede ReadCancelled. Skipping availability or dropping a positive read breaks a separate invariant. The model omits segmentation. The first-byte control exercises that case on TCP.

## Reproduce

From the repository root, use the pinned SDK, Lean and TLC jar. The private build needs the SDK already installed. Run one listener at a time on port 18096 if Linux disallows the private network namespace.

```sh
source env.sh
pkg=tests.server.admission.cancel_window
python -m "$pkg.model"
python -m "$pkg.run" --replay tests/server/admission/cancel_window/fixtures
python -m "$pkg.proof"
python -m unittest "$pkg.test_validate" tests.server.admission.busy_gap.test_validate tests.library.test_busy_timeline
python tools/netns.py python -m "$pkg.run" --keep ../scratch/fresh-window
python -m "$pkg.proof" ../scratch/fresh-window
```

The replay of the first-byte case checks server events. The fresh run also verifies the actual reply bytes. The late and cancellation cases retain client clocks and enforce the original one-second idle admission limit. The 128-client workload remains a separate open gate under [#4](https://github.com/davidfowl/wirelab/issues/4).

## Can the server see the GET before sendall returns?

Reviewer `replay151` repeated the experiment at bee838b in a separate checkout. In the [retained trace](reviewer/window) the server logged the matching bytes **4.293 ms before** the client recorded send completion. The slot had already been released by that client timestamp. The waiter completed in 203.944 ms. Requiring send completion before the peek would reject a real execution.

The first replay accepted an early waiter release, an extra EOF, an impossible 999-byte first read and a ready control missing all waiter events. The [regressions](test_validate.py) require an initial successful read of at most the request size followed by dispatch and a reply. A short first read is possible. The observer logs only the first read that ends the idle wait.

```sh
python -m tests.server.admission.cancel_window.run --replay tests/server/admission/cancel_window/reviewer
python -m tests.server.admission.cancel_window.proof tests/server/admission/cancel_window/reviewer
```
