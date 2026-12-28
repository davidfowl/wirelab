# Can one ready peer use a neighbor's idle worker?

In [#373](../rattle_active_skew/) concentrated traffic could use only
two workers out of eight. Test one helper per room on the same
1,000 warmed peers. Expect the concentrated case to improve. Check
the spread case separately because a double wakeup or a failed take
can add CPU and latency even without useful borrowing.

Local policy for this disposable patch only. Keep one worker dedicated
to home. Allow the second to serve one clockwise neighbor's ready event
if the home set has none at poll. Keep registration and all changes
to a connection in its original room. The owning room revalidates the
token, and a stale event confers no rights. Close or seat exactly once.
Use the same worker handover and timeout rules as the [guarded
build](../rattle_claim_expiry/). Retain every failed check.

No shipping code changes. Only the four-room, two-worker-per-room
configuration enables assistance. Compare it with that same allocation
without help, the two-room alternative, stock Rattle and pinned Hyper.
The four-room store keeps its 1,024 ordinary slots, divided equally
for active tests. Repeat the 512-place admission checks unchanged.

## Native controls

The first native theorem rejected an unproved
`poll-n-requires-clause-buffer_1_form`. Dropping the final Lib.antt hunk
recreates this control. The two initialized pollfd records need
two applications of `next_entry` before `no_entries`. With this proof
the native publication equals its verdict byte for byte.

The first [terminal capture](first-write.json) recorded 400 after the
client accidentally sent literal backslashes in its final header. Keep
the failure. With CRLF corrected [the same binary](terminal.json)
checked 512 replies and EOF on 128 sockets. Helpers reported 26
returns to an owner seat and 26 departures. These events cover only
borrowed work and were disabled in timed runs.

All 14 [admission rows](admission.jsonl) passed. Both versions passed
the one-room delay checks with assistance disabled. Both passed the
four-room 0/1/8/65 cases with 512 reuses and the exact closed identities.
At 65 arrivals the helper took 403.792 ms against 343.323 ms without
assistance, both inside one second. No claim of faster admission.

## The first helper stranded work

In [forward](forward.jsonl) order concentrated throughput beat the
four-room control 5/8 times at a median paired ratio of 1.089×.
The [reverse](reverse.jsonl) won 4/8 at 0.993×. The independent
reverse came from a fresh archive of 11b51ee5. A separate native
build reproduced the helper digest f817441d and its matching verdict.
The initial build preflight refused a nonempty publication directory.
The final capture and its replay passed. A surrounding shell returned
one after printing the checksums. No failed launch was discarded.

Across both orders 256,000 timed replies and 128,000 reuses passed.
Each launch warmed 1,000 clients and selected 100 through the
[#373 registration snapshots](../rattle_active_skew/). Medians
of 16 paired ratios compare the helper with the same load in
each round. Lower is better except for rate and rate wins.

| Helper over control | Rate wins | Rate | CPU/GET | Dispatch p99 | Exchange p99 | End PSS |
|---|---:|---:|---:|---:|---:|---:|
| Concentrated over four rooms | 9/16 | 1.043 | 1.059 | 1.159 | 0.971 | 1.019 |
| Concentrated over Hyper | 6/16 | 0.881 | 1.000 | 1.055 | 0.983 | 0.195 |
| Spread over four rooms | 3/16 | 0.135 | 1.250 | 1.022 | 2.821 | 1.023 |
| Spread over Hyper | 2/16 | 0.136 | 1.119 | 1.079 | 3.481 | 0.195 |

The spread case makes this helper unsuitable. Helper throughput
medians in forward and reverse order were 16,212 and 11,918 GET/s.
The unmodified guard delivered 95,126 and 100,449 GET/s. In 12 of
16 helper-spread launches the worst exchange took at least 100 ms.
23 of 320 waves took that long. No other arm had such a wave.
Even the worst dispatch was 17.54 ms and the worst write 10.65 ms
against 120.77 ms for the worst exchange. Those maxima need not
come from the same request. The exchange includes network and
client scheduling after write start, so the gap does not isolate
server time.

The 100 ms comparison is diagnostic. It is the existing prompt
read interval in Rattle, chosen after observing the slow waves.
A single client delaying the next wave can ruin throughput while
p99 stays small. The first helper counts a worker polling two sets
as available to its home room. That worker can immediately leave
to serve its neighbor. The other home worker may have just seen
a spare and chosen to wait for an idle client's next byte. Test
this explanation with a single change to the advertised count.

## Where the decisions live

[helper.patch](helper.patch) applies after the three [#370
patches](../rattle_claim_expiry/). Four registrations in Group::rooms
fix the ring for this process. Worker zero blocks on the home set.
Worker one polls both sets and uses a nonblocking epoll wait on the
chosen set. Both readiness bits favor home. Home work can appear
after the poll and another worker can win the chosen event. This
policy neither preempts ongoing work nor guarantees a visit.

For a remote token, Room::take uses Inside::leave_seat under the
owner's lock. Inside::evict increments the generation. Worker one
never holds its home lock while doing this. A vanished or old event
gets no visit. For a current event, the owner supplies Guest::slot
and Room::visit with identity 2, distinct from its own 0 and 1.
Room::sit puts the guest back under that owner's epoll and budget.
Departure runs Room::leave there too. Seat a promoted waiter with
the same fresh header budget as the keeper. A helper does not chain
a promoted client. One visit can still handle multiple requests.

Remote listener events rearm that listener and give home up to
one millisecond of exclusive polling. Remote bells turn off borrowing.
Home bells exit as usual. Neither behavior is a complete shutdown
proof. The experiment uses the store adapter's shared handler and
admission budgets. There is no new work queue or socket migration.

## Checks and their scope

* [Helper.lean](Helper.lean) checks the ring's unique incoming
  identity and low claim bits with natural-number timestamps. It
  excludes immediate reuse of the same generation. No claim about
  an old event surviving a full 32-bit wrap.
* [Helper.tla](Helper.tla) puts three same-generation hints in
  contention for a single guest. TLC explores 49 distinct states.
  Copy, stale, wrong-room and aliased-identity controls fail at 5,
  27, 4 and 4 states. It abstracts a visit to sit, leave or promote.
  It omits elapsed time, fairness, unrelated work and shutdown.
* [Vigil](../../../vigil/models/rattle_helper.vigil) models a
  single poll, listener and bell choices and the terminal paths.
  The one-millisecond backoff is the requested poll timeout. Actual
  execution can resume later and a ready local event can wake it
  earlier. There is no trace-to-scenario judgment of this binary.
* [terminal.py](terminal.py) checks actual helper source, owner and
  turn tokens for duplicates and records both outcomes on an extra
  launch. It cannot detect a local worker claiming that same token,
  distinguish all intermediate operations, or count helper visits
  in a timed run. The reuses and endpoint snapshots in the timed
  workload are additional checks.

## Reproduction

Use the [#373 client and setup](../rattle_active_skew/) and
[#370 stock and guard builds](../rattle_claim_expiry/). Build the
helper from a separate archive. The recorded run used Rattle
3237c149, compiler digest f33002fb and audited Bazel action graph
a89a22ce. The component inputs were unchanged. We replayed the
native actions from the library interface through typing and from
the store bodies through theorem, verdict and publication.

```bash
b=bench/scale/rattle_ready_helper
m=bench.scale.rattle_ready_helper
src=$(mktemp -d)
git archive cf5c3db3 src/rattle | tar -x -C "$src"
for name in adapter trace guard; do
  patch --fuzz=0 -p1 -d "$src" < "bench/scale/rattle_claim_expiry/$name.patch"
done
patch --fuzz=0 -p1 -d "$src" < "$b/helper.patch"
(cd "$src/src/rattle" && bazel build --lockfile_mode=error :store)
```

Put the publication and verdict in `$BIN` as `helper` and
`helper.verdict` beside `stock`, `guard` and their verdicts. Both
the native binaries and the driver must match the recorded digests.
Set `$CLIENT` and `$HYPER` to the pinned executables. Use fresh
destinations under the same timing lock as other builds and trials
on the host. No traces or injected delays during throughput tests.

```bash
export GOMAXPROCS=4 TOKIO_WORKER_THREADS=4
taskset -c 0-3 python -B -m "$m.terminal" terminal.json --capture "$BIN"
taskset -c 0,1 python -B -m "$m.admission" admission.jsonl --capture "$BIN"
taskset -c 0-3 python -B -m "$m.active" first.jsonl --capture "$BIN" "$CLIENT" "$HYPER"
taskset -c 0-3 python -B -m "$m.active" last.jsonl --reverse --capture "$BIN" "$CLIENT" "$HYPER"
```

Replay the checked-in data and checks with the pinned TLC jar in
`TLC_JAR`. The first malformed terminal capture must be rejected.

```bash
python -B -m unittest "$m.test_helper" bench.scale.rattle_active_skew.test_skew \
    bench.scale.active.test_active bench.scale.rattle_claim_expiry.test_claim
python -B -m "$m.terminal" "$b/terminal.json"
python -B -m "$m.admission" "$b/admission.jsonl"
python -B -m "$m.active" "$b/forward.jsonl" --with-reverse "$b/reverse.jsonl"
lean -DwarningAsError=true "$b/Helper.lean"
python -B -m "$m.model"
scripts/ci/vigil.sh
```

## Count only workers waiting on one set

[reserve.patch](reserve.patch) keeps the borrow policy unchanged.
It snapshots whether the current wait can serve a neighbor. A dual
poll neither increments nor decrements the home room's spare count.
An ordinary one-set wait does both. No wait interval or absolute
deadline changed. In the [Rattle source](../../../src/rattle/src/room.rs)
Slot::alone affects Phase::first_byte when the buffer is empty,
a budget has time left and the visit has not resumed an earlier wait.
A spare can prompt a read for up to 100 ms. The same hint also
affects input and [reply progress](../../../src/rattle/src/lib.rs),
so this test cannot attribute every change to first-byte waiting.

This count describes a snapshot. A worker polling only home during
startup or a one-millisecond listener backoff may later start a dual
poll before a prompted read finishes. A resumed read can still wait.
The Lean count and cancellation lemmas assume one add and matching
subtract per counted wait. The five extra Vigil cases observe a spare
check between them. Advertising a dual poll fails the conservative
hint rule. They do not model kernel scheduling or prove latency.

For a fresh build apply the second patch after `helper.patch`, before
the Bazel build. Copy its artifacts as `reserve` and `reserve.verdict`.
Use the same live commands with `--reserve` and separate output
paths. The pin and replay reject using one helper in place of the
other. The original unmodified guard remains the matched control in
each order. The two helper variants ran in different time windows.

```bash
python -B -m "$m.terminal" "$b/reserve-terminal.json" --reserve
python -B -m "$m.admission" "$b/reserve-admission.jsonl" --reserve
python -B -m "$m.active" "$b/reserve-forward.jsonl" --reserve --with-reverse "$b/reserve-reverse.jsonl"
```

The [reserve terminal run](reserve-terminal.json) recorded 29 helper
returns and 21 departures, 512 checked replies and 128 final EOFs.
All 14 [reserve admission cases](reserve-admission.jsonl) passed.
At 65 arrivals the modified helper took 349.310 ms and guard took
289.121 ms. All 512 peers were reused after exactly clients 0–64
departed. The one-room delay cases continue to disable assistance.

## What changed in the two-set poll control

[Forward](reserve-forward.jsonl) and [independent reverse](reserve-reverse.jsonl)
use the same reserve native publication at 4b44e6cf. The reverse
used a separate archive of ceaea11e with the supplied reserve
binary. Only the first helper had an independent native rebuild. All
256,000 timed replies and 128,000 reuses passed. As before, the 100
active peers are explicitly selected from 1,000 open connections
and rechecked after 20 waves. All tasks share four CPUs.

The medians below keep the two orders separate. Dispatch runs from
wave release to the start of a client write, and exchange runs from
write start through validation. CPU is server process time per
checked GET. PSS is sampled after the timed interval while the
1,000 connections remain open. It includes resident allocator pages
and does not measure total bytes allocated.

| Build and load | GET/s | CPU µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Guard concentrated | 76,138 / 81,787 | 10.94 / 10.70 | 1.55 / 0.89 | 1.46 / 1.61 | 2,282 / 2,274 |
| Reserve concentrated | 94,804 / 94,592 | 12.34 / 12.74 | 1.10 / 1.42 | 1.44 / 1.72 | 2,328 / 2,326 |
| Guard spread | 98,112 / 113,410 | 12.41 / 11.14 | 1.28 / 1.14 | 1.48 / 0.96 | 2,276 / 2,276 |
| Reserve spread | 114,309 / 110,848 | 11.73 / 12.39 | 0.92 / 1.01 | 0.99 / 1.20 | 2,328 / 2,326 |
| Hyper | 111,683 / 133,373 | 11.09 / 8.71 | 1.81 / 1.14 | 1.82 / 1.25 | 11,863 / 11,982 |

The spread tail fell from 23 waves of at least 100 ms out of 320
to zero out of 320. The worst exchange was 5.988 ms spread and
6.805 ms concentrated. There were no 100 ms client dispatches or
writes in either experiment. That pattern supports the spare-count
explanation. It cannot establish which I/O call waited or rule out
other schedules. We measured no wakeup counts.

In 16 paired rounds the reserve version beat the four-room guard
10 times under concentration, gaining 11.5% in median paired rate
at 13.2% higher CPU per GET. With demand spread it won 11 times,
gaining 7.4% at 2.2% higher CPU. Reverse order split both comparisons
4–4. Do not choose a default based on those medians alone.

Against Hyper the reserve spread win rate fell from 5/8 forward
to 3/8 reverse. Its combined median paired rate was 0.995× Hyper,
CPU per GET 1.275×, exchange p99 0.793× and end PSS 0.195×.
Under concentration the reserve version won 2/16 at 0.760× the
rate and 1.302× the CPU per GET. This rules out a general win on
this workload. Keep the ownership rule and the conservative spare
check for future experiments. Before adding helpers, measure how
often the extra poll wakes for an event another worker has already
taken. The payload is three bytes, the load is a short series of
waves with a barrier, and no sustained-load or release conclusion follows.
