[HTTP/1.1](../README.md) / [Performance experiments](README.md)

# CPU and memory per HTTP/1.1 server

How much work does each server do to send the same small response? We ran the [seven comparison applications](../comparison/boundary) one at a time. Each served a persistent connection with one request outstanding. The client waited for a complete, validated response before sending the next request.

[New seven-server run after changing field normalization](csharp/fields#how-do-the-seven-servers-compare-now) · [Paired allocation and CPU measurements](csharp/fields)

## Seven servers

5 trials per server, 2,048 warmup and 8,192 measured requests per trial. Each column gives the median across trials. Brackets show the full CPU range.

| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kestrel | 582.1 [488.6–693.1] | 125.7 | 47.43 | 65.06 | 69.76 | 2,116 | 252.8 | 3,374.0 |
| Go | 291.6 [135.4–421.8] | 85.1 | 6.19 | 11.35 | 12.57 | 2,920 | 137.6 | 3,862.7 |
| Node | 97.3 [93.7–212.4] | 73.9 | 38.33 | 50.79 | 52.66 | 7,519 | 67.3 | 1,213.4 |
| nginx | 19.7 [15.0–32.4] | 32.2 | 1.96 | 1.96 | 1.96 | 16,339 | 42.1 | 332.7 |
| C# | 362.6 [287.2–543.8] | 120.8 | 27.27 | 42.56 | 52.93 | 3,230 | 169.5 | 2,772.2 |
| Blood | 25.9 [20.9–39.8] | 39.8 | 1.04 | 1.05 | 1.05 | 14,669 | 42.1 | 473.8 |
| Rattle | 27.9 [20.1–40.2] | 35.6 | 0.42 | 0.44 | 0.44 | 11,709 | 42.1 | 371.1 |

[All 35 trials](library.csv) cover **286,720 measured responses**. Blood and Rattle have overlapping CPU ranges. C# spends considerably more CPU per response on this workload. Before attributing that difference to parsing, we need to separate runtime work, allocations, handler execution and socket I/O.

The [follow-up C# experiment](csharp) measures managed allocations and compares two versions of the line reader on the same host.

## Does more warmup matter?

We repeated the library runs with eight times as many warmup requests. Everything else in the workload stayed the same.

3 trials per server, 16,384 warmup and 8,192 measured requests per trial. Each column gives the median across trials. Brackets show the full CPU range.

| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C# | 229.5 [121.4–377.5] | 98.1 | 27.37 | 65.32 | 65.45 | 3,815 | 128.7 | 2,022.4 |
| Blood | 21.4 [20.0–26.7] | 41.3 | 1.04 | 1.05 | 1.05 | 19,662 | 41.2 | 185.2 |
| Rattle | 19.2 [18.8–30.4] | 39.4 | 0.43 | 0.45 | 0.45 | 20,495 | 41.4 | 174.8 |

[The longer runs](warm.csv) changed the C# median substantially. Its median peak grew by about 12.5 MiB while CPU per request fell by about 37%. Runtime initialization, memory retention and shared-host scheduling can all affect this comparison. The measurements alone cannot identify a cause or establish a leak. For both warmups the CPU ranges of Rattle and Blood overlap, and their order changes.

## A delay in the Rattle library

The [standalone fixture](../src/rattle/src/fixture_server.rs) already enabled `TCP_NODELAY`. The [application library](../src/rattle/src/lib.rs) issued separate short writes for headers and content with the default socket policy. A pending acknowledgment can delay the second write. We alternated the [baseline](https://github.com/davidfowl/wirelab/commit/a04a8a2) and a build that enabled `TCP_NODELAY` on each accepted connection. Parsing, limits, deadlines, handler and response checks were identical.

4 trials per server, 64 warmup and 128 measured requests per trial. Each column gives the median across trials. Brackets show the full CPU range.

| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| before | 130.7 [102.5–159.8] | 0.3 | 0.42 | 0.44 | 0.44 | 23 | 44,005.3 | 52,355.2 |
| Rattle | 32.0 [23.6–127.6] | 33.0 | 0.42 | 0.44 | 0.44 | 10,780 | 50.4 | 685.4 |

[Four pairs](nodelay.csv) showed a drop in median latency from **44 ms to 50 µs**. The old process spent most of its time waiting. CPU utilization went up when the server completed more requests per second. CPU time per completed request went down. The result is consistent with delayed acknowledgments. We did not capture packets. More frequent small packets may cost more on a real network.

## What the numbers count

- **CPU** is Linux process CPU time across all server threads during the measured requests, including system time. The driver reads the process clock from outside the server. It excludes the client, startup and warmup. Dividing by requests gives µs/req. Dividing by elapsed time gives utilization relative to a single logical CPU. Parallel work can exceed 100%. nginx runs with the master disabled so there is one serving process.
- **Memory** is resident set size (RSS) for the whole process, including shared pages and any runtime. Idle is just after a readiness connection. Warm is after the warmup. The CSV also records the final RSS. We read these from Linux `smaps_rollup` in KiB. Peak is the largest of those observations and the kernel's approximate process high-water mark (`VmHWM`), which includes startup. RSS cannot tell us the number of allocated bytes per request.
- **Latency** covers the loopback round trip and client validation. Every 64th request asks for close and waits for EOF. The first request on each connection includes connect time. Percentiles are nearest ranks within a trial. Throughput counts successful requests divided by elapsed wall time. The client slows down when the server slows down, so these numbers cannot establish capacity under load.
- **Correctness** uses `GET /control/links` from the [field order experiment](../comparison/boundary#what-happens-to-spaces-and-repeated-fields). Every response must have status 200, a current Date with a one-second cache allowance, two ordered Link values including a quoted comma, the expected X-Label, a single length of three, no transfer coding and exactly `abc` as content. The driver checks the close decision and requires the libraries to preserve the original field lines. A failed check stops the run.
- **Environment** was shared Linux 6.18.64 on AMD EPYC 9V74 with five visible CPUs and a four-CPU quota. CPython 3.12.14 drove .NET and ASP.NET Core 11.0.1 Release, Blood 0.0.19 (`5e13f0cd`), native Rattle (`3237c1496`), Go 1.27.5, Node 24.22.3 and nginx 1.31.12. We replayed Rattle's Bazel build actions with cached dependencies and compared the executables with their verdicts. The fixtures differ in routing, default headers and concurrency. There was no TLS, large upload, pipelined load or connection pressure. See [what would support a speed claim](README.md#what-would-support-a-speed-claim).

## Reproduce

On Linux, [build and check the seven applications](../comparison/boundary#reproduce-the-run). Keep the same shell and run from the project root. The [driver](library.py) starts a fresh server for every trial and rotates the starting order. Omit both external paths to run the three libraries alone.

```sh
python -m unittest bench.test_library
python -m bench.library --go-origin "$out/origin" --nginx "$out/nginx/objs/nginx" > "$out/library.csv"
python -m bench.library --trials 3 --warmup 256 > "$out/warm.csv"
python -m bench.report "$out/library.csv"
python -m bench.report "$out/warm.csv"
```

For the socket experiment, build the baseline in a disposable directory with the same toolchain. Keep the current store in place.

```sh
tmp=$(mktemp -d)
mkdir "$tmp/repo"
ln -s "$(realpath ../.tools)" "$tmp/.tools"
git archive a04a8a2 src/rattle | tar -x -C "$tmp/repo"
module="$tmp/repo/src/rattle"
(cd "$module" && bazel --output_user_root="$tmp/bazel" --batch build :store)
python -m bench.library --before "$module/bazel-bin/store" --trials 4 --rounds 2 --warmup 1 > "$out/pair.csv"
python -m bench.report "$out/pair.csv"
```
