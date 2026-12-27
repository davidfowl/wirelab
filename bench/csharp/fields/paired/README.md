# Can faster lines and adjacent-name reuse save CPU together?

## Decision before measurement

The [direct line reader](../../buffered_head/cost/) and
[reuse of an owned field name](../neighbor/) each saved work in a
different part of the same loop. Neither qualified on complete
repeated-name exchanges. Test their combination in a disposable
.NET 11 library. Keep ordered names and values, limits, projection
and lifetime from RFC 9110 §§5.1–5.3 and the existing API. Reuse
only the preceding captured spelling on exact ASCII case-insensitive
equality after the protocol name lookup misses. Retain no cache.

Keep the four-copy rotations, tiering setting, same-stock control
and CPU rule from the previous trial. For fifty repeated names in
**both** orders require the slower combined copy to beat the faster
stock by at least 10% and by more than the stock spread on complete
exchanges. Require no added allocation, a flat process JIT count
and no four-stock pass. Check short, wide and distinct inputs for
regressions. Reject a candidate if both copies lose to both stock
copies in any hosted comparison. Keep all split schedules at stock
allocation or lower. Do not advance a collection-only improvement.
This screening step cannot clear the default-settings socket goal.

## Connection to the implementation

[build.py](build.py) exports the tree at 426c7185. It applies the
[stop-offset edit](../../buffered_head/direct.py) to RequestLine
and the [previous-name edit](../neighbor/build.py) to Field. The
`neighbor` slot in these files always denotes **both** edits.
The `length` mutation keeps the offset edit but compares only name
length. All three libraries include the same collection probe with
their respective Field signatures. Each directory is private.

The [existing Lean theorem](../neighbor/Reuse.lean) still applies to
the second edit if both readers return identical complete lines,
protocol lookups and ASCII comparisons behave as specified, and
the stored preceding spelling is canonical. It gives equality of
ordered contents. It does not prove C# object identity, the first
edit, limit handling or suspension. Exercise the latter with the
same [allocation probe](../../buffered_head/) as §673, once against
each timed library at the default runtime settings. Require the
checker digest and both library digests to match. The prior dropped
read counterexample and allocation regression are checked again.

[run.py](run.py) points the previous timing and retained-request
harness at the archived checkout. Reuse the previous four-copy
rotation, reverse order, short warmups and fixed counts. The timing
hosts use server GC, two logical CPUs, inline streams and tiering
disabled. All complete exchanges include the handler and checks on
each response. The collection probe omits application dispatch,
protocol decisions and writes. Process CPU, caller CPU, wall time
and caller allocation are distinct columns. There is no external
client. The [report](report.py) checks unrounded process CPU with
the [existing Lean decision](../../../scale/kestrel/fields/replies/Separation.lean).
It assumes trustworthy clocks and build records. The optional
source check reconstructs Server.cs for all three arms from Git.
It does not verify compiler output.

## Repeat

Use Linux x64, .NET SDK 11.0.101 (runtime 11.0.1), Lean 4.19.0
and a clean checkout. For offline replay the final flag requires
the pinned Git revision. Omit both arguments in a source archive.

```sh
source env.sh
n=bench/csharp/fields/neighbor
b=bench/csharp/fields/paired
p=bench.csharp.fields.paired
lean -DwarningAsError=true "$n/Reuse.lean"
python -B -m bench.csharp.fields.neighbor.report
python -B -m unittest "$p.test_report" bench.csharp.buffered_head.cost.test_report bench.csharp.buffered_head.test_report
python -B -m "$p.report" "$b" --check-source
```

The native measurement reused the §673 stock AllocationProbe.dll
and its adjacent deps and runtimeconfig files. To rebuild it, first
follow [§673](../../buffered_head/) through `"$m.check"`, setting
`checker="$d/build/stock/check"`. If the local DLL differs from
[the manifest](../../buffered_head/builds.txt), supply the rebuilt
§673 controls as shown. The original archive requires the recorded
checker identity.
Run on a free CPU pair under the shared timing lock.

```sh
set -e
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
work=$(mktemp -d)
python -B -m "$p.build" "$work" "$checker"
taskset -c 0,1 python -B -m "$p.run" "$work"
python -B -m "$p.report" "$work" --check-source --controls "$d"
```

## Result on 426c7185

**Keep the stock server.** Both repeated-name collections passed.
None of the eight complete exchanges did. The slower combined copy
beat the faster stock copy by 22.37% and 15.72% for repeated names.
Both missed the observed spread. Do not promote the 115 ns near
miss. With fifty distinct names in forward order both combined
copies lost to both stock copies. Reverse recorded a compilation
and failed the allocation check. Every observation is retained.

| Fifty repeated fields | Stock ns/request | Combined ns/request | Saving vs stock spread, ns/request |
|---|---:|---:|---:|
| Forward | 10,959–13,525 | 8,197–8,507 | 2,452 vs 2,567 |
| Reverse | 10,117–15,002 | 8,208–8,526 | 1,591 vs 4,885 |

These are ranges of two process CPU medians per build. Repeated
names still cost 4,865 vs 3,297 allocated bytes/request. All four
split scenarios matched stock at 289, 403.75, 595.75 and 699.75
bytes/request. Each library passed 18 retained-request checks and
the length-only mutation failed at field 4 on request 0.

No four-stock case passed. The two-copy loss flag can fire even
on identical builds, as seen in the control repeated collection,
and misses a single slow copy. The allocation comparison uses
the largest candidate against the smallest stock observation.
Even the control wide collection missed it despite identical
medians. One reverse distinct exchange recorded a JIT completion.
These observations limit attribution. The single host was shared,
with timings serialized on CPUs 0–1. This experiment measures
neither retained heap nor latency under load. It leaves #295 open.
The next target should affect the ordinary short response without
depending on long runs of identical request names.

Codex root independently reproduced the 23 tests and source-checked
replay on 4d8a390d. All eight hosted misses agreed, including the
forward distinct loss and the reverse JIT count. Native timings
were recorded once.
