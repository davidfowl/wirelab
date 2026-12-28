[Follow the bytes](README.md) / [Resolve ambiguity](DECISIONS.md) / **Read a proof**

# 3 · What does a passing proof mean?

Start with a small claim. **Once the reader has consumed the declared chunk data, it must consume exactly one CRLF and preserve everything after it.**

Take a payload that already ends in CRLF. A test that compares the returned payload will catch a reader that truncates it. It will miss a reader that returns the right payload and consumes part of the next chunk. We need a statement about the bytes left over.

## Read one theorem in plain English

The conclusion of [LineBridge.delimiter](../lean/LineBridge.lean) is

```lean
feed step 0 (feed step 0 (.scan []) x) y = .done [] rest ↔
  x ++ y = 13 :: 10 :: rest
```

Read `x` and `y` as two input buffers. The first can be empty, or it can end halfway through CRLF. The zero is the limit on data allowed before the delimiter. The numbers 13 and 10 are the byte values for CR and LF.

| Part | Meaning |
| --- | --- |
| Left side | The scanner finishes an empty line and leaves exactly `rest`. |
| Right side | Joining the inputs gives CR, LF, then exactly `rest`. |
| `↔` | Each side implies the other. Every success is justified and every matching input succeeds. |

Why prove both directions? A reader that rejects every input satisfies “whenever it succeeds, the delimiter was valid.” It fails the reverse implication on the first valid delimiter.

**The assumption that matters** is where the caller starts. Pass the scanner a position two bytes too early and it may happily consume CRLF inside the payload. The theorem still holds for the bytes it received.

## What connects that claim to code?

The three implementations use different evidence. For this one decision we can compare their results on all 256 byte values in both scanner states. Proving what happens for a whole stream takes another step.

### Native Rattle

The [source contract](../src/rattle/lines/src/lib.rt) describes the action for each byte and state. Here is one clause.

```text
ensures { after ≡ true → octet ≡ 10 → result ≡ 3 }
```

If CR was already seen and LF arrives, return the action for completing a line. Rattle checks the function against **all** the clauses. A changed implementation that accepts the wrong byte after CR [fails the native check](../evidence/native-lines.log).

A small [translator](../verification/grant_contract.py) reads the clauses into Lean. [LineBridge.unique](../lean/LineBridge.lean) proves they determine exactly the action in an independently written classifier. The scanner theorem then applies to **any** step function satisfying those clauses. Lean checks the translated statement. The translation and the native toolchain remain trusted.

### Blood

The [Blood decision](../src/blood/line_table.blood) uses comparisons. The build emits LLVM intermediate representation, the instructions the compiler produces before optimization. A [reader](../verification/blood_ir.py) accepts a restricted instruction layout and extracts the constants from the actual build.

[BloodIR](../lean/BloodIR.lean) compares that decision with the other two and proves that modeled readers agree when given different partitions of the same bytes. Changing the expected byte after CR breaks the proof. An unfamiliar instruction layout stops extraction. That means the checker needs review, with no conclusion yet about the program's behavior.

**Remaining gap.** We trust the reader and the meaning assigned to the recognized instructions. Optimizations, machine code and the full network loop are outside this result. A concrete example of why scope matters is the [upload quota](../evidence/BLOOD-GRANT.md). Changing a separate helper changed behavior while the decision table stayed identical.

### C# on .NET 11

The [C# reader](../src/csharp/Wire.cs) calls a generated lookup. We extract the Release assembly's Common Intermediate Language (CIL) instructions and table. [StrictLineIL](../lean/StrictLineIL.lean) models the lookup, including the index calculation, array access and return. We changed one table cell, rebuilt, and observed both a [failed check](../evidence/line-negative.log) and [changed behavior on the wire](../evidence/line-control.log).

**Remaining gap.** The proof assumes the observed table stays unchanged and the runtime implements the modeled operations correctly. It does not verify the JIT, garbage collector, base class libraries, scheduling or every call site. We can still rule out a wrong lookup under those assumptions. The [205 experiment](DECISIONS.md#can-an-empty-response-still-occupy-five-bytes) shows why we sometimes need to verify the caller too.

## From a single decision to an exchange

Each step adds an obligation. A passing result at one level cannot establish the next one by itself.

| Question | What we check | Where the check stops |
| --- | --- | --- |
| Is the next byte allowed? | [Rattle](../src/rattle/lines/src/lib.rt), [Blood](../lean/BloodIR.lean) and [C#](../lean/StrictLineIL.lean) decisions | Caller supplies the state and byte. |
| Can a read split change the result? | [StrictLine.split and exact](../lean/StrictLine.lean) relate the modeled scanner to a byte grammar. | The real loop must preserve state between reads. |
| Do encoding and decoding agree? | [TrailerBody.complete](../lean/TrailerBody.lean) recovers concatenated application writes, ordered fields and an arbitrary suffix. | The theorem starts with the model's encoder and delimiter-safe fields. It omits arbitrary raw extensions. |
| Can a connection carry another request? | [Reuse.tla](../tla/Reuse.tla) explores a client, proxy and origin exchanging data, a last chunk and trailers. | One bounded exchange with FIFO delivery and stated fairness assumptions. |
| Can a correct helper receive the wrong input? | [A closing 101](CONNECT.md#can-a-connect-setting-change-an-upgrade) exercises the compiled callers, the Rattle contract composition and a second check in the reader. | The proof starts at classified fields. The real reader must produce those values and the transport must honor the decision. |
| Did the running program do it? | [Buffered handlers](../tests/library/boundaries.py) and [streaming fixtures](../tests/models/reuse_model_checks.py) exercise real sockets. | A run observes particular inputs, builds and schedules. |

The [TLA+ model](../tla/README.md#can-the-next-exchange-start) is useful because the three peers can make progress at different times. The origin might finish the payload while the proxy still owes it trailers. TLC explored 227 distinct states in the recorded baseline. A changed rule letting the origin finish at the zero chunk violates the model. We use the event sequence to design a socket test. The state count applies only to this model and its bounds.

## What would make us believe a stronger claim?

A formal proof checks a precise proposition under assumptions. It can check a bad proposition perfectly. We therefore change the code **and** change the requirements, separately.

| Deliberate change | What should catch it? | What can still pass? |
| --- | --- | --- |
| Accept LF in the wrong state | Compiled lookup proof and wire control | Ordinary CRLF examples |
| Remove the rule for waiting on a hint | Lean's comparison with the independent decision | Rattle proof against the weaker clauses |
| Omit the length on an empty 205 | [Native writer clause and Lean reader model](OUTBOUND.md) | The remaining clauses still allow omission |
| Forget Date or Content-Length when counting fields | [Compiled capacity checks and full-section tests](SECTIONS.md#how-many-fields-can-a-handler-return) | A correct body plan with spare header capacity |
| Reverse two Link entries | [Ordered field round trip](RESPONSE-FIELDS.md#try-to-break-the-claim) | Field count, byte budget and the next response boundary |
| Format the right plan with one extra byte of length | [Parse the emitted field in Lean](OUTBOUND.md#from-decimal-digits-to-the-next-response) | Supplying the length directly to the body reader |
| Replace the comma between declared names with a semicolon | [Lean name recovery and all three writer controls](DECLARATIONS.md#change-one-byte) | Selected names, byte limits, delivered fields, content and suffix |
| Reuse the first GET’s trailer offer | [TLC per-request origin selection](RESPONSE-TRAILERS.md#which-request-made-the-offer) | Ordered replies, promise preservation and eventual completion |
| Forget the generated Trailer field when counting slots | [Lean head budget](RESPONSE-TRAILERS.md#what-did-we-prove-about-sending) | Trailer negotiation, individual line widths and the trailer section budget |
| Merge trailers into initial headers | [Section identity in Lean and TLC](RESPONSE-TRAILERS.md) | All values in order, exact content, segmentation and EOF checks |
| Publish after the zero chunk line | [TLC publication invariant and client EOF replay](OUTBOUND.md#when-can-the-client-report-success) | Checking only the final error |
| Skip 205 framing | Earlier status check and exact next response | Empty-content publication check |
| Restart a deadline on every read | [Elapsed-time model and timed socket test](TEARDOWN.md#one-budget-across-many-reads) | Every immediate split of the same request |

Our next question is always which assumption we can replace with another check. The [trust inventory](../evidence/TRUST.md) and [coverage matrix](../docs/COVERAGE.md) track what remains. None of these results measures CVEs prevented or establishes production readiness.

## What does a passing scenario mean?

A proof covers every input of one decision. A [Vigil](../vigil) scenario covers something else: what happens around decisions, when several things wait on each other.

[continue.vigil](../vigil/models/continue.vigil) has a server whose `100 Continue` decision is right for every input. It asks the question after reading the body instead of before. Neither side sends the next byte, and no clause of the decision's contract is false in that run.

| A scenario that passes says | It does not say |
| --- | --- |
| Under every schedule it lists, with the lags, delays and sizes it lists, the outcome is the one it states | Anything about a schedule, a delay or a size it does not list |
| The mistake written beside it, as a `mutant`, is caught | That no other mistake passes |
| The model behaves this way | That any server does. Only marks recorded from a build, checked by `vigil judge`, say that. |

A scenario marked `sample` is run under a fixed set of seeds. That is a test of the model, not a search of it. [What each check shows](../vigil/docs/trust.md#what-does-this-establish) and [how Vigil differs from a contract](../vigil/docs/comparisons.md#how-does-it-compare-with-rattles-proof-language) have the detail.

## What does a Vigil proof mean?

Vigil can also [prove a fact for every input](../vigil/docs/proofs.md#can-it-prove-a-fact-for-every-input) when the fact is of one of two shapes. Over a finite domain it tries every case. For a machine with finitely many states it reaches every state under every input, which covers input of every length. [lines.vigil](../vigil/models/lines.vigil) restates the decision this page began with: one action for each of 256 bytes in both states, and a reader that ends a line exactly where the grammar does.

It is not the Lean theorem. [LineBridge](../lean/LineBridge.lean) holds for every limit and relates the scanner to a grammar over lists. The Vigil proof holds for the limit its file writes and relates two machines. Lean's kernel checks each step, and Vigil's only check on itself is its tests. Neither Vigil proof says anything about a build. The sections above do that for this decision, from Rattle's contract, Blood's emitted instructions and C#'s compiled table.

## Reproduce a result

With Lean 4.19 and Python available, run `python evidence/check-clock.py` from the repository root. It checks the absolute deadline, changes the model to renew on progress, and requires the altered proof to fail. Then run `python evidence/check-clock-bridge.py` to compare the native source clauses with that model. These two commands do not run the native compiler.

The [native checks](../evidence/NATIVE.md#reproduction) require the bootstrapped toolchain. Run `bash evidence/check-joint.sh` in the provisioned workspace. The [joint framing check](../evidence/BLOOD-IR.md#how-we-tied-blood-to-the-proof) rebuilds the decision inputs. The [experiment guide](../docs/guide.md) covers the complete environment.

**[Next · Compare Kestrel, Go, Node and nginx →](../comparison/boundary)**

[Return to the specification](README.md) · [Read the framing rules](FRAMING.md)
