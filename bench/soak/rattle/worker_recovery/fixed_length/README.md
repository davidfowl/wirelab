# Can we wait for the first byte before reserving the buffer?

[Worker memory #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous comparison](../burst/) · [Patch](first.patch) · [Driver](measure.py) · [Replay](replay.py)

**Keep the patch experimental.** All 112 periods recovered the full 32 MiB
of credit, two sockets and 67 threads. Every steady client made progress.
The driver recorded 229,061 successful requests, 1,423 refusals and
zero traffic errors. The slowest timed small GET took 455.06 ms. Yet **36 of
40 processes missed a memory target**. The live command exited 1.

| Memory check | Ordinary, 20 starts | First byte, 20 starts |
| --- | ---: | ---: |
| Quiet growth above 10% | 19 | 16 |
| Peak above startup + 64 MiB | 3 | 0 |
| Either limit exceeded | 20 | 16 |

All three peak misses were ordinary mixed runs. One grew only 9.5%
but reached 81,280 KiB against 67,096 KiB. Two exceeded both limits.
Quiet growth alone would have missed the largest observed peak.

### Did removing large transfers fix growth?

No. With only one-byte uploads and short echoes, **all eight** processes
missed the growth target. Their highest observed RSS was just 5,032 KiB.
This is a relative growth failure from a low baseline. It does not
establish a leak. We followed one additional ordinary process for
[12 echo rounds](longer/samples.csv) with the sampler off. This separate
check stays outside the 40-start comparison.

| Window in the same process | Earlier maximum | Later maximum | Growth | Result |
| --- | ---: | ---: | ---: | --- |
| Round 1 vs rounds 2–3 | 3,884 KiB | 5,032 KiB | 29.6% | Miss |
| Rounds 1–6 vs rounds 7–12 | 5,152 KiB | 5,280 KiB | 2.5% | Pass |

The [driver](recovery.py) compares the two half-run maxima. Its 12-round
verdict passed because the first half already included the large early
increase. Quiet RSS still rose in every round. The final nine rounds
added 248 KiB. These data show slowing growth over one short run.
Keep the early miss visible and check the absolute ceiling, the initial
increase and the later trend separately before claiming stable memory.

Each cell gives both growth percentages in start order for the named build.
The two series use identical binaries.

| Workload | Sampled ordinary | Sampled first | Plain ordinary | Plain first |
| --- | ---: | ---: | ---: | ---: |
| Fixed | 62.5 / 58.0 | 4.0 / 55.8 | 21.8 / 24.7 | 4.9 / 33.5 |
| Chunks | 22.6 / 82.9 | 53.6 / 29.4 | 51.1 / 28.6 | 40.8 / 45.0 |
| Tiny | 34.0 / 35.5 | 32.8 / 34.6 | 35.5 / 34.6 | 33.0 / 35.4 |
| Echo | 29.6 / 29.6 | 27.6 / 29.1 | 29.4 / 29.4 | 29.2 / 27.9 |
| Mixed | 28.8 / 9.5 | 3.3 / 18.4 | 10.7 / 30.8 | 8.3 / 23.2 |

On fixed uploads the candidate's worst per-period small GET p99 rose
in both sampled pairs (95.10 to 102.97 ms and 77.91 to 124.93 ms).
It fell in both plain pairs (80.74 to 61.80 ms and 89.41 to 50.24 ms).
Process CPU per success ranged from 10.94 to 13.35 ms for ordinary
fixed trials and 7.30 to 13.42 ms for the candidate. The driver spent
23–113 ms runnable but waiting across each three-round fixed trial.
These data cannot isolate a timing gain or the cost of sampling.

Both executables passed [delayed uploads](routes.py) at 0, 1, 8,191,
8,192, 8,193, 16,385 and 300,000 bytes. The second connection checked
the outstanding charge before and between writes. Checksums, a marker
on the original connection, restored credit and clean stop all passed.
TCP can combine sender writes. The test observes credit and behavior.
The vector's allocation time remains unobserved.

## What changes when the first byte arrives?

The admission decision is the same in both builds. Charge a known body
length before sending Continue. A chunked request has no known decoded
length, so charge the maximum. A full ledger still refuses the next
upload. The [buffered handler](../../../../../src/rattle/src/lib.rs)
starts each collection with a fresh vector.

| Buffered request | Credit held | Ordinary vector | Experimental vector |
| --- | ---: | --- | --- |
| 4 MiB declared, no data yet | 4 MiB | Empty | Empty |
| First byte arrived | 4 MiB | Grow on demand | Reserve 4 MiB once |
| One byte in a chunk, no declared size | 4 MiB | Grow on demand | Grow on demand |

[FirstSlice.lean](FirstSlice.lean) models the capacity requested by a
vector, assuming successful allocation and no overflow. For every
prefix fitting the declared length, capacity stays zero until a positive
slice, then equals the declared length. With no declared length, the
[ordinary growth model](../burst/Capacity.lean) applies to every split.
An eager reservation and a delayed one give the same capacity on
**every complete fixed upload**. Testing only finished uploads would
miss the difference. A 4 MiB declaration with no payload distinguishes
them immediately. The connection to [step](../../../../../src/rattle/src/request_body.rs)
is by source inspection. Only a positive slice reaches the callback.
The proofs cover neither the compiled callback nor how many pages the
allocator retains. Credit, capacity and resident memory answer three
different questions.

## What did we hold constant?

Every trial starts a fresh 64-worker process. Run baseline, first,
first, baseline with [in-flight sampling](sampled/samples.csv), then
reverse the build labels for the [plain series](plain/samples.csv).
Keep every period. In the four count-driven cases, each of three rounds
grants eight uploads against a 32 MiB ledger, checks zero free credit,
verifies eight refusals and finishes the uploads alongside 20 clients.
Each client verifies two replies, reusing the connection if still open. That gives
48 successes and eight refusals per round.

* **Fixed** sends eight 4 MiB bodies with Content-Length. Each client
  checks a unique echo then downloads 1,000,000 bytes.
* **Chunks** changes only upload framing to chunks of up to 40,000 bytes.
* **Tiny** uses one-byte chunked uploads. The requested credit is unchanged.
* **Echo** replaces each large download in Tiny with a second short echo.
  Both replies are checked. Only the first GET is timed.
* **Mixed** uses the existing two five-second arrival windows, including
  stalled readers and resets. Completed work varies. The driver waits
  for the final wave before recording resource recovery.

For each of the 40 paired trials, compare the highest later quiet RSS against its first
quiet RSS. Fail above 10% growth, above startup RSS plus 64 MiB, or
above two seconds for a small GET. Retain driver misses and the running
peak flag in the [sampled](sampled/attempts.csv) and [plain](plain/attempts.csv)
records. Both flags can describe the same event. Plain runs keep the
quiet readings, pre-settle RSS and kernel high-water mark. Sampled runs
also include [in-flight readings](../burst/observer.py) of process status
and smaps_rollup. Either mode can miss a peak.

Process CPU per checked success includes startup, recovery and shutdown.
Active server CPU and client process CPU cover the traffic window. Client
CPU includes the sampler when enabled. Linux schedstat measures the
driver thread's execution and run-queue wait around traffic. It excludes
time asleep waiting for I/O. The scheduler updates these counters at
discrete events. Neither the counters nor the small GET p99 locate a
delay inside a particular request. The two series ran sequentially on
shared hardware. Build order, observer overhead and load can all affect
timing.

## Reproduce on Linux

Run from the repository root. The first block needs only the saved
records and the pinned Lean toolchain.

```sh
source env.sh
dir=bench/soak/rattle/worker_recovery
pkg=bench.soak.rattle.worker_recovery.fixed_length
tmp=$(mktemp -d)
mkdir -p "$tmp/$dir/burst"
lean -DwarningAsError=true -o "$tmp/$dir/burst/Capacity.olean" "$dir/burst/Capacity.lean"
LEAN_PATH="$tmp" lean -DwarningAsError=true "$dir/fixed_length/FirstSlice.lean"
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$dir/fixed_length"
python -B -m "$pkg.recovery" "$dir/fixed_length"
```

Build two disposable worktrees beside the pinned dependencies. The live
command returns failure if any target is missed. Replay checks record
consistency independently of that verdict.

```sh
git worktree add --detach ../known-base ed2d5e4
git worktree add --detach ../known-first ed2d5e4
git -C ../known-first apply "$PWD/$dir/fixed_length/first.patch"
(cd ../known-base/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../known-first/src/rattle && bazel build --lockfile_mode=error :soak)
base=../known-base/src/rattle/bazel-bin/soak
first=../known-first/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m "$pkg.routes" "$base" "$first"
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$first" ../known-results
python -B -m "$pkg.replay" ../known-results
python -B tools/netns.py python -B -m "$pkg.recovery" ../known-results --run "$base"
```

The measured binaries used [ed2d5e4](https://github.com/davidfowl/wirelab/commit/ed2d5e4)
and the pinned native compiler with a cached standard library. We audited
the Bazel plan, replayed its eight shared component builds once and built
the library and soak handler separately for each variant on memory-backed
storage. Both binaries matched their native verdicts. We used ephemeral
loopback ports on shared Linux with a four-CPU quota. This run cannot
establish independent rebuilds, a speed ranking or sustained recovery.
