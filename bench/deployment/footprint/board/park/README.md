# What costs CPU before the first HTTP byte?

[Plan](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8146461904) · [Forward run](trials.jsonl) · [Reverse run](reverse.jsonl)

**CPU and allocation peaked at different points.** In 47 of 48 groups
with intermediate pauses, the largest CPU charge was already on the
clock at the first pause in the listener. In all 48 groups, the largest
allocation came later, between opening the stream and observing the
first pending zero-byte read. These are measurements of a diagnostic
build. Keep the shipping listener unchanged.

## How repeatable was it?

Each row reports the original and reversed launch orders. CPU and
allocation are arithmetic means per connection. Dial time is median
elapsed time on the client for all 1,000 connections. Open memory is
median proportional resident memory (PSS) before the third group's
first GET. It includes the effects of serving the first two groups.

| Path | Server µs/socket | Allocated B/socket | Client dial ms | Open MiB |
| --- | ---: | ---: | ---: | ---: |
| Watched | 42.47 / 61.09 | 2,519 / 2,520 | 130 / 1,130 | 24.66 / 24.65 |
| Portable | 41.69 / 45.78 | 2,691 / 2,692 | 86 / 97 | 25.06 / 24.40 |
| Watched with pauses | 45.82 / 53.79 | 2,730 / 2,730 | 83 / 97 | 27.18 / 27.41 |
| Portable with pauses | 55.47 / 57.05 | 2,927 / 2,926 | 91 / 92 | 24.84 / 24.43 |

Without the intermediate pauses the watched path allocated about 172
fewer bytes per connection. It allocated less in all eight paired
batches. This does not establish a reduction in retained memory.

The pauses changed arrival timing too. Dialing took over a second in
13 of 24 watched groups without them and 0 of 24 with them. The portable
counts were 5 and 2. The client records the entire dial wave. It cannot
tell us which socket waited or why. The first pauses occur before the
listener calls the transport wrapper. Treat this as a reason to measure
accept scheduling separately from HTTP work. A [backlog comparison](backlog/)
then varied only the queue setting on a single host binary.

## Which interval should we optimize?

The intermediate pauses add 8–9% to measured allocation. The median
paired change in setup CPU on the watched path went from +8.64% to
−14.65% when we reversed launch order. On the portable path it went
from +34.57% to +27.84%. Use the breakdown to choose experiments,
not to predict savings in an uninstrumented server.

| Ending observation | Watched µs | Portable µs | Watched B | Portable B |
| --- | ---: | ---: | ---: | ---: |
| Accepted | 36.19 / 41.66 | 41.16 / 39.02 | 626 / 626 | 625 / 626 |
| Empty | 0.70 / 0.76 | 1.87 / 1.54 | 17 / 17 | 17 / 17 |
| Admitted | 1.54 / 1.61 | 1.75 / 2.34 | 17 / 17 | 17 / 17 |
| Opened | 3.28 / 3.98 | 1.55 / 0.90 | 590 / 590 | 65 / 65 |
| Parked | 4.12 / 5.79 | 9.15 / 13.26 | 1,481 / 1,481 | 2,204 / 2,202 |

The first interval includes TCP and runtime work charged to the server,
accept completion, entering Serve and the first diagnostic suspension.
The last includes session initialization, cancellation registrations,
the idle slot's linked token and the transport read. On the portable
path it accounted for about 75% of allocation. On watched sockets it
accounted for 54%. No allocation here can be assigned to the read alone.

## Did the connections still serve HTTP?

For each order we launched the four configurations once per batch in
four batches. Within batches every ordered pair was adjacent once.
Each launch replaced its 1,000 connections twice. Each socket served a
first GET, 16 at the [original 50 ms cadence](../nginx/phases/) and a
final reuse GET. Both runs together checked 1,728,000 responses.

| Path | Late waves | Late GETs | Of those, before write | Final scheduled p99 ms |
| --- | ---: | ---: | ---: | ---: |
| Watched | 8 / 8 | 4,916 / 7,958 | 3,643 / 5,928 | 30.57 / 27.65 |
| Portable | 7 / 8 | 5,598 / 7,739 | 2,872 / 5,114 | 32.98 / 31.83 |
| Watched with pauses | 7 / 13 | 6,938 / 12,185 | 4,970 / 10,068 | 21.05 / 26.97 |
| Portable with pauses | 5 / 7 | 1,997 / 6,906 | 684 / 3,257 | 23.77 / 26.00 |

Counts cover 192 waves per row per run. Tail latency is the median of
the last group's p99 in four launches. No group recorded quota
throttling. All deadline misses remain in the results.

## How do we know when to send?

The [previous comparison](../nginx/phases/) waited for the OS to show
1,000 accepted server sockets. A descriptor can exist before the HTTP
loop starts. This time we also require each [instrumented listener](server.patch)
to report its first pending zero-byte read, after releasing its buffers.
The driver starts no GET until the supervisor sees the count and a
separate socket census. The release permits a positive read later. A
zero-byte readiness observation cannot establish EOF.

Both transports run the same .NET 11 Native AOT executable with runtime
async enabled. The default Linux path wraps a socket in WatchedStream.
The portable switch selects NetworkStream. The probe checks the type at
the first pending read. The builds use the same task, listener capacity
of 1,024 and deadlines. The seed PUT and startup are outside the measured
CPU interval.

Each group has 1,000 sockets. The [Go driver](client.patch) measures
elapsed time across all dials with four workers. The [supervisor](capture.py)
reads a separate server process CPU clock from before driver launch
until the parked observation. The common barrier includes a 10 ms wait
after the last arrival to let continuations unwind. It cannot guarantee
every awaiter is registered. No dial or sleep time is subtracted from server CPU.

## Where do the extra measurements land?

The [control loop](ParkControl.cs) samples cumulative managed allocation
and GC counts before dialing and again at each observation. The CPU
clock is read after each report. Formatting that report counts towards
the next allocation interval. The
instrumented variants with extra pauses stop all connections together.
The supervisor samples process CPU after receiving each report, then
signals the server to release the next phase.

| Interval ends at | Code reached since the last observation |
| --- | --- |
| Accepted | Entered the listener's Serve function after AcceptAsync |
| Empty | Resumed from the prior pause and reached another immediately |
| Admitted | Claimed the idle slot and set TCP_NODELAY |
| Opened | Created the stream, including registration for watched sockets |
| Parked | Started the HTTP session and observed a pending zero-byte read |

The two ordinary diagnostic runs omit the four intermediate pauses.
All runs include the counter reads, reporting code and first-read
instrumentation. The empty interval measures the cost of one particular
pause. Scheduling, GC and the number of live continuations change across
pauses, so subtracting a fixed overhead from every interval could mislead.

## What do the checks establish?

[Lean](Phases.lean) proves that differences between nondecreasing
readings sum to the full interval and subdividing an interval preserves
its total. The same arithmetic applies separately to allocation and CPU.
[Replay](report.py) checks each admission interval fits the enclosing
[process budget](../nginx/phases/Ledger.lean). Clock accuracy, placement
of probes and the relationship between memory allocated and retained
remain outside those proofs.

[Vigil](../../../../../spec/vigil/park.vigil) checks the order and size
of observations for one cohort. Its three deliberate mistakes release
GETs early, count 999 peers as complete or omit the empty barrier.
The [recording](../../../../../spec/vigil/traces/park.trace) holds 48
sequences in batch order. Reverse replay checks the actual launch order
before comparing the same sequences. Ticks represent observation order.
For example, the supervisor reads the dial completion message first.
Many sockets may already have been accepted by then. The model cannot
establish which kernel event occurred first or assign work to a thread.

## Reproduce

Use the [board toolchain](../#reproduce) on Linux x64 with CPUs 0 and 1
for the server, CPU 4 for the driver with one Go execution slot and
four CPUs of shared quota. The benchmark runs under the loopback port
lock. Each capture writes a new file. Keep other loads off these CPUs.

```bash
set -e
source env.sh
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2
d=bench/deployment/footprint/board/park
m=bench.deployment.footprint.board.park
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/park.vigil
python -B -m "$m.report"
python -B -m "$m.report" --reverse
python -B -m unittest "$m.test_report"

out=$(mktemp -d)
bash "$d/build.sh" "$out"
bash "$d/client.sh" "$out"
taskset -c 0,1 python -B -m "$m.capture" "$out"
python -B -m "$m.report" "$out"
mkdir "$out/rebuild"
bash "$d/build.sh" "$out/rebuild"
ln -s "$out/client" "$out/rebuild/client"
cmp "$out"/{,rebuild/}stock-ordinary/app/Apps
taskset -c 0,1 python -B -m "$m.capture" "$out/rebuild" --reverse
python -B -m "$m.report" "$out/rebuild" --reverse
```
