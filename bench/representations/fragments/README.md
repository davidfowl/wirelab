# Should fixed text also prepare a header line?

[Issue #285](https://github.com/davidfowl/wirelab/issues/285) ·
[Endpoint API](../specialize/) · [Lifetimes](../../../docs/ARCHITECTURE.md#what-a-synchronous-endpoint-can-avoid)

**Keep the current writers.** The endpoint already prepares the body. Saving
one more conversion did not reliably reduce CPU or allocations per exchange.
The three patches here apply only to disposable copies of public main
`9e15a00`. No consumer can supply raw header bytes. The regular writer still
decides framing, Date, HEAD suppression, close, deadlines and output limits.

* [C#](csharp/trial.patch) shares one UTF-8 Content-Type line across routes.
  It checks literal identity after field validation and the section limit.
  Other strings still take the usual path. No additional endpoint storage.
  [Release metadata](csharp/size.csv) shows 42 bytes of static data including
  the terminator, 35 extra bytes of Field IL and 224 more bytes in the virtual
  text section. The DLL still occupies 212,992 bytes. These are overlapping
  measures of the binary. There is no proof of the new copy branch.
* [Blood](blood/trial.patch) stores the Content-Length line alongside the body
  in a private PreparedReply at registration. [Before](blood/before.json)
  and [after](blood/after.json), six warmed writer cases each allocated zero
  bytes. Registration allocated 2,168 → 2,232 bytes for one fixed route and
  2,264 → 2,520 for four. That adds one allocation and 64 bytes per fixed
  route. This measures allocation volume. The probe checks encoded buffers
  under a fixed clock. Even ordinary writer timings varied considerably.
* [Rattle](rattle/trial.patch) boxes a static string and a 38-byte buffer
  with a used length. It reuses the line only for static text when the
  writer's planned byte count matches. [Retained capacity](rattle/capacity.csv)
  grew 517 → 573 bytes for one fixed route and 137,962 → 193,962 for
  1,000. The table, entry and Response sizes stayed constant. Counts exclude
  allocator metadata. These are **rustc compatibility** results on x86-64.
  No native compiler or proof verdict is claimed for this experiment.

## Checked loopback measurements

Each cell shows the median of six paired percentage changes in server CPU
per exchange, except the final column which compares client p99. Negative
means lower. The two pipeline runs send 16 requests per batch and measure
each reply from submission of the batch, including queue time.

| Build | Serial GET / HEAD | Pipeline GET / HEAD | Longer pipeline GET / HEAD | Mixed CPU | Mixed p99 |
|---|---:|---:|---:|---:|---:|
| C# | +6.3 / +68.4 | −7.2 / +10.9 | +22.9 / +1.1 | +1.5 | +18.3 |
| Blood | −4.1 / +1.7 | +0.4 / −1.2 | +3.2 / −4.6 | +1.7 | +2.6 |
| rustc | +6.7 / −3.7 | −0.9 / +3.0 | −1.8 / −0.6 | +6.5 | +3.5 |

The small Blood HEAD pipeline result is worth checking again only if profiles
put length formatting among the expensive operations. Mixed median CPU
went from 23.31 to 23.82 µs and RSS from 2,528 to 2,550 KiB. For C# the same
numbers were 96.60 → 102.10 µs and 61,838 → 62,106 KiB. For rustc they were
24.83 → 25.95 µs and 1,666 → 1,704 KiB. Ratios of these separate medians
can differ from the median within pairs. A compiler build shared the
four-CPU quota, and the C# serial timings were particularly noisy. Treat
the reversals as inconclusive. The [separate counters](alloc.csv) put small
GET at 197.72 → 197.94 allocated bytes per exchange for C# and exactly
496.45 on both rustc builds. Blood's counters cover the component only.

The wire checks pair GET and HEAD in both orders on empty, UTF-8, 12-byte
and 8,193-byte replies, ending each pair with close. They validate Date
against wall time and normalize its line, compare the remaining head bytes
and check body length, content, suppression and EOF. Serial timing adds
ordinary fixed and chunked echo controls. The [mixed driver](../storage/mixed.py)
uses two clients and eight request workloads including unused and repeated
fields. Each process warms for 1,024 requests. Six pairs alternate order.
Serial, pipeline, repeat and mixed samples contain 4,096, 8,192, 16,384
and 8,192 exchanges respectively. The raw CSVs include process CPU, RSS,
private dirty memory, p99 and response signatures.

## Reproduce

Run from the study checkout with the pinned Linux tools, .NET 11, Blood
and rustc. Adjust CPU numbers to available logical processors. The replay
alone needs only Python and the checked-in samples.

```bash
set -e
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python -B -m bench.representations.fragments.report
files=$PWD/bench/representations/fragments
out=$(mktemp -d)
base=$out/base
trial=$out/trial
git worktree add --detach "$base" 9e15a00
git worktree add --detach "$trial" 9e15a00
git -C "$trial" apply "$files"/*/trial.patch
python -B -m bench.representations.fragments.build "$base" "$out"
mkdir -p "$out"/{pipeline,repeat,csharp,rattle}
dotnet run -c Release --file "$files/csharp/Size.cs" -- "$out" > "$out/csharp/size.csv"
bash "$files/rattle/capacity.sh" > "$out/rattle/capacity.csv"
python -B "$files/blood/probe.py" "$base" "$trial" "$out/blood"
for engine in blood rust csharp; do
    python -B -m bench.representations.fragments.run "$out" check --engine "$engine"
done
for version in before after; do
    python -B -m bench.representations.specialize.check "$out/$version" csharp blood rust
done
python -B -m bench.representations.paths.check "$out" csharp blood rust
measure() {
    taskset -c 3 python -B -m bench.representations.fragments.run "$out" "$@" --server-cpu 4
}
for mode in serial pipeline; do
    folder=$out
    rounds=64
    if [[ $mode == pipeline ]]; then folder=$out/pipeline; rounds=128; fi
    for engine in blood rust csharp; do
        measure "$mode" --rounds "$rounds" --engine "$engine" > "$folder/$engine.csv"
    done
done
taskset -c 3,4 python -B -m bench.representations.storage.mixed "$out/before" "$out/after" \
    --engines csharp rust blood --cases mixed --rounds 128 > "$out/mixed.csv"
measure alloc > "$out/alloc.csv"
for engine in csharp rust blood; do
    measure pipeline --rounds 256 --engine "$engine" > "$out/repeat/$engine.csv"
done
python -B -m bench.representations.fragments.report "$out"
```

The separate trial checkout is for the probe and server checks. The build
script applies the patches to temporary copies of the **baseline**. Running
the server CI suites on the trial also checks the ordinary examples. The
extra routes and allocation counters are local to the benchmark.
