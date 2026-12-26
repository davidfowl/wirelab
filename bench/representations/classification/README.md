# Does it pay to classify each field once?

[Experiment #284](https://github.com/davidfowl/wirelab/issues/284) ·
[Storage study](../storage/) · [Workloads](../specialize/)

A handler on `GET /` needs no application fields. An echo endpoint reads one
name with two values. The protocol still needs to recognize Host, framing,
expectations and other special fields before the handler runs. The question
is whether passing the result of one name lookup down the reader saves CPU.

The consumer, storage layout, projections and bytes are the same in both
builds. Each patch is a **disposable experiment** on public main `d89f8ed`.
The public declarations stay unchanged. In particular, the field kind is
private to the reader. A handler cannot assign a protocol meaning to bytes.

## What changed inside the reader

* [C#](csharp/trial.patch) already recognizes names by width and ASCII
  comparison. Return both the enum and the canonical literal, then switch
  on the enum. The compiled Session and DispatchAsync state machines stayed
  at 400 and 256 bytes. This trial changes the Field signature. The existing
  head_path, tag_caller and upgrade_member CIL extractors no longer match.
  No verifier was relaxed.
* [Blood](blood/trial.patch) splits the line into two borrowed slices and a
  tag, with a flag that lets the reader preserve the ordering of syntax
  errors and field count checks. The same tag drives the once-only,
  legacy, protocol and capture decisions. A [second trial](blood/compact.patch)
  passes the original line, the boundary index and the tag. It also changes
  the length dispatch and branches for unknown fields, so this comparison
  cannot isolate argument size alone.
* [Rattle](rattle/trial.patch) folds ASCII case while checking the token in
  the existing owned line. It uses a tag for protocol and storage decisions
  and converts retained names to strings with a checked UTF-8 conversion.
  All figures for this trial are **rustc compatibility only**. The separate
  [contiguous-line trial](../storage/rattle/trial.patch) changes ownership.
  The two trials were not combined.

In the Blood and Rattle trials the nine recognized names are all prohibited
in trailers. Extending that set would require reviewing the trailer rule.
The broad idea of recognizing common fields early comes from the [pinned
source comparison](../../../docs/ARCHITECTURE.md#what-a-synchronous-endpoint-can-avoid).
These measurements compare WireLab builds only.

## What the reader sees

| Case | Input |
|---|---|
| small, many, wide | Host only, 32 ignored X-Trace fields or one ignored 4 KiB value |
| near | 32 ignored names close in spelling to common fields |
| long | Four 1,024-byte unknown names |
| one | A required X-Trace value on a three-byte echo |
| fixed, echo | Two ordered values with fixed or chunked framing and a trailer on the chunked request |

Serial exchanges wait for one checked reply before sending another. The
two-send experiment splits at the first custom field's colon with TCP_NODELAY.
The OS may coalesce writes. Pipeline measurements submit 16 requests at
once and time each reply from that batch's submission. Their p99 includes
time behind earlier replies. Compare changes within a mode. The mixed run
uses [two concurrent clients](../storage/mixed.py) on the original eight
storage workloads, including selected and absent fields.

Each of six pairs alternates build order and rotates the first workload.
After 1,024 warmups the process serves 4,096 measured requests for serial
and two-send runs, 8,192 for pipelines and mixed traffic, and 16,384 for the
longer pipeline repeat. Server CPU comes from the process clock. RSS and
private dirty memory include the runtime, executable and buffers. The
allocation counters run separately, twice per workload. The host was also
building the native toolchain. CPU affinity reduces interference but every
process shares the four-CPU quota. No timing here is a production throughput
claim.

## Evidence and decision

The longer pipeline run on **32 ignored fields** measured the following.
The first two numbers in each column are separate build medians. The CPU
percentage is the median of the six paired changes relative to the baseline.
Those two summaries can point in opposite directions.

| Trial | CPU µs/exchange | Paired CPU | Pairs using less CPU | RSS KiB | p99 µs |
|---|---:|---:|---:|---:|---:|
| C# | 25.38 → 25.68 | −1.0% | 3/6 | 48,956 → 48,512 | 1,395 → 2,051 |
| Blood slices | 18.92 → 15.14 | −19.8% | 6/6 | 2,406 → 2,420 | 872 → 913 |
| Blood index | 18.66 → 17.10 | −9.1% | 4/6 | 2,404 → 2,396 | 865 → 2,352 |
| rustc | 19.88 → 18.71 | −6.5% | 6/6 | 1,624 → 1,622 | 995 → 1,121 |

**Blood is the strongest follow-up.** The slice trial used 9.9% less CPU
serially and 19.9% less in the first pipeline run, winning all six pairs
on each. The near matches also improved across the longer pipeline
(−19.3%) and two-send (−11.4%) runs. The index variant was better on
1,024-byte names (−23.4% CPU in the longer pipeline) but its small GET
cost rose in all three runs and its many-field p99 was unstable. Favor the
slice form for the common workload, subject to a separate production review
of the ordered checks and source-linked evidence. Its mixed CPU changed
only −0.8% and the 14 KiB RSS difference on the longer pipeline deserves
a repeat on a quiet host.

**Keep the C# switch.** The two pipeline results on 32 fields were +0.3%
and −1.0%. Mixed CPU improved 8.0% in four of six pairs, but the isolated
effect is too small to justify the changes to the compiler checks.

**Measure Rattle natively before adoption.** The compatibility build used
4.0% less CPU on the first pipeline and 11.1% less on the repeated near-match
pipeline. Serial near matches cost 1.3% more. Mixed CPU rose 2.6%. A future
comparison should separate the enum from the single name pass and consider
the different ownership requirements of borrowed input.

An early issue comment used the inverse ratio. These figures use the
repository report. The [direction test](test_report.py) checks the sign,
denominator and pairing when the second build runs first.

Blood's component probe preselects X-Extra and calls parse_field directly.
It excludes the outer gates, sockets and line assembly. For 32 ignored
fields its first measurement fell from 1,971 to 1,078 ns. On 32 retained
values it fell from 4,293 to 2,297 ns. Allocation stayed at 216 B for
Host alone and the ignored fields, and 5,112 B with 32 retained values.
These sequential timings and the socket measurements have different
scope and names. Allocation per exchange across the ten instrumented
workloads changed by less than 2 B in .NET and exactly zero in rustc.

Each of the four trials passed its 19 server CI groups, the public framing
edge cases, early refusal checks and published case replay. The corpus
includes 130 requests per implementation. All had zero recorded differences.
The [report](report.py) also checks response signatures across delivery modes
and the Blood component checksums. The patches do not carry production
verdicts or a full verification run.

## Reproduce

Run from a checkout containing this study with a fresh sibling baseline,
exclusive loopback ports and suitable CPU identifiers. The recorded Linux
x86-64 runs used .NET SDK 11.0.101, Blood 0.0.19 and rustc 1.101.0.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
files=$PWD/bench/representations/classification
base=../class-base
trial=../class-trial
small=../class-small-trial
out=$PWD/../scratch/class-run
git worktree add --detach "$base" d89f8ed
git worktree add --detach "$trial" d89f8ed
git worktree add --detach "$small" d89f8ed
git -C "$trial" apply "$files"/*/trial.patch
git -C "$small" apply "$files/blood/compact.patch"
mkdir -p "$out"/blood/compact/{before,after}
python -B -m bench.representations.classification.build "$base" "$out"
python -B -m bench.representations.once.blood_alloc --projected "$base" "$out/blood/before.json"
python -B -m bench.representations.once.blood_alloc --projected "$trial" "$out/blood/after.json"
python -B -m bench.representations.once.blood_alloc --projected "$small" "$out/blood/compact.json"
for lang in csharp blood rattle; do (cd "$trial" && bash scripts/ci/server.sh "$lang"); done
(cd "$small" && bash scripts/ci/server.sh blood)
cp "$out/before/blood" "$out/blood/compact/before/"
sed 's/^namespace specialize_bench$/namespace example/' bench/representations/specialize/blood/main.blood > "$small/examples/blood/main.blood"
(cd "$small/examples/blood" && blood build -o "$out/blood/compact/after/blood")
for v in before after; do
  dotnet run -c Release --file bench/representations/storage/csharp/State.cs -- "$out/$v/csharp/Http11.dll"
done
taskset -c 3 python -B -m bench.representations.classification.run "$out" alloc --server-cpu 4 > "$out/alloc.csv"
for dest in "$out" "$out/blood/compact"; do
  mkdir -p "$dest"/{pipeline,split,repeat}
  engines=(blood rust csharp)
  if [[ $dest != "$out" ]]; then engines=(blood); fi
  for v in before after; do
    python -B -m bench.representations.specialize.check "$dest/$v" "${engines[@]}"
  done
  python -B -m bench.representations.paths.check "$dest" "${engines[@]}"
  for mode in serial pipeline split repeat; do
    folder=$dest/$mode
    action=$mode
    rounds=64
    if [[ $mode == serial ]]; then folder=$dest; fi
    if [[ $mode == pipeline ]]; then rounds=128; fi
    if [[ $mode == repeat ]]; then rounds=256; action=pipeline; fi
    for lang in "${engines[@]}"; do
      taskset -c 3 python -B -m bench.representations.classification.run "$dest" "$action" --server-cpu 4 --rounds "$rounds" --engine "$lang" > "$folder/$lang.csv"
    done
  done
  taskset -c 3,4 python -B -m bench.representations.storage.mixed "$dest/before" "$dest/after" --engines "${engines[@]}" --cases mixed --rounds 128 > "$dest/mixed.csv"
done
python -B -m unittest bench.representations.classification.test_report
python -B -m bench.representations.classification.report "$out"
```

The original longer run reversed the engine order. Engines run separately.
Omit the path on the last command to replay the published samples.
