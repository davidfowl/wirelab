# Does a shorter idle wait help Native AOT?

**The split process held less memory after sustained GETs in every
round.** The median of six paired comparisons was 35.8% lower. Server
CPU per GET remained inside the project's 10% comparison band. First
group p99 was worse. Keep the [shipping listener](../../) unchanged.

The [JIT experiment](../) moved the wait for the next request into a
smaller method. The full exchange begins when input is available.
Both variants still perform zero-byte reads and return the same pooled
buffers on suspension. Here the .NET 11 compiler produced native Linux
x64 executables from the [same two sources](../build.py).

## What the process held

Median proportional set size in MiB. Each row compares six launches per
column. Repeat runs the stock executable again. The first three rows
come from [separate idle processes](idle.jsonl). The last three track
[one process per launch](trials.jsonl) across groups of fresh sockets.

| Sample | Stock | Split | Repeat |
|---|---:|---:|---:|
| Before connections | 7.356 | 7.345 | 7.366 |
| Waiting for first GET | 10.999 | 10.849 | 10.993 |
| Between two GETs | 11.019 | 10.870 | 10.999 |
| After group 1 | 23.938 | 15.541 | 23.800 |
| After group 2 | 41.229 | 30.515 | 40.614 |
| After group 3 | 50.625 | 27.556 | 49.809 |

The difference between idle builds after one GET was only about
0.14 MiB. The [Python driver](../../../idle.py) checked 36,000 replies
on `/control/links` across these runs. The idle file's `client` hash
identifies the active client in the same build set. Only the active
experiment ran that executable.

For each active round, sum its three end samples for each build and
divide the split sum by the mean of the two controls' sums. Every
sample is taken with 1,000 sockets still open. Report the median of those
six ratios. This gives equal weight to each round. The [report](report.py)
also keeps the largest sampled values and the readings one second after closure.

Process memory can fall as the collector runs and pages are released.
Group 3 used less memory than group 2 in some split runs. These snapshots
include uncollected objects, pools, stacks and native pages. They cannot
tell us how much live memory one Native AOT continuation requires. The
400-byte saving per warmed connection in the previous experiment came
from managed graphs of JIT processes.

## How quickly did requests complete?

All **5,184,000 timed GETs** passed. The [client](../../../../../scale/active/main.go)
warms each socket once and checks the three-byte body on the same socket
in 96 successive waves. Each wave waits for all peers. Six rounds cover
every order of stock, split and repeat. Each launch serves three groups
of 1,000 connections. A fresh group shares the process with earlier
groups, so comparisons pair whole launches within each round.

| Build | GET/s | Server CPU µs/GET | Release p99 ms | Dispatch p99 ms | Exchange p99 ms |
|---|---:|---:|---:|---:|---:|
| Stock | 147,473 | 10.81 | 11.96 | 5.16 | 9.58 |
| Split | 152,904 | 10.40 | 11.30 | 5.35 | 8.86 |
| Repeat | 149,068 | 10.78 | 11.33 | 5.41 | 9.27 |

CPU divides summed server process time by checked responses. The other
columns show medians of 18 group results per build. Dispatch measures
the wait from wave release to the client's write. Exchange goes from
that write through checking the reply, including loopback and client
work. Release covers both. Each p99 is computed separately.

First group release p99 rose to 12.851 ms from 11.284 and 11.085 ms in
the two controls. The median paired CPU changes were −0.34% in the first
group, −8.04% in the later groups and −6.93% overall. One round cost
14.25% more CPU overall. All three medians count as ties under the
[scale study's rule](../../../../../scale/targets/). The Lean check
classifies the exact ratios supplied by the report. It trusts the
measurements and the pairing. These are short runs on a shared host.
Deployment budgets remain [open](../../../../../../docs/READINESS.md).

## Where did allocation change?

The [four-sender probe](probe.py) runs a separate application with
1,000 open connections and three rotated launch orders per size. Each
launch checks 12,000 warmup GETs, 20,000 timed replies and one final
reply on every original socket. All **360,000 timed replies** passed
without reconnects. The numbers below are medians of three launches.

| Reply | Build | Allocated B/GET | CPU µs/GET | p99 µs | PSS MiB |
|---:|---|---:|---:|---:|---:|
| 3 B | Stock | 385.20 | 10.66 | 207.9 | 17.91 |
| 3 B | Split | 288.36 | 11.32 | 174.8 | 15.58 |
| 3 B | Repeat | 384.36 | 11.52 | 200.1 | 17.87 |
| 64 KiB | Stock | 388.65 | 24.47 | 434.8 | 18.75 |
| 64 KiB | Split | 289.50 | 24.02 | 342.8 | 16.10 |
| 64 KiB | Repeat | 384.36 | 21.95 | 293.4 | 18.70 |

Managed bytes allocated per checked response fell by 24.7–25.4% across
the [six pairs](prompt.jsonl). This repeats the allocation result from
the JIT probe. CPU moved in both directions. The collection counters
belong to this probe alone. The store's memory history above cannot
be attributed to a particular collection from these counters.

## What ran

[build.py](build.py) checks the Native AOT compiler's actual library
input, dynamic code setting and server GC option. The compiled retry
check from [link.py](../link.py) runs against the split library passed
to the compiler. The executable and detached symbols must agree on
build ID. Both builds have runtime async entry and resume symbols for
Session, RequestLine and Fill. Only split has ProcessRequest. The active
driver checks the executable of each running store against its digest.

Both stores passed the suffix, pipeline, replacement, length, bodyless,
trailer and Link checks and 16 histories each. [check.py](check.py)
published separate native probes with dynamic code disabled. Both passed
the 13 schedules. Deliberately skipping the second prefetch after an
empty line changed just the EOF case, as [First.lean](../First.lean)
predicts. The native compiler, runtime and operating system remain
trusted. The existing head and EOF proof connections still need rebuilding
before the split can ship. This leaves [#296](https://github.com/davidfowl/wirelab/issues/296)
open.

## Reproduce

Replay the archived aggregates from the repository root.

```bash
source env.sh
mod=bench.deployment.heap.sustained.parked.native
python -B -m "$mod.report"
python -B -m unittest "$mod.test_native"
```

For fresh results use Linux x64 with SDK 11.0.101, runtime 11.0.1,
Go 1.27.5, Lean 4.19, g++ and binutils. The source archive is pinned
to 7b391216. Run on an otherwise quiet machine. The original store
and client shared CPUs 0–4 with a four-CPU quota. The allocation
probe used CPUs 0–1 for the client and 2–3 for the server. Build
outside the network namespace. Keep build products private.

```bash
set -e
umask 077
work=$(mktemp -d)
dotnet build verification/inspect -c Release --disable-build-servers
python -B -m "$mod.build" "$work"
python -B -m "$mod.check" "$work/scripts"
python -B -m "$mod.probe" "$work" build
run_native() {
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py python -B -m "$@"
}
run_native "$mod.run" "$work" check
run_native "$mod.run" "$work" active
run_native "$mod.run" "$work" idle
run_native "$mod.probe" "$work" measure
python -B -m "$mod.report" "$work"
```
