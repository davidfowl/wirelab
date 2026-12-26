# Does cleanup after a large upload keep memory within budget?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Native experiment](targeted.patch) · [Raw measurements](samples.csv) · [Replay](replay.py) · [Lean](Retire.lean)

**Keep the ordinary server unchanged.** The experimental build used
less memory at the final quiet reading in all eight pairs. It also
exceeded the peak budget in **all four starts with rotating upload
connections**. Reusing upload connections kept every experimental peak
under budget. All 16 complete long starts missed the original early
growth target. The ordinary server also needs work.

![Quiet RSS across eight native pairs. With socket reuse, the experimental build stays low. With turnover, both builds end much higher.](quiet.svg)

## Why a quieter process can cost more memory

Start 3 stayed below 4.5 MiB at the first six quiet readings. By the
last it held 55.5 MiB, still below its ordinary partner at 61.3 MiB.
During traffic the experimental process reached **106.6 MiB** against
a **65.5 MiB** allowance. Repeating the same work in reverse order
also exceeded the allowance. A final reading alone would have
favored the change both times.

| Long starts missing each target | Ordinary | Targeted |
| --- | ---: | ---: |
| First three periods, at most 10% growth | 8/8 | 8/8 |
| Last six periods vs first six, at most 10% growth | 4/8 | 6/8 |
| Peak with reuse, startup plus 64 MiB | 0/4 | 0/4 |
| Peak with rotation, startup plus 64 MiB | 1/4 | 4/4 |

Each build served 10,368 checked responses across the complete long
runs. The [interrupted ordinary start](#what-happened-before-the-complete-comparison)
is additional evidence. These trials establish a difference under
turnover. They cannot identify why the extra memory was resident.

## What did it cost?

Each cell shows **ordinary / targeted**, including when the targeted
process ran first. The first eight pairs did identical work, 1,296
counted successes per start. Short workload start numbers reset for
each workload. CPU includes the entire server process. Queue time is
the sum for the client driver thread over active intervals.

| Work | Starts | Successes | Final KiB | Peak KiB | Server µs per success | Small GET p99 ms | Driver queued ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| fixed keep | 0 / 1 | 1,296 / 1,296 | 63,008 / 6,072 | 63,008 / 38,924 | 7121.0 / 5104.3 | 41.21 / 16.75 | 354 / 222 |
| fixed rotate | 2 / 3 | 1,296 / 1,296 | 62,756 / 56,820 | 62,756 / 109,160 | 5981.7 / 7623.0 | 77.75 / 15.31 | 273 / 484 |
| chunks keep | 4 / 5 | 1,296 / 1,296 | 64,540 / 5,288 | 64,540 / 38,232 | 4044.7 / 4842.0 | 28.81 / 9.38 | 225 / 179 |
| chunks rotate | 6 / 7 | 1,296 / 1,296 | 66,088 / 62,544 | 66,088 / 104,328 | 5451.1 / 5154.1 | 19.28 / 10.72 | 337 / 299 |
| chunks rotate | 9 / 8 | 1,296 / 1,296 | 71,676 / 56,668 | 71,676 / 109,148 | 4162.0 / 5824.7 | 14.5 / 15.54 | 377 / 372 |
| chunks keep | 11 / 10 | 1,296 / 1,296 | 58,744 / 5,536 | 58,744 / 36,072 | 5359.2 / 5946.7 | 36.19 / 40.54 | 320 / 280 |
| fixed rotate | 13 / 12 | 1,296 / 1,296 | 63,780 / 56,508 | 63,780 / 98,680 | 6308.2 / 9037.7 | 58.07 / 22.2 | 330 / 512 |
| fixed keep | 15 / 14 | 1,296 / 1,296 | 61,480 / 6,068 | 61,480 / 39,704 | 7075.9 / 6732.8 | 51.34 / 18.33 | 343 / 304 |
| tiny | 0 / 1 | 144 / 144 | 4,988 / 5,028 | 4,988 / 5,028 | 835.1 / 1217.2 | 28.78 / 27.96 | 6 / 12 |
| tiny | 3 / 2 | 144 / 144 | 5,024 / 5,012 | 5,024 / 5,012 | 1025.8 / 2036.1 | 13.81 / 67.66 | 9 / 12 |
| reconnect | 0 / 1 | 960 / 960 | 4,836 / 4,832 | 4,836 / 4,832 | 267.1 / 404.1 | 18.45 / 41.29 | 21 / 30 |
| reconnect | 3 / 2 | 960 / 960 | 4,832 / 4,832 | 4,832 / 4,832 | 263.5 / 510.8 | 37.1 / 49.34 | 17 / 22 |
| mixed | 0 / 1 | 34,524 / 21,094 | 73,804 / 34,416 | 73,804 / 46,668 | 676.4 / 1197.3 | 39.38 / 54.77 | 1138 / 1565 |
| mixed | 3 / 2 | 21,515 / 24,784 | 70,956 / 25,976 | 71,428 / 49,908 | 1083.6 / 909.6 | 62.34 / 67.55 | 1253 / 1600 |

The targeted build used less server CPU per success in three of eight
long pairs and had a lower small GET p99 in six. Across the long runs
the ordinary and targeted servers consumed 56.36 and 62.95 CPU seconds
during active traffic. The driver used 19.33 and 18.22 CPU seconds and
waited for a CPU for 2.56 and 2.65 seconds. The sampler itself used
9.29 and 5.01 CPU seconds. Shared CPUs, different scheduling and
observation costs limit any speed comparison. All 192 long periods
returned 32 MiB of credit and settled at two sockets and 67 threads.
The longest gap between busy samples was 194 ms on long runs and
297 ms on short workloads.

Both tiny pairs and both reconnect pairs took more CPU per success on
the experimental build even though the policy should never fire.
Both builds missed growth in both tiny starts. All four reconnect
starts passed. The targeted mixed starts avoided both ordinary peak
misses, but one missed growth and their completion counts moved in
opposite directions. Both measurement commands exited 1.

**Next experiment.** Hold upload connection replacement fixed. In a
separate diagnostic, record the number of workers still in cleanup
when the next wave starts and how long until a free slot can accept
work. Compare with the same workers recording retirement alone.
Keep the clocks and connection identities for every steady GET so an
interrupted attempt can be distinguished from a late send. No
measurement here establishes that overlapping cleanup caused the peak.

## Why target the connection?

[Unconditional cleanup](../#decision) ran even on clients making a
single small GET. It cost more server CPU per success on both reconnect
runs and exceeded the peak budget twice on mixed traffic. A short
chunked upload can reserve all 4 MiB of a request's allowance. Using
that grant as a proxy for memory use would charge even a one-byte
upload for cleanup.

The [experimental patch](targeted.patch) records whether a buffered
request reached the handler with exactly the configured, nonzero body
limit. Later calls on the same connection cannot erase this flag. On
normal retirement the worker returns its slot and address lease and
drops the listener locks. A worker with the flag set then calls
[`release_kept`](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/library/std/src/alloc.rt#L11-L19)
once before accepting again. The allocator can release unused local
pages and shared blocks. A free slot can still be waiting for a worker.
With reuse, eight upload connections per period reach the limit.
With rotation, 24 do. That predicts 96 versus 288 calls in 12 periods
if every connection retires normally. We counted calls only in the
diagnostic build. The patch requires no new public API.

[nginx and Go](../#should-a-worker-release-unused-pages-when-a-connection-ends)
illustrate why the end of a connection is a useful boundary. nginx
destroys a connection pool. Go can keep detached buffers for reuse.
That source comparison informed the timing of this experiment. We
did not measure either server here.

### What did we prove?

[Retire.lean](Retire.lean) proves that the flag yields one call exactly
when some handler entry qualifies, and that total calls equal qualifying
connections for any finite sequence. Four examples distinguish charging
per request, keeping only the last request, carrying a flag into the
next connection and looking only at credit. This assumes the list
faithfully describes handler entries and each connection retires
normally. It leaves compiled event delivery, worker scheduling, allocator
behavior and memory bounds open.

A [separate native diagnostic](events.patch) flushed a line after each
call. [Nine fresh processes](events.csv) covered 11 sockets. Fixed and
chunked uploads of one byte and of 4 MiB minus one triggered no calls.
Two full bodies on one connection triggered one call. Two connections
with one full body each triggered two. Every socket served a marker and
a credit query before the client sent EOF. The pipe was quiet at that
check. The observations cannot identify the exact instant of cleanup.
The timed builds contain no event printing.

### How did we measure?

Each long start has 12 periods. In each period eight clients fill the
32 MiB budget with 4 MiB uploads, 20 other clients complete a small GET,
then each uploader finishes the POST and completes a successor GET. Repeat three times within
the period. The upload connections either persist through all three
waves or are replaced between waves. All workload clients disconnect before
each quiet reading. The driver allows at least two seconds to settle. We reverse both workload and build order on the
repeat. Use [attempts](attempts.csv), [periods](samples.csv) and
[waves](waves.csv) together.

* Cold growth compares the maximum of periods 2 and 3 to period 1.
  Full growth compares the maximum of periods 7–12 to periods 1–6.
  Both must stay within 10%. [Lean](../long_run/Recovery.lean) and
  [replay](replay.py) recompute those comparisons from the readings.
* The peak must stay within startup plus 64 MiB. Check process status,
  in-flight sampling, waves and quiet rollups. RSS includes allocator
  storage, live objects, code and stacks. It cannot measure bytes
  allocated per request. Sampling can miss transient peaks.
* The slowest small GET must finish within two seconds. Each steady
  client must progress. Each long period has 60 timed small GETs,
  so its p99 is the maximum. We report the worst period p99. Server CPU per checked success
  includes startup, rejected work, probes, quiet time and shutdown.
  Driver CPU and runnable time waiting for a CPU cover active work.
  These counters cannot attribute delay to an individual request.

The [short trials](extra/attempts.csv) use three periods of one-byte
chunked uploads with short replies or 320 fresh-connection GETs per
period. Neither triggers the policy. The tiny workload deliberately
checks eight refusals per period. The [mixed workload](../../../#workload)
runs two five-second periods per start. Its request count varies.
[Short samples](extra/samples.csv) retain the original growth,
in-flight peak and progress checks.

### What happened before the complete comparison?

The first ordinary fixed-length start exited 1. Its
[two completed periods](interrupted/samples.csv) served 216 counted
responses. The [seventh wave](interrupted/waves.csv) also completed.
In wave eight a steady GET saw EOF before receiving any response
header bytes. There was no completed start record. The client trace
does not establish why the connection closed. We kept the incomplete
observations separate and restarted the schedule with identical native
binaries and limits. No retry counts as evidence that the interrupted
run passed.

## Reproduce on Linux

Run from the repository root with the [pinned tools](../../../../../docs/guide.md#toolchains).
Replay validates the records, including misses. The two measurement
commands exit 1 on a missed target. Keep both exit codes and inspect
partial CSVs if the schedule stops early.

```sh
dir=bench/soak/rattle/worker_recovery/targeted
pkg=bench.soak.rattle.worker_recovery.targeted
lean -DwarningAsError=true "$dir/Retire.lean"
python -B -m "$pkg.events" --check "$dir/events.csv"
python -B -m "$pkg.replay" "$dir" --lean
python -B -m unittest "$pkg.test_events" "$pkg.test_replay"
python -B -m "$pkg.chart" "$dir" | cmp - "$dir/quiet.svg"
```

Use three new worktrees and a new output directory for live runs.

```sh
for build in ordinary targeted diagnostic
do
  git worktree add --detach "../recovery-$build" b2ee1d8d
done
git -C ../recovery-targeted apply "$PWD/$dir/targeted.patch"
git -C ../recovery-diagnostic apply "$PWD/$dir/targeted.patch"
git -C ../recovery-diagnostic apply "$PWD/$dir/events.patch"
for build in ordinary targeted diagnostic
do
  (cd "../recovery-$build/src/rattle" && bazel build --lockfile_mode=error :soak)
done
a=../recovery-ordinary/src/rattle/bazel-bin/soak
b=../recovery-targeted/src/rattle/bazel-bin/soak
diag=../recovery-diagnostic/src/rattle/bazel-bin/soak
out=../recovery-records
python -B -m bench.soak.rattle.worker_recovery.fixed_length.routes "$a" "$b"
python -B -m bench.soak.rattle.worker_recovery.resident.checksum "$a" "$b"
python -B -m "$pkg.events" "$diag" > "${out}-events.csv"
python -B -m "$pkg.events" --check "${out}-events.csv"
long=0
short=0
python -B -m "$pkg.measure" "$a" "$b" "$out" || long=$?
python -B -m "$pkg.measure" "$a" "$b" "$out/extra" --extra || short=$?
python -B -m "$pkg.replay" "$out" --lean
test "$long" = 0 && test "$short" = 0
```

The measured native builds used the audited Bazel action graph at
[b2ee1d8d](https://github.com/davidfowl/wirelab/commit/b2ee1d8d)
on memory-backed storage with the pinned compiler, a cached standard
library and eight shared unchanged components. All three executables
matched their verdicts. Both timed builds passed delayed uploads and
17 uploads with 17 successors on a single connection. The host denied
network namespace creation. Trials ran serially on temporary loopback
ports on shared Linux with a four-CPU quota. This leaves clean
independent rebuilds and separate-host load qualification open.
