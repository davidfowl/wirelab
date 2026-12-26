# How much could earlier startup alone change the result?

[Issue #234](https://github.com/davidfowl/wirelab/issues/234) · [Two recorded series](../)

Keep the original startup rule. Every slot registers and the owner
acquires the aggregate before a successful release. On failure it
keeps the backlog for the next listener. A candidate improves receipt
only if its process median beats both shipping controls by more than
their spread. Measure a checked reply at the front client. Preserve
one and 128 queued requests and both reader placements separately.

Use the time available in each measured launch to test the sensitivity
of that comparison. First pretend that registration takes zero time.
Then remove the entire interval from launch to accepting the front
socket (the one queued first, which can return after another accept).
How often would either change suffice if no later step sped up?
Keep the reader's observed entry as a lower bound on receipt. Include
an artificial zero-latency candidate to identify comparisons where
even that clock could never win.

These are numerical controls. They cannot establish that an interval
can be removed, that a real change preserves later scheduling, or
that an owner has approved a release budget.

## Results across 24 blocks per queue size

Each entry counts clear improvements out of 12 comparisons across
both [initial](../first.jsonl) and [repeat](../review.jsonl) runs.
The columns are alternatives. Each starts from the same observed
candidate and keeps the two shipping processes unchanged.

| GETs | Reader CPUs | Observed | Free registration | Instant front acceptance | Immediate reply once reader enters | Zero |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Shared | 1 | 4 | 4 | 9 | 9 |
| 1 | Separate | 2 | 5 | 8 | 11 | 11 |
| 128 | Shared | 3 | 3 | 3 | 5 | 5 |
| 128 | Separate | 0 | 1 | 7 | 12 | 12 |

For a full queue, even zero latency could not win **seven of twelve**
shared-reader comparisons. In the separate-reader runs, eliminating
registration alone would change one result. Removing everything up to
acceptance would change seven. Thus the observed variation between
identical controls limits what can be learned with a shared reader.
Keep both placements and the original rule. An improvement across
both placements may require changes beyond registration. Keep last
dispatch and the live stop checks intact.

[Replay](replay.py) validates both archives with the parent checks.
The clock starts at the call to listen. For a hypothetical saving of
`s` nanoseconds in one launch, use the later of the reader's entry,
zero and the original receipt minus `s`. This fixes the reader schedule
and optimistically credits the whole saving to receipt. Use the actual
registration duration or acceptance timestamp **from that launch**.
Do not subtract process medians. The zero control ignores reader entry.

For control medians a and b, the strict cutoff is the smaller median
minus their absolute difference. The [Lean proof](Cost.lean) gives
the least integer reduction needed for each launch. It proves that
a nonnegative time cannot win if the larger control is at least twice
the smaller. Replay runs this calculation on 1,200 candidate launches
and independently calls the [existing rule](../../../placement.py)
on shifted medians. At least 13 of 25 shifted times must beat the
cutoff. [Tests](test_cost.py) move a saving between launches while
preserving both marginal distributions. That single change flips the
decision. A consistent change to the original timestamps can still pass.

These results describe the [experimental owner yield](../) at the
recorded revisions. The timed variant still failed seeded simulation.
No timing, CPU, allocation or dispatch measurement was replaced.
No budget, scheduler guarantee or minimum achievable latency follows.

```sh
source env.sh
p=tests.server.shutdown.slot_start.front.first_accept.followers.cost
python -B -m unittest "$p.test_cost"
python -B -m "$p.replay"
```

Reviewer handoff_model independently replayed
[452f7431](https://github.com/davidfowl/wirelab/commit/452f7431)
in a separate checkout. Sorting the raw timings and taking the 13th
entry in each process reproduced all 48 blocks without importing the
analysis. The zero control failed on full shared queues in blocks 1,
2, 3 and 5 of the initial run and 3, 4 and 6 of the repeat.
