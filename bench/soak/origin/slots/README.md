[Small origin behind nginx](../) / [#483](https://github.com/davidfowl/wirelab/issues/483)

# Does 64 mean the same thing on each origin?

**64 admitted connections.** The [C# app](../../csharp/Program.cs)
takes a connection limit as its second argument. On [Blood](../../blood/main.blood)
and [native Rattle](../../../../src/rattle/checks/soak.rs) that argument
counts workers. The [nginx workload](../proxied.py) now supplies a fourth
argument to both native apps. Direct and nightly runs still use three
arguments and keep the old defaults.

## What did the waiting GET see?

Directly connect to each origin. Wait for a 100 on every eight-byte
upload and withhold each body. With a spare slot the GET must finish
before any body is sent. With all slots occupied it must send no data
or EOF for 250 ms. Send one body. Verify both responses including EOF
before releasing the other uploads. Check every checksum, the final
32 MiB of credit and graceful shutdown.

| [First check](first.jsonl) | 8 of 9 slots | 8 of 8 | 64 of 64 |
|---|---:|---:|---:|
| C# | 23.71 ms | 23.48 ms | **1,431.28 ms** |
| Blood | 0.57 ms | 4.97 ms | 5.25 ms |
| Native Rattle | 0.93 ms | 1.43 ms | 1.43 ms |

The [first driver](https://github.com/davidfowl/wirelab/commit/2c3725c2e42d69ce6b7e58ce68891c760731d0cd)
timed from sending the GET with a spare slot or sending the first body
when full. It read the upload reply before checking the waiting GET.
**C# missed the one-second limit at 64.** All 64 uploads finished and
credit returned. The timing assertion skipped the shutdown check, so
`drained: false` here means unobserved. The other eight checks passed.

| [Concurrent reads at 64](concurrent.jsonl) | First upload checked | GET checked | Dial to GET including quiet interval |
|---|---:|---:|---:|
| C# | 31.21 ms | 34.73 ms | 287.94 ms |
| Blood | 11.40 ms | 12.91 ms | 264.83 ms |
| Native Rattle | 0.98 ms | 1.28 ms | 252.50 ms |

The [second driver](https://github.com/davidfowl/wirelab/commit/16bf7f47da90e7fd0c95dd316c5d4b6bb520f0c1)
observed each reply independently from the start of the release step.
It scored both the later completion and the whole dial-to-GET interval
after shutdown. All three drained. This single diagnostic cannot explain
the first delay. Keep that miss for the candidate check under [#9](https://github.com/davidfowl/wirelab/issues/9).
Neither client clock identifies the instant a server freed its slot.
The [queue model](../../../../spec/vigil/queue_capacity.vigil) checks
[ordering and progress](../../../../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full)
on finite schedules. These times are observations outside the model.

## Repeat on the next candidate

Build the [load apps](../../progress/#repeat) at the same revision as
the libraries. Record their digests and runtime settings. The standard
command runs the spare control and both full checks with concurrent reads.

```sh
source env.sh
for server in 'C#' Blood Rattle; do
  python3 -B tools/netns.py python3 -B -m bench.soak.origin.slots "$server"
done
python3 -B -m unittest bench.soak.origin.test_slots
vigil/bin/vigil check spec/vigil/queue_capacity.vigil
```

**Local controls, 30 December 2026.** [Application hashes](SHA256SUMS)
matched before and after. C# used the unchanged b0365fd0 assemblies on
.NET 11.0.1 with `DOTNET_PROCESSOR_COUNT=2`. Blood 0.0.19 built the
updated app. Native Rattle 3237c149 rebuilt the library and app using
cached dependency outputs and recorded compiler actions after the clean
Bazel attempts ran out of space. Its executable matched the verdict.
All three also passed the [original route check](../../rattle/routes.py)
with three arguments. These are single runs on private loopback without
nginx, resource isolation or paired release builds. No speed ranking or
release decision follows.

## How many workers does a 64-slot origin need?

**Eight is worth testing on the target host.** With the same native
Rattle program and 64 slots, eight workers kept peak RSS within the
[origin budget](../#proposed-limits). The 64-worker run exceeded it by
5,624 KiB. The worst period's small GET p99 was higher with eight.
Keep the 64-worker result and the current release settings.

| [Four periods per process](workers.csv) | Peak / limit MiB | Final quiet MiB | Server CPU seconds | Checked successes | Refused | Worst period p99 |
|---|---:|---:|---:|---:|---:|---:|
| 64 workers | 71.25 / 65.75 | 45.54 | 36.15 | 37,574 | 147 | 183.82 ms |
| 8 workers | 36.85 / 65.29 | 7.61 | 39.32 | 40,753 | 180 | 236.99 ms |

On 31 December 2026 we ran the [mixed driver](../../run.py) directly
on private Linux loopback. Each process ran four six-second periods.
All 20 steady clients progressed in each period, no response check failed,
32 MiB of credit returned each time and both processes drained.
The ceiling was startup RSS plus 64 MiB throughout. The driver and
server shared CPUs 2–4. The test ran 64 workers first, then eight.
Clients issued more work as responses arrived. Neither CPU totals nor
p99 establish a ranking from one pair on a shared machine.

In a separate [full-slot check](../slots.py) with eight workers,
all 64 uploads reached Continue. One release let the waiting GET
finish in 0.948 ms from the trigger, 252.142 ms from dial. The host
reported 66 completions and no other outcomes, restored all credit
and drained. This checks whether fewer workers can keep all slots busy.

The recorded pair used the [ed17ede0 driver](https://github.com/davidfowl/wirelab/blob/ed17ede0/bench/soak/run.py)
with the worker and slot arguments supplied at launch. We verified the
executable and arguments in procfs each period and added those limits to
the CSV. The [program hashes](../../../../evidence/server_build/536dad52/slots.jsonl)
match the development hosts. To reproduce with the built-in options,
run both commands even if the first reports a miss.

```sh
python3 -B tools/netns.py taskset -c 2,3,4 python3 -B -m bench.soak.run \
  --servers Rattle --origin-limits --periods 4 --seconds 6 --csv full.csv
python3 -B tools/netns.py taskset -c 2,3,4 python3 -B -m bench.soak.run \
  --servers Rattle --origin-limits --control-workers 8 --periods 4 --seconds 6 --csv reduced.csv
```

[Launch checks](launch.csv) used one three-second period on CPUs 0–1
with the new options for all three hosts and the Rattle control.
An empty worker column means .NET schedules the work. Nightly runs keep
their original arguments and columns. None of these runs includes nginx,
a separate driver or sustained qualification.

## Where did the C# waiter spend its time?

In [one instrumented run](csharp-clock.json) of the 64-slot check,
the first slot returned 83.163 ms after the trigger. Its next
`AcceptAsync` returned 0.135 ms later. Another 271.042 ms elapsed
before the server called `Shutdown(Send)`. The driver observed GET
headers at 369.416 ms and EOF at 490.797 ms, 744.993 ms from dial.
All 66 exchanges completed, credit returned and the process drained.

We instrumented a temporary copy of [RC7](https://github.com/davidfowl/wirelab/blob/536dad52/src/csharp/Server.cs)
on .NET 11.0.1 with two processors on CPUs 0–1. We captured
`Stopwatch.GetTimestamp()` in preallocated arrays around release and
send shutdown, after accept and at read EOF, writing after drain.
Python and .NET used Linux monotonic nanoseconds. Values are relative
to the driver sending the first body. Only one of the 64 occupied slots
returned before the GET finished and only that slot accepted a new
connection. A null read EOF means no server-side EOF mark.
These intervals include scheduling and client delays. The original
1,431 ms miss has no server timestamps and remains unexplained.

## Can the driver miss a deadline after the response arrives?

**Yes.** We delayed only the code that checks the waiting GET by
1.05 seconds. A separate thread polled the same socket for Linux
`POLLRDHUP` without reading any bytes. It observed the remote half-close
within 37 ms. The GET check still missed its deadline.

| [Time after the release trigger](observer.jsonl) | First slot released | GET accepted | Half-close observed | GET checked |
|---|---:|---:|---:|---:|
| Prompt | 53.146 ms | 53.196 ms | 57.671 ms | 56.173 ms |
| Delayed check | 34.741 ms | 34.782 ms | 36.457 ms | 1,053.014 ms |

These two runs used the same instrumented C# binaries as the trace above
on private loopback. Each host completed all 66 exchanges, returned
32 MiB and drained. The observer can run late too, as the prompt row
shows. Its time is an upper bound on arrival. Only a timely observation
and a subsequently validated response can establish a client-side delay.
The original 1,431 ms miss lacked this observation and remains open.

[Run the diagnostic](../waiter_clock.py) on Linux with an ordinary
load app that reports outcomes. The second command is a negative control
and succeeds only if the client misses the deadline while the independent
observer sees the half-close within the original budget. The ordinary
check always rejects a missed deadline.

```sh
python3 -B tools/netns.py python3 -B -m bench.soak.origin.waiter_clock 'C#'
python3 -B tools/netns.py python3 -B -m bench.soak.origin.waiter_clock 'C#' --delay-control
```

The [ordinary .NET 11 development app](dotnet.jsonl) also passed the
prompt check and detected the deliberate miss. On CPUs 0–1 the prompt
GET checked at 111.75 ms. With the delay enabled the observer saw the
half-close by 37.24 ms and the checker finished at 1,063.81 ms. Each
host reported 66 completions, returned all credit and drained. These
[JIT binaries](../../../../evidence/server_build/536dad52/slots.jsonl)
ran with `DOTNET_PROCESSOR_COUNT=2`. No Native AOT build was tested here.
