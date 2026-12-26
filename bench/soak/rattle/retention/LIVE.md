# How many decoded bytes are still in use?

[Earlier fixed work](README.md) · [Native diagnostic patch](live.patch) · [Driver](live.py) · [Measurements](live.csv)

The [original no-trim runs](fixed.csv) remain the baseline. This experiment
changes timing and adds traffic. It tests a possible explanation for
the [quiet memory misses](https://github.com/davidfowl/wirelab/issues/254).

1. Give eight fixed uploads 4 MiB each. Before sending content, require
   zero available credit and zero body bytes held by handlers. Require
   eight further one-byte attempts to receive an empty 503 and EOF.
2. Send the uploads alongside 20 clients checking an echo and a 1 MB
   download each. Each upload handler adds its decoded length to a
   counter and waits. The driver must see 32 MiB held and zero credit
   before joining the barrier. Each handler then reads the body to
   compute its checksum, drops the request and subtracts the length.
   Require all replies and zero held bytes. This counts payload available
   to handlers. Spare vector capacity, partial reads and parser storage
   are outside the counter.
3. After recovery measure RSS. Occupy 64 slots with a second barrier.
   No worker can complete a request until 64 have arrived. Ask zero,
   one or 64 participants to release unused allocator memory and require
   the matching path echoed on every reply. Measure process CPU during
   this step, sample RSS immediately, then check quiet credit, sockets,
   threads and RSS again. The [graceful listener](../../../../src/rattle/src/shutdown.rs)
   starts 65 workers. One worker may sit out. Worker identity can change
   between rounds.
4. Rotate the three treatments over nine fresh processes, each serving
   three rounds. Application work is fixed. The number of counter polls
   can vary. Keep the original 10% quiet growth limit and initial RSS
   plus 64 MiB peak limit. Count any miss, including on the first start.

## Results

All 27 rounds reached 32 MiB in live handler bodies, then zero. Each
round finished 48 checked successes and eight expected refusals. All
32 MiB of credit returned. Both quiet samples had two sockets and 67
threads. No process exceeded the peak plan. The experiment exited 1
because six starts failed quiet growth.

| Workers asked to release memory | Third quiet RSS across three starts | Starts above 10% growth | Median sweep CPU |
| ---: | ---: | ---: | ---: |
| 0 | 50,700–55,612 KiB | 3/3 | 60.6 ms |
| 1 | 10,152–10,696 KiB | 3/3 | 38.4 ms |
| 64 | 5,744–5,760 KiB | 0/3 | 96.5 ms |

When 64 workers participated, quiet RSS still rose by 8.1–8.3%.
The difference supports worker-local allocator retention as a contributor.
The observations cannot identify each retained allocation, show a plateau
or exclude another source of growth. The sweep clock includes serving 64
requests on shared hardware. It does not isolate allocator cost. Forcing
64 workers to pause together is unsuitable for normal request processing.
Keep the original server unmodified and its failed measurements visible.

## Reproduce

Use a disposable checkout at [1d859ce](https://github.com/davidfowl/wirelab/commit/1d859ce)
beside the pinned toolchain. Only the test adapter changes. The two
barriers require the matching driver. It enforces a 15-second watchdog
on the application wave and on the worker rendezvous. Do not deploy
this diagnostic adapter.

```sh
source env.sh
git apply bench/soak/rattle/retention/live.patch
(cd src/rattle && bazel build --lockfile_mode=error :soak)
python -B -m bench.soak.rattle.retention.live observations.csv
```

We used the [same compiler and standard library cache](../README.md)
as the earlier experiment, audited the Bazel graph, rebuilt the eight
components and HTTP library and ran the adapter compiler actions in
memory-backed storage. The published executable matched the verdict
with SHA-256 `91b716a5cc7be65ace374f2c5092b2d167d1fd08ce06835b93024044b1c3c034`.
The library sources matched 9d8db64. Later header selection changes
are outside this measurement.
