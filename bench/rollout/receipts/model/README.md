# Which unanswered POST reached the application?

Clients send POSTs 11 and 12. Neither gets a final reply. A server
reports one effect. Should the client repeat POST 11?

| Client sees | Application records | Repeating 11 could |
| --- | --- | --- |
| No replies | 11 | Apply the effect a second time |
| No replies | 12 | Apply it for the first time |

[Receipts.lean](Receipts.lean) proves that both histories satisfy the
same accounting rules. The client cannot tell them apart from replies
and totals alone. [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.2.2)
advises clients to establish that the operation is idempotent or the original
was never applied before automatically retrying a non-idempotent method.

## What does checking each ID buy?

Use one list of attempted POST IDs, all generations' application records
and one list of complete validated POST replies. For every ID require

```text
reply count ≤ record count ≤ attempt count ≤ 1
```

For arbitrary finite lists, `unanswered` proves that the unanswered IDs
are exactly the recorded IDs without a reply plus the attempts without
a record. Order can differ. Each ID occurs at most once across both
groups. Then `equalTotals` shows when equal numbers of records and
replies rule out an unanswered recorded effect. Remove the per-ID
checks and `wrongId` supplies a counterexample. Recording 11 and
answering 12 still gives one of each.

This inference assumes a unique ID per attempt and complete, accurate
reports from every generation after shutdown. A missing report leaves
the outcome unknown. A receipt means the probe recorded the ID. These
theorems do not verify the collector, process ownership, network delivery,
durability or an application's transaction boundary.

Run from the repository root with Lean 4.19.0.

```sh
source env.sh
lean -DwarningAsError=true bench/rollout/receipts/model/Receipts.lean
```
