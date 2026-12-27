# Which waiting replies make room?

## Expectation before measuring

The [listener policy](../../../spec/CONNECTIONS.md#what-if-the-client-reads-slowly)
ends the oldest waiting replies first when their combined charge exceeds
128 MiB. A reply contains a 6 MiB body and a small envelope. Exactly 21
such replies fit. Under RFC 9112 §§6.3 and 9.3.2 an incomplete fixed
length response cannot be followed by the pipelined reply. A surviving
peer must get the exact bytes and the next response in order.

Use the ordinary stores with one worker to order each admission.
Read each head, then get a full small response on a fresh connection
within one second before starting the next large GET. Limit the client
receive buffer so each large response must wait. With 23 parked replies
expect only peers one and two to be cut off. Require the original 21
to survive in a separate run with no excess. A disposable newest-first
selection should pass below capacity but fail on the first victim above
capacity. Keep the existing eight-worker checks and their thresholds.

A second series exercises the charge itself. At 22 clients, three
4 MiB replies then nineteen 6 MiB replies fit with room to spare.
Adding the twentieth 6 MiB reply requires removing **two** 4 MiB
replies. After one removal the bodies alone total 128 MiB and the
encoded envelopes put the sum above the limit. A count-only limit or
charging only the bodies would miss this distinction.

**Exact boundary.** The first five schedules have the same predicted
outcomes for an incorrect 127 MiB body-only rule. To distinguish it,
take twenty 6 MiB replies and a final body of 8 MiB minus 21 heads
of 81 bytes. Check the total against the actual heads. At equality all
21 must finish. A single additional body byte must end only peer one.

## Reproduce with the measured sources

Run from the project root on Linux x64 with the repository toolchains,
Blood 0.0.19 and Rattle 3237c149. The driver uses IPv4 loopback and the
Linux TCP queue snapshot. Reserve the ports exclusively when network
namespaces are unavailable, as on the measurement host. These checks
move several GiB locally. Use them separately from the fast CI suite.

```bash
source env.sh
m=tests.server.slow_replies
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
python -B -m "$m.prepare" "$out/ordinary"
python -B -m "$m.prepare" "$out/newest" --newest
for variant in ordinary newest; do
    tree="$out/$variant"
    (cd "$tree/comparison/boundary/blood" && blood build -o store)
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:store)
    cmp "$tree/src/rattle/bazel-bin/store"{,.verdict}
done
for language in blood rattle; do
    bin=comparison/boundary/blood/store
    if [[ $language == rattle ]]; then bin=src/rattle/bazel-bin/store; fi
    python tools/netns.py python -B -m "$m.check" "$language" "$out/ordinary/$bin"
    python tools/netns.py python -B -m "$m.check" "$language" "$out/ordinary/$bin" --edge
    # Expect a nonzero exit with interrupted [21], expected [1].
    python tools/netns.py python -B -m "$m.check" "$language" "$out/newest/$bin"
done
```

The changed Blood build treats the initial sentinel specially to find
a first victim before comparing later deadlines. Rattle's initial
candidate is absent, so changing the comparison alone suffices. Both
select among peers already parked before the new one takes its seat.
The original crowd test counts survivors and protects the newest
arrival. It does not check the identity of the older victims.

```bash
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m unittest tests.server.slow_replies.test_replies
python -B -m tests.server.slow_replies.model
```

## Native results

Sources at [4aec035c](https://github.com/davidfowl/wirelab/tree/4aec035c).
Blood passed check and lint with unused capability advice. Rattle used
native compiler actions from the audited Bazel graph, reusing unchanged
dependencies and rebuilding the HTTP library and store. Publication and
verdict bytes matched for each build. No rustc substitution. The build
commands above use normal Bazel for a fresh checkout.

Each cell lists the peers cut off, starting at one. Every other peer
received the complete reply, the exact pipelined reply and EOF.

| Pending replies | Blood and Rattle | Reversed selection in both |
|---|---|---|
| 21 × 6 MiB | None | None |
| 22 × 6 MiB | 1 | 21 |
| 23 × 6 MiB | 1, 2 | 21, 22 |
| 3 × 4 MiB and 19 × 6 MiB | None | None |
| 3 × 4 MiB and 20 × 6 MiB | 1, 2 | 22 |
| 21 replies at 134,217,728 bytes including heads | None | Untested |
| Same plus one byte | 1 | Untested |

The [Blood](blood.jsonl) and [Rattle](rattle.jsonl) series and the
[Blood](blood-edge.jsonl) and [Rattle](rattle-edge.jsonl) boundary cases
each used one worker. Reviewer `shutdown_review` independently extracted
the driver at [15ac8b90](https://github.com/davidfowl/wirelab/tree/15ac8b90)
and the boundary extension at [2e5bd5ab](https://github.com/davidfowl/wirelab/tree/2e5bd5ab).
They used separate ports and the same binaries. The review reproduced
both [Blood](blood-review.jsonl) and [Rattle](rattle-review.jsonl) series and both
edge series for [Blood](blood-review-edge.jsonl) and [Rattle](rattle-review-edge.jsonl).
Across the two runs per server, 294 of 306 large replies finished and
12 stopped as expected. The slowest small GET took 227.1 ms on Blood
and 480.2 ms on Rattle. Each case finished within 20.02 seconds, below
the 30-second write deadline. The two altered builds for [Blood](blood-newest.jsonl) and
[Rattle](rattle-newest.jsonl) both failed first at 22 equal replies.

### Connection to the implementation

* [Blood](../../../src/blood/application.blood#L784-L794) passes the
  encoded size to [may_wait](../../../src/blood/room.blood#L545-L588).
  The table scan chooses the earliest deadline. Dropping a reply clears
  its charge before the worker handles the termination.
* [Rattle](../../../src/rattle/src/lib.rs#L302-L359) passes the full size
  to [holds](../../../src/rattle/src/room.rs#L295-L300), including bytes
  already sent. [The scan](../../../src/rattle/src/room.rs#L874-L893)
  compares deadlines to select older waiting replies.
* [Lean](Charge.lean) proves that removing the prescribed prefix from
  any list of ordered natural charges restores the limit and that every
  shorter prefix exceeds it. Replay runs the proved function on all 28
  ordinary rows. The socket check separately verifies peer identity.
* [TLC](Replies.tla) explored 136 distinct states for four charges
  (1, 1, 4, 3), limit 6 and weak fairness of the combined step. An offer
  and its removals are serialized. Completion may intervene between
  offers. With finite successful resumes the model checks accounting,
  ownership, oldest selection, successor order and eventual completion.
  Newest selection failed after four offers and a removal. A missing
  refund failed on the first resume. An early successor failed after
  one offer.

The test infers parking from the successful intervening GET and a
nonempty server TCP queue. It assumes the unread data in the client
fits in the reported receive buffer plus the 8 KiB reader. The kernel
snapshot and the worker transition are not atomic. Distinct deadlines
are assumed. Each response head here is 81 bytes. A fixed 81-byte
charge could pass even if other head sizes were charged incorrectly.
The model omits repeated parking, simultaneous workers, ties and
cancellation. No result establishes an RSS bound. Streaming handlers,
oversized replies and C#'s different asynchronous scheduling remain
outside this test.

## Can an eight-worker listener still miss the one-second target?

Yes on this shared machine. The [original test](../../library/slow_replies.py)
opens 20 connections together and waits 300 ms. The one-worker test
above instead requires a fresh small GET after *each* admission.
These measure different workloads. We left every threshold unchanged.

* Blood failed the original `stall` at 3.83 s while compilers were
  active. Repeating with affinity 0,1 still failed at 1.91 s.
  Rattle passed the same affinity run at 152 ms, then passed `sips`,
  `leave`, `many` and `crowd` (22/100). These were shared CPUs.
* The reversed Blood build passed `crowd` (22/100), so counting
  survivors alone missed the selector error. Reversed Rattle timed
  out at the two-second fresh GET in that check. That is inconclusive
  for selection.
* [A diagnostic repeat](progress.py) on CPUs 0,1 kept the same burst,
  delay and GET. It used Linux SO_TIMESTAMPNS on the packet
  containing the first peeked byte, then verified
  the full reply. Both missed one second. Both finished draining all
  20 pairs in the live runs. These original rows precede the drain
  and record only clocks. The final harness also records the binary,
  affinity and whether the drain succeeded. The sampled server CPU includes work on the large replies.

| Store | Late wake after sleep | Connect | Extra setup | First packet stamp | Complete GET | Server CPU around GET |
|---|---:|---:|---:|---:|---:|---:|
| [Blood](blood-diag.jsonl) | 14.82 ms | 92.76 ms | 201.33 ms | 1533.80 ms | 1534.95 ms | 1340 ms |
| [Rattle](rattle-diag.jsonl) | 2.28 ms | 1.02 ms | 1.09 ms | 2061.78 ms | 2062.39 ms | 1550 ms |

The first-byte and completion clocks start at the fresh send. Setup
includes reading process counters. CPU uses process ticks at 100 Hz
from samples bracketing the exchange, including sampling overhead. The kernel
timestamp uses realtime, aligned to the client's monotonic clock around
the exchange. The endpoint offsets differed by less than 4 µs. This
assumes no intervening wall clock steps. Coalescing can change which
packet supplies the stamp. It does not time a worker or a write. Less than 1.2 ms elapsed
between recorded kernel arrival and client completion. Delayed reading
after arrival cannot explain the misses. The measurements do not separate
worker dispatch, copying, socket work or time waiting for CPU. The
diagnostic adds overhead and cannot reconstruct the earlier runs.

```bash
python tools/netns.py python -B -m tests.library.slow_replies blood rattle
for language in blood rattle; do
    bin=comparison/boundary/blood/store
    if [[ $language == rattle ]]; then bin=src/rattle/bazel-bin/store; fi
    taskset -c 0,1 python tools/netns.py python -B -m "$m.progress" "$language" "$out/ordinary/$bin"
done
```

### Repeat after the native builds

With the shared timing lock and affinity 0,1, reviewer
`shutdown_review` ran the original `stall` from a separate archive at
[d54f709d](https://github.com/davidfowl/wirelab/tree/d54f709d).
Blood passed at 751 ms and Rattle at 19 ms. The reviewer also replayed
all five archive tests at that commit. The [Blood](blood-repeat.jsonl)
and [Rattle](rattle-repeat.jsonl) diagnostic repeats passed at 353 ms
and 90 ms respectively. These rows include the successful drain.

In a separate original run, Blood still failed the strict one-second
check (printed as 1.00 s to two decimals). Its remaining four checks
passed individually, including 20/100 complete at `crowd`. Rattle
passed `stall` at 89 ms, `sips`, `leave` and `many`, then timed out at
the two-second fresh GET in `crowd`. Reversed Rattle passed `crowd`
with 23/100, again missing the victim error. Build traffic alone cannot
explain all the misses. Keep [#291](https://github.com/davidfowl/wirelab/issues/291)
open. These are finite loopback checks on shared CPUs.

### Does the small GET wait for another reply's copy?

The [Blood dispatch experiment](dispatch/) keeps the original 300 ms
pause and adds a GET immediately after the burst. The original pause
usually outlasted all 20 copies. Sending sooner exposed two separate
waits, first for a worker and then for the application's map lock.

### Should the worker wait less before handing a reply back?

[Shortening Blood's write wait](wait/) did little for a new GET.
With prompt readers, the two alternatives left roughly twice as much
memory resident after repeated large transfers. The same experiment
checks the notification order for handing work back and compares the
native choice of bytes to send with a Lean proof.
