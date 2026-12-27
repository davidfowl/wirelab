# Whose 50 ms did the watcher measure?

[Overlap.tla](Overlap.tla) models the protected cohort in
[the experimental watcher](../overlap.py). Run from the repository root
with the pinned TLC 2.19 jar.

```sh
TLC_JAR=/path/to/tla2tools.jar python3 -B -m bench.blood.drain_clock.model.model
```

Each retirement needs two earlier positive scans and fresh demand at the
decision scan. The watcher accepts one waiter into the vacancy. Its
immediate `is_full && has_queued_peer` poll guards whether the latest two
scans carry forward. **The poll contributes no scan.** Empty polls, empty
scans and outside departures invalidate the pair.

Both required traces start with one waiter, positive scans at 1 and 2,
then a decision and refill at 3. Only the replacement's arrival changes.

| Replacement arrives | Post-refill poll | Scans used for next decision |
| --- | --- | --- |
| After accept, before the poll | Positive | 2, 3, 4 |
| After the poll, before scan 4 | Empty | 4, 5, 6 |

The first replacement inherits scans 2 and 3. Every observation can be
positive while the queue empties between observations. The 50 ms applies
to sampled pressure. It gives no individual waiting-time guarantee.

TLC checked 529 distinct states, including deadlock checking, completion
and service of undisturbed demand. The runner expects both negated trace
checks to fail. It also requires counterexamples for skipping fresh demand,
ignoring the departure generation, retaining notices on an empty scan
and skipping the post-refill demand guard.

**Bounds and assumptions.** Seven scheduled scans, one or two initial
waiters, at most one cancellation, one late arrival into an empty queue
and one outside departure with immediate refill. Owners already qualify
and the move is fixed. Scans within a carried series are at least 25 ms
apart. After a positive poll the next scan waits at least 25 ms from
completion. Ticks index scans, with no elapsed-time assumption across
a reset. Retirement is atomic with the scan. Refill succeeds, and only
the late arrival may intervene before the poll. Weak fairness of the
combined step rules out infinite stuttering before completion. There is
no bound on scheduler delay, socket model or proof of native refinement.
