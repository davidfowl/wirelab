# Return unused pages when a worker becomes idle

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Worker change](idle.patch) · [Lean](Idle.lean) · [TLA+](model/IdlePool.tla) ·
[Native measurements](runs/)

**The median final quiet RSS fell from 30,118 to 2,148 KiB.** The idle
policy finished lower in all eight matched comparisons. At peak the
medians were much closer, 30,118 and 28,658 KiB. Keep this change
experimental. Six of eight candidate starts still missed the quiet
growth rule. The model also shows how every worker can be busy with
cleanup when a new request arrives.

## What survived eight-worker traffic?

[Four pairs](compare.py) crossed server and framing order using the
[same workload](../room/eight/refund/interval/). Each fresh process
ran three periods of three waves. Each wave kept a tiny upload charged
across seven large uploads while 20 other connections made progress.
All **5,184 counted replies** passed. Each period ended with 32 MiB
of credit available, two sockets and ten threads.

Values read ordinary → idle return. RSS is in KiB. CPU is process µs
per checked reply including idle and shutdown. Client CPU and time
queued to run are separate driver-thread totals in ms. GET p99 is
the highest period p99 in ms. Each period has 60 steady GETs so this
is also the maximum.

| Pair | Final quiet | Peak | Quiet growth | Server CPU | GET p99 | Client CPU | Queued |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed 1 | 29,568 → 2,336 | 29,568 → 29,776 | 14.7 → 20.7% | 4,063 → 5,363 | 9.55 → 11.82 | 501 → 530 | 54 → 46 |
| Fixed 2 | 39,560 → 2,276 | 39,560 → 30,692 | 51.4 → 32.2% | 5,049 → 3,286 | 17.90 → 5.95 | 577 → 308 | 25 → 9 |
| Fixed 3 | 33,160 → 2,284 | 33,160 → 31,912 | 59.1 → 0.7% | 4,381 → 3,435 | 12.89 → 5.20 | 479 → 377 | 26 → 14 |
| Fixed 4 | 29,868 → 1,776 | 29,868 → 27,540 | 4.0 → 28.3% | 4,013 → 4,875 | 9.44 → 10.96 | 414 → 564 | 32 → 33 |
| Chunked 1 | 30,368 → 3,968 | 30,368 → 25,224 | 24.4 → 129.6% | 4,092 → 3,587 | 7.08 → 10.94 | 599 → 384 | 17 → 30 |
| Chunked 2 | 35,484 → 1,948 | 35,484 → 25,588 | 19.9 → 16.5% | 3,949 → 4,995 | 15.16 → 12.82 | 565 → 562 | 39 → 60 |
| Chunked 3 | 27,752 → 2,020 | 27,752 → 22,672 | 21.3 → 12.7% | 3,857 → 4,322 | 9.00 → 8.45 | 651 → 615 | 10 → 39 |
| Chunked 4 | 28,264 → 1,900 | 28,264 → 31,056 | 14.5 → 9.7% | 3,581 → 4,026 | 4.65 → 9.54 | 535 → 503 | 32 → 21 |

Quiet growth compares the higher of periods two and three with the
first. Seven ordinary starts and six idle starts exceeded 10%. In
chunked pair 1 the candidate grew from 1,728 to 3,968 KiB (+129.6%)
while finishing far below the ordinary 30,368 KiB. The absolute and
relative gates answer different questions. Keep both. Only ordinary
fixed pair 2 missed startup plus 36 MiB, by 1,508 KiB. No start
exceeded the 64 MiB allowance or two-second steady GET limit. Every
two-start series exited 1.

Server CPU per reply rose in five pairs. GET p99 fell in four and rose
in four. The [driver](../../../run.py) probes credit every 300 ms during
quiet checks. A worker may take those probes while others sleep.
This comparison concerns mixed traffic with idle opportunities.
It cannot predict behavior under uninterrupted load.

## What changed

[Capping the final vector](../last_growth/) cut reserved space without
reliably lowering resident memory. [Returning unused pages on every
connection close](../) cost CPU on reconnects. Here a worker pays for
cleanup only after spending 500 ms waiting without taking more work.
This is an experimental interval, independent of any HTTP deadline.

```text
ready, no timer ── guest ──► serving ──► ready, timer armed
      ▲                         ▲                │
      │                         └── guest ───────┤
      │                                          │ timeout
      └── release unused pages ◄── stop counting worker as free
```

The [worker loop](../../../../../src/rattle/src/room.rs#L618-L650)
arms the timer on obtaining a guest, including a close or a parked
connection. An interrupt or stale event leaves it armed and the next
wait starts a fresh interval. A timeout drops the availability count,
clears the flag and calls the pinned runtime's
[`release_kept`](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/alloc.rt#L10-L19).
The call can release shared large blocks as well as local pages. The
worker holds no listener lock. The next wait is indefinite until
another event. Other workers may still be serving requests. No worker
barrier or client-triggered collection is involved.

## What did the worker actually do?

The [syscall check](trace.py) sends a 4 MiB upload with a pipelined
credit query, then two more queries on the same socket separated by
1.25 s gaps. In the [recorded trace](events.jsonl) the ordinary
worker only used indefinite waits. The candidate had exactly two
timeouts. Both were followed by an indefinite wait. After the first,
the worker issued MADV_DONTNEED and unmapped an 8 MiB range. These
calls can concern the same pages. Do not add their lengths together.
The second timeout had no intervening unmap. The trace records wait
arguments and results, plus successful memory call lengths. It cannot
identify the allocation that occupied a range.

[Separate untraced trials](wake.jsonl) ran one worker on a persistent
connection with no probes between credit restoration and the next GET.
Each server ran four times per workload. After a fixed 4 MiB upload,
the candidate's RSS fell by **4,100 KiB in every trial** between
250 and 800 ms. The ordinary process stayed flat. After only a small
GET, neither build showed a drop. The workload controls distinguish
reclaimable memory from a live upload charge. They cannot assign every
resident page to a particular worker.

| Previous work | Build | RSS ≥250 ms, KiB | RSS ≥800 ms, KiB | Quiet server CPU, ms | First GET, ms |
| --- | --- | ---: | ---: | ---: | ---: |
| Upload | Ordinary | 5,628–5,672 | 5,628–5,672 | 0 measured | 0.30–14.11 |
| Upload | Idle return | 5,628–5,684 | 1,528–1,584 | 0.64–50.71 | 0.31–11.41 |
| Small GET | Ordinary | 1,140–1,144 | 1,140–1,144 | 0 measured | 0.40–13.65 |
| Small GET | Idle return | 1,140–1,144 | 1,140–1,144 | 0.03–0.36 | 0.29–4.57 |

Quiet CPU includes all server threads. The first GET measures the
time from starting the write to verifying the three-byte reply. The
client records sampling lateness, running time and time waiting to
run separately. Sends began 800–949 ms after credit restoration. With four observations and wide variation per group
there is no reliable latency ranking.

## Can reclamation delay new work?

[Lean](Idle.lean) proves a per-worker budget. Starting clean, a worker
can make at most one release per guest. Interrupts and stale events
preserve pending cleanup. A timeout consumes the flag and no second
timeout can trigger cleanup until the worker gets a guest. This
assumes the modeled transition order. It provides no time bound or
guarantee that an idle interval will occur.

[Two live upload schedules](parked.jsonl) exercised the corresponding
wait on the native server. With one worker, a fixed upload and a chunked
upload each sent 8 KiB. After a third request was refused for lack of
credit, the client held both tails for 1.1 s. The [check](parked.py)
saw a timeout result in the trace during that gap and then an indefinite
wait. Both probes showed zero available credit. Both completion orders
passed the checksum, ordered successor, full refund and drain checks.
A worker can be idle while the server still owns request bodies.

[TLC](model/check.py) explored two workers initially armed, one arrival
and one stop. It checked availability accounting, unique job ownership,
deadlock and eventual service and shutdown across 103 distinct states.
The model assumes an already queued job drains on stop. It assumes
weak fairness for arrival, stop, return from cleanup, taking queued
work, replying and exiting. It allows timeouts without requiring them.

The stronger claim of immediate availability failed.

```text
worker 1 times out    worker 2 times out    new request arrives
      1 free        →       0 free        → queued behind cleanup
```

In 59 states with an **atomic** guard requiring more than one free
worker before taking one for cleanup, the stronger claim held for
this single arrival. The [next experiment](../keep_one/) implements the guard.
Loading a count and decrementing it later would not implement that atomic
decision. The current unguarded native patch can have overlapping
calls. The model says nothing about their duration or frequency.
A next candidate must also account for a one-worker pool and for a
worker whose cleanup is repeatedly deferred.

## Reproduce

Use Linux x86-64, Bash, Java, strace and the [pinned toolchain](../../../../../scripts/setup-toolchains.sh)
with `--rattle`. From the repository root, replay records and check
the independent models.

```sh
source env.sh
m=bench.soak.rattle.worker_recovery.idle_return
d=${m//.//}
lean -DwarningAsError=true "$d/Idle.lean"
python -B -m "$m.model.check"
python -B -m "$m.trace" --replay "$d/events.jsonl"
python -B -m "$m.parked"
python -B -m "$m.wake" --replay "$d/wake.jsonl"
python -B -m "$m.compare"
python -B -m unittest "$m.test_idle"
```

For fresh measurements keep trace runs separate from timing. Record
the final command's exit status. Run `python -B -m "$m.compare" "$out/runs"`
to replay the new records even when a performance gate fails.

```sh
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
apps=()
for name in ordinary idle; do
    tree="$out/$name"
    mkdir "$tree"
    git archive c84df905 src/rattle | tar -xC "$tree"
    if [[ $name == idle ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/idle.patch")
    fi
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$tree/src/rattle/bazel-bin/soak"{,.verdict}
    apps+=("$tree/src/rattle/bazel-bin/soak")
done
python tools/netns.py python -B -m "$m.trace" --capture "${apps[@]}" > "$out/events.jsonl"
python tools/netns.py python -B -m "$m.parked" --capture "${apps[1]}" > "$out/parked.jsonl"
python tools/netns.py python -B -m "$m.wake" --capture "${apps[@]}" > "$out/wake.jsonl"
python tools/netns.py python -B -m "${m%.*}.spare.boundaries" "${apps[@]}"
python tools/netns.py python -B -m "${m%.*}.room.eight.refund.parked.capture" Rattle "${apps[1]}"
python tools/netns.py python -B -m "$m.compare" "$out/runs" --capture "${apps[@]}"
```

Recorded with four CPUs of quota on a shared host, in private loopback
namespaces. We reused the [ordinary native build](../spare/#reproduce),
its audited graph and cached dependencies. The Rattle tree and graph
checker matched between 47697598 and c84df905. Candidate sources
matched a fresh application of the patch. Fresh outbound, http11 and
soak actions ran through native verdict and publication with Rattle
3237c149. Both executables matched their verdicts. This leaves clean
rebuilds under #11 and sustained qualification under #9.
