# How much of a small GET is waiting to be sent?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Starts](attempts.csv) · [Periods](samples.csv) · [Waves](waves.csv) · [Checks](test_report.py)

**The first GET waited 107.368 ms to start. The exchange took
2.246 ms.** Those times describe the same request in the first
fixed-length wave. The driver schedules all eight 4 MiB uploads first.
While it copies data into local socket buffers, the twenty GETs can
wait on the same event loop. Starting the clock at the GET call
misses this delay. Charging it to the server would also be misleading.

In 2,875 of 2,880 GETs the driver waited longer to make the call than
to complete the exchange. It started every GET before it checked the
first upload reply and finished 2,859 before the last. The slowest
exchange was 34.10 ms. The longest wait plus exchange was 170.942 ms.
Each column below measures its own event. Times are rounded separately.

**The server restored all 32 MiB of admission credit in all 144 waves.
Quiet RSS still rose after every period on each start.** Anonymous
memory accounted for all but 944 KiB in each of 48 quiet readings.
RSS cannot tell us how many of those pages held live buffers.

All 5,184 operations passed with zero refusals or errors. The live
command exited 1. All four starts missed the 10% cold growth limit.
Both fixed-length starts also missed the peak and full growth limits.
Both chunked starts met those two limits, one narrowly. Start 2 went
from 55,692 to 61,256 KiB between the two halves, a 9.991% rise.
The rounded 10.0% below can obscure that distinction.

| Start | Body | First quiet | Final quiet | Cold growth | Full growth | Peak | Ceiling |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | fixed | 37,368 | 69,856 | +34.4% | +12.9% | 69,856 | 67,268 |
| 1 | chunked | 37,572 | 65,304 | +33.9% | +4.7% | 65,304 | 67,272 |
| 2 | chunked | 32,956 | 61,256 | +49.6% | +10.0% | 61,256 | 67,268 |
| 3 | fixed | 31,268 | 81,988 | +88.4% | +12.0% | 81,988 | 67,268 |

Memory is in KiB. Each start completed 1,296 operations, including
720 independent GETs. CPU below is in µs per completed operation.
Server CPU includes startup, quiet intervals and shutdown. Client
CPU includes the sampler during active traffic. These intervals
differ and the GETs are cheaper than uploads.

| Start | Server CPU | Client CPU | Max exchange ms | Scheduled p99 ms | Longest scheduled GET in ms (wait + exchange) | Finished before last upload |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 2,450.9 | 1,245.4 | 27.38 | 114.782 | 128.932 (101.547 + 27.385) | 720/720 |
| 1 | 1,961.6 | 967.8 | 12.91 | 60.709 | 62.738 (59.368 + 3.370) | 719/720 |
| 2 | 2,253.0 | 1,105.8 | 32.01 | 79.218 | 79.276 (67.481 + 11.796) | 700/720 |
| 3 | 3,067.7 | 1,592.3 | 34.10 | 169.643 | 170.942 (164.263 + 6.679) | 720/720 |

During the first start, another agent ran a brief reuse check on
loopback. Treat the timings as observations on a shared host. The
next control is a dedicated GET driver in a different process, with
the same post-grant start signal. Keep the in-process clocks and
memory limits to find out how much earlier the GETs can be issued
and whether that changes memory recovery.

## What did each client wait for?

This repeats the rotating sockets from the [12-period experiment](../long_run/).
Four processes start cold, first fixed length then chunked, with the
second pair in reverse order. The [application](../../../../../src/rattle/checks/soak.rs)
uses the buffered handler, 64 workers, a 32 MiB admission budget and a
4 MiB per-body limit. The newer incremental handler API has a different
lifetime. These numbers concern the buffered path only.

The [driver](measure.py) records each wave as follows.

1. Reserve eight 4 MiB uploads with `Expect: 100-continue`. Confirm
   zero bytes of admission credit remain. Start the common clock.
2. Schedule the eight sends and twenty independent small GETs on
   the same event loop. For each GET, keep the delay until the call to
   `peer.get` and the subsequent time until its exact response passes.
   The exchange includes local scheduling and response checks.
   Neither clock isolates server execution.
3. Record when the driver checks the first and last successful upload
   replies. Each must contain the expected length and checksum. Vary
   the body across waves. A GET completed before the final upload
   reply is a client observation. It does not establish simultaneous
   handler execution.
4. Require a distinct successful GET on each upload socket, then full
   credit. Keep the same twenty GET sockets and the control connection.
   Replace the eight upload sockets between waves, requiring EOF first.
5. Close all peers after three waves. Apply the original quiet checks
   and sample RSS. The adapter's `/settle` returns empty content without
   forcing allocator cleanup. Repeat for twelve periods.

The [replay](report.py) requires all twenty clients in every wave,
recomputes each period's original rounded p50, p99 and maximum, and
checks the unrounded exchange against the existing two-second limit.
Scheduled time adds the two intervals of **the same GET**. It is
descriptive and does not replace that limit. Each 60-sample period's
p99 is its maximum under the original indexing rule. The scheduled p99
uses all 720 GETs in one start.

[Recovery.lean](../long_run/Recovery.lean) independently recomputes
the two growth decisions for each start. Both use a 10% ceiling. The
cold check compares the maximum in periods 2–3 with period 1. The full
check compares the maximum in periods 7–12 with periods 1–6. The peak
allowance is startup RSS plus 64 MiB. Sampling can miss shorter peaks.
Growth does not establish a leak. The model trusts the measurements,
the client checks and the compiler.

## Reproduce

Use Linux x86-64, Python 3.12, Lean 4.19 and native Rattle 3237c149.
Run the replay and negative controls on the saved records from the
repository root.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery.current_bursts
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```

For fresh results, use the following commands with the same source
revision. Record the live exit status even when replay succeeds.
An exit of 1 can mean a correctly recorded missed threshold.

```bash
git worktree add --detach ../burst-build bd5a7246
(cd ../burst-build/src/rattle && bazel build --lockfile_mode=error :soak)
app=../burst-build/src/rattle/bazel-bin/soak
cmp "$app" "$app.verdict"
out=$(mktemp -d)
status=0
taskset -c 2-4 python tools/netns.py python -B -m "$m.measure" "$app" "$out/run" || status=$?
python -B -m "$m.report" "$out/run"
test "$status" = 0
```

The recorded run used Python 3.12.14 on CPUs 2–4 on a shared Linux
host. The host denied network namespace creation. We coordinated with
the other agents, held the timing lock and used ephemeral loopback
ports without the launcher.

Bazel 9.3.1 produced the action graph with the module lock enforced.
The [graph audit](../../../../../evidence/check-rattle-plan.py)
checked the existing library dependencies. We ran the graph's native
interface, bodies, contracts, theorem and typing actions for `http11`
and the bodies, theorem, verdict and publication actions for `soak`.
The unchanged components and toolchain came from trusted caches.
The executable matched its verdict byte for byte before and after each
start. Its SHA-256 was
`132d6cde9f0ff0f5eea81c2e4e533e5b845521ee46f9ff308a86c712b25f0225`.
