# How many callbacks can Rattle run after a 100?

With two slots and a 100 Continue already sent, the first 103 can run
its callback after a successful write and flush. A second offer must
stop before writing. Without the 100, both callbacks can run. Even a
hint suppressed for HTTP/1.0 spends a slot under the
[local policy](../../../../spec/EARLY-HINTS.md). The slot limit is a
server choice. [RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2)
governs informational responses and [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2)
keeps them with the outstanding request.

Run from the repository root with Python and Lean 4.19.0.

```sh
source env.sh
python -m tests.server.hints.rattle_model.run
```

## What Lean proves

[Loop.lean](Loop.lean) describes a finite list of offers and outcomes.
The specification starts at zero or one spent slot and stops when the
count reaches the cap. The projection starts with the slots left and
decrements before handling a hint. Both record attempted writes, flushes,
callback entries and the reason the loop stopped.

* `HintLoop.checked` proves equality of the complete decision traces by
  induction. The balance at each step is remaining = cap − spent.
* `HintLoop.callbackBound` independently bounds the number of callbacks
  by cap minus the grant. This proof uses the projection alone.
* `HintLoop.finalAloneMissesFlush` shows a successful one-hint exchange
  where omitting the flush leaves the same terminal decision. Comparing
  only that decision misses the change.

A refusal means the server attempts a closing 500 under its existing
budget. That write can fail. A failed hint write or flush ends the
trace before a callback, regardless of the bytes the peer received.
After a callback, cancellation takes precedence over expiry. A proposed
switch after hints is refused. With no hints the ordinary switch
validator still has to decide.

## Does a paused upload spend a second slot?

No. With `Expect: 100-continue` and a positive length or chunked framing,
the first worker grants the upload. A later worker can finish reading
it. The later worker skips the grant but still counts it against the
same request. At a limit of one, it must refuse even the first hint.

`HintLoop.uploadBudget` relates the number of successful grants across
any finite number of resumes to the debit reconstructed from the head.
For a validated cap, grants plus callbacks fit the cap. The proof assumes
one first visit, the same parsed head on every resume, and successful
completion of any grant before a subsequent visit or the hint loop.

`HintLoop.resumeWitness` checks a chunked upload resumed once, with a
limit of one. Removing the first-visit guard produces two grants even
though the loop still refuses the hint. Forgetting the debit allows a
callback. Lean checks all four combinations of those two source edits.

## How the check uses source

[projection.py](projection.py) recognizes six exact decisions in
[the server loop](../../../../src/rattle/src/lib.rs#L1282-L1322).
Both lookup and mutation stay between the loop boundaries. The same
expiry expression also occurs in a different writer. The checker reverses
only the listed alternatives and checks a digest of the entire resulting
block, including comments and whitespace. Review source changes against
the Lean branches before updating the digest. Edits outside this block
can change behavior without changing the digest.

[run.py](run.py) binds the extracted record to the rules used by the
proof and checks all 64 combinations of the six source edits in memory.
Each row below gives a one-slot witness for the corresponding single edit.
Every nonempty combination disagrees on at least one witness. An unlisted
change to the tunnel guard must fail extraction.

| Omitted decision | Input | Expected observation |
|---|---|---|
| Charge a grant | 100 then a hint | Refuse before writing |
| Spend a slot | Two offers | Refuse the second |
| Suppress a legacy hint | HTTP/1.0, invalid metadata | Callback without validation or I/O |
| Flush | Successful write, failed flush | Stop before callback |
| Check cancellation | Canceled and expired | Cancellation wins |
| Check expiry | Expired only | Stop before final response |

## Trust boundary

The mapping from source to Lean is manual. The digest detects drift
inside the selected text. The experiment neither builds altered binaries
nor verifies native code. It assumes validated limits of 1 to 16, correct
replay of a paused upload, normal callback returns, and faithful
metadata, transport, worker and clock observations. Natural subtraction
saturates in Lean. The initial grant cannot exceed the validated limit.
The model abstracts a partial or late write as failure and omits elapsed
time, the final serializer, queue reuse and progress of blocking calls.

At [475f84f9](https://github.com/davidfowl/wirelab/commit/475f84f9),
reviewer `root` reproduced the Lean checks. A controlled source edit
discarding the saved upload before the session loop produced identical
checks. This shows why replay is an assumption. The projection cannot
establish that a later worker actually receives the saved request.

## Can the initial subtraction wrap?

For the local server policy a validated limit must be between 1 and
16. The preceding 100 uses either zero slots or one. The grant plus
callback count must fit the configured limit, including when that limit
is one. Natural subtraction alone would conceal an invalid zero limit.
The 100 sender and the loop must also agree about whether a grant was
sent. The earlier loop-only check at c887b1f accepted changes to the
maximum, lower bound, constructor validation and earlier grant condition.

The runner checks three exact fragments for the limit and constructor.
It separately recognizes the [100 guard and write](../../../../src/rattle/src/lib.rs#L1192-L1196)
before the loop. Only the controlled edit may omit the first-visit guard.
This detects changes to those fragments only. It does not
prove constructor reachability, lack of alternate entry points, identity
of the request between reads, or that surrounding code uses the results.
Reviewer `review139` confirmed that resetting the final write budget in
the output helper leaves the loop proof unchanged. The separate
[compatibility controls](../../../../evidence/check-rattle-hints.py)
exercise that change.
