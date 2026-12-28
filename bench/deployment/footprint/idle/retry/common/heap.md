# Did sharing the await shrink the suspended read?

**No.** The shared await and [reload](../reload/) each left a
120-byte `Fill` frame. Stock used 104 bytes. Across 1,000 connections
the shared await still cost 16,000 extra live bytes at either wait.

| Wait | Stock frames, bytes | Shared frames, bytes | Stock PSS, KiB | Shared PSS, KiB |
| --- | ---: | ---: | ---: | ---: |
| Between GETs | 955,072 | 971,072 | 25,451 / 22,076 | 26,956 / 23,266 |
| After the G of the next GET | 1,147,072 | 1,163,072 | 35,514 / 33,809 | 38,747 / 39,597 |

[Both launch orders](frames.jsonl) agreed on the shallow frame sizes
and caller links. All 16,000 GETs passed. Every idle receive destination
was empty in the snapshots. After G both builds directly held 16,432,000
bytes of arrays. The [census](../../session/heap/) includes 1,024
connection slots and counts frames after two forced collections.

The shared build's process PSS was higher in every pair, measured before
collection. These eight diagnostic JIT runs each used one server GC heap.
They cannot establish the cause of the PSS difference or predict Native
AOT allocation per GET.

## Replay and repeat

From the repository root, replay the aggregates with Python. For a
fresh run use Linux x64 with .NET 11, a private directory and exclusive
use of loopback port 28739 if network namespaces are unavailable.

```bash
m=bench.deployment.footprint.idle.retry.common.heap
python -B -m "$m" report
# Fresh capture
source env.sh
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m" build "$w"
python tools/netns.py taskset -c 0-3 python -B -m "$m" capture "$w"
python -B -m "$m" report "$w"
```

Here namespace creation was denied, so the capture ran on the reserved
port without `python tools/netns.py`. The final command also checks the
DLL hashes against the captured builds.
