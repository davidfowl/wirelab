# Can a quiet connection give back its read buffer?

[Memory target #296](https://github.com/davidfowl/wirelab/issues/296) · [Writer comparison](../capacity/) · [Source](../../../../src/csharp/Wire.cs)

**Historical input-only experiment.** The [current listener](../../../deployment/heap/sustained/)
also releases completed response and partial-line storage. These older
build scripts use Git revision `83a89442` to keep the pre-watcher reader
in both arms. Fetch that revision before rebuilding.

With 1,000 open connections the
experiment used less memory than both launches of the unchanged server
in all twelve steady comparisons and six bursts. The CPU measurements
do not establish that the next request costs the same. Under the burst,
even the unchanged server used 83 and 50 µs per GET in the two control
series. The memory target against nginx remains open.

The [smaller first read](adaptive/) tests a different tradeoff.
It keeps the array between requests and grows it on a full refill.
It reduced memory use in both runtime-async workloads. The p99
result depended on the workload and client scheduling.

## What does one socket own?

The [candidate](build.py) changes only a temporary copy of the C# reader.
Before a request starts, a listener-owned socket can wait with an empty
destination. If that wait suspends, the connection returns its cleared
8 KiB array. The pool can reuse it. An immediate completion keeps the
array. The readiness result cannot indicate EOF because the destination
had length zero. The existing positive-size read still decides.

Three details matter for HTTP/1.1 persistence.

1. Serve any buffered suffix first. Returning the array early can lose
   the first byte of the next pipelined request.
2. Keep the array after the first byte, including across a pause in a
   split request. Only the listener has a slot to retire. A borrowed
   Stream keeps the old behavior.
3. Reacquire the array even when the wait is cancelled. Under the
   [idle policy](../../../../spec/CONNECTIONS.md) the worker may still
   read queued data once under the original header deadline.

The [lease audit](audit.py) held eight sockets open. After their first
GET, stock held eight input arrays and the candidate held zero. With
only the next G sent on each, both held eight. Completing the requests
restored eight and zero. A ninth client caused a retirement. The
cancellation handler had an array and the ninth reply completed.
After drain both had zero. Three runs saw 9 rents and returns for stock
and 26 for the candidate. Even EOF can now require another rent.

At sixteen slots the first diagnostic saw one retirement in stock and
two in the candidate. The [watcher](../../../../src/csharp/IdleSlots.cs)
can select an eighth of eligible peers in one batch. The single-retirement
check uses eight slots so the batch limit is one.

[Instrumentation](Leases.cs.in) checks outstanding array identities,
balanced counts and the clear request at return. Removing that request
in a disposable copy fails the check. The diagnostic pool always clears
the array, including in the altered build. The check trusts the runtime
to honor the flag. It does not read returned arrays or identify borrowers.
The [socket test](check.py) also verifies four exchanges, a pipelined
suffix, half-close, EOF and drain. TCP can coalesce the client writes.

[Lean](Wait.lean) checks unread bytes and lease ownership through a
read or cancellation under a single-reader model. It shows what breaks
when release precedes the suffix check or rent is skipped on cancellation.
It assumes a non-consuming readiness wait, successful pool operations
and no concurrent disposal. It does not verify the compiled reader.
The [failed-rent regression](cleanup/) caught disposal skipping two
other arrays. The disposable build now releases them independently.
The recorded timings used the earlier cleanup at c426d95a.

## What did the next GET cost?

The [36 launches](trials.csv) use the [writer experiment's driver](../capacity/run.py)
and the unchanged writer. Four senders rotate through 1,000 sockets.
Each process completes 12,000 warmup GETs and 20,000 timed GETs. After
sampling, another GET must succeed on every original socket. All
1,188,000 replies passed. No measured requests reconnected.

| Body | Reader | PSS MiB | CPU µs/GET | GET/s | p99 ms | Allocated B/GET |
|---|---|---:|---:|---:|---:|---:|
| 3 B | Stock | 65.08 | 80.65 | 15,834 | 1.81 | 280.08 |
| 3 B | Same binary | 65.44 | 107.13 | 11,895 | 2.60 | 280.05 |
| 3 B | Wait | 57.11 | 89.78 | 14,230 | 2.22 | 280.29 |
| 1 KiB | Stock | 64.41 | 69.87 | 17,752 | 1.64 | 280.08 |
| 1 KiB | Same binary | 65.34 | 99.89 | 12,845 | 2.29 | 280.05 |
| 1 KiB | Wait | 57.12 | 99.24 | 13,155 | 2.35 | 280.58 |

Tables give medians across six rounds, one per launch order. For
percentages we first compare each candidate with the arithmetic mean
of both controls **within its round**, then take the median of those
changes. With 3 B, PSS fell 14.4%, CPU fell 8.2% and p99 rose 2.9%.
With 1 KiB, PSS fell 12.9%, CPU rose 6.0% and p99 rose 17.8%.
The 1 KiB CPU change ranged from −16.1% to +45.6%. The wait variant
never beat both controls on p99.

## What if all 1,000 senders wake together?

[Each burst](burst.csv) assigns one sender to each original socket
after one checked GET per peer. A [common barrier](burst.go.in)
releases them. The client records scheduling lag up to the exchange,
exchange time including the local deadline setup and body check, and
total time from release to checked reply. These are separate percentiles.
Adding two p99 values would mix different requests. [Lean](Burst.lean)
shows why 99 fast launches and 99 fast exchanges out of 100 can
leave only 98 fast completions. Replay bounds completion p99 by each
component p99 plus the other component’s maximum. It trusts the
client to compute these summaries over the same requests.

| Median across six bursts | Stock | Same binary | Wait |
|---|---:|---:|---:|
| PSS before / after, MiB | 55.31 / 55.62 | 54.92 / 55.22 | 47.57 / 47.73 |
| RSS high water after, MiB | 58.39 | 58.07 | 50.45 |
| Server CPU, µs/GET | 83.34 | 50.02 | 52.48 |
| Client scheduling p99, ms | 24.50 | 21.81 | 21.39 |
| Exchange p99, ms | 35.98 | 21.22 | 28.26 |
| Release to completion p99, ms | 50.69 | 32.57 | 40.93 |

All 54,000 replies across 18 launches passed, including warmup and
the final original-socket sweep. Paired post-burst PSS fell 13.7%.
Server CPU rose 6.8% and completion p99 rose 4.1%. Individual writers
still start at different times on two client CPUs. The barrier cannot
force simultaneous arrival at the server or 1,000 simultaneous rents.

Both schedules use the server process clock around the client interval,
including client summary work. The allocation counter includes diagnostics.
No collection was forced. PSS apportions shared mappings. VmHWM is the
kernel's process lifetime RSS high water through the sample. These
measurements exclude the client. Neither schedule covers long uploads,
slow handlers or sustained pressure. Repeat on dedicated CPUs before
attributing the timing differences to the extra read and pool work.

## Reproduce

Linux x86-64, .NET SDK 11.0.101 with runtime 11.0.1 and server GC,
Python 3.12, Go 1.27.5 and Lean 4.19.0. The library at 4ff41d7a ran
on a shared AMD EPYC 9V74 host with CPUs 0–1 for the client and 2–3
for the server. The runners choose the first four allowed CPUs. Allow
more than 1,024 descriptors per process. Run from the repository root.

```sh
source env.sh
d=bench/csharp/idle_buffers/input
p=bench.csharp.idle_buffers.capacity
v=bench.csharp.idle_buffers.input
lean -DwarningAsError=true "$d/Wait.lean"
lean -DwarningAsError=true "$d/Burst.lean"
python -m unittest "$p.test_report" "$v.test_report"
python -m "$p.report" "$d/trials.csv" --candidate wait
python -m "$v.report" "$d/burst.csv"

work=$(mktemp -d)
python -m "$v.build" "$work"
python tools/netns.py python -m "$v.check" "$work"
python tools/netns.py python -m "$v.audit" "$work/audit"
python tools/netns.py python -m "$p.run" "$work" --candidate wait > "$work/trials.csv"
python tools/netns.py python -m "$v.burst" "$work" > "$work/burst.csv"
python -m "$p.report" "$work/trials.csv" --candidate wait
python -m "$v.report" "$work/burst.csv"
```

The measured runs wrapped the launcher in
`unshare --user --map-root-user --net`. The [audit](Program.cs.in)
uses separate instrumented builds. Its counters do not run in either
timed series. The default paired runner still measures the writer.
