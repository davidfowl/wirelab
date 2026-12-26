# Does borrowing a complete fixed body pay for itself on a socket?

[Issue #313](https://github.com/davidfowl/wirelab/issues/313) repeats
[the slot reuse trial](../dispatch/) against the C# library from
[95e1c67](https://github.com/davidfowl/wirelab/commit/95e1c67). The library
and dispatch workload were unchanged through 366ad74. We built the
candidate directly from a separate checkout. Its three library files
match the result of applying [reuse.patch](../dispatch/reuse.patch).
The benchmark adds the same route that can retain a body to both builds.

Only a synchronous borrowed endpoint can use the connection's unread bytes.
The body must have a positive fixed length and already be present in full.
The server still admits the request and charges the body budget, advances
the payload, checks cancellation and the deadline, and resolves authority.
The handler receives a span. After it returns, the response reuses the
memory slot and the connection keeps the input until the write completes.
No public API change. Split input, chunked bodies and handlers allowed to
retain a body keep their staging paths.

## Lifetime checks

The [extra check](identity.patch) sees the memory passed into the first
read and compares it with the memory passed to the separate echo write.
The 8 KiB read includes an 8,140-byte body and the first two bytes of
the next request. The transport holds the write over a pause with and
without cancellation. While it waits, no second read, second handler
call or refund may happen. The test checks the original slice, its
contents and the refund after completion. Only the uncancelled case
handles the successor.

[The replay](check.sh) runs against the actual, unmetered server DLLs.
The original fails the identity requirement because it makes a copy.
This is an intentional negative control for an optimization. Copying is
valid HTTP behavior. Both builds must still pass the separate authority,
budget and successor test at three read widths.

## Measurements

[Socket samples](repeat.csv) repeat all six orderings of original, candidate
and a second original process. Each process handles 6,144 measured
exchanges after 1,024 warmups. The original and its copy use the same
binary. For each rotation the reference is the mean of the two originals.
The gap between them is their absolute difference divided by that mean.
Compare the median change with this gap. RSS and private dirty memory
are final process snapshots. The p99 includes client checks and, once
every 64 exchanges, connection setup.

The mixed workload uses two client threads. It includes GET, repeated
fields, a selected value, both fixed sizes, split delivery, chunked echo
with trailers and a handler allowed to retain the body. Split delivery
waits for 100 Continue before sending three bytes. Sending the complete
body in one write in the other cases does not guarantee a single read.

[Meter samples](meter.csv) count process-wide managed allocations
over 4,096 intervals after 1,024 warmups. They include listener and
runtime activity. Two passes reverse build order. The measured servers
used for CPU and latency do not contain the allocation meter.
[Held writes](../dispatch/live/) measure a different quantity, live
managed storage at the same suspension point after a collection.

## What changed with compiler-generated state machines?

For the original build, the CPU and p99 changes are smaller than the
gap between the two copies of the original in every workload. Mixed CPU
moved from +8.0% in the earlier long run to −4.0% here. These results
do not resolve whether there is a CPU win or a regression.

| Case | Allocated B before → after | CPU change / gap | p99 change / gap | Final RSS change | Private dirty change |
|---|---:|---:|---:|---:|---:|
| Fixed 3 B | 478.16 → 329.25 | −4.6% / 12.2% | +13.1% / 16.5% | +2.0% | +4.4% |
| Fixed 4 KiB | 4,568.53 → 329.20 | −2.6% / 20.4% | +2.4% / 19.6% | +1.9% | +5.2% |
| Split 3 B | 694.28 → 666.76 | +3.4% / 16.5% | +1.5% / 16.0% | +1.5% | +3.6% |
| Mixed | 1,005 → 443 (diagnostic) | −4.0% / 59.6% | −4.1% / 51.6% | +1.5% | +3.7% |

The candidate used more resident and private dirty memory than **both**
originals in all 24 comparisons. For 4 KiB it started 1,120–1,898 KiB
lower after warmup and ended 282–1,412 KiB higher than their mean.
A smaller allocation rate does not guarantee a smaller process.

### Does a collection explain the difference?

[Two reversed diagnostic passes](collection.csv) repeated the same
warmup and exchange counts. [The instrument](Collection.cs.inc) counts
allocations and spontaneous collections from dispatch 1,025 to dispatch
7,169. It then requests one blocking compacting full collection at
the first GET of a final 64-GET connection. Read heap and committed
sizes at that collection, then sample RSS again after the GETs. These
runs include probe overhead and have no timing role. Concurrent requests
can overlap the start of the allocation interval on mixed traffic.

| Case | Gen 0 before → after | Heap less fragmentation, change B | GC committed change KiB | RSS change KiB before / after collection |
|---|---:|---:|---:|---:|
| Fixed 3 B | 1 → 1 | −1,740 | −32 | +962 / +1,128 |
| Fixed 4 KiB | 12.5 → 1 | +2,372 | −92 | +1,018 / +1,380 |
| Split 3 B | 2 → 2 | −2,840 | −32 | +656 / +752 |
| Mixed | 3 → 1 | +5,376 | −94 | +592 / +634 |

Medians of two counts can be fractional. The 4 KiB controls collected
12 and 13 times. Managed heap size after collection differs by at most
6 KiB in these medians, and committed GC storage is lower in the trial.
That does not account for the extra RSS. These observations cannot
attribute the remaining difference to a particular mapping.

## Which guards run on the direct path?

On the integration branch the [compiled check](dispatch.py) reads the
release Session method from both assemblies. The direct path starts
the fixed payload and advances it by the declared length. Both paths
store trailers and leave through the same block. From each path and
each method or handler entry, removing either the cancellation or
body clock call from the graph must make both dispatch calls and
their shared await unreachable. Two controls add an edge around one
call at a time in a copy of the graph and require the check to fail.

This is a structural check of normal control flow. It assumes the
inspector's decoding and runtime await semantics. It complements
[ReadCompletion](../../../../lean/ReadCompletion.lean), which checks
the extracted cancellation guard after the pump. It does not prove
the eligibility test or the lifetime of the input slice. The held-write
test covers the latter with a split successor. It also requires that
cancellation propagate after the transport resumes and prevents a
second read in that case.

Run these commands on the integrated source, separately from the
historical comparisons below.

```sh
source env.sh
for project in verification/inspect src/csharp src/csharp/Http11 tests/library/csharp; do
    dotnet build "$project" -c Release
done
python -B -m bench.representations.ownership.integration.dispatch \
    src/csharp/bin/Release/net11.0/Direct.dll src/csharp/Http11/bin/Release/net11.0/Http11.dll
dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll field-names
```

## Does runtime async change the decision?

Yes. [The repeat](runtime/repeat.csv) used c123372, which includes #283,
on the same host. We applied the same change independently to that
version and checked the exact libraries again. These builds also passed
the 11 test groups, including lifetime and cancellation, and the authority
test. The baseline still failed the extra identity requirement as expected.
[The meter](runtime/meter.csv) and [collection diagnostic](runtime/collection.csv)
run separately as before.

| Case | Allocated B before → after | CPU change / gap | p99 change / gap | Final RSS change | Private dirty change |
|---|---:|---:|---:|---:|---:|
| Fixed 3 B | 519.49 → 437.54 | +10.8% / 19.5% | −3.7% / 14.0% | −0.2% | −1.3% |
| Fixed 4 KiB | 4,611.96 → 451.33 | −4.5% / 20.6% | +3.4% / 7.4% | −1.4% | −2.5% |
| Split 3 B | 767.39 → 751.86 | −7.5% / 20.5% | −17.9% / 19.8% | −0.4% | −1.3% |
| Mixed | separate diagnostic | −17.6% / 14.6% | −27.0% / 15.3% | −1.1% | −2.4% |

For 4 KiB the two trials allocated 452 and 450 bytes per exchange.
Final RSS fell below both originals in five of six rotations for the
4 KiB, split and mixed workloads. Median mixed CPU and latency improved
in this run, reversing the previous long run in #308. The tiny echo
shows higher paired CPU inside a larger control gap. A retainable
three-byte route measured 488 → 497 B in the meter. The same 4 KiB
allocation saving does not apply to it. The evidence favors the change
for memory on the new runtime. We cannot assign all differences between
the two studies to async lowering or claim an overall speedup.

In the separate runtime async diagnostic, median Gen 0 collections
fell from 12 to 1 for the 4 KiB echo and from 3 to 1 for the mix.
The tiny and split counts stayed at 1 and 2 respectively. After the diagnostic connection
with a forced collection, median private dirty memory was lower
by 250, 166, 360 and 144 KiB in table order. There are only two
observations per arm in that diagnostic.

## Reproduce

Copy this study directory to a clean 95e1c67 checkout for the original
run or to c123372 for runtime async.
The driver below applies the existing patch to a temporary tree and
gives that build the name after. Reserve loopback ports 19738, 19739 and 19740.
Use tools/netns.py where available. This host denied namespace creation.
Run each timing separately on available CPUs. The recorded host ran
other compiler work on separate CPUs sharing the same quota. Linux x64
Xeon Platinum 8573C, .NET 11.0.1, SDK 11.0.101, Release with tiering off.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 DOTNET_TieredCompilation=0
out=$(mktemp -d)
m=bench.representations.ownership
python -B - "$out" <<'PY'
from pathlib import Path
import sys
from bench.representations.ownership.dispatch.build import build

root = Path(sys.argv[1])
for mode in ("socket", "meter"):
    build(root, mode, ("before", "reuse"))
(root / "reuse").rename(root / "after")
PY
bash bench/representations/ownership/integration/check.sh "$out"
taskset -c 2,3,4 python -B -m "$m.dispatch.run" "$out" --server-cpu 4 --rounds 96 --repeat > "$out/repeat.csv"
taskset -c 3,4 python -B -m "$m.integration.meter" "$out" > "$out/meter.csv"
python -B -m "$m.integration.collection" "$out/collection" --build
taskset -c 2,3,4 python -B -m "$m.integration.collection" "$out/collection" --server-cpu 4 > "$out/collection.csv"
python -B -m "$m.integration.report" "$out"
python -B -m unittest "$m.integration.test_report" "$m.dispatch.test_report"
```
