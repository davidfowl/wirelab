# Where did the new Blood client wait?

Keep [all earlier losses and tail waits](../watch/batch/qualification/parked/cadence/dispatch/).
On the current Blood listener, split clients hold the beginning of the
next GET across each requested 30 ms pause. They cannot be retired like
idle clients. With eight places and eight such owners, a ninth client
can have a complete GET queued for over one second even if every worker
runs promptly. Predict a long delay before acceptance and little delay
between acceptance and a worker's first visit. Repeat with a ninth
place as a capacity control. Keep all eight clients and all their GETs.
Apply the same clocks to the 2,048-reply workload with reconnects.

Keep the [ordinary progress tests](../busy.py) and their limits. Count
every complete first reply at or beyond one second separately. Use
time from connection attempt to verified receipt including any client
delay. Record both actual receipt and a lower bound independent of the
new client's scheduling. Compare unmodified and traced native examples.
A larger deployment limit cannot qualify the eight-place build.

## A full table can outlast the deadline

All eight original clients finished all 41 replies in every run.
In all four eight-place runs even the earliest attempt to send the
last suffix happened **after** the new client's one-second target.
Every owner kept its original socket through that suffix. This is a
capacity constraint in this workload. An earlier worker handoff
alone cannot make the first place free.

The public setting `connections` determines how many clients can
hold a place. One spare place removed the delay in this control
while the worker count stayed at eight. Size for the maximum number
of simultaneously held prefixes **plus** any new clients that need
immediate admission. This is only a necessary capacity bound.
Another partial request can use the spare. Workers and the client
still need time to run. These runs do not change the default 512
places or the eight-place qualification tests.

All times are ms from the new client's connection attempt except
the worker and receipt columns, which are successive intervals.

| Run | Places | Build | First owner starts last suffix | Accept | To worker | To receipt | Total |
|---|---:|---|---:|---:|---:|---:|---:|
| First | 8 | Plain | 1,526.068 | — | — | — | 1,569.429 |
| First | 8 | Trace | 1,226.317 | 1,239.986 | 0.026 | 8.334 | 1,248.346 |
| Reverse | 8 | Trace | 1,038.161 | 1,039.218 | 0.101 | 0.180 | 1,039.499 |
| Reverse | 8 | Plain | 1,165.092 | — | — | — | 1,166.761 |
| First | 9 | Trace | 1,391.207 | 0.196 | 0.107 | 0.155 | 0.458 |
| First | 9 | Plain | 1,613.442 | — | — | — | 6.592 |
| Reverse | 9 | Plain | 1,804.744 | — | — | — | 5.547 |
| Reverse | 9 | Trace | 1,148.668 | 0.424 | 0.083 | 0.452 | 0.959 |

The [driver](capture.py) uses the existing
[split request sequence](../../../../../library/idle_slots.py).
Each write but the last includes the first byte of the next GET.
[Replay](replay.py) checks the client suffix order, pauses,
reconnections and replies. It associates each worker with the
accepted source port via the place number and the exact accept
clock copied to that guest. With eight places it also checks
the last suffix on the particular connection the waiter replaced.
With nine places the waiter used a spare in both traces.

[Two native hooks](build.py) observe the attempt that succeeded.
`A` brackets the nonblocking accept after taking a place. Its
second clock is the listener's existing timestamp before registration.
`W` records the first worker about to enter `visit_guest`. The
interval between them includes registration, poll readiness and
waiting for client input and scheduling. The last interval includes
serving the request, transport and client scheduling through receipt.
We have no clock for the kernel enqueue or wire delivery.

In the two eight-place traces the interval from the client's
successful send return to the **start** of the successful accept
alone was 1,239.381 and 1,032.447 ms. This lower bound excludes
the client's initial scheduling and its delay before reading.
RFC 9112 §9.5 permits asynchronous closure. Keeping in-progress
heads and meeting a one-second admission target when an idle peer
can yield its place are [local policy](../../../../../../spec/CONNECTIONS.md).
The saturated split test checks progress with no such idle owner.

## A late reply can have several causes

Under fixed work, each of 16 clients completes 128 verified GETs
on eight places. A reconnect is allowed after an announced close.
[A lost request or an unannounced EOF](../../check.py) fails the
check even if a subsequent attempt restores the reply count.
[The cost check](../gap/identity/cost.py) requires all 2,048 replies
in 60 seconds. The one-second count below is an additional observation.

| Run | Build | Admissions | At least 1 s | Max ms | Requests lost | EOF before send | Server CPU ms | Client CPU ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| First | Plain | 359 | 0 | 650.878 | 0 | 0 | 357 | 906 |
| First | Trace | 396 | 3 | 1,193.181 | 3 | 6 | 967 | 2,711 |
| Reverse | Trace | 418 | 0 | 650.461 | 1 | 0 | 1,232 | 2,082 |
| Reverse | Plain | 396 | 2 | 1,069.490 | 2 | 0 | 1,115 | 2,668 |

The slowest first reply in the first trace took 475.745 ms to accept,
21.818 ms to reach a worker and 695.618 ms more to verify at the
client. The longest interval from acceptance to a worker was on
a different connection. Of 546.845 ms, 543.862 ms elapsed before
the client even started the first write. Counting the whole interval
as worker delay would assign client time to the server.

For each of the four **lost sends with server clocks**, the next
client in the same place had already been accepted before the
sender woke. These senders overslept by 214.242–704.035 ms.
They then took 0.003–0.733 ms to start the write and 0.053–11.408 ms
more to return from the write call. All six observed EOFs also
followed replacement before wake. In three cases the replacement
was accepted even before the requested wake time. In the other
three, acceptance after the target is consistent with retirement
before the target. Only an upper bound on departure is available.
We have no server clocks for the two plain losses. These are
observed orderings, with no causal attribution to host contention
or the worker policy.

The first and reverse series shared a busy host with other builds.
Repeating just the fixed workload after the competing compilers
left CPUs 0 and 1 gave zero losses, EOFs or one-second misses on
both builds. Across 399 ordinary and 389 traced admissions the
respective maxima were 358.066 and 355.258 ms. The timing lock
excluded other cooperating workload runs. Two offline Python
reports overlapped the first two seconds of the ordinary retry.
This repeat cannot clear the other three failures. The next server
experiment should record the departure clock and the last queued
write around the same reuse attempt. A faster first dispatch alone
does not address observed early replacement. A [follow-up](retire/)
brackets the final poll and turnover against the target and actual
send, then checks the effect of a later idle deadline.

## Check the bounds

[Lean](First.lean) separates three nonnegative intervals, proves
the lower bound after a successful client write, and gives the
occupancy result for any positive finite capacity. That result
assumes the retained socket holds the same place until its last
suffix starts. It also proves that a new accept before the old
client wakes bounds departure before its next attempt. The clock
calculation runs on the same 398, 420 and 389 traced first replies
checked by the Python replay. The model assumes one monotonic clock,
one server per run, unique loopback source ports and a single
worker entry before each first reply. Tracing itself adds work.

[TLC](model.py) explores two prefixes with no spare (19 states)
and one spare (27 states). A [release](Places.tla) consumes
a completed prefix. Under weak fairness of the finite sequence
of actions, a worker eventually visits. Giving the model a spare
falsifies the claim that one incumbent must finish first. Early
release, overbooking and a visit before acceptance violate safety.
The first model deadlocked after everyone finished. A terminal
stutter now represents completion. Removing it retains that
counterexample. TLC has no duration or network model.

[Controlled edits](test_first_accept.py) remove or duplicate
a worker, reverse an accept and a worker, accept before the last
suffix, erase a failed verdict or charge all time through acceptance
to the interval after the client wrote. These changes fail.
Consistently rewriting a trace and its dependent counters could
still pass. No server event authenticates an ordinary client log.

## Reproduce

Use Linux x86-64, Blood 0.0.19, Python 3.12, Lean 4.19 and TLC
2.19. Sources at [7af98fc2](https://github.com/davidfowl/wirelab/tree/7af98fc2)
use the shipping Blood example at 2391602a. The [plain build](build.py)
copies it unchanged. The diagnostic uses the existing address
provider with no address cap to record ports. Both use the same
eight workers. The first two captures and combined replay exit 1
on the recorded failures. Save all the output.

```bash
source env.sh
m=tests.server.admission.handover.window.first_accept
python -B -m unittest "$m.test_first_accept"
TLC_JAR="$PWD/../scratch/tla2tools.jar" python -B -m "$m.model"
python -B -m "$m.replay"

set -o pipefail
w=$(mktemp -d)
python -B -m "$m.build" "$w"
mkdir -p ../scratch/wire
run_first_accept() {
    flock ../scratch/wire/timing.lock taskset -c 0,1 python tools/netns.py python -B -u -m "$m.capture" "$w" "$@" | gzip -n
}
run_first_accept >"$w/first.jsonl.gz"
run_first_accept --reverse >"$w/repeat.jsonl.gz"
run_first_accept --cost-only >"$w/cost.jsonl.gz"
python -B -m "$m.replay" "$w"
```

This host denied network namespaces. We used serial ephemeral
loopback under the shared timing lock with CPU 0 for the client
and CPU 1 for the server. The [first](first.jsonl.gz) and
[reverse](repeat.jsonl.gz) runs reverse both build orders.
Reviewer `root` rebuilt the trace (`f7fa08e1`), reused the plain
binary (`8ce80654`) and independently captured the reverse run.
At c4f8b6a5 the reviewer reproduced eight tests, both Lean
comparisons, the three failures, both TLC checks and five controls.
The [fixed-work retry](cost.jsonl.gz) called the same sample
function directly. No sustained load or release qualification.

## How long did the listener have a free place?

The latest request on each original socket starts with a partial head.
Those eight heads must keep their places. With 39 pauses of exactly 30 ms
and a 200 ms head start, only 30 ms remain for all other work before the
ninth client misses its one-second target.

[First.splitFloor](First.lean) gives a schedule on which no listener
optimization can meet that target. If each of those pauses lasts at least
31 ms on all eight sockets, the head start is at most 200 ms and no place
changes hands before its final suffix, the waiter needs at least
39 × 31 − 200 = **1,009 ms**. These are hypotheses about the schedule.
Lean does not predict how long the kernel will suspend a client.

The [vacancy probe](vacancy.py) timestamps the change from zero to one
vacant places under the table lock. The first successful accept after
the eight owners must belong to the waiter. The replay checks the order
of the earliest final send attempt, vacancy, accept, first worker visit
and verified reply. It can then separate time at capacity from time
spent dispatching work. The timestamp is observed after the slot is
released. Instrumentation and client scheduling affect these measurements.

Run on Linux with CPUs 0 and 1. The ordinary executable has no probes.
The ninth place gives immediate capacity. Charge that run from connection
attempt. With eight places, charge from the earliest final send attempt
on ordinary builds and the first vacancy on the probe. One second or
more fails. [Keep the full elapsed time](../#which-clock-decides-the-result)
in each case, including every miss in historical runs below.

An initial replay on each build reported a replacement before the
original final reply. The loop timestamp included reconnecting. We
now record verification before reconnecting, check it falls between
sending and the end of that iteration, and keep the old conservative
check for captures without that timestamp.

```sh
source env.sh
(cd examples/blood && blood build -o hello)
work=$(mktemp -d)
module=tests.server.admission.handover.window.first_accept
lean -DwarningAsError=true tests/server/admission/handover/window/first_accept/First.lean
python3 -B -m unittest "$module.test_first_accept"
python3 -B -m "$module.build" "$work" vacancy
python3 tools/netns.py taskset -c 0,1 python3 -Bu -m "$module.vacancy" \
    "$work/vacancy/examples/blood/probe" --ordinary examples/blood/hello
```

### How much did the integrated listener wait?

With the integrated build on 29 December, the ordinary eight-slot run
took 1,001.783 ms and charged at most 1.534 ms after release. The
nine-slot control took 3.044 ms. The probe on a separate run observed
1,162.238 ms before the first vacancy, 0.092 ms to accept, 1.314 ms
to the first worker visit and 0.283 ms through verification. All three
runs kept 328 original replies each. The probe SHA-256 was
`4834d3a07916a9cfc2d71df29074925e1187e4477c7865d6333ce79274046da3`.
The two eight-slot runs missed the one-second end-to-end target.

### Server RC1 measurements

Two repeats on [819e2e5d](https://github.com/davidfowl/wirelab/tree/819e2e5d66ccda912ffbd5668a054c409a16862b)
during other builds preserved all 328 owner replies in each ordinary run.
Both runs failed the eight-place check. Each row has three separate runs.
Times are milliseconds from the waiter's connection attempt for the
ordinary runs and the first traced interval. The last three columns are
successive intervals on the traced eight-place run.

| Repeat | Ordinary, 8 | Ordinary, 9 | To first vacancy | Vacancy to accept | To worker | To verified reply |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 1,234.823 | 76.198 | 1,581.688 | 0.032 | 0.116 | 4.110 |
| 2 | 1,301.252 | 0.398 | 1,376.858 | 0.025 | 0.193 | 7.580 |

Both traces crossed the deadline before any place became free.
They leave the behavior on a quiet host open. The ordinary example
had SHA-256 `9920a73c4b4a266c89ac6e8782289299fe357b3c0db9a84d1f5a89a1fb427f21`
and the instrumented copy had
`71ef723020e6ac56946a0df348d23022236a5cd287fae5662873ef4f348aea3b`.
