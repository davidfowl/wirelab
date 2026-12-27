# Can the last available worker skip cleanup?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Native change](guard.patch) · [Lean](Guard.lean) ·
[TLA+](../idle_return/model/IdlePool.tla) · [Raw measurements](runs/)

**Keep the ordinary server.** Reserving a worker made the modeled
arrival possible during cleanup. The guarded build used much less
memory after bursts, but its median worst-period GET p99 rose from
15.36 to 20.27 ms against the ordinary build. Eleven of twelve starts
missed the quiet growth limit. One-worker pools never reclaimed pages
through this path.

## What does the guard guarantee?

The [first experiment](../idle_return/) returned unused pages after
500 ms of inactivity. TLC found a two-worker execution with both
workers reclaiming pages when the next request arrived. The
[worker loop](../../../../../src/rattle/src/room.rs#L618-L650)
already counts workers around `epoll_wait`. This experiment uses that
same counter to reserve a worker for cleanup.

```text
                           timeout after serving a guest
                                          │
                         atomic update of the free count
                            ┌─────────────┴─────────────┐
                       more than one                  one
                            │                           │
                       decrement                   stay counted
                       release pages               disarm timer
                       register again              wait for work
```

An ordinary event removes the worker from the count once. A successful
`fetch_update` already did that subtraction, so the worker continues
at the top of the loop. On rejection it stays counted across an
indefinite wait. Only another guest rearms the timer. An interrupt or
a stale event alone cannot restore it. The retry callback has no side
effects. The [runtime call](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/alloc.rt#L10-L19)
can release both local pages and shared large blocks.

1. **Lean** proves that cleanup alone preserves a positive count and
   conserves waiting plus cleaning workers over any finite history
   starting with a nonempty idle pool. A single worker never claims
   cleanup. A separate load and decrement fails even with two workers.
   Both can read two and decrement to zero. The proof assumes an atomic
   transition. It excludes dispatch and stop.
2. **TLC** adds one arrival, dispatch and draining stop to two initially
   armed workers. The [checker](../idle_return/model/check.py) preserves
   the original 103 and 59 state checks. With skipped timeouts represented
   explicitly, it checks accounting, job ownership, availability at the
   arrival, deadlock and eventual service and shutdown in 89 states.
   Arrival, stop, return, dispatch, reply and exit have weak fairness.
   Timeouts are optional. The stronger claim that no worker ever defers
   cleanup fails in two steps, `Timeout → Skip`.
3. **Native Rattle** checks the builds through verdict and publication.
   Neither independent model verifies the native counter, scheduler or
   allocator. A counted worker may already be returning from a wait
   with another event. A positive count at reservation time gives no
   upper bound on dispatch latency or time to reclaim memory.

### A third connection during cleanup

[Four diagnostic runs](race.jsonl) use a [separate build](hold.patch)
and [controller](race.py). Each worker sends a reply on its own
connection and waits at a barrier. After the timeouts, one worker
pauses immediately before releasing pages. Only after observing both
decisions does the controller open a third connection.

The first diagnostic counted a guest visit. An accepted socket can
[park before its first read](../../../../../src/rattle/src/room.rs#L282-L289).
That observation was too early. The retained runs use the change in
the [session index](../../../../../src/rattle/src/lib.rs#L1067-L1083)
on the returning guest. For these single GETs, advancing to the next
index requires a [successful response send](../../../../../src/rattle/src/lib.rs#L1357-L1364).
Only then can the other worker leave the pause. Each client also
checks the reply and the server drains. An expired barrier fails the
test. The rows record controller observation order. They do not order
client receipt against cleanup or measure natural race frequency.

### What if there is only one worker?

The [worker traces](single/waits.jsonl) show two 500 ms expirations
followed by indefinite waits on each build. The idle build unmapped
8 MiB after the first expiration. The guard unmapped nothing in either
interval. In [both partial upload orders](single/parked.jsonl), the
guard kept the full charge across a timeout, verified both checksums
and returned all credit.

[Sixteen separate starts](single/wake.jsonl) measured the next GET
on the same socket without tracing. Medians of four starts per row.
RSS in KiB was sampled after refund and at least 250 and 800 ms later.
Quiet CPU is server process time. GET time runs from send through
reply verification.

| Prior request | Policy | Refund | 250 ms | 800 ms | Quiet CPU µs | Next GET ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 4 MiB fixed | idle | 5,628 | 5,628 | 1,528 | 1,077 | 2.41 |
| 4 MiB fixed | guard | 5,628 | 5,628 | 5,628 | 29 | 3.11 |
| Small GET | idle | 1,142 | 1,142 | 1,142 | 40 | 0.73 |
| Small GET | guard | 1,140 | 1,140 | 1,140 | 35 | 1.69 |

After the upload, idle RSS fell by 4,100 KiB in each run. The guarded
worker retained those pages every time. The next GET was slower with
the guard in two of four upload pairs. This small sample cannot settle
the latency question.

## Eight workers under mixed traffic

The [driver](compare.py) rotates all six orders of three binaries.
Each arm runs first, second and third once for each framing order.
Each block starts each binary once per framing. Every start has three
periods of three waves using the [same workload](../room/eight/refund/interval/).
Each wave keeps a tiny upload charged across seven large uploads while
20 other connections issue GETs. The timed binaries have no barriers
or diagnostic prints.

Medians across 12 starts per build, except for counts and worst GET.
Quiet is final resident memory. Growth counts starts where the higher
of periods two and three exceeded 110% of period one. The next two
columns count peak misses relative to startup. CPU is process µs per
checked reply including shutdown. The GET columns use ms. Each period
has 60 steady GETs, so its p99 equals its maximum. We take each start's
worst period before computing the median. Driver CPU and runnable
queue time are separate client thread totals in ms.

| Build | Quiet KiB | Peak KiB | Growth | +36 MiB | +64 MiB | CPU | GET p99 | Worst GET | Driver | Queued |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ordinary | 31,602 | 31,602 | 12 | 2 | 0 | 4,567 | 15.36 | 58.11 | 522.3 | 32.8 |
| idle | 2,198 | 27,292 | 8 | 0 | 0 | 5,473 | 15.32 | 37.37 | 563.5 | 48.7 |
| guard | 1,932 | 26,766 | 11 | 0 | 0 | 6,841 | 20.27 | 87.43 | 630.2 | 47.6 |

All 11,664 checked replies passed. Every period ended with full
32 MiB credit, two sockets and ten threads. All 18 two-start series
exited 1. The guard lowered final RSS against ordinary in all 12
pairs. It used more CPU per checked reply in ten pairs. Its GET p99
was higher eight times against ordinary and eight times against idle.
Both framing types show a higher median tail than ordinary. No GET
crossed the original two-second limit.

Consider the [last guarded fixed run](runs/6-guard/samples.csv).
Period p99 went from 2.73 to 7.60 to 87.43 ms. During the final
period the driver spent 33.28 ms queued to run. The server used
1,406 ms of CPU across threads. These totals span all three waves.
Subtracting either from one GET would give a misleading explanation.
The next comparison should measure the individual request's queue,
dispatch and send times alongside client scheduling. These are short
shared-host trials with credit probes during quiet periods. They
cannot establish a sustained latency improvement or its cause.

## Reproduce

Use Linux x86-64, Bash, Java, strace and the [pinned toolchain](../../../../../scripts/setup-toolchains.sh)
with `--rattle`. Set `TLC_JAR` to the pinned jar if it lives outside
`../scratch`. From the repository root, replay the checked-in runs
and verify both models.

```sh
source env.sh
m=bench.soak.rattle.worker_recovery.keep_one
d=${m//.//}
lean -DwarningAsError=true "$d/Guard.lean"
python -B -m "${m%.*}.idle_return.model.check"
python -B -m "$m.race" --replay "$d/race.jsonl"
python -B -m "$m.single"
python -B -m "$m.compare"
python -B -m "$m.compare" --summary
python -B -m unittest "$m.test_guard"
```

For new runs apply the patches in order. Keep each executable beside
its verdict. Use a new output directory each time and capture the
final exit code even when performance checks fail.

```sh
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
apps=()
for name in ordinary idle guard hold; do
    tree="$out/$name"
    mkdir "$tree"
    git archive 23262948 src/rattle | tar -xC "$tree"
    if [[ $name != ordinary ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/../idle_return/idle.patch")
    fi
    if [[ $name == guard || $name == hold ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/guard.patch")
    fi
    if [[ $name == hold ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/hold.patch")
    fi
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$tree/src/rattle/bazel-bin/soak"{,.verdict}
    apps+=("$tree/src/rattle/bazel-bin/soak")
done
ns=(unshare --user --map-root-user --net python tools/netns.py python -B -m)
"${ns[@]}" "$m.race" --capture "${apps[3]}" > "$out/race.jsonl"
"${ns[@]}" "${m%.*}.spare.boundaries" "${apps[2]}"
"${ns[@]}" "${m%.*}.room.eight.refund.parked.capture" Rattle "${apps[2]}"
"${ns[@]}" "$m.single" "$out/single" --capture "${apps[@]:1:2}"
"${ns[@]}" "$m.compare" "$out/runs" --capture "${apps[@]:0:3}"
```

Replay fresh measurements with `python -B -m "$m.compare" "$out/runs" --summary`.
Only archived measurements require the archived binary digests.

The measured processes shared four CPUs of quota, pinned to CPUs 0–4
in private loopback namespaces. We reused the [ordinary build](../spare/#reproduce)
and the [idle build](../idle_return/#reproduce). Rattle sources and
the action graph checker matched from 47697598 through 23262948.
We compared the patched trees with fresh applications. Both new
builds used the audited graph, cached dependencies and native Rattle
3237c149 through fresh outbound, http11, soak verdict and publication
actions. All executables matched their verdicts. Clean builds (#11)
and sustained qualification (#9) remain separate requirements.
