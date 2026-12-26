# Where did the memory go?

[Original rehearsal](../) · [Fixed workload](fixed.py) · [Investigation #254](https://github.com/davidfowl/wirelab/issues/254)

## Does the result depend on throughput?

Both [the original](../rehearsal.csv) and [the repeat](second.csv)
failed the 10% quiet RSS limit. Growth was 37.1% and 19.9%. Only the
original exceeded the peak plan. Both served more requests in the second
period. To remove this difference we changed the driver to finish a
fixed amount of work before each quiet sample.

Eight 4 MiB fixed uploads wait after Continue. A separate connection
must see zero free credit. Eight other requests each ask for one byte
and must get an empty 503 and EOF. Then the uploads complete alongside
20 clients each checking a unique echo and a 1,000,000-byte stream.
Check every upload length and checksum. The upload payload is 32 MiB
per round. The zero balance measures reservations before sending any
content. It cannot tell how many body bytes are simultaneously resident.

| Independent process | First quiet KiB | Second | Third | Growth |
| --- | ---: | ---: | ---: | ---: |
| 1 | 21,440 | 28,236 | 35,124 | 63.8% |
| 2 | 31,168 | 34,408 | 36,920 | 18.5% |
| 3 | 31,736 | 35,440 | 41,572 | 31.0% |

[All nine rounds](fixed.csv) returned every byte of credit with two
sockets and 67 threads at each quiet sample. All three starts failed
the growth limit. None exceeded the peak plan. Equal byte counts
do not force identical scheduling or worker selection. These rounds
omit the churn and slow readers of the mixed workload.

## How much was the allocator keeping?

The pinned [Rattle allocator](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/library/std/src/alloc.rt#L11-L19)
can return freed large blocks and unused memory from the calling thread
and ended threads. We measured RSS around the existing quiet request
to `/settle`. The original adapter does nothing there. A separate
diagnostic build calls `std::alloc::release_kept()` once on the worker
that serves that request. It cannot trim every other running worker.

[Six further starts](paired.csv) used original then diagnostic, diagnostic
then original, original then diagnostic. Each process ran three rounds.

| Change across one quiet request | Original | Diagnostic |
| --- | ---: | ---: |
| Samples showing a fall | 0 of 9 | 9 of 9 |
| Median fall | 0 KiB | 24,544 KiB |
| Range of falls | −52 to 0 KiB | 16,400 to 29,728 KiB |
| Third quiet RSS across starts | 38,468–41,564 KiB | 11,060–11,588 KiB |
| Starts exceeding 10% quiet growth | 3 of 3 | 3 of 3 |

A large part of the footprint is reclaimable. **All six starts still
failed the growth check.** We cannot attribute the remaining growth to
live objects, per-worker caches or stack pages from these measurements.
Server CPU during the nine active windows totaled 4.53 s for the original
and 6.10 s for the diagnostic build. That excludes the quiet request
itself. The host was shared and individual samples varied substantially.
We have no evidence to justify adding this call to the server.

The CSV preserves Linux VmHWM as `peak_kib`. In some diagnostic rows
the earlier VmRSS observation exceeded the later VmHWM reading. The
driver now checks the maximum of all observed values against the plan.
This does not change any reported verdict. Samples can miss short peaks.

## What if more workers release unused memory?

[The live-body experiment](LIVE.md) holds eight decoded requests at
once and compares zero, one and 64 participating workers. It separates
the payload measurement from the later drop in resident memory.

## Repeat

Use [the native build and route checks](../). The mixed repeat used
the same command as the first rehearsal. The original executable was
unchanged. The first fixed run used [6cedac6](https://github.com/davidfowl/wirelab/tree/6cedac6/bench/soak/rattle/retention).
The paired run adds the variant name and the sample before settlement.

```sh
python -B -m unittest bench.soak.rattle.retention.test_replay
python -B -m bench.soak.rattle.retention.fixed fixed.csv
```

For the diagnostic only, use a separate checkout beside the same toolchain.
In `src/rattle/checks/soak.rs` insert one line immediately after
`let path = request.path();` and build `:soak` there.

```rust
if path == "/settle" { std::alloc::release_kept(); }
```

From the original checkout point the driver to that separate executable.
It must have its matching `soak.verdict` alongside it.

```sh
python -B -m bench.soak.rattle.retention.fixed paired.csv \
  --diagnostic ../diagnostic/src/rattle/bazel-bin/soak
```

We reused the checked library and compiler from the original run, reran
the adapter compiler actions and compared each executable to its verdict.
The diagnostic SHA-256 was
`934788c36ad02381ab7de837eeeb06f0674172f2395d7dcd19226082f9a8ec77`.
Both fixed commands exited 1 on the recorded samples. The tests replay
those failures. They do not require a future live run to fail.
