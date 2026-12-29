# Does a task live long enough to reuse a reply?

[Issue #399](https://github.com/davidfowl/wirelab/issues/399) follows the
[earlier read-only study](../../deployment/footprint/board/). Count the
edit as part of the workload. Every PUT can replace a revision that
nobody ever read.

## What changes

* [C#](csharp/) prepares a 200 and 304 with their headers at publication
  and indexes the request fields. Both implementations already retain
  the body. This measures the combined change.
* [Rattle](rattle/) shares the completed upload via an Arc instead of
  cloning its bytes per 200. A separate native probe measures capacities.
* [Blood](blood/) has a streaming request handler with an owned reply.
  Switching to buffered input would change the experiment. Its unchanged
  reference runs and source-derived copy counts stand alone.

All exports start at [c4cd58e9](https://github.com/davidfowl/wirelab/commit/c4cd58e95999fa740bac07f7a85496121369bca1).
No library or application defaults change. The native builds have
different runtimes and worker limits. Compare within one language.

## Replay or rerun

From the repository root, replay the [samples](trials.jsonl) with Python
3.11 or later. Each line contains executable digests and aggregate numbers
for one fresh server. The replay checks the full order, client and server
identities across runs, request mix, timing, memory and GC counters.

```bash
python -B -m bench.representations.board.report bench/representations/board/{trials,repeat}.jsonl
python -B -m unittest bench.representations.board.test_report
```

To regenerate, install the repository toolchains first. This run used a
Linux x64 VM with five logical CPUs on Xeon Platinum 8573C and a four-CPU
quota. The server inherits CPUs 0–3. The Go 1.27.5 client runs on CPU 4.
The [language notes](csharp/) describe .NET 11.0.1 Native AOT with
server GC and 16 connection slots. See also the [Blood](blood/) and
[Rattle](rattle/) compiler checks. No compatibility builds were timed.
Use a quiet workspace with the same affinity and a private output tree.

```bash
set -eu
source env.sh
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
b=bench/representations/board
m=bench.representations.board
mkdir -p ../scratch/wire
out=$(mktemp -d "$PWD/../scratch/wire/board.XXXXXXXX")
mkdir "$out/csharp" "$out/blood"
for kind in ordinary probe; do
    for arm in stock cached; do
        bash "$b/csharp/build.sh" "$out/csharp" "$arm" "$kind"
        cmp "$out/csharp/stock-ordinary/Http11.dll" "$out/csharp/$arm-$kind/Http11.dll"
    done
done
bash "$b/blood/build.sh" "$out/blood/full"
python -B "$b/rattle/build.py" "$out/rattle"
python -B "$b/rattle/probe.py" "$out/rattle"
go build -trimpath -o "$out/client" "$b/main.go"
export GOMAXPROCS=1
lock=../scratch/wire/timing.lock
flock "$lock" python -B -m "$m.rattle.sample" "$out/rattle"
flock "$lock" taskset -c 0-3 python -B -m "$m.run" "$out" --check > "$out/check.jsonl"
flock "$lock" taskset -c 0-3 python -B -m "$m.run" "$out" > "$out/trials.jsonl"
flock "$lock" taskset -c 0-3 python -B -m "$m.run" "$out" --repeat-eight > "$out/repeat.jsonl"
python -B -m "$m.report" "$out/trials.jsonl" "$out/repeat.jsonl"
```

## What counts

[Preflight](run.py) runs the public application suite, including racing
editors, the body limit and same-length replacement checks on seven
executables. The short run adds the mixed workload on each executable.
All timed processes start fresh under the port lock.

One [client](main.go) cycles nine keys, always changing the bytes.
It creates all nine tasks with If-None-Match during warmup. Every
measured PUT replaces a task with If-Match. Each PUT of
1,024 bytes gets zero, one, two or eight GETs. Tiny uses three bytes
and eight GETs. Mixed sends two 512-byte chunks, then five GETs, two
HEADs and a conditional GET returning 304. Check status, a single tag,
length on 200 and exact returned bytes. A write must change the tag
and a read must preserve it. Check the nine final values after timing.

This closed-loop load measures one client, with no concurrency or
saturation claim. Each connection serves 900 requests in sequence. Warm one connection,
then time four new connections. Wall time includes dialing and client
work. Per-request latency runs from write through response checks,
excluding dialing. Report nearest-rank p50 and p99. The process clock
sums server CPU across threads. Hold the last connection open to read
RSS and PSS from smaps_rollup. Verify a single established socket, then
check final contents and sample again 50 ms after close with none open.
These are snapshots. They cannot establish peak or steady-state memory.

Six batches rotate all orders of stock, candidate and a second stock run.
The report pools both control runs for absolute medians. For each batch,
divide the candidate difference and absolute control gap by the mean of
its two controls. Report the median percentages separately. Use the gap as a
noise indicator only. Require CPU savings beyond
that gap and check for throughput and tail regressions across mixes.
Two passes in opposite orders measure Blood and separate C# probes.
Allocated bytes cover the measurement barriers including observer costs.
Retained managed memory follows final verification, drain and two full
collections. No forced collections occur in ordinary runs.

## Decision on 28 December 2026

Keep both designs experimental. Preparing C# replies reduced allocation
by the second read. That did not establish a CPU crossover. Sharing in
Rattle eliminated the owned response vector but added a heap allocation
to every edit. Neither technique met the throughput and latency goals.

| Reads per revision | C# allocated B/request, stock → prepared | C# post-GC KiB, stock → prepared | C# CPU change / gap | Rattle CPU change / gap |
|---|---:|---:|---:|---:|
| None | 1,923 → 2,275 | 166 → 170 | −0.8% / 17.2% | +3.8% / 4.3% |
| 1 GET | 1,291 → 1,357 | 167 → 175 | −3.6% / 4.8% | +5.1% / 8.8% |
| 2 GET | 1,086 → 1,048 | 166 → 181 | +0.2% / 33.3% | −7.7% / 7.5% |
| 8 GET | 807 → 643 | 172 → 170 | +29.6% / 7.1% | +12.3% / 7.4% |
| Tiny | 689 → 527 | 167 → 165 | +3.8% / 9.2% | −8.2% / 15.8% |
| Mixed | 825 → 675 | 177 → 176 | +3.3% / 16.2% | −1.5% / 10.4% |

The eight-read slowdown prompted an extra [36 trials](repeat.jsonl)
in reverse order with the same binaries, reported separately. The C#
CPU increase fell inside the control gap (+4.8% vs 9.9%). Rattle CPU
also fell inside (+6.6% vs 10.1%), but its throughput dropped 10.3%
against a 7.9% gap. The first slowdown's magnitude was unreliable.
The repeat supplied no evidence of a speedup.

| Eight GETs | CPU µs/request | Requests/s | p50 µs | p99 µs | Held RSS KiB | Held PSS KiB |
|---|---:|---:|---:|---:|---:|---:|
| C# | 27.54 → 35.87 | 14,469 → 12,258 | 38 → 41 | 463 → 557 | 7,114 → 7,138 | 6,287 → 6,305 |
| C# repeat | 28.26 → 28.48 | 14,728 → 14,583 | 38 → 39 | 437 → 452 | 7,140 → 7,122 | 6,300 → 6,289 |
| Rattle | 19.82 → 21.45 | 15,699 → 13,442 | 37 → 38 | 369 → 599 | 1,176 → 1,176 | 1,172 → 1,172 |
| Rattle repeat | 18.28 → 20.43 | 16,212 → 14,464 | 36 → 37 | 377 → 429 | 1,176 → 1,248 | 1,172 → 1,244 |
| Blood reference | 30.21 | 13,347 | 38 | 696 | 3,024 | 2,431 |

The C# RSS here is for one active client and 16 slots. It says nothing
about meeting a target with 1,000 open connections. The Rattle probes
and Blood accounting cover specific body storage only. We did not
measure their total heap allocations. A follow-up could isolate indexed
field access from preparing replies, then prepare only the requested
status on first read under the existing board lock.
