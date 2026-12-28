# Who can give up a place?

One queued newcomer needs one place. For the first retirement after
confirmation, require a full listener, the same eligible slot and idle
stamp, and the oldest eligible stamp across the listener. Break ties
by increasing global slot. The decision here is the snapshot taken
under the publication locks, before detaching a client. It does not
promise that the ordering persists until EOF.

[Lean](Election.lean) proves that a scan over eligible timestamp and
slot pairs, starting with a candidate, picks a member no later than
any other. The executable check seeds it with the reserved maximum.
[Blood](directory.blood.in) traverses the partitions and slots in
ascending order, so strict timestamp comparison keeps the lower
slot on equality. The [runner](model.py) extracts the actual Choice
and consider definitions and checks 15 native inputs across two
partitions. They cover vacancies, busy seats, future stamps, the
100 ms boundary and equal minima. Replacing strict comparison with
less-or-equal lost both ties. This checks the scan in isolation. It
assumes contiguous equal-width partitions, accurate publication and
no clock wrap.

The separate rank check runs the closed client IDs from every
[historical control](../queue-full.jsonl) through Lean. In this
sequential fill, earlier completed clients are expected to leave
first. Eight rows closed exactly the required prefix and ten missed.
Those IDs are client ranks. They cannot identify internal slots or
prove when a worker published an idle stamp.

[TLC](Election.tla) explored 267 distinct states with two watches,
one representative each and one waiter. Each watch has at most one
attempt. The first seat can become busy, return unchanged, renew
or leave. A natural vacancy can absorb the waiter. A reachability
check requires an actual retirement of the oldest. Independent
controls require counterexamples for local choice, ignoring a vacancy,
inheriting confirmation, reading the partitions at different times,
and omitting exclusive reservation. In the split read, a previously
busy older peer can return between samples. A sixth control lets an
ordinary refill spend the waiter after the pressure probe. It can
cause a second retirement even with exclusive pressure decisions.

The positive model assumes a valid queue observation through
reservation and refill. A real implementation must invalidate that
observation if another accept consumed the waiter. The model folds
a successful retirement and its refill into one step. It abstracts
grace as a phase, assumes matching timestamps identify the same idle
period, and excludes failures, later batch members, timing, lock
progress, and shutdown. It does not establish that a native run
satisfies those assumptions.

From the repository root with the pinned tools and TLC_JAR set, run

```bash
source env.sh
python -B -m bench.blood.current_refill.global_watch.model
python -B -m unittest bench.blood.current_refill.global_watch.test_model
```

### First publication

[Publication](Publication.tla) splits [first_full](lazy.py) into
admission of the last peer, installing the incumbent's stamp and
publishing the last slot in `sit`. The incumbent can be idle or away
with a worker. Each intermediate state is visible to a concurrent
election. Before completion it must see a vacancy. At completion and
after a subsequent worker transition the published state must agree
with the table. TLC checked eight distinct states. Assuming an absent
incumbent was idle and skipping a later update each broke agreement.
The witness reaches a published busy incumbent. This abstracts one
incumbent, one last slot and a single accepting watch. It assumes the
table lock excludes worker transitions during installation, the other
partitions are stable and the accept succeeds. It does not measure
whether a warmed partition has already filled once.

### A natural vacancy during a reservation

The [guarded adapter](reservation.py) enforces the exclusion in
`Join` through the owner's last input poll and publication of a
vacancy. An acceptor must have a vacant slot before trying the
shared gate. If the owner reserved first, the other watch leaves
the slot and queue alone. If the other watch got there first, its
vacancy remains published as zero from before the pop until after
the fill generation changes. No full election with the previous
generation can succeed. All normal and pressure accepts in this
adapter use the same `accept_some` function.

The [native test](test_turn.py) reserves, publishes a vacancy on the
second watch without a clock advance, then tries the actual gate
before and after release. The unguarded control fails during the
reservation. This tests the predicate in isolation. The Vigil
`steal` mutant in [refill_edge](../../../../vigil/models/refill_edge.vigil)
loses the same waiter. There are no native marks.

The model collapses retirement and successful refill. Native code
releases the gate after the final poll and vacancy publication.
Any participating watch can then accept. The argument assumes one
active acceptor per partition, all acceptors use this gate, accurate
publication, no cancellation of queued demand and no clock or counter
wrap. It does not guarantee wakeup fairness, a bound on repeat polls
during a stalled reservation, or successful refill.

## Can a worker miss a head-read notification?

[News.tla](News.tla) checks one non-closing socket owned by a worker
or seated in its usual poll set. An arrival adds an unread unit and
a pending edge. The watch can combine reports or report after the
worker has already read. `Report` is the locked choice in
`room.blood:call`. `Take` is the [retry](news.py) on WouldBlock.
Once the retry is spent, the short circuit preserves the notification
for `PutBack`, the locked choice in `room.blood:put_back`. The invariant
excludes an idle seat with unread data when all reports have arrived.

TLC explored 90 distinct states with up to two arrivals. Both clearing
a concurrent notification without retry and ignoring it when seating
left an unread unit behind. [Vigil](../../../../vigil/models/refill_news.vigil)
checks the one-report case and both mistakes. Its second scenario
checks a stable protected seat after a scan at 900 ms. The native
[clock test](test_public.py) exercises the generated election at
that age. Replacing its remaining 25 ms with 100 ms fails the test.

The readiness model abstracts successful reads as draining available
units and returning to read. It assumes delivery of the relevant
edge for eventual progress. It does not model short reads, event loss,
descriptor reuse, poll set changes, shutdown, sending or a fair
scheduler. The timer case assumes an on-time wake and a stable owner.
These are bounded model checks. There is no Vigil trace connection.
`scale_driver` reviewed the readiness mapping. See the native head and
split checks for separate socket evidence.
