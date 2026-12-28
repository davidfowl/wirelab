# Where did the other 70 MiB go?

[Issue #365](https://github.com/davidfowl/wirelab/issues/365) · [Original study](../) · [Aggregate readings](trials.jsonl) · [Replay](report.py)

**Roughly 33 MiB was in file images and runtime double mappings.**
The rest moved considerably. At the original revision, about 24 MiB
was in GC mappings after traffic. Another 8–19 MiB was in the main
heap and mappings consistent with glibc arenas. That last category
explains 10.91 MiB of the 11.18 MiB swing between ordinary launches.

The [original 67.92 and 77.00 MiB](../#capacity-matters-even-with-four-clients)
were Linux proportional set size (PSS) before forced collection. The
2.92 and 2.93 MiB were managed estimates **after** collection in other
processes. Subtracting the latter from the former would put uncollected
objects and free GC pages in the native budget.

## Ordinary JIT servers

Fresh launches with 1,024 slots and 1,000 open sockets. Each column
is one complete process, in MiB. PSS divides shared pages among their
mappers. Kernel socket memory and the client are outside this budget.

| PSS | 77a253cb first | 77a253cb reverse | 90329ad4 first | 90329ad4 reverse |
|---|---:|---:|---:|---:|
| Assemblies | 16.24 | 16.26 | 16.18 | 16.21 |
| Runtime and host | 4.89 | 4.94 | 4.91 | 4.96 |
| JIT compiler image | 3.78 | 3.77 | 3.78 | 3.78 |
| Other files | 2.84 | 2.83 | 2.84 | 2.83 |
| Runtime double mappings | 5.32 | 5.17 | 5.15 | 5.44 |
| GC including free regions and bookkeeping | 23.89 | 23.77 | 10.29 | 10.45 |
| Main heap and likely glibc arenas | 19.09 | 8.18 | 8.28 | 17.03 |
| Stack mappings | 0.55 | 0.51 | 0.55 | 0.52 |
| Other anonymous pages | 0.62 | 0.62 | 0.64 | 0.79 |
| **Process PSS** | **77.25** | **66.07** | **52.65** | **62.05** |

The first column's GC union includes about 21.32 MiB in non-frozen
committed segments, 2.43 MiB in free regions, 0.13 MiB of bookkeeping
and handles, and 0.01 MiB shared between categories within a mapping.
The subsequent dump counted 18.87 MiB of non-free managed objects.
A walk includes unreachable objects. These figures overlap.

All four stock dumps had zero nonempty arrays in the inspected Wire
fields. The pool held 13 and 12 arrays of 8 KiB in the first two
columns. The [existing held-buffer control](../#who-owns-the-arrays)
demonstrates the distinction. Server GC was on. ClrMD reported one
subheap in these dumps even though the runtime saw four processors.

[77a253cb](https://github.com/davidfowl/wirelab/commit/77a253cb)
matches the original study. [90329ad4](https://github.com/davidfowl/wirelab/commit/90329ad4)
was main when this investigation started. The request cap changed
from 100 to 1,000 between revisions, among other changes. Warmup can
therefore retire different numbers of connections. Compare within a
column or a launch. This experiment cannot assign a saving to that change.

## What can actually be released?

The following **diagnostic** processes had a startup hook. Each row
follows a single process across actions with all 1,000 connections held.

| Original revision | After traffic | After first action | After second action |
|---|---:|---:|---:|
| GC only, first | 68.39 | 49.11 | — |
| GC only, reverse | 77.78 | 57.70 | — |
| GC then trim, first | 67.78 | 46.17 | 42.18 |
| GC then trim, reverse | 78.17 | 57.27 | 57.11 |
| Trim then GC, first | 79.27 | 78.19 | 56.50 |
| Trim then GC, reverse | 78.87 | 77.86 | 59.38 |

* In the GC-only pair both managed estimates ended at 2.94 MiB.
  The **57.70 MiB** process still had 28.01 MiB of files, 5.48 MiB of
  double mappings, 18.24 MiB of likely native heaps, 4.58 MiB of GC
  mappings **including** the managed data, 0.59 MiB of stacks and
  0.79 MiB of other anonymous memory, plus rounding.
* Two aggressive full collections with a finalizer wait between them
  reduced PSS by 18.48–21.69 MiB in these six launches. The equivalent
  range on 90329ad4 was 4.92–7.37 MiB. A repeated initial sample with
  no intervention moved at most 52 KiB in those two sets.
* glibc `malloc_trim(0)` reduced PSS by 0.16–3.99 MiB on the four
  original-revision rows that called it. In the 3.99 MiB case the
  candidate heap mappings dropped by exactly 4,088 KiB. No generation
  count changed during trim. In the 0.16 MiB case glibc still reported
  17.60 MiB in use. Free space, cached blocks and allocations still
  owned by the runtime have different release behavior.
* With `MALLOC_ARENA_MAX=1` the secondary arena shapes disappeared.
  The two original-revision launches still ended with 7.83 and 17.58 MiB
  in use per glibc, and 45.41 and 55.76 MiB PSS. Arena count alone
  cannot explain the difference.

## Does the memory disappear on its own?

Two more launch orders sampled immediately, at one and five seconds,
then after trim. With default tiering on 77a253cb, PSS stayed near
78.1 and 89.3 MiB for five seconds. Trim then released about 0.32
and **20.81 MiB**, respectively. In the latter run glibc already
reported 23.49 MiB free just after traffic. With tiering off, the
two runs also differed sharply in glibc bytes in use (10.15 vs
1.83 MiB immediately after traffic). Disabling tiering changes the
generated code, allocation history and when work finishes.

## Is the JIT retaining native allocations?

The installed runtime defines a [16 MiB JIT slab cache limit](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/runtime/src/coreclr/inc/clrconfigvalues.h#L312).
[CoreCLR's JIT host](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/runtime/src/coreclr/vm/jithost.cpp#L146-L215)
can retain temporary compiler storage for reuse and age it out on
[finalizer thread activity](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/runtime/src/coreclr/vm/finalizerthread.cpp#L632).
This storage is separate from the compiler image and the code it emits.

We changed just `DOTNET_JitHostMaxSlabCache=0` on disposable diagnostic
launches and kept tiering enabled. Values are the first reading after
traffic, before trim or forced GC, in MiB. Each pair used fresh processes.

| Revision and order | glibc in use, default | Cache off | PSS, default | Cache off |
|---|---:|---:|---:|---:|
| 77a253cb first | 4.73 | 1.86 | 69.41 | 64.61 |
| 77a253cb reverse | 7.79 | 1.76 | 68.12 | 69.70 |
| 90329ad4 first | 3.15 | 1.63 | 54.53 | 49.86 |
| 90329ad4 reverse | 2.88 | 1.65 | 52.68 | 51.09 |

**The cache contributes to the native footprint.** Turning it off
lowered glibc bytes in use in all four comparisons. PSS rose in one.
The large 17–18 MiB in-use readings did not recur in this control
series, so it cannot assign the entire swing to that cache. A future
test should track native allocation sites through repeated bursts and
measure startup CPU and tail latency before considering any tuning.

## What counts as evidence?

* [Capture](capture.py) samples the same process's `smaps_rollup` and
  then [individual mappings](maps.py). Totals differ slightly due to
  rounding and elapsed time. Maximum drift was 25 KiB. The ClrMD helper starts **after** the
  last PSS sample so it cannot share runtime images during measurement.
  A pilot that started the reader earlier perturbed later samples.
  The [reader extension](reader.patch) uses the parent study's
  build-ID check and the driver discards the dump after the walk.
* We intersect ranges under the assumption that mappings are stable
  between the last sample and the dump. The GC column uses a union
  and the [lower bound](../memory.py) on its PSS. `uncertain` is the
  possible additional amount already in other (zero in all 40 launches). The base run checked
  category lower bounds against the union. Later runs and the replayable
  capture also reject overlapping GC range lengths before rounding.
  Stack mappings can contain adjacent data. The runtime's double
  mappings include aliases, stubs and slack. They cannot all be
  charged to generated method bodies.
* **Native heap attribution is an estimate.** We include Linux
  `[heap]` and anonymous writable mappings starting at a 64 MiB
  boundary followed by an inaccessible range ending exactly 64 MiB
  from that start. These shapes and their response to trim and
  arena limits support the classification. They do not identify
  individual allocation sites. Extents can differ from glibc's
  arena total by as much as 19.84 MiB in the cache-off controls. A small residual measures coverage of
  mapping categories, with no guarantee of precise ownership.
* [The hook](Hook/NativeHook.cs.in) adds one thread and some managed
  state. Its `mallinfo2` byte counts are allocator accounting.
  `uordblks` includes cache-retained blocks and `fordblks` counts free
  space, which can be nonresident. Separate mmaps appear in
  `hblkhd`. Never add these counters to PSS. `used` is
  `GC.GetTotalMemory(false)`, an estimate. `heap`, `committed` and
  `fragmented` describe the last completed GC. `allocated` is cumulative.
  The study makes no recommendation to force collections, trim on a
  request path or change runtime defaults.

## Repeat

Linux x64, glibc 2.41, .NET SDK 11.0.101 and runtime 11.0.1, Go 1.27.5,
GNU patch and readelf. The helper uses ClrMD 4.1.745802. Four shared
CPUs, affinity 0–3. Server processes use `DOTNET_PROCESSOR_COUNT=4` and
`DOTNET_gcServer=1`. Each fresh process served 150,000 warmup GETs
and 40,000 measured GETs from four senders. The [client](../../smallest/client.py)
checks status, length and each byte of a three-byte stored value.
The driver verifies 1,000 established sockets at each measurement
and after the dump. Each experiment repeats in reverse launch order.
Host load varied substantially, particularly in the idle experiment.
These are memory observations with two repetitions, with no CPU or
latency ranking.

From the repo root, replay without running the server.

```sh
python -B -m bench.deployment.footprint.ledger.report
python -B -m unittest bench.deployment.footprint.ledger.test_report
```

For a fresh capture use a private directory outside the checkout
with room for one dump. Use an isolated host with the loopback port
available, diagnostics enabled, and no allocator or JIT overrides.
Run sequentially to avoid changing the resident share of runtime images.

```sh
set -eu
umask 077
out=$(mktemp -d)
bash bench/deployment/footprint/ledger/build.sh "$out"
for experiment in base settle slabs; do
  taskset -c 0-3 python -B -m bench.deployment.footprint.ledger.capture \
    "$out" "$experiment" > "$out/$experiment.jsonl"
done
cat "$out/base.jsonl" "$out/settle.jsonl" "$out/slabs.jsonl" > "$out/all.jsonl"
python -B -m bench.deployment.footprint.ledger.report "$out/all.jsonl"
```

Only aggregate JSON belongs in the archive. The hashes describe
the available binaries, including the hook even on stock rows where
it was never loaded. Rebuilds can differ. The replay checks consistency
within the run. It cannot recreate the discarded mappings from JSON.
