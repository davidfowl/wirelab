# Implementation verification

Start with [prove.sh](prove.sh). Run `bash verification/prove.sh` at the repository root in the [provisioned workspace](../docs/guide.md#toolchains).

The [inspector](inspect) reads .NET method bodies. The Python extractors check instruction patterns and export selected inputs to [Lean](../lean). [Blood IR templates](ir) describe supported LLVM fragments. [grant_contract.py](grant_contract.py) translates selected Rattle clauses.

For [CONNECT and Upgrade](../spec/HANDOFF.md#what-did-841-handoff-tests-miss), run `python evidence/check-blood-handoff.py` and `python evidence/check-handoff-gate.py`. The [Blood extractor](blood_handoff.py) checks the helper's instruction template and the immediate caller in both transport specializations. Lean checks the extracted constants and the native Rattle postconditions against [one classified-input rule](../lean/HandoffDecision.lean). The [portable adapter](../conformance/HandoffAdapter.lean) lets another implementation supply its own rule.

For [server handoff](../spec/HANDOFF.md#when-may-a-server-publish-the-channel), build the [Release assemblies](../tests/library#public-server-handoff) and run `python evidence/check-server-handoff.py`. [Lean](../lean/ServerHandoffIL.lean) interprets the eligibility helper. The [observer](../conformance/server_handoff.py) separately checks callback timing and bytes delivered.

For [client reuse](../spec/CLIENT-EOF.md#when-798-passing-tests-miss-one-byte), build the Release inspector and library checks and run `python evidence/check-client-boundary.py`. The [extractor](client_reuse.py) follows the count through each immediate C# and Blood call. The [decision proof](../lean/ClientReuseGate.lean) covers CIL, matched LLVM IR and native clauses. Changing the caller alone leaves the helper proof intact. Replay the [controlled read widths](../conformance#control-the-last-read) to observe the difference.

For [waiting for 100 Continue](../evidence/EXPECT.md#waiting-in-the-public-clients) and stopping an active upload, run `python evidence/check-upload-decision.py` after building the Release library checks. The script compares the translated Rattle clauses, selected CIL methods and matched Blood IR to independent Lean decisions and requires each of six altered inputs to fail its own theorem.

For [streaming response lengths](../spec/OUTBOUND.md#can-a-failed-writer-recover), run `python evidence/check-stream-length.py`. It checks the .NET debit method, the native Rattle fit clauses and the unsigned Blood IR comparison. A separate [event theorem](../lean/StreamCommit.lean) describes failure and completion for any adapter that meets the budget rule.

For [buffered lines](../evidence/LINES.md#can-the-c-reader-skip-the-byte-loop), run `python evidence/check-buffered-line.py`. The [extractor](buffered_line.py) reads the compiled limit check and the [inspector](inspect/BufferedLine.cs) measures the live search set.

For [buffered responses](../spec/OUTBOUND.md), run `python evidence/check-outbound.py`. The [extractor](outbound.py) translates native clauses for the body plan, field capacity, line width and trailer selection, checks the Blood helpers against their LLVM templates and exports the .NET method bytes. Lean checks [plan agreement](../lean/OutboundIL.lean), [line width](../lean/ResponseField.lean) and [ordered fields through the next response](../lean/ResponseHead.lean). The command checks a weakened contract, changes each of the four compiled decisions in CIL and Blood IR, then checks model changes to decimal rendering, field order and the cost of announcing trailers. [TrailerGate](../lean/TrailerGate.lean) relates the selected plan to the status and offer. [TrailerEnvelope](../lean/TrailerEnvelope.lean) covers the modeled declaration, section budgets and unread suffix.

The [declaration walkthrough](../spec/DECLARATIONS.md) links a new byte-level proof to the live test alphabet and [isolated writer mutations](../evidence/check-trailer-separator.py), including a [native Rattle control](../tests/library#native-rattle-separator-control). These checks expose a separator error that preserves the byte count and body round trip.

The [evidence guide](../evidence) describes the checks, deliberate mutations and assumptions. The executable HTTP implementations are in [src](../src).
