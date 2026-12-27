# Does work before the poll count twice?

## Expected behavior before measurement

Start from the [full workspace trial](../). Keep the local protections
for asynchronous close (RFC 9112 §9.5). With eight idle owners and
eight queued GETs, each of the eight replies must finish in less than
one second from its own connection attempt. Retire only the eligible
oldest owner per turn. Keep both polls, the 50 ms grace, the 100 ms
turn interval and every successor check.

A relative wait should cover the **remaining** time to an absolute
deadline. The generated watcher already samples the clock again after
checking for a vacancy and refreshing the table deadline. As a
control, delete **only** that second clock read. Keep the deadline
refresh. The shipping watcher and this disposable one differ.
Expect work during the first scan to reduce the requested
wait by up to that wait, leaving an infinite wait unchanged. Ask the
watcher to wait 35 ms after the first positive scan as a control. If the
poll runs to timeout the old clock can add this work on every turn.
Readiness can interrupt a poll. The arithmetic guarantees neither
an actual wake nor a reply. Keep the ordinary eight-place burst,
the held case, both orders and all earlier failures.

## What the clock fixed

**Keep the refresh in the candidate.** Without it, both uninstrumented
runs with the extra work missed the deadline. With it, both passed.
The same change could not guarantee timely replies. Both instrumented
runs with the hold still missed. The original full-workspace failures
remain open. No shipping change.

Each cell shows the worst individual interval in ms, with the
number late in parentheses. Both orders used the same executables.
All 16 bursts closed the eight incumbents and verified a successor
on all eight replacements.

| Work after noticing demand | First, early | First, refreshed | Reverse, early | Reverse, refreshed |
| --- | ---: | ---: | ---: | ---: |
| Ordinary | 877.757 | 756.327 | 907.109 | 858.017 |
| Request 35 ms | 1,107.045 (1) | 854.931 | 1,123.707 (1) | 749.814 |
| Ordinary with trace | 767.913 | 760.386 | 758.493 | 880.143 |
| Request 35 ms with trace | 1,275.772 (2) | 1,234.372 (3) | 1,427.590 (3) | 1,071.644 (1) |

The [first](first.jsonl) and [reverse](reverse.jsonl) observers
agree on the mechanism. In the held traces the early clock asked
for another 50 ms on every first positive scan. The refreshed clock
asked for 10.361 ms on average going forward and 12.817 ms in
reverse. In the idealized schedule of eight 35 ms holds, eight
graces and seven intervening waits, the early clock spends 1,030 ms
before serving the last request. With refresh it spends 750 ms.
Early readiness, later scheduling, work and the initial scan phase
can change both totals.

## Where did the deadline expire?

Take just three clients from the held traces. Each row starts at
that client's connection attempt and ends after checking the reply.
A one-second budget can run out at three different stages.

| Run and client | Accepted by ms | Worker entry ms | Verified by ms |
| --- | ---: | ---: | ---: |
| First, refreshed, 8 | 1,195.675 | 1,206.811 | 1,234.372 |
| Reverse, early, 6 | 994.904 | 1,078.823 | 1,251.967 |
| Reverse, refreshed, 8 | 933.240 | 994.862 | 1,071.644 |

For the first row even the initial positive scan for this turn came
at 1,097.834 ms. For the last row the worker had about 5 ms left.
The last interval includes application work, sending, network
delivery, client scheduling and checking. We have no timestamp for
the actual write or arrival in the kernel.

Clients can also start late. In reverse, on the ordinary early
trace the last client began at 200.256 ms, finished sending at
201.098 ms and verified the response at 958.749 ms from burst start.
Its own interval was 758.493 ms. The driver records both clocks.
The last sends in the two refreshed held traces finished within
0.6 ms of burst start. Each record includes client CPU for setup
through successor checks and server CPU from pressure through the
last first reply. Neither is elapsed time. The two timing CPUs
shared a host quota with other work. Trace writes, peer lookup,
code layout and scheduling can affect results. Timing differences
between builds cannot identify the cause of a previous miss.

## What the checks establish

[The recipe](build.py) starts with the complete Blood workspace and
the exact [candidate](../production.py). Its unmodified binary
matched ed61d986. The early build removes the clock read after
make_room in keep_watch. This can also affect a retry after an
accept error. The control asks an empty poller to wait 35 ms.
Its open and wait can fail. The traced interval from scan to poll
entry includes that request and other work. Each held interval
covered at least 35 ms. No such internal observation exists on the
uninstrumented builds.

[Capture](capture.py) runs the existing burst and records its time
origin. The [instrumentation](instrument.py) reuses the first-accept
probe. It joins clients by loopback port, then workers by slot and
accept timestamp. It stores client indices in place of port numbers.
The join assumes unique ports, common monotonic nanoseconds on one
Linux host and a unique accept stamp per reuse of a slot.

* N records a positive scan and T confirms demand. R brackets the
  last readiness check and vacancy. A records the accept attempt
  and guest stamp. W records first dispatch before entering the handler.
* P records the scan, clock used, deadline, relative request, entry
  and return for a completed finite poll on a due scan. Other polls
  can occur before the next scan. Missing time between those events
  cannot be assigned to sleep or scheduler delay by this probe.
* [Replay](replay.py) checks all 64 replacements against their
  original owners, both grace intervals, first visits and receipts.
  Since all owners leave, the socket count alone cannot detect a
  reversal of idle priority. [Earlier rank checks](../../) remain
  necessary. This capture does not repeat the 512-place schedules.
* [Lean](Wait.lean) checks 185 finite wait calculations and proves
  the reduction for any ordered pair of samples at a fixed deadline
  in natural numbers. Assume nonwrapping clocks and correct deadline
  selection. The infinite branch is unchanged. The original handover
  and departure TLC models passed their three positive configurations
  and retained all six expected counterexamples. Neither models host
  scheduling or the poll implementation.
* [Tests](test_poll.py) corrupt the relative wait, guest and worker
  join, test equality at the deadline and show a one-nanosecond shift
  of a wake can go undetected.

## Reproduce

Blood 0.0.19 on Linux x86-64, Lean 4.19, pinned TLC and Python 3.12.
An initial attempt to share a Blood database between workspaces failed.
The recipe uses one per build. Java needed socket access for TLC.
The independent reviewer reproduced reverse order from a separate
archive of 34205c26, checking the same eight executable digests.
Network namespaces were denied here. We omitted the namespace launcher
under the exclusive loopback lock.

```bash
source env.sh
m=tests.server.admission.handover.window
r=$m.first_accept.retire
p=$r.refill.qualification.poll
python -B -m unittest "$p.test_poll" "$r.refill.test_refill" "$r.refill.qualification.test_qualification"
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m "$r.model"
python -B -m "$m.watch.batch.departures.model"
python -B -m "$p.replay"
```

Archive replay exits 1 with 11 late replies. Keep both captures
even when the live commands return 1. The printed turn columns give
the client number, time to notice, requested wait, confirmation
lateness beyond grace, time to accept, accept to worker and worker
to receipt in ms. For a new finite run use a fresh output folder.

```bash
out=$(mktemp -d)
mkdir -p ../scratch/wire
python -B -m "$p.build" "$out" fresh_hold early_hold early fresh
python -B -m "$p.build" "$out" fresh_hold_trace early_hold_trace fresh_trace early_trace
clock_trial() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py \
        python -B -u -m "$p.capture" "$out" "$@"
}
clock_trial > "$out/first.jsonl"
clock_trial --reverse > "$out/reverse.jsonl"
python -B -m "$p.replay" "$out"
```
