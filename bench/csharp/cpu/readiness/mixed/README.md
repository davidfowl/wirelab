[Read progress](../) / [C# CPU target](https://github.com/davidfowl/wirelab/issues/295)

# How many requests never got a chance to start?

**Two blocking callbacks left 3,403 scheduled requests waiting behind
earlier replies at the deadline.** Counting only requests the client
actually started would omit most of the delay. A second capture from a
clean build found 3,304 such requests.

We sent the same sequence of 256 small GETs over 16 persistent
connections while two other connections ran application code. Each
client waits for its previous response. The first four batches in each
process scheduled the GETs evenly over 500 ms. All had the same end
deadline, so the last GET had just 1.953125 ms to finish. Every request
eventually completed. The table accounts for all 4,096 scheduled GETs
per mode per capture at those deadlines.

| Callback | Verified | Prior reply outstanding | Free but send had not started | Send started, reply unverified |
|---|---:|---:|---:|---:|
| No wait | 4,088 / 4,087 | 0 / 0 | 1 / 0 | 7 / 9 |
| Synchronous pool wait | 437 / 536 | 3,403 / 3,304 | 0 / 0 | 256 / 256 |
| Asynchronous wait | 4,096 / 4,078 | 0 / 0 | 0 / 13 | 0 / 5 |
| Two dedicated threads | 4,095 / 4,090 | 0 / 0 | 0 / 1 | 1 / 5 |

Each pair shows the [original](runs.jsonl.xz) and [independent repeat](repeat.jsonl.xz).
In **8 of 16** short synchronous batches in each capture, no ping
finished by the deadline. Looking at actual release instead can hide
misses. In the first capture the one late dedicated reply still beat
the release stamp. We keep both counts in the [report](report.py).

## Is the delay still visible with a longer window?

Yes. The table gives milliseconds from **scheduled start** to reply
verification. Each batch contributes its 254th sorted value out of 256
(nearest-rank p99). For batches 2–4 we take the median within each
process. Each cell then takes the median of four processes per capture.

| Callback | First 500 ms | Next three 500 ms batches | Final 2 s |
|---|---:|---:|---:|
| No wait | 4.455 / 7.543 | 6.299 / 8.032 | 17.883 / 44.767 |
| Synchronous pool wait | 481.251 / 500.396 | 483.521 / 462.764 | 709.632 / 670.298 |
| Asynchronous wait | 7.219 / 6.044 | 3.723 / 14.949 | 30.889 / 9.473 |
| Two dedicated threads | 7.524 / 10.521 | 4.685 / 12.313 | 4.680 / 13.900 |

All 2 s batches finished on time. They also ran last and offered 128
requests/s instead of 512. Duration, prior runtime activity and offered
rate change together. The repeat had 91 async requests over 100 ms in
the short batches, all in one process. One release stamp ran 42.836 ms
late. This shared host cannot establish a latency bound or rank async
against dedicated threads.

## Did the stalled server save CPU?

The synchronous case consumed less measured CPU while giving the worst
progress. Delayed requests catch up in bursts. Comparing CPU alone
would reward that behavior. Each pair below is a median across four
server processes, covering **all five batches**.

| Callback | Server CPU µs/exchange | Managed B allocated/exchange | Starting RSS MiB | Ending RSS MiB |
|---|---:|---:|---:|---:|
| No wait | 1,352.82 / 1,400.47 | 419.26 / 419.71 | 35.84 / 35.83 | 45.16 / 45.17 |
| Synchronous pool wait | 915.75 / 903.51 | 435.14 / 443.43 | 35.86 / 35.73 | 45.31 / 45.37 |
| Asynchronous wait | 1,172.77 / 1,265.56 | 429.56 / 431.86 | 35.92 / 35.82 | 45.25 / 45.27 |
| Two dedicated threads | 1,037.74 / 1,334.38 | 425.59 / 426.42 | 36.14 / 36.11 | 45.48 / 45.38 |

The [host](Host.cs) samples process CPU and managed allocation counters
after warmup and after the last batch. Divide deltas by 1,290 completed
exchanges including the ten owner requests. The client is a separate
process. JIT, GC, driver wakeups and control messages count toward
server cost. RSS includes native and shared pages. Peak RSS covers the
whole process. Neither RSS nor allocated bytes measure live managed
data. These four-second, low-rate runs cannot predict saturation,
long-term retention or the [store benchmark](../../).

Prefer async dependencies. If a synchronous dependency is unavoidable,
[bound its workers](../../../../../examples/blocking/). The extra
threads have a cost even when idle. This comparison exercises two
occupied workers. It does not measure unused dedicated capacity.

## How the accounting is checked

For a request due at time D on a connection whose previous reply was
verified at P, the first eligible time is E = max(D, P). Record S
immediately before sending and V after validating the reply.

| Interval | What it includes |
|---|---|
| E − D | Time the previous exchange kept this connection busy |
| S − E | Time the driver took to start after the connection was eligible |
| V − S | Send, socket handling, server processing and client verification |
| V − D | Total time from the planned start, including both delays |

The [Lean proof](Backlog.lean) shows these intervals add up when the
timestamps are ordered. It also proves a deadline test for an arbitrary
sequence of jobs on one connection. For each possible starting point,
add its due time to the costs from there through the current job. Each
sum must fit the deadline. Cost here is V − E. Two jobs due at 0 and 4
with costs 7 and 4 each fit a deadline of 10 alone. Together they finish
at 11.

The executable checker reconstructs each connection from the raw
timestamps, checks every interval and deadline, and classifies each
request individually. Python instead counts the prior replies that
made another request eligible and subtracts aggregate counts. A
controlled edit moved one miss in batch 6 from connection backlog to
client delay, preserving the total. Lean rejected that batch.

The theorem assumes sequential use of each connection. It makes no
assumptions about how .NET schedules work. The recording code, clocks,
trace export, compiled runtimes and correspondence to the wire remain
trusted. A reply delay alone cannot locate the server's read. The
[single-probe experiment](../) observes that separately.

## Reproduce on Linux

The two builds used `a48cf486`, .NET SDK 11.0.101, runtime 11.0.1,
server GC, Python 3.12.14 and a shared four-CPU quota. Use CPUs 0–1
for the client and 2–3 for the host. The [driver](run.py) rotates four
modes through each position and each ordered neighboring pair once per
capture. Every launch has an independent listener and runtime.

1. Complete one warm ping on each of 18 connections. Start counters.
2. Send two holds and wait for both entry signals. The no-wait mode
   returns immediately. The others wait synchronously on the pool,
   asynchronously, or on two bounded dedicated threads. Entry precedes
   the wait. It cannot tell us precisely when a worker parks.
3. Check a server timestamp against the client's Linux monotonic clock.
   Allow 25 ms for setup. Each driver thread serves one connection with
   at most one outstanding request. Keep the original due times even
   when late. The main server thread stamps release independently.
4. Check status, length and body. Require EOF on each final response.
   Require 1,308 completed exchanges including warmup, no other outcomes
   and graceful drain. Only complete trials appear in the captures.

From the repository root, replay the two datasets with Lean 4.19.

```sh
source env.sh
d=bench/csharp/cpu/readiness/mixed
m=bench.csharp.cpu.readiness.mixed
python -m unittest "$m.test_report"
for name in runs repeat; do
  python -m "$m.report" "$d/$name.jsonl.xz"
  python -m "$m.trace" "$d/$name.jsonl.xz" | lean -DwarningAsError=true --run "$d/Backlog.lean"
done
```

For the negative control, expect `invalid batch 6`.

```sh
python -m "$m.trace" "$d/runs.jsonl.xz" |
  awk 'NR==6 {$(NF-2)--; $(NF-1)++} {print}' |
  lean -DwarningAsError=true --run "$d/Backlog.lean"
```

For a fresh capture use a private network namespace and the shared
timing lock. Allow about two minutes. Keep the raw output on failure.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
dotnet build "$d" -c Release --disable-build-servers -o "$work/out"
flock ../scratch/wire/timing.lock taskset -c 0,1 \
  unshare --user --map-root-user --net python tools/netns.py \
  python -m "$m.run" "$work/out/Host.dll" > "$work/runs.jsonl"
python -m "$m.report" "$work/runs.jsonl"
```
