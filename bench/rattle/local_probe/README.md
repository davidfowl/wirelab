# Should the next home check depend on the previous owner?

In the [#375 diagnostic](../ready_probe/) an immediate home check
found work on 646 of 656 attempts after local service and none
of 725 after a neighboring visit under concentrated demand.
For a fresh comparison change just [one condition](local.patch).
Only an owner-validated **local** guest take earns one zero-time
home check. After a neighboring take return to the two-set poll,
with home first if both are ready. An empty check spends the
opportunity. Count neither kind of check as a spare.

Expect fewer empty checks, especially on the worker lending a hand
to a busy neighbor. Measure whether that translates to CPU per GET
and rate for both concentrated and spread demand. Keep the 1,000
warm peers and the same 100 active for twenty waves. Preserve the
eight-worker limit, 1,024 slots, owner registration, deadlines and
[guarded admission](../../scale/rattle_claim_expiry/) checks. No
shipping code changes.
