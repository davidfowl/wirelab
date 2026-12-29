# The six cells stayed the same. The answer changed.

A client that has already received sixteen hints sees its first 100.
Our policy stops without sending. Raising the limit to seventeen leaves
the six cells and even the entire emitted Blood gate function unchanged.
The gate calls a separate function for that limit. Its caller can now
authorize sending on the seventeenth response.

[Raw record](blood-grant.log) · [Reader](../verification/blood_grant.py) ·
[Proof](../lean/BloodGrant.lean) · [Controls](check-blood-grant.py)

## What crossed the language boundary

The reader matches complete bodies for [gate](../verification/ir/gate.template)
and [upload_limit](../verification/ir/upload_limit.template) from a fresh Blood
build before LLVM optimization. It checks the callee symbol against the
definition, linkage, copies, branch directions, row selection and address
calculation. It extracts the quota, three status thresholds and six cells.
The checks assume the compiler's emitted LLVM dialect and naming conventions.
They do not constitute a general LLVM parser or validate module attributes.

Lean proves that both possible rows plus the selected column fit the six
cells without unsigned addition overflow. For any inputs represented by
the modeled machines, the Blood decision agrees with the restricted
[C# instruction model](../lean/BudgetGateIL.lean). For parsed statuses
of at least 100, an action satisfies the extracted [Rattle contract](../src/rattle/grant/src/lib.rt)
if and only if the Blood decision returns it. Use the intersection of the
platforms' representable ranges when applying the mathematical statement.

Across arbitrary finite status lists the modeled driver authorizes at most
once. It authorizes exactly when the first non-hint among the first sixteen
responses is 100. This uses an independent list predicate from
[Expect](../lean/Expect.lean). A trace satisfying the Rattle clauses yields
the same authorization count in both driver models.

## What the controls establish

| Change in a separate Blood build | Concrete input | Changed decision | Required decision |
|---|---|---|---|
| Quota 17 | Pending, 100 after 16 hints | Send | Stop |
| Hint interval starts at 101 | Pending, first status 101 | Wait | Stop |
| Second row grants again | Already sent, second 100 | Send | Wait |

Each change breaks the general decision theorem. Lean then checks a witness
using the changed extraction, the original C# decision and both positive
and negative assertions about the Rattle clauses. Two edits to emitted IR
redirect the quota call or change the index arithmetic. The reader rejects
those before any semantic proof. Run `source env.sh` and
`bash verification/prove.sh` from the project root to repeat the checks.

These are decision-level controls. A duplicate grant in a decision table
does not imply a duplicate send in the running client. Blood's post-grant
loop only tests for stop. The separate [live quota control](grant.log)
observes actual bytes. Parsing, count maintenance, task scheduling, compiled
callers, the LLVM optimizer and runtime remain assumptions. See the
[streaming cases](STREAMING-REFUSAL.md) for what happens after a grant.

## Does the caller preserve the count?

Sixteen consecutive 1xx replies are permitted by this client's policy,
including the 100 itself. Split the history into fifteen hints, a grant,
one more hint and a final 200. The last hint is number seventeen.
A correct gate still accepts it when the caller resets the count.

[GrantPhases.both](../lean/GrantPhases.lean) models the two loops for
a nonempty POST. It proves that the pending loop starting at zero reaches
the 200 body reader exactly when the leading run of 100 and 102–199
statuses has at most sixteen members, contains a 100, and ends immediately
before a 200. A 101 ends that run. The second loop uses the count from
the first and no longer needs a 100. This theorem covers arbitrary finite
lists of classified statuses. Entering the body reader still leaves the
response framing, payload and writer completion obligations open.

The [socket control](check-grant-count.py) changes a single argument at
the transition to the second loop. The gate source stays byte-identical.
All three original clients accepted 16 and rejected 17 with grants at
positions 1, 8 and 16 on both upload paths. The changed Blood caller
accepted both counts in all six pairs. The [record](grant-count.log)
shows 36 original and 12 changed exchanges. Reproduce after building
with `RATTLE_EXE=src/rattle/bazel-bin/wire python evidence/check-grant-count.py`.

[The operand reader](../verification/blood_count.py) recognizes the [selected
instructions](../verification/ir/count.template) that increment and save the
count, supply the fifth explicit argument of upload_reply and initialize
the next loop. The generated CountBytes module distinguishes the saved
operand from literal zero. The same decision proofs pass after rebuilding
the changed caller, but the two-loop theorem fails. This projection
assumes the normal control path, correct status and loop index, and
absence of unexpected memory effects. It does not verify all branches,
the optimizer, task scheduling or the native instruction stream.

The current Blood build shifted the register numbers in both upload loops by one at the gate calls. Our old projection stopped before producing a result. The current projection includes the status loads and the deadline load alongside the count. The [controls](check-blood-grant.py) swap the status and count on both sides of the grant and swap the count with the deadline in the projected call. All three arguments have the same integer type. The reader must reject each swap. The separate compiled zero control still has to reach Lean. Another compiler layout change requires reviewing the projection again.

## Which copy of the limit did we check?

In an [earlier cached build](https://github.com/davidfowl/wirelab/blob/7d7095bb/evidence/grant-cached.log), Blood emitted both a primary
definition and an inline copy of the upload limit. The inline copy omits
two LLVM progress attributes. The reader takes the value from the unique
primary definition and checks the full body of every copy against it.
Changing just one copy from 16 to 17 fails extraction. Changing both
consistently makes it through extraction and fails the Lean contract.
The [latest record](grant-cached.log) has one copy of each function and the same results.

The [case index](case-index.json) uses the new proof run for this decision.
The [original run](source-end-proof.log) and [its inputs](source-end.inputs)
remain available. Both runs assume the compiler respects the extracted
definitions.
