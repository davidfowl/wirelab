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
check. Time every split waiter from connection attempt to verified reply
even when all eight places are protected. Both ordinary and timed split
runs must finish in strictly less than a second.

## What changed in the #303 trial?

[819e2e5d](https://github.com/davidfowl/wirelab/commit/819e2e5d) is the server release candidate. [ea389156](https://github.com/davidfowl/wirelab/commit/ea389156) adds the trial to that source. **The trial remains unqualified.** Both builds missed both split deadlines during other builds on this host. The one-second checks still start at the connection attempt and include the entire verified reply.

With a quiet queue of eight new clients, the full 512-place listener used to retire 64 owners before its first accept. The trial fills each place before it can retire another. A departure cancels a pending observation even if a new client makes the table full again. [Vigil](../../../../../spec/vigil/refill_notice.vigil) checks the watcher and the worker separately. It also checks eight turns with no processing or scheduling delay. The 50 ms recheck counts toward the next 100 ms interval, so eight idealized turns take 850 ms. All three deliberate mistakes fail.

| First qualification on a shared host | Release candidate | Trial |
|---|---:|---:|
| Total passing checks | 4 / 14 | 12 / 14 |
| Retirements for 1 arrival at 24 places | 3 | 1 |
| Retirements for 3 arrivals at 16 places | 4 | 3 |
| Retirements for 8 arrivals at 512 places | 64 | 8 |
| Retirements for 65 arrivals at 512 places | 128 | 65 |
| Last of 8 arrivals at 8 places | 1,238.971 ms | 870.421 ms |
| Returning owner reused its connection | No | Yes |
| Quiet case, second waiter | 154.228 ms | 658.992 ms |
| Split waiter, ordinary / timed | 1,358.892 / 1,253.742 ms | 1,268.286 / 1,472.122 ms |

The tradeoff is visible in the quiet case. An owner already idle when a reply made room gets at least 600 ms from the start of that idle period. A waiting client can pay for that protection. The [native and Lean comparison](watch/boundary.py) checked 300 assertions over 75 timestamp triples. Changing the cutoff to include equality failed.

The release candidate also had an unexpected announced close at 8/6 and missed the 8/7 deadline. All eight trial bursts had exactly one retirement per arrival and a verified second GET on every remaining connection. The crowded, full and paired workloads passed on both builds. Timing on this shared host cannot establish a speed ranking.

### Where did the split waiter spend its time?

Eight owners each got 41 replies, sending the first byte of the next GET with every request except the last. All eight slots remained occupied. In a separate [diagnostic](first_accept/vacancy.py) on the trial the earliest final suffix started at 1,552.302 ms. The first slot became free at 1,552.852 ms. Accept took another 0.018 ms, the worker started 0.032 ms later, and the waiter verified the reply at 1,553.540 ms. Keeping just the measured client sleeps and first follow-up start gave a lower bound of 1,116.519 ms.

A separate control preserved **all 328 owner replies** at each capacity. At eight places the release candidate and trial took 1,580.270 and 1,595.511 ms. At nine they took 3.735 and 5.750 ms. The spare place is diagnostic only. It cannot qualify the eight-place listener.

[First.splitFloor](first_accept/First.lean) proves a conditional bound. With 39 actual pauses of at least 31 ms on every connection and a head start of at most 200 ms, no slot can turn over before 39 × 31 − 200 = 1,009 ms. This assumes all eight owners keep their place through the final suffix. Neither faster dispatch nor removing all exchange costs suffices on that schedule. The theorem makes no assumption that the OS always oversleeps.

### What did the server spend on equal work?

Each [fixed-work run](first_accept/capture.py) kept 16 clients on eight places for 128 verified GETs per client, seed 1, with the server on CPU 1 and the driver on CPU 0. Every run reached 2,048 replies. The final release-candidate run failed because a retry hid a lost GET on a reused socket. A recovered reply still counts as a loss.

| Build in run order | Server CPU ms | Driver CPU ms | Admission p99 ms | Peak KiB | Lost GETs |
|---|---:|---:|---:|---:|---:|
| Release candidate | 317.930 | 617.013 | 684.51 | 2,788 | 0 |
| Trial | 274.085 | 636.301 | 576.04 | 2,764 | 0 |
| Trial | 283.497 | 692.293 | 519.61 | 2,744 | 0 |
| Release candidate | 593.157 | 1,074.107 | 556.82 | 2,788 | 1 |

The trial used less server CPU in these two pairs. Client CPU and the release candidate varied substantially. This does not establish a repeatable CPU improvement.

### After compilation stopped

On 29 December 2026 we kept the same binaries, CPUs and deadlines.
The server ran on CPU 1 and the client on CPU 0 for the busy cases.
The qualifier runs preceded the four fixed-work runs. No other suite
ran during this repeat. The qualifier returned failure for both binaries.

| Measurement | RC1 | Trial |
|---|---:|---:|
| Passing checks | 5 / 14 | 12 / 14 |
| Retirements for 1 arrival at 24 places | 3 | 1 |
| Retirements for 3 arrivals at 16 places | 4 | 3 |
| Retirements for 8 arrivals at 512 places | 64 | 8 |
| Retirements for 65 arrivals at 512 places | 128 | 65 |
| Last of 7 arrivals at 8 places | 1,085.964 ms | 751.317 ms |
| Last of 8 arrivals at 8 places | 1,206.336 ms | 853.519 ms |
| Returning owner kept its place | No | Yes |
| Quiet case, second waiter | 250.368 ms | 651.958 ms |
| Whole requests, waiter | 14.575 ms | 13.611 ms |
| Split, ordinary | 1,150.268 ms | 1,004.839 ms |
| Split, timed | 1,121.080 ms | 1,001.122 ms |

On the timed trial the earliest final suffix started at 1,000.142 ms.
The waiter verified its reply 0.981 ms later. The client sleep floor
was 977.459 ms. This run leaves some opportunity to reduce exchange
costs. It also illustrates why a faster accept after the suffix
cannot recover the full delay. The zero-cost projection on the timed
RC1 run already exceeded one second at 1,044.569 ms.

| Build in run order | Server CPU ms | Driver CPU ms | Admission p99 ms | Peak KiB | Lost GETs |
|---|---:|---:|---:|---:|---:|
| RC1 | 370.205 | 807.296 | 490.99 | 2,784 | 0 |
| Trial | 293.582 | 602.195 | 246.03 | 2,740 | 0 |
| Trial | 282.671 | 609.952 | 235.96 | 2,736 | 0 |
| RC1 | 308.185 | 603.981 | 310.97 | 2,796 | 0 |

All 8,192 replies passed without a lost GET. The trial used less server
CPU in each pair, including both earlier pairs under load. The quiet
second waiter still pays about 402 ms in this repeat. The trial also
passed 297 server and 28 storage schedules on the same example.
The nine [idle controls](../../../../../evidence/check-idle-slots.py)
all caught their mutations. These results leave both split misses open.

| Native Blood example | SHA-256 |
|---|---|
| RC1 | `9920a73c4b4a266c89ac6e8782289299fe357b3c0db9a84d1f5a89a1fb427f21` |
| Trial | `e6c4e0e1336b617eea53d1de038b757bfb3d8ef526e2d5ae0377fcbcefcdac99` |

### Reproduce the diagnostics

From the root on Linux with the project tools, two available CPUs numbered 0 and 1 and permission to use a network namespace, run the following. Both timed commands exit unsuccessfully on a missed deadline. Run them separately so a failure cannot hide a later result.

```sh
source env.sh
(cd examples/blood && blood build -o hello)
trial=tests.server.admission.handover.window
work=$(mktemp -d)
python3 -B -m "$trial.first_accept.build" "$work" vacancy
python3 tools/netns.py taskset -c 0,1 python3 -Bu -m "$trial.qualify" examples/blood/hello
python3 tools/netns.py taskset -c 0,1 python3 -Bu -m "$trial.first_accept.vacancy" \
  "$work/vacancy/examples/blood/probe" --ordinary examples/blood/hello
lean -DwarningAsError=true tests/server/admission/handover/window/first_accept/First.lean
python3 -B -m unittest "$trial.first_accept.test_first_accept"
```

The ordinary build has no hooks. The diagnostic uses a disposable copy and records the clock under the table lock on the transition from zero vacant slots to one. The successful accept includes this timestamp. The replay requires that the waiter is next after all eight owners and that the vacancy lies between the earliest final suffix and the start of that accept. Recorded timing includes instrumentation costs. For the baseline comparison pass a separate build of 819e2e5d to the same qualifier and as the ordinary binary.

For the equal-work comparison, set `BASE` to the absolute path of that separate ordinary 819e2e5d binary. Keep the exit status as well as the output.

```sh
python3 tools/netns.py taskset -c 0,1 python3 -Bu - "$BASE" <<'PY'
from pathlib import Path
import sys
from tests.server.admission.handover.window.first_accept.capture import sample

base, trial = Path(sys.argv[1]), Path("examples/blood/hello").resolve()
failed = False
for binary in (base, trial, trial, base):
    row = sample(binary, "cost", 8, "plain")
    print({key: value for key, value in row.items() if key not in ("clients", "events")})
    failed |= not row["passed"]
raise SystemExit(int(failed))
PY
```

## Which delay can a faster server change?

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
sender need not provide the slot. Only the original elapsed time
determines the deadline verdict.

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
