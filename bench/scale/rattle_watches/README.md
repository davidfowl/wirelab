# Can one TCP listener feed several independent Rattle watches?

Four watches beat the original store in all 12 pairs at 1,000
clients and 10 of 12 at 100. Against Hyper the [combined comparison](#reverse-and-combined-results)
favored four watches at 1,000 but favored Hyper at 100. At 65 queued
arrivals the last build met the one-second goal with the exact
oldest set. More accepted sockets are staged, and the independent
claim expiry still has a counterexample.

All adapters and the stock control use **441d535b**. Main later
changed Rattle's socket timeout handling in #367. No result here
measures that change or a combination with it.

For [#368](https://github.com/davidfowl/wirelab/issues/368) keep a
single kernel accept queue, server, handler map and decoded body limit.
Each call to Server::serve creates a separate room with its own epoll
set. Divide eight workers, 512 or 1,024 open connections and the 128 MiB
unsent reply ceiling exactly among rooms. RFC 9112 §9.3.2 requires
pipelined responses to stay ordered on each connection. Each socket
must stay in its original room. The local admission rule prefers
retiring the oldest eligible idle client when the listener is full.

Test warmed three-byte GETs over the same 100 and 1,000 connections
using all twenty waves. Require every reply on its original connection.
Separate client dispatch, exchange and total latency. Report CPU per
reply and process PSS as well as checked replies per second. Compare
one, two, four and eight watches with the original native adapter
and pinned Hyper. Recheck admission separately with full rooms.
Keep failures even when a rate improves.

## A full room is not a full listener

The [direct adapter](store.patch) had a shared Server and one queue.
Yet in [its first twelve launches](first.jsonl) all three multi-room
arms failed their first wave with 1,000 clients. At 100 clients eight
rooms also lost a socket. Only 344 peer registrations remained across
the four epoll sets after one 1,000-client warmup. A worker can be
serving a socket outside the set, so this is a sample of registrations,
not a census of open sockets. We interrupted the next warmup and kept
the entire first block. The driver reported EOF on all four failures.

[Room::admit](../../../src/rattle/src/room.rs#L760) can take a waiting
client when its room is full. It holds that client for local handover
while another room still has space. The [sibling trial](sibling.patch)
shares a count of vacant slots across rooms. A full room leaves the
peer in the common queue while there is a vacancy. It asks its keeper
to rearm the one-shot listener after 1 ms. The same condition blocks
a voluntary handover. Enter charges after the local slot is occupied,
leave refunds before freeing the slot. A handover directly transferring
the slot leaves the count unchanged. This is a snapshot. Arrival and
departure can race the later accept.

[Lean](Slots.lean) checks the partition arithmetic. [TLC](Spare.tla)
checks seven states for the two-room sample with one changing sibling
slot. Removing the global check allows displacement with a free sibling.
This excludes neither later changes nor waiting behind a stalled room.
The model assumes successful startup of every room and no teardown.

### First six rotating rounds

All 792,000 timed replies in [guarded.jsonl](guarded.jsonl) passed.
The original store is stock. The patched store with one room controls
for the extra accounting. Each number is a median across launches.

| 1,000 clients | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Stock | 74,265 | 12.35 | 13.26 | 16.80 | 2,012 |
| One | 69,826 | 13.61 | 10.24 | 14.31 | 2,018 |
| Two | 104,720 | 11.24 | 8.34 | 9.90 | 2,072 |
| Four | 117,775 | 11.01 | 9.57 | 10.36 | 2,184 |
| Eight | 119,376 | 11.54 | 10.15 | 10.78 | 2,358 |
| Hyper | 141,000 | 9.88 | 13.46 | 14.91 | 14,462 |

At 100 clients two rooms led Rattle with 120,506 GET/s against
103,047 stock and 142,100 Hyper. Each room adds a keeper. Eight rooms
leave one worker apiece. Four had lower CPU cost than eight at 1,000
clients and two cost less memory than four. The store mutex remains
shared across all callers. Client dispatch ends at write start and
exchange ends after verifying the body. The percentiles cannot be
added. PSS excludes kernel memory. No allocation rates are inferred.

[At capacity](full.jsonl) all 15 cases verified 512 surviving or new
connections. With one arrival, four rooms closed client 1 even though
client 0 had a 20 ms lead. Eight arrivals took 1,210 ms stock and
1,207 ms on one patched room, missing the one-second limit. Two, four
and eight rooms took 602, 301 and 151 ms and all chose the wrong set
of incumbents. Keep #368 open. No shipping changes.

## Reproduce

Use the [pinned scale tools](../README.md#replay-the-scale-comparisons)
and three separate archives of 441d535b with Rattle 3237c149. Leave
stock unchanged, apply store.patch to watches, and apply store.patch
then sibling.patch to sibling. In each archive build from src/rattle
with `bazel build --lockfile_mode=error :store`. Compare bazel-bin/store
with store.verdict and copy both under the arm name in BIN. These
captures reused the audited Bazel action graph (SHA-256 beginning
a89a22ce), unchanged component inputs and the pinned compiler. Fresh
native actions checked the library through typing, then the adapter
through theorem, verdict and publication. All publications matched.
The [driver](../active/main.go) used Go 1.27.5 and the [Hyper store](../hyper/)
used Hyper 1.13.1, Tokio 1.55.0 and rustc 1.99.0-nightly d453bdd8f
with the release lockfile. Binary digests are in trial.py.

From the repository root with TLC_JAR set, run the offline checks.
Direct and full return 1 for the retained misses.

```bash
source env.sh
m=bench.scale.rattle_watches
b=bench/scale/rattle_watches
python -B -m unittest "$m.test_trial" bench.scale.active.test_active
lean -DwarningAsError=true "$b/Slots.lean"
python -B -m "$m.model"
python -B -m "$m.trial" "$b/first.jsonl" --direct
python -B -m "$m.trial" "$b/guarded.jsonl"
python -B -m "$m.full" "$b/full.jsonl"
```

For live checks use a fresh destination, set GOMAXPROCS and
TOKIO_WORKER_THREADS to 4, and add `--capture "$BIN" "$ACTIVE" "$HYPER"`
to trial or `--capture "$BIN"` to full. Use CPUs 0–3 and 0–1 respectively
with taskset and tools/netns.py. This shared Linux host denied
namespaces, so captures used ephemeral ports and a host timing lock.
The pins require identical binaries. Keep measurements from other
builds separate. This is a short burst comparison only.

### Independent reverse

admission_model repeated all 72 launches with the same verified
binaries and independently recounted 792,000 checked replies. Replay
[reverse.jsonl](reverse.jsonl) with `--reverse`. At 1,000 clients eight
rooms reached 127,551 GET/s vs 75,521 stock and 104,325 Hyper. Eight
beat stock six times and Hyper four times out of six pairs. At 100
clients Hyper reached 133,945 vs eight's 110,351. The direction
against Hyper changed with order and the peer rate moved substantially.
Keep both runs and the failed full-listener gate.

## Does the held client follow the oldest connection?

Keep the [sibling](sibling.patch) spare-slot check. Only after the
original confirmation interval, compare parked owners across rooms
using one clock origin. If a different room has the oldest client,
transfer the waiting connection there under both locks and rearm
the sending room. A failed try-lock, an occupied recipient or an
accept in progress defers that transfer. Retain the original eligibility
and unread-byte checks. Require the same exact incumbent set and
sub-second replies for zero, one and eight queued arrivals at 512.
Repeat both active sizes with the same client and fixed total limits.

The disposable [oldest patch](oldest.patch) goes on top of store.patch
and sibling.patch. A weak registry avoids keeping rooms alive. Each
room has a distinct epoll descriptor for the lifetime of the snapshot.
The first native build rejected a raw pointer comparison for room
identity. Comparing live epoll descriptors instead removed that proof
obligation. No verifier setting changed.

The local keeper holds its own lock, then uses try-locks for the
registry and all siblings. A failed attempt defers one millisecond.
A transfer takes the held socket out of one table and puts it in
another, preserving its original time. The receiving keeper wakes
and compares the ages again. Lean checks selection given two true
minima. [TLC](Route.tla) covers four states for one pending client
and a stable pair of full rooms. Keeping a local decision and
duplicating the pending socket both have counterexamples. This
abstraction treats a successful transfer as atomic. It does not
prove progress under lock contention, queue order for concurrent
arrivals, simultaneous reprioritization, graceful stop, or memory
safety of the compiled implementation.

The room registry is consulted on confirmed pressure only. Tracking
accepts adds two atomic operations to each listener event, even with
spare capacity. The ownership snapshot is released before the original
local final unread-byte check. A newly active peer can change the
ordering between the two checks. Keep that case open.

### First global trial

[At capacity](oldest-full.jsonl) the eight-waiter trials took
752, 455 and 402 ms for two, four and eight rooms. All three
closed clients 0–7 and checked replies over 512 connections. Stock
and one took 1,179 and 1,204 ms. All one-waiter checks passed. In
[admission_model's independent repeat](oldest-full-repeat.jsonl)
four and eight passed again in 554 and 357 ms. Two closed nine
clients for eight arrivals and reused only 511 sockets in 803 ms.
Speed alone would miss this failure. Stock and one again missed time.

[All 792,000 active replies](oldest.jsonl) passed. Medians at 1,000
clients use the same six rounds, pinned binaries and limits above.

| Arm | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Stock | 90,486 | 11.18 | 7.97 | 13.30 | 2,008 |
| Four | 124,926 | 10.17 | 7.93 | 9.57 | 2,220 |
| Eight | 161,335 | 9.28 | 8.23 | 7.96 | 2,398 |
| Hyper | 146,809 | 9.13 | 13.78 | 11.76 | 15,267 |

Against Hyper, eight won four out of six pairs at 1,000, with a
median paired rate ratio of 1.0375 and CPU ratio of 1.0591. At
100 clients eight lost all six, at 107,125 vs 121,031 GET/s.
Throughput remains sensitive to order, load and scheduler. The
active workload does not exercise the full-room routing decision.

For these replays copy the fourth build and its verdict as oldest
and oldest.verdict. Both full-listener replays return 1.

```bash
python -B -m "$m.full" "$b/oldest-full.jsonl" --oldest
python -B -m "$m.full" "$b/oldest-full-repeat.jsonl" --oldest
python -B -m "$m.trial" "$b/oldest.jsonl" --oldest
python -B -m "$m.pairs"
```

### One retirement per waiter

The independent review exposed three gaps. A worker can take the
chosen closing connection off the seat table before the slot has
been freed. A second scan could move its waiter or retire another
peer. A vacancy may have appeared in another room during grace.
Finally, when the first candidate has become readable, the next
local candidate can be younger than the next global one.

[commit.patch](commit.patch) follows oldest.patch in a fresh archive.
Mark the held client when initiating retirement. Once marked, only
a vacancy can complete the handoff. Recheck spare slots on the
locked snapshot, preferring a vacancy to retirement. Re-elect after
excluding a readable socket. Require exact ownership and time again.
[TLC](Retire.tla) checks ten states for one waiter and one change.
Deleting the mark, ignoring the released slot and skipping the new
election each produce the expected separate counterexample. This
model assumes the change is visible at the decision. It cannot
attribute the observed extra closure to a particular interleaving.

In the [first capture](commit-full.jsonl) two, four and eight rooms
took 644, 655 and 858 ms to answer eight queued arrivals. The
[independent repeat](commit-full-repeat.jsonl) by admission_model took
757, 609 and 455 ms. All 18 multi-room cases across both captures
closed the exact set and checked 512 connections within time. Stock
and one room still missed time with eight arrivals. These timings
include other build activity on the shared host.

### Balance before pressure

With 100 clients, four rooms in oldest.jsonl showed between 61 and
89 registrations in the busiest room. Eight showed an empty room
in every sample. Try a bounded pause on the accepting worker when
a sibling has at least four fewer connections. Test for lower skew
and better small-load throughput without losing replies or the
full-listener checks. Keep eight total request workers in every
Rattle arm.


[balance.patch](balance.patch) follows commit.patch. On each turn
of the accept loop, if there is room and the registry is available,
check for a sibling four or more behind. On a match return the
listener to the keeper for rearm after one millisecond. The next
turn bypasses this hint. No balance delay is requested when full.
A single delayed accept requests one scheduled wake. There is no
wall-time guarantee. A burst can trigger several such wakes.

The same build includes a further correctness fix from review.
A free slot can receive a transferred waiter while a listener
event is already pending. After announcing an accept, synchronize
with the room lock before testing for a held waiter. A plain atomic
read could race a transfer between the recipient check and publication.
[TLC](Reserve.tla) exercises that interleaving and rejects both
omitting the check and substituting an unsynchronized read. This
assumes sequentially consistent counters, one pending transfer and
one admission attempt. The extra lock and the three earlier fixes
also changed since oldest.jsonl. This comparison cannot isolate
the cost of balancing alone.

The pause-count theorem in [Slots.lean](Slots.lean) bounds requested
deferrals to at most half of all attempts rounded up. It assumes
serialized turns and makes no scheduler progress claim. The balance
and commit archives both used native theorem, verdict and publication
actions as above. Use the adapter names commit and balance in BIN,
each with its matching .verdict. Replays retain all misses.

```bash
python -B -m "$m.full" "$b/commit-full.jsonl" --commit
python -B -m "$m.full" "$b/commit-full-repeat.jsonl" --commit
python -B -m "$m.full" "$b/balance-full.jsonl" --balance
python -B -m "$m.trial" "$b/balance.jsonl" --balance
```

[At capacity](balance-full.jsonl) every case closed the exact set
and kept 512 usable connections. Zero and one passed everywhere.
Eight arrivals took 1,201 ms stock, 1,206 ms with one room,
1,004 ms with two, 553 ms with four and 455 ms with eight.
Two missed the unchanged deadline. Do not infer a temporal
guarantee from the pause-count theorem.

All 792,000 timed responses passed [the active trial](balance.jsonl).
At 100 clients the registration range across six launches tightened
from 0–89 to 22–27 with four rooms and 0–64 to 10–15 with eight.
At 1,000 four rooms showed 247–251 registrations per room.

| Clients | Arm | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---:|---|---:|---:|---:|---:|---:|
| 100 | Stock | 100,634 | 11.64 | 0.70 | 1.25 | 1,650 |
| 100 | Four | 127,454 | 11.06 | 0.97 | 0.76 | 1,828 |
| 100 | Eight | 121,608 | 11.00 | 0.77 | 0.82 | 1,988 |
| 100 | Hyper | 145,535 | 7.90 | 0.70 | 1.25 | 2,641 |
| 1,000 | Stock | 75,536 | 12.34 | 12.18 | 15.42 | 2,012 |
| 1,000 | Four | 131,247 | 10.35 | 7.17 | 7.10 | 2,232 |
| 1,000 | Eight | 122,508 | 11.57 | 10.36 | 9.85 | 2,432 |
| 1,000 | Hyper | 134,057 | 10.58 | 10.81 | 11.76 | 15,103 |

At 1,000 four rooms beat stock six out of six and Hyper four
out of six. The median paired rate ratio against Hyper was
1.0241 even though the overall median rate was lower. At 100
it was 0.8482 and only one pair won. Reducing skew helped
distribution. It leaves CPU cost at low concurrency as an open
question. No multihost, overload, long-run or release claim.

### Can a smaller reader survive a handoff?

Retain 512 bytes of reader storage per served connection in a
separate build, preserving buffered input. Repeat the 100 and 1,000
active captures, fixed-slot 0/1/8 admission checks and a larger
stored-body round trip on both sides of the new buffer boundary.
Expect a higher memory floor when idle. Compare actual CPU per
reply before attributing the remaining cost to allocation.

[retain.patch](retain.patch) follows balance.patch. Only Link changes.
A bare socket gets a 512-byte BufReader. Link::new always keeps the
reader, including at an empty boundary. Lean bounds requested reader
storage for 1,024 charged slots to 512 KiB assuming at most one
reader per slot. This excludes allocator overhead, copies elsewhere,
and pending response bytes. PSS samples include the whole process.

admission_model independently replayed the balance results at 92d21668
in a fresh checkout. Changing four rooms' first closed peer from 0 to 1
left the command's exit status at 1 because stock already missed time.
The regression test checks the exact failed cases before and after
this mutation. It also keeps the earlier nine-for-eight closure visible.

[At 512 slots](retain-full.jsonl) all multi-room cases passed at 0/1/8.
Two, four and eight rooms took 704, 556 and 356 ms at eight waiters.
Stock and one still missed one second. [With 65 waiting](retain-burst.jsonl)
four rooms closed exactly clients 0–64 and rechecked all 512 sockets,
but 52 arrivals missed one second. The last interval was 4,961 ms.
[Blood's four-watch balanced build](https://github.com/davidfowl/wirelab/blob/f743bf663eb79abb97019abaab15335560903e4f/bench/blood/current_refill/global_watch/balanced-full.jsonl)
used the same 512/65 load and finished in about 274 ms. These are
separate runs. Rattle's 64-accept loop stops at one held client per
room. A promising next change would confirm sustained demand once
and fill a bounded batch while that demand persists. Recheck spare
slots, global age and pending input before each retirement, never
retire more than one peer per waiter, and stop on drained demand.
Test both 64 and 65 without changing the one-second requirement.

The [body check](bodies.py) runs four rooms with 512 slots, one
connection per launch and a distinct key per PUT. A GET with a
768-byte field follows each body in the same write. Verify 201, 200
and the returned bytes in that order at 511, 512, 513, 8,193 bytes
and eight times at 1 MiB. [All 96 replies passed](bodies.jsonl).
For eight MiB each way, server CPU and elapsed milliseconds were
62/70 then 11/15 on balance and 49/93 then 51/54 on retain.
The shorter buffer may require more reads. These four launches
cannot attribute CPU time to specific syscalls. The unusual
variance and possible large-body cost warrant further testing.

```bash
python -B -m "$m.bodies" "$b/bodies.jsonl"
python -B -m "$m.full" "$b/retain-full.jsonl" --retain
python -B -m "$m.full" "$b/retain-burst.jsonl" --retain --burst
python -B -m "$m.trial" "$b/retain.jsonl" --retain
```

Use retain and retain.verdict for the new binary pair. For bodies
use CPUs 0–3 and a fresh destination with `--capture "$BIN"`.

All [792,000 active replies](retain.jsonl) passed. Four rooms reached
101,901 vs Hyper 124,988 GET/s at 100 and 127,531 vs 132,161 at
1,000. It won only one and two pairs respectively. At 1,000
four rooms used 10.89 CPU µs/reply with 10.09 ms dispatch p99,
10.14 ms exchange p99 and 2,654 KiB end PSS, up 422 KiB over
balance in separate runs. Eight reached 132,847 there with
10.47 CPU µs/reply, 8.87 ms dispatch, 9.18 ms exchange and
2,850 KiB PSS. It won four pairs against Hyper at 1,000 but
only one at 100. The extra resident memory and missing CPU
improvement in four rooms argue against adopting this patch.

### Can we overlap grace and drain for different waiters?

Start from balance.patch with its original reader. Preserve each
waiting peer's own 50 ms confirmation, the final readability test,
the shared oldest selection, the original shutdown and drain, the
512 occupied-slot ceiling and the strict one-second policy. Try
a separate bounded staging queue under pressure. Require the exact
oldest set at 0/1/8 and 65, and verify all 512 remaining or new
connections. This changes the number of accepted, unserved sockets.
Keep that cost visible and compare against the retained 65 miss.

[refill.patch](refill.patch) follows balance.patch directly. Each
room stages real accepted clients in a line led by the existing
held socket. When a closure starts, take that waiter from the
line and put it in the separate drain queue. The assigned incumbent
remains charged until it leaves. Another turn may choose another
waiter, never a second closure for the same waiter. A slot that
becomes free goes to a drain waiter first. All slots still check
the final unread-byte test before initiating a retirement.

| Four rooms, 65 waiters | Last send ms | Worst ms | Late | Server CPU ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| [Balance](balance-burst.jsonl) | 4.18 | 3,784.13 | 48 | 102.17 | 1,984 |
| [Refill](refill-burst.jsonl) | 20.96 | 359.06 | 0 | 90.12 | 2,156 |
| [Independent refill](refill-burst-repeat.jsonl) | 16.70 | 270.69 | 0 | 14.26 | 2,164 |

All three closed exactly 0–64 and checked 512 replies after pressure.
The last send is measured from launch, worst from each connect start
through reply validation. [First](refill-full.jsonl) and [repeat](refill-full-repeat.jsonl)
passed every patched 0/1/8 case. Only stock missed the deadline at
eight. Four rooms took 177 and 238 ms there. Independent captures
by admission_model used the same native b4361507 binary and timing
lock. CPU contention from builds remains possible. No throughput
conclusion follows from these admission cases.

[Refill.tla](Refill.tla) checks 116 states with three arrivals,
two places per queue and serialized admission. The timer event
abstracts the 50 ms wait. Early retirement, duplicate ownership
and queue overflow all fail in controlled mutations. The model
omits simultaneous departures, voluntary releases and other rooms.
Lean checks the arithmetic conditional on the per-room bounds.
Sixteen unassigned and sixteen reserved sockets per room would mean
up to 128 extra accepted sockets at four rooms, excluding accepts
in flight, outside the 512 occupied slots.

Review identified limits to this first change. A listener rearmed
during an earlier accept could let two workers spend the last queue
place. A new accept may win a vacancy ahead of a waiting client.
The active reply handover path can also race a new retirement.
Do not infer the queue bound or exact replacement under mixed
traffic from these quiet-peer checks.

Use refill and refill.verdict. The balance burst and both full
commands return 1.

```bash
python -B -m "$m.full" "$b/balance-burst.jsonl" --balance --burst
for suffix in "" "-repeat"; do
  python -B -m "$m.full" "$b/refill-burst$suffix.jsonl" --refill --burst
  python -B -m "$m.full" "$b/refill-full$suffix.jsonl" --refill
done
```

### Close the gap around a promised departure

Apply [serial.patch](serial.patch) on top of refill.patch. One producer
per room holds a turn mutex across the nonblocking accept loop.
A second listener event cannot spend the same last waiting place.
An arriving socket goes behind any outstanding local line, even if
a slot freed during accept. Before an active reply volunteers to close,
check again under the room lock and install its claim there. Voluntary
handover now requires a real held client. An indication from the kernel
queue alone is insufficient.

The independent review by admission_model found a reverse race in
this intermediate change. Room::leave cleared the claim before
locking the room. A keeper could observe demand and close an extra
incumbent in between. This requires an incumbent old enough for the
longer quiet interval after a voluntary departure. The 300 ms idle
settle in these captures does not force that case.

[release.patch](release.patch) follows serial.patch. Take the same
lock before clearing the claim and keep it through promotion or
return of the slot. [Turn.tla](Turn.tla) covers 60 states for a
single remaining queue place. It rejects two producers, bypassing
a promised vacancy and installing a stale claim. [Leave.tla](Leave.tla)
compares atomic release and promotion against the earlier split,
assuming the claim stays live. A separate control allows expiry.
It **still admits an extra retirement** if the worker loses its
100 ms claim before promotion. This is an abstraction of a delayed
departure with a sufficiently old eligible peer. The code retains
expiry. There is no proof of mixed-traffic replacement policy,
shutdown, liveness, or equivalence to the native executable.

The first Turn model draft left a disjunction ungrouped in a
mutation. TLC displayed a null value, and the witness checker
rejected that result. Grouping the expression made the mutation
produce the required Boolean witness.

For a clean source check, extract 441d535b into a new temporary
directory and apply each patch with zero fuzz. Stop after serial
to build the intermediate control. Use the two native store
publications and matching verdicts under the names serial and
release. Neither uses retain.patch. The name release here refers
to the worker's claim release.

```bash
src=$(mktemp -d)
git archive 441d535b src/rattle | tar -x -C "$src"
for name in store sibling oldest commit balance refill serial release; do
  patch --fuzz=0 -p1 -d "$src" < "$b/$name.patch"
done
for name in serial release; do
  python -B -m "$m.full" "$b/$name-burst.jsonl" "--$name" --burst
  python -B -m "$m.full" "$b/$name-full.jsonl" "--$name"
done
python -B -m "$m.trial" "$b/release.jsonl" --release
```

[Serial](serial-full.jsonl) and [release](release-full.jsonl)
passed every patched 0/1/8 case. The stock eight-arrival control
still missed time on both. Four rooms and eight waiters took
195 and 204 ms respectively. At 65 both closed exactly clients
0–64 and verified replies on 512 connections.

| Four rooms, 65 waiters | Last send ms | Worst ms | Late | Server CPU ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| [Serial](serial-burst.jsonl) | 3.83 | 359.71 | 0 | 14.34 | 2,152 |
| [Release](release-burst.jsonl) | 9.01 | 346.28 | 0 | 24.33 | 2,156 |

Only the last variant ran the active comparison in this step.
The admission runs are one observation per case for these final
revisions. Independent timing above covered their predecessor.

### Final active comparison

All [792,000 replies](release.jsonl) passed across 72 launches.
Each entry is the median of six rotating launches on the same host.

| Clients | Arm | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---|---:|---:|---:|---:|---:|
| 100 | Stock | 107,122 | 11.54 | 1.25 | 1.27 | 1,646 |
| 100 | Four | 135,307 | 10.44 | 0.79 | 0.94 | 1,844 |
| 100 | Eight | 121,552 | 10.51 | 0.86 | 0.88 | 2,008 |
| 100 | Hyper | 133,619 | 8.49 | 0.61 | 1.33 | 2,589 |
| 1,000 | Stock | 80,925 | 11.91 | 6.40 | 12.88 | 2,010 |
| 1,000 | Four | 124,969 | 10.38 | 7.82 | 7.68 | 2,250 |
| 1,000 | Eight | 119,105 | 11.69 | 10.21 | 9.50 | 2,448 |
| 1,000 | Hyper | 122,957 | 11.39 | 16.32 | 13.08 | 15,535 |

Four rooms led Hyper in four out of six pairs at **each** load,
with paired median rate ratios 1.1078 and 1.0971. The standalone
medians differ by only 1.3% and 1.6%. Four rooms beat stock in
five and six pairs. CPU per reply against Hyper was higher at 100
(paired ratio 1.2887) and lower at 1,000 (0.8658). PSS omits kernel
socket memory. Hyper's workers and internal buffering policy are its
own. One host, one launch order and twenty waves do not establish a
repeatable general advantage. The admission tests and warmed active
tests exercise different paths. Keep this adapter experimental.

### Reverse and combined results

admission_model independently ran [the reverse order](release-reverse.jsonl)
from 8cb62cc5 with the same pinned binaries. All 792,000 additional
replies passed. Four rooms led Hyper in one of six pairs at 100
and four of six at 1,000. At 1,000 the paired median ratio was
1.0394 while standalone medians were 135,802 vs 140,992 GET/s.
The median of ratios and ratio of medians answer different questions.

| Reverse | Arm | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---|---:|---:|---:|---:|---:|
| 100 | Four | 120,307 | 10.62 | 0.72 | 0.96 | 1,842 |
| 100 | Hyper | 147,574 | 7.23 | 1.35 | 1.20 | 2,578 |
| 1,000 | Four | 135,802 | 10.05 | 13.19 | 11.61 | 2,250 |
| 1,000 | Hyper | 140,992 | 9.56 | 14.36 | 12.40 | 16,022 |

The combined rows use all 12 ratios of four rooms to the named
control, each paired inside one round of one capture. Higher rate
is better, lower CPU, exchange time and PSS are better.

| Clients | Control | Rate wins | Rate | CPU | Exchange p99 | End PSS |
|---:|---|---:|---:|---:|---:|---:|
| 100 | Stock | 10/12 | 1.2256 | 0.9098 | 0.5900 | 1.1189 |
| 100 | Hyper | 5/12 | 0.9119 | 1.3583 | 0.7760 | 0.7135 |
| 1,000 | Stock | 12/12 | 1.6635 | 0.8799 | 0.6363 | 1.1193 |
| 1,000 | Hyper | 8/12 | 1.0467 | 0.9596 | 0.6981 | 0.1414 |

The gain over stock holds most clearly at 1,000. Four rooms also
led Hyper on paired rates in both orders there, but the absolute
lead reversed. At 100 the first lead against Hyper did not repeat.
The check rejects substitution of a second forward block.

```bash
python -B -m "$m.trial" "$b/release-reverse.jsonl" --release --reverse
python -B -m "$m.pairs"
```

### What protects the last waiting place?

[The Vigil scenario](../../../vigil/models/rattle_refill.vigil)
starts with 15 waiting clients. Two workers see the same listener
ready. One more may enter. A keeper then confirms the first original
waiter, starts one drain and promotes that waiter after 100 ms. The
guarded schedule takes 151 ms. Separating the capacity check from
the increment overfills the queue. Omitting grace and assigning two
drains to one waiter also fail. This is a model of one keeper turn
with an eligible idle peer, no returning bytes, a full drain and no
stop. No native trace was judged against it.
