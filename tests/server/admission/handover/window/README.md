# How much time can we give a returning client?

## Test a new Blood build

Run the [14 checks for #303](qualify.py) from a checkout with the project
tools on Linux. Supply the native example. The command uses one executable,
checks its digest between workloads and returns 1 if any check fails.

```sh
source env.sh
taskset -c 0,1 python3 -Bu -m tests.server.admission.handover.window.qualify examples/blood/hello
```

Keep all arriving clients open. With 512 places and eight arrivals, a
listener can reply quickly but close 64 owners. Require exactly eight
closures and a second GET on all 512 surviving or new connections.
Also check the returning owner, quiet owner, crowded, full and paired
requests and both busy schedules. The three handover phases form one
check. Keep all 328 original replies in each split run. A connection
replacement before its last suffix fails. Report every end-to-end miss.

### Which clock decides the result?

[The listener contract](../../../../../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full)
gives the already waiting GET less than one second from the first
vacancy through accept, dispatch and a verified reply. This exception
is specific to eight slots held by eight partial requests. The nine-slot
control, idle replacement and ordinary busy cases still charge all
elapsed time. A slot held by a slow worker after it could have served
a request must never be treated as free waiting time.

A normal executable does not report vacancies. Start charging at the
**earliest attempt to send a final suffix**. Every original owner needs
its last suffix before release, so this includes at least all time after
the first vacancy. [Lean](first_accept/First.lean) proves that implication
given ordered clocks and uninterrupted ownership. The [probe](first_accept/#how-long-did-the-listener-have-a-free-place)
measures the vacancy itself. Neither test subtracts requested sleeps or
restarts the clock on accept.

### What changed after RC1?

On 29 December 2026 the same 14 workloads plus the stamped diagnostic
passed **8/15 on [RC1](https://github.com/davidfowl/wirelab/tree/819e2e5d)**
and **15/15 on the integrated listener**. RC1 had four excess retirement
failures, two late bursts and one failed returning-client case. With
512 slots and eight arrivals it closed 64 clients. The integrated build
closed eight and verified a second GET on all 512 sockets. With 65
arrivals it closed 65. A second waiter with no returning owner paid
for the extra protection, waiting 652 ms versus 251 ms.

| Integrated listener, CPUs 0 and 1 | Attempt to verified reply, ms | Service upper bound, ms | Server CPU, ms | Peak RSS, KiB |
|---|---:|---:|---:|---:|
| Ordinary busy | 20.416 | 20.416 | 21.34 | 2,768 |
| Eight split owners | 994.894 | 1.028 | 16.84 | 2,624 |
| Eight split owners with timestamps | 1,055.270 | 2.520 | 20.43 | 2,668 |
| Split with kernel receipt stamps | 1,003.145 | 1.258 | — | — |

The last two still missed a second end to end. With 39 pauses of
31 ms each and a 200 ms head start, even zero exchange cost leaves
1,009 ms of waiting. [Earlier runs under load and after compilation](https://github.com/davidfowl/wirelab/tree/62bf5448/tests/server/admission/handover/window#after-compilation-stopped)
show why a single CPU sample cannot establish an improvement. The
ordinary native example had SHA-256
`a1d84ed583e11f502802204f466318de7e61022214b3c6f36a14fea912202a01`.
The frozen RC1 binaries have not changed.

### Which delay can a faster server change?

[Replay](first_accept/replay.py) reports nanoseconds. Keep each owner's
first follow-up start and 39 measured sleeps. Drop all exchange costs and
take the earliest projected last suffix across clients. The final sleep
follows the last reply and cannot affect this projection. In the four
[archived eight-place runs](first_accept/) it gives 1,003.300, 999.229,
983.337 and 613.224 ms from the waiter's start. Only the first misses
even at zero exchange cost. All four actual first suffixes were late.

[First.sleepMiss](first_accept/First.lean) proves the conditional bound
for any number of occupied places. It assumes ordered spans, no early
release and a waiter that uses a released place. The Python replay checks
client ordering. Only instrumented builds record which slot changed hands.
Sleep spans can change when the workload changes.

The report also gives the earliest actual final send attempt, that
owner's preceding exchange times added together, time from the attempt
to the waiter's reply and the signed budget left at the attempt. The
exchange total includes both processes and scheduling. The earliest
sender need not provide the slot. Keep the total elapsed time alongside
the service upper bound. Missing or out-of-order timestamps fail the run.

### How much time elapsed after the response arrived?

Append `--stamps` to the command above on Linux x86-64 with Lean
installed. This runs a **fifteenth** case after all ordinary checks. It
changes the reader. A faster observed run cannot erase a previous miss.

For follow-ups 1 through 39, the [receiver](../../receive_stamps/)
brackets the last kernel timestamp supplying each verified reply.
For the owner who first attempted its final suffix, the report totals
the time before and after receipt separately. Each pair of numbers
gives lower and upper bounds in nanoseconds. Lean checks the 39
intervals against [Receive.checked](../../receive_stamps/Receive.lean).
We assume a constant clock offset, one outstanding complete GET per
socket and correct association of the final receive with the reply.

For **each** owner, subtract the upper bounds on time to receipt from
its last send attempt. The minimum gives `instant_receipt_floor`,
relative to the waiter's start. This projection holds the first
follow-up start, later client work and actual sleeps fixed. Changing
the server can change all three. Time before receipt includes scheduling
and transport. Neither interval measures server CPU.

On 28 December 2026 we alternated four pairs of stamped runs on
[main](https://github.com/davidfowl/wirelab/commit/2b71bc0e) and
[the candidate](https://github.com/davidfowl/wirelab/commit/9f7ec608)
using the same binaries and CPUs as [journal entry 839](../../../../../docs/JOURNAL.md#839--did-one-new-client-cost-one-existing-connection).
All eight waiters missed. Times below are ms, rounded to three decimals.

| Build | Earliest actual final attempts | Earliest projected attempts in run order |
|---|---:|---|
| Main | 1,001.787–1,127.686 | 995.870, 1,005.289, 1,109.665, 999.505 |
| Candidate | 1,000.273–1,053.720 | 995.159, 1,000.036, 1,044.085, 994.256 |

The candidate's first sender spent 3.95–9.64 ms from send to receipt
and 11.42–18.79 ms from receipt through verification across 39 replies.
A separate complete candidate run passed 12 of 14 original checks.
Split waits were 1,000.257 ms ordinary, 1,037.987 ms timed and
1,005.277 ms in the additional stamped case. All three count as misses.

## Earlier experiments

[The shared watcher](watch/) now owns idle connections. On that listener,
the experimental 600 ms extension after a handover preserved ten of ten
returns and met all twelve second-waiter deadlines. The earlier results
below describe the previous worker-per-connection listener.

[Bracketing the next accept](first_accept/) on the newer shipping
watcher separates time without a place from time waiting on a worker.
The eight split owners still held their original connections after one
second. All four traced losses under fixed work followed a new occupant
taking the same place before the previous client woke up.

A full Blood listener has eight occupied slots. One client finishes a
request and gets a reply announcing closure. A ninth client takes the
slot and begins a request. Seven peers are still idle. A tenth client
wants a reply. Giving up an idle slot quickly helps that client, but the
peer we close may still intend to use it.

We tested two outcomes on the same six native builds. In one, the
oldest idle peer attempts another GET 350 ms after its first reply.
In the other, all seven stay idle. Each row combines two build orders,
with and without tracing, with and without another runnable task on
the shared CPU.

| Rule | Returning peer got a reply | Tenth client wait with return | Tenth client wait with no return | Under 1 s with no return |
| --- | ---: | ---: | ---: | ---: |
| Current | 0/8 | 150–197 ms | 147–159 ms | 8/8 |
| 700 ms after progress | 8/8 | 338–381 ms | 753–858 ms | 8/8 |
| One second after progress | 8/8 | 325–341 ms | 1,053–1,083 ms | 0/8 |

**Keep the 700 ms policy experimental.** It met both local goals, but
a queued client with no returning peer paid roughly 600–700 ms more.
CPU cost also needs investigation. These runs do not qualify Blood.

[Timing from the handover](gap/) cut the immediate no-return wait to
452–470 ms. The shorter candidate served all 20 returns at 350 or
400 ms and lost both at 550 ms. The replay now checks which idle peer
was oldest at both selections.

[A uniform 600 ms minimum](floor/) preserved all 24 scheduled 550 ms
returns. When eight peers had just become idle, a new arrival paid
about 500 ms extra, even if no incumbent had sent a request.

## What changed?

[The original listener](../../../../../src/blood/idle.blood) uses an idle
threshold of 100 ms. It raises that to one second while a handover
timestamp is less than 100 ms old. [Earlier failures](../clock/)
showed that the protection can expire before a client wakes.

[The candidate](build.py) changes only the threshold in a disposable
copy. The recent handover takes precedence. Once it ages out, a move
observed during this idle interval keeps the threshold at 700 ms.
A move preceding the interval leaves the original rule alone. The
longer alternative keeps the full second. Each reads the move stamp
once. The queue, oldest-peer ranking, two selections and final empty
read still have to permit retirement.

In the [traced baseline](reuse.jsonl#L5), the oldest worker released
its slot before the client attempted another GET. The tenth client
already had its reply. In the [next launch](reuse.jsonl#L6), the
candidate served that GET, warned the client with `Connection: close`
and served the tenth client through the same slot. We count the
returning peer's reply only on its original connection.

## What does Lean establish?

[Window.lean](Window.lean) places the new threshold between both
earlier rules for a fixed observation. It proves the exact moment
when recent progress expires, eligibility with and without a move,
and a **conditional** admission bound.

If the slot was already idle at the tenth client's start, neither
selection sees a recent handover and both otherwise qualify, budget
700 ms for idle time, 100 ms to the first poll and 50 ms for the
second. All other delays combined must be below 150 ms. This includes
oversleep, dispatch and delivery through a fully checked reply. The
[archive test](test_window.py) checks those assumptions on all four
candidate waiter traces. Extra delays plus delivery measured
0.589–1.595 ms. A poll timeout gives no guarantee of CPU service.

[The native check](boundary.py) extracts the waiting predicate from
the two candidate sources, requires them to agree and tests the Blood
expression against 72 Lean outputs around 100, 700 and 1,000 ms.
Changing `<` to `<=` failed at equality. This leaves the extraction,
compiler, timestamps and the surrounding worker code trusted. It
cannot prove the server will receive the next GET.

## Does the cost hold up?

The [main run](series.jsonl), [returning peer](reuse.jsonl),
[competing task](compete.jsonl) and [repeat](repeat.jsonl) cover 148
fresh processes. Current passed 57/66, the candidate 66/66 and the
long rule 8/16. The long rule ran only the two controlled workloads.
Eight of the nine current misses were forced reuses. The other was
one EOF noticed before sending in an ordinary crowded launch. No
worker trace identifies the cause of that EOF.

* Each of 16 busy launches per policy checked 41 replies on each of
  eight clients plus the waiter. Announced closes allow reconnects.
  The split variant starts the next GET before pausing. All eight
  launches per policy completed. Waiters took 1,007–1,219 ms across
  the two policies. These connections already held request bytes.
  The idle replacement deadline does not apply.
* Paired GETs, full capacity without a waiter, initial silence, idle
  after a reply and seven partial requests with one idle peer all
  passed twice per policy. In [four separate controls](unmoved.jsonl)
  no handover had occurred. Both builds still closed before 350 ms,
  producing either a noticed EOF or a lost reuse depending on reader
  delivery. Here `old` means current and `new` means candidate. These
  four records lack individual binary hashes.
* The ordinary crowded workload used 16 clients for three seconds.
  Median server CPU per checked reply rose from 121.2 to 147.4 µs.
  The candidate cost more in all four pairs with a competing job.
  Peak RSS reached 2,280 and 2,276 KiB respectively. On busy clients
  the medians were 139.5 and 137.4 µs. The peak was 2,272 and 2,276 KiB.
* In [six additional groups](cost.jsonl) we ran all orders of two
  independent baseline processes and one candidate, without a competing
  job. All 18 launches passed. The candidate cost more than both
  baselines three times and fell between them three times. Median
  costs were 177.3 and 196.3 µs. Peak RSS reached 2,276 KiB on both.
  Different host load and different numbers of completed requests
  limit attribution. We repeated the test with a fixed reply count below.

CPU uses each server's process clock during the workload. Client CPU
is separate. RSS comes from Linux smaps before and after the workload
and VmHWM at the end. These are short runs on a shared host. They
cannot show long-term resource recovery.

Reviewer `async_inspect_review` reproduced the results at `76640229`
from a fresh export. The reviewer also identified four contradictions
the replay accepted. The tests now reject early reuse, a missing
selection, impossible busy counts and more closes than replies.

## Does it still cost more for exactly 640 replies?

The earlier tests stop starting work after three seconds. A faster
server can complete more requests. In [this comparison](fixed.jsonl)
each of 16 clients must verify 40 complete replies. We kept seed 1 and
the same distribution for the 39 pauses per client. Each launch has
a ten-second ceiling. We still count a lost attempt or unexpected EOF
as a failure even if a client reconnects and finishes all 40 replies.

Each group contains a candidate and two launches of the current
binary. The six groups cover every order. Each process runs alone
on the client's CPU or shares it with one extra runnable job. We
alternated which placement ran first. Other host work could still
interfere. For each group we compare the candidate with the mean of
its two baseline CPU costs. The baseline gap is their absolute
difference divided by that same mean. Both columns report medians
of six ratios. They describe variation, without a significance test.

All 36 launches delivered 640 replies each, 23,040 total, with no
lost requests or unexpected EOF. Clients stop after reply 40, so
concurrency falls toward the end. This is a comparison of equal
completed work, with reconnects measured separately.

| Extra runnable jobs | Current µs/reply | Candidate µs/reply | Median change within groups | Median baseline gap |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 160.2 | 141.9 | −10.9% | 32.2% |
| 1 | 130.4 | 151.0 | +22.4% | 14.3% |

The two cost columns are medians across launches for each policy.
With a competitor, the candidate cost more than both baselines in
four groups and fell between them in two. Median reconnects rose
from 114 to 116.5. The median of each launch's p99 for first replies,
including connect time, rose from 250.1 to 278.2 ms. Without that job
it fell from 314.4 to 303.6 ms. Peak RSS stayed at or below 2,276 KiB.

Equal reply counts did not remove the reversal. Neither the CPU gap
nor the small difference in reconnect counts identifies its cause.
A [follow-up using a single executable](attribution/) recorded 19
different timing decisions in 6,482 observations, with no completed
idle retirement in the crowded traces. Separate builds reversed
their CPU ranking with a competing job. The cause remains open.

## Reproduce

From the repository root on Linux, use Blood 0.0.19, Lean 4.19 and
Python 3.12. The server input is `dfaa1b9e`. Recorded client and server
used CPU 0, or CPU 0 and 1 for separate placement. The host allowed
four CPU equivalents. The namespace launcher was denied, so these
runs used exclusive ephemeral ports. Run the network steps serially.

```sh
source env.sh
p=tests.server.admission.handover.window
c=tests.server.admission.handover.clock
python -B -m unittest "$p.test_window"
python -B -m "$p.replay"
python -B -m "$p.cost"
python -B -m "$p.cost" --fixed

work=$(mktemp -d)
python -B -m "$p.build" "$work" --policy window current long
python -B -m "$p.boundary" "$work"
# This command should fail its equality assertion.
python -B -m "$p.boundary" "$work" --mutate
```

Each capture keeps every workload miss and exits 1 when any failed.
Expect failures on the controls. Repeat the original commands even
when a later comparison passes.

```sh
python -B tools/netns.py python -B -m "$p.run" "$work" --cases waiter crowded busy split idle silent started full paired > "$work/series.jsonl"
python -B tools/netns.py python -B -m "$p.run" "$work" --cases reuse > "$work/reuse.jsonl"
python -B tools/netns.py python -B -m "$p.run" "$work" --cases waiter reuse --compete > "$work/compete.jsonl"
python -B tools/netns.py taskset -c 0 python -B -m "$c.control" "$work/current/probe/examples/blood/probe" "$work/window/probe/examples/blood/probe" > "$work/unmoved.jsonl"
python -B tools/netns.py python -B -m "$p.run" "$work" --cases crowded busy > "$work/repeat.jsonl"
python -B tools/netns.py python -B -m "$p.cost" "$work" > "$work/cost.jsonl"
python -B tools/netns.py python -B -m "$p.cost" "$work" --fixed > "$work/fixed.jsonl"
```
