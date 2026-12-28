# Waiting before the fields are complete

[Results](frames.jsonl) use the [same census](../../heap/) with two
fresh builds and the order reversed. The reader recognizes
`FinishExchange`. Replay requires it to be absent at both waits, since
the first byte of the next request has not yet completed a head.

**The idle target failed.** All 16,000 GETs passed, but two of 1,000
peers in the second step idle snapshot held an 8 KiB receive array each
(16,432 shallow bytes total). The other three idle snapshots had none.
The snapshots cannot say how long these reads lasted. All four partial
snapshots held 16,432,000 bytes of direct arrays.

Moving work past the fields reduced the suspended `Session` from 448
to 360 bytes at both waits. Across 1,000 peers that saved 88,000 bytes
in continuation objects. Each total below includes all 1,024 slots.

| Wait | Stock frames, bytes | Step frames, bytes | Stock PSS, KiB | Step PSS, KiB |
| --- | ---: | ---: | ---: | ---: |
| Idle | 955,072 | 867,072 | 25,577 / 25,405 | 20,608 / 25,069 |
| After G | 1,147,072 | 1,059,072 | 41,544 / 36,315 | 37,297 / 35,542 |

The first stock snapshot after G used four GC heaps. The other seven
snapshots used one. These two launch orders cannot isolate the cause
of the PSS differences or establish a release budget.

The reader counts shallow continuation sizes after two forced
collections. Linux PSS is sampled before collection. The aggregate
archive records build hashes and counts. The temporary dumps are removed
by the capture driver. The results are specific to this .NET 11 JIT.

## Reproduce

Run from the repository root. Fresh captures require Linux x64, four
CPUs and a matching .NET 11 SDK and runtime. The archived report exits 1
to retain the idle miss. A fresh report also checks the two DLL hashes
for each build against disk.

```bash
m=bench.deployment.footprint.idle.session.after_fields.heap
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
# Fresh run
export DOTNET_PROCESSOR_COUNT=4
w=$(mktemp -d)
python -B -m "$m.capture" build "$w"
taskset -c 0-3 python -B -m "$m.capture" capture "$w"
python -B -m "$m.report" "$w"
```
