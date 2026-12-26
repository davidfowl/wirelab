# What does the last refund identify?

[FinalRefund.tla](FinalRefund.tla) checks two workers, two waves and two
units of credit. Each upload reserves one unit. The [diagnostic](../refund.patch)
charges 4 MiB for both full and one-byte chunked bodies. `Full` represents
the decoded length test after collection. The [driver](../../../measure.py)
waits for all grants before sending bodies. [Cohort.wave](../../../../resident/measure.py)
checks replies and same-connection successors before starting another wave.

Each worker has one upload per wave. `Collect` includes successful output.
`Refund` models the single counter's atomic modification order. It saves
the old value from `fetch_add` while returning credit. In either refund
order, only the worker that restored capacity can call `release_kept()`
at its later `Finish`. A successor can complete only after that connection's
cleanup decision. Its worker identity is immaterial.

With the pinned jar in `TLC_JAR`, run from the root.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.refund.model.check
```

TLC explored 85 distinct states for each original passing configuration. It checked
credit conservation, eventual completion and one cleanup per enabled
full wave, zero for tiny bodies or disabled cleanup. The [checker](check.py)
also requires these counterexamples.

Reviewer independent_wave challenged the identity of the worker making
the call. The `first` control chooses the refund whose old balance was
zero. The checker first requires this change to pass `Ledger`, `PerWave`
and progress across 135 distinct states. It then requires `LastOnly` to reject the same change.
At each cleanup, `Finish` checks the caller's saved old value plus the
charge against capacity. A delayed first caller could observe all credit
free after the second refund. Only the saved result identifies its refund.

| Change | Witness |
| --- | --- |
| Select the first refund | One call per full wave passes the count check with the wrong owner. |
| Load available credit separately | Both refunds finish before either load. Both workers call cleanup. |
| Use the grant size in place of decoded length | A one-byte wave triggers cleanup. |
| Allow bodies before all grants | The first refund precedes the second grant. Both refunds restore capacity. |
| Allow a new grant after only one checked successor | The other worker calls cleanup with one unit already reserved again. |

The last trace rules out general idleness at cleanup. The model assumes
finite successful operations and weak fairness of the combined step.
It omits uncharged GETs, worker reassignment between requests, failures,
allocator effects and visibility of separate diagnostic counters. It
checks ordering at this bound. [Lean](../Refund.lean) covers the selection
rule for arbitrary nonempty lists of equal refunds without intervening takes.
