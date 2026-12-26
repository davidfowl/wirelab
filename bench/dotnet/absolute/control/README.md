# What changes when the two servers are identical?

The private candidate saved **64 managed bytes per absolute URI** in all
24 pairs. On a different input, the long origin-form target, one repeat
crossed the investigation threshold. Its median paired CPU rose **14.2%**
and elapsed time **13.6%**. Both increased in seven of eight pairs.
We kept the original implementation. [#5](https://github.com/davidfowl/wirelab/issues/5)
remains open.

[The candidate](capture.py) changes only the absolute-form branch of Target. After authority validation it checks the entire remaining span, locates the first literal question mark and copies just the path from the original string. Empty paths still become slash. Origin form retains its existing implementation, including reuse of the original string without a query. Sharing a method still allows different JIT decisions.

## Original comparison

Each cell shows median paired relative CPU and elapsed changes, then the number of pairs slower on **both** metrics. Positive changes mean the second process label used more time. The last column shows median current-thread bytes per request for stock and slice. The identical pair had the stock allocations on all four inputs.

| Input | Same2 vs same1 | Slice vs stock | Thread bytes |
|---|---:|---:|---:|
| Links | −0.9%, −1.9%, 3/8 | −10.1%, −10.2%, 3/8 | 671.88 → 671.88 |
| Absolute with query | +9.5%, +11.1%, 5/8 | −3.1%, −2.0%, 4/8 | 887.88 → 823.88 |
| Escaped | +1.8%, +0.1%, 4/8 | −3.3%, −2.8%, 4/8 | 2,431.88 → 2,431.88 |
| Long target | −0.7%, −3.0%, 3/8 | +3.1%, +6.8%, 5/8 | 8,831.88 → 8,831.88 |

In this first experiment no row met the [prior investigation threshold](../report.py) of at least seven pairs slower on both metrics and both increases strictly above 5%. Median process peak working sets including startup were 70.12, 70.16, 70.16 and 70.15 MiB for same1, same2, stock and slice. Peak memory covers all four inputs together.

[32 fresh launches](results/runs.jsonl) on [Linux CPU 2](results/host.json) at [e55906f](https://github.com/davidfowl/wirelab/commit/e55906f) used the same driver. The three baseline labels invoke exactly the same files. Eight blocks cover both orders within each pair crossed with both orders of pairs. Each process runs the [same four inputs](../Sample.cs.in) in order with tiering disabled and two reported processors. Each input has a 64-request setup, 4,096 warmups and 16,384 measured requests on in-memory connections. The shared machine also ran native compilation and other builds. Pinning does not provide isolation. These data do not estimate socket latency, deployment memory or the cause of earlier timing shifts. The original NuGet restore failed before sampling. Retrying with package access completed all blocks.

## What happened on the integrated server?

The [merged](merged/runs.jsonl) and [repeat](repeat/runs.jsonl) captures
used the server at [30c9fb2](https://github.com/davidfowl/wirelab/commit/30c9fb2)
and the comparison at [66a423d](https://github.com/davidfowl/wirelab/commit/66a423d).
Each group of 32 launches used one driver and two libraries. The temporary
builds have different hashes across groups. Both used CPU 2 on a shared
host ([merged settings](merged/host.json), [repeat settings](repeat/host.json)).
The first integrated run overlapped reader replay on other CPUs. The
repeat ran after that replay finished.

| Run | Input | Same2 vs same1 | Slice vs stock |
|---|---|---:|---:|
| Merged | Links | +26.7%, +26.8%, 6/8 | −5.6%, −5.7%, 3/8 |
| Merged | Absolute with query | +43.1%, +43.1%, 5/8 | +13.8%, +14.4%, 4/8 |
| Merged | Escaped | +7.6%, +6.2%, 4/8 | −21.0%, −20.5%, 3/8 |
| Merged | Long target | −3.9%, −3.9%, 3/8 | −4.5%, −4.6%, 4/8 |
| Repeat | Links | −14.8%, −14.7%, 3/8 | −17.5%, −17.5%, 1/8 |
| Repeat | Absolute with query | +11.1%, +12.2%, 5/8 | +16.3%, +16.6%, 5/8 |
| Repeat | Escaped | +4.3%, +4.3%, 5/8 | +26.4%, +26.5%, 6/8 |
| Repeat | Long target | −14.4%, −14.8%, 2/8 | **+14.2%, +13.6%, 7/8** |

Only the last comparison triggered investigation. The candidate took
more CPU and elapsed time in all four slice-first blocks and three of
four stock-first blocks. The largest elapsed changes were +202.6% and
+455.1%. Even the identical builds moved substantially. These results
cannot identify a cause. [#192](https://github.com/davidfowl/wirelab/issues/192)
tracks a comparison that holds assembly identities fixed across runs.

In same1, same2, stock and slice order, median process peaks were 69.91,
69.85, 69.96 and 69.88 MiB on the merged run and 69.82, 69.84, 69.88 and
69.92 MiB on repeat. All allocation differences matched the original
comparison. Reviewer err_exchange independently recomputed the paired
results from all 96 launches at d1474ab. The [tests](test_replay.py)
require replay to preserve the historical threshold crossing.

## What could detect a wrong slice?

For [RFC 9112 §3.2.2](https://www.rfc-editor.org/rfc/rfc9112#section-3.2.2) the [retained-request oracle](../Check.cs.in) checked 24 inputs including [14 additional cases](More.cs.in), whole and one byte per read. Each build completed 48 connections and 96 replies. The [altered builds](mutations.py) failed on these first examples.

| Change | First failed request target |
|---|---|
| Split at the last question mark | `http://a??` |
| Copy from offset zero | `http://a/?` |
| Return an empty path instead of slash | `http://a` |

[Lean](Slice.lean) proves bounds and equal normalized path content for any valid shared offset using one list element per code unit. The argument assumes matching delimiter semantics and successful validation. It does not verify compiled code, object identity or allocation. A change that copied the right content twice could pass the string checks and proof. Measure allocation separately. No production changes or decisions on #134 or #135.

## Reproduce

Run from the repository root with a free output location and an available CPU. Fresh builds require the pinned SDK and benchmark dependencies. Replay needs only Python.

```sh
source env.sh
d=bench/dotnet/absolute/control
python "$d/replay.py"
python "$d/test_replay.py"
lean "$d/Slice.lean"
python "$d/capture.py" --check
ulimit -c 0
python "$d/mutations.py"
out=$(mktemp -d)
taskset -c 2 python "$d/capture.py" "$out/results"
python "$d/replay.py" "$out/results"
```

Reviewer `replay151` independently checked the proof, replay, both builds and all paired byte differences at [16aa532](https://github.com/davidfowl/wirelab/commit/16aa532). Reversing one pair's byte difference left the medians unchanged. Replay now prints all eight savings in block order and a regression checks that reversal. The request oracle covers HTTP URIs only.
