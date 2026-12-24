[Performance experiments](../README.md) / Native Rattle

# How many sends does a chunk take?

A producer supplied one byte, an empty write, then two bytes. The [driver](../streaming.py) checked the framing, payload, a second response on the same connection and EOF. In the chunked cases the server sent the same bytes with **five sends per connection instead of nine**. It also set the socket send timeout five times instead of nine.

## Where the four sends went

Each nonempty chunk used to require one write for its size line, one for its bytes and one for CRLF. [The new writer](../../src/rattle/src/lib.rs) puts the size on the stack and passes all three slices to the transport at once. The empty application write still produces nothing. The server sends the last chunk only after the application has finished successfully.

| Output for one connection | Earlier sends | Current sends |
| --- | ---: | ---: |
| Response head | 1 | 1 |
| First data chunk | 3 | 1 |
| Second data chunk | 3 | 1 |
| Last chunk and any trailers | 1 | 1 |
| Empty fixed response to the next GET | 1 | 1 |

The [first version](https://github.com/davidfowl/http11/tree/f90ab5b/src/rattle) also used a vector for the empty fixed response. The [first trace](first-calls.csv) showed it replaced one ordinary send with one sendmsg call. The [current trace](calls.csv) confirms the ordinary send is back. Across ten connections per mode the fixed-length control used 40 sends on both builds. Each chunked mode fell from 90 to 50. These Linux traces used strace separately from the timed runs. A scalar transport or short write can require more calls.

See the [cursor proof and counterexample](../../spec/OUTBOUND.md#when-is-the-last-slice-finished) for the distinction between delivering the right bytes and knowing the vector has drained. The [transport tests](../../src/rattle/checks/server_handoff.rs) force short writes across both boundaries and exercise a late final return even when the producer swallows the failure.

## What did it cost?

Each measured connection carried two responses. The process CPU clock includes accept, parsing, writing and cleanup on all server threads. End RSS includes shared pages. The median CPU change is computed within each pair of launches. A negative value means less server CPU. Timed processes run one at a time. The driver and server shared CPUs 3 and 4 on a Linux host with a four-CPU quota.

The [longer repeat](repeat.csv) alternated launch order for eight pairs per mode. Each of 48 fresh processes handled 256 warm-up connections and 1,024 measured connections. Each row summarizes 16,384 measured connections. The earlier library used three scalar writes per chunk. The current library gathers the slices and bypasses gathering when only the head remains.

| Mode | Median CPU µs/connection | Median paired CPU change µs | Lower CPU | Connections/s | Median end RSS KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fixed length | 61.86 → 59.14 | +0.13 | 4/8 | 6,542 → 6,758 | 1,824 → 1,832 |
| Chunked | 89.42 → 70.80 | −11.63 | 7/8 | 5,400 → 5,902 | 1,790 → 1,916 |
| Chunked with trailers | 96.04 → 74.56 | −12.37 | 6/8 | 4,861 → 5,396 | 1,858 → 1,896 |

**CPU fell in 13 of 16 chunked pairs.** The fixed-length control split evenly. Median final RSS was higher in all three modes, by up to 126 KiB. This workload includes a new TCP connection per exchange and a small test application. It cannot establish peak throughput, performance on long-lived connections, or the cost of a suspended worker.

Two shorter comparisons used six pairs per mode with 128 warm-up and 512 measured connections per process. The [initial vector build](first.csv) used more CPU on five of six fixed pairs. That prompted the empty response change. The [revised build](final.csv) used more CPU in two of six fixed pairs. Both runs compare to the same scalar baseline. The second shared a CPU quota with proof jobs. We waited for them to finish before the longer repeat. The timing data cannot isolate the cost of the empty response change. The system call traces establish which path it took.

## Reproduce on Linux

Start with the [native toolchain](../../src/rattle/README.md). Build the earlier checkout at [083f408](https://github.com/davidfowl/http11/tree/083f408/src/rattle) and the current checkout separately. Build target `:handler_checks` in each. Preserve both the executable and its adjacent `.verdict` file. For the first experiment use [f90ab5b](https://github.com/davidfowl/http11/tree/f90ab5b/src/rattle) as the later checkout. The driver requires byte equality with each verdict.

From the later repository root, with `before` set to the earlier absolute path ending in `bazel-bin/handler_checks`, run the following. The tracing command requires strace. Substitute two available CPUs if needed.

```sh
src/rattle/bazel-bin/handler_checks --server-write-budget
python -m tests.library.response_trailers rattle
python -m bench.rattle.calls "$before" > /tmp/calls.csv
taskset -c 3,4 python -m bench.streaming --rattle-before "$before" \
    --trials 6 --warmup 128 --pairs 512 > /tmp/short.csv
taskset -c 3,4 python -m bench.streaming --rattle-before "$before" \
    --trials 8 --warmup 256 --pairs 1024 > /tmp/repeat.csv
```

The first revision predates the tracing script. To repeat that trace use `--after` with the absolute path to that binary from the current checkout. The [trace CSV](calls.csv) includes the measured executable hashes. We replayed native Rattle compiler actions with cached dependencies. A clean, independent release build remains open.
