# What can one inline accept change?

[Refill.tla](Refill.tla) follows one turn of the [temporary watcher](../build.py).
Run with the pinned TLC 2.19 jar from the repository root.

```sh
TLC_JAR=/path/to/tla2tools.jar python -B -m bench.blood.drain_refill.model.model
```

* Check each reason to bypass the attempt separately. Only the watch
  can reserve this vacancy. Once the guard is false, another worker
  cannot become the watchdog owner during this same turn.
* A successful accept installs one new deadline. No peer, rejection,
  accept error and failed poll registration each restore the place.
  Only an accept error sets a new retry time here.
* Refresh the table deadline and clock. Inline work grants nothing.
  The ordinary rule then considers occupancy and the prior publication.
  Skip the poll only after a successful fill with a grant, a still-full
  table, no ordinary entries above the held prefix, no poll events,
  and no stop, retirement or handback.

TLC checked 340 distinct states. It reached a direct pop. Early retry,
losing the place, granting before the ordinary decision and bypassing
a poll with events all broke their respective checks.

**Can stale clocks matter?** A new guest arrives at 2 ms with a
configured 4 ms header timeout. The watch resumes at 3 ms. Suppose
the previous table deadline was 20 ms and a *different* place is
still awaiting publication. With no grant, the new table deadline of
6 ms controls the requested wake. Keeping the old deadline instead
permits a wake at the group cutoff of 12 ms. Keeping the old clock
of 1 ms can also delay the wake. TLC requires both failures. Immediate
dispatch after filling the predecessor's own place can mask the bug.

The short timeout exercises a permitted configuration. The default
header timeout is 10 s. Assume one isolated turn, a live group through
the attempt, no other earlier timer and no additional work between the
last clock sample and poll. A visible active drain is outside this
case. A competing departure can leave another vacancy. The model
checks a single post-attempt blocker at a time. Weak fairness excludes
infinite stuttering. Completion means choosing a poll or dispatch,
with no claim about actual kernel wake time, reuse or response progress.
