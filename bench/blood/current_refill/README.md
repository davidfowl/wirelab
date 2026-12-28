# Can a fresh queue check protect a returning Blood client?

## Expected before measurement

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows an idle connection to close. The [local policy](../../../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot)
requires a full listener and a waiting connection. In #303 one
stable waiter should displace only one eligible owner, even at 24
places where a turn can spend three. With zero waiters keep everyone.
With two admit both. Verify another GET on every survivor and newcomer.
Require each reply in strictly less than one second from connect.

Compare the shipping listener at e97c1911, a disposable port of the
[guarded refill](https://github.com/davidfowl/wirelab/commit/79bc6b98)
and that port without the in-loop queue check. Expect 3, 1 and 2
retirements for a single arrival at 24 places. An unsuccessful accept
should leave an empty seat and stop the last arm. At eight places
all three should agree. Keep the new served-request decision, final
read, announcement, 100 ms claim and 50 ms second check.

Check the ordinary crowded, full and paired phases separately. Preserve
every original verdict. A fast newcomer cannot compensate for a lost
reused request. Check a returning owner against the arrival too.
A passing count alone cannot identify which client was displaced.

## What changed for the client?

One new client took three places on the shipping build. Checking
the queue once per retirement saved two existing connections. With
the same first check but no in-loop check, the listener closed a
second owner before an unsuccessful accept stopped it.

| 24 places, one arrival | Owners closed | Verified follow-up GETs |
| --- | ---: | ---: |
| Shipping | 3 | 22 |
| Guarded refill | 1 | 24 |
| Refill without the last check | 2 | 23 |

Both [forward](forward.jsonl) and [reverse](reverse.jsonl) runs
produced those results. At eight places all three closed one.
Across 8, 16 and 24 places with zero, one and two arrivals the
candidate passed 18/18. Stock displaced eight extra owners across
both orders, the omission six. The existing general socket check
accepted all 54 rows. The stricter displacement check rejected
both series. [Replay](replay.py) requires those failures.

Each cell below covers nine bursts in one order. CPU sums use
process clocks from immediately before the first connect through
response verification, excluding survivor checks. Peak is the
largest listener high-water mark. The client runs on CPU 0 and
listener on 1. These are short samples on a shared host.

| Build and order | Slowest admission ms | Server CPU ms | Client CPU ms | Peak KiB |
| --- | ---: | ---: | ---: | ---: |
| Stock forward | 301.25 | 3.93 | 5.27 | 2600 |
| Refill forward | 301.18 | 3.48 | 7.14 | 2632 |
| Omission forward | 301.33 | 4.11 | 5.33 | 2584 |
| Stock reverse | 200.73 | 3.75 | 4.71 | 2584 |
| Refill reverse | 295.01 | 3.26 | 5.91 | 2572 |
| Omission reverse | 298.62 | 3.56 | 5.35 | 2588 |

In eight separate owner returns, the oldest client woke 0.11–0.84 ms
after its scheduled 120 ms return. Each got its reply announcing
closure. The waiting GET finished within 212 ms. The two ordinary
builds also passed crowded, full and paired in both orders on shared
CPUs 0 and 1. No fresh or reused request failed, no EOF was noticed
before sending and no pair was cut. Slowest reported admission was
345.90 ms. These short phases never exercised the 100-request share.

The [always-early check](../../../tests/library/idle_slots.py) did.
All three builds announced the first close at 100. The newcomer
finished 101–108 ms **after the first owner reached its share**.
This workload measures a different interval from connect-to-reply.
[Two separate 512-place runs](boundary.jsonl) on refill admitted
eight and 65 arrivals within 79.30 and 328.93 ms respectively.
Each verified 512 follow-up GETs and the original prefix check.
Keep the [previous setup, order and busy reuse failures](https://github.com/davidfowl/wirelab/tree/4b39adf8/bench/blood/one_waiter/listener).
Client reply order can [differ from server idle order](https://github.com/davidfowl/wirelab/tree/8f859e7e/bench/blood/one_waiter/listener/order).
These trials cannot explain those failures. This first series used disposable builds.

## What is connected?

[Build](build.py) applies the [watch change](watch.patch) and the
[worker decision](../return_seat/build.py) in an archive only. At
e97c1911 the worker still checks for buffered bytes and does a final
read before its share runs out. Only the second queue probe inside
the turn differs between refill and the omission. The change belongs
to Blood's room table and worker claim. C# and native Rattle have
separate admission paths and remain outside this comparison.

* [Lean](../one_waiter/Turn.lean) proves the one-turn count under
  stable demand, no competing departure, successful available accepts
  and an empty place after a failed accept. Replay compares all nine
  projections with each build in each order.
* [Vigil](../../../vigil/models/refill.vigil) checks one confirmed
  turn, one waiter, all owners quiet, one watch, no delays, at eight
  and 24 places. Both mutants fail only at 24. The 12 judged traces
  use client observations of closed sockets after settling. These
  connect the count alone. No retirement instant, internal queue state
  or identity follows from it.
* TLC explored [68 states](../return_seat/Seat.tla) for the worker
  race and [146](../../../tests/server/admission/handover/window/watch/batch/departures/Admission.tla)
  for four slots with a limit of three. The negative controls still
  give witnesses. Assume distinct move stamps and no counter wrap.
  The native claim predicate check covers 36 cases. Neither model
  verifies the compiled loop, socket stability or real-time fairness.
* Reviewer `refill_check` independently rebuilt [f92a73c3](https://github.com/davidfowl/wirelab/commit/f92a73c3).
  All hashes matched. Of 161 Blood inputs only room and idle changed.
  Reverse 24/1 and 8/1, Lean, both ordinary handovers and all three
  always-early checks reproduced. The 512-place runs and scheduled
  returns remain single-operator observations.

## Reproduce

Linux x86-64, Blood 0.0.19 (5e13f0cd), Lean 4.19.0, pinned TLC_JAR,
Git history including e97c1911. Build first. Use tools/netns.py for
listeners or coordinate exclusive ports if namespace creation fails,
as it did here. The capture commands return 1 on any missed target,
including the expected excess closures. Inspect both files with
replay. Hashes are pinned to the recorded toolchain.

```sh
source env.sh
m=bench.blood.current_refill
out=$(mktemp -d)
python -B -m "$m.build" "$out/blood"
for order in forward reverse; do
  taskset -c 0,1 python -B -m "$m.capture" "$out/blood" "$order" > "$out/$order.jsonl"
done
taskset -c 0,1 python -B -m "$m.boundary" "$out/blood" > "$out/boundary.jsonl"
python -B -m unittest "$m.test_replay" bench.blood.one_waiter.test_replay
python -B -m bench.blood.return_seat.model
python -B -m bench.blood.return_seat.decision
python -B -m tests.server.admission.handover.window.watch.batch.departures.model
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants vigil/models/refill.vigil
# Omit "$out" to check the committed recordings.
python -B -m "$m.replay" "$out" > "$out/refill.trace"
vigil/bin/vigil judge vigil/models/refill.vigil "$out/refill.trace" --unit ns
```

## Follow-up expectation for the second waiter

After an owner announces a close, the next queued connection can
displace another owner before its scheduled 350 ms return. Repeat the
[ordinary return](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/trace)
and preserve all failures. Add the existing 600 ms lower bound on
the idle age of the oldest peer if a handover occurred during its
idle interval. Apply it at each scan and at commitment. Do not skip
the oldest. Preserve the existing patience check. Without a move,
the extra bound must have no effect. Expect the return to succeed
and the tenth reply within one second. Test a quiet peer as well.
The one-second variant should miss the latter deadline. A scheduled
950 ms attempt and a 350 ms wake held for 600 ms can both miss reuse.

### The waiter can be fast because the wrong client paid

When eight places fill, a ninth client sends half a GET. The first
owner announces its last reply. A tenth client queues. The second
owner intends to return at 350 ms. On [four ordinary starts](return-check.jsonl)
it sent within 0.16 ms of target and got no reply. Stock and refill
each failed twice. The tenth client took about 250 ms. All seven
other clients completed their follow-ups, including the split GET.
[Eight short crowded runs](crowd.jsonl) sharing one CPU with zero
or four competitors missed this failure.

After 100 ms without another handover, the existing patience check
allows a 100 ms idle age again. In [four separate traces](diagnostic.jsonl)
the listener retired that second owner **87–89 ms before its scheduled
return**. Matching the port, acceptance stamp and slot also places
the tenth connection in its seat. Checking for another waiter fixes
excess closures but cannot save the first selected owner.

[The bounded candidate](build.py) keeps an owner already idle at
handover until its idle age reaches 600 ms. A subsequent handover
does not reset that age. The ordinary patience check still applies.
The [two orders](window.py) on ordinary native builds gave these
waits from the tenth connect through the complete verified reply.

| Listener | Return at 350 ms | Waiter with return, ms | Waiter if quiet, ms |
| --- | --- | ---: | ---: |
| Stock | Lost twice | 243 / 251 | 251 / 250 |
| Refill only | Lost twice | 250 / 251 | 249 / 152 |
| Refill + 600 ms | Both announced | 300 / 339 | 651 / 652 |
| Refill + 1 s | Both announced | 339 / 339 | **1,051 / 1,054** |

Both series exit 1. The bounded build also lost both deliberately
late returns in both orders. Its [separate observation](diagnose.py)
shows the difference. For a 950 ms target it retired before the target.
When a client woke at 350 ms but held its write for 600 ms, retirement
came after the target and before the write. Neither schedule qualifies
as safe reuse. In the single-waiter control with no prior handover,
all eight runs reused eight connections. The bounded crowded phases
had at least 35 replies per client and maximum admission below 346 ms.

On bounded returns, client CPU was 53.37 / 3.13 ms and server CPU
12.61 / 1.88 ms. Peak RSS was 2,588 / 2,528 KiB. This includes setup
and survivor checks. Wave clients and server share CPU 0. The
single-waiter control splits CPUs 0 and 1. The [additional checks](gates.txt)
and [repeat](gates-repeat.txt) passed on the same bounded binary.
Split busy admission took 992.07 and 995.48 ms. That leaves less
than 5 ms on the repeat. Keep #303 open. A separate shipping change
needs the complete cross-server suite and the previous failures
remain relevant.

### Independent check and limits

Reviewer `refill_check` reproduced the stock and refill losses on
f92a73c3 and the reverse series on [992b79ce](https://github.com/davidfowl/wirelab/commit/992b79ce).
The bounded return succeeded, quiet admission took 669 ms and the
long control missed at 1,074 ms. All ordinary hashes matched.
The reviewer supplied the seven instrumented runs. A fresh build
with the [adapted tracer](diagnose.py) reproduced all three hashes
and all seven classifications. Instrumentation can move the clocks.

[Wait.lean](../../../tests/server/admission/handover/window/watch/Wait.lean)
classifies all four early decisions as eligible under stock and
ineligible under the bounded guard. Both late decisions were
eligible under that guard. Replay checks the exact helper against
the native boundary fixture. Its 75 input triples passed 300 assertions
and changing less-than to less-than-or-equal failed at equality.
The time theorem requires two timely scans, no recent move at either
scan and less than 250 ms combined scheduling and reply overhead.
The earlier TLC models address ownership only.

[Vigil](../../../vigil/models/return_window.vigil) explores a single
owner at the move, a waiter, aligned 100 ms scans and a 50 ms
confirmation without service costs or lag. At integer millisecond
ticks 999 is the last admitted delay. Both mutants are caught.
The 16 judged ordinary traces connect the return and quiet outcomes.
The original check uses nanoseconds and requires strictly less than
one second. The model cannot prove that the OS meets this deadline.

```sh
# Use the same m, out, native binaries and exclusive ports as above.
python -B -m "$m.build" "$out/blood" --windows
python -B -m "$m.diagnose" "$out/blood" build
taskset -c 0,1 python -B -m "$m.diagnose" "$out/blood" record > "$out/diagnostic.jsonl"
python -B -m "$m.check_window" "$out/diagnostic.jsonl"
for order in forward reverse; do
  taskset -c 0,1 python -B -m "$m.window" "$out/blood" "$order" > "$out/window-$order.jsonl"
done
taskset -c 0,1 python -B -m "$m.gates" "$out/blood/bounded"
p=tests.server.admission.handover
taskset -c 0,1 python -B -m "$p.clock.capture" "$out/blood/stock" "$out/blood/refill" --blocks 2 --jobs 0 4
python -B -m "$p.window.watch.boundary"
python -B -m "$p.window.watch.boundary" --mutate  # expect failure
# Replay the committed recordings, including the compressed window series.
python -B -m unittest "$m.test_window"
python -B -m "$m.check_window" > "$out/window.trace"
vigil/bin/vigil mutants vigil/models/return_window.vigil
vigil/bin/vigil judge vigil/models/return_window.vigil "$out/window.trace" --unit ns
```

### After the handler merge

[#356](https://github.com/davidfowl/wirelab/issues/356) changed the
parked upload state while this experiment was under review. Build
both examples and both public adapters from [c4b7d29c](https://github.com/davidfowl/wirelab/commit/c4b7d29c)
and keep the earlier hashes and failures above.

Both adapters passed [the receiving checks](handlers.txt) including
268 splits and 160 unfinished uploads. The prompt client was served
64 ms after the first on stock and 53 ms on bounded. [Three ordinary
handover phases](handoffs.txt) passed on both. With 24 places and
one arrival stock kept 22 connections usable and bounded kept 24.
The 350 ms return still failed twice on stock. Both bounded attempts
got announced replies. The waiter finished within 338 ms with a return
and 684 ms without. This is a focused recheck on the merged handler.
The complete two-order matrix above remains pinned to e97c1911.

```sh
after=$(mktemp -d)/blood
python -B -m "$m.handlers" "$after" build
taskset -c 0,1 python -B -m "$m.handlers" "$after" handoffs
taskset -c 0,1 python -B -m "$m.handlers" "$after" check
```

Reviewer `refill_check` independently ran the supplied c4b7d29c
executables once each, checked their hashes and verified all seven
survivors. Stock lost the return and served the waiter in 250.23 ms.
Bounded announced the last reply and served the waiter in 339.12 ms.
Each client sent within 0.12 ms of target. These ordinary binaries
do not record the final poll.

## The listener on the integration branch

At [e19c5f8a](https://github.com/davidfowl/wirelab/commit/e19c5f8a)
the ordinary Blood example and public adapter matched the bounded
build above byte for byte. The one-waiter change protects two clients
at 24 places. It does **not** resolve [#303](https://github.com/davidfowl/wirelab/issues/303).
Two different workloads still exceeded the one-second target.

[The public check](../../../tests/library/idle_slots.py) now keeps
the one arrival and the other 23 connections open for another GET.
It also checks for an announced last reply to the 350 ms return and
runs the same handover with that owner quiet. The waiter took 336.0
and 651.7 ms respectively in the cross-server run. Reviewer
`refill_check` independently rebuilt the example, verified all 24
follow-ups and saw the returning owner's announced reply with
337.467 ms for the waiter. The client started its send 0.356 ms
after target.

All 12 [altered Blood builds](../../../evidence/check-idle-slots.py)
failed their intended checks. Spending stale demand closed an extra
connection. Forgetting the move lost the returning GET with 0.37 ms
send lag. Extending protection to one second cost the waiter 1,056.41 ms.
The default tests reused 511 connections three times and preserved
511 partial heads. The 513-place control passed the free-place check
but failed saturation. The forced eight-place check retained no
extra descriptors after 400 waits and 160 connections.

### When does a place first become available?

With [split writes](split.py), each owner sends the first byte of
its next GET with the current one. It has begun a request. The
watcher cannot retire it as idle. The first 39 follow-ups each
precede a requested 30 ms pause. The waiter starts about 200 ms
into the loop. Even before accounting for scheduling and reply
time, that puts the last suffix about 970 ms into the wait.

The [unchanged check](gates.py) took **1,000.830 ms** on the
integrated example and 985.234 on its isolated repeat. The repeat
also passed 24/1 and 512/8 and 512/65, all within 298 ms.
Reviewer `refill_check` independently saw **1,022.665 ms** on an
ordinary start. A separate client trace passed at 993.229 ms.
Its first final suffix began at 992.107 ms. Neither measurement
reconstructs the missed run.

| [Matched starts](split.jsonl) | Ordinary waits, ms | Waits with client marks, ms | Earliest final suffix, ms |
| --- | --- | --- | --- |
| c4b7d29c stock | **1,000.866** / 988.327 | 988.786 / 995.625 | 988.007 / 993.903 |
| Integrated | 992.867 / **1,000.988** | 997.472 / 988.042 | 995.810 / 987.256 |

Both orders verified all 328 owner replies per start. The marked
interval after the earliest final send attempt was 0.78–1.73 ms.
This includes client, network and server time. The sleep overrun
sums the first 39 sleep intervals of that owner, including pauses
before the waiter started. Process CPU spans the whole workload.
Peak RSS is the server high-water mark. These aggregate records do
not identify the worker that released a place. Keeping the splits
prevents an idle close from masquerading as scheduling progress.

The [repeat](split-repeat.jsonl) kept four failures. Ordinary waits
were 1,071.300 / 993.843 ms on stock and 1,031.053 / 999.439 ms on
integrated. The two missed starts with client marks had **no final
suffix attempted by one second**. On stock the earliest began at
1,015.962 ms and the waiter completed 2.550 ms later. On integrated
the figures were 1,024.525 and 2.720 ms. The earliest integrated
owner's requested sleeps overran by 34.647 ms in total. All eight
owners completed their work. Preserving an unfinished request
precludes retiring it to satisfy the clock. These marks cannot
separate processing and network costs in the preceding 39 exchanges
or identify the cause of any unmarked miss.

### When does the last of eight retained clients get in?

A client that disconnects immediately can release its own place
for the next arrival. [Keeping all eight open](spacing.py) requires
eight successful turns when each retires just one owner. Both stock
and integrated missed the target on the first check at 1,206 and
1,223 ms. On a disposable copy we tried the
[earlier rule](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/cadence/).
Only after a completely refilled turn with continuing demand, schedule
the next look after 50 ms. Confirm again after 50 ms. Keep the demand,
worker claim, move, stopping and final readiness checks.

| [Both orders](spacing.jsonl), slowest verified reply in ms | Integrated | Shorter interval |
| --- | --- | --- |
| One arrival | 151 / 147 | 135 / 152 |
| Seven retained | **1,100 / 1,048** | 753 / 752 |
| Eight retained | **1,179 / 1,292** | 873 / 923 |

Every arm displaced the expected owners and verified eight follow-up
GETs. Reviewer `refill_check` rebuilt both hashes and reproduced the
eight-client difference at 1,219 versus 843 ms. The one-arrival
comparison went the other way at 151 versus 186 ms. The shorter
interval used 36 / 88 ms of server CPU at eight arrivals versus
30 / 61 ms. The independent run reversed that direction. Peak RSS
across the twelve starts ranged from 2,520 to 2,664 KiB.

The shorter interval also passed zero arrivals, 16/3, 512/65,
crowded, full, paired, 24/1 and both second-waiter cases. It still
took **1,031.561 ms** with split writes. The interval affects
successful retirements. It cannot make a partial request idle.

[Scan.lean](../../../tests/server/admission/handover/window/watch/batch/qualification/parked/cadence/Scan.lean)
proves the spacing and a conditional budget. Fourteen native clock
samples checked the same helper, including earlier and later controls.
[Vigil](../../../vigil/models/refill_spacing.vigil) uses a fixed
100 ms first wait, eight quiet incumbents, no other releases, no
scheduler lag and zero processing time. The eighth turn ends at
850 ms. Adding the extra delay fails at 1,200 ms. Both schedules
pass the one-arrival scenario. These are model times. Client
timestamps cannot establish the server's actual scan intervals.

### Repeat the branch checks

Use a full checkout with the pinned tools. Earlier fixture builders
read 3d50286b. The three trace builders that require the older
accept path use the upload-aware 7dc7722f. This reproduces the
parked diagnostic, and supplies a compatible input for the phase
and departure builders. It does not redate their original results.
A reduced two-package build gave a different hash and was excluded.

```sh
source env.sh
m=bench.blood.current_refill
out=$(mktemp -d)
python -B -m "$m.handlers" "$out/old/blood" build
python -B -m "$m.spacing" build "$out/blood"
python -B -m unittest "$m.test_window" "$m.test_split" "$m.test_spacing"
python -B -m tests.server.admission.handover.window.watch.batch.qualification.parked.cadence.boundary
vigil/bin/vigil check vigil/models/refill_spacing.vigil
vigil/bin/vigil mutants vigil/models/refill_spacing.vigil
# Use an exclusive loopback for each command below. Preserve nonzero exits.
taskset -c 0,1 python -B -m "$m.listener" "$out/blood/integrated"
taskset -c 0,1 python -B -m "$m.gates" "$out/blood/integrated" --integrated
taskset -c 0,1 python -B -m "$m.split" "$out/old/blood/stock" "$out/blood/integrated"
taskset -c 0,1 python -B -m "$m.spacing" compare "$out/blood"
```

## Can we admit the waiter and protect both late returns?

**Both previously lost returns succeeded in both orders.** The closest
quiet admission took 975.948 ms. Split requests still missed the
one-second deadline. Keep #303 open. The following builds are
disposable variants of e19c5f8a. The listener on this branch still
uses 600 ms. None of these trials qualifies a release.

The oldest idle owner may send again 950 ms after its initial reply.
Giving it a full second before beginning the 50 ms confirmation
missed the quiet wait. Beginning at 600 ms lost the reuse. In
[edge.py](edge.py) we aim for an idle age of 975 ms at the final
check, halfway between those two deadlines. Protect for 925 ms,
then confirm for the same 50 ms. When the oldest protected owner
has less than 100 ms left, shorten the next poll timeout to that
remainder. Keep the existing oldest selection, demand and claim
checks, final read, and [spacing after a full refill](spacing.py).
The control uses the same 925 ms protection with ordinary polling.

| Waiter through verified reply in ms | Aligned first / reverse | Ordinary poll first / reverse |
| --- | ---: | ---: |
| Owner stays quiet | 893.552 / 975.948 | **1,063.466 / 1,050.130** |
| Owner plans 950 ms | 936.420 / 937.067 | 933.151 / 955.229 |
| Wakes at 350 ms and waits 600 ms | 953.035 / 930.598 | 937.879 / 939.249 |
| Owner plans 350 ms | 333.658 / 332.541 | 338.217 / 336.961 |

[First order](edge-forward.jsonl.gz) and [independent reverse](edge-reverse.jsonl.gz)
verified each return, including the announced close and survivor
checks. Quiet admission starts at the waiter. The first aligned waiter
started 94.5 ms after the initial client reply. That head start helps
explain the lower number. Across the six aligned return trials server
CPU ranged from 4.2 to 24.3 ms, client CPU from 6.2 to 23.6 ms and
peak RSS from 2,600 to 2,672 KiB. These include setup and checks.

Both aligned single and crowded trials passed. The [wider checks](edge-gates.txt)
passed seven and eight retained arrivals at 753 and 859 ms with
eight follow-ups, 24/1, 512/8 and 512/65, handover, descriptor,
partial-request and quiet controls. Split busy took **1,006.003 ms**.
In a [separate comparison](edge-split.jsonl.gz) the aligned listener
missed both ordinary split starts at **1,026.894 / 1,029.902 ms**.
The original spacing variant took 991.482 / **1,013.087 ms**.
All four starts with client marks passed. They cannot diagnose the
unmarked misses.

[Edge.lean](Edge.lean) proves the requested delay is positive and
never overshoots protection for a still-protected incumbent. It proves
the conditional timing budget assuming a fresh notice, unchanged
incumbent, stable demand and less than 25 ms of skew on each side.
[Native boundary checks](edge_boundary.py) extracted both functions
and checked 14 ages. [Vigil](../../../vigil/models/refill_edge.vigil)
checked quiet and returning owners in 6 and 9 states, with clocks
starting together. An extra poll missed the deadline in both.
Skipping confirmation passed the quiet case but failed the return.

[TLC](Edge.tla) explored 11 distinct states with a quiet owner or a
byte ready at 950 ms. It caught the ordinary poll at 1,050 ms and
a missing final read. **A notice can predate the current owner.**
Starting with the watch's notice bit already set at 925 ms violated
the stronger claim that every owner gets a fresh confirmation. This
is an initial-state assumption in the model. We have no native trace
establishing that history. There is also no bound on scheduling lag,
receipt of the initial reply or delivery of a returning byte.
Neither model judges the native trace or verifies the host scheduler.

### Where did the split second go?

Each of eight owners sends the first byte of the next request with
the current one. Its first 39 follow-ups each request a 30 ms sleep.
The waiter starts roughly 200 ms into the run. That leaves roughly
**30 ms for 39 exchanges**, client scheduling and the handover.
A client may wake late even when the server is idle.

On the earlier 600 ms spacing variant, changing only the rolling cost
hint for dispatch from 50 to 100 µs passed all [eight first starts](dispatch-forward.jsonl.gz)
across the pair. In the [reverse order](dispatch-reverse.jsonl.gz)
the original missed four and the longer hint missed two. The hint
also affects how many reports the watcher keeps. No timing trace here
identifies the path actually taken. Keep the original hint.

For each marked start [replay](dispatch.py) subtracts the measured head
start and adds the 39 requested sleeps, excess sleep, time in the send
call, time from send completion to verification, other client gaps and
the final suffix through waiter verification. The exchange includes
both ends. [Lean](Dispatch.lean) checks the sum in nanoseconds.
In all three marked misses the earliest last suffix began after the
deadline. In one, even the smallest of eight observed sleep totals
minus the corresponding head start was **1,000.805 ms**. This holds
those client timings fixed. A change to the listener can change them.
A test with an earlier writer and a different client with the least
sleep delay guards that distinction. A contradictory waiter error
used to bypass client clock validation. Replay now rejects that case.

### Reproduce the two experiments

Reviewer `blood_progress` rebuilt all four binaries from an independent
81800b24 clone using the same e19c5f8a archive, matched the pins,
reviewed the checks and ran both reverse orders. Same host and toolchain.
Blood check, lint and native build passed with existing unused-needs
advice. Each comparison uses CPUs 0–1 and the prior per-case placement.
Run serially in a private loopback. The recorded runs used an exclusive
timing lock because this host denied network namespaces. No CI or
sustained job is needed. Run from the repository root with TLC_JAR set.

```bash
source env.sh
m=bench.blood.current_refill
p=bench/blood/current_refill
python -B -m unittest "$m.test_edge" "$m.test_split" "$m.test_spacing" "$m.test_window" "$m.test_replay"
python -B -m "$m.edge_boundary"
python -B -m "$m.edge_model"
vigil/bin/vigil check vigil/models/refill_edge.vigil
vigil/bin/vigil mutants vigil/models/refill_edge.vigil
python -B -m "$m.dispatch" "$p/dispatch-forward.jsonl.gz"
# Each following replay exits 1 for a retained miss.
python -B -m "$m.dispatch" "$p/dispatch-reverse.jsonl.gz" --reverse
python -B -m "$m.dispatch" "$p/edge-split.jsonl.gz" --edge
python -B -m "$m.edge_check" "$p/edge-forward.jsonl.gz"
python -B -m "$m.edge_check" "$p/edge-reverse.jsonl.gz" --reverse
```

```bash
out=$(mktemp -d)
python -B -m "$m.dispatch" "$out/blood" --build
python -B -m "$m.edge" "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.dispatch" "$out/dispatch.gz" --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.edge_check" "$out/edge.gz" --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.dispatch" "$out/pair.gz" --edge --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.edge_gates" "$out/blood/edge"
```

For each reverse capture add `--reverse` and use a fresh output file.

## Can a pressure check outlive the handover it observed?

**Yes, under a controlled delay.** The first notice survived a real
worker handover in both native builds. In the immediate control the
second scan found no eligible owner, cleared the notice and protected
the return. When we deliberately postponed that same scan, seven
owners qualified. The watch acted on its earlier notice. The waiter
got a verified reply before the incumbent was even due to send.
Both incumbents that tried to reuse the connection went unanswered.

[The candidate](notice.py) saves the handover timestamp and departure
count with the first notice. If either differs at the next eligible
scan, start the 50 ms confirmation again. Keep the existing locked
comparison before commitment and the final readiness check. With
the same forced delay, both returning clients got verified replies
announcing close. This isolates the risk of carrying a notice over
a handover. It does not establish how often such a delay arises.

| [First](notice-first.jsonl) / [reverse](notice-reverse.jsonl) | Scans | Verified waiter ms | Return at 950 ms |
| --- | --- | ---: | --- |
| Immediate | Notice, resume with zero eligible, later notice | 838.669 / 837.150 | Both announced |
| Delayed | Notice, resume with seven eligible, confirm | 808.215 / 836.636 | **Both lost** |
| Delayed with new checks | Notice, resume with seven eligible, new notice | 845.292 / 806.354 | Both announced |

Each marked trial uses ten connections. Eight complete an initial
GET. The ninth sends a partial GET. After observing the first notice
on the diagnostic output, the first owner requests another reply
and gives up its place. A tenth queues. The second owner aims to
return 950 ms after its initial reply. In both delayed arms only
the next pressure scan is postponed to 930 ms after the second oldest
idle timestamp. The rest of the listener continues. Check the partial
GET and six other surviving connections on their original sockets.

In [replay](notice_check.py), N records the notice and its due time,
R the next scan of a pending notice and C the decision to enter
confirmation. Every scan saw the move stamp change from zero and one
additional departure. Read the change from the server marks. Its
departure stamp can follow the client's receipt of the closing reply.
C precedes the locked decision. The verified tenth reply, 21.2 and
0.44 ms before the scheduled return, independently establishes that
a place had opened. Both changes happened in each trace, so the
native comparison does not isolate the two invalidations.

### Ordinary build

Remove logging, synchronization with the client and the injected
delay. The [first](renew.jsonl.gz) and [reverse](renew-reverse.jsonl.gz)
checks on 528a9719 preserved all six announced returns. They passed
**11 of 12** targeted cases. In the missed planned case the incumbent
got its reply at 986.2 ms relative to its initial reply. The waiter
finished **1,045.346 ms** after its own start. The reverse took
955.073 ms. No server timeline exists for that miss. Keep it and
all earlier failures.

The [wider check](renew-gates.txt) passed split busy at 990.863 ms,
seven and eight retained arrivals at 758 and 883 ms, both 512-slot
bursts, the short handover, descriptor and partial-request checks.
Reviewer `blood_progress` independently built all four pinned binaries
from a separate clone, reproduced the delayed loss and the repair,
and passed all six ordinary reverse checks. Same host, different
order. Keep the policy experimental.

[Lean](Notice.lean) checks both sampled stamps against the six
recorded scan pairs and proves equality through the first locked
decision. [TLC](Notice.tla) explored 44 distinct states with one
change each to movement, departures and owner identity. Dropping
either comparison or the final recheck permits stale commitment.
Even the corrected rule fails a stronger same-owner requirement.
A peer can become active and the next eligible peer become oldest
without a departure or handover. It also assumes no stamp wrap
or reuse. [Vigil](../../../vigil/models/refill_edge.vigil) caught
the stale-notice mutant only in the delayed scenario, with a stable
incumbent after handover and no further scheduling lag.

### Reproduce the notice checks

Use the same environment and serial CPU placement as above.
Both marked replays retain the deliberate loss. The first ordinary
replay also returns 1. The ordinary reverse replay returns 0.

```bash
python -B -m unittest "$m.test_notice"
python -B -m "$m.edge_model"
python -B -m "$m.notice_check" "$p/notice-first.jsonl" --replay
python -B -m "$m.notice_check" "$p/notice-reverse.jsonl" --replay --reverse
python -B -m "$m.edge_check" "$p/renew.jsonl.gz" --renew
python -B -m "$m.edge_check" "$p/renew-reverse.jsonl.gz" --renew --reverse

out=$(mktemp -d)
python -B -m "$m.notice" "$out/blood"
python -B -m "$m.notice" "$out/blood" --ordinary
taskset -c 0,1 python tools/netns.py python -B -u -m "$m.notice_check" "$out/blood" > "$out/first.jsonl"
taskset -c 0,1 python tools/netns.py python -B -m "$m.edge_check" "$out/renew.gz" --renew --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.edge_gates" "$out/blood/renew"
```

## Can B inherit a warning issued for A?

A quiet peer deserves its confirmation interval even if the previous
oldest peer starts a new request. Require another 50 ms when the first
candidate changes. Preserve the one second waiter limit, require B's
reply on the original connection with an announced close, then check
seven more replies. In the quiet control require EOF on A and the
same seven survivors including B. A send alone cannot pass.

The [native trial](switch_build.py) keeps the previous movement and
departure checks. It also compares the oldest slot and idle timestamp
at confirmation, then checks both again under the lock before the
first retirement. A changed scan restarts confirmation and a changed
locked choice cancels retirement. The patch also applies the 975 ms
floor to protected peers later in a batch. Later choices have no
individual notice. Two changes travel together, so survival by itself
cannot isolate which one helped.

In the [driver](switch_wave.py) a donor leads A by 110 ms and B
follows A by 40 ms. Five more peers fill the listener. A ninth sends
half a request and the donor hands over. The tenth waits while A
sends one byte during confirmation. B returns 950 ms after its initial
reply. Traced builds use the first post-handover notice to schedule A.
Ordinary builds target 940 ms from A's initial reply.

| Native pair | First waiter ms | Independent reverse ms | B on both attempts |
|---|---:|---:|---|
| generation, traced | 924.851 | 907.557 | lost |
| identity, traced | 939.043 | 937.667 | announced reply |
| renew, ordinary | 921.239 | 960.027 | lost |
| stable, ordinary | 941.547 | 954.565 | announced reply |

All 16 waiters met the deadline across [first](switch-first.jsonl)
and [reverse](switch-reverse.jsonl). All 112 follow-ups and all eight
quiet controls passed. blood_progress repeated the experiment in a
separate c6e373fa checkout with the same four binary hashes built from
e19c5f8a. Both traced orders showed unchanged movement and departure
count, two partial requests instead of one and a new oldest slot.
At recheck B was 927–935 ms old. The old build proceeded to selection
(N R C), the trial restarted (N R N). The old waiter finished 13.725
and 21.303 ms before B was due. The ordinary reverse loss is ambiguous.
B woke 27.365 ms late and the waiter finished 25.603 ms after target.

[Lean](Switch.lean) checks the observed slot and timestamp pairs,
including separate synthetic changes to each field. It proves agreement
through a final comparison and the minimum restarted deadline for
natural number clocks. It assumes distinguishable stamps without wrap.
[TLC](Notice.tla) checked 46 distinct states with at most one change
per field. A scan without the locked check still permits substitution.
Only the new [Vigil scenario](../../../vigil/models/refill_edge.vigil)
caught the substitution mutant. It assumes timely scheduling. None of
these models establishes a wall-clock bound on the native listener.

All six [earlier targeted checks](stable.jsonl.gz) passed on stable.
The [broader run](stable-gates.txt) retained seven and eight queued
clients in 757 and 855 ms and passed the 24/1, 512/8 and 512/65 cases.
**Split busy admission still missed** at 1,056.65 ms with a longest
pause of 117.57 ms. That measurement cannot apportion the delay.
Keep this on the experiment branch. No shipping changes.

### Reproduce the switch

The two switch replays return 1 for the retained losses. Stable's
targeted replay returns 0. Use the pinned tools as above. With fresh
builds run serially on CPUs 0 and 1. This host used an exclusive
timing lock because network namespaces were unavailable.

```bash
p=bench/blood/current_refill
m=bench.blood.current_refill
python -B -m unittest "$m.test_switch" "$m.test_switch_wave"
python -B -m "$m.switch_check" "$p/switch-first.jsonl"
python -B -m "$m.switch_check" "$p/switch-reverse.jsonl" --reverse
python -B -m "$m.edge_check" "$p/stable.jsonl.gz" --stable
python -B -m "$m.edge_model"
vigil/bin/vigil check vigil/models/refill_edge.vigil
vigil/bin/vigil mutants vigil/models/refill_edge.vigil

out=$(mktemp -d)
python -B -m "$m.switch_build" "$out/blood"
python -B -m "$m.switch_build" "$out/blood" --ordinary
python -B -m "$m.notice" "$out/blood" --ordinary
taskset -c 0,1 python tools/netns.py python -B -m "$m.switch_check" "$out/first.jsonl" --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.switch_check" "$out/reverse.jsonl" --reverse --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.edge_check" "$out/stable.gz" --stable --capture "$out/blood"
taskset -c 0,1 python tools/netns.py python -B -m "$m.edge_gates" "$out/blood/stable"
```

## Can a busy Blood listener spend a second core on cheap GETs?

Local rule for #303. On an ordinary quick poll, keep at least eight
ready guests local. Once that list is full, try the existing handoff
only while more than four free workers are reported. The free count
is a scheduling hint. Leave the watchdog and slow-handler decisions,
queue capacity, unfinished requests, response order (RFC 9112 §9.3.2)
and confirmation checks alone. The eight-place split workload cannot
exercise this branch and must still meet its original one second bound.

Compare the shipping store, the preceding stable experiment and the
same experiment with sharing. Repeat the unchanged stable store
to expose variation. Require twenty waves of verified replies on the
same 100 and 1,000 connections. Compare server CPU per reply, CPU time
over wall time, throughput, sampled process memory, and the 99th
percentiles of dispatch and exchange separately. A useful result must
beat both stable launches on median throughput at 1,000 without raising
median CPU per reply or exchange p99 against either. Keep failures and
check smaller bursts before considering any shipping change.

### Share the accept queue instead of each request

Try one, two and four independent watches on duplicates of one
nonblocking TCP listener. Keep one process, the same store and one
128 MiB request budget. Divide eight workers and the original number
of slots exactly. Compare the same host with one watch, an ordinary
listener, and the two production comparisons. Require the same checked
responses and a throughput and exchange improvement against both Blood
controls without higher CPU per reply. Check warmup and reuse failures
explicitly. A locally full watch can see pressure even if another
watch has space. This design adds one watchdog per extra watch.

### Which way of sharing paid for itself?

**Keep a connection on the same watch.** For small GETs the useful
parallelism was between sets of connections. Sending individual jobs
through the existing worker channel cost more CPU per reply in all
24 paired comparisons against the two stable launches. At 1,000 clients
[that trial](share.jsonl) raised approximate server CPU occupancy from
0.97 to 1.32 cores and reduced the median rate from 94,365 to 85,367
GET/s. The repeat control reached 90,825. The medians for CPU per
reply were 10.48, 15.61 and 10.53 µs respectively. This comparison
doesn't separate channel, scheduling, contention and locality costs.

The [second adapter](queue_build.py) uses the public
`RequestBodyBudget.listen_on` on the shipping library at 0fd78bd5.
It shares the kernel accept queue by passing distinct descriptors
for the same socket. This leaves each accepted socket with its own
poll set. The store still shares one lock and one map. The 128 MiB
upload budget spans all watches. Pending response bytes are accounted
per room. Two watches have four workers each and four watches have
two each. Each additional watch adds a watchdog and local accounting.
No change to the library is required for this experiment.

| 1,000 active | Checked GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Shipping Blood | 83,083 / 86,440 | 11.81 / 11.24 | 7.79 / 6.20 | 10.63 / 10.63 | 3,003 / 3,002 |
| One inherited watch | 84,346 / 92,997 | 11.73 / 10.65 | 7.22 / 8.21 | 11.00 / 10.71 | 3,001 / 3,014 |
| Two watches | 127,090 / 134,437 | 10.05 / 9.50 | 8.59 / 7.17 | 8.31 / 8.04 | 3,917 / 3,907 |
| Four watches | 129,417 / 146,085 | 10.19 / 8.91 | 6.81 / 6.88 | 8.49 / 6.74 | 4,529 / 4,392 |
| nginx ×4 | 115,590 / 123,348 | 12.52 / 11.98 | 7.46 / 8.26 | 8.81 / 9.72 | 8,936 / 8,927 |
| Hyper | 136,501 / 154,100 | 10.28 / 8.76 | 7.58 / 10.08 | 8.47 / 10.20 | 15,187 / 15,247 |

Each cell shows the median of six [forward](queue.jsonl) launches
and six [reverse](queue-reverse.jsonl) launches separately.
blood_hot independently ran the reversed schedule with the same
binaries. active_review independently recounted the first schedule
and the individual-job comparison. Four watches beat shipping on
throughput in five of six forward pairs. Keep the 80,343 GET/s round
with 52.19 ms exchange p99. The result against Hyper is close enough
that the four-watch arm won only three of six forward throughput pairs.
In the separate individual-job comparison nginx reached 148,722 GET/s.
The repeatability of the improvement within Blood is more useful
than a ranking across these noisy runs.

At **100 clients** four watches used 11.55 / 9.64 µs per GET against
11.14 / 9.49 shipping. Two watches reached 106,501 / 128,947 GET/s,
with 10.15 / 8.24 µs against the single inherited watch's 8.20 / 10.28.
Both orders contain misses. No promotion. Two watches merit the next
test given the smaller memory increase and uneven small batches.

The [active driver](../../scale/active/) checks status, framing, body,
and continued use of the original sockets. Each of the three schedules
checked 792,000 timed replies. The server clock covers all threads and
the nginx workers. CPU divided by the driver's slightly narrower wall
interval estimates cores in use. Dispatch is release to send start.
Exchange is send start to checked reply and includes client work.
The ranks cannot be added. PSS excludes kernel socket memory. Sampling
every 25 ms can miss peaks, especially at 100 clients. No allocation
rate or sustained capacity was measured.

### What broke under pressure?

We counted sockets in nonempty edge-triggered epoll sets just after
warmup, outside the timed part. With 1,024 slots, a four-way split
always held 232, 256, 256 and 256 sockets at 1,000 clients. With
512 slots and 100 clients, one forward observation was 5, 11 and 84.
[Lean](Queue.lean) checks the occupancy records and proves the slot
and worker arithmetic. At most 24 slots in total can be free in the
large case, so each of four partitions holds at least 232 clients.
A full partition does not imply a full listener.

The [full-listener control](queue-full.jsonl) held all 512 sockets.
No arrivals cost no connections. One arrival closed 64, 32 or 16
connections with the shipping policy on one, two or four watches.
With the [stable admission trial](switch_build.py) the same three
cases closed exactly one. All new clients met one second, including
eight arrivals together. The two partitioned implementations still
failed the oldest-first check. For one arrival each stable partitioned
run closed client 1, leaving client 0 connected despite its 20 ms
lead. The active throughput table uses the shipping library. It does
not measure the combined admission trial. The [first launch attempt](queue-startup.jsonl)
asked for 536 slots because the active helper added 24 spares to
512. All 18 startups failed. The full control now passes exactly 512.

[Partition.tla](Partition.tla) and [Vigil](../../../vigil/models/refill_edge.vigil)
isolate the selection mistake. Even granting one atomic decision for
one waiter, choosing locally can retire the wrong peer. Both watches
are full, with stable eligible representatives and no returning bytes.
A global choice passes the small models. There is no such cross-watch
decision in this adapter. The existing Watch TLC checks explored
58,704 and 60,036 distinct states and caught all six deliberate changes.
They concern a single watch. No proof of runtime fairness, process-wide
shutdown or backpressure follows.

The [eight-seat split](share-split.jsonl.gz) passed all four ordinary
runs but missed three traced runs at 1,036, 1,029 and 1,009 ms. In
those misses the first final suffix left only 5.35, 1.32 and 1.57 ms
of the observed interval until the waiter reply. The client sleep
floors alone did not force any miss. The sharing branch needs a ninth
ready peer, so this control cannot attribute a change to it.

[nginx's worker connection limit](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/event/ngx_event.c#L1330)
and [pressure handling](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1405-L1442)
help explain why a local decision is attractive. WireLab's oldest-first
check is a local policy. Our [Hyper peer](../../scale/hyper/src/main.rs#L53-L72)
accepts in one loop and spawns a connection task. nginx serves a file
and the other two serve memory. Only these application-level GETs were
compared. Upstream test suites were outside this experiment.

### Replay and reproduce the watch comparisons

From the repository root with the same tools as above, the five
measurement replays below each return 1 for the retained misses.
The tests and model checks require the expected negative controls.

```bash
source env.sh
p=bench/blood/current_refill
m=bench.blood.current_refill
python -B -m unittest "$m.test_queue" bench.scale.active.test_active
python -B -m "$m.share" "$p/share.jsonl"
python -B -m "$m.share_split" "$p/share-split.jsonl.gz"
python -B -m "$m.queue_trial" "$p/queue.jsonl"
python -B -m "$m.queue_trial" "$p/queue-reverse.jsonl" --reverse
python -B -m "$m.queue_full" "$p/queue-full.jsonl"
python -B -m "$m.edge_model"
python -B tla/check-watch.py
vigil/bin/vigil check vigil/models/refill_edge.vigil
vigil/bin/vigil mutants vigil/models/refill_edge.vigil
```

For another capture, use a fresh directory on Linux. The stored runs
used Blood 0.0.19, Go 1.27.5, nginx 1.31.12 from the [previous manifest](../../scale/hyper/artifacts.sha256),
and Hyper 1.13.1 with Tokio 1.55.0 built from the same lockfile
using rustc 1.99.0-nightly (d453bdd8f). The Hyper binary differs
from the historical build. nginx ignored the user directive on this
unprivileged host. The adapter build retained an unused failure
declaration warning and the workspace reported unused services.
The four-CPU quota was shared. We serialized timed jobs on loopback
with a host lock. No sustained run or timed CI job was added.

```bash
out=$(mktemp -d)
export GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
python -B -m "$m.share_build" "$out"
python -B -m "$m.switch_build" "$out/blood" --ordinary
python -B -m "$m.queue_build" "$out/stores/queue"
python -B -m "$m.queue_build" "$out/stores/bounded" --stable
git show 0fd78bd5:bench/scale/active/main.go > "$out/main.go"
go build -o "$out/active" "$out/main.go"
cargo build --locked --release --manifest-path bench/scale/hyper/Cargo.toml --target-dir "$out/hyper"
hyper="$out/hyper/release/hyper-store"
# Set nginx to the pinned executable. Check every local build hash first.
taskset -c 0-3 python -B -m "$m.share" "$out/share.jsonl" --capture "$out" "$nginx" "$hyper"
taskset -c 0-3 python -B -m "$m.queue_trial" "$out/queue.jsonl" --capture "$out" "$nginx" "$hyper"
taskset -c 0-3 python -B -m "$m.queue_trial" "$out/reverse.jsonl" --reverse --capture "$out" "$nginx" "$hyper"
taskset -c 0,1 python -B -m "$m.share_split" "$out/split.gz" --capture "$out/blood"
taskset -c 0,1 python -B -m "$m.queue_full" "$out/full.jsonl" --capture "$out/stores"
```

The runners require the recorded hashes. The Go driver embeds its
build path (here /dev/shm/active303.am1Xyo/main.go). For different
paths or compiler output keep the original pins for historical replay
and use separate pins in a new capture checkout.
