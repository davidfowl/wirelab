# What does the first read of a task cost?

[Issue #435](https://github.com/davidfowl/wirelab/issues/435) separates two
changes in [#399](../). That experiment both indexed request headers and
prepared both replies eagerly. Here the indexed control lets us measure the
extra cost of a cache separately, including a revision that nobody reads.

## Design

All six executables start from the [same board](https://github.com/davidfowl/wirelab/blob/4884ec8d/examples/apps/csharp/TaskBoard.cs).
Their HTTP library input assemblies match byte for byte.

* **Stock** enumerates the request's [read-only list](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/csharp/Messages.cs#L10-L15).
  [Dispatch](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/csharp/Application.cs#L65-L85)
  passes an array through this interface. Each successful read constructs
  a reply including its headers.
* **[Indexed](build/indexed.patch)** uses Count and the indexer to walk
  those same fields in order. It still checks for duplicate conditions
  and validates the tag. It can avoid creating an interface enumerator.
* **[Lazy](build/lazy.patch)** also adds two nullable response references
  to each revision. Under the existing board lock the first matching
  conditional read fills `entry.Unchanged` and the first normal GET or HEAD
  fills `entry.Found`. A miss constructs the same response as indexed.
  Repeated reads of that status use the same response. Cached lists and
  backing bytes must stay immutable after publication, as required by
  [HttpResponse](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/csharp/Messages.cs#L50-L61).
  Replacing or deleting an entry drops both slots together. The server
  can finish sending the previous revision. No cache spans revisions.

The public API, body limit, upload and trailer completion, drains, ETag
ordering, request admission, framing and write path are unchanged.
These are experimental patches applied only in temporary exports.

## Scope by language

[Blood](https://github.com/davidfowl/wirelab/blob/4884ec8d/examples/apps/blood/tasks.blood#L23-L43)
already indexes its fields. [Task routes](https://github.com/davidfowl/wirelab/blob/4884ec8d/examples/apps/blood/main.blood#L28-L39)
use streaming input. [Dispatch](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/blood/application.blood#L899-L929)
uses the shared response hook on a different path. Changing that choice
would change admission and body handling.

[Rattle](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/rattle/examples/apps_board.rs#L32-L53)
borrows its header vector and returns an [owned response](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/rattle/src/lib.rs#L596-L605).
[Sharing content](https://github.com/davidfowl/wirelab/blob/4884ec8d/src/rattle/src/lib.rs#L799-L810)
still leaves the response fields to construct. Stock already skips body
copies on 304. Neither language has this pair of changes. The comparison
here is by source only. See [the native body sharing experiment](../rattle/)
for the earlier Rattle result. No compatibility builds were used.

## Reproduce

Replay all [samples](trials.jsonl) from the checkout root with Python 3.11
or later. The tests also check that a different executable for an indexed
repeat, missing collections, wrong response mixes or incomplete orders fail.

```bash
b=bench/representations/board/first
m=bench.representations.board.first
python -B -m "$m.report" "$b/trials.jsonl"
python -B -m unittest "$m.test_report"
```

The run used Linux x64, Xeon Platinum 8573C, five logical CPUs, a four-CPU
quota, .NET SDK 11.0.101, .NET 11.0.1 Native AOT with server GC and invariant
globalization, and Go 1.27.5. Start in a quiet checkout with the repository
toolchains installed. Build before entering the private network namespace.

```bash
set -eu
source env.sh
umask 077
ulimit -c 0
b=bench/representations/board/first
m=bench.representations.board.first
mkdir -p ../scratch/wire
out=$(mktemp -d "$PWD/../scratch/wire/first.XXXXXXXX")
for mode in ordinary probe; do
    for arm in stock indexed lazy; do
        DOTNET_PROCESSOR_COUNT=2 bash "$b/build/build.sh" "$out" "$arm" "$mode"
    done
done
export DOTNET_PROCESSOR_COUNT=4 GOMAXPROCS=1
bash "$b/client.sh" "$out"
lock=../scratch/wire/timing.lock
flock -n "$lock" python -B tools/netns.py taskset -c 0-3 python -B -m "$m.run" "$out" --check > "$out/check.jsonl"
flock -n "$lock" python -B tools/netns.py taskset -c 0-3 python -B -m "$m.run" "$out" > "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl"
```

## Measurement boundaries

[Preflight](run.py) checks the six builds with the public application
suite and same-length replacement test, then [reads a 304 first](check.py)
before HEAD and GET across replacement, deletion and recreation. The
short run checks the new revalidation mix on each executable.

The [Go driver](../main.go) cycles nine tasks. Warmup creates all nine.
Each measured edit replaces a task with a new value of the same length
using the last strong ETag. Each 1,024-byte PUT is followed by zero, one,
two or eight GETs. Tiny uses three bytes and eight GETs. Mixed sends two
512-byte chunks, five GETs, two HEADs and one conditional GET. The
[added case](client.sh) uses eight matching conditional GETs per PUT.
All runs check the response status, ETag, body, 200 length, connection
reuse and final nine values. The field lists are short. Results cover
whole mixes including the edits. No latency measurement isolates the
first GET within a mix.

Each trial gets a fresh server on CPUs 0–3 with 16 slots. One client
on CPU 4 issues sequential requests. Warm 900 requests then measure
four new connections of 900 requests each. CPU includes all server
threads. Throughput includes dialing and client work. Latency covers
write through checked response, excluding dialing. The percentiles
are nearest ranks within each trial. Read RSS and PSS from smaps_rollup
with the last connection still open. These are snapshots with one
active client. The run cannot establish peak memory, saturated throughput
or the 1,000-peer goal.

Four timing batches put each executable label in each position once
and each ordered pair of labels side by side once. Run that sequence
backwards for four more. Pool both indexed labels for absolute medians.
For each batch let I be the average of the two indexed results.
Indexing changes stock by (I − stock) / stock. Lazy changes indexed by
(lazy − I) / I. The control gap is the absolute difference between
indexed runs divided by I. Report the median percentages across batches
and in each half. The gap estimates variability without establishing
statistical significance.

Separate probes rotate all six orders of the three implementations.
Sample process-wide allocated bytes before and after the measured
requests, including diagnostic overhead. Then run two compacting full
collections and a finalizer wait. Read the managed heap estimate while
the last socket is still open **before** checking all nine values.
Otherwise the final GETs would populate unused 200 slots. Retained
memory covers the whole managed process and the observer. No probe
contributes to time or RSS. For each probe order the report subtracts
stock from indexed and indexed from lazy. It gives the median and
range of the six paired differences for each metric.

## Timing decision on 29 December 2026

Keep both changes experimental. No mix showed a median CPU reduction
larger than its control gap for either step. At eight GETs, indexing
increased paired median CPU by 15.6% against an 11.0% gap, with throughput
down 10.8% and p99 up 22.6%. The size and direction varied by run order.
For the same mix, adding the cache raised CPU 23.5% in the first half
and lowered it 5.9% in the reverse half. Timing cannot justify adopting
the cache on this evidence.

| Reads | Indexed CPU change | Lazy CPU change | CPU control gap | Lazy throughput change | Lazy p99 change |
|---|---:|---:|---:|---:|---:|
| None | −1.6% | −2.7% | 39.2% | +7.6% | −14.2% |
| One | −2.0% | +1.3% | 8.5% | +1.3% | −2.6% |
| Two | −5.1% | −4.6% | 8.1% | +4.9% | −9.4% |
| Eight | +15.6% | +2.4% | 11.0% | −0.3% | +6.2% |
| Tiny | −3.9% | +0.5% | 9.7% | +0.1% | −1.9% |
| Mixed | +0.5% | −3.5% | 9.0% | −0.7% | −4.9% |
| Revalidate | +5.9% | +2.6% | 18.6% | −9.4% | −9.3% |

Absolute medians pool the indexed controls. Paired changes above use
each batch separately so their signs can differ from the table below.

| Reads | Arm | CPU µs/req | Requests/s | p50 µs | p99 µs | RSS KiB | PSS KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| Eight | Stock | 33.79 | 12,984 | 40 | 636 | 7,260 | 6,418 |
| Eight | Indexed | 34.09 | 13,125 | 40 | 484 | 7,248 | 6,405 |
| Eight | Lazy | 34.17 | 13,885 | 39 | 505 | 7,268 | 6,431 |
| Revalidate | Stock | 29.02 | 15,159 | 37 | 458 | 7,264 | 6,430 |
| Revalidate | Indexed | 31.64 | 14,201 | 38 | 460 | 7,250 | 6,416 |
| Revalidate | Lazy | 35.60 | 12,543 | 38 | 514 | 7,212 | 6,373 |

## Allocation decision

Indexing alone saved a median of 30–36 allocated bytes per request in
each mix with reads. The second step saved bytes in every probe order
from two reads onward. At zero or one read the cache still pays for
two reference slots and gets no second use. In those two mixes the
observed differences crossed zero. No mix showed a consistent reduction
in retained managed memory across all orders.

| Reads | Allocated B/req, stock → indexed → lazy | Paired change from indexing | Paired change from caching | Post-GC KiB, stock → indexed → lazy |
|---|---:|---:|---:|---:|
| None | 1,923 → 1,901 → 1,905 | −26 | +4 | 177 → 186 → 177 |
| One | 1,297 → 1,264 → 1,269 | −33 | +10 | 177 → 177 → 188 |
| Two | 1,085 → 1,055 → 996 | −33 | −55 | 181 → 186 → 188 |
| Eight | 811 → 774 → 631 | −36 | −138 | 181 → 177 → 184 |
| Tiny | 692 → 659 → 516 | −30 | −146 | 177 → 172 → 179 |
| Mixed | 822 → 786 → 659 | −35 | −126 | 182 → 186 → 180 |
| Revalidate | 888 → 859 → 718 | −30 | −141 | 178 → 187 → 189 |

The cache saved 131–155 B/request across the six eight-GET pairs and
119–167 B/request across the six revalidation pairs. This measures
allocation traffic over the whole process. A reduction need not shrink
the set of live objects or the pages that contain them. To isolate the
remaining cost of indexed interface calls, compare them to a concrete
array traversal in a component benchmark before considering an API change.
