# Does native Rattle recover between bursts?

[Mixed workload](../README.md#workload) · [Adapter](../../../src/rattle/checks/soak.rs) · [Route checks](routes.py) · [Qualification issue](https://github.com/davidfowl/wirelab/issues/9)

The adapter uses the public buffered request API. By default, 64 workers share
32 MiB of request credit. A request can reserve at most 4 MiB. Header,
write and graceful drain deadlines are two seconds. The [body budget](../../../src/rattle/src/lib.rs)
starts at two seconds and earns a second per 64 KiB received.

A second socket checks the available credit while a chunked upload is
paused after Continue. The same client must finish that upload and reuse
the connection. EOF on the control pipe requests graceful shutdown.

## Can another client get a reply while a download stalls?

A `Response::stream` callback holds a worker until it returns. Six stalled
readers can occupy six workers in the [eight-worker experiment](../origin/retained/rattle-eight/).
The adapter now uses [`Response::pieces`](../../../src/rattle/src/lib.rs)
for `/bytes/`. It fills at most 16 KiB at a time. When the socket stalls,
the server can park the current piece against the pending response budget
and serve another client. The whole response still has one write deadline.

The [route check](routes.py) also starts a **one-worker** origin with
64 slots. The [portable test](../../../conformance/writer_pressure.py)
holds a 16 MiB download. It checks for queued bytes before and after a
second connection gets its reply within one second. On resume it verifies
every byte and the next pipelined reply. On expiry it checks the write
deadline, a partial body and no successor. Both cases require a fresh
successful GET and a clean stop.

## Reproduce on Linux

Use the pinned native Rattle compiler. From the repository root run

```sh
source env.sh
(cd src/rattle && bazel build --lockfile_mode=error :soak)
python -B -m unittest bench.soak.test_nightly bench.soak.rattle.test_adapter
python -B -m bench.soak.rattle.routes
python -B -m bench.soak.run --servers Rattle --periods 2 --seconds 5 --resources --csv rehearsal.csv
```

For the full regression on a dedicated runner use

```sh
python -B -m bench.soak.run --servers Rattle --periods 20 --seconds 30 --resources --csv full.csv
```

The driver checks the executable against the local verdict and prints its
SHA-256. Matching files alone cannot establish compiler provenance. Keep the
build record, CSV and exit status together. The final shutdown check runs
after the last row. The nightly C# and Blood jobs keep their existing CSV.

## What would fail?

* Check each steady or burst success against the exact query, bytes or
  checksum. A refusal is allowed only at upload admission. Small GETs
  must complete within two seconds.
* Require every steady client to finish at least one checked success per
  period. With `--resources`, `steady_min` and `steady_max` exclude burst
  uploads and refusals. Clients can reconnect. Even a passing minimum
  could hide one long stall or the loss of an individual connection.
* Require all 32 MiB back after every period. Compare quiet socket and
  thread counts with the first quiet sample. Allow no increase. Compare
  maximum quiet RSS across the two halves and allow at most 10% growth.
  Peak RSS must stay within initial RSS plus 512 KiB per worker plus the
  shared body budget. RSS includes allocator retention.
* Require a clean exit and the drain marker. Read `active_ns` as elapsed
  time through completion of the last wave, including slow peer cleanup.
  Server and driver CPU nanoseconds sum their respective process threads
  over that interval. These clocks exclude the separate quiet checks.

## First rehearsal failed both memory limits

[Raw periods](rehearsal.csv) · [Driver and adapter at 15dee6a](https://github.com/davidfowl/wirelab/tree/15dee6a/bench/soak) · [Limits declared in #250](https://github.com/davidfowl/wirelab/issues/250)

One process, two five-second arrival windows, no discarded warmup. The
driver exited 1. The route check and graceful stop passed. The slowest
small GET was 1,690.9 ms. All 80 refusals were at upload admission.

| Observation | First period | Second period |
| --- | ---: | ---: |
| Checked successes | 3,291 | 6,235 |
| Reply errors | 0 | 0 |
| Checked successes per steady client, min to max | 153–174 | 284–340 |
| Small GET p99 | 559.04 ms | 184.42 ms |
| Active wall time | 7.31 s | 7.77 s |
| Server CPU time | 7.31 s | 6.90 s |
| Driver CPU time | 4.84 s | 5.16 s |
| Free upload credit | 32 MiB | 32 MiB |
| Quiet sockets / threads | 2 / 67 | 2 / 67 |
| Quiet RSS | 53,732 KiB | 73,640 KiB |
| Peak RSS to date | 53,732 KiB | 73,640 KiB |

**Peak RSS exceeded the 67,076 KiB plan by 6,564 KiB. Quiet RSS grew
37.1% against a 10% limit.** Recovery of admission credit tells us what
the next caller can reserve. It says nothing about which pages the process
still holds. The second period did more work. These two samples cannot
separate warmup, allocator retention and live objects.

The server and driver shared a Linux host with a four-CPU quota. This
is a short diagnostic on loopback. It cannot show sustained progress,
verify the exact deadline for each stalled peer or rank implementations.

The library sources were at 170cfff. We executed the Bazel compiler actions
in memory-backed directories with the pinned Rattle compiler
`3237c1496bb7566637d2bacf51c67d8c984d4e56`, cached standard library and
the checked baseline library from [the admission run](../../../tests/server/admission/short_chunks/).
We compared the library and proof sources before reuse and ran the adapter's
bodies, theorem, verdict and publish steps. Executable and verdict SHA-256
were both `da9dd33f2d9efbe1e9540f564151b815f11850e6bb69d03a9ad776623eba1b24`.
