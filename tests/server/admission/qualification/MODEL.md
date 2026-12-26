# Which balance belongs to a queued request?

The [local admission rule](../../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit)
charges a buffered request once it owns credit. A queued connection
itself owns none. The [aggregate probe](aggregate.py) uses 100 Continue
as evidence of a grant. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
allows that observation. The shared eight-byte cap is local policy.

From the repository root with Lean 4.19.0 and the pinned TLC 2.19 jar,
run the models without starting a server.

```sh
source env.sh
python -m tests.server.admission.qualification.model
```

## One checked schedule

[Lean](Ledger.lean) proves that free bytes plus the sum of live charges
equal the original capacity after any sequence of valid transitions.
A grant needs room and a vacant host in this fixture. Release removes
one live owner. The proof also bounds live charges and constructs the
initial four grants from an empty ledger.

| Barrier | Free bytes | Live owners |
|---|---:|---|
| Both successors queued | 0 | A B C D |
| A stopped and joined | 2 | B C D |
| C aborted, Cq granted | 1 | B Cq D |
| D finished, Dq granted | 0 | B Cq Dq |
| Cq finished | 3 | B Dq |
| Dq finished | 6 | B |
| B finished | 8 | none |

Between release and replacement the free balances are 4 and 3. The
driver need not observe either. [The runner](model.py) asks Lean to
match the stable pairs of free bytes and owner counts to the seven
interior entries in `aggregate.STAGES`. Substituting the intermediate
pair (4, 2) for the stable (1, 3) after C aborted failed that check.

## What if releases overlap?

[TLC](Ledger.tla) starts with the four incumbents and two waiters.
Each terminal refund and each successful grant is atomic. Releases
can occur in any order. A successor needs its serial host and enough
free bytes. The model checks capacity, accounting, exclusive use of
each serial host and eventual recovery in 59 distinct states.

| Controlled change | Result |
|---|---|
| Ignore available credit | Nine bytes live, free becomes −1, violating Bound |
| Same fault without Bound | All remaining checks pass in 64 states, since the signed sum still balances |
| Refund C twice | Four bytes free instead of two, violating Accounting |
| Lose C's refund | Zero bytes free instead of two, violating Accounting |
| Allow a parallel successor | Three bytes fit but its host is occupied, violating Serial |
| Remove weak fairness | Stuttering can prevent recovery |

Weak fairness of Work suffices because each original owner releases
once and each waiter grants then releases at most once. With no live
owners, either all requests finished or a waiting request fits.
The model assumes eventual completion of held work and considers
successful handoffs only. It makes no promise that a real request
will wait for credit. The mapping assumes a correct terminal refund
point and one accepted peer per live charge at the sampled barriers.
The proofs do not check native code, rejection, the final reuse probe,
socket queues, resident memory or time to make progress.
