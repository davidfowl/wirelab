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
