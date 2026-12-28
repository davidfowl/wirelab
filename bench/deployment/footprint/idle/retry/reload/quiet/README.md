# Does reloading the stream preserve the empty idle wait?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Records](duration.jsonl) · [First retry](../../quiet/) · [Original observations](../../../duration/)

The [second variant](../edit.py) reloads the transport from the connection
after the await. The capture still calls its measured slot `retry`.
Here that slot always contains **reload**. The control disables the zero-byte wait,
just as it did in the first trial.

**Reload met the zero-retention target across ten launches.** All
36,000 current GETs passed, including the 6,000 control GETs.
The shortest observed pause spanned 3,002,574,141 ns.

| Pending receives holding an 8 KiB array | First GET | Second GET | Third GET |
| --- | ---: | ---: | ---: |
| Stock, earlier | 2 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| First retry, earlier | 0 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| Reload | 0 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| Control | 2,000 / 2,000 | 2,000 / 2,000 | 2,000 / 2,000 |

The stock and first retry figures are historical. Only reload and the
two bracketing controls ran here. The original stock failure stays visible.

## What the samples mean

On Linux with .NET 11 JIT, each launch uses 1,000 persistent sockets.
The [driver](../../../duration/capture.py) checks a 1 KiB response per socket,
waits at least 200 ms, then observes the pending receive three times.
The next two sweeps reuse the same sockets. All readers must advance on
reuse and keep the same version and destination during the observations.

The [inspector](../../../duration/Observation.cs) samples one field of the
socket reader. It cannot detect changes between observations, exclude a
16-bit operation version wrapping, or measure how often a retry occurred.
These counts say nothing about other references to the array, total memory
or CPU. Repeated observations of a socket are correlated.

## Replay and repeat

Run from the repository root. The [wrapper](report.py) uses the original
checker and rejects a copy of the first retry archive. The exit status
tracks the reload target.

```bash
m=bench.deployment.footprint.idle.retry
python -B -m "$m.reload.quiet.report"
```

Reserve loopback port 28861 for a fresh capture. Pass its output directory
to the report to check the recorded host and library hashes too.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
bash bench/deployment/footprint/idle/duration/build.sh "$w"
python -B -m "$m.reload.edit" "$w/tree-stock"
dotnet publish "$w/tree-stock/comparison/boundary/csharp" -c Release \
  --disable-build-servers -o "$w/retry"
taskset -c 0-3 python -B -m "$m.quiet.capture" "$w"
python -B -m "$m.reload.quiet.report" "$w"
```
