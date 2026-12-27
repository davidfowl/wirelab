# Does one waiting client ever displace two peers?

From the repository root, run both checks with TLC 2.19.

```sh
bash tests/server/admission/handover/window/watch/batch/traffic/model/check.sh "${TLC_JAR:-../scratch/tla2tools.jar}"
```

[Churn.tla](Churn.tla) starts full with four slots. It interleaves
0–2 arrivals A and 0–A voluntary departures D. Departures and silent
retirements affect disjoint original occupants. New arrivals stay.
Each retirement requires a waiting arrival and a full room. Extra
refills start only after the wave and all voluntary departures finish.

TLC explored 83 distinct states from six initial states, depth 11.
Retirements stayed within A and at most one ahead of admissions.
At full restoration, retirements equal A − D plus extra refills.
Weak fairness for offers, departures and watcher work ensures each
continuously enabled action eventually runs. Under that assumption,
every wave reached full restoration without deadlock.

**Counterexample.** With the same bounds, allow a second retirement
without rechecking occupancy. For A = 1 and D = 0, one arrival queues.
The watcher retires two peers before admitting anyone. The same queue
entry justified both decisions. The script requires this control to
violate `Bound`.

[Lean](../Churn.lean) checks the counting argument at 512 slots.
TLC checks finite progress with immediate eligibility and successful
operations. Neither establishes handler progress, poll accuracy, timing,
or that the native watcher implements the transitions.
