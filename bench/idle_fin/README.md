# What does waiting for the next GET cost?

Compare two native Rattle `hello` executables on one Linux host. Run this alongside the [idle EOF check](../../tests/library/IDLE-FIN.md) when changing how the server waits for a request. A faster notice of idle closure can add work to every ordinary keepalive request.

## Run

Build `:hello` in two separate [Rattle checkouts](../../src/rattle/README.md) using the same toolchain. Run from the candidate repository root. Keep the baseline at a separate path so a rebuild cannot overwrite it.

```sh
source env.sh
before=../baseline/src/rattle/bazel-bin/hello
after=src/rattle/bazel-bin/hello
cmp "$before" "$before.verdict"
cmp "$after" "$after.verdict"
python tools/netns.py python -m bench.idle_fin.run --before "$before" --after "$after"
```

If the host denies network namespaces, run `python -m bench.idle_fin.run` with the same arguments. The driver uses a dynamic loopback port and the repository’s port lock. Each JSON line names the build, pair and executable digest. Any failed trial produces an error and a nonzero exit at the end. Keep all lines.

## Read the measurements

The default two pairs launch four fresh processes in order **before, after, after, before**. Use `--pairs` for more alternating pairs and `--batches` to change the number of measured connections per process.

1. Six clients each complete a GET. After 100 ms to settle, the driver measures two quiet seconds. It checks that no socket is readable at either end and verifies a second complete response and EOF on every connection. Compare server CPU time in microseconds with actual elapsed milliseconds. Context switches include voluntary and involuntary switches across the process’s Linux threads. RSS is a single resident memory sample from `smaps_rollup` after the wait.
2. Two warmup connections precede 24 measured connections. Each sends 64 GETs serially, waiting for the complete 200 and exact body before the next GET. The last asks for close and checks EOF. Server CPU per GET and total elapsed time include connection setup and teardown. The client p99 measures from just before sending to a verified reply, excluding connect and final EOF. It includes time the client spent waiting to run.

The [process clock](../library.py) includes CPU on all server threads. Idle CPU and context switches can reveal repeated wakeups. They do not measure electrical power. RSS excludes kernel socket memory. Two pairs on a busy host can expose a possible slowdown but cannot establish its cause. Record host load, revisions and raw results before drawing conclusions.

## What changed with the first-byte wait?

Shared Linux x86-64, four-CPU quota, concurrent compilers. A separate trace showed one extra `poll` per GET for 64 serial requests. We observed 64 receive-timeout and 64 send-timeout settings in both builds. A three-request pipeline that arrived in one read needed no poll for the two buffered successors.

The table shows two independently launched comparisons, each in before, after, after, before order. Each row represents six idle peers and 1,536 timed requests. The first used the reviewer's original driver and the second the command above with the same workload. The native `hello` SHA-256 prefixes were `5612ad51ad6458f9` before and `53ac36aab851878f` after.

| Run | Build | Idle CPU, ms | Switches | RSS, KiB | Server CPU, µs/GET | Client p99, ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Before | 0.838 | 21 | 1,128 | 58.0 | 22.7 |
| 1 | After | 1.174 | 21 | 1,136 | 75.1 | 31.2 |
| 1 | After | 1.195 | 22 | 1,152 | 178.6 | 55.9 |
| 1 | Before | 0.464 | 21 | 1,152 | 113.7 | 39.4 |
| 2 | Before | 2.548 | 20 | 1,148 | 173.4 | 41.8 |
| 2 | After | 0.797 | 20 | 1,136 | 102.3 | 30.5 |
| 2 | After | 0.814 | 20 | 1,140 | 106.6 | 27.8 |
| 2 | Before | 1.012 | 19 | 1,128 | 79.7 | 20.8 |

The changed build spent more server CPU per GET and had higher client p99 in three of four adjacent pairs. The baseline itself ranged from 58 to 173 µs/GET. The extra syscall is certain. Its cost needs a quieter run before attributing the differences or claiming parity. The [idle close results](../../tests/library/IDLE-FIN.md) measure a separate benefit.

## Does the cost repeat?

A [six-pair repeat](repeat.jsonl) used the same two binaries, 48 connections per trial and CPU affinity 2,4. Other compilers shared the quota on separate CPUs. Each build served 18,432 measured serial GETs. All six idle clients reused their connections in every trial.

| Median | Original | Poll before refill |
| --- | ---: | ---: |
| Server CPU, µs/GET | 64.82 | 68.81 |
| Client p99, ms | 1.58 | 2.47 |
| RSS, KiB | 1,140 | 1,120 |
| Idle CPU, ms | 4.10 | 1.47 |
| Idle context switches | 20 | 20 |

The poll build used more server CPU in three of six pairs. Its client p99 was higher in five. The measurement does not isolate the syscall cost, but it gives us a reason to keep this change on the branch. A follow-up should compare a wait that avoids the extra syscall for promptly arriving requests while retaining the same deadline and the buffered-successor controls.

```sh
taskset -c 2,4 python -m bench.idle_fin.run --before "$before" --after "$after" --pairs 6 --batches 48
```

## Can we remove the extra poll for prompt requests?

The [new listener](../../src/rattle/src/phase.rs) tries one receive capped at 100 ms, then polls for the remaining budget if needed. The head deadline still applies to that receive and every retry. A peer sending its next request after 100 ms can cost a wake and a poll. The measurements below separate that tradeoff from the number of system calls on the prompt path.

All three native hello executables matched their verdicts. Linux x86-64, four CPUs of quota. The first two executables were archived with their verdicts. We rebuilt the third from the checked Bazel actions using unchanged typed dependencies.

| Name | Source | SHA-256 prefix | Polls for 64 serial GETs | Reads for 64 serial GETs | Polls for 3 GETs in one read |
| --- | --- | --- | ---: | ---: | ---: |
| Original | [dcbaf0c](https://github.com/davidfowl/wirelab/tree/dcbaf0c/src/rattle) | `5612ad51ad6458f9` | 0 | 64 | 0 |
| Poll first | [72e1ab1](https://github.com/davidfowl/wirelab/tree/72e1ab1/src/rattle) | `53ac36aab851878f` | 64 | 64 | 1 |
| Short receive | [f2028de](https://github.com/davidfowl/wirelab/tree/f2028de/src/rattle) | `2d5cf8143c4231ee` | 0 | 64 | 0 |

[Trace results](results/calls.jsonl) exclude the readiness connection and teardown. No receive timer expired during these requests. The first measurement stopped the tracer too soon to see shutdown on the third binary. The [driver](calls.py) now waits for the corresponding trace records. Independent replay of the new build found the same counts. The driver checks response bodies and bytes read. Counts are observations and can change if a worker waits or a pipeline spans multiple reads.

### What did a proxy client see?

A client completes a GET through [Go's reverse proxy](../../comparison/proxies/proxy.go), closes the downstream connection and opens another to send a six-byte POST to `/echo`. Only the proxy can reuse the upstream socket. Each offset starts a new proxy and server. The three builds run concurrently. We reversed launch order on the second of three rounds. A complete POST requires the exact echoed body. We compare Linux server-side socket inodes after the two responses to determine reuse.

| Target relative to estimated expiry | Original, complete POSTs | Poll first | Short receive |
| --- | ---: | ---: | ---: |
| −2,000 ms | 3/3 | 3/3 | 3/3 |
| +20 ms | 0/3 | 3/3 | 3/3 |
| +60 ms | 1/3 | 3/3 | 3/3 |
| +100 ms | 0/3 | 3/3 | 3/3 |

[All 36 observations](results/proxy.jsonl) used Go 1.27.5 on a shared host. All nine early requests reused their upstream connection. Every successful late POST used a different upstream socket. The original had eight 502 responses with proxy EOF errors. Its one late success targeted +60 ms and started at +80.65 ms in a separate trial from the +100 ms failure. The result depends on timing. A 502 alone cannot establish whether the application ran.

The [driver](proxy.py) timestamps the client attempt relative to ten seconds after it consumed the first reply. This includes clock skew between events and the cost of opening the downstream connection. It records every error and exits nonzero on any miss. The three original-build runs all returned nonzero. No attempts are retried by the driver. This is a focused comparison on ordinary traffic. [The full proxy matrix](../../comparison/proxies) uses other workloads and server adapters.

```sh
source env.sh
# Set original, poll and prompt to the three separate hello paths above.
python -m bench.idle_fin.calls "$original" "$poll" "$prompt"
out=$(mktemp -d)
go build -o "$out/proxy" comparison/proxies/proxy.go
python -m bench.idle_fin.proxy "$out/proxy" "$original" "$poll" "$prompt"
```

### What does one short receive cost?

A [quieter repeat of the first experiment](results/quiet.jsonl) used eight alternating pairs, 96 batches and CPUs 2 and 4 shared by both processes. Median server CPU went from 34.1 to 22.4 µs/GET with poll first. Client p99 went from 1,203 to 589 µs. Neither increase in the previous run repeated consistently. No CPU quota throttling was recorded during these eight pairs.

For the short receive, we also measured the initial settling interval. The first wake can occur during that interval. Excluding it would undercount idle work. Each trial checked reuse on six silent connections and completed 6,144 measured serial GETs. Each table cell shows the median for the comparison build followed by the median for the short receive. Idle CPU and context switches cover the entire group of six for approximately 2.1 seconds, including settling. RSS is one sample per process after the idle window.

| Compared with short receive | Pairs | Server CPU, µs/GET | Client p99, µs | Idle CPU, ms | Idle switches | RSS, KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Original](results/direct.jsonl) | 8 | 101.7 → 58.8 | 3,734 → 2,147 | 1.12 → 2.74 | 21 → 26.5 | 1,142 → 1,146 |
| [Poll first](results/polled.jsonl) | 4 | 142.3 → 67.9 | 6,031 → 2,902 | 0.69 → 3.28 | 20 → 27.5 | 1,110 → 1,138 |
| [Original, repeat](results/repeat.jsonl) | 8 | 96.0 → 118.7 | 2,868 → 2,792 | 1.02 → 2.59 | 21 → 27 | 1,150 → 1,156 |
| [Original, shared CPU](results/shared.jsonl) | 8 | 21.0 → 19.4 | 788 → 772 | 1.07 → 1.28 | 21 → 26.5 | 1,132 → 1,140 |

**The tradeoff is one extra wake per silent connection.** A worker wakes at the short receive timeout and enters poll for the balance. It does this once per empty head, even for a ten-second idle window. The idle switch count increased in all 16 separate-CPU pairs against the original. The extra work matters to applications that leave many connections idle between requests. The prompt path eliminates the per-request poll of the first candidate.

Client CPU 2 and server CPU 4 were shared with other jobs, including builds and tests. The quota throttle count rose by 17, 8 and 5 during the first three comparisons. CPU per GET increased in three of eight original pairs in each block, even though the separate build medians changed direction. In the last comparison both processes ran on CPU 2 with no recorded quota throttling. The workloads and clocks cannot establish speed leadership or equivalence.

```sh
# Run once with the original, then with the poll-first binary and --pairs 4.
taskset -c 2 python -m bench.idle_fin.run --before "$original" --after "$prompt" --server-cpu 4 --pairs 8 --batches 96
# Repeat with the same CPU for both processes.
taskset -c 2 python -m bench.idle_fin.run --before "$original" --after "$prompt" --server-cpu 2 --pairs 8 --batches 96
```

## When does the extra wake matter?

[Mixed gaps, the wait budget and raw results](results/gaps) compare the three native builds across 6,048 verified replies. At 110, 160 and 300 ms between requests we saw about one additional context switch per GET. The [ordered trace check](gap_trace.py) also catches two implementations with the same number of calls in a different order.
