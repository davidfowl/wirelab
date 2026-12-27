# Is reusing the last field name worth a lookup?

Keep the current server. For fifty consecutive X-Pad fields a private
build saved **1,568 allocated bytes per exchange** (4,865 to 3,297).
It passed the CPU rule twice for collection alone and **zero times**
for complete exchanges. Fifty distinct names cost the same bytes as
stock. Both candidate copies took more CPU than both stock copies in
the reversed distinct-name exchange.

| Complete exchange | Stock process ns/request | Candidate ns/request | Allocated bytes/request, stock → candidate |
|---|---:|---:|---:|
| Fifty repeated, forward | 7,300–8,673 | 6,317–6,582 | 4,865 → 3,297 |
| Fifty repeated, reverse | 7,575–8,035 | 6,940–7,168 | 4,865 → 3,297 |
| Fifty distinct, forward | 11,749–12,866 | 12,311–12,786 | 4,865 → 4,865 |
| Fifty distinct, reverse | 7,688–7,886 | 8,247–8,250 | 4,865 → 4,865 |

Each range spans two copy medians. The slower candidate had to beat
the faster stock by at least 10% and more than the spread between stock
copies, with no new compilation or allocation increase. The short GET
passed only forward, the wide field in neither order. No four-stock
control passed. [Raw control](control.csv), [forward](forward.csv),
[reverse](reverse.csv) and [source and assembly hashes](builds.txt).

## What changed?

[The private build](build.py) asks the existing HeaderScratch for the
last captured name. After protocol lookup misses on the full capture
path, reuse that string only on whole-name ASCII case-insensitive
equality. No persistent cache. No change to the value or projection.
[Lean](Reuse.lean) proves ordered field contents agree with independent
lowercasing for arbitrary accepted ASCII sections given the documented
lookup and comparison assumptions. It says nothing about reference
identity, the compiler or the GC.

[Functional checks](checks/Checks.cs.in) retain two 100-field requests
and a short successor at three read widths on both public APIs. Stock
and candidate passed all 18 each. The length-only mutation mislabelled
field 4 on request 0. [Collection](Collect.cs.in) measures line reading,
field parsing, temporary storage and the final owned array with content
checks. It excludes request dispatch and protocol decisions. The other
path calls the public server and checks every response.

[The previous timing host](../../buffered_head/cost/) supplies rotations,
clocks and warmup. Both private assemblies include the collection helper.
This is an inline stream diagnostic on Linux x64 with .NET SDK 11.0.101,
server GC and tiering off. It cannot qualify socket CPU against nginx,
tail latency or real traffic for #295. The [report](report.py) replays
the recorded clocks through the same gate and checks it with Lean.

## Repeat

Run from the repository root. The first two checks need no live server.
Use a fresh directory for each build and reserve the CPU pair for timing.
The altered reader is expected to fail its functional check.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=bench.csharp.fields.neighbor
lean -DwarningAsError=true bench/csharp/fields/neighbor/Reuse.lean
python -B -m "$p.report"
work=$(mktemp -d)
python -B -m "$p.build" "$work"
ulimit -c 0
taskset -c 0,1 python -B -m "$p.run" "$work"
python -B -m "$p.report" "$work"
```
