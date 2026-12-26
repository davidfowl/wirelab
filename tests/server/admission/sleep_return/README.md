[Connection progress](../../../../spec/CONNECTIONS.md) / [#171](https://github.com/davidfowl/wirelab/issues/171) / [Receive timestamps](../receive_stamps)

# Where did the 30 ms sleep spend its time?

In the first two instrumented whole-GET captures, **520 of 530 sleep intervals of at least 100 ms crossed that threshold after the native marker**. Both instrumented requests that encountered EOF followed such intervals. A timestamp in C lets us separate the portion through the sleep call from time spent returning to the Python driver. It does not identify when the kernel made the thread runnable or when the server retired a connection.

## Follow the two losses

Client 72 in the [first capture](first.jsonl) lost follow-up 39. Client 116 in the [repeat](repeat.jsonl) lost follow-up 31. The table accounts for the time between the existing two Python timestamps, in milliseconds.

| Interval | Client 72 | Client 116 |
|---|---:|---:|
| Python sample to C entry | 0.002304 | 0.144888 |
| Requested wait | 30.000000 | 30.000000 |
| Deadline to native marker | 0.159532 | 9.821681 |
| Native marker to Python sample | 69.989471 | 95.145879 |
| **Total** | **100.151307** | **135.112448** |
| Previous verified reply to next attempt, including the sleep | 100.155533 | 135.114641 |

The [native function](helper.c) samples CLOCK_MONOTONIC, adds exactly 30,000,000 ns and calls clock_nanosleep with TIMER_ABSTIME. It retries EINTR at the same deadline. It samples the clock again after success. The [ctypes wrapper](native.py) releases the interpreter lock during the call. The final interval includes leaving C, scheduling, regaining the lock, converting the result and returning to the Python timestamp. These measurements cannot attribute that total to any one of those operations.

The [driver](run.py) builds a private copy of the original busy function in memory. It changes only the 30 ms pause and attaches the result after the second Python timestamp. The reference arm uses the original Python sleep. Both arms retain the [#165 receive stamps](../receive_stamps), one waiter after 200 ms, the process meter, 128 threads and the same .NET 11 application. Split requests put the next G on the preceding write. Every run verifies the initial reply and attempts up to 40 follow-ups per client. The first follow-up has no preceding sleep. The last sleep of a successful worker has no following attempt and is excluded from these counts.

## Which histories cross the threshold?

There are three exclusive ways a measured sleep can reach 100 ms. First test the elapsed time from C entry to the marker. Then include the time before C entry. Finally include the time after the marker. Equality counts at the first endpoint that reaches the threshold. This is a client-side diagnostic. The worker's 100 whole ticks start at a different event.

| Capture | Pattern | Measured sleeps | From C entry | Requires entry delay | Requires time after marker | Total ≥100 ms |
|---|---|---:|---:|---:|---:|---:|
| First | Whole | 19,967 | 7 | 2 | 216 | 225 |
| Repeat | Whole | 19,959 | 0 | 1 | 304 | 305 |
| First | Split | 19,968 | 0 | 0 | 341 | 341 |
| Repeat | Split | 19,968 | 0 | 3 | 421 | 424 |

[Lean](Return.lean) proves the decomposition for arbitrary ordered samples and checks both threshold equalities. Its counterexample places a marker at 30 or 150 ms with identical outer Python observations. [Replay](report.py) checks every timestamp in a raw run, including the otherwise excluded trailing sleep. It instantiates the theorem on the longest included sleep in each measured launch and on every measured loss with a preceding sleep. The proof assumes ordered and faithfully matched samples, a shared clock and the specified deadline. It does not verify the compiler, scheduler or FFI.

[Controlled changes](test_native.py) hold the call for another 120 ms immediately before or after the marker, check overlapping calls from two threads and wrap the syscall to interrupt twice before returning an error different from errno. [Trace tests](test_report.py) challenge the deadline, ordering, missing markers, mismatched failures, class counts and the exact threshold.

## Did the observation change the workload?

Each capture comprises four pairs per write pattern. Both sleep orders occur twice per pattern. Every launch uses a new process. Counts are sums. Rates and p99 values are medians of four launch values. Rates use verified incumbent replies per meter window including all intentional pauses. Split reply timing starts at the suffix. The application receives no private timing hooks in its request path.

| Capture | Pattern | Sleep | Verified | EOF | Unattempted | Replies/s | p99 sleep / reply ms | Client / server CPU ms | Allocated / peak RSS MB |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| First | Whole | Python | 20,582 | 25 | 385 | 3,279 | 130.05 / 43.02 | 807 / 568 | 6.27 / 43.62 |
| First | Whole | C | 20,990 | 1 | 1 | 3,414 | 108.39 / 18.08 | 775 / 494 | 6.32 / 43.72 |
| First | Split | Python | 20,992 | 0 | 0 | 3,577 | 92.36 / 9.04 | 694 / 437 | 7.40 / 44.73 |
| First | Split | C | 20,992 | 0 | 0 | 3,129 | 265.43 / 14.23 | 917 / 491 | 7.40 / 44.62 |
| Repeat | Whole | Python | 20,937 | 2 | 53 | 3,491 | 61.08 / 12.00 | 756 / 508 | 6.31 / 43.58 |
| Repeat | Whole | C | 20,982 | 1 | 9 | 3,159 | 116.16 / 20.52 | 888 / 548 | 6.31 / 43.67 |
| Repeat | Split | Python | 20,992 | 0 | 0 | 3,240 | 131.31 / 23.76 | 912 / 604 | 7.40 / 44.72 |
| Repeat | Split | C | 20,992 | 0 | 0 | 3,106 | 105.94 / 44.32 | 873 / 500 | 7.40 / 44.78 |

The original sleep arm has 27 losses without a native marker. They cannot be assigned to an interval above. All 32 waiters got replies in 449–1,733 ms. The separate one-second target for idle slots is unchanged. The custom call can alter scheduling. The rates moved in opposite directions across the two whole-GET comparisons and losses clustered in five launches. These results do not justify changing the server's idle floor or attributing earlier [#4](https://github.com/davidfowl/wirelab/issues/4) failures to the client.

CPU 2 ran the driver, CPU 4 the server. Both were shared with other work including compiler bootstrap. The cgroup recorded 15 and 26 throttles in repeat split launches 1 and 2 with the native helper. All other measured windows had zero. The [first](first.json) and [repeat](repeat.json) hashes for the application, HTTP library, helper and original driver match. Each capture compiled its own meter in a temporary directory. The meter hashes differ. Server allocations and CPU include observation costs, and peak RSS includes startup.

## Reproduce on Linux x86-64

At 1544938 with Python 3.12.14, SDK 11.0.101, Lean 4.19.0, a C11 compiler and GNU linker:

```sh
source env.sh
pkg=tests.server.admission.sleep_return
python -m unittest "$pkg.test_native" "$pkg.test_report"
python -m "$pkg.summary"
dotnet build examples/csharp -c Release
work=$(mktemp -d)
python tools/netns.py python -m "$pkg.run" --keep "$work/pairs" --cpus 2 4
python -m "$pkg.run" --replay "$work/pairs" > "$work/result.jsonl"
```

Choose distinct CPUs in the allowed affinity mask. If namespaces are unavailable, coordinate exclusive use of port 18096 and omit the launcher. Keep a fresh directory per capture. Raw replay reports losses with exit 1. All three saved histories have losses. [Summary validation](summary.py) checks the retained examples and counts, and accepts a faithful record of failure. The saved JSONL files cannot reconstruct every raw timestamp.

At b27b969 reviewer `native` reproduced both raw replays and the build metadata in a detached checkout. The reviewer showed that a summary could claim zero long Python sleeps while retaining a 382 ms sleep for a failed attempt. Validation now compares retained failures and percentile ranks to the counts, requires all five hash fields and compares the four common build identities across captures. These checks cannot authenticate the original binaries or recover unretained samples. Both raw replays still match the saved JSONL files byte for byte.

## A loss after a short sleep

A [third capture](integration.jsonl) on bfa2efe retained eight EOFs. In
`3-ordinary-native`, [client 18](client18.json) started follow-up 28 just 30.193 ms after the
previous attempt. Its sleep took 30.031 ms and the pause after verifying the
previous reply took 30.033 ms. Reviewer `review139` traced a further
324.241 ms between the attempt and the [sample after sendall](../../../library/idle_slots.py#L202-L218).
EOF was observed 0.116 ms later. The interval spans client scheduling,
the Python wrapper and the socket call. It cannot date delivery to the server. The other three instrumented losses followed
sleeps of 361–369 ms that crossed 100 ms after the marker. A long client
sleep cannot account for every loss. There is no timestamp for the server's
idle decision in these runs.

| Whole GETs | Verified | EOF | Unattempted | Median client / server CPU ms | Median p99 sleep / reply ms |
|---|---:|---:|---:|---:|---:|
| Python | 20,956 | 4 | 32 | 1,029 / 762 | 146.03 / 24.92 |
| C marker | 20,937 | 4 | 51 | 1,225 / 910 | 240.93 / 49.31 |

Of 321 long instrumented whole-GET sleeps, 16 crossed from C entry,
one needed the entry delay and 304 needed time after the marker. All
41,984 split requests and 16 waiters completed. The waiters took 581–1,293 ms.
The compiler bootstrap ran concurrently. No measured window reported a
cgroup throttle. The [build record](integration.json) matches the earlier
helper and driver hashes. The application, library and meter hashes differ.
Keep this comparison separate from the first two captures.

At bfa2efe reviewer `review139` found three changes that passed validation.
A summary could report 117 crossings from C entry despite a maximum
overshoot below 28 ms, put p99 above the maximum, or replace an EOF with
a timeout. The summary now checks those constraints. Raw replay still
reports losses and exits 1. The integration replay reproduced the saved
rows byte for byte, including the failures in three launches.
