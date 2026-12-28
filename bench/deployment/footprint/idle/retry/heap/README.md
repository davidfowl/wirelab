# Does readiness retry change the suspended read?

**The retry build had a larger `Fill` continuation.** Its shallow size
rose from 104 to 128 bytes at both waits, adding 24,000 live bytes across
1,000 connections. All other measured frame sizes and caller links matched.

| Parked before | Stock frame bytes | Retry frame bytes |
| --- | ---: | ---: |
| Next GET | 955,072 | 979,072 |
| Rest of GET after G | 1,147,072 | 1,171,072 |

[Both orders](frames.jsonl) used the [session census](../../session/heap/)
with the [private retry](../edit.py). All 16,000 GETs passed. At the idle
snapshots every receive destination was empty. After G both builds held
16,432,000 bytes of direct arrays. The PSS comparison reversed between
orders at both waits.

The frame totals include 1,024 slots after two forced collections. These
.NET 11 JIT snapshots cannot attribute Native AOT allocation per GET or
establish how long each wait lasted. See the [duration checks](../quiet/).

From the repository root, replay the stored aggregate or use a fresh
private directory on Linux x64 with a matching .NET 11 SDK and runtime.

```bash
m=bench.deployment.footprint.idle.retry.heap
python -B -m "$m.report"
# Fresh capture
source env.sh
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m.capture" build "$w"
taskset -c 0-3 python -B -m "$m.capture" capture "$w"
python -B -m "$m.report" "$w"
```
