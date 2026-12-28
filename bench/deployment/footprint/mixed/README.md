# Why did the stopped C# server grow by 17 MiB?

**Keep the existing server and runtime defaults.** The [original step](../../../../tests/server/writer_pressure/mixed/#what-stayed-in-memory)
repeated between stops 12 and 13. Almost all of it landed in mappings
consistent with native allocator arenas. Disabling the [JIT slab cache](../ledger/#is-the-jit-retaining-native-allocations)
did not reliably prevent it. This test gives us no reason to change HTTP
buffer ownership or force collections on the request path.

## Same build, fresh processes

[All eight runs](trials.jsonl) passed the unchanged [Vigil and timing checks](../../../../spec/vigil/check.py).
These four ran without a diagnostic hook. Changes compare the same stops
in each process. The last column adds server CPU over all 16 stop windows.

| Cache | Order | PSS change, KiB | Arena-shaped change, KiB | PSS at 16, KiB | CPU at 13, ms | Total CPU, ms |
|---|---|---:|---:|---:|---:|---:|
| Default | First | +17,888 | +17,444 | 64,610 | 453 | 1,785 |
| Default | Reverse | +17,740 | +17,456 | 64,618 | 368 | 1,385 |
| Off | First | +19,996 | +19,848 | 63,898 | 546 | 1,720 |
| Off | Reverse | +184 | 0 | 45,126 | 403 | 1,511 |

Looking only at the reverse pair would suggest we found a switch that
saves 19 MiB. The first pair shows why we cannot recommend it. CPU also
moved in opposite directions. No allocation site or speed advantage
follows from these measurements.

## What was left on the GC heap?

Four fresh launches with the observer let us separate pages from objects.
All sizes below are KiB, rounded. Managed change is the estimated heap
change between stops 12 and 13. The last two columns count object sizes
including headers in the dump after collection and trim.

| Cache | Order | Managed change | PSS at 16 | After GC | After trim | Managed objects | Pooled byte arrays |
|---|---|---:|---:|---:|---:|---:|---:|
| Default | First | +307 | 65,359 | 63,351 | 42,639 | 1,081 | 874 |
| Default | Reverse | +287 | 64,591 | 64,399 | 59,063 | 930 | 746 |
| Off | First | +280 | 47,111 | 46,903 | 43,827 | 1,071 | 866 |
| Off | Reverse | +271 | 65,323 | 63,991 | 42,763 | 1,053 | 858 |

**No nonempty byte arrays remained in the inspected Wire fields** across
the four dumps. Two contained a Wire object and two contained none. The
pools held 30–33 byte arrays each. The dumps also contained two or three
managed socket objects. All 384 tracked live socket identifiers had
disappeared from the respective servers at their stop checks.

Why can process memory rise even when the allocator has freed the bytes?
In the reverse cache-off run, glibc reported just 35 KiB more arena space
in use and **20,061 KiB more free** at stop 13. PSS rose 20,072 KiB.
Later, trimming released 21,228 KiB of PSS. In the reverse default run,
glibc still reported 18,183 KiB in use after trim. The cache setting
changed allocator accounting in this sample. Neither the individual
allocation sites nor a guarantee of eventual release follow from it.

This resolves the immediate buffer question for this workload.
[The open target](https://github.com/davidfowl/wirelab/issues/296)
compares C# with nginx before traffic and with 1,000 peers. These
restart runs cannot satisfy that target. In particular Native AOT
does not use this JIT cache.

## How to repeat it

Use Linux x64 with glibc 2.33 or newer, the pinned .NET 11 SDK, Python,
`readelf` and a working [Vigil](../../../../vigil/) binary. Run from the
repository root. Build Vigil with `scripts/ci/vigil.sh` first if needed.
The recording used SDK 11.0.101, runtime 11.0.1, glibc 2.41, server GC,
four logical processors and the server and test from
[eaec20ca](https://github.com/davidfowl/wirelab/tree/eaec20ca).
Avoid competing .NET processes during collection. They change the
proportional cost of shared files.

```sh
# Replay the archived observations, including the original Vigil checks.
python -B -m bench.deployment.footprint.mixed.report

# Capture a new series in a private directory.
work=$(mktemp -d)
bash bench/deployment/footprint/mixed/build.sh "$work"
python -B -m bench.deployment.footprint.mixed.capture "$work" > "$work/runs.jsonl"
python -B -m bench.deployment.footprint.mixed.report "$work/runs.jsonl"
```

Each process runs the same [mixed stop test](../../../../tests/server/writer_pressure/mixed/)
including the seventeenth listener's pipelined recovery. The first block
runs default and cache-off with the [observer](../ledger/Hook/NativeHook.cs.in),
then cache-off and default without it. The second block reverses the order.
The only cache override is `DOTNET_JitHostMaxSlabCache=0` in the child.
Tiered compilation stays enabled. The observer adds a thread and allocations.

* `rows` records the original stop window. CPU is process time while waiting
  for shutdown. It includes all server threads, including compilation.
  It excludes traffic setup, observation, collection, trim and the heap walk.
* `samples` starts after the driver reads both incomplete responses to EOF.
  Linux proportional set size (PSS) divides shared resident pages between
  processes. The rollup and individual maps are sampled separately.
  [Arena shapes](../ledger/maps.py) are a heuristic. The observer's
  `mallinfo2` counts allocated and free space in arenas, including cached
  allocations. Neither count measures residency. Never add them to PSS.
* After stop 16 the observer requests two aggressive full collections around
  a finalizer wait, then separately calls glibc `malloc_trim(0)`. Only then
  does the [reader](../Reader/Program.cs) start. It checks the runtime build
  ID and walks a temporary dump. The archive contains aggregate counts.
  Keep the working directory private, especially if a run is interrupted.
  The [field walk](../Reader/Buffers.cs) counts direct array references.
  It cannot establish reachability or identify everything alive at stop 13.
