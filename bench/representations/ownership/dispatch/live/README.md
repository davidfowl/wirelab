# How much memory does each suspended echo keep live?

[Issue #310](https://github.com/davidfowl/wirelab/issues/310) follows
[the allocation and socket comparison](../). All changes to the library
exist only in disposable builds. Keep the shipping path for now.

**A 4 KiB echo kept 4,168 fewer managed bytes live during the pending
write with [slot reuse](../reuse.patch).** It had allocated 4,240 fewer
bytes in the earlier single-connection probe. At 2,048 simultaneous
writes the live difference is 8.14 MiB. It disappears after the writes
complete. Neither trial reduced the amount checked out from the pool.

## Pending memory

Rounded baseline growth per pending response at 2,048 connections.
Savings are differences in bytes per connection. Positive means less
live memory. All four rounds at both 256 and 2,048 pending writes
produced the same differences between builds.

| Echo | Original B | [Direct](../../direct.patch) saved B | Reuse saved B | Rented KiB in each build |
|---|---:|---:|---:|---:|
| Empty | 17,984 | −16 | 0 | 16 |
| Fixed 3 B | 18,064 | 64 | 80 | 16 |
| Fixed 4 KiB | 22,152 | 4,152 | 4,168 | 16 |
| Fixed 8,140 B | 26,200 | 8,200 | 8,216 | 16 |
| Split 3 B | 18,064 | −16 | 0 | 16 |
| Chunked 3 B | 26,244 | −16 | 0 | 24 |
| Retainable 4 KiB | 22,152 | −16 | 0 | 16 |

The [original reader](../../../../../src/csharp/BodyBuffer.cs) uses a
private array for these fixed bodies. Both trials can skip that stage
on a borrowed route if the whole positive fixed body fits in the
unread window. The handler takes a span synchronously. The connection
owns the input through the last awaited response write. With the direct
parameter the suspended state stores an additional memory slice on
every path. Reusing its slot for the response after the handler returns
removed that 16 B penalty on the unaffected routes.

Each connection still rents 8 KiB for input and 8 KiB for output.
Chunked staging adds another 8 KiB. These rentals contribute to managed
memory and must not be added to the heap measurements. For small replies
the [output capacity experiment](../../../../csharp/idle_buffers/capacity/)
addresses a larger cost. It also has unresolved CPU and latency results.

## What the driver checks

[Live.cs](Live.cs) creates a shared plan and 2,048 [peers](Peer.cs)
before the ready snapshot, warms 16 additional connections in sequence,
then starts one request per active peer. The zero-dispatch control starts
none. The driver runs on one thread. Every held write has a registered
continuation and an incomplete connection task. It checks request bytes,
status, Date format, close framing, length, echo and read count. All
peers in one process use identical payloads. This checks bytes and
progress. The [held echo test](../../Hold.cs) separately checks slice
identity, cancellation and a pipelined successor.

* The 8,140-byte request plus its 50-byte head fits in one read.
  The reply needs two writes. The peer completes the head immediately
  and suspends the body. All other replies suspend one combined write.
* Split delivers the head and one byte first. Retainable uses a buffered
  application that can keep its body but drops it after the echo.
* A fixed request reserves its declared length. A chunked request
  reserves the entire 8 KiB configured limit. The driver checks the
  balance during the hold and after **each** completion in reverse order.

## Measurement boundaries

[Heap samples](heap.csv) cover 240 fresh processes. Each round runs the
original twice and each trial once. The [four orders](run.py) balance
build positions and adjacent pairs. At ready, held and released, force
a compacting full blocking collection, wait for pending finalizers and
collect again. Keep the peers and plan rooted through all three samples.

Use GC heap size less fragmentation at each collection. Subtract ready
from held or released within one process, then divide by the number of
active peers. The baseline is the median across both original runs over
the four rounds. Savings are the median within-round difference between
the mean of the two originals and each trial. The paired original gap
and zero-dispatch heap growth were zero. After nonzero runs all builds
still had 517,768 B above ready per process, or 509,552 B for chunked.
The released difference between builds was zero. That residual includes
runtime state and can include returned buffers. Forced collections can
change pool retention. The separate managed column records
`GC.GetTotalMemory(false)`. Committed bytes and RSS answer different
questions.

[Pool samples](pool.csv) cover 42 fresh processes with no forced
collections. Run each build once per case and size in a fixed order.
[PoolMeter](PoolMeter.cs) records shared byte rentals of 8 KiB or more
and requires balanced returns. A first trial using the single-connection
meter failed at 2,048 chunked requests. Each of those three final runs
recorded one repeated buffer ID and size among 6,144 simultaneous rentals.
The meter tracks multiplicities. Matching event keys alone cannot
establish object identity.

**Decision.** Reject the additional live slot. Reuse has a measurable
advantage under backpressure, with the largest benefit on the separate
write. These forced collections measure memory only. The earlier mixed
socket CPU and p99 reversals remain unresolved. No change to the server
or its API.

## Reproduce

The C# inputs at [2b2d030](https://github.com/davidfowl/wirelab/commit/2b2d030bf6b228826432909cc8b3b7c1d2236c1b)
were unchanged through e31d13b. Linux x64, Xeon Platinum 8573C,
.NET SDK 11.0.101, runtime 11.0.1, server GC, two logical processors
and tiering disabled. Use two available CPUs. No sockets are required.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 DOTNET_TieredCompilation=0
out=$(mktemp -d)
m=bench.representations.ownership.dispatch.live
taskset -c 3,4 python -B -m "$m.build" "$out"
for mode in pool heap; do
    taskset -c 3,4 python -B -m "$m.run" "$out" "$mode" > "$out/$mode.csv"
done
python -B -m "$m.report" "$out"
python -B -m unittest "$m.test_report"
```

The tests cover the saved samples and altered recordings. They do not
impose a machine-independent performance threshold.
