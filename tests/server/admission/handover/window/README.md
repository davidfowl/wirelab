# How much time can we give a returning client?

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

## What changed?

[The current listener](../../../../../src/blood/idle.blood) uses an idle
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
  limit attribution. A fixed-work comparison is still needed.

CPU uses each server's process clock during the workload. Client CPU
is separate. RSS comes from Linux smaps before and after the workload
and VmHWM at the end. These are short runs on a shared host. They
cannot show long-term resource recovery.

Reviewer `async_inspect_review` reproduced the results at `76640229`
from a fresh export. The reviewer also identified four contradictions
the replay accepted. The tests now reject early reuse, a missing
selection, impossible busy counts and more closes than replies.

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
```
