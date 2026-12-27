# Parse the length once, keep its spelling only on demand

[Experiment #281](https://github.com/davidfowl/wirelab/issues/281) ·
[Endpoint consumers](../specialize/) · [Framing rules](../../../spec/FRAMING.md)

An echo endpoint reads two ordered X-Trace lines and returns three bytes.
The parser needs the body length. The handler has no use for the decimal text.
The [initial .NET and Blood patch](original.patch) and
[Rattle trial](native/trial.patch) use the same consumer as `cdbdca5e`.
No endpoint declaration changed. The C# measurements below
describe that first byte reader. [The later C# comparison](decimal/)
measures the guarded implementation merged in `0429345`, including
selected fields and controlled endpoint calls. The Blood measurements
also describe the first version. [The later Blood comparison](bounded/)
measures the reader merged in `64cd7ae`, which validates before optional
capture and retains the separate list scan only at the field ceiling.

* C# used to decode the length even when no handler selected it. Parse the
  bytes before the next read. When the application needs text, parse that
  owned text instead. Both use the same decimal grammar.
* Blood used to walk the length as a list, check the digits and call a
  separate numeric parser. Accumulate the count while validating digits.
  The outer repeat and list gates still run before the field count gate.
* Rattle normalizes the digits into a vector and parses them again.
  The experimental reader keeps a bounded integer. For responses, one value above the cap represents
  valid oversized metadata, including on HEAD and 304. Capture the original
  spelling independently when required.

In these versions the readers stop updating the accumulator above the
16 MiB body cap. They continue checking syntax. A later non-digit still
means 400. Well-formed oversized request lengths still mean 413. These
changes do not fuse line framing with numeric parsing. No receive-buffer reference survives the read.

## Results

Six alternating pairs on a shared Linux x86-64 host. CPU is server process
time per exchange. The percentage is the median within-pair change. The
remaining figures are separate medians before and after. The longer pass
used 16,384 measured requests per process after 1,024 warmups.

| Fixed echo | CPU µs | Paired CPU | RSS KiB | p99 µs | Allocated B/exchange |
|---|---:|---:|---:|---:|---:|
| .NET 11.0.1 | 110.07 → 103.75 | −7.0% | 54,344 → 53,988 | 576 → 602 | 504 → 479 |
| Blood 0.0.19 | 13.50 → 12.49 | −2.7% | 2,348 → 2,354 | 237 → 230 | see probe |
| rustc 1.101 compatibility | 14.48 → 14.65 | −0.8% | 1,600 → 1,584 | 243 → 254 | 414.91 → 413.91 |

The shorter pass used 4,096 requests. Paired CPU changed by −0.2%, +4.0%
and +11.4% respectively. The small GET and chunked controls also moved.
The host was building the native compiler. The CPU affinity changed between
passes. Even the private dirty page difference on both native executables
largely disappeared after flushing the builds. No general speedup follows
from these timings. RSS and private dirty pages include executable pages,
runtime and buffers. Neither is a live object count.

Changing only the spelling to 1,023 zeros followed by 3 isolated the cost of
materializing text. C# allocated 2,550 → 479 B/exchange and RSS fell from
59,298 to 48,274 KiB in the padded run. Rustc saved one byte again because
the input line still needs a buffer. Blood's padded CPU improved in all
six pairs (median −5.3%). This deliberately amplifies a cost and does not
estimate its frequency in production.

The Blood component probe excludes the socket, outer gates and line assembly.
On 64 digits it measured 271 → 198 ns, on one digit 122 → 118 ns.
Unselected lengths allocated zero bytes in both builds. A selected three-digit
value still allocated 296 B in two allocations. These are sequential component
runs on a busy machine. The .NET and rustc allocation passes count two
4,096-exchange intervals in separately instrumented builds. The rustc results
carry no native Rattle verdict. See the [native comparison](native/) for
the pinned compiler, listener revisions, controls and decision.

## Reproduce

Use disposable siblings of a full checkout with the
[repository tools](../../../scripts/setup-toolchains.sh). Apply the patches
only to the second tree. Both start from the same public source so these
historical runs use the allocation hooks that match that version. Choose available CPUs
and keep loopback ports exclusive. The consumer checks compare response bytes,
framing, Date, ordered values, trailers, admission and connection reuse.
The saved CSVs include signatures, warm RSS, private dirty memory and latency.

```sh
set -eu
source env.sh
export DOTNET_PROCESSOR_COUNT=2
base=$PWD/../length-original
trial=$PWD/../length-trial
out=$PWD/../scratch/length-run
study=$PWD/bench/representations/length
git worktree add --detach "$base" cdbdca5e
git worktree add --detach "$trial" cdbdca5e
git -C "$trial" apply "$study/original.patch" "$study/native/trial.patch" "$study/native/checks.patch"
mkdir "$trial/bench/representations/length"
cp "$study"/*.py "$trial/bench/representations/length/"
cd "$trial"
python -B -m bench.representations.length.build "$base" "$out"
python -B -m bench.representations.length.build "$base" "$out" --alloc
python -B -m bench.representations.length.blood "$base" "$out"
mkdir -p "$out"/{repeat,padded}
for version in before after; do
  python -B -m bench.representations.specialize.check "$out/$version" csharp blood rust
done
python -B -m bench.representations.paths.check "$out" csharp blood rust
for engine in blood rust csharp; do
  taskset -c 4 python -B -m bench.representations.specialize.run "$out/before" "$out/after" --engines "$engine" --cases fixed small echo --rounds 64 > "$out/$engine.csv"
done
python -B -m bench.representations.specialize.alloc "$out/meter" > "$out/alloc.csv"
sync "$out"/{before,after}/{blood,rust}
for engine in rust blood csharp; do
  taskset -c 3,4 python -B -m bench.representations.specialize.run "$out/before" "$out/after" --engines "$engine" --cases fixed small echo --rounds 256 > "$out/repeat/$engine.csv"
done
taskset -c 4 python -B -m bench.representations.length.padded --alloc "$out/meter" > "$out/padded/alloc.csv"
for engine in rust blood csharp; do
  taskset -c 4 python -B -m bench.representations.length.padded "$out/before" "$out/after" --engines "$engine" --cases fixed --rounds 64 > "$out/padded/$engine.csv"
done
python -B -m bench.representations.length.report "$out"
```

Return to the checkout containing this report to replay the saved samples.
The [native procedure](native/) gives separate commands for native timing
and verification.

Run the stricter replay from the checkout containing this report. It
checks the request counts, case rotation, alternating build order and
measurements. Each engine must return the same reply signature for a
case across all passes, including the zero-padded spelling. The separate
workload check matters because the two spellings have the same reply.

```sh
python -B -m unittest bench.representations.length.test_report
python -B -m bench.representations.length.report
# For a separate native run with native.csv, repeat/native.csv and padded/native.csv
python -B -m bench.representations.length.report --native-only "$out"
```
