# Does the mixed stop fail when native builds are running?

We could not reproduce [#235](https://github.com/davidfowl/wirelab/issues/235)
in two build runs. Both used the same library and shutdown probe sources as the
[original](https://github.com/davidfowl/wirelab/tree/6c3dbdd). A separate
request-line test in the adapter had changed since then. We do not
know which compilation steps overlapped that failure. It remains open.
[Heavier contention](CONTENTION.md) does fail the same schedule, at writer 3.

Each row below combines the [first](build_load.jsonl) and [second](repeat_load.jsonl)
run. All 32 stops passed, including restart. Reader 1 stayed paused. Both
other readers had to finish in 1,000 ms. Stop had a further 1,000 ms.
The reader 3 column measures from sending stop through EOF on the second
resumed connection. All times in ms, median and range.

| Build phase | Adapter | Runs | Reader 3 EOF | Client CPU | Client waiting for CPU | Stop |
|---|---|---:|---:|---:|---:|---:|
| Before | Plain | 4 | 85.8 (70.4–205.4) | 42.2 | 2.3 (0.3–2.7) | 1,084.8 |
| During | Plain | 8 | 292.5 (69.5–491.1) | 62.1 | 103.8 (8.2–149.6) | 1,160.2 |
| After | Plain | 4 | 103.9 (89.2–631.5) | 46.1 | 3.1 (0.9–4.6) | 1,046.5 |
| Before | Traced | 4 | 164.6 (75.2–475.9) | 86.6 | 11.6 (0.3–45.1) | 1,199.0 |
| During | Traced | 8 | 227.9 (131.7–795.9) | 54.3 | 96.2 (32.8–466.0) | 1,123.6 |
| After | Traced | 4 | 109.2 (95.7–890.6) | 54.9 | 2.5 (0.2–141.5) | 1,074.2 |

In the second run, pair 3, the host started arming the timer **181.8 ms**
after the observer sent stop. Reader 2 resumed at 203.5 ms. The client
thread spent 466.0 ms waiting for CPU during the two reads.
Writer 3's transport await resumed at 775.0 ms. The adapter observed
success at 775.9 ms and the client observed EOF at 795.9 ms. The shared
cancellation callback ran at 1,191.7 ms. That callback is a separate event
from the start of cancellation.

The largest EOF time, 890.6 ms, came **after** the builds in the first
run. In that trial the client accumulated 141.5 ms of runnable queue delay.
The rest includes CPU time, blocking, work on other threads and unobserved
gaps. Subtracting queue delay cannot give the server's CPU time.

## Repeat

Run in a clean disposable Linux checkout with the pinned tools available.
The right side of `--` is a foreground native build command run in
`src/rattle`. Start with a fresh build so the command does real work.
Bazel's full build includes setup and earlier stages. For the recorded
stage alone use the action procedure below.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python -B -m tests.server.shutdown.mixed_clock.build_load --pairs 2 -- \
    bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :wire > /tmp/load.jsonl
python -B -m tests.server.shutdown.mixed_clock.load_results /tmp/load.jsonl
python -B -m tests.server.shutdown.mixed_clock.load_results tests/server/shutdown/mixed_clock/*load.jsonl
```

The [driver](build_load.py) alternates the order of the ordinary Release
adapter and the [timestamped copy](probe.py) within each pair. The latter
also uses a smaller entry point and records individual read timestamps.
This compares observer configurations. It cannot isolate instrumentation
cost. The two builds share one interval per run. The eight loaded trials
in a run are correlated.

Both adapters use Linux `/proc/thread-self/schedstat` samples bracketing
each resumed read. Each triple contains monotonic time, cumulative thread
CPU and cumulative runnable delay in nanoseconds. Sum the two **deltas**
per metric. The intervals exclude the wait for draining and the gap between
reads. The compiler counters are separate. They span each whole adapter run,
including process startup and restart. They count process CPU ticks and
waited child ticks, which can be credited late. [Replay](load_results.py)
requires both counters to advance for every loaded trial. A cached or
idle parent process can make a comparison inconclusive. Counter progress
does not establish simultaneous CPU use during each read.

## Recorded builds

Both runs used disposable trees on Linux 6.18.64 x86-64, affinity 0–4
with four CPUs of quota, .NET SDK 11.0.101 and runtime 11.0.1. The first
used the original observer at d3f4dc5 with the initial measurement wrapper.
The second used 314eaac with failure diagnostics and the same success
checks. The client selected ephemeral loopback ports. No added CPU pinning
or artificial delays. Other work could run on the host.

1. Obtain the native action graph with `query` and verify it with `audit`
   in [check-rattle-plan.py](../../../../evidence/check-rattle-plan.py).
   In a disposable execution root with the same source layout, reuse the
   checked toolchain, standard library and matching compiled clock, lines,
   upgrade, framing, chain, reset and grant dependencies. Check their
   source trees first. Run the graph's `//:wire` RattleBodies action.
2. Pass the `//:wire` RattleTheorem action's argument vector after `--`,
   with its environment. The driver runs it concurrently with
   `blood build -o checks` in `tests/library/blood`. Both commands must
   outlast the loaded block and exit successfully. Complete RattleVerdict
   and RattlePublish after measurement and compare wire with wire.verdict.
3. Both runs produced the same Rattle wire SHA-256
   `05f33a155b690406355326ac0aa8504b06d44c1a0d813c03f7d85e9120ebc5bc`
   and Blood checks SHA-256
   `6c44c5ee63fc3bf022db7598789747094992152193eb7d10aa5702eaec1bb0b3`.
   The two plain Checks.dll hashes differed
   (`38311041a5680915ef33c11b145493320a71eefdd1c2601c79c0e8e82a4b950a`
   and `f2001cfdc059ad8bdf7bf7f346576471b20efbdb6400cbf812f094ade9967402`).
   We did not investigate binary reproducibility here. These measurements
   do not qualify a release artifact.

The [controlled rebuild](../../../../evidence/dotnet_build) varied the checkout
path while holding the source revision fixed. Mapping the path made both
builds identical. The original binaries are unavailable, so the two hashes
above remain unexplained. The timing verdict is unchanged.

## What if the next run fails?

At 314eaac reviewer `mixed_review` reproduced all 87 observer tests from
a separate archive. With only 100 ms left, both a silent pipe and an
incomplete line kept the original failure, returning in 102.0 and 100.2 ms.
A missing .NET diagnostic dump still masked the original mismatch in
the private driver. [The regression](test_load.py) now requires both
configurations to preserve it. Neither a failed schedule nor a missing
build interval is eligible for a timing summary.

## Can we tell when writer two finished?

In a [third run](native_load.jsonl) on a1ecd21d all 16 stops and restarts
passed. That includes four ordinary and four traced stops during simultaneous
Blood and native Rattle builds. The portable deadline for the two resumed
readers was still 1,000 ms. The longest wait for reader three during the
builds was 611.9 ms. The longest wait for the stop report came
[after the builds](native_load.jsonl#L13) at 1,912.6 ms of a permitted
2,000 ms. The plain adapter has no time for the server's individual writes.

Run from the repository root. Keep this series separate from the earlier
two because the sources changed.

```sh
results=tests/server/shutdown/mixed_clock
python -B -m tests.server.shutdown.mixed_clock.load_results "$results/native_load.jsonl"
python -B -m tests.server.shutdown.mixed_clock.load_results --writers "$results"/*load.jsonl
```

[Pair 4](native_load.jsonl#L7) illustrates what the trace adds. Each
client CPU and queue column measures only that read. Other columns use
milliseconds since the trace marked the stop signal. Transport records
the continuation after the write await. Observed records the adapter
seeing the task's result. The client checks EOF before reading the
corresponding report from the pipe.

| Writer | Client CPU | Client runnable wait | Transport | Observed | Printing | Client EOF | Report received |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 23.4 | 165.5 | 234.6 | 251.1 | 251.2 | 279.8 | 280.1 |
| 3 | 23.2 | 103.2 | 511.9 | 531.9 | 531.9 | 539.0 | 539.3 |

The reads are sequential and the writes can progress concurrently.
The runnable wait overlaps server work. Subtracting it from client
elapsed time cannot isolate server time. All three native build episodes
still leave the original writer two mismatch unexplained.

### Two time origins can reverse the apparent order

[Pair 8 of the first series](build_load.jsonl#L15) gives a portable EOF
at 890.6 ms and trace report receipt at 889.7 ms. How did the client
read a report before it finished checking the socket? The portable
stopwatch starts before calling the signal function. The trace starts
inside that function. On the trace clock the client observed EOF at
889.247 ms and the report at 889.714 ms, in the expected order.

[Replay](load_results.py) now requires a common possible start for the
portable times of all three EOF checks and the stop report. For example,
the second EOF sample falls between the traced EOF and the client's next
scheduler sample. Subtract the portable elapsed time and allow 0.05 ms
for rounding plus one nanosecond for conversion. Intersect these bounds
across all four observations. Plain runs have wider bounds. Replay also
requires cumulative CPU and queue counters to advance or stay level across
the gap between reads. [Controls](test_load.py) exercise copied EOF times,
a backwards counter, a shifted stop and a paused socket apparently closing
after restart. Passing these checks shows the times are consistent. It
does not identify the exact start.

### Third build record

We followed the native action procedure above on Linux 6.18.64 with CPUs
0–4 allowed, a four-CPU quota and .NET SDK 11.0.101. The working tree
was a clean archive on memory-backed storage with checked source matches
for the reused Rattle dependencies. Both compiler counters advanced across
each loaded trial. We ran the native verdict and publication actions and
compared the output byte for byte to the verdict.

| Artifact | SHA-256 |
| --- | --- |
| Rattle wire | `12fdcdf2935064550901629037ac45bf8aeabb41061c49ab44cf5f6c3c07a469` |
| Blood checks | `ba42c9a632f40dc0709c02eb91cb66db07fee16847e903c9c1fe96937542eddd` |
| Ordinary .NET Checks.dll | `5847d4b697146dfbc3d7683eeb8c57e204db46fc38ec899b02c2f01b2badc849` |

The ordinary .NET adapter subsequently passed the server suite on this
archive, including 374 schedules, 48 request body checks and 3,486
server handoffs. Run `python -B conformance/suite.py conformance/project.json --servers-only ".NET 11"`
after building the Release projects in examples/csharp, comparison/boundary/csharp
and tests/library/csharp. The suite ran after the compilers exited.

Independent reviewer `build_timeline` reproduced 37 tests and 96 writer
records at bf46a5a0. One precision limit remains. In [a plain run](repeat_load.jsonl#L5)
only 98,168 ns separated the two client sampling windows. Replacing the
second EOF time with the third one's 203.4 ms still admits a common
start within the rounding allowance. The archived times are 117.0 and
203.4 ms. This mutation illustrates why the independent trace matters.

## How can we check a copied EOF when the rounded ranges overlap?

Local policy for [#235](https://github.com/davidfowl/wirelab/issues/235)
keeps one portable stop origin for all three reads. Require the actual
two clock samples used by each call to read_writer, including the paused
prefix after stop. Replay must reproduce each displayed elapsed time with
the same rounding. A missing clock must leave a new episode incomplete.
Keep older observations with their original precision.

The two resumed readers must finish during the original one-second grace.
A successful restart cannot excuse a missed read. Record each build's
CPU counters around each resumed read separately from the client's CPU
and runnable wait. No change to conformance or to the ordinary server.

The [fourth episode](origin_load.jsonl) passed all 16 stops and
restarts. The largest third EOF was 736.3 ms during compilation. The
longest stop was 1,285.4 ms afterwards. **The original writer two
mismatch remains unexplained.** The two native builds provided load
for the .NET adapter. This experiment makes no claim about either
native server's shutdown.

### What the new clocks buy

[read_writer](../../../../conformance/shutdown.py#L53-L64) receives
the schedule's original stop time. During this synchronous call the
[driver](build_load.py) forwards both monotonic clock reads and retains
the returned floats. [Replay](load_results.py) repeats the same
subtraction and rounding. It checks all three reads against one start
and the original displayed times. The closing clock measures the
client checking EOF, after reading the body. It cannot time a server
syscall. Older records still use the common range check.

* [Lean](Origin.lean) proves a limit on that range check. Two equal
  displays require the earlier window to end at most 100,002 ns before
  the later one begins. The two windows from repeat_load.jsonl line 5
  admit the copied value. In origin_load.jsonl line 1 the gap is
  131,044 ns, already enough to rule out equal displays. These integer
  examples assume 50,001 ns tolerance per observation. They do not
  verify Python float arithmetic or recover missing clocks.
* Changing the first ordinary EOF from 56.7 to 56.6 ms passed the
  range checks. It fails with the retained samples. A coordinated edit
  of samples and displayed values can still be internally consistent.
* At 963ee9d1 reviewer `independent_wave` moved the second successful
  report (`written 3`) to one nanosecond before the trace deadline.
  It passed despite being 18,186 ns late on the portable clock.
  [The new control](test_load.py) failed until we required receipt
  before the portable deadline. The ordinary adapter does not record
  this receipt time.

### Where did the reader spend its time?

In [traced pair 3](origin_load.jsonl#L6) times in ms use the portable
origin. CPU and runnable wait measure just the indicated read. The two
compiler columns show CPU tick deltas around that read at 100 Hz.

| Reader | Client CPU | Client queued | Transport returned | Task observed | EOF | Report received | Rattle | Blood |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 31.0 | 129.0 | 267.8 | 316.3 | 335.3 | 336.5 | 81 | 25 |
| 3 | 45.6 | 236.9 | 725.9 | 726.8 | 736.3 | 736.7 | 105 | 38 |

Both compiler counters advanced around each of the 16 resumed reads
during the two builds. The counters include waited children and can
advance on several CPUs. Sampling brackets the client observations,
including the cost of instrumentation. Equal ticks would leave progress
unconfirmed at this resolution. These counters do not prove contention
at any specific send or callback. Keep the loaded trials together as
one build episode.

### Repeat the checks

```sh
dir=tests/server/shutdown/mixed_clock
pkg=tests.server.shutdown.mixed_clock
lean -DwarningAsError=true "$dir/Origin.lean"
python -B -m unittest "$pkg.test_load" "$pkg.test_contended" "$pkg.test_stop_results" "$pkg.test_drain" "$pkg.test_replay"
python -B -m "$pkg.load_results" --writers "$dir"/*load.jsonl
python -B -m "$pkg.model.check"
```

For new captures use the [build procedure](#recorded-builds). This
episode used sources at 828041bc with the observer from 963ee9d1, Linux
6.18.64 x86-64, a shared four-CPU quota, .NET SDK 11.0.101, runtime
11.0.1 and DOTNET_PROCESSOR_COUNT=2. The host denied namespace creation.
We used ephemeral loopback ports. Rattle 3237c149 reused six unchanged
components, rebuilt grant and ran the wire theorem action alongside
Blood 0.0.19 compiling checks. The published wire matched its verdict.
The ordinary .NET adapter build emitted 18 nullable annotation warnings.

| Artifact | SHA-256 |
| --- | --- |
| Rattle wire | `12fdcdf2935064550901629037ac45bf8aeabb41061c49ab44cf5f6c3c07a469` |
| Blood checks | `b0875a3e33193996d50a2f09222d6377cea32ee47589271a6a4630c632a1d508` |
| Ordinary .NET Checks.dll | `629b7a26f2467e5c0ac1ac98dfa6a2b242530a177f0d004fbc3bfa362d32a962` |

The reviewer replayed 128 writer records and ran 43 tests at 963ee9d1
in a separate checkout. Fresh ordinary and traced .NET stops passed
with reader two EOF at 76.4 and 108.4 ms respectively. This reproduced
the observer without the concurrent builds. The [TLC model](model/)
still permits opposite outcomes for writer two after the same unexpected
report. It imposes no bound on host scheduling.

After the builds, a separate ordinary Release build at 963ee9d1
passed 374 server schedules including 24 shutdown cases, 48 request
body checks and 3,486 server handoffs. It used the same server sources.
The command was `python -B conformance/suite.py conformance/project.json --servers-only ".NET 11"`
after the three Release builds described above. Client profiles were skipped.
