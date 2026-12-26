# Can we pool the workers waiting for startup?

**Keep the existing shared gate and Task.WhenAll.** The [candidate](pool.py)
used a pooled ValueTask for each connection slot. With 128 queued requests
it improved front handler entry clearly in one of twelve groups. It also
changed which exception can reach the host when two workers fault.

A listener with one queued GET still registers all 128 workers. They must
all be available before a single worker can take a socket from a borrowed
backlog. Pooling across launches cannot let two pending workers share one
state machine. Each element in the new array is a ValueTask struct instead
of one Task reference. We measured total allocations, leaving actual pool
hits and long-term retention unknown.

## The extra obligation

Suppose slot 0 cancels, slot 1 faults and slot 2 is still working. Returning
on cancellation would hide the fault and leave a live worker. Returning on
the fault would still leave the last worker. And a second attempt to await
slot 0 might access state already reused for another launch.

The [joiner](PoolJoin.cs.in) observes workers in registration order. The
workers run concurrently. The first fault by index wins over cancellation.
The existing Task.WhenAll can surface a different fault depending on
completion order. On failure before publication the caller drains only the
registered prefix and rethrows the original launch failure. A worker whose
setup failed synchronously has already been observed outside that prefix.

[Lean](model/PoolJoin.lean) proves the modeled consumer visits precisely
those indices once and returns the specified outcome for arbitrary finite
lists. It assumes each worker settles, handles are distinct and ownership
passes to the joiner without interruption. It does not verify the .NET
pool, scheduler or compiled implementation.

The [compiled check](Drain.cs.in) uses the same joiner source against
observable single-use workers. Three workers, 27 combinations of success,
cancellation or fault, six completion orders and five launch outcomes give
810 rows. Rollback ignores unregistered workers, so some rows repeat the
same active schedule. Three altered builds returned early, inspected a
consumed worker or touched an unregistered worker. The probe caught all
three. Reviewer `pool_review` pointed out that counting GetResult calls
alone misses the latter two.

The listener also passed 1,000 seeded schedules including idle recovery,
48 ordinary and traced startup schedules, launch failures, replacement
listeners, pre-publication stops and 18 held-worker checks. Skipping rollback
exposed all 18 premature returns. Thirty interruption schedules included
ten altered attempts after stop. The exit hooks mark finally blocks to
avoid handling a pooled result twice. Only the standalone probe counts
consumption. The extra-worker control remains invisible if it runs after stop.

## Did it help?

The [raw run](pool.jsonl) used [the earlier method](PLACEMENT.md) on
[e5e250f](https://github.com/davidfowl/wirelab/tree/e5e250f) with the
[experiment at 0849731](https://github.com/davidfowl/wirelab/tree/0849731/tests/server/shutdown/slot_start/front).
Linux x86-64, SDK 11.0.101, runtime 11.0.1, shared host. Server CPUs 0 and 1.
The reader shared them or used CPUs 2 and 3. Each cell below takes the median
across processes. Times in µs use per-process medians except p95, the 24th
ordered reply of 25. Setup ends when publication begins. Server CPU and
allocated bytes per cycle include instrumentation, startup and drain.

| GETs | Reader | Workers | Setup µs | Front handler µs | Reply µs | Reply p95 µs | Last handler µs | CPU ms | Bytes |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | Shared | Task | 67.3 | 147.3 | 220.6 | 438.2 | 147.3 | 1.372 | 132,998 |
| 1 | Shared | Pooled | 74.3 | 174.5 | 281.5 | 580.2 | 174.5 | 1.862 | 149,923 |
| 1 | Separate | Task | 66.1 | 202.4 | 392.6 | 1,228.0 | 202.4 | 2.945 | 151,658 |
| 1 | Separate | Pooled | 61.9 | 190.5 | 284.2 | 1,026.2 | 190.5 | 2.293 | 164,854 |
| 128 | Shared | Task | 65.5 | 312.5 | 626.0 | 4,786.5 | 7,776.6 | 28.910 | 2,818,030 |
| 128 | Shared | Pooled | 73.4 | 303.4 | 915.3 | 4,619.7 | 7,320.5 | 26.533 | 2,819,342 |
| 128 | Separate | Task | 69.5 | 350.4 | 740.7 | 3,734.1 | 8,339.1 | 34.187 | 2,815,522 |
| 128 | Separate | Pooled | 74.3 | 342.9 | 761.4 | 3,644.6 | 7,296.4 | 30.483 | 2,818,745 |

Each of 12 groups compares one candidate process with two runs of the same
shipping binary. A clear improvement requires beating both by more than
their spread. The reverse counts as a regression. Both queue sizes ran in
every process. Reviewer `pool_review` independently recovered these counts.

| GETs | Event | Pooled earlier | Later | Unclear |
|---:|---|---:|---:|---:|
| 1 | Front and last handler | 2 | 4 | 6 |
| 1 | Client sees reply | 0 | 3 | 9 |
| 128 | Front handler | 1 | 1 | 10 |
| 128 | Client sees reply | 1 | 3 | 8 |
| 128 | Last handler | 2 | 1 | 9 |

The full-queue CPU medians favored pooling. The one-request direction
depended on reader placement. Pooling and joining changed together.
[Issue #234](https://github.com/davidfowl/wirelab/issues/234) stays open.
A follow-up can isolate the join by retaining Task workers. Aggregate
creation itself took only 2.4–2.6 µs in the full-queue baseline.

## Reproduce

Run the timed comparison on its own. The report labels the two shipping
runs as earlier or later relative to the candidate.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
probe=tests.server.shutdown.slot_start.front
python -B -m "$probe.placement" --pool --phases > /tmp/pool.jsonl
python -B -m "$probe.placement" --pool --phases --replay /tmp/pool.jsonl
python -B -m unittest "$probe.test_placement" "$probe.test_report"
python -B -m "$probe.check_pool"
```
