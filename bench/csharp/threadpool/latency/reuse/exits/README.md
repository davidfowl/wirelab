# Which thread runs the producer’s catch block?

[Successful returns](../) · [CPU target #295](https://github.com/davidfowl/wirelab/issues/295)

A producer hands the server 8 MiB. The client stops reading and then
disconnects. The producer catches the write exception and waits. Can
the server still answer other connections?

**The shipping defaults served all eight GETs.** With one inline
socket thread, checking the return to a worker only after a successful
write left the catch block on the socket thread. A synchronous wait
there stalled all eight requests. In an otherwise identical experiment,
checking the thread before rethrowing let all eight finish.

## Two ways the write can end

The [probe](Program.cs) requires the write and its producer to suspend.
The [driver](run.py) waits a further 50 ms without reading before it
triggers the interruption. It uses the same buffered request API and
fixed-length streaming response for both cases.

| Trigger | Exception observed | Exchange outcome | Why |
|---|---|---|---|
| Client closes with unread data | IOException | TransportFailed | The transport failed during an admitted write. |
| Application cancels its own write token with CancelAsync | OperationCanceledException | ApplicationFailed | The server’s response token remained live. |

The [producer](../../../../../../src/csharp/HttpResponseBody.cs) marks
a broken transport separately from a callback failure. An independent
cancellation settles the producer once. The later [session cleanup](../../../../../../src/csharp/ServerMetrics.cs)
cannot count the same active exchange twice. During cancellation the
client read and verified 3,768,320 of 8,388,608 bytes in these runs.
The exact prefix depends on buffering. The test requires an incomplete
response and checks all received bytes against the source through EOF
([RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8)).
After disconnect there is no such observation on the client.

## Progress while the catch block waits

Each cell counts independent GETs with checked bodies and EOF within
two seconds, before release. [First run](trials.csv) and
[repeat](progress.csv) gave the same counts. The repeat included the
optional stop command used in the separate drain schedule.

| Server and runtime | Disconnect, async | Disconnect, blocking | Cancel, async | Cancel, blocking |
|---|---:|---:|---:|---:|
| Stock, default runtime | 8 | 8 | 8 | 8 |
| Stock, one inline socket thread | 8 | 0 | 8 | 8 |
| Inline with the earlier successful-return check | 8 | 0 | 8 | 8 |
| Inline with both return checks | 8 | 8 | 8 | 8 |

The [temporary copies](build.py) share the same reusable dispatch
source, producer entry handoff and success check. The last build also
catches an exception in SendAsync, yields when off the pool and rethrows
before writer cleanup completes. Only that addition differs between
the last two rows. Neither experimental build ships.

Each process warms nine connections. The driver starts the two-second
window before sending the eight probes. Its longest send phase was
2.259 ms across both runs. That bounds the time spent submitting the
probes. It does not identify when the server received each request.
The thread flag is sampled at catch entry. It identifies a pool thread
but cannot identify a specific socket thread. Observations about the
loop use the controlled single-loop setting and the progress results.

An independent stdin command releases the callback, which rethrows.
All outstanding GETs recovered and one fresh connection then succeeded.
The probe checks for 18 completed exchanges and exactly one failure of
the expected kind, with no other outcomes. A late reply still counts
as a miss in the table.

## Stop while the producer is paused

The [drain schedule](drain.csv) uses a separate process with just
the owner. It requests graceful stop after catch entry and samples
after a requested 100 ms delay. In all 16 cases the server was still
running and only the warmup had settled. After release the server
returned Drained with one completion and one original failure.
This is a sample during a pending stop. It does not establish a
minimum wait duration or cover expiry of the shutdown budget.

## What the proofs cover

[Lean](Exits.lean) shows that checking both exits preserves the
sequence of outcomes and returns to a worker after any finite prefix
of successful writes followed by a failure or cancellation. The trace
ends there. It assumes sequential writes, accurate thread detection
and a completed handoff before application code resumes. It also
exhibits the exceptional path that a success-only check misses.

The [TLA+ model](model/) asks whether two independent GETs can finish
when release depends on their progress. TLC checked 37 states with
both exits guarded. Removing the exceptional guard permits deadlock
on either a failed or cancelled write. The disconnect test reproduced
the blocking pattern before the driver's external release. **Cancellation
always resumed on a worker here.** The model permits a loop resumption
on cancellation that these captures do not demonstrate. Neither check
proves CLR scheduling, eventual worker availability or a latency bound.

Reviewer `allocation_review` independently reran Lean and TLC from
a separate export of 7764eb7e and checked the same raw captures.
The two-exit build completed all 64 probes before release across the
two progress runs. All 24 cancellations across the three schedules
resumed on workers. This review did not rerun socket traffic.

## Reproduce

Use the [parent environment](../../#reproduce) on Linux with the
[6cb39c63 library](https://github.com/davidfowl/wirelab/tree/6cb39c63/src/csharp).
Each probe and server shared CPUs 2 and 3 with its client. From the
repository root, replay and check the model with

```sh
source env.sh
m=bench.csharp.threadpool.latency.reuse.exits
e=bench/csharp/threadpool/latency/reuse/exits
python -m "$m.report"
python -m unittest "$m.test_exits"
lean -DwarningAsError=true "$e/Exits.lean"
bash "$e/model/check.sh" ../scratch/tla2tools.jar
```

For fresh loopback runs use an empty directory. The [report](report.py)
requires the disconnect control to stall. A runtime that never sends the
catch to the loop cannot demonstrate the comparison.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
python -m "$m.build" "$work"
flock ../scratch/wire/timing.lock taskset -c 2,3 unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.run" "$work" --drain > "$work/drain.csv"
flock ../scratch/wire/timing.lock taskset -c 2,3 unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.run" "$work" > "$work/progress.csv"
python -m "$m.report" --drain "$work/drain.csv"
python -m "$m.report" "$work/progress.csv"
```
