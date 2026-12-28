# Where does the session state go?

Moving request processing into `ExchangeStep` reduced the suspended
`Session` from 448 to 144 bytes. After the **G** of the second GET,
`RequestLine` resumed through a 416-byte `ExchangeStep`, then `Session`.
That leaves **304 fewer bytes per idle peer** but **112 more per partial
request** on this .NET 11 JIT.

| Wait | Stock frames, bytes | Step frames, bytes | Stock PSS, KiB | Step PSS, KiB |
| --- | ---: | ---: | ---: | ---: |
| Idle | 955,072 | 651,072 | 25,454 / 28,391 | 29,935 / 29,394 |
| After G | 1,147,072 | 1,259,072 | 36,790 / 35,092 | 38,464 / 38,231 |

Totals include 1,024 slot frames. [Both orders](frames.jsonl) passed
16,000 GETs in total, including a second checked 1 KiB reply on each
original socket. At the idle checkpoints all 1,000 receive destinations
were empty. After G the directly held arrays totaled 16,432,000 bytes
on both builds. These are snapshots, not lifetime guarantees.

The [frame reader](../../../first_fill/writer/reconnect/frames/) counts
shallow continuation sizes after two forced collections. Replay checks
the observed sizes, counts and caller links. Linux process PSS was sampled
before collection and was higher for step in every pair. GC heap counts
varied from one to four. Two orders on diagnostic builds cannot establish
a process memory budget.

## Replay and capture

From the repository root, use Linux x64 with the matching .NET 11 SDK
and runtime for capture. Only inspect the disposable local store. The
reader removes its temporary dumps. The archive contains aggregates.

```bash
m=bench.deployment.footprint.idle.session.heap
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
# Fresh run
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m.capture" build "$w"
taskset -c 0-3 python -B -m "$m.capture" capture "$w"
python -B -m "$m.report" "$w"
```

A fresh run checks both DLL hashes against the files on disk. Any
nonempty idle read fails the target even when all replies passed.
