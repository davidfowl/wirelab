# Should a worker release unused pages when a connection ends?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Diagnostic](../retention/LIVE.md) · [Candidate patch](retire.patch) · [Driver](compare.py)

For the later idle cleanup experiment, [follow one GET from scheduling
to its verified reply](progress/). The driver can move a long wait
inside the GET timer by changing which client writes first. The
[separate process control](progress/#do-gets-run-under-the-same-load-in-separate-processes)
checks which uploads are still incomplete during each GET.

A request can return all of its upload credit while its worker still
holds allocator pages. The previous experiment paused 64 handlers at
a barrier. Here each worker acts independently. We use the ordinary
soak application and change only the graceful listener in a separate
build. After an admitted connection ends, the worker returns its slot
and address lease, drops the listener locks, then calls
[`release_kept`](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/library/std/src/alloc.rt#L11-L19)
before accepting again. The call can also release shared large blocks.
A free slot does not guarantee an immediately available worker.

[nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L4115-L4121)
closes the socket and [destroys the connection pool](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_palloc.c#L83-L95).
[Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1874-L1895)
detaches its buffers and [keeps eligible ones for reuse](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L995-L1017).
We reviewed their sources. Neither policy promises an RSS reduction.
We use the connection boundary to preserve request ordering and avoid
running cleanup between requests on the same socket.

## Decision

**Reject unconditional cleanup on connection close.** All 28 periods
returned 32 MiB of credit with two sockets and 67 threads at each quiet
sample. No checked response was wrong. The candidate reduced quiet RSS
and still exceeded the peak plan in both mixed runs. One small GET took
2,325.15 ms. The baseline also missed memory targets. Neither qualifies.

The pairs below follow trial order within each build. The baseline ran
first and last. CPU includes the whole server process. Values in the
p99 column are the worst small GET p99 among periods of each run.

| Work | Build | Successes | CPU µs / success | p99 ms | Peak KiB | Final quiet KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Mixed | Baseline | 11,189 / 16,471 | 1,426 / 1,602 | 259 / 102 | 56,380 / 80,072 | 56,380 / 80,072 |
| Mixed | Candidate | 8,537 / 10,881 | 2,231 / 1,730 | 546 / 446 | 120,888 / 139,220 | 4,812 / 4,812 |
| Fixed | Baseline | 144 / 144 | 15,197 / 12,427 | 210 / 166 | 40,516 / 46,928 | 40,516 / 46,928 |
| Fixed | Candidate | 144 / 144 | 21,377 / 15,628 | 307 / 184 | 30,044 / 30,672 | 2,952 / 2,904 |
| Reuse | Baseline | 320 / 320 | 440 / 476 | 33.1 / 12.7 | 2,944 / 2,940 | 2,944 / 2,940 |
| Reuse | Candidate | 320 / 320 | 390 / 454 | 5.5 / 6.1 | 2,060 / 2,056 | 1,816 / 1,864 |
| Reconnect | Baseline | 320 / 320 | 803 / 657 | 23.4 / 34.7 | 4,812 / 4,816 | 4,812 / 4,816 |
| Reconnect | Candidate | 320 / 320 | 1,098 / 1,656 | 23.7 / 31.7 | 27,140 / 25,148 | 2,300 / 2,296 |

The mixed baseline grew 10.3% and 20.5% while quiet. The candidate
grew at most 0.3% there. Against the 67,072 KiB peak allowance one
baseline and both candidate runs failed. Fixed rounds missed quiet growth
on both builds, including 32.5% and 21.2% growth from the candidate's
small initial samples. All eight small controls passed their checks.

The CPU cost of repeated reconnects rose in both pairs. Reconnect p99
changed direction. CPU on reused connections was lower through process
exit, but the direction varied during the active window. Scheduling noise
was substantial on this shared host. Peak observations do not tell us
whether the pages held live objects or unused storage, or what caused
the increase. The next comparison should track memory during the burst
and separate the cost of returning shared blocks from worker-local pages.

## What the clocks include

Each workload starts four processes in baseline, candidate, candidate,
baseline order. Both binaries must match distinct compiler verdicts
and pass the [route checks](../routes.py) first. There is no discarded
warmup. Each run keeps the [same recovery thresholds](../README.md).
No diagnostic barrier or explicit quiet-time trim is used.

* Mixed traffic uses two five-second arrival windows. Counts depend
  on scheduling and completed work. Refusals are separate from successes.
* Fixed work uses [three rounds](../retention/fixed.py) of 48 checked
  successes and eight required refusals. Each round checks 32 MiB of
  uploads plus 20 concurrent echoes and downloads.
* Two small controls each send 16 unique GETs per client from 20 clients.
  One keeps 20 connections and the other opens 320. One period each
  gives a quiet RSS sample but no growth verdict.

The active clocks cover traffic and the final wave. Server CPU through
exit also includes startup, queued cleanup, quiet probes and graceful
shutdown. The probes themselves close connections. Report CPU divided
by checked successes, including costs of all competing work. The p99
is for small GETs as observed by the driver, including connection setup
on a new socket. The worst period p99 is not a pooled percentile.

## Repeat on Linux

Use sibling worktrees beside the same pinned native toolchain. From the
WireLab root with the toolchain installed, choose unused paths for the
two checkouts and results.

```sh
source env.sh
git worktree add --detach ../recovery-original fa7e808
git worktree add --detach ../recovery-retire fa7e808
dir=bench/soak/rattle/worker_recovery
git -C ../recovery-retire apply "$dir/retire.patch"
(cd ../recovery-original/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../recovery-retire/src/rattle && bazel build --lockfile_mode=error :soak)
python -B tools/netns.py python -B -m bench.soak.rattle.worker_recovery.compare \
  ../recovery-original/src/rattle/bazel-bin/soak \
  ../recovery-retire/src/rattle/bazel-bin/soak ../recovery-results
python -B -m bench.soak.rattle.worker_recovery.report ../recovery-results
```

The comparison returns nonzero on a missed limit. Each completed period
is flushed to [samples.csv](samples.csv). [attempts.csv](attempts.csv)
includes binary SHA-256, process CPU and the number of missed checks
after shutdown. An incomplete series cannot pass replay. Keep the two
files together. Use the replay from the checkout containing this report.

The recorded Linux host had a four-CPU quota. It denied network namespace
creation. The driver used ephemeral loopback ports directly. Limited disk space
required memory-backed build directories. We audited the Bazel graph,
used compiler `3237c1496bb7566637d2bacf51c67d8c984d4e56` with cached
standard library outputs and built the eight unchanged components once.
We reran the HTTP library compiler actions and the adapter's bodies,
theorem, verdict and publish actions for each variant. The library
sources were at 8e8daed plus the patch only in the candidate. This
does not establish a clean bootstrap or qualify a deployment.

## What counts as a miss?

Each build must return all 32 MiB at every quiet sample and keep sockets
and threads at or below the first sample. The peak plan is initial RSS
plus 64 MiB. Compare the maximum quiet RSS in the second half with
the maximum in the first, allowing 10% growth. With three periods the
first sample alone sets the baseline. Small GETs have a two-second
limit. Check replies, per-client progress, counts, shutdown and process
exit. The [replay](report.py) verifies the schedule, relative build
identities and observable thresholds. It cannot authenticate a binary,
reconstruct missing HTTP exchanges or recover unrounded latencies.
