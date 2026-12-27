[.NET CPU experiments](../) / [Issue #295](https://github.com/davidfowl/wirelab/issues/295)

# How long can a readable request wait?

**In one run the server socket had bytes by 0.095 ms. The pending
read resumed at 935.286 ms.** The application entered its handler at
935.402 ms and the client checked the entire reply by 937.004 ms.
Two other requests were waiting synchronously on .NET pool workers.
Their release came at 2,000.747 ms, well after this reply.

This explains why moving a blocking call onto the shared pool can
still leave an unrelated request waiting. Prefer asynchronous I/O.
For an unavoidable synchronous dependency, try the [bounded worker
example](../../../../examples/blocking/). It also checks overload and
recovery through the unmodified public HTTP API.

[Repeated traffic](mixed/) shows what happens to later requests on the
same connection. In the first capture, 3,403 scheduled pings could
not start by the deadline because a previous reply was outstanding.

[When to start workers](standby/) measures the cost before any job,
on first use, and after the dependency goes quiet. The original
capture here used the eager worker at `21b13cd6`. New builds link
the current sample. Keep the measurements separate.

## Which probes met their deadline?

Each cell counts independent processes. Each process sends one measured
probe over a warm connection. The deadline starts just before the driver
sends it and ends at the nominal hold duration. Success requires a
checked 200 response, the expected body and EOF.

| .NET pool | Handler wait | Within 500 ms | Within 2 s | Slowest verified reply across both groups |
|---|---|---:|---:|---:|
| Default | Synchronous | 4/8 | 2/2 | 937.004 ms |
| Default | Asynchronous | 8/8 | 2/2 | 6.543 ms |
| Default | Dedicated threads | 8/8 | 2/2 | 7.473 ms |
| Two workers | Synchronous | 0/8 | 0/2 | 2,016.043 ms |
| Two workers | Asynchronous | 8/8 | 2/2 | 22.894 ms |
| Two workers | Dedicated threads | 8/8 | 2/2 | 5.997 ms |

The [earlier dispatch experiment](../../DISPATCH.md) had one blocking
callback and eight probes. All eight progressed with the default pool.
Here we deliberately use **two** callbacks and **one** probe. In the
two-worker control every synchronous probe resumed after the release
stamp. All ten eventually finished. These timings describe a specific
schedule on shared hardware. They provide no p99 estimate or bound.

## Separate the clocks

1. Warm three TCP connections with one GET each. On the probe connection
   [a disposable library copy](build.py) signals just after seeing an
   incomplete read and before awaiting it. The probe retains the original
   read window and cancellation token.
2. Send two independent requests. Each callback signals just before
   waiting. We check the wait site and, for blocking calls, distinct
   threads. Signaling does not establish the instant a thread parks.
3. A separate driver thread sends the probe and half-closes its write
   side. In half the runs it then samples the server socket's
   `Available` count once. A positive sample timestamped before
   resumption establishes that bytes were visible by that point.
   A missed observation or a blind run records −1.
4. Record when the positive read resumes, when the handler starts and
   when a separate client thread verifies the response. Record the
   release stamp just before signaling the two waiters. Driver delay
   never extends the nominal deadline. All times in [runs.csv](runs.csv)
   are nanoseconds relative to the send start, except `window_ms`.
5. Require six completed exchanges, zero other outcomes and a drained
   listener. In dedicated mode also require refusal at capacity and
   successful admission after release.

There were 21 positive observations in 30 attempts, including all five
synchronous two-worker trials. For the 500 ms default synchronous case,
3/4 observed and 1/4 blind runs finished in time. Keep the split visible.
The sample can perturb scheduling. The gap from a positive sample to
resumption includes any intervening socket processing and scheduling.
It cannot identify packet arrival, continuous readability or the time
spent waiting specifically for a worker.

The [TLA+ model](model/) checks the fixed-pool case with and without
an independent release. The [executable probe](Program.cs.in) replays
the two waits, pending work and external recovery. Default pool growth
is outside the model. Neither the probe nor the model attributes the
[ordinary store's latency tail](../runnable/tail/RECEIVE.md) to a
blocking dependency. That workload has no such deliberate waits.

## Reproduce

The capture used WireLab `5e72dc6e`, .NET SDK 11.0.101, runtime 11.0.1,
server GC, Release, shared Linux and two CPUs from a four-CPU quota.
Client and server share a process and CPU affinity. Each launch uses
a fresh runtime. Four 500 ms rounds and one 2 s round vary order in
[run.py](run.py). Run from the repository root.

```sh
source env.sh
m=bench.csharp.cpu.readiness
d=bench/csharp/cpu/readiness
python -m "$m.report" "$d/runs.csv"
python -m unittest "$m.test_report"
dotnet run -c Release --project "$d/worker"
dotnet run -c Release --project examples/blocking
bash "$d/model/check.sh" /path/to/tla2tools.jar
```

For a new capture, choose two available CPUs. The command uses Linux
user and network namespaces to isolate loopback traffic. Keep the CSV
even when a deadline check fails.

```sh
work=$(mktemp -d)
python -m "$m.build" "$work"
mkdir -p ../scratch/wire
flock ../scratch/wire/timing.lock taskset -c 2,3 \
  unshare --user --map-root-user --net python tools/netns.py \
  python -m "$m.run" "$work" > "$work/runs.csv"
python -m "$m.report" "$work/runs.csv"
```

The report separates reads and replies before the actual release stamp
from replies within the deadline. It rejects missing trials, clock
inconsistencies, missed async or dedicated deadlines and inconclusive
starvation controls. Default synchronous timing remains descriptive.

## Would a lost slot pass?

Yes, with the original [single follow-up](https://github.com/davidfowl/wirelab/tree/21b13cd6/examples/blocking).
After the first two jobs, that example required just one more successful
job. A reviewer pointed out that one surviving slot would suffice.

To check this, build a disposable copy of each example. In
`BlockingWorkers`, add an `int finished` field. Replace only the
`available.Release();` immediately before `completion.SetResult();`
with the following line. This withholds the first successful credit.

```csharp
if (Interlocked.Increment(ref finished) > 1) available.Release();
```

The altered single follow-up passed. The current example closes the
gate and requires another full batch. With the same change one request
got an unexpected 503 and the example failed on cleanup. The unaltered
example passed ten repetitions with both batches. The sample checks
two successive batches, leaving sustained admission and fairness open.
