[Performance experiments](../README.md) / Native Rattle

# How many sends does a chunk take?

See the [1,000-request check](writer_reuse/) for worker availability while another client stops reading.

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

The [first version](https://github.com/davidfowl/wirelab/tree/f90ab5b/src/rattle) also used a vector for the empty fixed response. The [first trace](first-calls.csv) showed it replaced one ordinary send with one sendmsg call. The [current trace](calls.csv) confirms the ordinary send is back. Across ten connections per mode the fixed-length control used 40 sends on both builds. Each chunked mode fell from 90 to 50. These Linux traces used strace separately from the timed runs. A scalar transport or short write can require more calls.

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

Start with the [native toolchain](../../src/rattle/README.md). Build the earlier checkout at [083f408](https://github.com/davidfowl/wirelab/tree/083f408/src/rattle) and the current checkout separately. Build target `:handler_checks` in each. Preserve both the executable and its adjacent `.verdict` file. For the first experiment use [f90ab5b](https://github.com/davidfowl/wirelab/tree/f90ab5b/src/rattle) as the later checkout. The driver requires byte equality with each verdict.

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

## Does supporting buffered transports add a syscall to each TCP response?

The [server flushes](../../spec/HANDOFF.md#can-both-peers-wait-after-the-server-writes-100) after 100 Continue and every complete response. A buffered transport usually needs to set the remaining timeout before releasing its buffer. Rattle's [plain TCP implementation](../../src/rattle/src/server_handoff.rs) has no such buffer. Its flush returns immediately and leaves the socket timeout alone.

The [Linux trace](flush-calls.csv) counted the same calls on both builds. Across ten two-response connections per mode, fixed responses used 40 sends and 40 send timeout settings. Both chunked modes used 50 sends and 50 settings. This comparison covers direct TCP. A custom transport can perform additional work on flush.

The [timed runs](flush.csv) use the same two-response workload as above. Eight paired launches per mode alternate order on CPUs 3 and 4. Each process handles 256 warm-up connections followed by 1,024 measured connections. RSS is measured at the end of each run. The change column is the median of the eight paired differences in server CPU time.

| Mode | Median CPU µs/connection before → after | Paired change µs | Median end RSS KiB before → after |
|---|---:|---:|---:|
| Fixed length | 103.79 → 108.83 | +4.61 | 2,100 → 2,104 |
| Chunked | 89.67 → 89.81 | +7.33 | 2,130 → 2,094 |
| Chunked with trailers | 105.96 → 125.49 | −1.15 | 2,162 → 2,124 |

A [longer repeat](flush-repeat.csv) increased the measured connections per process to 4,096. Median paired CPU changes were −1.66, −19.61 and −18.72 µs respectively. Fixed and chunked switched direction. For trailers the paired differences spanned −93 to +37 µs on the repeat. The two runs do not establish a consistent CPU advantage. Median end RSS moved by at most 38 KiB in either run. This measures process residency, including shared pages, on a short workload.

For both builds, use the test application at [63c8875](https://github.com/davidfowl/wirelab/commit/63c8875). For the baseline, restore only `src/rattle/src/lib.rs` and `src/rattle/src/server_handoff.rs` from [05a77b4](https://github.com/davidfowl/wirelab/commit/05a77b4) in a separate checkout. Build `:handler_checks` in each. The traces record both binary hashes. The measured binaries came from replaying the native Bazel actions with cached dependencies. Each matched its adjacent verdict.

With `before` pointing to the baseline executable, run from the changed checkout after sourcing `env.sh`.

```sh
python -m bench.rattle.calls "$before" > /tmp/flush-calls.csv
taskset -c 3,4 python -m bench.streaming --rattle-before "$before" \
    --trials 8 --warmup 256 --pairs 1024 > /tmp/flush.csv
```

For the longer repeat, use `--pairs 4096` and a separate output file.

# What does a duplex reply cost?

The [driver](duplex.py) starts the native [test host](../../src/rattle/checks/duplex.rs) and sends small POSTs on fresh connections. Each client waits for the first echoed byte before it sends the second. Then one client uploads 16 MiB and reads the echo at the same time.

```sh
python -m bench.rattle.duplex
```

| [Four fresh processes](duplex.csv), 128 measured POSTs each | Median | Range |
| --- | ---: | ---: |
| Server CPU per POST, µs | 35 | 23–37 |
| Server CPU for the 16 MiB echo, ms | 10.5 | 10–12 |
| Growth of peak resident memory during the echo, KiB | 0 | 0 |

The echo does not make the server hold the upload. Kernel socket memory is not counted. This ran on one machine with four CPUs while other builds ran, so the times are a record and not a comparison with the other servers.
