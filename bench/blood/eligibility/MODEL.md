# What may the earlier timer change?

[Eligible.lean](Eligible.lean) checks the clock arithmetic in
[`next_age`](build.py). For one real idle owner, `ready` equates the
computed threshold with [Blood's `patience`](../../../src/blood/idle.blood)
and [`protected_wait`](../../../tests/server/admission/handover/window/first_accept/retire/refill/qualification/production.py)
together. A move can postdate the sampled clock. It still postpones
eligibility. `bounded` and `accelerated` give a strictly future timer
within 100 ms and the exact condition for shortening it. `earliest`
shows that a shortened timer is the first time satisfying both age and
spacing from the previous positive scan, for an unchanged snapshot.

Use natural-number nanoseconds. Assume monotonic clocks, no overflow
in the native additions and an idle start no later than the sample,
except for the all-ones absent-owner sentinel. The proof does not
choose an owner or predict a wake. For an age trace compare each
`D now since moved first due` with one result from the Lean program.
The following examples print 1050000000, 1100000000 and 1090000000.

```sh
source env.sh
lean -DwarningAsError=true --run bench/blood/eligibility/Eligible.lean \
  1000000000,950000000,0,0 1000000000,18446744073709551615,0,0 \
  1000000000,450000000,650000000,990000000
# Set TLC_JAR to the pinned tla2tools.jar
python -B -m bench.blood.eligibility.model
```

[Eligible.tla](Eligible.tla) follows one full watcher and at most one
retirement. At 1000 ms the oldest idle owner began at 950 with no move
or at 450 with a move at 650. Both qualify at 1050. A previous positive
at 980 defers the look to 1080. Pending confirmation or a live claim
at the negative scan keeps the 1100 fallback. Assume these clear before
the next look. No queue observation happens at the initial scan.

The next look runs on time or 20 ms late. A positive requires a fresh
queue and eligibility check. Confirm 50 ms later with the previous
turn floor already satisfied. One competing event can occur before
either check. A move renews protection, demand can leave, a gate can
close, or the owner can send bytes before the final readiness check in
`give_up`. A failed check ends the prefix. With stable demand and
gates, an unreadable owner and weak fairness of the finite steps,
the turn occurs. This abstracts each check as atomic. It omits races
within checks, repeated contention, accept, refill and response times.
It cannot establish one-second admission.

TLC explored 336 distinct states for each schedule. Both preserve the
gates and progress. The old retry fails the earlier-look check. The
[runner](model.py) also requires failures for ignoring scan spacing,
shortening a fallback, using stale eligibility or demand, skipping
the final read check and reducing grace to 49 ms.
