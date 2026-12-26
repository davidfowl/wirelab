# What if the vector fits the grant?

[Worker retirement](../) · [Experiment #257](https://github.com/davidfowl/wirelab/issues/257) · [Patch](grant.patch) · [Driver](measure.py) · [Samples](samples.csv) · [Process results](attempts.csv)

The buffered handler owns a vector. Giving the vector to an application
prevents the server from simply taking it back when the application returns.
The [previous experiment](../) forced allocator cleanup after every
connection. This one lets the allocator reuse blocks normally and changes
one request for storage. After admission and any Continue response, ask
for the charged capacity once. Fixed uploads have a known length.
Chunked uploads reserve the whole decoded limit. A streaming handler
has a zero-byte grant. No scheduler, application or allocator changes.

[Follow-up](../fixed_length/) waits for the first fixed-length byte,
keeps incremental chunked growth and repeats with the sampler off.

The [borrowing handler](../pool/) tests a separate two-slot pool
and checks admission credit during output.

## Decision

Keep the patch experimental. Four full-size trials passed the 10%
quiet-memory growth limit with the grant. All four baseline trials
missed. But the candidate started higher, both builds missed with tiny
uploads and the candidate's worst small-GET p99 rose in both mixed pairs.

Each cell shows the two trials for a build, in pair order. We compare
starts 0 and 1, then 3 and 2. Growth compares the largest later quiet
RSS to the first quiet RSS. The latency column takes the worst period
p99 in each process. CPU covers the server process through exit per
checked success. The [replay](replay.py) prints each process separately.

| Upload workload | Build | Quiet growth | Final RSS (KiB) | GET p99 (ms) | CPU (µs/success) |
|---|---|---:|---:|---:|---:|
| Fixed 4 MiB | Baseline | 53.6%, 38.0% | 40,548 / 45,144 | 133.92 / 118.91 | 14,708.6 / 13,587.3 |
| Fixed 4 MiB | Grant | 4.1%, 4.1% | 38,268 / 38,228 | 123.07 / 71.65 | 11,919.0 / 14,753.5 |
| Chunked 4 MiB | Baseline | 37.4%, 39.7% | 41,972 / 35,484 | 58.03 / 130.48 | 9,626.0 / 13,756.3 |
| Chunked 4 MiB | Grant | 3.7%, 3.8% | 38,192 / 38,224 | 81.39 / 91.83 | 13,602.3 / 11,770.5 |
| Chunked 1 byte | Baseline | 34.6%, 35.6% | 5,404 / 5,452 | 157.73 / 67.09 | 6,671.3 / 5,210.3 |
| Chunked 1 byte | Grant | 35.1%, 35.3% | 5,476 / 5,488 | 132.25 / 91.15 | 4,555.1 / 7,195.3 |
| Mixed | Baseline | 27.6%, 2.8% | 61,728 / 60,220 | 138.95 / 65.21 | 2,106.5 / 1,119.5 |
| Mixed | Grant | 16.5%, 2.9% | 41,892 / 41,680 | 210.93 / 100.80 | 1,535.3 / 1,041.1 |

**Why keep both memory checks?** Full-size first quiet RSS was
36,728–36,824 KiB with the grant and 25,400–32,708 KiB on the baseline.
Starting higher makes the ratio easier to pass. In the second chunked
pair the baseline missed despite ending 2,740 KiB lower. With one-byte
uploads both builds ended near 5.3 MiB. The grant raised peak virtual
size from 948,132 to 985,000 KiB. Only a fraction of a reservation may
be resident. These readings cannot identify which pages the vector owns.

All 44 periods returned the full 32 MiB budget, with two sockets, 67
threads, progress for every steady client and zero observed reply errors.
All 16 processes stayed under the observed peak allowance. The driver
exited with failure because ten trials exceeded quiet growth. No limits
changed. The short mixed periods completed different amounts of work.
Fixed and chunked CPU comparisons changed direction with trial order.
We cannot infer a speedup.

**What could the observer miss?** Across 2,811 pairs of reads there
were at least five per period, with a worst gap of 269.4 ms. In all
16 trials the maximum sampled rollup RSS equaled the last quiet RSS.
A short higher peak could still fall between reads. During mixed traffic
the observer accounted for 28.6% of driver CPU on the baseline and
26.5% on the candidate. Repeat without sampling to check the latency
cost. Next, separate known-length preallocation from chunked growth
and rerun both body sizes on the current endpoint API. Sustained
qualification remains open in [#9](https://github.com/davidfowl/wirelab/issues/9).

## What the model buys us

[Lean](Capacity.lean) models byte-vector capacity using the pinned
[room check and growth rule](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/library/alloc/src/vec/buffer.rt#L173-L208)
and [initial capacity](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/library/alloc/src/vec.rt#L97-L108).
Given successful allocation and enough capacity, every sequence of
appends whose sum fits the grant finishes without growth. Starting empty,
the model requests 8,193 slots for one 8,193-byte append versus 16,384
for 4,096, 4,096 and one. A grant short by one also forces growth.

The model assumes each append makes one room check, natural-number
arithmetic and a valid payload bound. It does not prove which append
sizes the compiled reader will issue. A vector's requested capacity
does not measure live pages, allocator rounding or peak RSS. In particular
a one-byte chunked body asks for 4 MiB in this experiment.

## What the driver observes

Run baseline, candidate, candidate, baseline on fresh processes for each
workload. No warmup is removed. The fixed work reuses the earlier
[admission schedule](../../retention/fixed.py). Eight uploads fill 32 MiB,
eight more are refused and 20 clients each check an echo and a 1 MB
download. Repeat for three rounds. The chunked versions change only the
uploads to either 4 MiB in 40,000-byte chunks or a single byte. The tiny
case still serves the downloads. Mixed traffic uses the original two
five-second arrival windows and can complete different amounts of work.

The [observer](observer.py) reads Linux status and smaps_rollup before
traffic, in a thread waiting 10 ms between samples, and once after the
wave. Times record the completion of separate reads relative to observer
startup. The first maximum of each RSS series has a timestamp. VmHWM
is a process-wide high-water reading with no timestamp for the underlying
peak. VmSize includes virtual mappings and stacks. The running maximum
counts both RSS sources, VmHWM and the quiet samples. A later low reading
cannot erase an earlier observed excess. Peaks between samples may escape.

The driver includes observer CPU in client CPU. Server active CPU spans
the wave. Process CPU also includes startup, quiet probes and shutdown.
The small GET tail includes client scheduling. The two RSS readers can
perturb timing, so compare only instrumented pairs within this series.

## Reproduce

Use fresh sibling worktrees beside the pinned toolchain. Run these
commands from the checkout containing this report.

```sh
source env.sh
dir=bench/soak/rattle/worker_recovery/burst
pkg=bench.soak.rattle.worker_recovery.burst
lean -DwarningAsError=true "$dir/Capacity.lean"
python -B -m unittest "$pkg.test_observer" "$pkg.test_replay"
python -B -m "$pkg.replay" "$dir"
git worktree add --detach ../burst-original ae4a597
git worktree add --detach ../burst-grant ae4a597
git -C ../burst-grant apply "$dir/grant.patch"
(cd ../burst-original/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../burst-grant/src/rattle && bazel build --lockfile_mode=error :soak)
python -B tools/netns.py python -B -m "$pkg.measure" \
    ../burst-original/src/rattle/bazel-bin/soak \
    ../burst-grant/src/rattle/bazel-bin/soak ../burst-results
python -B -m "$pkg.replay" ../burst-results
```

The measured build used [ae4a597](https://github.com/davidfowl/wirelab/commit/ae4a597)
and library sources from 3d38433, before the endpoint changes in #258.
Both executables matched their native verdicts. The baseline SHA-256
matches the [preceding experiment](../attempts.csv). The same pinned
compiler and cached standard library were used. We audited the Bazel
actions, rebuilt the eight common components once in memory-backed
storage and reran library and adapter actions for both variants.
A premature launch before the second executable existed recorded no
periods. We checked both publications and used a fresh results directory.
The shared Linux host allowed four CPUs and denied network namespaces,
so the driver used ephemeral loopback ports directly.

Each [attempt](attempts.csv) records the original driver's miss count
and separately whether the expanded peak crossed the allowance. The
flags can refer to the same miss. Either fails the run. Replay checks
the recorded observations and build relationships. It does not rebuild
the binaries or establish what happened in a sampling gap.
