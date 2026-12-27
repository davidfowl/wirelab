# Does the producer stay on the worker?

[Callback entry experiment](../) · [CPU target #295](https://github.com/davidfowl/wirelab/issues/295)

The earlier handoff got all eight independent replies through while a
producer blocked after writing **one byte**. After an 8 MiB write that
actually suspended, the same build got **zero** through. The difference
was where the producer resumed.

## Follow the callback across an await

1. Warm one response connection and eight independent connections. The
   owner stops reading. The [producer](pressure/Program.cs) starts an
   8 MiB write and checks both that the write is pending and that its
   continuation has not reached the pause.
2. The [client](pressure/run.py) waits for the suspension signal and
   checks for another 50 ms without reading. It then reads the response
   head and verifies the payload byte for byte.
3. Immediately after the await, the producer records its thread and
   waits on a semaphore, either asynchronously or synchronously. Give
   the eight other GETs two seconds to finish, including EOF.
4. Release the producer via stdin. Every pending GET must recover.
   Verify the owner's final four bytes, EOF and a clean drain.

The [30 observations](progress.csv) include two shorter controls for
each build. Each cell below is one fresh process with a synchronous
wait. Every corresponding async wait allowed 8/8 through. Keep the
original two-second deadline even if all the responses eventually arrive.

| Build | Handler | After 1 B | After suspended 8 MiB | Resumed on pool |
|---|---:|---:|---:|---|
| Default .NET 11 | 8 | 8 | 8 | Yes |
| Single inline socket thread | 0 | 0 | 0 | No |
| Inline with yield at callback entry | 8 | 8 | 0 | No |
| Inline with earlier yield and return check | 8 | 8 | 8 | Yes |
| Inline with reusable source and return check | 8 | 8 | 8 | Yes |

The [two experimental builds](build.py) move the buffered dispatch
handoff into the session before its cancellation and body clock checks.
Both yield at producer entry when off the pool. Both also check the
executing thread before a **successful** body write returns. If needed,
they yield, then recheck the response deadline and cancellation before
marking the operation successful. An elapsed deadline may therefore
fail a write even after bytes reached the peer.

[Lean](Resume.lean) exhibits the entry-only counterexample and checks
every finite prefix of successful writes assuming a completed handoff
really does get back to a worker before the user continuation. The
model allows synchronous writes to preserve the caller's thread. It
does not cover exceptional returns, other application awaits, custom
schedulers, worker exhaustion, fairness or compiled .NET code.

The [controlled change](control.py) removed only the post-write check
from the reuse build. On the [same suspended write](control.csv), the
producer resumed off the pool again. The async wait allowed 8/8 replies
and the synchronous wait allowed 0/8. This distinguishes the return
check from moving the handler earlier or changing its queueing mechanism.

What if the write throws? The [exception and shutdown checks](exits/)
found that a disconnect could put the producer’s catch block back on
the inline loop. The successful-return check never ran on that path.

The [queued dispatch test](queued/) paused a real worker before the
handler. A removed cancellation check changed whether the application
ran, even with the same EOF and final metric. The build guarding both
writer exits showed no consistent p99 gain on prompt streaming replies.

## What does reuse cost?

The early yield uses Task.Yield. The alternative puts one private
[completion source](Turn.cs.in) on each Wire, registers the continuation
before queueing a worker and consumes each turn before reuse. The
safe thread pool call can still allocate. Both experiments leave the
existing body timer in charge during queueing. The older callback
entry experiment had already armed the handler timer. For a GET with
no body there is no elapsed body clock, so only cancellation catches
a late queue there. A shipping design would need an explicit queue
budget and checks for stop, deadline and cancellation races.

The [compiled check](check.py) observed 64,000 allocated bytes for
1,000 completion sources alone, excluding the reference array. All Wire
instances in the disposable reuse build pay for the field and source,
including connections that never queue. The source passed 65,537 turns,
rejected overlap and a stale adjacent token, and wrapped its short
version. An altered build that completed before registration stayed on
the dedicated caller. The check caught that fast path. This relies on a
single consumer. An old token retained across a full cycle is outside
the contract.

### Steady requests

Use the [same workload and timing boundaries](../#reproduce) as the
previous experiment. Four senders rotate over 1,000 persistent peers
and verify three-byte replies. Each series runs eight rounds of two
identical stock processes on runtime defaults and the two disposable
builds with inline completions on one socket thread. The repeat
reverses all 32 launches. Absolute numbers are medians of launches.

| Series | Build | CPU µs/GET | GET/s | p99 ms | B/GET | PSS MiB |
|---|---|---:|---:|---:|---:|---:|
| [First](plain.csv) | Default | 94.23 | 13,039 | 2.19 | 384 | 68.50 |
| First | Default again | 88.14 | 14,062 | 2.21 | 385 | 68.40 |
| First | Early yield | 96.46 | 13,664 | 2.13 | 457 | 74.62 |
| First | Reuse | 87.42 | 14,894 | 1.74 | 421 | 73.95 |
| [Reverse](reverse.csv) | Default | 115.10 | 11,542 | 2.48 | 387 | 70.75 |
| Reverse | Default again | 93.39 | 13,624 | 2.54 | 384 | 68.35 |
| Reverse | Early yield | 87.58 | 14,892 | 2.14 | 456 | 71.07 |
| Reverse | Reuse | 93.83 | 13,626 | 2.50 | 416 | 72.43 |

Reuse allocated less than the early yield in all 16 pairs. Stock
allocated less still. The reuse build's median p99 change against
each round's mean of the two defaults was −4.8% and −8.5%. It beat
both controls in only four rounds of each series. One reverse round
was 108% slower than the midpoint. Even identical controls disagreed
by 2.41× on p99. A separate build on CPU 4 overlapped the end of the
first series under the shared quota. Both series are retained.

Reviewer `allocation_review` independently computed the paired changes
and checked the suspended-write rows from these captures. CPU per GET
fell 12.9% and 10.7% against the paired midpoint, beating both controls
in four rounds of each series. Reuse allocated more than both defaults
in every round.

All 2,112,000 GETs passed, including 1,280,000 timed requests, with
no reconnects. These results cover a small buffered GET and the
specific producer waits above. The extra allocations, queue deadlines
and uneven tail results leave the shipping settings unchanged.

## Reproduce

Use the [parent setup](../#reproduce) with the server at
[92d23cd4](https://github.com/davidfowl/wirelab/tree/92d23cd4/src/csharp).
The compiled Checks fixture and entry-only library were reused from
the previous experiment. The server and checks sources were unchanged.
To replay the saved data from the repository root run

```sh
source env.sh
q=bench.csharp.threadpool.latency
f=$q.reuse
w=bench/csharp/threadpool/latency/reuse
lean -DwarningAsError=true "$w/Resume.lean"
python -m unittest "$f.test_reuse" "$q.test_report"
python -m "$f.report"
python -m "$f.report" --reverse
python -m "$f.progress"
python -m "$f.control"
```

For a fresh build use the same variables and a new work directory.
The temporary changes only affect the copied server. Each test host
loads the Http11.dll beside it.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
lock=../scratch/wire/timing.lock
dotnet build tests/library/csharp/Checks.csproj -c Release --disable-build-servers \
    --artifacts-path "$work/check-artifacts" -o "$work/checks"
dotnet build "$w/pressure/Pressure.csproj" -c Release --disable-build-servers \
    --artifacts-path "$work/pressure-artifacts" -o "$work/pressure"
python -m "$f.build" "$work"
ln -s "$work/checks" "$work/publish"
python -m "$q.handoff" "$work"
mv "$work/plain/handoff" "$work/entry"
python -m "$f.check" "$work/test"
flock "$lock" unshare --user --map-root-user --net python tools/netns.py \
    python -m "$f.run" "$work" > "$work/plain.csv"
flock "$lock" taskset -c 2,3 unshare --user --map-root-user --net python tools/netns.py \
    python -m "$f.progress" "$work" > "$work/progress.csv"
flock "$lock" unshare --user --map-root-user --net python tools/netns.py \
    python -m "$f.run" "$work" --reverse > "$work/reverse.csv"
flock "$lock" taskset -c 2,3 unshare --user --map-root-user --net python tools/netns.py \
    python -m "$f.control" "$work"
python -m "$f.report" "$work/plain.csv"
python -m "$f.report" --reverse "$work/reverse.csv"
```
