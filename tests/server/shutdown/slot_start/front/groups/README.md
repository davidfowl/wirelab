# Can groups of eight reduce the wait for the first reply?

**Keep the shared gate.** The [candidate](../variants.py) reached the
front handler earlier in seven of 24 full-queue comparisons. Only three
comparisons showed a clear improvement at the client. Five showed a
regression. The other 16 were inconclusive.

We tried this because [the delay appeared before the first accept](../PLACEMENT.md).
With 128 workers waiting on one task, the runtime must schedule all 128
continuations. Splitting them into 16 groups lets the launcher finish the
first signal after eight workers. Each worker still waits for all slots
to register and for the launcher to own the aggregate wait. The launcher
signals every group itself. Even a worker that exits immediately has no
responsibility for releasing another group. This preserves the
[startup rule](../../../../../../spec/SHUTDOWN.md#when-is-a-listener-ready)
in the schedules we exercised.

## What the client saw

The numbers below are microseconds from the public listener call to a
complete checked reply on the first connection. Each entry is the median
of process medians. The p95 column takes the median of process p95s.
The server used CPUs 0 and 1. A separate client process used those CPUs
or CPUs 2 and 3. Both placements shared a four-CPU quota.

| Series | Client CPUs | Shared gate | Groups | Shared p95 | Groups p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| [First](first.jsonl) | 0, 1 | 1,425.8 | 1,002.5 | 5,878.8 | 5,367.9 |
| First | 2, 3 | 773.8 | 706.6 | 3,812.6 | 3,866.5 |
| [Repeat](repeat.jsonl) | 0, 1 | 725.0 | 943.3 | 5,427.2 | 5,290.3 |
| Repeat | 2, 3 | 701.1 | 561.1 | 4,481.1 | 3,856.1 |

The shared-CPU result changed direction on the second build. We kept the
[existing decision rule](../PLACEMENT.md#what-we-measured). Each group of
three processes runs the candidate once and the same baseline binary twice.
A clear win requires the candidate to beat both baselines by more than the
difference between them. A clear loss uses the reverse inequalities.
These are counts of comparisons, with no statistical confidence level.

| At 128 queued GETs | Lower with groups | Higher with groups | Inconclusive |
| --- | ---: | ---: | ---: |
| First queued handler entry | 7 | 2 | 15 |
| First queued client reply | 3 | 5 | 16 |
| Last handler entry | 3 | 4 | 17 |
| Server process CPU | 6 | 4 | 14 |
| Server process allocations | 3 | 2 | 19 |

At one queued GET, reply time improved in two comparisons and regressed
in four. The [registration counter](../registration.py) measured 41,104
bytes for the shared gate and 41,728 bytes for groups across both queue
sizes. The additional 624 bytes cover the registration loop only.
Constructing the array and the signals happens before the counter starts.
The whole-process numbers cover all 25 measured cycles in each process.

## What the proof and controls establish

[Lean](Groups.lean) checks the worker-to-group arithmetic for any positive
width. Every valid worker has a signal and every allocated signal serves
a worker. A uniform decision covers every registered prefix on rollback.
With all workers registered, omitting the last signal leaves at least
one waiting worker without a decision. The model assumes the mapping
and uniform publication. It cannot establish either in compiled C# or
guarantee that scheduled work runs. C# bounds the worker count at 16,384.

[The compiled controls](Groups.cs.in) exercise 1, 7, 8, 9, 16, 17 and
128 workers. A test scheduler defers continuations until publication
finishes. We request stop after the first signal or inject an aggregate
failure. A missing final signal must strand exactly its workers before
the test restores it. A false last decision can leave the same cancellation
outcome as a correct decision. We record what each worker received.

Reviewer `front_group_review` independently checked the first 52 controls,
18 replay tests and Lean at e203b250. The reviewer identified another
ambiguity. Swapping the first two groups preserves their decisions and
the last group's membership. Four additional schedules at 5619b86d check
which signal each worker actually awaited. The reviewer reproduced all
56 schedules on that revision. The timing builds contain
none of these fault hooks. Live timing has not been independently repeated.

The candidate also passed 1,000 seeded listener schedules, 48 ordinary
and traced startup cases, startup failures, pre-publication cancellation,
queued replacements and held-worker rollback. The altered launch that
skips rollback returned early. As before, a surplus worker released only
after stop can escape the public schedule.

## Reproduce

Use Linux, .NET SDK 11.0.101 and the four CPU IDs above. The library
sources were at acf8a6e2. Each series rebuilt both variants and used 36
processes with five warmups and 25 measured launches per queue size.
The two series cover 3,600 measured launches and 232,200 checked replies.
Other work could run on the shared machine. These are warm-process
listener launches, separate from [process startup](../cold/).

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
front=tests.server.shutdown.slot_start.front
folder=tests/server/shutdown/slot_start/front/groups
for series in first repeat; do
    python -B -m "$front.registration" --groups --replay "$folder/$series.jsonl"
done
python -B -m unittest "$front.test_report" "$front.test_placement"
lean -DwarningAsError=true "$folder/Groups.lean"
python -B -m "$front.groups.check"
python -B -m "$front.check" --groups

# Run twice, separately from the checks, to repeat the timing comparison.
for series in first repeat; do
    python -B -m "$front.registration" --groups > "/tmp/groups-$series.jsonl"
    python -B -m "$front.registration" --groups --replay "/tmp/groups-$series.jsonl"
done
```
