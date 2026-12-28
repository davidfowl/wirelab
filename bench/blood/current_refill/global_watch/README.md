# Which idle connection can leave a shared listener?

[Timing each direction of EOF](armed_tail.md) found the server
freed the slot within 38 µs of reading zero. All five marked
misses were already late before the first final send attempt.

[Sleeping through partial requests](armed_move.md) reduced server
CPU in six of six held pauses and preserved all 12 handover
returns. The original split check still missed 12 of 24 waits.

[Waiting between idle checks](move_aligned.md) lowered server CPU
in five of six quiet pauses. The whole-wave result reversed on
independent reproduction. Ten of 24 split deadlines still missed.

[Remembering when the donor actually leaves](release_move.md)
saved all 12 returning GETs lost by the old shared directory.
All 48 second waiters met the deadline. Two separate untraced
split waits still missed.

[Recording the actual drain decision](release_clock.md) distinguished
six prompt EOFs from six expirations. With a first possible suffix
at 925 ms and all other slots protected, the full 100 ms drain
alone puts the waiter past one second.

[Trying one accept before polling again](vacant_probe.md) reached
the waiter on all six marked runs. In four of five with observed
EOF, the deadline had passed before the slot opened. One release
had no EOF mark. The separate split check missed all twelve waits.

[Tracing worker messages](look_turn.md) found 222 of 695 hints
went to a worker already holding the watch. [Keeping only one
outstanding hint](pending_look.md) saved one send in 952 attempts.
The separate one-second admission check still passed only 4/12.

[Matching the actual seat](turnover_seat.md) showed Blood released it
6–187 µs after observing EOF. All eight missed waits in that check
were already late before anyone attempted the final suffix.

[Reusing receive buffers](receive_spare.md) cut growth from 40 visits
to one. Both orders still missed the one-second admission deadline.

[Reserving four queue places per room](room_credit.md) let all four
rooms transfer work in both orders. With 16 unreserved places one
room could still take every entry in the controlled schedule.

[Sharing four queue places](shared_guest.md) let a free worker
serve three guests behind a stalled visit. One room could still
take all four places in the socket fixture.

[Four guests per transfer](four_guests.md) put more work on helpers
in both orders. Peak overlap rose in one and fell in the other.

[Client header conversion](header_memo.md) used 20 ms of CPU across
eight overlapping clients. Even removing its entire wall time on each
path leaves seven of eight instrumented misses too late.

[Starting the watch on the caller](parent_watch.md) still left one
long connect. All four long connects across the two builds followed
129 pending connections and recorded a TCP retransmission.

[Reusing the request backup](head_spare.md) avoided 39 capacity
increases in 40 fixture visits. Only 9/24 split checks passed.
Four separate upload checks spent a second connecting a partial
POST before the waiting GET began.

[The eighth owner](eighth.md) shows how one unfinished request
and a retiring client's TCP close affect the one-second wait
across native Blood, native Rattle and C#.

[Waking on the first idle return](armed_idle.md) cut four-watch
server CPU during a held pause. Ten split waits still missed.

[Reusing reply storage](reply_spare.md) reduced capacity growth to
one of 40 encoder visits. All 48 slow readers kept their original
response through three replacements. Seven split waits still missed.

[Counting vacancies](occupancy.md) lets a reply check four room
counts instead of up to 1,024 slots. The election still checks
every timestamp. The split deadline remains open.

[One arrival without a replacement](one_arrival.md) drew exactly
one closing reply in all six checks on the earlier watchdog build.

[Separate client processes](client_process.md) still missed four
of six waits, as did the original threads. Reconnects can already
have completed before a second client sends its final request.

[Parking the watchdog](guard_park.md) removed four timers on an
empty turn. Fourteen of 24 admission waits still missed. In six
of seven traced misses every final send attempt came too late.

[Reusing drain storage](drain_scratch.md) cut 16 buffer growths
to one in the native fixture and retained 8 KiB per used table.
Eleven of 24 admission waits still missed their deadline.

[Dispatch on four CPUs](dispatch_width.md) shows four Blood helpers
can enter one controlled batch together. All four staged HTTP bursts
still missed the same-batch overlap check.

[Receive timestamps](receipt_budget.md) bound the time between
output preparation, kernel receipt and client verification. The
later interval was longer in 1,870 of 1,872 exchanges before the
final requests. One of six admission waits missed the deadline.

[Client wake and worker clocks](wake_budget.md) place each 30 ms
pause and the preceding request on one timeline. The ordinary
example missed one of six waits. Marked launches missed seven of 12.

[Buffered heads](prefix_mirror.md) can move without rewriting the
same unavailable stamp. The split deadline still fails.

[Check input again](recheck.md) between a full scan and idle close.
The native fixture distinguishes both poll placements. The split
gate passed 12/12 then 7/12. In [39 of 46 traced misses](recheck.md#how-much-could-faster-admission-alone-recover)
across ten builds, no final suffix had been attempted in time.

[A natural vacancy](natural_vacancy.md) during the final poll can spare
the elected guest. The split deadline remains open.

[Direct offers](fanout.md) reached all four helpers, but none took
a guest in the staged burst. The [watchdog comparison](guard_stamp.md)
saw the local worker take an empty queue before each recorded miss.

[One inbox per helper](relay_route.md) checked the four-worker route
in isolation. No successor visit appeared in the first socket burst.

[Relaying a request for help](relay.md) reached a helper, but one
worker consumed all the recorded follow-up work in a staged burst.

[Reusing the formatted Date on each worker](calendar_cache.md) preserved
the tested headers. The CPU savings failed to repeat across orders.

[Skipping scans with no local candidate](quiet_table.md) cut poll setup
but missed 14 of 24 split deadlines and lost on concentrated demand.

The [guarded build](#can-another-watch-take-the-last-waiter-during-retirement)
passed 24 full and eight skew cases. Its two-watch configuration led
pinned Hyper in five of six pairs at 1,000 active clients with builds
idle. Hyper led in five of six at 100. Keep this experiment off the
production path. The [Rattle comparison](#does-overlapping-waits-help-in-rattle)
shows why a single waiting client per room limits burst admission.

[The first four-watch trial](../#what-broke-under-pressure) chose the
oldest local connection even when an older one was on a different watch.
Keep RFC 9112 §9.3.2 response order. Our stricter local policy for #303
admits a waiting peer within one second, requires a real waiter for
each vacancy, and retires the oldest eligible idle socket across all
watches. An in-progress request, pending response or returning byte
must survive. An application can still voluntarily hand over at a
complete response boundary. No retirement is due with space elsewhere.

Try publishing idle timestamps to separate arrays in watch order.
Only admission takes the group lock and inspects every array. Leave
the ordinary byte path local to one poll set. Check zero, one, eight
and larger arrival bursts with 512 slots and the same eight workers.
Require exact survivor identities and reuse on the original sockets.
Retain every miss. Check sparse and busy GETs against pinned Hyper and
the ordinary store. The target is higher paired throughput across
independent orders with no regression in correctness. A single fast
launch or a reduction in client dispatch time cannot establish it.

A non-owner must not open a batch while the elected owner is still
waiting to confirm. Otherwise a third event can make the oldest busy,
and the next socket could lose its own confirmation interval. Compare
the first implementation with [the deferred budget](fixed.py).

### Can we avoid concentrating small bursts on one watch?

At 100 warmed connections the first four-way trial sometimes left
80 peers with one watch. Give another watch a chance to accept if
this watch is already four connections ahead of the least loaded.
Use a single 1 ms deferral at a time, then allow progress even if
the other watches cannot accept. Keep the existing 64-accept limit
and do not delay a pressure refill. Compare the distribution, admission
and all active metrics. Any improvement has to survive reversed order.

## What changed

[Build](build.py) applies the same-owner experiment to Blood at
`e19c5f8a` in a temporary directory. One Store, a 128 MiB body
budget and eight workers serve duplicated descriptors for one kernel
accept queue. Each watch has an equal share of workers and slots.
Each slot publishes zero for a vacancy, a sentinel while unavailable
and the idle time otherwise. Under pressure the owning table, election
gate and publication locks give a snapshot in fixed lock order. Only
the elected owner may reserve a retirement. A departure or fill changes
the generation so an old queue observation cannot be used again.
After a final readiness check the owner tries one refill. Each further
retirement needs fresh demand. The batch allowance stays at one eighth
of eligible peers, rounded down with a minimum of one and a cap of 64.

In both orders the [first build](full.jsonl) and [correction](fixed-full.jsonl)
passed all 12 combinations of one, two and four watches with 0, 1, 8
and 65 arrivals. The worst elapsed times were 330.074 and 418.039 ms
respectively. With a vacancy elsewhere no client left. With one byte
of the oldest client's new request in flight, only client 1 left and
client 0 finished that request. Both builds passed all eight [extra
cases](fixed-skew.jsonl). Each case checked 512 replies on the surviving
and newly admitted sockets.

Those checks missed a bug. A watch that didn't own the oldest could
open the batch before the owner acted. When the oldest got busy the
replacement could lose its grace. [The native regression](test_turn.py)
replays that interleaving on the actual election functions with a
synthetic clock. The first build acted at 250,000,001 ns. After moving
the budget grant to the owner, the replacement still waits one ns
before its own deadline and can leave at 300,000,001 ns.

See [Lean and TLC](MODEL.md) for the election and its assumptions.
[Vigil](../../../../spec/vigil/refill_edge.vigil) checks that a sibling
vacancy is used and a loaded watch defers at most once under exact timer
dispatch. The mutants close unnecessarily or defer twice. These are
bounded models without native marks. Readiness can change after a poll.
The prototypes retain per-watch response accounting and watchdogs.
Process termination in this trial does not establish coordinated shutdown.

## Does it scale?

Median checked GET/s with four shared CPUs, three rounds in each order.
The reversed correction used an independent rebuild with the same digest.

| Build | Clients | Four watches forward / reverse | Hyper forward / reverse | Paired wins |
|---|---:|---:|---:|---:|
| Corrected | 100 | 83,208 / 88,453 | 117,460 / 168,216 | 1 / 1 |
| Corrected | 1,000 | 88,718 / 137,840 | 78,439 / 143,561 | 2 / 1 |
| Balanced | 100 | 154,632 / 130,263 | 141,905 / 177,008 | 2 / 0 |
| Balanced | 1,000 | 162,373 / 164,603 | 170,939 / 140,270 | 1 / 3 |

The [bounded deferral](balance.py) passed 12 full cases (worst 328.487 ms)
and eight skew cases. It narrowed the small-pool imbalance.
It did not secure a win in both orders. At 1,000 clients in reverse,
dispatch p99 was 8.84 ms against Hyper's 18.55 and exchange p99 was
7.02 against 13.99. In forward order Blood lost on both. Server CPU
per GET also reversed, from 8.58 vs 8.33 µs to 8.08 vs 9.22 µs.
The [sweep](cpu.jsonl) is for the **first** build only. With one,
two and four shared CPUs at 1,000 clients its four watches delivered
41,457, 76,978 and 126,095 GET/s. Shipping Blood delivered 49,127,
65,775 and 81,164. That single-core cost matters. See below for a paired sweep of
the balanced design.

## Reproduce

Use the [comparison pins and setup](SCALE.md). The host used the timing
lock because network namespaces were unavailable. Keep output files
fresh. Each build ran native check, lint and compile. Compiler advisories
remain. Set `pin` to the matching digest below.

| Build option | File prefix | Candidate SHA-256 |
|---|---|---|
| `--first` | empty | `d2299ad836045607303fbe5cba48b714c5be37fe17f6992a44a550683c62804e` |
| default | fixed- | `49aa786373de12926124b8e7823fddd2fb2b9d45991343fae69373d9e6156ddb` |
| `--balanced` | balanced- | `646b95a3329e672c9863caa0d79e9d857ee78cf974eac187c23c4935ea338d3b` |

```bash
source env.sh
m=bench.blood.current_refill.global_watch
python -B -m "$m.build" "$candidate"
python -B -m "$m.model"
python -B -m unittest "$m.test_turn" "$m.test_model" "$m.test_checks" "$m.test_scale"
taskset -c 0,1 python -B -m "$m.full" "$out/full.jsonl" --sha256 "$pin" --capture "$candidate"
taskset -c 0,1 python -B -m "$m.skew" "$out/skew.jsonl" --sha256 "$pin" --capture "$candidate"
```

For the opposite full order add `--reverse` with a new filename.
Omit `--capture "$candidate"` to replay. The [scale runner](SCALE.md)
preserves misses as exit 1. Neither a short run nor these admission
checks qualify a production change.

## Can publication wait until the first full table?

Until a partition fills, its vacancy vetoes every retirement. Skip
per-request publication there. On the first successful accept of the
last place, publish the other slots under the table lock and publish
that place last. A worker holding a slot counts as busy. Keep publication
enabled forever after, so repeated refills cost no extra table scans.
Require the same survivor, deadline and scaling checks as before.

The [delayed variant](lazy.py), built with `--delayed`, produced
`ed1740eb98a6c2a58303b71b8d39368897952c6f8306eb855f070289b41313e5`.
An independent rebuild matched it. All 24 full cases and eight skew
cases passed. [TLC](MODEL.md#first-publication) exercises an incumbent
with a worker as the last place fills. The first-full latch survives
departures. Warm occupancy alone cannot show which path ran.

| Clients | Four watches forward / reverse | Hyper forward / reverse | Paired wins |
|---|---:|---:|---:|
| 100 | 141,104 / 89,002 | 90,582 / 110,113 | 1 / 2 |
| 1,000 | 135,214 / 118,033 | 159,497 / 79,896 | 1 / 3 |

At 1,000 clients, server CPU was 8.89 / 9.46 µs per GET against
Hyper's 7.88 / 9.14. The comparison failed in both orders. Retain
the simpler balanced variant for the CPU comparison.

## How does the balanced build use more CPUs?

Use a separate diagnostic pass to count system calls with the same
store and checked client. Compare one and four balanced watches and
pinned Hyper. Look for extra polling, receives, writes or wakeups as
the watch count grows. Include startup, warmup, teardown and one PUT
in every count. Never compare traced throughput.

### Scaling the balanced build

[Forward](balanced-cpu.jsonl) and [reverse](balanced-cpu-reverse.jsonl)
at 1,000 clients. Each row keeps all eight Blood workers and the same
1,024 slots. The client shares the CPU set. Reproduce using the paired
[scale commands](SCALE.md) with `--cpu-sweep` and the balanced digest.

| CPUs | Four watches GET/s | Hyper GET/s | Four watches CPU µs/GET | Hyper CPU µs/GET |
|---|---:|---:|---:|---:|
| 1 | 46,081 / 43,448 | 47,294 / 52,466 | 9.78 / 10.02 | 8.88 / 7.57 |
| 2 | 73,307 / 69,152 | 70,545 / 124,439 | 10.41 / 11.36 | 9.03 / 7.08 |
| 4 | 118,551 / 155,746 | 121,139 / 139,857 | 10.26 / 9.25 | 7.65 / 9.43 |

With four watches the one-to-four speedup was 2.57× / 3.58×.
Hyper reached 2.56× / 2.67×. Neither direction cleared the Blood
controls. At four CPUs the balanced build used more CPU per reply
than shipping in both orders. Dispatch and exchange changed differently.
In reverse on four CPUs Blood's dispatch p99 was 7.56 vs Hyper's 7.00 ms
and exchange p99 was 10.18 vs 11.18 ms. Forward gave 9.20 vs 11.13
and 7.77 vs 8.12 ms. Separate percentile samples cannot be subtracted
to infer server time. A fixed four-watch default would cost extra on
small CPU sets. Keep the default unchanged.

### System call counts

[Aggregate counts](calls.jsonl) with strace 6.13, 100 connections,
100 warm GETs and 2,000 active GETs in each process. All three had
2,101 writes including the PUT. One and four watches made 4,261
and 4,313 recvfrom calls including 2,090 and 2,078 errors. Hyper made
2,201 with zero errors. Blood's `await_head` probes the socket again
after a reply, normally finding no data. The totals include shutdown
and do not identify individual errors. Blood called fcntl 2,292 and
2,490 times versus one for Hyper. Increasing the watch count raised
poll waits from 418 to 1,259 and reduced futex calls from 3,802 to
603. Tracing changes scheduling. These counts cannot establish the
cost or origin of any call.

```bash
taskset -c 0-3 python -B -m "$m.calls" "$out/calls.jsonl" --capture "$out/active" "$candidate" "$hyper"
python -B -m "$m.calls" "$out/calls.jsonl"
```

## Does a smaller first receive help?

Keep the second receive and the edge-triggered drain rule. In the
balanced build, ask for 512 bytes instead of 8,192 only when awaiting
a head with an empty buffer. A partial head goes back to the ordinary
read size. This is a read quantum, never a limit on a request.
Require the same GETs, full-listener checks and CPU gates. Test
fragmented and pipelined requests at 511, 512, 513 and 4,096 bytes.
RFC 9112 §9.3.2 still requires ordered responses. The client must
receive the body selected for each target on the same socket.

The `--small` variant produced
`4b15c6452a0141f76af07b953414a00d64f736a7ce5c1a8c6658984abbcd5dd6`.
A separate rebuild matched the digest. The first read can contain
body bytes, so even with unchanged body refills a larger request
may take more reads. The four-watch forward / reverse medians were
53,801 / 145,246 GET/s at 100 clients and 48,265 / 90,745 at 1,000.
Hyper delivered 100,579 / 129,133 and 104,400 / 89,120 respectively.
Even with the higher median at 1,000 in reverse, Blood won only
one pair out of three and dispatch p99 was 36.64 ms. Drop this
change from the next trial.

## Does a known nonblocking descriptor need another mode check?

In the diagnostic above, fcntl counts exactly matched failed receives
plus all accept attempts for both Blood processes. Test this clue in
the Linux-only balanced adapter. Its accepted stream descriptors come
from `accept_nonblocking`. Use the ordinary 8,192-byte quantum and
read directly into the buffer only in `await_head`. Expect fewer fcntl
calls while retaining the follow-up read. A zero-length result still
means EOF, EAGAIN still parks, and interrupted reads retry. Preserve
body and handover reads, compare the same controls and require
ordered replies and timely EOF on a write half-close.

The pinned compiler rejected [the experiment](direct.py) at service
wiring. Wire does not declare `.Ffi`. The package and service boundary
stay unchanged. `--probe-libc` stops at check and the negative test
requires that specific diagnostic. There is no throughput result for
this probe. The two counts above suggest a hypothesis only.

### Recheck the read boundary

Run [heads](heads.py) on both the balanced and small builds, each with
its own digest. Each passed 28 ordered pairs per configuration with
one, two and four watches. An additional GET followed by a client
write half-close returned the expected body and EOF. Including two
setup PUTs this checked 177 replies per binary. A send split is a client
action and cannot force a particular TCP segmentation. The small build
also passed 24 full cases and eight skew cases. These tests exercise
byte order and progress, not sustained rates or allocation counts.

```bash
taskset -c 0,1 python -B -m "$m.heads" "$candidate" --sha256 "$pin"
```

## Can four concurrent drains meet the burst deadline?

Cross-check #368's 65-waiter recording against #303's matching
512-place case. Require the same original sockets, rank order and
one-second deadline. Bound total available time from the first start
to the last start plus one second. If every departure occupies a place
for 100 ms and at most four can drain at once, 65 departures require
more time than is available. Also check what changes if grace and
drain share a reservation, or if a peer finishes draining early.

Rattle's [four-room capture](https://github.com/davidfowl/wirelab/blob/8447a6c0079a34598c18f4b9b8db7aa25fe373a2/bench/scale/rattle_watches/retain-burst.jsonl)
spread the 65 starts over 16.241097 ms. Allow the last start its
entire second. Each concurrent drain can contribute at most 1,016.241097 ms
of work by that deadline. The [native constants](https://github.com/davidfowl/wirelab/blob/8447a6c0079a34598c18f4b9b8db7aa25fe373a2/src/rattle/src/phase.rs#L10)
give a 100 ms drain timeout. If every incumbent needs all of it, the
6,500 ms of work requires at least **seven simultaneous drains**.
With the [50 ms grace](https://github.com/davidfowl/wirelab/blob/8447a6c0079a34598c18f4b9b8db7aa25fe373a2/src/rattle/src/room.rs#L1062-L1065)
included in the same reservation, total work requires at least ten.
If each reservation stays on one lane for its entire 150 ms, at most
six fit per lane. That raises the minimum to **eleven**. A lane here
means a sequence of non-overlapping waits. It needs no dedicated thread.

[Lean](Burst.lean) proves these necessary bounds given the service
and packing assumptions. A timeout is an upper limit, so the full
100 ms assumption needs care. The [driver](../../../../tests/server/admission/handover/window/watch/batch/run.py)
keeps all incumbents open until every newcomer has replied. It does
not record individual server drain times. If all those drains finished
immediately, the same arithmetic permits four parallel grace intervals.
No bound proves sufficiency or applies to a design that reuses a place
before drain completion. Extra held sockets also consume descriptors
and memory. Include those costs when comparing designs.

[Replay](burst.py) pins the Rattle recording, checks both exact closure
lists and all 512 reused connections, and reads the two constants
from the recorded revision. Rattle missed 52 deadlines, worst
4,961.111 ms. [Balanced Blood](balanced-full.jsonl) missed none,
worst 273.649 ms with starts spanning 2.520197 ms. Timing runs were
separate. The clients measure through reply verification. No per-call
attribution or production capacity follows. The replay preserves exit 1
for Rattle. Pass a checkout containing the pinned Git object.

```bash
git fetch origin wirelab-rattle-watches
python -B -m "$m.burst" .
```

### Does overlapping waits help in Rattle?

[Compare](compare.py) four watches with eight workers, 512 occupied
places, 65 new clients and the same application checks. The matched
[Rattle experiment](https://github.com/davidfowl/wirelab/tree/ef013826931cf46df4fee5798d771a139c425b5f/bench/scale/rattle_watches)
keeps the original reader. One version holds a single waiter per
room. The next allows 16 waiting and 16 assigned to drains per room.

| Arm | Start spread ms | Last send ms | Worst elapsed ms | Late | Server CPU ms |
|---|---:|---:|---:|---:|---:|
| Blood balanced | 2.52 | 2.56 | 273.65 | 0 | 12.83 |
| Blood independent rebuild | 4.50 | 4.63 | 291.19 | 0 | 25.75 |
| Rattle single waiter | 4.14 | 4.18 | 3,784.13 | 48 | 102.17 |
| Rattle overlap | 20.53 | 20.96 | 359.06 | 0 | 90.12 |
| Rattle independent repeat | 16.28 | 16.70 | 270.69 | 0 | 14.26 |

All rows retired clients 0–64 and verified 512 live connections.
Rattle improved despite a wider client start spread. The CPU variation
precludes an efficiency claim. A later queue cap review and the costs
of accepted but unserved sockets remain separate from this first trial.
Run `python -B -m "$m.compare" .` after fetching the Rattle branch.
It returns 1 for the original Rattle miss. The independent balanced
Blood run also passed every smaller case, with 404.701 ms worst
across all watch counts.

## Can another watch take the last waiter during retirement?

Local policy for #303. A natural departure on a different watch must
not let that watch consume the waiter after election and before the
owner detaches. The balanced trial left this as the Join assumption
in [Election](Election.tla). Test the actual reservation gate and
its negation with a vacancy during the reservation. Require the same
full, skew and throughput checks.

Build with `--guarded`. The digest was
`8441c0f6749a250b670dde0af957c5645e9aac6c3956f342fa042ba623d38f8c`
in both builds. [The gate](reservation.py) is shared with election
and only checked when an acceptor has room. Its unguarded mutant
fails the [native test](test_turn.py) during the last poll. The
[model notes](MODEL.md#a-natural-vacancy-during-a-reservation) spell
out which transitions are covered. An independent review identified
this risk. The socket tests passed even on the earlier variant.

[Forward](guarded-full.jsonl) and [independent reverse](guarded-full-reverse.jsonl)
passed 24 full cases. The 65-arrival four-watch cases took 270.594
and 679.487 ms. Every case checked the expected closure identities
and 512 replies on the remaining connections. All eight [vacancy
and partial-head cases](guarded-skew.jsonl) passed too.

### Guarded throughput

The [forward](guarded-scale.jsonl) and [independent reverse](guarded-scale-reverse.jsonl)
comparison exits 1. At 100 clients, two watches won one pair in each
direction. At 1,000 they won two of three in both directions and
delivered 98,205 / 133,684 checked GET/s against 42,891 / 105,471
for Hyper. The paired ratios were 2.29 and 1.001. Server CPU was
9.97 / 9.75 µs per GET against 23.51 / 10.16. In forward order
shipping Blood used 9.43 µs with exchange p99 of 12.32 ms against
14.90 for two watches. The historical control still fails.

The timing lock excluded other benchmark runs. A native Rattle build
and Java model work were observed during forward timing. Hyper's
dispatch p99 reached 38.74 ms at 1,000. Do not use this pair to
estimate a speedup. Keep both files. Run one additional pair with
the same binary hashes, sizes, CPU placement, Latin square, driver
and scoring, after the other builds, models and tests finish. Record
both orders regardless of outcome. This does not isolate external
host activity or the client.

With the other builds and tests idle, **two watches beat Hyper on
median throughput at 1,000 clients in each order and in five of six
pairs**. At 100 they won one of six. The original decision still
returns 1. Do not choose a different configuration per row.

| Clients | Two watches GET/s | Hyper GET/s | nginx ×4 GET/s | Shipping Blood GET/s |
|---|---:|---:|---:|---:|
| 100 | 125,721 / 106,509 | 144,425 / 119,854 | 105,923 / 105,629 | 75,000 / 85,791 |
| 1,000 | 129,641 / 144,567 | 129,048 / 99,099 | 109,040 / 120,970 | 90,049 / 81,697 |

At 1,000, Blood spent 9.61 / 9.67 µs CPU per GET against Hyper's
10.51 / 13.80. Blood exchange p99 was 9.09 / 9.57 ms and dispatch
p99 7.03 / 7.81. Hyper exchange was 19.86 / 15.04 and dispatch
20.59 / 10.47. At 100, Blood spent 8.91 / 9.61 µs against 8.72 /
9.36. [Forward](quiet.jsonl) and [reverse](quiet-reverse.jsonl)
both share four CPUs with the driver. The narrow first-order lead,
the dispatch differences and the low round count limit this result
to the measured workload. nginx serves a file. No sustained trial
or production qualification is implied.

[CPU counters](quiet-cpu.jsonl) sampled around each whole launch
recorded zero throttled periods in 136 / 135 cgroup periods. Group
CPU includes other work. Reaped child time includes the client,
startup and teardown and can omit descendants. Use the server clock
in the individual trials for CPU per GET. [Run](quiet.py) on Linux
with cgroup v2 after the other builds finish, using the pinned
`--guarded` binary and the [scale setup](SCALE.md).

```bash
taskset -c 0-3 python -B -m "$m.quiet" "$out" --capture "$out" "$nginx" "$hyper" "$candidate"
python -B -m "$m.quiet" "$out"
```

### What happens to busy clients?

Before considering a port, exercise the guarded listener with the public
Blood example's projected handler. Hold total workers at eight. Vary only
watch count across one, two and four for the existing idle, partial,
busy, early, queued, descriptor, single-waiter and post-handover checks.
Require the same limits and replies, including the separate split-request
control. Keep traced and untraced split runs apart. Charge all time to
the one-second deadline, including sleeps and time awaiting the first
possible suffix. Preserve failed checks in the record.

[The first run](example-gates.txt) missed the second quiet waiter on
one watch at **1,012.44 ms**. The two- and four-watch cases took 965.6
and 964.8 ms. All three passed the crowded, full and paired handover
tests. The independent [rebuild by scale_driver](example-gates-repeat.txt)
matched the binary hash and passed all six checks. Its quiet waits
were 986.3, 978.5 and 966.9 ms. Neither run localized the original
quiet miss to a particular stage of the server.

| Watches | Split passes, first / reverse | Worst waiter, first / reverse (ms) |
|---|---:|---:|
| 1 | 2/4, 3/4 | 1100.29 / 1001.97 |
| 2 | 1/4, 3/4 | 1138.85 / 1030.41 |
| 4 | 4/4, 3/4 | 995.83 / 1013.43 |

Both [first](example-split.jsonl.gz) and [reverse](example-split-reverse.jsonl.gz)
exit 1. In all three traced misses the earliest final suffix was
attempted after one second. The waiter then took 8.919, 1.903 and
0.876 ms. The client alone did not exhaust the budget in the lower
bound from [Dispatch.lean](../Dispatch.lean). In the 1060.912 ms case
the first finisher spent 46.164 ms in sends and 20.220 ms waiting
for verified replies before its last suffix. Both include scheduling.
We cannot attribute these times to server CPU or infer what happened
in untraced misses. Each traced run checks all 328 incumbent replies.
Server and driver process CPU and server peak RSS are in the rows.

Build and run below in the [same environment](SCALE.md). The wrapper
executes the pinned example in place, keeping its PID. Only the
inherited loopback listener with no per-address cap is covered. The
handler and clients come from the repository. The adapter uses one
128 MiB request budget. It does not exercise the public listener
startup, shutdown or address accounting. Use another destination and
add `--reverse` to both split commands for the independent order.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.build" --example "$out/blood-example"
taskset -c 0,1 python -B -m "$m.public" --binary "$out/blood-example"
taskset -c 0,1 python -B -m "$m.public" --binary "$out/blood-example" --split "$out/example.jsonl.gz"
python -B -m "$m.public" --split "$out/example.jsonl.gz"
```

### Can a successful head read avoid a lock?

The watch records events arriving while a worker owns the socket.
Today the worker clears that flag under the table lock before each
head read, including successful reads. Test a single retry on a pending
report after WouldBlock. Take and clear the report together. Leave
later reports to the existing atomic check at worker return. Preserve
the final empty read, EOF, partial heads, upload handling and ordered
replies (RFC 9112 §9.3.2). A stale report can cause an extra read.
Check the same fragmented pairs, full listener, uneven demand and
active GET gates as the guarded build before drawing a conclusion.

[The retry](news.py) takes the bit under the existing lock at most
once per call to `await_head`. The [model and mutants](MODEL.md#can-a-worker-miss-a-head-read-notification)
address a wakeup during return. The native store built twice as
`5add1ad3409d575b02c0db0a6d6f41cf58a2e45810dad1eb23244e21b56c7116`.
All 84 fragmented and pipelined pairs, three half-closes and eight
[uneven cases](news-skew.jsonl) passed. [Forward](news-full.jsonl)
and [independent reverse](news-full-reverse.jsonl) passed all 24
full cases. The slowest admission in each took 321.315 and 312.602 ms.

Four watches beat pinned Hyper in all six [forward](news-scale.jsonl)
pairs but only one of six in [reverse](news-scale-reverse.jsonl).
At 1,000 clients the medians reversed from 148,119 against 130,033 GET/s
to 125,070 against 142,018. Server CPU moved from 9.57 against 11.22
to 10.73 against 9.87 µs per GET. Blood used 4,111 / 3,969 KiB sampled
peak PSS against 14,803 / 16,212 KiB for Hyper.

In the independent [first](news-repeat.jsonl) and [reverse](news-repeat-reverse.jsonl)
orders by scale_driver, two watches beat Hyper at 100 in four of six
pairs. At 1,000 they won one of six. The four-watch first order at
1,000 had dispatch p99 of 56.69 ms and exchange p99 of 112.90 ms.
Keep that point. Neither comparison passes. Build with `--news` and
use [the paired commands](SCALE.md), including the same negative
controls. The flag changes the guarded store only.

### Is a 2 ms poll useful when every owner is busy?

Keep the guarded example as the control. With a full listener, pending
demand and no eligible seats, try the existing 100 ms pressure cadence.
When the oldest is protected, cap the sleep at its actual 925 ms
boundary. Keep the fast 2 ms poll for changing elections and refills,
all final checks, the 50 ms grace and the 975 ms age floor. A worker
can still volunteer independently. Check the same public and split
workloads and keep every miss. Compare server CPU separately from
client CPU and time to the first possible suffix.

[The paced example](pace.py) passed the [ordinary and handover checks](paced-gates.txt).
Its quiet waits were 976.3, 966.4 and 963.7 ms. But it missed six of
twelve [split waits](paced-split.jsonl.gz). The longest took 1,025.391 ms.
Across those twelve, median server CPU fell to 42.73 ms from 71.16 /
51.78 in the controls. Median client CPU rose to 83.71 ms from 60.16 /
56.99. These separate runs cannot isolate the source of the difference.
Do not adopt the slower cadence on this result. To reproduce, replace
`--example` with `--paced` at build time and add `--paced` to every
`public` command with fresh output paths.

Run the new controls with the pinned TLC jar in `TLC_JAR`.

```bash
python -B -m unittest "$m.test_public"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

### What is built for a request that has not arrived?

In the guarded store, try constructing `Incoming` only after the worker
knows it has a request to process. The head deadline must start before
the same read and the worker must retain the same partial head at park.
Do not skip a read, a parser step or an exchange. Preserve all fields
and the path for a resumed upload or write. Check ordered pairs, EOF,
the full and uneven cases and both active orders. A compiler may
already remove unused initialization.

### How many buffers must survive an idle period?

In a separate guarded store, keep at most one empty head buffer per
request worker. A partial request or pending upload keeps all its bytes
with the connection. Preserve the first and subsequent read sizes,
including the final read to WouldBlock. Skip buffers above 8,192 bytes
of capacity. At eight workers the retained scratch capacity alone must
not exceed 64 KiB across any number of slots. This does not bound
allocator metadata, socket memory or the buffers for live requests.
Compare fragmented, ordered and interleaved requests, checked bursts
and the same paired active traffic. Do not combine with deferred setup.

[Deferred setup](incoming.py) built with `--incoming` as
`78e8ca515d580a0c6f277149e78f4a1516bfa6d388fdce024a10fa2e3c0556ed`.
[Worker scratch](scratch.py) built with `--scratch` as
`8a365de7741addc08eaf4e96509b4b70a1189451fed5768023f29baeac5db3ea`.
Each passed 12 full-listener cases and eight uneven cases. Both
passed the 84 ordered pairs and three half-closes. Including the
original guard, [interleaved](interleave.py) writes checked 1,152
replies across three builds and three watch counts. Thirty-two clients
split PUTs across the head or body, finish in reverse order and
pipeline different GETs for exact body checks. Sleep allows parking
but does not establish a particular worker schedule.

| Four watches | Clients | GET/s | Hyper GET/s | Wins | Server µs/GET | Dispatch p99 ms | Exchange p99 ms | Peak PSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Deferred | 100 | 119,355 / 125,727 | 148,355 / 129,941 | 0/6 | 10.33 / 10.28 | 0.54 / 1.01 | 0.95 / 1.33 | 2,894 / 2,788 |
| Deferred | 1,000 | 87,454 / 126,257 | 105,689 / 90,000 | 3/6 | 15.37 / 10.58 | 12.03 / 8.46 | 26.85 / 9.72 | 4,756 / 4,188 |
| Scratch | 100 | 141,542 / 157,857 | 127,882 / 152,892 | 3/6 | 8.26 / 8.58 | 0.72 / 0.55 | 0.99 / 1.05 | 2,826 / 2,815 |
| Scratch | 1,000 | 123,810 / 131,864 | 154,973 / 120,615 | 3/6 | 10.34 / 9.44 | 14.38 / 9.35 | 12.60 / 10.52 | 4,430 / 4,307 |

Separate orders in the [deferred](incoming-scale.jsonl) and
[reverse](incoming-scale-reverse.jsonl) trials disagree at 1,000.
For [scratch](scratch-scale.jsonl) and its [reverse](scratch-scale-reverse.jsonl)
the 100-client medians beat Hyper in both orders but only one
of three pairs won in reverse. Both overall comparisons fail. These
measurements do not directly count allocations or cache hits.

[Lean](Scratch.lean) bounds the sum of retained capacities given one
entry for each of at most eight leaf workers. This assumes the linear
transfer in the generated code and that Bytes reports its actual capacity.
[The native check](test_storage.py) compares 14 decisions with Lean,
including 8,192 and 8,193 bytes. Neither the proof nor the socket test
establishes an RSS bound. Use the existing paired runner in [SCALE.md](SCALE.md)
and the full, skew and heads commands above with each build. Also run

```bash
python -B -m unittest "$m.test_storage"
taskset -c 0,1 python -B -m "$m.interleave" "$candidate" --sha256 "$pin"
```

### Can one busy watch use spare workers elsewhere?

Use the shared #373 client on the guarded store. Warm 1,000 connections
and issue 20 waves of 100 GETs on the same selected sockets. Compare
one concentrated group with an even split over two and four watches.
Test four and eight total request workers at each width. Hold total
slots at 1,024 and the request budget at 128 MiB. Compare the one-watch
eight-worker variant and pinned Hyper. Observe membership before and
after, outside the timed interval. Require another checked exchange on
every original socket. A client scheduled late counts in elapsed time.

Expect a busy watch to leave other workers idle when all 100 requests
are on that watch. A scalable configuration should beat Hyper in
both shapes, in standalone median and a majority of paired rounds in
each order. Keep failures, dispatch, exchange, CPU and PSS separately.

### One extra worker per busy poll

In the first uneven run, four watches and eight workers used 0.855
cores on concentrated work and 1.283 on spread work. Try a single
extra watch offer when the actual ready list contains at least eight
quick jobs. Offer after setting the watch aside. Consume the hint
on the first pop even if nobody is free. A stale offer carries no
socket. The slow-handler rule and cancellation path stay unchanged.
Compare the existing guard and the new build at eight workers, both
traffic shapes, and retain the ordinary gates too.

### What did the uneven trials show?

In [the first order](demand.jsonl) and [independent reverse](demand-reverse.jsonl),
each launch served 2,000 timed GETs and checked reuse on all 1,000
original sockets. The same ten arms took every position once across
both orders. The driver selected actual registered peers, using the
densest watch in concentrated runs. Equal indices need not identify
the same active set or time since warmup in two launches. Hyper uses
the same stride without a watch filter. It does not partition sockets
by this adapter's rule.

| Watches | Workers | Concentrated GET/s | Spread GET/s |
|---:|---:|---:|---:|
| 1 | 8 | 74,088 / 71,590 | Same selection |
| 2 | 4 | 69,990 / 80,792 | 120,288 / 107,990 |
| 2 | 8 | 67,066 / 70,366 | 83,261 / 119,000 |
| 4 | 4 | 76,021 / 82,230 | 114,091 / 125,106 |
| 4 | 8 | 70,329 / 74,844 | 143,383 / 124,793 |
| Hyper | 4 Tokio | 141,996 / 109,239 | Same selection |

Four watches with eight workers won seven of ten spread pairs against
Hyper and only one of ten concentrated pairs. In reverse the spread
configuration spent 10.76 µs per GET and had dispatch and exchange
p99 of 0.97 and 2.00 ms, with 3,190 KiB sampled peak PSS. Concentrating
traffic took 10.58 µs, 1.32 and 1.71 ms, and 3,092 KiB. Hyper took
10.88 µs, 1.41 and 3.27 ms, and 11,937 KiB. Lower component percentiles
do not guarantee higher throughput. The driver shared the same four CPUs.

The [extra offer](assist.py) experiment compares the unchanged guard
and the new rule head to head at eight workers. In [forward](offer.jsonl)
and [reverse](offer-reverse.jsonl) orders, four watches with help won
nine of ten concentrated pairs against the guard and two of ten
against Hyper. Median rate rose from 66,909 / 74,764 to 87,778 / 95,001.
In reverse the offer cut exchange p99 from 2.18 to 1.35 ms and cost
10.70 against 10.72 µs per GET. Spread rate fell from 110,134 / 108,601
to 103,017 / 107,850. Avoid enabling the hint by default. Neither
variant won both shapes in both orders. All 400,000 timed replies and
200,000 reuse checks across the two comparisons passed.

[The ordinary gates](assist-full.jsonl) also preserved exact retirement
and reuse. Eight [vacancy and partial cases](assist-skew.jsonl) and
84 ordered pairs passed. On [all-active traffic](assist-scale.jsonl)
four watches won just one of six forward pairs against Hyper, then
four of six [in reverse](assist-scale-reverse.jsonl). The historical
CPU and exchange gates still fail.

[Lean](Demand.lean) checks per-watch capacity, the selected counts and
the number of eligible workers for each of 90 recorded Blood launches.
It does not measure utilization. The Linux snapshots before and after
timing cannot detect transient moves. [TLC](Assist.tla) counts pending
and assigned jobs in a nine-job batch with a free helper. It treats
the first pop, returning the watch and sending the hint as one step.
Vigil also checks the last job and a repeated offer. Neither model
establishes individual job identities, starvation freedom, immediate
dispatch or the interaction with a watchdog, shutdown or slow workers.
A stale hint can lose the watch race. The captures do not count offers
or record which worker ran. They establish the configuration's effect
on these trials only.

### Repeat the worker and demand comparisons

Use [the #373 driver](https://github.com/davidfowl/wirelab/tree/b0b74c2c5b4d8ad2559db59e8781724a19fe356b/bench/scale/rattle_active_skew)
and the pinned Hyper binary. The same #373 helpers are on main at
878db329. When working on this older branch, add those two module
trees from the exact revision to the module search path. The
independent builds by scale_driver reproduced both binary digests.
The builder gained an unrelated assist option during the reverse
worker sweep. The reviewer checked that difference separately.

```bash
source env.sh
m=bench.blood.current_refill.global_watch
modules=$(mktemp -d)
git archive b0b74c2c5b4d8ad2559db59e8781724a19fe356b bench/scale/rattle_watches bench/scale/rattle_active_skew | tar -xC "$modules"
export PYTHONPATH="$modules" GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
python -B -m "$m.build" --sweep "$out/pool"
python -B -m "$m.build" --assist "$out/assist"
python -B -m "$m.build" --guarded "$out/guard"
taskset -c 0-3 python -B -m "$m.demand" "$out/demand.jsonl" --capture "$out/pool" "$driver" "$hyper"
taskset -c 0-3 python -B -m "$m.offer" "$out/offer.jsonl" --capture "$out/guard" "$out/assist" "$driver" "$hyper"
```

Use fresh files for each order. Add `--reverse` to both captures for
the second order. Preserve exit 1 on misses. With TLC_JAR set, replay
using the directory containing both orders.

```bash
python -B -m unittest "$m.test_demand"
python -B -m "$m.allocation" "$out/demand.jsonl" "$out/demand-reverse.jsonl"
python -B -m "$m.demand" "$out/demand.jsonl" --pair "$out/demand-reverse.jsonl"
python -B -m "$m.offer" "$out/offer.jsonl" --pair "$out/offer-reverse.jsonl"
```

## How much of the second wait belongs to the election?

For #303 require the same oldest socket, both observations at least
50 ms apart, the final socket check, and a strictly subsecond verified
reply. Reuse at 950 ms after the oldest reply should land during the
50 ms confirmation window starting at idle age 925 ms. Count a late
wake separately and still require the returning reply. A quiet owner
should yield only its own slot. Exercise both paths with one, two and
four watches and a partial ninth client. Compare marks after releasing
the admission locks with the unchanged public adapter, in both orders.

Try sleeping until the earlier of the protected age boundary and
the 100 ms pressure tick, then until the end of a live 50 ms notice.
Only a new scan can confirm a retirement. If there is no eligible
owner or an observed epoch changes, retain the fast 2 ms check.
Neither a timer nor a stale notice grants permission to retire.
Require the same gates, including all ordinary split-request waits.

[Forward](decision.jsonl) and [independent reverse](decision-reverse.jsonl)
used the original ten [clients](../../../../tests/server/admission/handover/window/gap/identity/capture.py).
All 12 returning peers got their announced last reply. Their worst
send lag was 3.581 ms. The ninth partial and six other sockets each
completed a request in all 24 launches. One quiet waiter missed.

| Guard | Oldest | Max wait ms | Median server CPU ms | Peak RSS KiB |
|---|---|---:|---:|---:|
| Ordinary | Quiet | 990.857 | 56.24 | 3,092 |
| Ordinary | Return | 983.836 | 47.14 | 3,024 |
| Marked | Quiet | 1,009.249 | 65.24 | 3,080 |
| Marked | Return | 961.009 | 62.99 | 3,020 |

Each row pools six launches. CPU covers the wave, RSS the process.
The [marks](marks.py) record the clock at the start of the watch turn
and again after releasing the table. They include the remembered idle
stamp, global slot, epoch, last move and whether a vacancy appeared.
Event 1 means the notice deadline equals the scan time plus grace.
Event 2 means a retirement was reserved. Check the remembered stamp
only for a first retirement, never for later seats in a batch. With
one waiter the marked quiet trials all showed one matching pair and
a vacancy. A returning owner could trigger another notice on a
different seat. No returning trial showed a retirement.

At four watches the marked miss had 15.404 ms already earned when
the waiter started. First notice ran 18.452 ms past the protection
edge. Confirmation took 50.732 ms, followed by 0.745 ms to the
post-lock mark and 29.725 ms from there through the verified reply.
That last interval includes the write of the mark, refill, processing
and client scheduling. A scan timestamp precedes lock acquisition.
The marks cannot isolate kernel receive time or explain the earlier
unmarked 1,012.44 ms miss. Logging may itself change timing.

[Lean](Decision.lean) checks the six quiet pairs and proves the exact
budget identity for integer timestamps on one monotonic clock. We
assume Linux's native Blood clock and Python monotonic clock share an
origin. The argument bounds neither descheduling nor I/O.
[Recheck.tla](Recheck.tla) starts at the first notice and interleaves
one change of oldest with a 50 ms timer in 25 ms ticks. It checks
identity and grace, with no liveness or fairness claim. Shortening
the interval or inheriting a notice fails. The
[Vigil scenario](../../../../spec/vigil/refill_edge.vigil) checks
a change halfway through the wait. The native extracted rule checks
busy, protected, early, changed and due observations, including
a deliberately broken zero grace. The models are separate checks.

### Does timing the next scan help?

The [aligned variant](pace.py) passed all six [ordinary and handover
checks](aligned-gates.txt). Its quiet waits were 967.4, 961.7 and
962.7 ms. Still reject it. The strict split-request gate missed
[3/12](aligned-split.jsonl.gz) forward and
[8/12](aligned-split-reverse.jsonl.gz) in an independent reverse.
Seven misses were untraced. Median server process CPU was 58.95 and
139.77 ms. Client CPU was 58.58 and 175.52 ms. Median peak RSS was
2,828 and 2,840 KiB. Run order alone cannot explain those differences.

Of four traced misses, two already exceeded the deadline on the
minimum client sleep budget across all eight sockets. The other two
had theoretical slack. At the worst 1,260.158 ms wait, the client
attempting the first final suffix started 201.096 ms ahead, spent
1,170 ms in requested sleeps, 61.248 ms longer asleep, 42.382 ms
sending, 180.466 ms awaiting and verifying replies, and 4.005 ms
in other client work. The remaining 3.151 ms ran from that attempt
to the waiter's verified reply. This is an accounting identity for
one observed path. Changing scheduling can change every term.
In the two-watch near miss the first suffix attempt came at
998.693 ms. The waiter needed 5.896 ms more, reaching 1,004.589 ms.
Preserve all eleven misses and the existing share and partial-request
rules. No throughput claim follows from the eight-slot example.

Use the existing Blood environment and CPUs 0 and 1, with no other
benchmark running. Use a new output path for each capture. Add
`--reverse` to capture and replay for the independent order.
Both split replays and the forward decision replay should return 1
for the preserved misses.

```bash
m=bench.blood.current_refill.global_watch
python -B -m "$m.build" "$out/blood-example" --example
python -B -m "$m.build" "$out/blood-marked" --marked
python -B -m "$m.build" "$out/blood-aligned" --aligned
taskset -c 0,1 python -B -m "$m.decision" "$out/decision.jsonl" --capture "$out/blood-example" "$out/blood-marked"
python -B -m "$m.decision" "$out/decision.jsonl"
taskset -c 0,1 python -B -m "$m.public" --aligned --binary "$out/blood-aligned"
taskset -c 0,1 python -B -m "$m.public" --aligned --binary "$out/blood-aligned" --split "$out/split.jsonl.gz"
python -B -m "$m.public" --aligned --split "$out/split.jsonl.gz"
python -B -m unittest "$m.test_decision" "$m.test_public"
vigil/bin/vigil check spec/vigil/refill_edge.vigil
vigil/bin/vigil mutants spec/vigil/refill_edge.vigil
```

## Can ready events share one lock?

Keep the current watch's reverse traversal and the original
`call` on every peer event. On quick visits only, take the room table
lock for up to 16 events at a time. Once the group ends, make the
lock available to other workers. Never dispatch or transfer the watch
under that lock. Preserve the slow path, registration, read deadlines,
all admission checks and the final read. A returning worker must see
a recorded readiness event or leave a seated socket for the event to
take. Test either order at the boundary of two groups.

Four watches [grouping events](batch.py) won **11 of 12** paired
throughput comparisons against pinned Hyper. All 792,000 timed replies
passed across [forward](batch-scale.jsonl) and [independent
reverse](batch-scale-reverse.jsonl) launches. Each order used three
rounds, four shared CPUs and eight Blood workers. Compare the same
client counts and checked three-byte responses. Below are median
within-round ratios, with the control as denominator. Only rate and
rate wins favor large values. CPU is per checked GET, dispatch and
exchange are separate p99s, and PSS is the final sample.

| Clients | Control | Rate wins | Rate | CPU | Dispatch | Exchange | End PSS |
|---:|---|---:|---:|---:|---:|---:|---:|
| 100 | Hyper | 5/6 | 1.113 | 1.135 | 1.320 | 0.716 | 1.121 |
| 1,000 | Hyper | 6/6 | 1.125 | 0.849 | 1.397 | 1.163 | 0.287 |
| 100 | nginx x4 | 5/6 | 1.141 | 0.767 | 0.846 | 0.810 | 0.336 |
| 1,000 | nginx x4 | 4/6 | 1.344 | 0.711 | 1.205 | 1.044 | 0.460 |

The existing gate **failed**. With 100 clients in the first order,
two of three pairs went to Blood but its median was 116,049 GET/s
against 121,239. In reverse, CPU missed the one-watch and shipping
checks at 100. Exchange p99 missed shipping at 1,000. In that run
the four watches' dispatch and exchange p99 were 20.41 and 15.29 ms
against Hyper's 8.67 and 13.02 ms. The clients shared the cores.
This cannot isolate a lock saving or predict a dedicated deployment.

With 1,000 warmed sockets and only 100 active, compare directly
against the unchanged guard too. Across [first](batch-hot.jsonl)
and [reverse](batch-hot-reverse.jsonl) orders 200,000 timed replies
and 100,000 reuses passed. Four watches beat Hyper in 9/10 spread
pairs and 2/10 concentrated pairs. Against the guard, spread won
only 4/10 at 0.997× paired rate. Concentrated won 7/10 at 1.070×,
still just 0.814× Hyper. Grouping events does not give a busy
watch another worker. The spread lead over Hyper also occurs
without grouping. Do not ship this based on the all-active wins.

All 12 [full](batch-full.jsonl) and eight [uneven admission](batch-skew.jsonl)
cases passed, along with 84 ordered pairs and EOF checks. These do
not resolve the split waiter misses. Native [loop tests](test_group.py)
replace the event action with an index assertion and use the directory
gate as a stand-in lock. Traversal at 0 through 34 and 1,024 events
passed. Forward indexing and allowing 17 events both failed.
[Lean](Group.lean) proves strict progress, reverse index bounds and
distinctness for natural counts. [TLC](Group.tla) checked 41 states
for 17 events with one worker returning at a group boundary. Forgetting
the last notification or extending the lock fails. The
[Vigil model](../../../../spec/vigil/refill_news.vigil) needs a
yield before the unlock to observe the transient overrun. Without it
the final count alone missed the mutant. These checks assume one
watch and no index overflow. They give no time bound. The worker
may wait through buffer growth and up to 16 closing sweeps of
16 reads of 8,192 bytes each in one group.

Use the pinned modules, tools and CPU placement above. The independent
reviewer rebuilt from 9bdd073c with the same batch script and obtained
the same digest. Reproduce both orders in fresh paths. The paired
replays below should return 1 on the recorded misses.

```bash
pin=3366db2affda45d7547f41518fbaaf8805ef978beed3ef3a0cec9229d5d78b93
python -B -m "$m.batch" "$out/batch"
taskset -c 0,1 python -B -m "$m.full" "$out/batch-full.jsonl" --sha256 "$pin" --capture "$out/batch"
taskset -c 0,1 python -B -m "$m.skew" "$out/batch-skew.jsonl" --sha256 "$pin" --capture "$out/batch"
taskset -c 0,1 python -B -m "$m.heads" "$out/batch" --sha256 "$pin"
taskset -c 0-3 python -B -m "$m.scale" "$out/batch-scale.jsonl" --sha256 "$pin" --capture "$out" "$nginx" "$hyper" "$out/batch"
taskset -c 0-3 python -B -m "$m.offer" "$out/batch-hot.jsonl" --batch --capture "$out/guard" "$out/batch" "$driver" "$hyper"
python -B -m "$m.scale" "$out/batch-scale.jsonl" --sha256 "$pin" --pair "$out/batch-scale-reverse.jsonl"
python -B -m "$m.offer" "$out/batch-hot.jsonl" --batch --pair "$out/batch-hot-reverse.jsonl"
python -B -m unittest "$m.test_group" "$m.test_demand"
lean -DwarningAsError=true bench/blood/current_refill/global_watch/Group.lean
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

## Can one room use workers from the whole listener?

Keep eight request workers, four watchdogs, the existing four slot
partitions and a common 128 MiB body budget. At four watches, try one
local request worker at each watch and four helpers waiting on a
bounded channel. Only a room number travels in a hint. When a watch is
set aside, a helper can pop a ready visit under that room's mutex.
It must release the mutex before serving on the original listener.
A stale hint cannot grant a socket. Require original ownership, one
consumer per job and the same admission checks. Keep the one- and
two-watch group controls unchanged. Test whether this improves on
fixed groups when the active set clusters without regressing spread.

[The floating trial](floating.py) raised concentrated throughput over
fixed groups in both complete orders. It still lost seven of ten
pairs to Hyper under concentration, and cost more CPU. Do not make
this a default.

The [four-watch adapter](floating.blood.in) starts four local workers,
four watchdogs and four helpers in one scope. The local worker still
serves the first visit. A quick batch of at least eight guests can
advertise once after publishing its watch. Offer one hint per eight
guests, capped at four. Stop on a full channel. One hint permits up to
eight pop attempts, stopping at the first empty or absent watch.
`borrow_ready` removes and restores the watch inside the same mutex
as `take_up`, without changing its watchdog timestamp. It pops one
linear guest. The helper calls `visit_guest` outside the lock on the
original acceptor and shared budget. It never advertises itself as
spare to a room. A delayed hint may help a new batch in that room.
An offer alone does not imply a transfer.

**1,000 warm, 100 active.** The [forward order](floating-hot.jsonl)
rotates all five arms through every position. In [the first independent
reverse](floating-hot-miss.jsonl) one of 25 launches failed the required
Linux established-peer snapshot. The failure was in round five with
spread demand on floating workers. The record does not distinguish
which snapshot failed or why. The other 24 launches passed. Reject the
whole order. Keep [the complete reverse repeat](floating-hot-repeat.jsonl)
separate. Both reverse runs used the same independently rebuilt binary
and original harness. No failed row was substituted or retried in place.

Medians below compare forward / whole reverse repeat. Each complete
order checked 50,000 timed replies and 25,000 reuses on original sockets.
Dispatch is time from wave release to write start. Exchange runs from
write start through validation. Neither measures server execution alone.

| Shape and server | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Concentrated fixed | 75,459 / 74,539 | 11.85 / 10.70 | 1.52 / 0.83 | 1.90 / 1.70 | 3,124 / 3,125 |
| Concentrated floating | 94,098 / 95,956 | 12.00 / 11.30 | 1.08 / 1.25 | 1.28 / 1.60 | 3,108 / 3,121 |
| Spread fixed | 106,275 / 102,860 | 10.71 / 11.88 | 1.63 / 1.21 | 1.91 / 1.07 | 3,184 / 3,181 |
| Spread floating | 121,224 / 123,223 | 12.37 / 12.73 | 0.73 / 1.69 | 1.04 / 1.17 | 3,188 / 3,189 |
| Pinned Hyper | 110,867 / 106,141 | 10.23 / 10.60 | 1.93 / 1.00 | 1.49 / 2.71 | 12,004 / 11,984 |

**All active.** In [forward](floating-scale.jsonl) and
[reverse](floating-scale-reverse.jsonl) orders four watches won just
2/6 throughput pairs against Hyper at 100 clients and 3/6 at 1,000.
The reverse 100-client medians differed by about one GET/s. At 1,000
the forward median led 110,512 to 95,655 but reverse trailed 109,312
to 119,057. CPU per GET exceeded the single-watch control in reverse
at both sizes. All 792,000 timed responses passed. The same executable
passed the [12 full](floating-full.jsonl) and [eight skew](floating-skew.jsonl)
cases and 84 ordered pairs. Four watches handled 65 arrivals in
272.761 ms with 512 reuses. The one- and two-watch arms still use
fixed groups. These store checks leave the public split deadlines open.

**Who helped?** A [separate marked build](visits.py) records worker,
room, seat, connection start, requests already served, visit start and
finish immediately around each helper call. Count only complete
intervals between the two registration snapshots, assuming the same
Linux monotonic origin. The [two diagnostics](visits.jsonl) observed
640 helper visits in one room under concentration and 621 across all
four under spread. All four helpers participated in each run. Up to
three helper intervals overlapped. No two recorded intervals overlapped
on a single worker or seat. This does not count local visits, prove
simultaneous CPU execution, or map every visit to a completed request.
Logging changes timing. Exclude these launches from speed comparisons.

[Lean](Floating.lean) bounds workers, offers and attempts and proves
conservation on a stable stack of distinct jobs under serialized pops.
[TLC](Floating.tla) explored 73 states with two helpers, one retake
and one republication. Copy, old payload, wrong room and serving while
holding the lock all failed. An extra reachability check found a stale
hint serving the second job. [Vigil](../../../../spec/vigil/refill_news.vigil)
checks the publish order and last-job race at the stated bounds. The
[native tests](test_floating.py) extract the mutex and pop using tagged
guests in place of sockets, including the empty and absent watch. They
catch a lost pop and a missing offer at exactly eight. No proof covers
fairness, channel latency, cancellation, graceful shutdown or lock
duration. This scope uses a process-lifetime store only.

Use the pinned modules, four shared CPUs and guards above. Set
`fixed` to the 16-event build. Use the same full, skew, heads and scale
commands as for that build with the candidate and digest below.
Capture reverse orders with `--reverse` and new paths. Expect exit 1
for both the incomplete capture and the complete comparisons.

```bash
pin=657b139e14701768ffd98bcf6fcf643456cf183e3c4a22a00a9c624c019ba336
candidate="$out/floating"
python -B -m "$m.floating" "$candidate"
python -B -m "$m.visits" "$out/marked" --build
taskset -c 0-3 python -B -m "$m.visits" "$out/visits.jsonl" --capture "$out/marked" "$driver"
taskset -c 0-3 python -B -m "$m.floating_trial" "$out/floating-hot.jsonl" --capture "$fixed" "$candidate" "$driver" "$hyper"
python -B -m "$m.floating_trial" "$out/floating-hot-miss.jsonl" --reverse
python -B -m "$m.floating_trial" "$out/floating-hot.jsonl" --pair "$out/floating-hot-repeat.jsonl"
python -B -m unittest "$m.test_floating"
lean -DwarningAsError=true bench/blood/current_refill/global_watch/Floating.lean
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

### Reuse a registration, never a queue observation

Local admission policy for #303. A full watch may own one additional
level-triggered poller for its listener. Each pressured turn still checks
the live socket twice on the path to a reservation, once before taking
the table lock and again after reading the shared epoch. A drained
queue must not authorize a retirement. An unchanged nonempty queue
must still be visible at confirmation. Preserve the original polling
intervals, worker handover, slot and body limits, and all public deadlines.

The [native experiment](pressure.blood.in) kept both checks and cut
poller setup. It missed the one-second target **8 times in 24**.
Keep the production listener unchanged.

The [ordinary checks](pressure-gates.txt) and paired handover passed
on one, two and four watches. Quiet second waits took 975.5, 965.3
and 962.9 ms. The [12 full cases](pressure-full.jsonl) retired
exactly the expected peers with 0, 1, 8 and 65 arrivals. All 512
remaining peers replied each time. The last of 65 took 307, 277
and 270 ms respectively. All [eight uneven cases](pressure-skew.jsonl)
and 84 ordered request pairs passed on the store.

Each cell below gives [forward](pressure-split.jsonl.gz) and
[reverse](pressure-split-reverse.jsonl.gz) values for the public
handler. Each order includes two traced runs and two untraced
runs per watch count. Costs are medians across the four runs.
An independent rebuild by `scale_driver` matched the forward digest.

| Watches | Split passes | Server CPU ms | Client CPU ms | Peak RSS KiB |
|---|---:|---:|---:|---:|
| 1 | 3 / 1 | 35.96 / 94.32 | 59.11 / 143.49 | 2712 / 2732 |
| 2 | 4 / 2 | 45.88 / 119.32 | 51.75 / 143.80 | 2838 / 2860 |
| 4 | 4 / 2 | 59.84 / 79.47 | 50.29 / 81.79 | 3134 / 3148 |

In the four traced misses the first final suffix was attempted at
999.419, 1126.990, 1040.259 and 998.945 ms. Replies followed
1.161, 6.791, 8.465 and 5.222 ms later. These intervals include
client scheduling. In the second case the lower bound from the
actual client sleeps alone reached 1007.004 ms. All 328 incumbent
replies per trace were checked. The other four misses were untraced.
Neither order establishes a change in server CPU over the original.

[Separate strace counts](pressure-calls.jsonl) cover the entire store
process with one arrival at 512 slots. The original [incomplete
capture](pressure-incomplete.jsonl) stopped with an unexpected summary
at the sixth row. Its raw summary was temporary and the reason remains
unknown. Replay rejects the five rows as a complete comparison. A
fresh run checked the oldest retirement and 512 reuses in each arm.

| Watches | epoll_create1 guarded / reuse | epoll_ctl | waits |
|---|---:|---:|---:|
| 1 | 150 / 110 | 667 / 627 | 2177 / 2055 |
| 2 | 278 / 168 | 878 / 762 | 2782 / 2953 |
| 4 | 494 / 282 | 1250 / 1002 | 4464 / 4481 |

These counts include unrelated worker waits. The worker's separate
handover probe still opens its own poller. The watch releases its
registration before retirement and at normal close. Setup failure
uses the previous one-shot path. Wait errors report no queue.
Cost is up to one additional descriptor and report vector per full
watch until release. No shutdown, error recovery or fairness claim.

[Lean](Pressure.lean) bounds successful registrations and proves
the positive queue condition assuming every intervening drain
changes the epoch or prevents a reservation. [TLC](Pressure.tla)
checks 59 states with at most two rival accepts, plus stale, edge,
ignored epoch and refill controls. This assumes current level
observations, a fixed listener, serialized rival publication, no
unobserved withdrawals and no epoch wrap. [Vigil](../../../../spec/vigil/refill_news.vigil)
models two observations. The [native fixture](test_pressure_native.py)
observes two real connections in turn and catches both altered
probes. The [placement test](test_pressure.py) checks the generated
watch and unchanged election. No trace was judged by Vigil.

Use the same environment as the guarded example, with the original
guarded store in `$guard`. Use a new split path with `--reverse` for
the second order. Both recorded split replays exit 1.

```bash
m=bench.blood.current_refill.global_watch
pin=94a7e56e3ebc8ce730002c987b1d9bd75a3f8d9dc21698b54b4c4a44c484ffd3
python -B -m "$m.pressure" "$out/pressure"
python -B -m "$m.pressure" "$out/blood-pressure" --public
for mode in full skew; do
  taskset -c 0,1 python -B -m "$m.$mode" "$out/$mode.jsonl" --sha256 "$pin" --capture "$out/pressure"
done
taskset -c 0,1 python -B -m "$m.heads" "$out/pressure" --sha256 "$pin"
taskset -c 0,1 python -B -m "$m.pressure_calls" "$out/calls.jsonl" --capture "$guard" "$out/pressure"
taskset -c 0,1 python -B -m "$m.public" --pressure --binary "$out/blood-pressure"
taskset -c 0,1 python -B -m "$m.public" --pressure --binary "$out/blood-pressure" --split "$out/split.jsonl.gz"
python -B -m "$m.public" --pressure --split "$out/split.jsonl.gz"
python -B -m unittest "$m.test_pressure" "$m.test_pressure_native"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

### What still costs time?

- [Worker handover](worker_pressure.md) reused one registration
  across eight checks, yet missed 13/24 public split deadlines.
- [Two visits per take](pair.md) sometimes helped a busy room.
  Neither reverse order passed the established-connection check.
- [Holding reports until return](return_news.md) removed a lock
  before each head read. Concentrated demand still used less than
  one core. Both orders preserved the same throughput and CPU gates.
- [Separating the client and server](placement.md) on two CPUs
  missed 20 of 24 split waits. Sharing missed 15 of 24.
- [Saving partial-head storage on the worker](prefix.md) bounded
  the spare between visits. The waiter missed 13 of 24 deadlines.
- [Correlating worker and client clocks](service.md) showed that
  three marked misses would still be late with zero time from
  worker notification to output start on the observed schedules.
- [Matching the previous occupant to the waiter](turnover.md)
  measured 3.4–9.7 µs from vacancy to the successful accept call.
