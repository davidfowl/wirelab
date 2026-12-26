[Idle connections](../../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) / [#195](https://github.com/davidfowl/wirelab/issues/195) · [All 18 launches](summary.csv) · [Full traces](runs.jsonl.gz)

# Why did a 75 ms pause lose a GET on a 100 ms timer?

In launch 2 the server had been waiting **132.684 ms** by the time the client verified the previous reply. The client then paused for 74.739 ms. Its next GET came too late.

| From the worker's idle stamp | Event on client 0, port 50386 |
|---:|---|
| 0 | Worker starts waiting for a new request |
| 132.684 ms | Client verifies the previous 200 |
| 132.966 ms | Worker logs selection while all eight incumbents still own slots |
| 138.521 ms | Worker logs retirement after an empty final receive |
| 207.423 ms | Client starts follow-up 15 |
| 215.482 ms | Client sees EOF |

The [extra receive](../blood_recheck) protects bytes the worker reads during selection. Here the client had yet to attempt the next send. No worker logged reading any part of that request.

## Did the clients make progress?

**Three of sixteen regular launches lost a request.** All sixteen waiters completed. Each launch expected 328 incumbent replies, eight initial GETs and 40 follow-ups per client. One lost follow-up ends that client's loop, leaving the rest unattempted.

| Build and writes | Replies / 1,312 | EOF | Unattempted | Waiter range, ms |
|---|---:|---:|---:|---:|
| Ordinary, whole | 1,287 | 1 | 24 | 421–1,111 |
| Traced, whole | 1,274 | 2 | 36 | 435–1,076 |
| Ordinary, split | 1,312 | 0 | 0 | 1,035–1,610 |
| Traced, split | 1,312 | 0 | 0 | 1,036–1,239 |

The [original driver](../../../library/idle_slots.py) requests a 30 ms sleep after each successful follow-up and starts a waiter after 200 ms. A split write includes the next GET's `G` except at the last request. In all 1,280 traced split follow-ups, the worker observed input before the client attempted the suffix. This changes the workload. It gives a worker real input to protect and can keep the waiter queued longer. The one-second admission check for **silent** incumbents remains separate.

Two more launches deliberately pause each client for 450 ms before its first follow-up. Whole writes lost one GET, left 39 unattempted and served the waiter in 95.902 ms. Split writes completed all 328 and served it in 1,914.228 ms. Both used the traced listener. These controls are excluded from the table.

### What can we infer without a worker log?

| Launch | Client / follow-up | Observed sleep | Reply verification to attempt | Idle age at selection | Retirement before attempt |
|---|---|---:|---:|---:|---:|
| 2 | 0 / 15 | 74.736 ms | 74.739 ms | 132.966 ms | 68.901 ms |
| 11 | 2 / 29 | 243.462 ms | 243.468 ms | 128.745 ms | 114.715 ms |
| 16 | 7 / 16 | 73.385 ms | 73.412 ms | Unknown | Unknown |

Launch 16 used the ordinary example. Its two sends began 104.864147 ms apart. Suppose the server started waiting after the earlier attempt, observed the 100 ms floor and decided to retire strictly before the next attempt. Then it had at most **4.864146 ms** from the earlier attempt to start waiting. At least **26.587589 ms** of idle time must have elapsed by client verification. The interval is possible. No observation establishes that this ordering occurred. The final send call itself took 56.745 ms, so other orderings remain possible too.

[Lean](Timing.lean) proves the necessary and sufficient arithmetic condition for such a sample interval. Its upper bound includes the one-nanosecond strict inequality. The [runner](proof.py) uses both logged losses, the ordinary loss and the held control. It checks the recorded samples when present. For launch 16 it checks the last possible idle mark and rules out the next nanosecond. It assumes ordered samples, one uninterrupted idle interval and correspondence to the same request. It proves no fact about packet arrival, runnable delay, the kernel queue or the cause of the [earlier EOFs](../blood_recheck/integration.md).

## Cost and variability

Medians over four launches in each row. Different rows completed different amounts of work. These are measurements of an eight-client schedule on a shared host. They cannot rank the two builds.

| Build and writes | Server CPU ms | Peak KiB | Client CPU ms | p99 oversleep ms |
|---|---:|---:|---:|---:|
| Ordinary, whole | 52.50 | 2,300 | 135.15 | 11.37 |
| Traced, whole | 137.49 | 2,396 | 167.77 | 27.18 |
| Ordinary, split | 208.52 | 2,392 | 278.54 | 103.44 |
| Traced, split | 97.33 | 2,492 | 110.33 | 12.52 |

Server CPU is child user plus system time, including taskset, startup and termination. Peak RSS is Linux VmHWM sampled before termination. It excludes socket queues. Client CPU covers the Python workload. Oversleep is elapsed time around sleep minus 30 ms. It includes scheduling delay. The CSV also separates the waiter's start-to-worker-entry and worker-entry-to-verification times for traced launches. Reply percentiles cover successful follow-ups, measured from the suffix send for split GETs. Pause maxima exclude the first immediate follow-up.

## How to check the evidence

The [capture](run.py) at [bd78348](https://github.com/davidfowl/wirelab/commit/bd78348) paired CPUs 2 and 4, then shared CPU 2. The second pass reversed the order. Other jobs shared a four-CPU quota. The archive starts with binary hashes, revision, kernel, Python version and CPU settings. The hashes match the earlier [ordinary listener](../blood_recheck/integration.md) and [private probe](../blood_timing). Only the private copy logs workers. Its instrumentation and peer lookup can affect scheduling.

We compare monotonic nanoseconds on one Linux boot and time namespace. Python uses CLOCK_MONOTONIC. Reviewer `observer_review` checked the installed Blood runtime against [the clock source](https://github.com/anomalyco/blood/blob/e7dca729e184ff7cf081346f13fbd16dc12f0967/std/rt/sys.blood#L37-L57). A timestamp records a sampling point. It cannot time a socket operation exactly.

Reviewer `observer_review` independently replayed Lean and all nine tests at [778aa25](https://github.com/davidfowl/wirelab/commit/778aa25). Reviewer `batch_review` reproduced the CSV and all four totals. [Regression tests](test_report.py) now reject an EOF missing its send completion, a waiter started too early, contradictory waiter outcomes, impossible read-ahead and an early selection followed by a later close. Replay checks the stored observations. Only the live driver checks the response bytes.

```sh
source env.sh
pkg=tests.server.admission.blood_busy
python -m "$pkg.report"
python -m unittest "$pkg.test_report" tests.library.test_busy_progress tests.library.test_busy_timeline
python -m "$pkg.proof"
# Expected to exit unsuccessfully on the saved measurements.
python -m "$pkg.report" --require-progress
```

For new results use a clean Linux checkout, an unused output path, two permitted CPUs and the pinned toolchain. The driver locks port 18198 and retains workload failures. Keep the original measurements.

```sh
(cd examples/blood && blood build -o hello)
out=$(mktemp -d)/runs.jsonl.gz
python -m "$pkg.run" "$out" --cpus 2 4 --revision "$(git rev-parse HEAD)"
python -m "$pkg.report" "$out" --require-progress
```
