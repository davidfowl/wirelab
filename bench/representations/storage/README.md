# When is one field worth a collection?

[Research #282](https://github.com/davidfowl/wirelab/issues/282) ·
[Optimization plan #280](https://github.com/davidfowl/wirelab/issues/280) ·
[Applications and route declarations](../specialize/)

A synchronous handler needs one X-Trace value on `POST /single`. The fixed
reply at `GET /` ignores it. Compare the same handlers at `acf8a6e` with
three independent **experimental patches**. Apply each to a disposable
checkout. None changes the shipping API or server.

## Where the bytes go

| Trial | Small selected value | 4 KiB selected | 4 KiB ignored | Decision |
|---|---:|---:|---:|---|
| C# B/exchange | 485 → 445 | 8,645 → 8,607 | 197 → 200 | Keep the current array pending a smaller async representation. |
| Blood B/component call | 512 → 288 | 4,584 → 4,320 | See below | Reduce the copied plan before adoption. |
| Rattle via rustc B/exchange | 413 → 362 | 8,564 → 4,442 | 4,601 → 479 | Pursue the borrow with native timing and simpler dispatch. |

**[C#](csharp/trial.patch)** carries one HttpField through dispatch and lends
a span for the callback. Ordered repeats and retainable requests still get
arrays. This saves the array but keeps the text. The
[Release state machine probe](csharp/State.cs) measured Session growing
from 400 to 416 bytes and DispatchAsync from 256 to 272. Those are managed
value sizes on this runtime, excluding object headers and referenced data.
Suspensions can keep that state live. Adding the two sizes and subtracting
from per-request allocations would mix different lifetimes. A future trial
should keep the single field on the borrowed path alone.

**[Blood](blood/trial.patch)** moves the selected bytes into one slot on
required and optional routes. A count distinguishes absent, present and
excess. The [component probe](blood/probe.py) includes request construction,
Host, field capture, admission and access. It excludes line assembly and
sockets. One allocation disappeared, even for an empty value (480 → 216 B).
Absence and no selection both stayed at 216 B. Thirty-two retained values
stayed at 5,112 B. The copied HeaderSelection grew to 80 bytes, past the
64-byte lint guideline. The separate before and after timing batches ran
under variable compiler load. Use the paired loopback runs for CPU.

**[Rattle](rattle/trial.patch)** visits a complete field while the input
window is valid. A split field still uses bounded scratch. It normalizes
short names in 32 bytes and reuses a vector for longer names. A retained
value still owns its bytes. The ignored wide GET now allocates exactly as
much as the small GET (479.45 B). The [split checks](rattle/checks.patch)
exercise the name boundary, trailer, following request and line limit.
Rustc passed on both versions. Native Rattle and proof checks remain open.

The field slots follow the [known-field and request-lifetime comparisons](../../../docs/ARCHITECTURE.md#what-a-synchronous-endpoint-can-avoid)
in the earlier design study. The [retention study](../layouts/) explains
why a slice of a pooled buffer cannot be kept for later convenience.

## Mixed traffic

Two loopback client threads shared a single server. Each connection ran 64
requests on one route. The sequence rotated through all eight cases, including
two selected values with fixed and chunked framing. Six pairs each measured
8,192 exchanges after 1,024 warmups. Server CPU and p99 are measured per
exchange and RSS is sampled at the end of each pass.

| Trial | CPU µs before → after | Paired CPU | RSS KiB | p99 µs | Paired p99 |
|---|---:|---:|---:|---:|---:|
| C# | 88.82 → 87.95 | +5.2% | 61,352 → 61,024 | 2,109 → 2,255 | +16.3% |
| Blood | 24.25 → 21.55 | −12.5% | 2,490 → 2,528 | 1,197 → 818 | −45.8% |
| rustc compatibility | 25.00 → 23.78 | −5.9% | 1,696 → 1,652 | 1,336 → 981 | −3.0% |

Percentages are medians of changes **within each alternating pair**. The
other columns take a separate median for each build. These can point in
opposite directions. RSS and private dirty pages include runtime and code
pages. Neither measures retained payload directly. The two-thread sample
includes client scheduling and connection setup. Background builds and the
different CPU affinities across workloads limit timing conclusions.

### Do the CPU changes repeat?

The single-client runs repeated five cases at 16,384 exchanges after an
initial 4,096. On one small selected field the paired CPU changes went
from −3.5% to +3.1% for C#, +0.9% to −15.1% for Blood and −13.9% to +13.4%
for rustc. On the ignored 4 KiB case the rustc allocation saving held in
both meter samples, while CPU moved from −1.4% to +4.3% across the two
timing runs. No consistent speedup follows from these observations.
The next Rattle trial should compare the visitor with direct dispatch
on contiguous input and measure the split fallback separately.

## Replay

Use Linux x86-64, .NET SDK 11.0.101, Blood 0.0.19 and rustc 1.101.0. Run from
this checkout. Pick available CPUs and exclusive loopback ports. The fixed
body must echo unchanged. The existing consumers enforce cardinality and
check the two ordered fields on /echo. The /single echo measures delivery
of a required field. Its returned bytes do not verify the selected value.
The language checks cover the stored value separately.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=../storage-base
trial=../storage-trial
out=../scratch/storage-run
files=$PWD/bench/representations/storage
git worktree add --detach "$base" acf8a6e
git worktree add --detach "$trial" acf8a6e
git -C "$trial" apply "$files"/*/trial.patch
mkdir -p "$out"/{repeat,blood}
python -B -m bench.representations.storage.build "$base" "$out"
python -B -m bench.representations.storage.build "$base" "$out" --alloc
python -B "$files/blood/probe.py" "$base" "$trial" "$out/blood"
for v in before after; do
  dotnet run -c Release --file "$files/csharp/State.cs" -- "$out/$v/csharp/Http11.dll"
  python -B -m bench.representations.specialize.check "$out/$v" csharp blood rust
done
python -B -m bench.representations.paths.check "$out" csharp blood rust
taskset -c 4 python -B -m bench.representations.storage.run --alloc "$out/meter" > "$out/alloc.csv"
sync "$out"/{before,after}/{blood,rust}
for engine in rust blood csharp; do
  taskset -c 4 python -B -m bench.representations.storage.run "$out/before" "$out/after" --engines "$engine" --cases small wide absent one large fixed many echo --rounds 64 > "$out/$engine.csv"
done
taskset -c 3,4 python -B -m bench.representations.storage.mixed "$out/before" "$out/after" --engines rust blood csharp --cases mixed --rounds 128 > "$out/mixed.csv"
for engine in rust blood csharp; do
  taskset -c 4 python -B -m bench.representations.storage.run "$out/before" "$out/after" --engines "$engine" --cases one large wide fixed echo --rounds 256 > "$out/repeat/$engine.csv"
done
python -B -m bench.representations.storage.report "$out"
for tree in "$base" "$trial"; do
  git -C "$tree" apply "$files/rattle/checks.patch"
  rustc -A dead_code --edition=2024 -O --test "$tree/src/rattle/compat_tests.rs" -o "$out/checks"
  "$out/checks"
done
```

Omit the report argument to validate the saved samples. The separate
allocation pass counts two 4,096-exchange intervals with the .NET GC
or rustc allocator. Blood's seven component cases check the read values
against the same expected checksums in both versions.
