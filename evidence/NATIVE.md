# How far does the native verdict reach?

The HTTP program uses Rattle’s Rust dialect for the network code and nine
native Rattle libraries for protocol decisions. For example, a request
with two Transfer-Encoding field lines must remember a previous chunked
coding. Looking only at the last line would allow a repeated chunked
coding to appear to be the first one. The chain rule retains the earlier
state. The framing rule uses the result only after the parser has finished
classifying the fields.

| Native total function | Checked relation in Lean | Changed source rejected by Rattle |
|---|---|---|
| [lines.step](../src/rattle/lines/src/lib.rt) | [Every byte in both states](../lean/LineBridge.lean), [proof output](line-bridge.log) | [Wrong byte after CR and changed DEL boundary](native-lines.log) |
| [upgrade.charge and step](../src/rattle/upgrade/src/lib.rt) | [Count and selection over arbitrary field lists](../lean/NativeUpgrade.lean), assuming state is carried | [Four changes inside the helpers, plus a caller change that passed](../spec/HANDOFF.md#can-a-proved-helper-get-the-wrong-count) |
| [chain.step](../src/rattle/chain/src/lib.rt) | [Arbitrarily many token lists in field order](../lean/ChainBridge.lean), [proof output](chain-bridge.log) | [Forget a duplicate or forget a final chunked coding](native-chain.log) |
| [framing.select](../src/rattle/framing/src/lib.rt) | [All 48 classified inputs](../lean/FramingBridge.lean), [proof output](framing-bridge.log) | [Honor a conflicting length or delimit requests by EOF](native-framing.log) |
| [framing.request_fields](../src/rattle/framing/src/lib.rt) | [Generated field count, compiled C# and line boundary](REQUEST-FIELDS.md) | [Allow 101 fields or waste the last slot](native-framing.log) |
| [grant.step](../src/rattle/grant/src/lib.rt) | [Authorization on finite traces](../lean/GrantBridge.lean), [proof output](grant-bridge.log) | [Late and repeated release](native-grant.log) |
| [reset.publish](../src/rattle/reset/src/lib.rt) | [Decoded 205 content and exact suffix](RESET.md) | [Accept one byte or reject all empty responses](native-reset.log) |
| [clock.remaining](../src/rattle/clock/src/lib.rt) | [Time across any sequence of gaps](../lean/ClockBridge.lean), [proof output](clock-bridge.log) | [Renew the entire budget or admit equality](native-clock.log) |
| [declaration.append](../src/rattle/declaration/src/lib.rt) | [Exact byte append and repeated name recovery](../lean/DeclarationAppend.lean) | Write a semicolon, invert the empty check or omit the name |
| [outbound.source_window](../src/rattle/outbound/src/lib.rt) | [Read exactly a prefix or probe once at the limit](../lean/SourceReadNative.lean) | [Double the probe and omit its obligation](../spec/UPLOAD-SOURCE.md#what-if-the-contract-forgets-a-byte) |
| [outbound.client_reuse](../src/rattle/outbound/src/lib.rt) | [Delivery and reuse](../lean/ClientBoundary.lean) · [translated clauses](../lean/ClientReuseGate.lean) | [Ignore close, accept read-ahead, retire every connection](../spec/CLIENT-EOF.md#which-evidence-supports-each-claim) |
| [outbound.shutdown_action](../src/rattle/outbound/src/lib.rt) | [Preserve exactly live exchanges](../lean/ShutdownDecision.lean) assuming accurate slot and clock inputs | [Immediate abort, ignored expiry and an omitted obligation](../spec/SHUTDOWN.md#what-did-the-native-proof-miss) |
| [outbound.trailers](../src/rattle/outbound/src/lib.rt) | [Negotiation](../lean/TrailerGate.lean) · [declaration and both budgets](../lean/TrailerEnvelope.lean) | [Ignore Connection or allow a length-only plan](../spec/RESPONSE-TRAILERS.md#what-did-we-prove-about-sending) |
| [outbound.field_fits](../src/rattle/outbound/src/lib.rt) | [Serialized line width](../lean/ResponseField.lean) · [ordered fields](../lean/ResponseHead.lean) | [Omit the space or reject a full line](../spec/RESPONSE-FIELDS.md#try-to-break-the-claim) |
| [outbound.capacity](../src/rattle/outbound/src/lib.rt) | [Generated slots and section budget](../lean/ResponseBudget.lean) | [Forget Connection or waste the last slot](../spec/SECTIONS.md#how-many-fields-can-a-handler-return) |
| [outbound.plan](../src/rattle/outbound/src/lib.rt) | [Final response and following bytes](../lean/OutboundIL.lean) | [Send content on HEAD or omit a 205 length](../spec/OUTBOUND.md) |

## What the checks establish

Rattle checks each total function against the clauses on its source.
The [205 reader](../verification/reset_extract.py) handles the reset contract. The [shared translator](../verification/grant_contract.py) and the [response writer translator](../verification/outbound.py) accept comparison and implication clauses and emit a conjunction in Lean. Lean proves facts
about this translation and restricted models of the corresponding C#
Release instructions. It does not import Rattle proof terms. The
translator, numeric encodings, CIL extraction and interpretation, both
toolchains and the runtime remain in the trust boundary.

The [Bazel audit](check-rattle-plan.py) traces six components to the wire
fixture. Each of the outbound and declaration components belongs to the buffered application library.
The audit follows its contract and typed theorem through the library to the
hello, store and handler_checks executables. An unproved build plan must fail this audit. The [build
rules](../src/rattle/BUILD.bazel) exclude the compatibility line, coding
and grant files. The framing wrapper chooses the native implementation
through the contracts feature. A verdict alone cannot tell whether
the caller supplies the right state, preserves every occurrence, or
acts on the result. Socket I/O remains unconfined.

A [one-byte change in the caller](../spec/DECLARATIONS.md#change-one-byte) illustrates the limit. Native Rattle produced a verdict even though the writer put a semicolon between declared names. The trailer decision still satisfied every clause. A separate byte-level check caught the change. [Rebuild the isolated control](../tests/library#native-rattle-separator-control) to repeat it.

## How to read the historical cases

* CVE-2022-35256 and CVE-2025-22871 motivate the exact line rule. The
  modeled scanner accepts precisely admissible content followed by CRLF
  and preserves the remainder. CVE-2025-43859 motivates the zero-content
  version after a payload. Applying the scanner at the wrong offset is
  outside the theorem.
* CVE-2022-32215 motivates preserving order across field occurrences.
  Token grouping assumes that the raw lines have already been interpreted.
  It says nothing about whether a continuation line was normalized first.
* CVE-2022-32213 and CVE-2024-1135 motivate combining the ordered list
  and framing decisions. In the model, a request without Content-Length
  selects chunk framing exactly when chunked occurs once and last.
  A repeated chunked coding gives rejection for every length class.
  The live parser can reject earlier. Decoder support is a separate check.

These are related component properties. The [ledger](CASES.md) records
the remaining gaps. No historical server binary is the subject of a proof.

## Reproduction

From the project root with the pinned toolchains available, run
`source env.sh` and `./verify.sh native`. The native gate compares the
published program with its verdict, then runs the live tests. Use
`python evidence/check-rattle-plan.py --control` to check the separate
unproved build plan. After building, the following commands isolate
the native proof changes and the Lean comparison.

```sh
python evidence/check-native-grant.py
python evidence/check-native-grant.py --lines
python evidence/check-native-grant.py --chain
python evidence/check-native-grant.py --upgrade
python evidence/check-native-grant.py --framing
python evidence/check-native-grant.py --reset
python evidence/check-native-grant.py --clock
python evidence/check-native-grant.py --outbound
python evidence/check-shutdown-action.py
python evidence/check-client-boundary.py
python evidence/check-native-grant.py --declaration
python evidence/check-outbound.py
python evidence/check-clock-bridge.py
bash verification/prove.sh
python evidence/case_index.py --check
```

## First native run

The [first build](native-contracted.log) linked the upload contract.
Its [hashes](native-first.sha256) identify that earlier revision. The
[first run](native-first.log) stopped when an isolated range fixture
omitted the native library. After fixing fixture packaging, the
[resumed run](native-resume.log) repeated the range fixture and continued
through the final trailer checks. It exited successfully. This interrupted
run predates the three additional contracts. The listener and client in
those logs used the native wire program, including the earlier generated
tables for lines, codings and framing.

## Four native contracts

The [policy run](four-policy.log) records matching SHA-256 digests for
the program and its verdict and compares all 48 decisions with Lean,
C# and Blood. The [focused suite](four-focused.log) exercised the four
library build with earlier C# and Blood peers, including 528 exact tail
comparisons per target. A [listener run](native-transfers.log) covered
697 coding cases in Rattle. The [cross-language proof](BLOOD-IR.md)
explains why field regrouping preserves the framing decision.

## Repeating the direct builds

Run these commands from the project root after toolchain setup.

```sh
source env.sh
python evidence/check-blood-repeat.py
python evidence/check-dotnet-repeat.py
```

The Blood script uses fresh project stores. Passing `--install` also
publishes the matching executable to `src/blood/wire`. The .NET 11
project maps absolute source paths for deterministic debug information.
Both checks use one host. See [the build notes](../docs/JOURNAL.md#49--can-we-repeat-the-build-in-another-directory).

The [earlier native run](four-interrupted.log) stopped during a negative
control when Bazel external paths changed under a concurrent build.
The control now resolves those paths before invocation. The
[four isolated checks](absolute-proofs.log) and [resumed suite](phase-resume.log)
are separate runs. The resumed suite used the earlier table-based Blood
listener and predates the path mapping and TLA+ gates. Its results do
not certify a single build of the current sources.

### Rebuilding the native Rattle application

After the native Bazel build, run the following from the project root
when there is no concurrent Bazel activity.

```sh
source env.sh
python -u evidence/check-rattle-repeat.py
```

The [earlier replay](rattle-repeat.log) extracted the then-current Bazel application
action graph and rebuilt all four local libraries and the wire program
in two separate empty directories. The compiler ran with two threads
for proof stages. Both verdict files matched the Bazel executable
byte for byte. The two programs returned all 48 decisions expected by
Lean. The script uses the same compiler, logic, external dependencies,
host and checked standard library in each run. This leaves reproducibility
of those dependencies and portability to other hosts open.

## Server request completion

The [handler](../src/rattle/src/lib.rs) calls the [outbound decision](../src/rattle/outbound/src/lib.rt) after checking for a read error. The native theorem requires closure on incomplete input and preserves eligibility on a completed request without another close reason. The [mutations](check-native-grant.py) include always closing under both the full and weakened contracts. [Lean checks the clauses](../lean/RequestEndNative.lean) independently. Neither check establishes that [the reader](../src/rattle/src/request_body.rs) computes completion correctly. [Replay the proof and socket checks](../spec/REQUEST-END.md#reproduce).
