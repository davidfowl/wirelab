# When does the concrete type of a header list matter?

[Issue #490](https://github.com/davidfowl/wirelab/issues/490) follows
[the indexing and caching comparison](../first/). This time there is no
reply cache. Isolating the condition scan lets us distinguish its cost
from parsing, response construction, connection handling and transport.

## Why the array is available

At [e204023f](https://github.com/davidfowl/wirelab/commit/e204023f0d454caf4c837131e8221ba40da8bed7)
the C# [request](https://github.com/davidfowl/wirelab/blob/e204023f/src/csharp/Messages.cs#L10-L15)
exposes an `IReadOnlyList<HttpField>`.
[HeaderScratch.Finish](https://github.com/davidfowl/wirelab/blob/e204023f/src/csharp/Server.cs#L875-L915)
copies out the exact owned array before returning pooled storage.
[Dispatch](https://github.com/davidfowl/wirelab/blob/e204023f/src/csharp/Application.cs#L78-L129)
passes that array to the streaming handler.

* Stock uses [foreach through the interface](https://github.com/davidfowl/wirelab/blob/e204023f/examples/apps/csharp/TaskBoard.cs#L19-L27).
* [Indexed](../first/build/indexed.patch) uses Count and the interface indexer.
* [Array](build/array.patch) checks the runtime type once, then iterates the
  concrete array when available. Other lists still use interface foreach.
  Both paths use one accumulator and the original tag validator.

The scan stays synchronous, before the first await. It still checks for a
second condition after a match. It never mutates the array or borrows
pooled scratch. The patches change no parser, body completion, admission,
ownership, resource or response rules. Only the private exports change.

[Blood](https://github.com/davidfowl/wirelab/blob/e204023f/examples/apps/blood/tasks.blood#L23-L42)
already indexes a [concrete vector](https://github.com/davidfowl/wirelab/blob/e204023f/src/blood/application.blood#L8-L15).
[Rattle](https://github.com/davidfowl/wirelab/blob/e204023f/src/rattle/examples/apps_board.rs#L24-L47)
borrows its [concrete vector](https://github.com/davidfowl/wirelab/blob/e204023f/src/rattle/src/lib.rs#L180-L191)
and tag slices. Neither crosses this C# interface. This is a source
comparison for both. No compatibility builds or timings in those languages.

## Replay

See the [component notes](component/) for the isolated checks and build.
Run these from the repository root with Python 3.11 or later.

```bash
b=bench/representations/board/traversal
m=bench.representations.board.traversal
python -B -m "$m.component.run" --report "$b/component/scans.csv"
python -B -m "$m.report" "$b/trials.jsonl"
python -B -m unittest "$m.component.test_run" "$m.test_report"
```

## Rebuild and run the loopback comparison

Linux x64, Xeon Platinum 8573C, five logical CPUs with a four-CPU quota.
.NET SDK 11.0.101, .NET 11.0.1 Native AOT, server GC, invariant
globalization, Go 1.27.5. Install the repository toolchains first. Use
a quiet machine and keep the [component](component/) timings separate.

```bash
set -eu
source env.sh
umask 077
ulimit -c 0
b=bench/representations/board/traversal
m=bench.representations.board.traversal
mkdir -p ../scratch/wire
out=$(mktemp -d "$PWD/../scratch/wire/traversal.XXXXXXXX")
for mode in ordinary probe; do
    for arm in stock indexed array; do
        DOTNET_PROCESSOR_COUNT=1 bash "$b/build/build.sh" "$out" "$arm" "$mode"
    done
done
export DOTNET_PROCESSOR_COUNT=4 GOMAXPROCS=1
bash "$b/client.sh" "$out"
lock=../scratch/wire/timing.lock
flock -n "$lock" python -B tools/netns.py taskset -c 0-3 python -B -m "$m.run" "$out" --check > "$out/check.jsonl"
flock -n "$lock" python -B tools/netns.py taskset -c 0-3 python -B -m "$m.run" "$out" > "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl"
```

## What the compiler emitted

With the output directory from the [component build](component/), run
`bash bench/representations/board/traversal/inspect.sh "$out"` on the
build machine. The script checks the executable and debug file have
the same build ID, looks up the symbol ranges with GNU nm and uses
objdump to print the x64 instructions. No executable or debug file is
part of the archive.

In the measured component, the indexed loop references two interface
dispatch cells, `get_Count` and `get_Item`. The guarded helper checks
the array type once. Its array path loads the length once, reads the
two references in each field, calls `Accumulate` directly and advances
by 16 bytes. The helper was not inlined into this loop. The fallback
still contains the enumerator calls. The native text sizes from nm were
358 B for Stock, 318 B for Indexed and 269 B for TryCondition plus
219 B for Accumulate. All call the same tag validator. This is the
isolated executable. The component reuses hot input arrays with the
same inert strings on every iteration. The application patch also
extracts the accumulator and scan into helpers. Inlining decisions
in the application may differ.

## What each trial counts

The [client build](client.sh) extends the pinned [checked client](../main.go).
A pipe test inspects the actual conditional request line sequence for
each layout. All requests start with Host. Additional fields are
separate lines of `X-Extra: x`. The condition follows them in the
medium and late layouts. In early it comes just after Host.
The conditional GET has 62 fields in both long layouts. PUT has 63.
Its Content-Length moves along with the condition, so the early and
late mixes differ in the position of both fields. Compare variants
within each layout.

| Mix | Extra fields | Per revision |
|---|---|---|
| Mixed, short / medium / late | 0 / 12 / 60 | Two 512-byte chunks in one PUT, five GETs, two HEADs, one matching conditional GET |
| Revalidate, early / late | 60 | One fixed-length 1 KiB PUT, eight matching conditional GETs |

Each [trial](run.py) starts a fresh server with 16 connection slots on
CPUs 0–3. A single client on CPU 4 cycles nine keys and changes the bytes
at each edit. A 900-request warmup creates all nine tasks. Then four
new connections each serve 900 sequential requests. A measured PUT
replaces a revision using its previous strong ETag. The client checks
status, tag, body, 200 length and connection reuse, then checks the
last nine values separately. The six binaries also run the application
suite and both replacement checks, including reading 304 before 200.
The short run covers both late layouts. All builds use the same library
assembly.

The [measurement code](../first/run.py) reads whole-server process CPU
and samples RSS and proportional memory (PSS) from smaps_rollup with
the final connection open. Throughput includes dialing and client work.
Latency is write through response checks, excluding dialing. p50 and
p99 are nearest ranks per trial. Absolute figures are medians over the
entire mix including PUTs. These are short, single-client measurements.
They cannot establish peak memory, saturation or performance with 1,000
open connections.

For each mix, four timing batches put every label in each position
once and each ordered pair side by side once. Repeat the sequence in
reverse. The fourth label runs the indexed binary again. The report
pools both indexed runs for absolute medians. In each batch compare the
guarded result to stock and separately to the mean of the two indexed
controls. The control gap is their absolute difference divided by
their mean. Report the median percentages overall and for each half.
The gap estimates variability, with no statistical confidence claim.

Separate probes rotate the three arms in all six orders. Measure
process-wide allocated bytes across the checked traffic including
observer costs. Estimate retained managed bytes after two compacting
full collections with a finalizer wait, with one connection held before
the nine verification GETs. The report gives medians and min–max ranges
of paired differences. No probe process contributes to ordinary timings.

## Decision on 30 December 2026

Keep the current request API and example. In [the isolated scan](component/)
the guarded loop saved 47% CPU over indexing on a 62-field array with
the condition last. The median scan took 245 ns, compared with 475–484 ns
for indexing and 542 ns for enumeration. Stock allocated 32 bytes and the
two alternatives allocated zero. But on a two-field read-only wrapper,
the guarded path took 70% more CPU than indexing and allocated 32 bytes.
Caller representation matters.

In [whole requests](trials.jsonl), no layout saved CPU relative to
both alternatives beyond the indexed control gap. At this scale a
quarter microsecond is small beside the observed variation. The columns
below give paired median changes for the guarded array path.

| Workload | CPU vs stock | CPU vs indexed | CPU control gap | Rate vs indexed | p99 vs indexed |
|---|---:|---:|---:|---:|---:|
| Mixed short | +1.36% | +1.36% | 7.39% | −0.81% | +0.10% |
| Mixed medium | −4.03% | +1.41% | 12.92% | +5.75% | −1.68% |
| Mixed late | +23.94% | −4.49% | 14.26% | +3.97% | +1.41% |
| Revalidate early | +1.46% | −4.17% | 13.73% | +0.66% | −3.92% |
| Revalidate late | −13.68% | −6.08% | 8.68% | +2.39% | −0.36% |

The mixed late CPU change against indexed went from +13.86% to −8.86%
when the sequence reversed. Against stock it went from +34.40% to
+0.15%. Revalidate late showed the most consistent decrease against
indexed, −6.08% then −4.44%, inside respective gaps of 12.32% and
5.06%. The absolute medians below pool all eight batches. Their ratios
can differ from the median of paired changes, particularly in noisy runs.

| Workload | Arm | CPU µs/req | Requests/s | p50 µs | p99 µs | RSS KiB | PSS KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| Mixed late | Stock | 70.14 | 4,665 | 84 | 2,177 | 7,560 | 6,716 |
| Mixed late | Indexed | 76.83 | 4,522 | 83 | 2,096 | 7,516 | 6,672 |
| Mixed late | Array | 80.75 | 3,792 | 96 | 2,243 | 7,554 | 6,710 |
| Revalidate late | Stock | 72.30 | 4,929 | 81 | 1,932 | 7,516 | 6,672 |
| Revalidate late | Indexed | 71.19 | 4,896 | 79 | 2,030 | 7,572 | 6,728 |
| Revalidate late | Array | 66.76 | 4,959 | 79 | 1,985 | 7,562 | 6,718 |

| Workload | Allocated B/request, stock → indexed → array | Post-GC KiB, stock → indexed → array |
|---|---:|---:|
| Mixed short | 849 → 817 → 834 | 188 → 187 → 187 |
| Mixed medium | 1,815 → 1,771 → 1,781 | 188 → 178 → 182 |
| Mixed late | 5,679 → 5,641 → 5,640 | 195 → 194 → 194 |
| Revalidate early | 5,758 → 5,733 → 5,725 | 184 → 194 → 194 |
| Revalidate late | 5,762 → 5,710 → 5,739 | 194 → 194 → 188 |

The paired array-minus-indexed allocation ranges crossed zero in every
mix. So did the retained differences against both controls. The larger
effect came from the extra fields. Adding 60 unused lines to mixed
traffic increased median process allocation by 4,830 B/request on stock
and 4,806 on the guarded path. This difference includes the entire
request. It cannot identify a specific allocator or object type.

A more promising next measurement is to select only the two condition
names through [streaming endpoint projection](https://github.com/davidfowl/wirelab/blob/e204023f/src/csharp/Endpoints.cs#L79-L88).
Use matched routing on both arms and verify path and method handling,
duplicate rejection, framing checks, admission, body limits and drain
before attributing anything to selection. This run measured no projection.
