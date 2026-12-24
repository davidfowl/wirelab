# Does changing the field layout change the answer?

Imagine a request with two Transfer-Encoding lines. Each contains
`chunked`. Combining those lines in order should still give two occurrences.
[RFC 9110 §5.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.2)
describes combining field lines. [RFC 9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1)
forbids applying chunked twice. Rejecting such a request and closing the
connection is our receiver policy.

## A shared statement

[BloodIR.regroup](../lean/BloodIR.lean) takes three lists of field lines.
The partitions can differ. Their flattened, classified tokens must agree
in order. For any Content-Length category and any proposed request framing
result, all three relations agree.

* Rattle supplies the contracts of [chain.step](../src/rattle/chain/src/lib.rt)
  and [framing.select](../src/rattle/framing/src/lib.rt). The proof quantifies
  over every transition function satisfying the extracted clauses.
* The Blood relation reads constants extracted from pre-optimization LLVM IR.
* The C# relation runs the restricted [coding](../lean/CodingIL.lean)
  and [selector](../lean/Selector.lean) semantics on extracted .NET data.

[The independent specification](../lean/Codings.lean) counts occurrences and
examines the last token. The incremental implementation keeps five states.
`duplicate` shows that two or more occurrences force rejection in all
three relations. `orderMatters` checks the counterexample to a stronger
claim. An extension followed by chunked has a chunked boundary. Reversing
them requires rejection. A known boundary alone says nothing about support
for decoding the extension. Our listeners send 501 for the former and 400
for the latter, with no Content-Length field in the request.

## How we tied Blood to the proof

Run `source env.sh` and `bash verification/prove.sh` from the project root.
The [test driver](check-blood-ir.py) emits fresh IR and runs the
[reader](../verification/blood_ir.py). Each accepted function must match a
complete [instruction template](../verification/ir), including indexing,
bounds checks and returns. The reader checks both copies of the framing
selector. It extracts 48 framing entries, 10 coding transitions and the
five unsigned constants used by the line branches. The
[previous version](combined-table.log) extracted all 512 line table entries. The [initial run](blood-ir.log) linked the inspected
46 shards and checked the executable's 48 framing results against Lean.
[The extended proof](combined-proof.log) adds regrouping and order.

Changing the fixed-length result, duplicate transition and required octet after CR
broke the corresponding Lean checks. Changing the stride
failed template recognition before Lean ran.

[The optimized replay](fast-line.log) checks every byte and both scanner
states by reduction against the Lean classifier. It also checks the
[complete field section](../spec/SECTIONS.md#from-line-decisions-to-a-complete-field-section).
Run `bash evidence/check-joint.sh` for a fresh C# build and extracted
contracts in a clean Lean directory. Run `./verify.sh native` to check
the Rattle compiler verdict too.

The template reader, its interpretation, the Rattle contract translator
and .NET extraction are trusted. The theorem starts after tokenization.
Compiler optimizations, ABI, enum assignments in callers, actual socket
loops and connection shutdown remain separate obligations. TCP can
coalesce writes, so [sender cuts](../tests/framing/regroup_checks.py) complement the
proof without establishing every possible read schedule.

## What if CR and LF arrive in different reads?

[BloodIR.sameState and exactBoundary](../lean/BloodIR.lean) let the three
line scanners receive different lists of reads. Flattening must give
the same bytes in each case. With the same initial state and line cap,
all three modeled executions end in the same state, including failure or
an incomplete line. From an empty scanner, successful completion is
equivalent to the independent grammar with exactly the claimed content
and remaining bytes. This covers the line step functions inside the
model. Each network loop still needs to supply the right bytes, handle
EOF and carry the scanner state across refills.

The [split test](check-line-split.py) deliberately forgets a pending CR
on refill. Lean checks a concrete counterexample by reduction in addition
to requiring the general proofs to fail.

## When the compiler changes its mind

After adding staged shutdown the compiler emitted the coding step with
internal linkage. The first reader required a hidden definition and
stopped. Its replacement accepts an internal definition only if it
occurs once and no other module references the symbol. It checks the
same complete body template. [Two controls](ir-linkage.log) introduce
a duplicate definition and an external reference. Both must fail.
