# Where does the watch send ready sides?

[The previous experiment](../batch_vote/) could match an HTTP watch
thread at both CPU samples in one of 72 launches. A process can keep
serving while the thread doing it changes.

**Keep the original rule.** Waiting until a third side to share on
cost reduced pool dispatch counts in the instrumented runs. Removing
the probes, the original server used less CPU and had a lower p99
in both orders. The machine was too busy to estimate a causal effect.

## Prediction and rule before capture

On the Linux C# listener, a ready operation has one owner until
execution ([connection policy](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)).
Count one choice and one matching execution for every side found.
Count one new watcher and one outgoing watcher for every takeover
after pending work completes. Do this in a private build. Keep the
actual selector, timeout and takeover rules.

Try two short four-sender windows with four active sockets and
3 B or 64 KiB bodies. Expect the rolling cost rule to account for
most handoffs. Count separately the deadline, blocked-handler pause,
worker limit and takeover drain. Distinguish read from write sides.
Use the existing eight-probe blocked-handler check, then omit a
takeover count without changing how anything runs. The wire check
should still pass while accounting fails. This is a diagnostic, with
no speedup claim or change to the public listener.

## What can we change?

In the first pass, 4,296 of 4,394 pool dispatches for 3 B and 4,665
of 4,755 for 64 KiB were under the cost rule. That includes the
rest of each batch after the first such dispatch. Sharing short
circuits the deadline test. A late operation could still have gone
to the pool without that rule.

In a separate copy, count only switches caused by cost, then those
still inside the 200 µs budget at observation, then just the switches
in a batch of two. That last group identifies a narrow alternative.
Serve one more side only when it would finish a pair within the
decision budget. The operation itself could take longer. Keep every
deadline check, the standby and the forced pauses.

## Intervention planned after the two observations

For 64 KiB the second observer saw 1,668 switches within budget
and only 311 on pairs. Test the broader option of serving up to two
sides before sharing on cost. Apply the 200 µs test from the second
side as before, with no changes to pauses or takeover. Recheck the
normal and deliberately incomplete counters on the blocked handler.
Use one short instrumented window for each body and both orders on
64 KiB in a fresh build with all instrumentation removed. Keep both
original controls, all deadlines and the existing CPU rule. A pair
of launches per build can reject an idea but cannot establish a win.

## Observed handoffs

Each line is one process with 5,000 warm then 10,000 measured GETs.
Every launch lost two thread identities between CPU scans. These
scans group watch threads with other tasks and cannot identify the
departing threads. Separate counters at watch entry and exit reconciled
through every takeover. The ready sides were all reads here, so the
experiment says little about slow writers.

| Observer | Body | Ready sides | Direct | Pool | Under cost rule | Watch replacements |
|---|---:|---:|---:|---:|---:|---:|
| [Original rule](trials.jsonl) | 3 B | 9,965 | 5,571 | 4,394 | 4,296 | 44 |
| Original rule | 64 KiB | 9,984 | 5,229 | 4,755 | 4,665 | 13 |
| [Extra clock](within.jsonl) | 3 B | 9,953 | 6,070 | 3,883 | 3,766 | 19 |
| Extra clock | 64 KiB | 9,965 | 5,149 | 4,816 | 4,713 | 52 |
| [Two sides](two.jsonl) | 3 B | 9,942 | 8,559 | 1,383 | 1,227 | 18 |
| Two sides | 64 KiB | 9,931 | 7,150 | 2,781 | 2,578 | 15 |

[The extra clock](within.py) checks the instant **after** cost
first decides to share. For 3 B it found 1,352 of 1,489 switches
within budget, including 170 on pairs. On 64 KiB, 311 pair hits
represent 6.5% of the 4,816 submissions. The 1,668 in-budget switches
represent 34.6%. Neither percentage predicts CPU savings.

The two-side policy made fewer transfers in these observed launches.
On 64 KiB its pool submissions included 107 under a pause, 88 due to
the budget, 8 from takeover and 2,578 under cost. The same factors
in the original run yielded 0, 77, 13 and 4,665. Atomic counters and
the extra clock can themselves change timing and batching. Even the
two observers using the same original policy measured 98.7 and
444.2 µs of server CPU per 64 KiB GET on this busy host. Keep their
counts separate from the uninstrumented comparison.

## Counter-free comparison

[The build](two.py) applies the same predicate adjustment with or
without the observer, checking that the transformations commute on
the pinned source. Both [counter-free stores](plain.py) use identical
copies of the original host with server GC and default JIT settings.
Each library came from the original project. Only the early sharing
condition differs in source.

[Launch order and results](plain.jsonl), 64 KiB and four senders on
four sockets. The process clocks span the start signal to result line.
The client sorts latencies before sending that line. Throughput
includes reconnects but excludes sorting. Latency starts after
obtaining a socket and excludes a replacement dial. Runnable wait sums
Linux schedstat deltas across matched client threads and can exceed
wall time. PSS includes shares of mapped pages, sampled after warmup
and measurement in KiB. It does not measure allocations or peak use.

| Rule | Server µs/GET | Client µs/GET | Client runnable wait µs/GET | GET/s | p99 ms | PSS KiB |
|---|---:|---:|---:|---:|---:|---:|
| Stock | 192.70 | 83.56 | 257.61 | 4,001 | 13.69 | 41,300 → 43,718 |
| Two | 482.89 | 163.84 | 463.76 | 1,736 | 25.71 | 39,749 → 42,791 |
| Two | 387.92 | 143.58 | 426.36 | 2,274 | 25.57 | 40,018 → 41,987 |
| Stock | 103.06 | 43.00 | 98.51 | 10,383 | 3.07 | 39,839 → 43,824 |

The [existing rule](../../scale/kestrel/dated/report.py) requires
both candidates to beat the better original by at least 10% and more
than the originals' spread. Neither did. Stock itself varied 1.9×
in CPU and 4.5× in p99. Matched tiered JIT thread CPU alone varied from 27.7 to 197.8 µs per GET. Client wait was
higher in both candidate launches. The candidate also ran between
the two originals, so an interval of higher host load could penalize
both copies. These four observations on a shared host cannot isolate
the cause. The 64 KiB result gave no reason to extend the comparison
to small replies. Before revisiting the idea, separate costs incurred
while compiling from those after warmup on a quiet host. No change
to the existing scale results, architecture or release criteria.

## What the counters observe

[The disposable build](build.py) starts at
[9eb7bbdd](https://github.com/davidfowl/wirelab/blob/9eb7bbdda0f8e744e64f89ca693f07e546209d46/src/csharp/SocketWatch.cs#L180-L271).
An epoll event can report a read, a write, both or neither. Count only
the ready sides that enter a nonempty batch. A read already satisfied
on its first attempt needs no ready side. A partial response may
need more than one. These are operations, not GET counts.

- Record the choice at the inline execute and queue sites. If the
  watch serves none itself, classify by the original short-circuit
  order, pause first and then the limit on watchers left behind.
  Otherwise the first pool decision is due to cost or budget. Its
  remaining sides stay on the pool. Count a standby draining an
  unfinished batch separately.
- Inside [Side.Execute](https://github.com/davidfowl/wirelab/blob/9eb7bbdda0f8e744e64f89ca693f07e546209d46/src/csharp/SocketWatch.cs#L325-L333)
  count pool versus dedicated thread, and read versus write. This
  tests delivery to an execution site. The independent Go driver
  checks 200, length, no transfer coding and exact body bytes.
  Identical repeating 256-byte blocks can hide a displacement.
- Count entry to Watch, entry to TakeOver, the old owner's failed
  end-of-turn compare/exchange and standby releases. The sleeping
  count means the existing Sleeps predicate returned true. It
  includes an unavailable thread state. A release is a signal,
  irrespective of whether a sleeping thread woke up.
- [Process-wide counters](Counters.cs.in) use atomic increments and
  reads. Take two equal ordered scans 25 ms apart, first after warmup
  and then with the driver waiting after its measured GETs. Assume
  linearizable increments, no wrap or reset, no remaining work across
  either boundary and no other listener in the process. Under monotone
  reads the equal scans agree on the intervening instant. This alone
  cannot exclude later work, for example a side preempted before its
  first increment. Check both endpoints and their difference.

[Lean](Bound.lean) checks the basic counts, including both altered
controls. It sums a per-batch bound assuming the first side cannot be
shared due to cost or budget. It proves the equal-scan result and the
exact predicate change at fixed inputs. A pause, a full limit, an
already queued side or time over budget still forces pool dispatch.
The observer's follow-up timestamp might cross the deadline after
the decision. The experiment does not prove generated machine code,
future batch shape, handler time or that a transfer saves CPU.

There is no new ownership transition. The prior [TLA+ extension](../batch_vote/model.py)
permits arbitrary transfers to the pool, even before the first side.
Its [TLC results](../batch_vote/model.txt) cover both predicates under
the same three-connection, two-send bounds and fair work assumptions.
The original run covered 45,625 states and caught five altered rules.
We used that previous result, without rerunning TLC. It models one
direction per connection, with an atomic claim and transfer. It does
not model counter reads, Linux scheduling, the time budget, delivery
latency or cumulative demand on the pool. Blood and Rattle use other
dispatch machinery. The [pinned Kestrel comparison](../batch_vote/#which-handoffs-change)
explains why a blocked real-socket callback is a separate test.

## Controls and limits

The [original](controls.jsonl) and [two-side](two-controls.jsonl)
observers each completed all eight independent replies within two
seconds while a synchronous callback was held. Both did so again
when the counter increment on takeover was omitted. The reply check
missed the change. Reconciliation caught it both times. Moving one
count from cost to budget while keeping the total intact still
passes. [Replay tests](test_report.py) retain that limitation and
challenge the window, clock, order and delivery checks.

Codex root independently compiled a74abd5d. The same probe completed
8/8 both times with three watches and two recorded replacements,
then three and zero in the altered observer. On 64 KiB a separate
10,000-GET run found 9,908 ready sides, 4,815 pool submissions and
23 replacements matched by returns. The 7a889b60 follow-up found
1,790 in-budget switches among 1,972, including 574 on pairs. The
two-side rebuild at 0dfd6fbc completed both 8/8 probes. A normal
reading showed two watches and one replacement. With omissions the
probe recorded four watches and no replacement, caught as intended.
The builds had different DLL hashes. No latency or CPU inference
from those independent counts. Codex root separately replayed
e220dc26 including the 22 Lean checks of the common counters,
the failed CPU comparison and all ten offline tests. No independent
counter-free timing run.

## Reproduce

Linux x64 with .NET 11.0.101 Release JIT, server GC, default tiering,
Go 1.27.5, Lean 4.19.0. The first compile attempt failed with CS5001
when the output directory contained the source tree. The published
build puts them side by side. The host denied network namespaces.
We used exclusive loopback, the shared timing lock on CPUs 0 and 1,
and the port lock for store port 18125. Concurrent builds on the
machine affected the timings.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
d=$(mktemp -d)
m=bench.csharp.watch_ledger
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
python -B -m bench.scale.copy_path.build "$d/driver"
python -B -m "$m.build" "$d/bin"
python -B -m "$m.within" "$d/bin"
python -B -m "$m.two" probe "$d/bin"
python -B -m "$m.two" plain "$d/plain"

watch_probe() { python tools/netns.py taskset -c 0,1 python -B -m "$m.$1" "${@:2}"; }
watch_probe control "$d/bin" > "$d/controls.jsonl"
watch_probe run "$d/bin" "$d/driver/client" > "$d/trials.jsonl"
watch_probe run "$d/bin.within" "$d/driver/client" --within > "$d/within.jsonl"
watch_probe control "$d/bin.two" > "$d/two-controls.jsonl"
watch_probe run "$d/bin.two" "$d/driver/client" > "$d/two.jsonl"
watch_probe plain "$d/plain" "$d/driver/client" > "$d/plain.jsonl"
python -B -m "$m.report" "$d"
```
