# What if the POST body or reply must wait?

**Step allocated 207.125 extra bytes per POST when either operation
suspended.** Suspending both had the same extra cost. With both operations
inline, allocations tied. The difference held in all six rounds. Stock
and repeat allocated the same number of bytes throughout.

| Wait | Stock B/POST | Step B/POST | Stock / step / repeat median process CPU ns/POST |
| --- | ---: | ---: | ---: |
| Neither | 353.250 | 353.250 | 1,404 / 1,396 / 1,358 |
| Body read | 676.125 | 883.250 | 1,888 / 2,029 / 1,938 |
| Reply write | 836.125 | 1,043.250 | 2,167 / 2,227 / 2,273 |
| Both | 1,148.125 | 1,355.250 | 2,674 / 2,744 / 2,561 |

The table uses the exact allocation counts divided by 65,536 POSTs per
row. The replay rounds to two decimals. CPU varied in every mode.
With both waits, step cost less CPU than both controls once and more
than both three times. These counters cannot identify a specific object.

## What ran?

All 4,718,592 measured POSTs passed across 18 launches with 4,718,592
registered and resumed operations. The [peer](Program.cs) supplies a complete head, then a three-byte body
that alternates between `abc` and `xyz`. It checks both headers, target,
method, authority, body, empty trailers and the entire echo including
Date and the final close. The body read, response write, both or neither
can suspend. The driver completes a pending operation only after its
continuation registers. It checks resumes and outcomes in the live run.

The [runner](run.py) uses one probe DLL with the two managed library
inputs from the [after-fields build](../build.sh). Step is scratch.
Stock repeats unchanged. Every permutation runs once in fresh .NET 11
processes with JIT tiering off. Each process runs the four modes in
fixed order. Each mode warms 128 connections then measures 1,024 more
with 64 POSTs apiece. The allocation counter covers the driver thread
including resumed work. CPU covers the process. Both include the peer.
This isolates suspension from socket I/O and idle EOF. It measures
neither retained memory nor load latency.

## Reproduce

Replay the [counts](trials.csv) and [manifest](builds.sha256) from the
repository root. Live runs also rehash the DLLs before and after capture.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=4
d=bench/deployment/footprint/idle/session/after_fields
m=bench.deployment.footprint.idle.session.after_fields.io.run
python -B -m "$m" report "$d/io"

# Fresh comparison
work=$(mktemp -d)
mkdir "$work/native"
bash "$d/build.sh" "$work/native"
python -B -m "$m" build "$work/io" "$work/native"
taskset -c 0-3 python -B -m "$m" capture "$work/io" > "$work/io/trials.csv"
python -B -m "$m" report "$work/io"
```
