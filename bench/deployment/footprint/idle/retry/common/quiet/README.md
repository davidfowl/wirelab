# Does the common wait retain an idle input buffer?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Aggregate observations](duration.jsonl)

The [candidate](../edit.py) shares the initial zero-byte wait across both
transports. On a Linux watch, a receive that would block returns to that
same wait. This run covers only the Linux watch on .NET 11 JIT. The
[driver](../../quiet/capture.py) calls the common-wait build `retry`.

**No common-wait receive held an 8 KiB destination at any sample.**
All 36,000 GETs passed. The shortest observation interval from the
first sample to the last was 3,002,585,582 ns.

| Pending reads retaining 8 KiB | First GET | Second GET | Third GET |
| --- | ---: | ---: | ---: |
| Common wait | 0 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| Control | 2,000 / 2,000 | 2,000 / 2,000 | 2,000 / 2,000 |

Ten launches served three sweeps of 1,000 GETs on the same sockets per
launch. Each sweep checked every 1 KiB reply, waited at least 200 ms,
then inspected each pending receive three times. The control disabled
the empty wait and ran before and after the ten launches.

The [stock](../../../duration/), [first retry](../../quiet/) and
[reload](../../reload/quiet/) runs are historical. The [inspector](../../../duration/Observation.cs)
measures the pending receive's destination. These samples cannot count
retries, rule out changes between inspections or establish total memory use.

## Replay from the repository root

The [report](report.py) keeps the historical stock misses visible and
rejects the earlier candidate archives. A single retained 8 KiB destination
in the current candidate fails the target.

```bash
python -B -m bench.deployment.footprint.idle.retry.common.quiet.report
```

For a fresh capture, reserve loopback port 28861. Supplying the work
directory to the report also checks the DLL hashes.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=4
m=bench.deployment.footprint.idle.retry
w=$(mktemp -d)
bash bench/deployment/footprint/idle/duration/build.sh "$w"
python -B -m "$m.common.edit" "$w/tree-stock"
dotnet publish "$w/tree-stock/comparison/boundary/csharp" -c Release \
  --disable-build-servers -o "$w/retry"
taskset -c 0-3 python -B -m "$m.quiet.capture" "$w"
python -B -m "$m.common.quiet.report" "$w"
```
