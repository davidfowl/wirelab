# Does a faster path scan help a Blood server?

[#141](https://github.com/davidfowl/wirelab/issues/141) compares the scalar
[request-target validator](../../../src/blood/target.blood) at
[fec3aeb](https://github.com/davidfowl/wirelab/commit/fec3aebe3c2d8d1b248422d3e948253661d334c2)
with two variants applied to temporary workspaces. This page covers
[prefix search](candidate.patch). The [membership follow-up](results/membership/README.md)
compares one ordinary byte at a time, including short-path and early-escape
controls.
The public [Blood example](../../../examples/blood) and the repository's
server sources stay unchanged.

For path and query slices of at least 32 bytes, Blood's safe
`ByteSet.find_first_not` skips a prefix of ordinary bytes from RFC 3986
§§3.3–3.4. At the first byte outside that set, the original scalar loop
resumes at that byte. This preserves the two hex digit check after `%`
(§2.1) and avoids starting another search on every escape. Short slices and
authority components use the scalar loop from offset zero. The cutoff
is experimental. We make no claim about the generated instruction set.

## Native Blood benchmark

Start here to measure one validated path in Blood's own runner. From the
repository root, choose an available CPU pair for compiling and running
the native driver. Both predicates use the same affinity and settings.

```sh
source env.sh
out=$(mktemp -d)
taskset -c 0,3 python -m bench.blood.scans.native "$out"
python -m unittest bench.blood.scans.test_native bench.blood.scans.test_schedule
```

[The launcher](native.py) copies the private `component` function and its
helpers from the server, applies [the membership change](membership.patch)
to a second temporary source and generates five [Blood benchmarks](native.blood.in)
per build from the socket workloads. Setup fills a byte buffer before
the first `Bencher.step`. Each iteration validates a slice with a
`black_box` length, checks the result and returns the validated length
as the run checksum. The split-write workload has identical contiguous
bytes to the long input and belongs to the socket comparison.

The timing, warmup, calibration, memory accounting and comparison run in
`blood bench`. The launcher supplies `--samples 15 --min-ms 75 --warmup-ms 15`,
`--sums` for expected checksums and `--save` for both raw snapshots. It
passes the baseline snapshot to the candidate's `--compare` and propagates
any nonzero exit code. It also rejects missing cases, duplicate names,
incorrect checksums and incomplete sample counts. Use a fresh output
directory for each run.

### Native results

Blood 0.0.19 on x86-64 Linux, 2026-12-25. The [baseline snapshot](results/native/baseline.jsonl)
and [membership snapshot](results/native/membership.jsonl) preserve every
batch. Times are nanoseconds per validation, baseline → membership. The
p95 describes calibrated batches, separate from the socket p99 below.

| Target | Median | p95 |
|---|---:|---:|
| Short | 12.93 → 5.27 | 14.62 → 8.39 |
| Long | 5,828 → 8,647 | 6,264 → 15,770 |
| Early escape | 6,156 → 3,154 | 6,967 → 4,395 |
| Late escape | 6,917 → 3,182 | 8,688 → 5,399 |
| Dense escapes | 3,073 → 2,026 | 3,740 → 3,214 |

The native comparison returned success even though the long case slowed
down. Its median disagrees with the [standalone process probe](results/membership/probe.csv).
A successful comparison therefore cannot establish that every input got
faster. This run measured baseline first and candidate second on CPUs
0 and 3. Run order and host contention remain possible confounders.

Both snapshots recorded zero heap allocations, heap bytes and buffer
copies per timed validation. They reported exactly the same peak RSS for
every case within a build (883.9 MiB baseline and 877.9 MiB membership).
Those numbers may include compiler memory. Do not attribute them to
individual scans. Use the separate warmed-host RSS observations for the
live process.

## Reproduce the original probe and socket runs

Run from the repository root with the pinned Blood toolchain, Python and
`taskset`. Choose two available CPUs and keep them consistent across runs.

```sh
source env.sh
out=$(mktemp -d)
python -m bench.blood.scans.build "$out"
python -m bench.blood.scans.check "$out"
taskset -c 1 python -m bench.blood.scans.probe "$out" > "$out/probe.csv"
python -m bench.blood.scans.run "$out" --client-cpu 0 --server-cpu 1 > "$out/paired.csv"
python -m bench.blood.scans.report "$out/probe.csv" "$out/paired.csv"
```

* Both native examples must pass `blood check` and build. An additional native
  test compares both component modes with the original scalar predicate.
  For each length 1–131 it substitutes all 256 octets into every position of
  an otherwise all-`a` slice. This checks 4,426,752 comparisons, plus empty
  path acceptance. This is bounded differential testing. The original
  predicate could itself be wrong. As a negative control, add `%` to
  `PATH_BYTES` in the patch. This makes the candidate skip a terminal escape
  marker. The same native test failed with `true != false` on this edit.
* Each host must route a query containing two escapes to the hello handler
  and its pipelined successor to the 404 handler, then close. Tests cut
  the first write inside either escape in targets of 31–33, 63–65 and
  4,095–4,096 bytes. The kernel may coalesce the writes.
* The standalone probe runs both predicates in one native binary on the
  same case bytes. It loops over at most 16 MiB per invocation and checks
  the result each time. The scanner has a zero heap allocation budget.
  This excludes the surrounding host, for which we only sample RSS.
* A pair uses fresh server processes in alternating AB/BA order. Both see
  the same sequence of six cases, rotated by one each pair. Each case
  warms two connections and times 16 more with 64 sequential GETs each.
  The first case uses `/photo`. Every other target has 4,096 bytes. Split
  writes cut the ordinary path in half. Early and late replace three
  ordinary bytes with `%41`. Dense repeats `%41` 1,365 times after the slash.
  All timed requests must return the exact 404 status line, valid Date,
  length and body, plus close and EOF on the last request of each connection.
* CPU sums per-thread Linux `schedstat` execution time across the warmed
  host. A changed thread set fails the run. Wall time includes connect,
  verification and EOF. Per-request p99 starts before the first write and
  ends after response verification. It includes client scheduling but
  excludes connect and EOF. RSS comes from `smaps_rollup` after each case.
  This is one serial loopback client. Arrival-rate saturation, concurrent
  admission and long-lived memory behavior need separate experiments.

The [request parser](../../../src/blood/request.blood#L116-L120) checks the
whole target with `component`, then walks the path again to find `?`.
Only the first pass appears in the standalone probe. The public host runs
the [default eight workers](../../../src/blood/listener.blood#L20-L24)
on a single CPU. Other worker activity within each timing interval counts
as host CPU. Snapshot boundaries follow client-observed EOF, so a worker
[finishing its read-side drain](../../../src/blood/transport.blood#L113-L123)
can still run after the last snapshot. No teardown barrier guarantees that
every CPU cycle belongs to a particular exchange.

## Decision on 2026-12-25

**Keep the scalar implementation.** The scanner got much faster on long
ordinary paths, but the same change made standalone short and early-escape
cases slower in all 12 pairs of the quieter replay. Public host CPU,
elapsed time and p99 also moved in opposite directions on some runs.
Another experiment could split the long plain-path helper from the scalar
entry point and measure whether short-path code generation changes.

In the [quieter replay](results/window.csv), these are medians across
12 fresh processes per build. Arrows show baseline → candidate in µs per
request. The CPU win count compares the two hosts *within* each pair.
Median RSS by case stayed between 2,428 and 2,496 KiB.

| Case | CPU | Lower CPU | Wall | p99 |
|---|---:|---:|---:|---:|
| Short | 30.48 → 24.87 | 8/12 | 75.04 → 65.84 | 397 → 292 |
| Long | 50.98 → 51.15 | 8/12 | 95.08 → 108.98 | 415 → 653 |
| Split | 73.81 → 53.09 | 8/12 | 165.09 → 111.45 | 1,402 → 547 |
| Early | 62.28 → 45.33 | 9/12 | 126.20 → 88.83 | 758 → 331 |
| Late | 69.19 → 44.73 | 9/12 | 137.34 → 92.95 | 476 → 396 |
| Dense | 49.58 → 54.43 | 5/12 | 110.04 → 114.99 | 489 → 510 |

The [standalone replay](results/probe-window.csv) measured 7,663 → 157 ns
for long paths and 7,482 → 161 ns for late escapes. A short path cost
11.9 → 16.6 ns and an early escape cost 7,540 → 8,844 ns. Each of those
directions held for 12/12 pairs. Dense escapes measured 2,651 → 2,651 ns.
The host includes scheduling, I/O, other parsing, allocation and response
generation. Scanner timings cannot predict end-to-end gains by themselves.

The machine was shared. The [initial host run](results/paired.csv) gave
47.82 → 36.15 µs CPU on long paths, but 20.76 → 25.49 µs on short paths.
The [24-pair repeat](results/repeat.csv) overlapped other compilers.
Split-write CPU reversed from 53.96 → 39.78 µs in the initial run to
81.17 → 98.34 µs. The [initial probe](results/probe.csv) shared this machine
too. No samples were removed. Recompute every table with
`python -m bench.blood.scans.report bench/blood/scans/results/*.csv`.
Its percentages are medians of within-pair changes. For long paths in the
quieter replay this gave −23.4% even though separate CPU medians were
effectively level. Such sensitivity rules out a reliable host speed claim.

Linux 6.18.64 x86-64, AMD EPYC 9V74, four CPU quota, client CPU 0, host
and probe CPU 1. Python 3.12.14 and Blood 0.0.19 (`5e13f0cd`, store
`c0ae8ad1`). The 24-pair run used `--pairs 24`. Other runs used defaults.
The recorded executables had these SHA-256 digests.

```text
37067fab318f24c715986baf2b7091935992f52b410d26e448de876057c67153  baseline
4abec982b0acf8c5b911aa0e3b50da081bcf07bb7e3c6410ac38bc6d3aa60c7b  candidate
a7f86064c8ab0b3b2dd7b81998d8fe67145f090dd657f5ec38bbe41c8e050028  probe
```
