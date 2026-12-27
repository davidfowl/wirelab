# Can we clear fewer bytes on the next GET?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Live heap](../split/live/) · [Shipping reader](../)

**Keep the current sizes.** A smaller first rent cut the amount returned
and cleared on a small GET by 95%. It cost more on a longer field.
Measured CPU and latency did not improve consistently.

The [experiment](build.py) changes disposable copies of the public
C# library at e95d2a66. Listener reads start with 512 bytes and grow on
the next refill after a full window. Ordinary response heads start at
256 bytes. We keep the existing zero-byte readiness wait, idle returns
and [write placement](../../../../csharp/idle_buffers/capacity/) up to
the original 8 KiB boundary. The writer can copy its head when it grows.
Both builds use .NET 11 runtime async and server GC.

## What gets cleared?

[Tracked leases](audit.txt) on both Linux and portable listeners gave
the same sizes. These are sums of rented lengths per GET. They count
reused arrays and say nothing about managed allocations per exchange.

| Request | Stock | Small | Small reader detail |
|---|---:|---:|---|
| First and two subsequent simple GETs, each | 16,384 B | 768 B | 512 input + 256 response |
| GET with a 1,024-byte field value | 16,384 B | 17,152 B | 512 input + 8,192 split line + 8,192 refill + 256 response |

The [audit](audit.py) requires zero live leases on each suspended wait.
Both transports caught a missing clear request and a retained lease.
The tracker itself always clears the arrays.

## Does Native AOT improve?

[Three rounds](aot.jsonl) used 1,000 connections and the same checked
store as the [deployment comparison](../split/). We rebuilt both versions
with SDK 11.0.101 and runtime 11.0.1. Four CPUs of shared quota, affinity
0–4. Each round rotated two launches of the same stock executable and
one small build. The [second client](aot.py) added one X-Pad field of
1,024 bytes. All 360,000 timed GETs passed. The two native builds also
passed the suffix, half-close, pipeline and 16-history checks.

| Field | Reader | GET/s | CPU µs/GET | p99 ms | Dispatch p99 ms | Exchange p99 ms | End MiB PSS |
|---|---|---:|---:|---:|---:|---:|---:|
| None | Stock | 57,392 | 27.07 | 27.61 | 21.12 | 23.12 | 17.26 |
| None | Small | 68,953 | 21.21 | 27.48 | 15.09 | 19.72 | 17.07 |
| None | Repeat | 68,745 | 21.36 | 23.79 | 12.81 | 17.29 | 17.25 |
| 1 KiB | Stock | 40,258 | 36.91 | 43.74 | 24.03 | 35.68 | 24.92 |
| 1 KiB | Small | 40,900 | 40.25 | 47.18 | 27.05 | 37.63 | 24.31 |
| 1 KiB | Repeat | 48,910 | 29.70 | 36.92 | 17.43 | 30.53 | 26.21 |

Each cell is a median of three starts. The first p99 includes dispatch.
CPU ratios against the paired control mean ranged from 0.70 to 1.37
without padding and 0.45 to 1.49 with it. A third start can reverse a
two-start result. These short runs cannot establish a winner.

## What about longer runs?

The [shared-runtime run](trials.jsonl) used the [original three-cohort
schedule](../#workload-and-replay) with no extra field. In these files
`lazy` means the small candidate. Both controls use the shipping reader.
Across 2,592,000 verified timed GETs, total server CPU per GET was
40.95 µs against 38.29 and 37.64 µs, **7.9% higher** than the controls'
mean. The per-round ratios were 0.90, 1.28 and 1.09.

| Reader | GET/s | Release p99 ms | Dispatch p99 ms | Exchange p99 ms | End MiB PSS |
|---|---:|---:|---:|---:|---:|
| Stock | 45,489 | 38.97 | 16.87 | 29.40 | 89.07 |
| Small | 40,038 | 49.51 | 24.40 | 37.47 | 88.12 |
| Repeat | 55,360 | 36.48 | 18.21 | 29.80 | 88.21 |

These medians cover nine cohorts per reader. In the [quiet runs](idle.jsonl)
an apparent 11 MiB difference was already present before any GET.
Both readers hold zero input leases there. This rules out attributing
that whole difference to smaller HTTP buffers.

## What caught an incorrect change?

[Lean](Window.lean) bounds growth per lease under successful pool calls,
a single reader and a completed prior write. The earlier once-per-connection
bound fails when the idle wait returns the array. The model allows larger
pool buckets. It does not verify the compiled code.

The [wire checks](check.py) passed on both transports even with growth
disabled. They covered field cuts at 511, 512, 513 and 8,192 bytes,
fixed and chunked echoes of 9,287 bytes and a subsequent pipelined GET.
The [compiled refill test](Window.cs.in) kept a final G untouched until
consumed. With this platform's 512-byte bucket, consuming 511 bytes kept
the small window and consuming 512 grew it to 8,192. The altered reader
stayed at 512. The separate response test checks the original one-write
boundary on borrowed streams.

## Replay and reproduce

```bash
source env.sh
d=bench/deployment/heap/sustained/buckets
pkg=bench.deployment.heap.sustained
python -B -m "$pkg.report" "$d"
python -B -m "$pkg.buckets.aot"
python -B -m unittest "$pkg.buckets.test_buckets"
lean -DwarningAsError=true "$d/Window.lean"
lean -DwarningAsError=true bench/csharp/idle_buffers/capacity/Capacity.lean
```

For fresh runs use an absolute `$out` from the [deployment build](../../../#reproduce-on-linux-x64).
Build outside the timing runs. The AOT output has its own folder.

```bash
set -eu
work=$(mktemp -d)
mod=$pkg.buckets
python -B -m "$mod.build" "$work" "$out"
python -B -m "$mod.audit" "$work" --build
python -B -m "$mod.check" "$work" --build
for arm in stock small; do
  dotnet publish "$work/sources/$arm/comparison/boundary/csharp" -c Release --disable-build-servers \
    -r linux-x64 --self-contained -p:PublishAot=true -p:CppCompilerAndLinker=g++ -o "$work/publish/$arm"
done
python -B -m "$mod.aot" --prepare "$work"
run_trial() {
  taskset -c 0-4 unshare --user --map-root-user --net python tools/netns.py python -B -m "$@"
}
run_trial "$mod.audit" "$work"
run_trial "$mod.check" "$work"
run_trial "$pkg.run" "$work/sources/stock" "$work/sources/small" "$work/trials.jsonl"
run_trial "$pkg.run" "$work/sources/stock" "$work/sources/small" "$work/idle.jsonl" --idle
python -B -m "$pkg.report" "$work"
run_trial "$mod.aot" --capture "$work"
run_trial "$mod.aot" --check "$work"
```
