# What if the first worker gets a head start?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) ·
[First socket handoff](../handoff/)

Keep the [local launch contract](../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
Register every slot and own their aggregate before any worker can
accept. Setup failure must refuse both groups, join every registered
worker and give the borrowed backlog and original error back to the
host. Keep application code and retry timers off the launcher's stack.

In the [previous experiment](../handoff/) the first worker could
accept immediately but yielded before serving. Meanwhile the launcher
released up to 127 competitors. In a disposable build, have the owner
also yield once between committing success for the first worker and
broadcasting that decision. It must resume without waiting for an
accept, handler or timer. Even if stop wins during that interval,
publish the same decision to the remaining workers. On setup failure
release both groups directly as before.

Expect the first worker to resume before the broadcast more often.
Neither the scheduler nor this design guarantees a head start. Judge
the result by arrival of a complete checked reply and by last dispatch.
Use two shipping controls per candidate in rotating order with both
reader placements, one and 128 queued GETs, five warmups and 25 measured
launches per queue size. Preserve process spread, tails, CPU and managed
allocations. Keep the shipping gate unless improvement repeats without
losing progress or ownership.

## Stop during publication with runtime async

The [stop probe](stop.py) must observe the same task each worker awaits
in the disposable build. Worker zero awaits `first.Task` and followers
await the stored `launch` task. Reading `ready.Task` again can change
[continuation scheduling](../../../../../../../bench/csharp/runtime_async/)
under a caller's synchronization context.

At `4d8e346d` the probe searched for the old property access and failed
before compilation. The [source test](test_release.py) must apply the
probe to a fresh copy of the current listener and check the resulting
await. Keep all twelve [stop cases](Stop.cs.in). For two and 128 slots,
ordinary and graceful stop must distinguish success, a false follower
decision and an omitted broadcast. Only the first accept may start.
All slots must join, including after the probe releases stranded followers.

At `d3eb6b40` all twelve outcomes matched on .NET SDK 11.0.101.
Reviewer `native_build` reproduced all twelve and the eight release
tests in a separate tree. A second read of `ready.Task` inserted just
before the await escaped the first source check. We now require a
single property read in this generated listener. This textual check
can miss an alias. The stop cases exercise cancellation and cleanup.
They cannot establish continuation placement or a latency improvement.

## Did the head start help?

**Keep the shared gate.** With 128 queued GETs, worker zero resumed
before the broadcast in 530 of 600 candidate launches. The front handler
entered by then in 238 and the client saw its complete reply in 165.
Acceptance to session entry took longer in all 24 comparisons. The last
handler started earlier three times and later five times.

The [first run](first.jsonl) and [independent repeat](review.jsonl)
used the same [probe at 5d7b819b](https://github.com/davidfowl/wirelab/tree/5d7b819b/tests/server/shutdown/slot_start/front/first_accept/followers/)
and the [listener at b14a6d11](https://github.com/davidfowl/wirelab/blob/b14a6d11/src/csharp/Server.cs#L85-L213).
Reviewer independent_wave rebuilt in a separate tree on the same host.
Both builds in each series imported Directory.Build.props and reported
server GC in every process. Each series measured 1,800 launches and
checked 116,100 measured replies. The earlier handoff runs used different
builds. The comparison here includes both the worker and owner changes
relative to shipping. It cannot isolate the effect of the extra yield.

Cells count earlier / later / within the spread. Each comparison uses
one candidate and two runs of the same shipping build. A difference
must exceed the gap between both controls on **each** side.

| Event | First | Repeat |
| --- | ---: | ---: |
| Reply, 1 queued | 1 / 2 / 9 | 2 / 2 / 8 |
| Acceptance, 128 queued | 5 / 1 / 6 | 7 / 0 / 5 |
| Front handler, 128 queued | 1 / 4 / 7 | 1 / 7 / 4 |
| Reply, 128 queued | 2 / 1 / 9 | 1 / 7 / 4 |
| Last handler, 128 queued | 3 / 3 / 6 | 0 / 2 / 10 |

### Who used the CPU?

Full queue, shipping → candidate. Take the median across processes
of each process's median and p95 for reply, and mean per launch for
CPU and managed allocation. The client measures its own process CPU.
Server allocation covers the whole cycle. Registration alone used
45,200 bytes per launch at the median in both builds.

| Run and reader | Reply µs | Reply p95 µs | Server CPU ms | Client CPU ms | Server bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| First shared | 1430 → 2367 | 5012 → 7029 | 24.22 → 30.05 | 6.95 → 7.72 | 2,831,468 → 2,828,037 |
| Repeat shared | 868 → 828 | 5283 → 4931 | 23.46 → 26.93 | 7.22 → 7.32 | 2,826,791 → 2,831,591 |
| First separate | 460 → 482 | 3784 → 4030 | 27.76 → 28.41 | 7.73 → 8.52 | 2,820,492 → 2,825,201 |
| Repeat separate | 319 → 499 | 1739 → 6254 | 23.42 → 29.22 | 6.76 → 8.42 | 2,818,565 → 2,822,976 |

The shared reader entered receive after the write started in 52 of 300
candidate launches and 85 of 600 controls at full queue. The separate
reader always entered by write start. The timestamps include scheduling
delays and cannot identify runnable time or transport cost. This is
a .NET listener startup comparison only.

## What did we check?

[The variant](variant.py) changes the first-accept experiment only on
success. It forces the owner's continuation off the launch stack before
the second signal. The [capture](capture.py) uses the original synchronous
publication marks around the irrevocable first decision. In the shipping
build those marks still cover the one shared decision. In the candidate
the separate follower marks can follow return to the host, but both must
precede the join. With a full queue the listener returned before the
broadcast even began in 491 of 600 launches.

[Replay](replay.py) retains the original slot, handoff and process checks.
If worker zero served the front GET on its first socket, no other
handler could enter before the broadcast. [Lean](Front.lean) proves
the exact range of earliest entry given that one lower bound and the
front entry. Equal timestamps are allowed. The possible time of another
handler is an abstract bound. For one request the existing rule also
requires equal first and last entry. The proof assumes registration,
correct worker attribution and a common clock.

Reviewer independent_wave found two edits to [one launch](review.jsonl#L2)
that passed the original replay. Moving first entry to publication, or
moving both follower marks to join, let some other handler run before
any follower could have started. The [tests](test_release.py) now reject
both. Moving the end of broadcast within the legal interval can still
pass. Consistent clocks do not authenticate a trace.

[The stop probe](stop.py) held publication through cancellation of one
pending accept. Reviewer native_build ran both listener modes, two and
128 slots and three signal choices. Even a false decision to every
follower gave the expected final stop result. Reading the decisions
caught it. Omitting the broadcast left followers waiting after the only
publication site. The probe observed that state before releasing them
for cleanup. [TLC](model/) checks these orders for two workers. It
also admits a follower dispatching first.

## Where did the simulation fail?

The timed variant **failed** the unchanged
[accept capacity check](../../../../../../../tests/server/simulation/ListenerSchedules.cs#L40-L66).
The initial run reported `listener seed 1, 00:00:00, 2 slots: wrong accept capacity`.
An isolated rerun reported `listener seed 0, 00:00:00, 4 slots: wrong accept capacity`.
Keep both failures. Which seed fails can vary.

The simulator drains its [own queue](../../../../../../../tests/library/csharp/ScheduleContext.cs)
before checking that every slot attempted an accept. The owner's
`ForceYielding` continuation can run on the thread pool outside that
queue. A drained queue no longer establishes that publication finished.
As a control, [lifecycle.py](lifecycle.py) added only
`ContinueOnCapturedContext` to the owner's await. All 1,000 schedules
then passed, with 4,503 accepts, 256 retries, 500 drains and 500 timeouts.
This changes where the continuation runs under a custom context.
We did not time this control or establish a lost slot in the live listener.

The original candidate passed the registration, rollback, held-worker,
replacement and stack checks. Skipping the worker yield ran a handler
or host retry timer inline. Both owner variants passed the 48 live
admission trials with Lean replay and the extra-worker controls. Releasing
the extra worker only after stop still hid it from the public schedule.
These checks use the parent harnesses' temporary projects. The GC
measurements above apply to the timed binaries only.

## Reproduce

From the repository root use Linux, SDK 11.0.101, Lean 4.19, Python
3.12 and the pinned TLC jar. The host allowed four CPU equivalents.
Listener CPUs were 0–1 and readers used either 0–1 or 2–3.
The namespace launcher was denied here. We coordinated exclusive
ephemeral loopback ports and ran the live checks serially.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.slot_start.front.first_accept.followers
d=tests/server/shutdown/slot_start/front/first_accept/followers
python -B -m unittest "$p.test_release"
python -B -m "$p.model.check"
for series in first review; do
    python -B -m "$p.replay" "$d/$series.jsonl"
done
python -B tools/netns.py python -B -m "$p.stop"
# Both original runs failed at the capacity assertion. Preserve the exit codes.
python -B tools/netns.py python -B -m "$p.lifecycle"
python -B tools/netns.py python -B -m "$p.lifecycle" --listeners-only
python -B tools/netns.py python -B -m "$p.lifecycle" --listeners-only --captured

out=$(mktemp)
python -B tools/netns.py python -B -m "$p.capture" >"$out"
python -B -m "$p.replay" "$out"
```
