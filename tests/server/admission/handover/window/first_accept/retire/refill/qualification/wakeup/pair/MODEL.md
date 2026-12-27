# How early can the next observation run?

[Pair.tla](Pair.tla) follows two turns at eight occupied places with
two waiters. Only one owner can retire per turn. Start at the first
positive observation N at 0 ms. Use 0 or 35 ms of extra delay at each
scan and refill, matching the delay choices in the [build](build.py).

* `Confirm` rechecks the gates and demand, then tests readiness as in
  `give_up`. A readable owner keeps its place.
* `Refill` models the accelerated branch of `make_room` after one
  successful replacement with continuing demand. At completion F,
  `following_scan` sets the next due time to max(F, N + 100) and
  records a confirmation floor of F + 100.
* `Look` runs in another watch iteration, even if already due. It
  requires fresh positive demand at N′. `confirm_after` schedules
  the next confirmation no earlier than both N′ + 50 and F + 100.

For example, let confirmation take place at 50 and refill finish at
85. Delay the next observation 35 ms past its due time. The paired
rule observes at 135 and can confirm at 185. The previous rule would
observe at 170 and confirm at 220. With no delays both can confirm at
150. The new schedule cannot remove the minimum separation.

## Reproduce

From the root with the pinned jar in `TLC_JAR` run

```sh
source env.sh
python -B -m tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.pair.model
```

TLC explored 256 distinct states for the pair and 250 for the previous
schedule. Both pass the safety and progress checks. Only the paired
rule schedules the earliest permitted look. The [runner](model.py)
requires the delayed example and detects skipping either confirmation
bound, advancing the look too soon, ignoring lost demand at each of
three decisions and skipping the final readiness test.

Assume a single watcher, no clock wrap, and weak fairness of the finite
steps. With stable demand, valid gates, quiet owners and successful
accepts, both places refill. Demand can disappear and gates can close
between steps. A blocked gate combines vacancy, claim, stop, protected
owner or unknown demand. End this prefix on fallback or service of a
returning owner. Assume the same oldest eligible owner per turn and
collapse the final check and retirement into one step. The model omits
changes within a step, failures during accept and arbitrary scheduler
delay. It gives no one-second response guarantee. Keep the separate
[wake](../MODEL.md) and [demand](../known/) checks.
