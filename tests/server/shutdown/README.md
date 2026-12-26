# Where did a stop spend its time?

For the three-writer case, [trace each write and its report](mixed_clock/). The same complete response and first status can accompany two different task outcomes.

In [#128](https://github.com/davidfowl/wirelab/issues/128), the .NET 11 adapter reported `draining` after 13.7 ms and `stopped` after 2,221.9 ms. The original 2,000 ms limit failed. An isolated repeat passed. Those two timestamps cannot tell us whether the delay occurred before cancellation, while waiting for the socket or after the listener returned.

On Linux, run from the repository root. Use a private loopback namespace where available. The schedule chooses a fresh port per trial.

```sh
python -m tests.server.shutdown.writer --runs 3
```

[The builder](probe.py) copies the library, [host adapter](../../library/csharp/ShutdownProbe.cs) and its project into a temporary directory. The only entry point runs this adapter. The copies include [timestamp probes](StopTrace.cs). They still use the real system clock, TCP listener and cancellation path.

The [driver](writer.py) calls the unchanged [shutdown schedule](../../../conformance/shutdown.py) with a fixed-length 16 MiB response and a reader that stops consuming bytes. When the client requests stop, there is a pending write. Grace is 1,000 ms and the scheduling allowance is another 1,000 ms. The portable check verifies that the writer was interrupted, the received prefix was nonempty and shorter than the full response, and the host reported zero successor dispatches. A normal pass also requires restarting on the same port.

## Read a row

Each line of standard output is JSON. `portable` retains the original pass or timing failure. The other stamps are relative to the first stop command. Python uses `monotonic_ns` and .NET uses Linux `Stopwatch`. We require nanosecond tick units and server samples between the client send and observation stamps. The portable timer starts just before the instrumented send, so its elapsed time may differ slightly.

- `received` marks the adapter consuming the command. `arm` and `armed` bracket the call to CancelAfter. Adding grace gives the nominal deadline interval in `due_ms`. Timer granularity and scheduling can affect actual delivery.
- `draining` and `observed` are client observations of the two host control lines.
- `cancel_callback` samples a callback on the shared deadline token. `write_observed` samples the continuation awaiting the writer task. Neither is a kernel timestamp.
- `joined` samples the continuation in `ListenGracefully` after awaiting `RunSlots`. The last slot can have completed earlier. `returned` records the adapter resuming after the listener task. The writer continuation and the listener can resume in either order.
- `ready` marks completion of the adapter's writer checks. `reporting` follows any deliberate delay. Trace output, the control pipe and client scheduling all contribute to the remaining time.

In the final two trials the driver deliberately delays slot release and then reporting in separate processes. In the last trial the adapter sleeps for 1,200 ms **after** checking the writer. We require the portable time check to fail, with `ready` before the limit and `reporting` after it. A different timeout or an already-late listener fails this control. A late ordinary stop also fails the command.

## Did socket disposal consume the missing time?

**The earlier 906.263 ms gap remains unattributed.** We can now split that interval in a new run. In 36 ordinary trials the largest measured interval around socket disposal was 1.128 ms. The largest interval around returning the 16 MiB response buffer was 363.054 ms. Each interval includes any time the worker was off CPU.

The private build at [7ac3f73](https://github.com/davidfowl/wirelab/commit/7ac3f73) uses the server at [7f29a6d](https://github.com/davidfowl/wirelab/commit/7f29a6d). Linux x86-64, .NET SDK 11.0.101, runtime 11.0.1, four-CPU quota. Each trial started a fresh process. The shared host also ran unrelated builds. The two sets below alternated which member of each pair ran first on CPU 0. The extra process competed on that same CPU. Other jobs could also run there. Values are portable stop times in ms, median and full range.

| Trials | No deliberate competitor | One competitor |
| --- | ---: | ---: |
| [Four pairs](results/pairs.jsonl) | 1,042.0 (1,016.0–1,176.4) | 1,042.5 (1,038.3–1,510.5) |
| [Twelve more pairs](results/repeat.jsonl) | 1,051.6 (1,028.6–1,530.6) | 1,115.3 (1,024.8–1,694.6) |

[Three additional stops](results/controls.jsonl) took 1,020.6, 1,126.3 and 1,014.9 ms. [An independent build](results/independent.jsonl) on CPU 3 took 1,641.6 ms. Every ordinary trial verified a partial body, zero successors and restart. All 40 recorded trials, including the four controls, received 3,768,320 matching body bytes before EOF.

### Which worker released the socket?

The observer matches the paused reader's local port to one of three accepted sockets. It checks the sequence below for the writer and independently checks each worker's session exit, disposal, release and exit order. The latest worker exit precedes resumption after `Task.WhenAll`. The writer was last in all 36 ordinary runs.

```mermaid
flowchart LR
    T[Transport await ends] --> B[Return response buffer]
    T --> P[Producer observes write]
    B --> S[Session ends]
    S --> D[Dispose socket]
    D --> R[Release slot]
    R --> W[Worker exits]
    W --> J[All workers joined]
    J --> L[Listener returns]
    P --> A[Adapter checks complete]
    L --> A
    A --> C[Client sees stopped]
```

The producer's `write_observed` marker can overlap buffer cleanup. In the independent run, cleanup started at 1,216.386 ms, the producer observed the result at 1,228.095 ms and cleanup finished at 1,579.440 ms. Adding separate durations from these two paths would double count time. The deadline callback and the client observing `draining` are also separate observations.

| Interval in the writer path | Median ms | Maximum ms |
| --- | ---: | ---: |
| Transport await ends to buffer cleanup | 3.825 | 92.108 |
| [Response buffer disposal](../../../src/csharp/ResponseBuffer.cs) | 8.264 | 363.054 |
| Buffer returned to HTTP session exit | 6.784 | 104.398 |
| Socket disposal | 0.068 | 1.128 |
| Socket disposed to slot released | 0.009 | 0.272 |
| Last worker exit to resumption after all workers | 0.633 | 14.486 |
| Adapter begins reporting to client observation | 7.847 | 51.239 |

These are differences of the stored ms values across the 36 ordinary trials. The last worker marker precedes completion of its task. The join interval includes that completion and scheduling the continuation. It does not isolate CPU time. The buffer is returned to the shared pool with clearing enabled. The runs cannot separate clearing from scheduling or justify changing that policy.

### Would a delayed stop still fail?

The portable observer allows exactly 2,000 ms. In one control each worker that reaches release after cancellation waits an extra 1,200 ms between socket disposal and release. In the other control the adapter waits 1,200 ms after its checks, before reporting. The driver requires a portable timeout and checks the interval containing the deadline. A control that was already late beforehand fails the experiment.

| Delay | Original run | Independent run | First marker after the limit |
| --- | ---: | ---: | --- |
| Before release | 2,243.9 ms | 2,314.8 ms | `released` |
| Before reporting | 2,291.9 ms | 2,221.3 ms | `reporting` |

[Lean](../../../lean/StopPhases.lean) proves that the first late marker follows a prefix of timely markers for any list of integer timestamps. Equality meets the limit. It also constructs two histories with identical writer and join times and different answers for when the limit was crossed. Replay recalculates the selected interval from the raw nanoseconds and checks it against the prefix specification. The proof assumes faithful markers for the interpretation of the result. The portable stopwatch starts slightly earlier and ends slightly later. Its own verdict still decides whether a trial passed.

```sh
source env.sh
python -m unittest tests.server.shutdown.test_writer
python -m tests.server.shutdown.writer --replay tests/server/shutdown/results/*.jsonl
python -m tests.server.shutdown.writer --runs 3
taskset -c 0,1 python -m tests.server.shutdown.contention --pairs 12
```

The original 2,221.9 ms failure and the 2,230.5 ms repeat below still count. No new ordinary failure identified a production change. To diagnose another miss, keep the JSON line, including `raw`, and replay it with `--replay`. The command checks all intervals before returning failure for a late ordinary trial.

## Measurements from two builds

The adapter and library sources at `8010223` were identical at `1f678fd`. On shared Linux x86-64 with .NET SDK 11.0.101 and a four-core CPU quota, A used the trial function directly during concurrent work. B ran the packaged command later, without deliberately adding CPU load. We did not reserve the machine. Each row used a new process. C marks the delayed control. All times are milliseconds.

| Trial | received | arm | armed | draining | cancel_callback | write_observed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A1 | 0.404 | 9.659 | 9.667 | 12.891 | 1030.855 | 1060.982 |
| A2 | 0.208 | 13.924 | 13.931 | 21.376 | 1020.597 | 1059.175 |
| A3 | 2.67 | 9.535 | 9.753 | 12.253 | 1009.691 | 1012.418 |
| AC | 3.186 | 8.929 | 8.935 | 9.781 | 1012.305 | 1018.975 |
| B1 | 0.236 | 4.735 | 4.783 | 5.992 | 1071.918 | 1150.014 |
| B2 | 0.942 | 14.715 | 14.723 | 18.379 | 1014.697 | 1022.937 |
| B3 | 0.936 | 7.579 | 7.641 | 13.099 | 1047.889 | 1088.819 |
| BC | 0.171 | 7.408 | 7.445 | 8.68 | 1007.404 | 1013.859 |

| Trial | joined | returned | ready | reporting | observed | portable |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A1 | 1130.992 | 1132.489 | 1134.953 | 1134.953 | 1141.153 | 1141.6 |
| A2 | 1106.703 | 1109.843 | 1113.483 | 1113.484 | 1189.463 | 1189.5 |
| A3 | 1016.224 | 1016.857 | 1017.63 | 1017.63 | 1020.503 | 1020.5 |
| AC | 1045.195 | 1046.934 | 1048.756 | 2248.936 | 2255.363 | late |
| B1 | 1468.133 | 1470.734 | 1474.873 | 1474.873 | 1487.816 | 1488.0 |
| B2 | 1032.03 | 1034.573 | 1037.015 | 1037.015 | 1045.83 | 1045.8 |
| B3 | 1225.451 | 1228.767 | 1232.083 | 1232.083 | 1245.424 | 1245.5 |
| BC | 1017.363 | 1019.377 | 1020.193 | 2230.228 | 2624.692 | late |

The portable check rejected AC at 2,255.4 ms and BC at 2,624.9 ms. In BC the listener returned after 1,019.377 ms. Even after the deliberately delayed adapter began reporting, another 394.464 ms elapsed before the client observed the line. This last interval includes writing the trace itself.

All six ordinary trials passed. In B1 the writer continuation ran 318.119 ms before the slot join. This is a measured interval across multiple operations, including scheduling. We cannot infer which operation took that time. The original 2,221.9 ms failure had no trace, so [#128](https://github.com/davidfowl/wirelab/issues/128) remains open. A matched trial with controlled competing CPU work and a trace from a naturally late stop would narrow the explanation.

## What if the observer and the server compete for CPU?

A separate checkout at `8053f90` repeated the three ordinary stops and the delayed report. The listener had returned at 1,140.178 ms in the altered run. The unchanged check failed at 2,353.3 ms. This confirms that a late report alone can produce the symptom.

For a different experiment, use [contention.py](contention.py). It builds once, then pins each trial to the first CPU in the caller's affinity mask. The listener and the Python observer inherit that same mask. Alternate which member of each pair runs with one extra runnable Python process on that CPU. The competitor has a 30-second lifetime bound and stops when its trial ends. No artificial reporting delay is applied. A missed target fails the command after it reports the remaining pairs.

```sh
python -m tests.server.shutdown.contention --pairs 3
```

On shared Linux with .NET 11.0.101, CPU 0, the first pair reproduced a miss. These times are milliseconds from the observer's stop command. The last column uses the portable timer's own start and end.

| Pair | Competitor | Callback | Write continuation | Resumed after slots | Resumed after listener | Portable stop |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Off | 1047.731 | 1103.722 | 1274.656 | 1279.144 | 1303.6 |
| 1 | On | 1122.656 | 1278.573 | 2184.836 | 2187.228 | **2230.5** |
| 2 | On | 1038.662 | 1340.061 | 1522.166 | 1531.753 | 1567.4 |
| 2 | Off | 1013.175 | 1019.315 | 1024.133 | 1024.846 | 1031.6 |
| 3 | Off | 1006.881 | 1012.116 | 1022.695 | 1024.340 | 1034.7 |
| 3 | On | 1054.703 | 1098.956 | 1231.139 | 1237.812 | 1268.2 |

In the missed run, the command arrived at 0.128 ms. The derived deadline was between 1,017.455 and 1,017.461 ms. The writer continuation ran 906.263 ms before the continuation after `RunSlots`. That includes scheduling and any cleanup still in flight. The stamps cannot assign all of that time to one worker or one await. By the time the adapter resumed after the listener, the budget had already elapsed. Delaying the report alone cannot explain this particular miss. The original run had no such internal timestamps.

With a fresh build and `--pairs 4`, the original check passed eight times. Without the competitor, stop took 1,241.6, 1,138.7, 1,725.6 and 1,046.5 ms in pair order. With it, stop took 1,031.9, 1,052.1, 1,051.6 and 1,077.1 ms. No CPU was reserved from other jobs. The slowest repeat had no deliberate competitor. These seven pairs help locate outliers. They cannot establish causality or bound stop time.
