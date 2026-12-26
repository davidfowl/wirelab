# What changes when the two servers are identical?

For the [absolute URI in #180](../README.md), repeating one binary gave **+9.5% CPU and +11.1% elapsed**. The private candidate saved **64 managed bytes** per request in every pair. Its timing shifts were smaller than the identical-build shifts on this input. Neither comparison supports a speed claim. Keep [#5](https://github.com/davidfowl/http11/issues/5) open.

[The candidate](capture.py) changes only the absolute-form branch of Target. After authority validation it checks the entire remaining span, locates the first literal question mark and copies just the path from the original string. Empty paths still become slash. Origin form retains its existing implementation, including reuse of the original string without a query. Sharing a method still allows different JIT decisions.

## Matched measurements

Each cell shows median paired relative CPU and elapsed changes, then the number of pairs slower on **both** metrics. Positive changes mean the second process label used more time. The last column shows median current-thread bytes per request for stock and slice. The identical pair had the stock allocations on all four inputs.

| Input | Same2 vs same1 | Slice vs stock | Thread bytes |
|---|---:|---:|---:|
| Links | −0.9%, −1.9%, 3/8 | −10.1%, −10.2%, 3/8 | 671.88 → 671.88 |
| Absolute with query | +9.5%, +11.1%, 5/8 | −3.1%, −2.0%, 4/8 | 887.88 → 823.88 |
| Escaped | +1.8%, +0.1%, 4/8 | −3.3%, −2.8%, 4/8 | 2,431.88 → 2,431.88 |
| Long target | −0.7%, −3.0%, 3/8 | +3.1%, +6.8%, 5/8 | 8,831.88 → 8,831.88 |

No row met the [prior investigation threshold](../report.py) of at least seven pairs slower on both metrics and both increases strictly above 5%. Median process peak working sets including startup were 70.12, 70.16, 70.16 and 70.15 MiB for same1, same2, stock and slice. Peak memory covers all four inputs together.

[32 fresh launches](results/runs.jsonl) on [Linux CPU 2](results/host.json) at [0c84e27](https://github.com/davidfowl/http11/commit/0c84e27) used the same driver. The three baseline labels invoke exactly the same files. Eight blocks cover both orders within each pair crossed with both orders of pairs. Each process runs the [same four inputs](../Sample.cs.in) in order with tiering disabled and two reported processors. Each input has a 64-request setup, 4,096 warmups and 16,384 measured requests on in-memory connections. The shared machine also ran native compilation and other builds. Pinning does not provide isolation. These data do not estimate socket latency, deployment memory or the cause of earlier timing shifts. The original NuGet restore failed before sampling. Retrying with package access completed all blocks.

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

Reviewer `replay151` independently checked the proof, replay, both builds and all paired byte differences at [7c55dfa](https://github.com/davidfowl/http11/commit/7c55dfa). Reversing one pair's byte difference left the medians unchanged. Replay now prints all eight savings in block order and a regression checks that reversal. The request oracle covers HTTP URIs only.
