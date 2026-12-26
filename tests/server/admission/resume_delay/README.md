[Connection progress](../../../../spec/CONNECTIONS.md) / [#187](https://github.com/davidfowl/wirelab/issues/187)

# Where did the client cross 100 ms?

**569 of 574 long sleeps crossed 100 ms inside the interval around PyEval_RestoreThread.** The previous [wake marker](../sleep_return) could place that delay after native wakeup. The new markers narrow it to the call that restores the CPython thread state, including the two CPU samples and any scheduling delays. These clocks cannot isolate time waiting for the interpreter lock.

In the original two captures all 167,936 incumbent replies and all 32 waiter replies verified. No retries or unattempted requests. The [earlier losses](../receipt_order) came from different connections. This experiment does not close [#4](https://github.com/davidfowl/wirelab/issues/4).

## What happened on the integrated server?

At [96bc9e2](https://github.com/davidfowl/wirelab/commit/96bc9e2) on CPUs
2 and 4 the [first run](integration.jsonl) lost **seven whole GETs** in
the wake-only arm. Client 32 lost follow-up 20 in block 1. Six peers
lost follow-up 11 in block 3. These EOFs prevented 194 more attempts.
All seven native wake markers came within 45 ms of sleep start. The
worker selected and retired each slot 171–177 ms after sleep start,
before Python finished recording the sleep. The next attempts came
179.974–191.227 ms after previous verification. This arm has no restore
bracket. Neither the other arm nor a successful retry can diagnose which
part of the return to Python took that time.

| Capture | Verified incumbent replies | Waiters | Restore sleeps reaching 100 ms | Inside bracket | Of those, between poll and accept |
|---|---:|---:|---:|---:|---:|
| [Integration](integration.json) | 83,767 | 16 | 545 | 426 | 288 |
| [Rerun](rerun.json) with [all rows](rerun.jsonl) | 83,968 | 16 | 584 | 576 | 520 |

The unchanged workload ran twice during the Rattle bootstrap. Five and
six launches respectively saw shared throttling. The first capture and
raw replay both exited with failure. The second passed. Saved replay
checks the records, including the failed outcomes, and does not grant a
progress pass. The [regression](test_report.py) checks the seven worker
decisions against the client samples. The 100 ms diagnostic and server
floor remain unchanged.

## Two observations of the same workload

Each row combines four launches of the private [server probe](../busy_probe.py). Each launch runs 128 clients, an initial GET, 40 follow-ups per client and a separate waiter after a requested 200 ms. The split control puts the next request's first byte on the preceding write. A 30 ms sleep follows each successful follow-up. We exclude the final sleep without a subsequent attempt, leaving 19,968 pauses per row. All counts below use the original 100 ms diagnostic threshold. The server's idle rule starts separately at its own idle mark and uses 100 whole ticks.

| Capture | Write | Wake-only long sleeps | Restore run long sleeps | Crossing inside restore | Of those, between server poll and accept | Median wall / thread CPU in crossing brackets, ms |
|---|---|---:|---:|---:|---:|---:|
| [First](first.jsonl) | Whole | 0 | 95 | 94 | 59 | 172.262 / 0.455 |
| First | Split | 105 | 367 | 364 | 364 | 72.265 / 0.223 |
| [Repeat](repeat.jsonl) | Whole | 38 | 99 | 98 | 98 | 77.368 / 0.212 |
| Repeat | Split | 206 | 13 | 13 | 13 | 53.294 / 0.007 |

In the restore runs one long sleep reached 100 ms by the wake sample and four reached it after the closing marker. Among the 569 crossings in the bracket, three preceded the recorded server poll and 32 followed acceptance. The other 534 locate a single instant between poll and accept. They do not imply a continuously idle slot or a worker overlooking input. The split case already has a request in progress. The whole-GET client may also resume before a watcher selects that slot.

The [driver](run.py) alternates both write order and observer order. A single build of the server ran in both arms within each capture. The three managed binary hashes differ between [first](first.json) and [repeat](repeat.json). Both native libraries and the workload script matched. Measurements ran during other builds. The shared cgroup throttle counter increased in 15 of 32 launches. Coincidence with a specific pause is unknown.

| Capture | Write | Wake client / server CPU ms | Restore client / server CPU ms | Wake / restore waiter ms |
|---|---|---:|---:|---:|
| First | Whole | 789 / 577 | 879 / 617 | 1049 / 1132 |
| First | Split | 898 / 670 | 953 / 674 | 1058 / 1161 |
| Repeat | Whole | 787 / 544 | 644 / 493 | 1071 / 1024 |
| Repeat | Split | 882 / 602 | 793 / 537 | 1123 / 1091 |

Medians per launch. Both drivers use receive timestamps and server event recording. The wake-only driver lets ctypes release and restore the interpreter lock. The new [helper](helper.c) enters with that lock, explicitly detaches, sleeps to an absolute deadline and restores the thread state. This changes client execution and can change the request schedule. Busy-slot waiter durations are separate from the one-second admission target for idle slots. No timing or throughput ranking follows from these runs.

## What is checked?

- [Native controls](test_native.py) hold the lock from another thread for 120 ms inside or before the bracket. They also exercise interrupted sleep, errors and nested CPU samples. No holds run during capture.
- [Replay](report.py) validates each sleep inside the original Python samples. Each retained row carries the client index, next request number, sample, previous verification and next attempt. The sample holds start, entry, deadline, wake, optional restore start, restore end and inner thread CPU delta, then finish, in nanoseconds. The retained set covers every pause of at least 100 ms and any failed follow-up with a sleep. Replaying short intervals and validating the original worker logs requires the raw directory.
- [Lean](Restore.lean) checks the wall-time decomposition and the threshold premises on the original 569 crossings and 1,002 more at integration. If exact CPU time counts only a subset of running time, wall minus CPU gives an **upper** bound on off-CPU time. A lower bound needs an additional limit on unsampled running time. Neither an exact CPU total nor the bracket can distinguish blocking from runnable delay. The proof assumes comparable clocks and correctly associated samples. It does not verify CPython, the C helper or the recorder.
- Reviewer `replay151` independently reproduced both raw replays and ran the native controls and Lean at [b5ce52e](https://github.com/davidfowl/wirelab/commit/b5ce52e). Replacing each CPU delta with its wall interval passed the initial individual checks. The retained subset alone then reported 20.76 CPU seconds in a 1.16 CPU-second process. Replay now requires the retained sum to fit the sum over all brackets including trailing sleeps, which must fit the process CPU counter.

## Reproduce

From the repository root at 1b3bf8c plus this directory. Use Linux with GIL-enabled CPython and matching headers, a C compiler with GNU linker wrapping for the tests, the pinned .NET SDK and Lean. Choose two available CPUs. The original runs used the shared port lock on 18096. Keep the raw directory to inspect every interval. Live capture and raw replay return failure on lost replies or incomplete pressure evidence.

```sh
source env.sh
pkg=tests.server.admission.resume_delay
python -m unittest "$pkg.test_native" "$pkg.test_report"
python -m "$pkg.report"
work=$(mktemp -d)
python -m "$pkg.run" --keep "$work/data" --cpus 2 4
python -m "$pkg.run" --replay "$work/data" > "$work/replay.jsonl"
```

### Can a retained pause belong to a different request?

Each client runs its follow-ups in order. The first measured sleep
precedes follow-up 2. Each missing intermediate sleep takes at least
30 ms because the native helper waits for its absolute deadline. Check
that those sleeps fit between the preceding retained attempt (or launch
start) and the next retained verification. For example, follow-up 40
needs 38 preceding sleeps, at least 1,140 ms. At dfed829 replay accepted
that label just 423.638 ms into the first split restore launch. It also
accepted swapping labels 25 and 26 for client 0 in the second such launch.
These checks cannot identify a relabelled pause when the order and time
budget still fit. Only raw replay can check the omitted samples.

Reviewer `review139` independently reproduced the two saved captures
at 96bc9e2 and the reversed labels. Extending a retained sleep to 300 ms
also passed despite a maximum recorded pause of 134.704 ms. Replay now
checks the enclosing pause and the sleep overshoot separately against
the launch maxima, rounded to the same microsecond as the recorder.
The overshoot maximum can belong to a trailing sleep absent from this
subset.
