# Which refund restores the budget?

[Overlap.tla](Overlap.tla) checks one [Overlap.wave](../measure.py) in
trim mode. Start after the one-byte chunked upload and six full uploads
have received Continue. Each holds one worker and one 4 MiB unit. The
six full refunds and their checked successors can interleave. None can
restore the 32 MiB budget while the tiny upload is pending.

After the six successors, grant the seventh full upload. For each of
the final pair, distinguish reply receipt from refund. The reply can
arrive before the worker returns credit. `Refund` uses the old value of
the [atomic addition](../../refund.patch) and actual decoded length.
`Successor` includes any resulting cleanup before the checked GET.
The model counts a worker through each successor, allowing a spare
worker for every credit probe.

Run from the root with the pinned TLC jar in `TLC_JAR`.

```sh
python -B -m bench.soak.rattle.worker_recovery.room.eight.refund.overlap.model.check
```

TLC explored 40 distinct states per order. Both completed with 1, 7,
6, 7 and 8 units free. Only the last refund restored capacity. A full
body last gave one call and a tiny body last gave zero. The [checker](check.py)
also requires three counterexamples.

* Finish the tiny upload before the new grant. Two refunds restore
  capacity although the cleanup count stays at one. To reach the end
  of this trace the model records the changed pair reading and continues.
  The real driver rejects it.
* Probe after the penultimate reply without waiting for its successor.
  The probe can see six units instead of seven.
* Test the charge in place of decoded length. A tiny final upload now
  triggers cleanup.

Assume successful finite I/O, one refund per grant, no other charges
and weak fairness of the combined step. The 20 uncharged GETs overlap
the batch and finish before the next probe. Their scheduling and the
initial grants are outside this model. It does not bound latency, infer
worker identity or measure allocator effects.
