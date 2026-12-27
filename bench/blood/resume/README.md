# Can a Blood worker resume without repeating either job?

[#291](https://github.com/davidfowl/wirelab/issues/291) · [Connection policy](../../../spec/CONNECTIONS.md)

At exact capacity compare the [one-byte probe](full/) with a
[reusable worker buffer](window/). Both are disposable experiments.

A request line can arrive a letter at a time. Each time a worker
runs out of input it saves the prefix. On its next visit it searches
that prefix for the last line feed. Try doing both jobs once.

## Expected behavior

RFC 9112 [§2.1](https://www.rfc-editor.org/rfc/rfc9112#section-2.1)
defines the head and [§9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2)
requires replies in order. The work and timing bounds are local.
Each suspension must preserve the exact bytes and the line offset.
A pipelined head starts at offset zero. Keep one head deadline with
the existing credit for time queued for a worker.

The [build](build.py) applies the historical [64-bit cursor](../../../tests/server/partial_heads/cursor/)
and [rounded buffer](../../../tests/server/partial_heads/size/) together to
the public example at 7780e93a, in temporary directories only. Read
the earlier comparisons for the pinned nginx buffer and parser
precedents. The cursor belongs to the connection. A worker moves a
power-of-two allocation up to the larger of 64 bytes and twice the
prefix length. Otherwise it copies into the smallest such block.
Count explicit copies at suspension separately from allocation,
growth and the parser's own work. Count backward LF comparisons
separately from forward byte checks. The larger slot also costs
ordinary clients that never suspend with a partial head.

Before considering adoption, require no second handoff copy within
a head, no backward search in an earlier read, correct replies over
all existing splits, and prompt service alongside 160 incomplete heads.
Keep the one-second probe limit. Look for lower fragmented CPU without
a loss in ordinary GET throughput or p99 on shared or separate CPUs.

## Which costs changed?

[Four diagnostics](events.jsonl.gz) each suspended 1,094 times with
new input. The driver waited for each exact saved prefix before
sending more. It checked every reply including a following GET.
For the 8,192-byte field the driver placed the cuts at buffer
boundaries so a cut can fit in one receive. Replay rejects a split
across multiple positive reads. The original six-cut schedule still
exists in the [cursor experiment](../../../tests/server/partial_heads/cursor/).

| Input | Suspensions | Backward comparisons, stock → combined | Bytes copied at handoff, stock → combined | Peak saved capacity, bytes |
|---|---:|---:|---:|---:|
| 38 bytes then 1,024 letters | 1,025 | 527,872 → 4 | 563,750 → 38 | 1,062 → 2,048 |
| Several lines by byte | 50 | 374 → 3 | 1,275 → 1 | 64 → 64 |
| Maximum field | 13 | 32,440 → 6 | 49,275 → 35 | 8,233 → 16,384 |
| Two heads sharing a write | 6 | 25 → 20 | 217 → 41 | 64 → 64 |

The slot grew from 376 to 384 bytes, or 4 KiB across 512 slots.
A full block grows **before** the final receive reports no bytes.
At 8,192 bytes the worker had already reserved 16,384. All other
costs being equal, retaining that capacity for 512 such partial
heads would cost another 4 MiB over 8,192 each. The visible capacity
is neither total allocation nor resident memory.

Both altered builds returned all the expected replies. Forgetting the
offset on entry increased the maximum-field comparisons from 6 to 42.
Replacing transfer with copy brought back all 614,517 handoff bytes.
[Tests](test_resume.py) substitute the actual altered traces into the
candidate and require rejection for the right reason.

The [plain examples](guards.log) served another client with 160 heads
unfinished, preserved 130 pipeline splits, kept the worst probe with
32 trickling clients under one second, and passed the existing deadline
check on 16 connections. The 160-head guard uses a two-second socket
timeout and reports elapsed time from the first slow connection.
Its two samples do not establish a speedup.

## Limits and independent checks

The [handoff proof](../../../tests/server/partial_heads/Handoff.lean)
covers exact saved bytes and a conditional no-second-copy result after
compaction. This assumes successful storage, exact backing for powers
of two, modeled growth and arithmetic in range. The
[cursor proof](../../../tests/server/partial_heads/cursor/Cursor.lean)
covers valid cuts assuming an extension skips no LF. The diagnostic
checks saved bytes against the actual writes and saved offsets against
a full independent prefix search. It ignores wakes with no new bytes.
Neither proof verifies the compiler or allocator. Whole-head detection,
forward checks, parser visits and internal copies during growth still
cost work. These results cannot establish single-pass parsing.

Reviewer `handoff_model` reran both Lean files and the four diagnostic
executables from a separate checkout of e5c9cbef. The uncompressed
events matched byte for byte. Their substitutions exposed gaps in
first-copy, capacity and layout checks. Replay now checks those values
for this toolchain and schedule, and checks the bundled capture against
the independent digest. A fresh capture with consistently replaced
binary identifiers can still pass. The reviewer reused the binaries
and did not repeat the build, socket guards or timing.

The unchanged [watch model](../../../tla/Watch.tla) passed TLC in
58,704 states with one potentially stuck worker and 60,036 with
both potentially stuck. It rejected all six altered versions. The
model has two connections, two workers and two sends per connection.
It assumes weak fairness for guarding and offering, strong fairness
for notice, seeing or joining, working and taking up the watch.
The second configuration checks stop notification without requiring
service by blocked workers. This checks scheduling assumptions only.
It has no clock, byte buffers or saved offsets.

## Is the server faster?

**Keep the shipping listener.** The clearest win was lower sampled
process memory after the fragmented requests. Both combined launches
finished below both stock launches in every round on both CPU placements.
Even though a single saved buffer can hold nearly twice as much, the
worker now avoids repeated allocation of large receive buffers. This
comparison cannot separate the causes of the lower PSS.

The [shared](shared.jsonl.gz) and [separate](apart.jsonl.gz) CPU runs
each used eight balanced rounds with two launches per build per
workload. The first two data columns below pool the 16 launches per
build and take medians. The last column pairs **within each round**,
comparing the mean of its two combined launches with the mean of its
two stock launches, then takes the median of those eight changes.

| Measurement | Shared, stock → combined | Separate, stock → combined | Paired change, shared / separate |
|---|---:|---:|---:|
| Fragmented server µs/reply | 616 → 731 | 482 → 404 | −24.7% / −13.6% |
| Final fragmented PSS, KiB | 4,272 → 2,695 | 4,048 → 2,768 | −35.8% / −32.3% |
| Worst probe per launch, ms | 14.05 → 15.12 | 11.33 → 10.45 | −15.9% / +32.1% |
| Ordinary GET server µs/reply | 17.92 → 15.87 | 20.13 → 15.91 | −18.5% / −6.5% |
| Ordinary GET/s | 32,465 → 39,650 | 29,532 → 38,192 | +26.1% / +3.2% |
| Ordinary GET p99, µs | 1,139 → 875 | 1,060 → 925 | −31.9% / −7.9% |

On shared CPUs the two ways of summarizing fragmented CPU disagree
even on direction. On each placement both combined copies beat both
stock copies for ordinary GET/s in just three rounds. A complete
head normally skips the changed work. Concurrent compiler and model
jobs shared the host. Repeat on an isolated host before attributing
any of these timing differences to the code.

All 4,224 probes met the one-second limit. With separate CPUs the
single worst probe rose from 99 to 167 ms. Time sending each piece
to 160 clients peaked at 37 and 52 ms respectively. Client wake
overrun beyond the intended 5 ms pause peaked at 8 and 44 ms. These
are separate maxima, not components to add or subtract. The probe
includes both client and server scheduling. Server CPU comes from
the server process clock. The [driver](../../../tests/server/partial_heads/run.py)
also verifies each distinct echo and pipelined GET. Timing builds
carry no trace counters.

## Reproduce

Linux x64, Blood 0.0.19 (5e13f0cd), Go 1.27.5, Lean 4.19.0,
Python 3.12.14. Use a full Git history. The build reads the earlier
cursor commit and 7780e93a. The initial counter matched a second copy
in the body path. Restricting the match to the head fixed the build.
The three-argument helper initially failed two existing tests at
compile time. An adapter supplies the third argument from a reference
prefix scan. Four stock tests and six candidate tests passed, including
two cached results on the candidate. Lint produced advice. A first
version of the default report selected the old cursor archive and
failed the schedule check. A regression now covers the default path.

```sh
m=bench.blood.resume
h=tests/server/partial_heads
lean -DwarningAsError=true "$h/Handoff.lean"
lean -DwarningAsError=true "$h/cursor/Cursor.lean"
python -B tla/check-watch.py
python -B -m unittest "$m.test_resume" tests.server.partial_heads.test_handoff tests.server.partial_heads.cursor.test_cursor
python -B -m "$m.run" report
python -B -m "$m.run" timing
```

For a fresh capture use an isolated host or network namespace. Here
namespaces were unavailable and the native runs used loopback under
an exclusive timing lock. Keep other listeners off port 18097.

```sh
out=$(mktemp -d)
python -B -m "$m.build" "$out" --trace
python -B -m "$m.build" "$out"
python -B -m tests.server.partial_heads.client "$out/load"
taskset -c 0,1 python -B -m "$m.run" observe "$out" >"$out/events.jsonl"
python -B -m "$m.run" report "$out"
taskset -c 0,1 python -B -m "$m.run" guards "$out" >"$out/guards.log"
for placement in shared apart; do
    python -B -m "$m.run" "$placement" "$out" >"$out/$placement.jsonl"
done
python -B -m "$m.run" timing "$out"
```
