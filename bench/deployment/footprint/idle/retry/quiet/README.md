# Does retry leave an idle receive holding an array?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Aggregate records](duration.jsonl) · [Earlier stock observations](../../duration/)

**Retry met the zero-retention target in all ten launches.** Each
pause spanned at least 3.002 seconds. All 36,000 current GETs passed,
including 6,000 on the two unmodified positive controls bracketing the
ten candidate processes. The earlier stock result remains a failure.

| Pending reads retaining 8 KiB | First GET | Second GET | Third GET |
| --- | ---: | ---: | ---: |
| Earlier stock | 2 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| Retry | 0 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| Current control without the zero-byte wait | 2,000 / 2,000 | 2,000 / 2,000 | 2,000 / 2,000 |

## What we checked

On a readiness signal, the [private change](../edit.py) tries a positive
read on the Linux socket watch. If the read would block, it goes back to
waiting without a destination. These observations check the resulting
pending operations. They cannot say how often a retry occurred.

The [original driver](../../duration/capture.py) sends one GET per peer
on 1,000 connections and verifies every 1 KiB reply. After at least
200 ms of silence it takes a baseline and then repeats the inspection at
least one and three seconds later. It runs two more sweeps on the same
sockets. Every reader must advance on reuse, then keep its operation
version and destination at the three observations. The control disables
the watch's zero-byte wait and must hold a distinct 8 KiB array per peer.

The candidate target is zero nonempty idle windows. The comparison with
stock uses an earlier run. Neither the three samples within a pause nor
the three sweeps on a connection are independent trials. The same
[observer limitations](../../duration/#how-did-we-measure-a-wait) apply,
including possible perturbation by inspection, the 16-bit version and
the state between samples. No claim about CPU, PSS or other transports
follows from these counts.

## Replay or repeat

From the repository root, the [report](report.py) checks the full
historical and current schedules. The exit status evaluates the current
target. Passing the work directory also checks the current DLL hashes.

```bash
m=bench.deployment.footprint.idle.retry.quiet
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```

For a fresh Linux .NET 11 JIT capture, reserve loopback port 28861.
The [original build](../../duration/build.sh) publishes stock and
control separately. Only the disposable stock source tree receives the
candidate edit. The control remains unchanged.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
bash bench/deployment/footprint/idle/duration/build.sh "$w"
python -B -m bench.deployment.footprint.idle.retry.edit "$w/tree-stock"
dotnet publish "$w/tree-stock/comparison/boundary/csharp" -c Release \
  --disable-build-servers -o "$w/retry"
taskset -c 0-3 python -B -m "$m.capture" "$w"
python -B -m "$m.report" "$w"
```
