# Where does the read suspend?

Every GET arrives in two pieces split inside `Host`. The same 64 GETs
run on each connection. Only the waits change. Both pieces can arrive
immediately (`inline`), the first can suspend (`first`), the remainder
can suspend (`field`), or both reads can suspend (`both`). The last
reply closes the connection, so this isolates the read paths **without
an idle EOF**.

[The driver](run.py) adds process CPU and exchange counters to the pinned
[SuspendedReadProbe](../../../../../../../csharp/SuspendedReadProbe.cs).
It checks the request, full response including Date, exact registrations
and resumptions, and all outcome counters. Each mode warms 128 connections,
then measures 1,024 connections. The six rounds use every order of the
three Release builds, one fresh .NET 11 process per build per round.
The mode order stays fixed. The library uses runtime async. JIT tiering
is off to reduce code changes within a run.

Allocation covers the driver thread. Continuations must resume on that
thread. CPU covers the whole process, including GC. Both include the test
driver. Compare builds within a mode. This measures a controlled stream,
with neither socket costs nor evidence of peak process memory.

From the repository root, use a fresh output directory and a quiet host.

```bash
m=bench.deployment.footprint.first_fill.writer.reconnect.frames.fragment.run
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m" build "$w"
taskset -c 0-3 python -B -m "$m" capture "$w" > "$w/trials.csv"
python -B -m "$m" report "$w/trials.csv"
```

[Recorded hashes](builds.sha256) identify the exact DLLs used here. Rebuilding
in a different directory can change those hashes. Replay the [recorded
rows](trials.csv) with `python -B -m "$m" report path/to/trials.csv`.
The replay checks the schedule, measured counts, read and suspension counts
and positive costs. The live executable checks the replies and metrics.

## Results

All 4,718,592 measured GETs passed. For each cell, allocated bytes per GET
were identical in all six launches. The last two columns are the medians
of within-round process CPU differences relative to stock.

| Pending reads | Stock B/GET | Idle B/GET | Caller B/GET | Idle Δ ns/GET | Caller Δ ns/GET |
| --- | ---: | ---: | ---: | ---: | ---: |
| Neither | 289.250 | 289.250 | 289.250 | −21.22 | −13.82 |
| First | 404.125 | 412.125 | 404.125 | +12.50 | +101.40 |
| Field | 580.125 | 588.125 | 644.125 | +56.37 | +149.10 |
| Both | 684.125 | 700.125 | 748.125 | −198.06 | −29.95 |

Moving the idle EOF decision to the caller eliminated the extra 8 bytes
when only the first read suspended. A suspension inside Host then cost
64 bytes extra, even when the first read completed immediately. This is
a cost per GET under these schedules. It does not identify a particular
runtime object. CPU varied substantially. With both reads pending,
stock ranged from 2.08 to 3.78 µs/GET and idle from 1.90 to 3.98.
