# Where did the time between acceptance and session entry go?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Previous candidate](../)

Keep the [local launch contract](../../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready).
Every slot must register and the launcher must own the group before
publishing success. A synchronous accept must never run a handler or
a retry timer on the launcher's stack. Check the same two shipping
controls and first-accept candidate on one and 128 prequeued GETs.

The candidate lets worker zero accept on the launcher and yield before
serving. Timestamp just before and just after that await on the slot
that actually handles the front request. Save the launching and resuming
thread identities. The interval includes scheduling and preemption.
It cannot identify exactly when the thread pool enqueued the work.

Expect the yield to account for most of the candidate's delay between
acceptance and session entry. Separate work on either side, and keep
reader wakeup, response receipt, last dispatch, CPU and managed allocation
visible. An earlier accept alone gives no reason to change the listener.

## What took the time?

**Keep the asynchronous shipping gate.** In 1,153 of 1,200 measured
candidate launches the interval around the yield exceeded half the
time from accepting the first socket to entering its session. Worker
zero handled that socket in every candidate launch. Each time it took
the first timestamp on the launcher and the second on a different
managed thread. The candidate took longer from acceptance to session
in all 48 comparisons against two shipping processes.

For 128 queued GETs, the candidate accepted the socket earlier in
11 of 24 comparisons. The client got its first reply earlier in **zero**,
later in ten and within the spread in fourteen. With one GET it got
the reply earlier once, later ten times and within the spread thirteen
times. The last handler with 128 GETs started earlier four times and
later four times. Keep the [earlier mixed results](../) and the
[budget decision](https://github.com/davidfowl/wirelab/issues/234) open.

### How large was the yield interval?

Cells give the [first run](first.jsonl) / [independent repeat](review.jsonl)
on the same shared Linux host. The first run used the probe committed
in c059f867 against 88b98338. Reviewer `independent_wave` rebuilt
e5b13390 separately. Both preceded the C# length reader change in
0429345a. The timings describe these two builds only. The three medians in each row are computed
independently across the candidate launches. The counts compare
intervals within each launch, counting an exact tie as a negative.

| GETs | Reader CPU placement | Majority out of 150 | Before await µs | Around await µs | After await µs |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1 | Shared | 143 / 147 | 0.27 / 0.26 | 43.60 / 26.05 | 5.07 / 4.08 |
| 1 | Separate | 148 / 145 | 0.30 / 0.26 | 48.00 / 30.51 | 5.06 / 4.39 |
| 128 | Shared | 142 / 145 | 0.57 / 0.72 | 56.43 / 59.35 | 8.46 / 8.55 |
| 128 | Separate | 142 / 141 | 0.75 / 0.77 | 60.63 / 66.97 | 9.17 / 8.95 |

### What did the front client observe?

The [existing comparison](../../placement.py) rotates the candidate
through all three positions on CPUs 0–1. The reader either shares
those CPUs or uses 2–3. Each process keeps five warmups and 25 measured
launches per queue size. Each series has 36 processes and 116,100
checked measured replies, including Date, body and EOF. The reader
entered receive after write start 56 / 58 times across all 1,800
measured launches per series. Receipt preceded write resumption 116 /
109 times. Neither timestamp isolates transport time.

For 128 queued requests, each entry shows shipping → candidate.
Reply and p95 columns give medians over per-process observations.
CPU and managed bytes are per launch.

| Series | Reader | Reply µs | Reply p95 µs | Server CPU ms | Managed bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| First | Shared | 641 → 1,711 | 4,842 → 5,761 | 24.28 → 23.57 | 2,823,134 → 2,832,532 |
| Repeat | Shared | 627 → 639 | 4,888 → 5,713 | 27.43 → 25.81 | 2,820,725 → 2,823,914 |
| First | Separate | 480 → 584 | 3,671 → 4,492 | 30.13 → 34.72 | 2,823,205 → 2,828,689 |
| Repeat | Separate | 529 → 708 | 3,561 → 5,558 | 34.30 → 34.41 | 2,822,770 → 2,819,390 |

Both instrumented builds used 45,200 bytes in the registration bracket.
The extra slot fields and stores affect both builds. Only the candidate
takes the two yield timestamps and thread IDs. The record arrays are
allocated outside the managed allocation bracket and inside the CPU
bracket. These costs and host noise limit comparisons with older
probes. The [earlier split signal](../../#which-change-helped)
avoided this yield but failed to improve both full-backlog passes.
Neither design has a repeatable advantage. The outstanding decision
needs an explicit startup budget for the intended deployment.

## What was measured?

[Capture](capture.py) modifies only disposable copies built with
[the existing registration driver](../../registration.py).
The first client sends `Host: head`. The other clients use `Host: test`.
Each slot records its index, thread IDs and clock marks. Only the front
request copies them into the listener's marks at response time, before
the worker can accept another connection. The harness reads those marks
after joining the workers. Different slots can finish in any order.

Each `handoff` array contains the slot index, launcher thread ID, managed
thread IDs before and after yielding, offsets from acceptance to both
sides of the await, and acceptance relative to listener start in ns.
The dedicated launcher stays on one thread per process. The ordinary
build has no yield. An alternate slot may serve the front request.
[Replay](replay.py) includes those launches in the denominator and
all existing latency comparisons. A slot-zero retry could consume the
yield before the successful accept. Missing marks on that path would
make this interval check inconclusive.

[Lean](Interval.lean) checks the split and proves the two decisions
equivalent on ordered clock offsets. Python compares twice the await
duration against the whole interval. Lean compares the await duration
with the sum of the two outside portions. Replay compares the decisions
for every observed yield and keeps [the previous six comparisons](../measure.py).
Both use the same recorded observations. Neither authenticates clocks
or verifies the compiler. The [two-worker model](../model/) still applies
because the probe adds observations without changing either signal.
The [forced checks](../stack.py) cover a synchronous accept and retry.
Skipping the yield can run application code or a host timer inline.
Managed thread identity alone cannot establish that stack property.

Reviewer `native_build` identified two ways to lose attribution. A
different slot could disappear from the totals, and records from
different launches could swap. [Controls](test_interval.py) now count
the other slot, reject a changed launcher within a process and check
the matching acceptance offset. Equal offsets still permit a swap.
These are .NET-specific measurements. Blood and native Rattle do not
use this continuation.

## Reproduce

Use Linux with CPUs 0–3 available, SDK 11.0.101, Lean 4.19 and the
pinned TLC jar. From the repository root run the following.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
d=tests/server/shutdown/slot_start/front/first_accept
p=tests.server.shutdown.slot_start.front.first_accept
python -B -m unittest "$p.handoff.test_interval" "$p.test_measure"
lean -DwarningAsError=true "$d/handoff/Interval.lean"
python -B "$d/model/check.py"
python -B tools/netns.py python -B -m "$p.stack"
for series in first review; do
  python -B -m "$p.handoff.replay" "$d/handoff/$series.jsonl"
done
out=$(mktemp)
python -B tools/netns.py python -B -m "$p.handoff.capture" >"$out"
python -B -m "$p.handoff.replay" "$out"
```

The recorded runs used exclusive ephemeral loopback ports because this
host denied network namespaces. They ran separately from each other and
from the [native builds](../../../../mixed_clock/decision/affinity/).
