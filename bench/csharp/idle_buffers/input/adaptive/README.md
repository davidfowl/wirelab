# A smaller first read on .NET 11

[Memory and CPU target #296](https://github.com/davidfowl/wirelab/issues/296) · [Readiness wait](../) · [Runtime async comparison](../../../runtime_async/)

## What changes on the socket?

The [temporary reader](build.py) asks the pool for 512 bytes on a
listener-owned connection. It uses the returned array up to the usual
8 KiB read limit. It keeps that array between requests. A full small
window triggers a single expansion to 8 KiB **on the next refill**.
A short read alone gives no reason to expand. The new rent happens
before the old array is returned and cleared, so a failed rent leaves
the old one available for disposal.

This avoids a readiness read and a pool round trip for each small GET.
It can cost more on larger requests. For instance, when the first window
ends with CR, the parser can rent a separate array to assemble the line
before the next read gets LF. A full 512-byte window also causes growth
if the next refill comes from an unrelated request. A larger first
rental can reduce the saving. We kept the response writer, client,
borrowed streams, deadlines and HTTP limits unchanged.

## When can the array change?

| State at Fill | Expected result |
|---|---|
| 511 bytes consumed in a 512-byte array | Read up to 512 bytes again |
| 512 received, only 511 consumed | Keep the last byte for the parser |
| 512 received and consumed | Replace once and read up to 8 KiB |
| Array already 8 KiB or larger | Read up to 8 KiB without replacing it |

The [compiled check](Window.cs.in) sets up the first three cases, using
the final G as the first byte of a pipelined GET. A [control](window.py)
with promotion disabled keeps returning the smaller window and fails
the last refill check. The probe requires an actual 512-byte bucket.
[Lean](Window.lean) allows oversized rentals, proves at most one
promotion over any finite sequence of calls and preserves every
accounted unread suffix. It assumes successful rents and a single
reader. It does not verify the compiled method or the array pool.

The separate [loopback test](check.py) places CR at offsets 511,
512, 513 and 8,192. It checks byte-exact 9,287-byte fixed and chunked
echoes, each followed by another GET on the original socket. All six
cases check EOF, response counts and drain. TCP can coalesce the writes.
The exact refill test is necessary even when the replies all pass.

## How to read the latency measurements

The [per-request timings](latency/) follow the slowest 1% from the
client write through the first observed read to the checked reply.
They bound how much time passed before the server saw any bytes.

The [paired driver](../../capacity/run.py) gives four senders 1,000
connections. Each process serves 12,000 warmup GETs and 20,000 timed
GETs, followed by one further checked GET on every original socket.
Latency starts after taking a socket from the queue. In the separate
[burst](../burst.py), each socket has a dedicated sender. The first
1,000 GETs warm the connections, a barrier releases the next 1,000
and a final sweep checks all 1,000 again.

Burst completion time starts at release. Exchange time starts just
before the client sets its deadline and writes. Client scheduling lag
is the time between those starts. A shift in that lag can move the
completion p99 even if the server is unchanged. The percentiles cannot
be subtracted to recover server time. The [bounds](../Burst.lean)
check which summaries can agree.

Each series runs all six launch orders of the candidate and two copies
of the same stock binary. Each percentage is the median of six changes
relative to the mean of the two controls in that round. Absolute times
are medians of per-process percentiles. PSS apportions shared pages
across processes and covers the server only. No forced collections.
The [measurement boundaries](../#what-did-the-next-get-cost) are the
same as in the wait experiment.

## Does it improve latency?

**There is no repeatable overall latency improvement.** The first
comparison ran with the generated state machines in
[c426d95a](https://github.com/davidfowl/wirelab/commit/c426d95a).
[Runtime async](../../../runtime_async/) landed while the experiment
was in progress. We rebuilt both arms at
[b0d40b83](https://github.com/davidfowl/wirelab/commit/b0d40b83)
and repeated the comparison. Each row compares the two buffer policies
on the same build settings. Changes between series cannot be attributed
to the compiler flag.

| Steady traffic | Body | p50 change | p99 change | p99 below both | CPU/GET change | PSS change |
|---|---:|---:|---:|---:|---:|---:|
| [Generated](generated/trials.csv) | 3 B | +20.6% | +34.1% | 2/6 | +40.0% | −9.1% |
| Generated | 1 KiB | +19.7% | +5.1% | 1/6 | +0.1% | −11.9% |
| [Runtime async](trials.csv) | 3 B | −3.9% | +15.5% | 3/6 | −3.7% | −10.7% |
| Runtime async | 1 KiB | +12.3% | −24.1% | 3/6 | +1.4% | −12.2% |

For 1 KiB on runtime async the smaller reader's median p99 was
1.52 ms against 1.80 and 2.47 ms. It beat both controls in three
rounds and landed between them in three. In round four the identical
controls reported 0.79 and 2.88 ms. A single comparison with either
one could reverse the conclusion. The same harness measured roughly
408 allocated bytes per timed GET with runtime async and 280 in the
earlier series for both readers. These counts include diagnostics.
Keep that difference visible alongside the lower resident footprint.

| 1,000 senders | Client lag p99 | Exchange p99 | Completion p99 | Completion below both | CPU/GET | PSS after |
|---|---:|---:|---:|---:|---:|---:|
| [Generated](generated/burst.csv) | −16.9% | −2.5% | +0.1% | 2/6 | −25.1% | −14.5% |
| [Runtime async](burst.csv) | −51.5% | −34.0% | −36.0% | 5/6 | −38.2% | −14.7% |
| [Runtime async, reversed](reversed.csv) | −38.0% | −33.4% | −34.2% | 5/6 | −32.2% | −15.0% |

Reviewer `allocation_review` repeated the runtime-async burst on the
same host and binaries with all 18 launches in reverse order. Completion
p99 was lower than both stock launches in five rounds in each series.
The repeat had one round with completion p99 **123% higher**. Sender
scheduling lag also moved substantially in both series. Scheduling can
interact with traffic, and this experiment cannot isolate the server's
contribution. Keep the current reader until both small and large requests
meet the latency and CPU requirements in a repeatable environment.

Across the two steady series and three burst series, all 2,538,000
replies passed, including warmups and follow-up reads on every original
socket. All 24 runtime-async comparisons used less PSS than both
controls. In the earlier series one steady trial used more. The timed
GETs fit in the first window. They measure the cost of keeping a
smaller array. The cost of growth on large uploads remains open.

## Reproduce

Run on Linux x86-64 with .NET SDK 11.0.101, runtime 11.0.1, server GC,
Go 1.27.5, Python 3.12 and Lean 4.19.0. Measurements used a shared AMD
EPYC 9V74 host, client CPUs 0–1 and server CPUs 2–3. The inline socket
completion override was unset. Allow more than 1,024 descriptors per
process. From the repository root, replay with

```sh
source env.sh
a=bench/csharp/idle_buffers/input/adaptive
p=bench.csharp.idle_buffers.capacity
v=bench.csharp.idle_buffers.input
u=$v.adaptive
lean -DwarningAsError=true "$a/Window.lean"
python -m unittest "$u.test_adaptive" "$v.test_report" "$p.test_report"
for data in "$a/generated" "$a"
do
    python -m "$p.report" "$data/trials.csv" --candidate adaptive
    python -m "$v.report" "$data/burst.csv" --candidate adaptive
done
python -m "$v.report" "$a/reversed.csv" --candidate adaptive
```

For new measurements use the same variables and fresh directories.
The recorded runs wrapped the launcher in
`unshare --user --map-root-user --net`. Run each series separately.

```sh
work=$(mktemp -d)
python -m "$u.build" "$work"
python -m "$u.window" "$work/refill"
python tools/netns.py python -m "$u.check" "$work/echo"
python tools/netns.py python -m "$v.burst" "$work" --candidate adaptive > "$work/burst.csv"
python tools/netns.py python -m "$p.run" "$work" --candidate adaptive > "$work/trials.csv"
python tools/netns.py python -m "$v.burst" "$work" --candidate adaptive --reverse > "$work/reversed.csv"
```

To repeat the earlier run, use a separate checkout at c426d95a with
the benchmark files from this directory and its parent and sibling
capacity directory. Leave the library and build settings at c426d95a.
The recorded generated version had no reverse repeat. The timing builds
exclude the echo handler and the direct refill check.
