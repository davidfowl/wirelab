# Native AOT condition scan

The [build](build.py) takes the C# app and HTTP library from
[e204023f](https://github.com/davidfowl/wirelab/blob/e204023f/examples/apps/csharp/TaskBoard.cs).
It extracts the original loop and the [indexed loop](../../first/build/indexed.patch)
into non-inlined methods with the same input and output as the
[guarded array helper](../build/array.patch). A failed scan returns
false in place of constructing a 400. All three use the original
`Supported` method. This isolates validation after parsing, without
the HTTP state machine, response allocation or transport.

From the repository root on Linux x64 with the pinned .NET SDK and
a quiet host, run

```bash
set -eu
source env.sh
umask 077
mkdir -p ../scratch/wire
out=$(mktemp -d "$PWD/../scratch/wire/scans.XXXXXXXX")
export DOTNET_PROCESSOR_COUNT=1
b=bench/representations/board/traversal/component
m=bench.representations.board.traversal.component.run
taskset -c 3 python -B "$b/build.py" "$out"
flock -n ../scratch/wire/timing.lock taskset -c 3 python -B -m "$m" --binary "$out/app/Apps" > "$out/scans.csv"
python -B -m "$m" --report "$out/scans.csv"
```

[Checks](Program.cs) run first on arrays and read-only wrappers. They
include the public example's duplicate condition, wildcard and weak tag
cases. Every valid measured scan checks both success and the returned
field. Arrays have 2, 14 or 62 fields, with no condition or one strong
tag first or last. A wrapper with the tag last exercises the fallback.

[The driver](run.py) rotates four labels so each occupies every position
once and each pair occurs once in each direction, then reverses the
sequence. Labels 0–3 select stock, indexed, guarded and indexed again.
Each sample warms 1,024 scans, then reads the process clock around
100,000 checked scans. This includes delegate dispatch, the result check,
GC and a pair of pipe signals. Current-thread managed allocation covers
a separate 4,096 scans. Input construction is outside both intervals.

Replay the [samples](scans.csv) with `python -B -m "$m" --report "$b/scans.csv"`.
CPU and allocation columns give medians in label order. The final two
columns compare the guarded helper and the absolute indexed-control
difference to the mean of the controls within a batch, then take medians.
The isolated process shares one heap across the variants. Use the
[whole requests](../) for retained memory, RSS and latency.

## Result on 30 December 2026

The native Linux x64 executable built with SDK 11.0.101 had SHA-256
`1b3547c619f547e3d0f8448922e86398d385aba8b45d18bdd33f9333b860fd49`.
With the matching tag last, median process CPU in ns per checked scan
was as follows.

| Input | Stock | Indexed | Guarded | Indexed again | Guarded vs indexed | Control gap |
|---|---:|---:|---:|---:|---:|---:|
| Array, 2 | 91.71 | 43.20 | 31.32 | 39.54 | −28.36% | 24.91% |
| Array, 14 | 187.14 | 152.60 | 76.27 | 120.48 | −45.29% | 30.49% |
| Array, 62 | 541.68 | 483.56 | 244.59 | 474.69 | −47.18% | 3.06% |
| Wrapper, 2 | 96.66 | 67.50 | 105.18 | 57.65 | +70.11% | 34.04% |
| Wrapper, 14 | 207.49 | 202.40 | 223.53 | 200.24 | +7.47% | 7.76% |
| Wrapper, 62 | 660.06 | 768.23 | 745.65 | 807.59 | −6.47% | 7.27% |

For both 14 and 62 fields the guarded array path beat the mean of
the indexed controls in every batch, with or without a condition.
At two fields the gap was noisy and some batches reversed. Wrapper
performance varied by size. At 14 wrapped fields the median difference
changed from +17% to −4% when the order reversed.

Stock allocated 32 B per scan on both representations. Indexed
allocated zero. Guarded allocated zero on arrays and 32 B on the
wrapper because it uses the original enumeration fallback. These
are measured managed bytes on the scanning thread. They exclude
array construction and server work.
