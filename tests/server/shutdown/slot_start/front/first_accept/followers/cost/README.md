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

## Could an earlier session change receipt?

Keep the same 25 paired launches per candidate process and the same
strict two-control rule. Hold the accept time and all subsequent costs
fixed except the gap from front acceptance to session entry. Test these
separate changes on each launch before taking medians.

* Remove only the measured wait between entering and resuming the
  first worker's yield. If another slot accepted the front socket
  there is no first-worker wait to remove.
* Shorten the gap to the slower or faster shipping process median
  in the same block. Keep any candidate gap already below the target.
* Remove the entire gap. The client still cannot receive a complete
  reply before entering receive. Never shift the server before accept.

The last case gives an upper limit on wins from this interval alone
under the fixed-cost assumption. Any smaller intervention must win
a subset of those comparisons. A real change could alter downstream
scheduling and invalidate that assumption.

**Verdict.** With 128 queued requests, instant session entry changes
none of the 12 shared-reader decisions and only one of 12 with a
separate reader. Even though the candidate's acceptance-to-session
gap was worse in all 24 blocks, removing this gap alone would rarely
be enough. A one-request queue is more sensitive.

| GETs | Reader | Observed | Remove yield | Slower median | Faster median | Instant |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Shared | 1 | 3 | 3 | 3 | 3 |
| 1 | Separate | 2 | 5 | 5 | 5 | 5 |
| 128 | Shared | 3 | 3 | 3 | 3 | 3 |
| 128 | Separate | 0 | 1 | 1 | 1 | 1 |

Each number counts wins out of 12 blocks. Equal counts here hide
different adjusted times. A [synthetic block](test_session.py) moves
the measured yield to the front slot in one more launch and flips
the median decision. Moving receive entry to the strict cutoff
prevents even instant entry from winning.

Run `python -B -m "$p.session"`. The [replay](session.py) uses
[session minus accepted](../../../placement.py) for the front socket
and the [yield brackets](../../handoff/replay.py) in the same launch.
[Cost.session](Cost.lean) checks the upper limit from each gap against
the original strict rule. It assumes the rest of the launch is unchanged.
The model cannot reorder the queue or predict the cost of a scheduler
change. Keep the earlier failed simulation and both control builds.

Reviewer independent_wave checked [413a5ed8](https://github.com/davidfowl/wirelab/commit/413a5ed8)
in a separate archive and independently sorted each block's raw
receipts. All 48 comparisons agreed. The one additional full-queue
win was block four of the repeat with a separate reader. In a separate
arithmetic control, also shortening session-to-receipt time by up to
20 µs raised the count from one to three. This last control changes
the fixed-cost assumption and has no measured implementation.

## Would reaching the first write sooner help?

Keep the launch ownership rule and the two-control comparison above.
Start from the same 25 measured launches in each candidate process.
Hold acceptance, client receive entry and every duration outside the
selected interval fixed. Recompute the receipt median after each
change. Shortening a stage cannot move a checked reply before the
reader entered receive. Equality at the spread boundary still loses.

Split session entry to first write at the front handler entry. Compare
removing each interval alone, capping their sum at the faster control
process median, removing both, and removing everything from acceptance
to first write. The last two are upper bounds under the fixed-cost
assumption. A real server still has to read the request, run its
handler and frame the reply. No simulation changes the recorded last
handler, CPU, allocation or tail results.

[Write replay](write.py) uses the front socket's own timestamps.
[variants.py](../../../variants.py) records session just before
`RunAsync` and write immediately before the combined head and body
`WriteAsync`. The [test handler](../../../Listener.cs.in) records
front entry. [The reader](../../../placement.py) timestamps receipt
of the complete checked reply. A write continuation can run after
receipt. Never use its timestamp as a lower bound on receipt.

Each cell counts wins out of 12 blocks across the original series and
the repeat. The two cap columns limit each launch to the faster of its
two shipping process medians for that same interval. Leave faster launches
alone. A zero interval removes its whole measured duration.

| GETs | Reader | Observed | Zero session to handler | Zero handler to write | Cap session to write | Zero session to write | Cap accept to write | Zero accept to write |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Shared | 1 | 3 | 1 | 1 | 4 | 5 | 5 |
| 1 | Separate | 2 | 5 | 4 | 5 | 5 | 6 | 7 |
| 128 | Shared | 3 | 3 | 3 | 3 | 3 | 4 | 4 |
| 128 | Separate | 0 | 1 | 1 | 1 | 1 | 2 | 7 |

**Keep the shipping gate.** With a full queue the candidate took
longer from accept to write in all 24 blocks beyond the control spread.
Even removing everything from session to write changed only one receipt
decision. Capping the whole accept-to-write interval added three wins,
all in the repeat. The two separate-reader wins were blocks 1 and 4.
In block 1 the adjusted median dropped from 336,762 to 235,312 ns against
a strict cutoff of 267,201 ns. There was no such win in the first series.

Reviewer independent_wave sorted the raw rows independently at
[76297fc1](https://github.com/davidfowl/wirelab/commit/76297fc1)
and matched all 48 blocks. These are the original b14a6d11 listener
timings. The measurement sites still match the source at 76297fc1.
There was no live measurement of this newer revision.

Run `python -B -m "$p.write"` and `python -B -m unittest "$p.test_write"`.
[Cost.session](Cost.lean) verifies each per-launch bound, including
the cap as a maximum permitted saving. The [follower model](../model/)
checks publication and stop ordering only. A synthetic 13th launch
changes the strict median verdict by entering receive one nanosecond
earlier. Moving the write continuation alone leaves the decision
unchanged. The next live comparison should time the interval after
write start through checked receipt and separately record when the
reader was runnable. The current records cannot assign this interval
to the server or predict a different schedule.
