[C# worker example](../../../../../examples/blocking/) / [Issue #295](https://github.com/davidfowl/wirelab/issues/295)

# Should a host start workers it might never use?

**Keep eager startup for the two-worker example.** If a host allows
many more blocking jobs than it normally sees, `--on-demand` trades
some first-use delay for fewer idle threads. The server library and
its socket settings stay the same.

At a limit of 32, the on-demand host started zero workers before use,
one for the first call, and two at peak. After warming the sockets,
it used **753–1,080 KiB less proportional memory** in all four pairs
on the final build. At the end it used less in three pairs and **432
KiB more** in one. At a limit of two both modes eventually started
both threads and the ending difference ranged from −152 to +8 KiB.

## The first caller pays for startup

Medians of four fresh hosts per configuration on [the final build](final.jsonl.xz).
Setup times the pool constructor. First use measures the interval
from the client starting two owner requests until both reach the
server signal, with one using a blocking worker. The next stage
needs two workers. Repeat holds both again. These intervals include
transport and scheduling. The subsequent ping window starts later.

| Limit | Startup | Setup ms | First use ms | Grow to two ms | Repeat ms | Warm PSS MiB | Final PSS MiB |
|---:|---|---:|---:|---:|---:|---:|---:|
| 2 | Eager | 3.779 | 4.816 | 1.050 | 1.484 | 33.614 | 43.039 |
| 2 | On demand | 0.699 | 6.818 | 1.676 | 1.345 | 33.517 | 43.025 |
| 32 | Eager | 13.405 | 4.167 | 1.082 | 0.514 | 34.469 | 44.301 |
| 32 | On demand | 0.734 | 7.631 | 2.080 | 0.371 | 33.496 | 43.157 |

## Did unrelated requests get faster?

The results vary. The p99 below is the median across four processes
of the 254th sorted duration out of 256 scheduled pings during the
repeat stage. Deadline misses cover **all five stages**, 5,120 pings
per row. The last request in each 500 ms stage has less than 2 ms
before the shared deadline. All responses eventually arrived.

| Limit | Startup | CPU µs/exchange | Managed B allocated/exchange | Repeat p99 ms | Misses |
|---:|---|---:|---:|---:|---:|
| 2 | Eager | 1,629 | 432 | 4.205 | 16 |
| 2 | On demand | 1,776 | 435 | 38.731 | 11 |
| 32 | Eager | 1,714 | 433 | 6.189 | 4 |
| 32 | On demand | 1,697 | 432 | 13.015 | 0 |

The [first series](first.jsonl.xz) used the worker at `19a1c3b0`.
The final series used `eaa6a5e6` with the callback lifetime changes.
The 32-slot warm PSS difference favored on-demand startup in both
series. The first series' repeat p99 at 32 slots was 50.866 ms eager
and 7.253 ms on demand. That ordering reversed. These short windows
on a shared host cannot establish a throughput or tail improvement.
They exercise at most two simultaneous jobs. The [full-capacity
follow-up](saturation/) fills all 32 slots repeatedly and uses HTTP
to release them. Long-term retention remains open.

## What changes on the first call?

[BlockingWorkers](../../../../../examples/blocking/BlockingWorkers.cs)
reserves a credit with a zero-timeout wait. If all credits are held,
the caller gets a busy result. Otherwise it starts enough workers for
the current reservations before publishing the job. Startup is
serialized, so the first call at a new peak can also delay another
submitter. A startup failure returns the submitting job's credit.
Started threads live until the listener drains and the application
disposes the pool. There is no idle retirement.

The [TLA+ check](model/) explores three submissions and two credits.
A queue-length rule can miss jobs that have been admitted but have yet
to enqueue. The negative control fails with two jobs and just one
worker. The model treats the worker count update as one step. It assumes
eventual return and excludes disposal concurrent with submissions.

The [compiled checks](Checks/Program.cs) admit four jobs from sixteen
concurrent submissions. They also exercise recovery after cancellation
and exceptions. At capacity one, a separate check reuses the same
worker twice and asks whether a completed callback's payload can be
collected without submitting another job. The first revision failed
the new lifetime check. The revised loop restores its initial execution
context and releases the last callback while waiting for more work.
This test observes an object becoming collectible under forced GC.
It does not measure retained bytes across a full server.

## How we measured

Both series used .NET 11.0.1, SDK 11.0.101, Release with server GC
and the unmodified WireLab library. The client used Python 3.12.14 on
CPUs 0–1. The server used CPUs 2–3 on the same shared four-CPU Linux
quota. The [driver](run.py) rotates four configurations through all
four positions, one fresh server per configuration per round.

Each process warms 18 persistent connections. Two owner requests
either return immediately or wait on application workers. Sixteen
connections send 256 evenly scheduled pings per stage. There are five
stages per process.

| Stage | Jobs held | Ping window |
|---|---:|---:|
| Before use | 0 | 2,000 ms |
| First use | 1 | 500 ms |
| Grow | 2 | 500 ms |
| Repeat | 2 | 500 ms |
| After use | 0 | 6,000 ms |

The [host](Host/Program.cs) signals both owners' entry before the
client schedules pings. A dedicated driver thread releases the jobs.
Each stage uses one shared deadline for all its pings. The final
stage still has light HTTP traffic. The connections close on their
last exchange. Every process requires exactly 1,308 completions and
graceful drain. Stage CPU and managed allocation deltas include the
two owner requests, driver activity, runtime work and worker growth.
They exclude eager construction and warmup. Divide by 1,290 measured
exchanges per launch. Linux PSS apportions shared resident pages. Its
value can change with other processes on the same host.

## Replay and rerun

Run from the repository root. [replay.sh](replay.sh) runs the
[earlier Lean checker](../mixed/Backlog.lean) with its
explicit standby schedule. This checks recorded
latency arithmetic and deadline counts. It cannot verify the .NET
scheduler or the resource counters.

```sh
source env.sh
d=bench/csharp/cpu/readiness/standby
m=bench.csharp.cpu.readiness.standby
dotnet run -c Release --project examples/blocking -- --on-demand
dotnet run -c Release --project "$d/Checks"
python -m unittest "$m.test_report"
bash "$d/replay.sh"
bash "$d/model/check.sh" /path/to/tla2tools.jar
```

Allow about three minutes for a fresh capture. The Linux host must
allow private user and network namespaces and access to the child
process's `smaps_rollup`.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
dotnet build "$d/Host" -c Release --disable-build-servers -o "$work/out"
flock ../scratch/wire/timing.lock taskset -c 0,1 \
  unshare --user --map-root-user --net python tools/netns.py \
  python -m "$m.run" "$work/out/Standby.dll" > "$work/runs.jsonl"
python -m "$m.report" "$work/runs.jsonl"
```
