# Can a buffered upload fit and still get refused?

[#156](https://github.com/davidfowl/wirelab/issues/156) checks a local policy under [#4](https://github.com/davidfowl/wirelab/issues/4). When another connection wins a reservation, [TryReserve](../../../../src/csharp/RequestBodyBudget.cs) must reconsider the observed balance. A refusal requires an observed shortage. A byte sum alone cannot tell whether a refusal was justified.

## Reproduce

Run from the repository root using the project tools, .NET SDK 11.0.101, Lean 4.19 and the pinned TLC jar. The [recorded rows](results.jsonl) use server source at e9c11ba. Start with offline replay, then rebuild in disposable directories. The scripts never edit the server checkout. The gate and legacy checks need loopback. This host denied network namespaces, so the gate used ephemeral ports directly.

```sh
source env.sh
pkg=tests.server.admission.budget_retry
dir=tests/server/admission/budget_retry
python -m "$pkg.run" --replay "$dir/results.jsonl"
python -m unittest "$pkg.test_run"
python -m "$pkg.model"
python -m "$pkg.il"
python -m "$pkg.run" --legacy
work=$(mktemp -d)
python -m "$pkg.run" --keep "$work/results.jsonl"
python -m "$pkg.proof" "$work/results.jsonl"
diff -u "$dir/results.jsonl" "$work/results.jsonl"
```

The final comparison includes build hashes. Replay checks consistency within a capture. It cannot authenticate a file or establish how a binary was built. Keep the original capture when comparing revisions.

## Follow the two connections

[The driver](Program.cs) hosts two HTTP/1.1 connections with one budget. Both send POST heads with Expect: 100-continue and wait. Pause A just before it tries to debit two bytes. B reserves three bytes and receives 100. Resume A before B sends its body. The gate records the value used for each comparison and its result. Read the free count before finishing either accepted body.

| Capacity | Free after B | A with retry | Free after A | A with immediate refusal | A with stale debit |
|---:|---:|---:|---:|---:|---:|
| 4 | 1 | 503 | 1 | 503 | 100 |
| 5 | 2 | 100 | 0 | 503 | 100 |
| 6 | 3 | 100 | 1 | 503 | 100 |

Each 100 is followed by the expected body at the handler, a final 200 with body `ok` and EOF. A 503 ends the connection without dispatch. The driver checks these bytes and the date format live. The rows retain decisions, counts and balances.

* Immediate refusal passes all 18 existing body-budget checks and always restores the full capacity. It fails here at exact fit and one byte above fit.
* The stale mutation replaces compare-exchange with an unconditional exchange. Its reported observation is the assumed old value. It erases B's charge at every capacity and returns three extra bytes. At four it also overbooks.
* In the extra five-byte run B takes its snapshot first. Both sample five, B debits three, then A observes two on its first failed comparison. B finishes and returns three before A tries again. A expects two and observes five, loses a second time and finally reserves two on its third attempt. Three remain, then five after A finishes.

## What connects the checks?

[BudgetRetry.tla](BudgetRetry.tla) computes used bytes from ownership independently of the counter. TLC explores two one-shot callers at capacities 4, 5 and 6 with atomic reads, strong compare-exchange and returns. Each continuously enabled caller eventually steps, including returning its charge. The original reaches 31, 51 and 51 distinct states respectively. It passes accounting, justified refusal, at most two losses, deadlock checking and eventual completion with full refund. The model runner requires the corresponding mutant failures and the capacity-four escape. Adding the stronger invariant `OneLoss` at five produces the debit and return schedule above.

[Retry.lean](Retry.lean) allows arbitrary finite lists of observed balances. After the list ends the next scheduled attempt sees an unchanged balance. For nonnegative representable counts, `linearizes` finds a legal decision at some sampled balance and `continuous` proves admission if every sample fits. These are single-call results. The proof runner instantiates the original against all four captured histories. Replacing the retry branch preserves the accounting control and breaks both fitting examples. The theorem `falseRefusal` covers every capacity from five up for this competing debit.

[The IL inspector](il/Program.cs) checks the uninstrumented Release method separately. It resolves the field, volatile read and compare-exchange, checks all 46 instruction bytes including both local variables and branch destinations, and rejects the refusal build at IL_001E. The correspondence to Lean is reviewed manually. The checks assume CLR atomicity, correct JIT execution and valid caller counts and returns. They do not prove whole-server linearizability, bound retries with repeated arrivals, measure RSS or establish a deadline. The tests add blocking gates to private builds, so their timings have no performance meaning.

## Independent replay

Reviewer `replay151` rebuilt 8820fc4 in a separate checkout. All ten rows matched byte for byte, including hashes. Five unit tests, Lean and TLC reproduced. Replay rejected 841 changed wire values and 38 deleted events. Consistently swapping the retry and stale library hashes escaped replay. The separate file comparison above catches that swap when the original is trusted. The IL inspector was added after that review.

At [20d1e5e](https://github.com/davidfowl/wirelab/commit/20d1e5e), reviewer
`review139` independently reproduced the five replay tests, Lean, all ten
TLC outcomes and the IL check. The inspector matched 46 bytes and rejected
immediate refusal at `IL_001E`. It would miss a caller bypassing the method
or a change to `Return`. In a separate integration run, `fixture139`
rebuilt the three variants and matched all ten TCP rows byte for byte,
including both assembly hashes per row.
