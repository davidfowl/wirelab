# Implementation verification

Start with [prove.sh](prove.sh). Run `bash verification/prove.sh` at the repository root in the [provisioned workspace](../docs/guide.md#toolchains).

The [inspector](inspect) reads .NET method bodies. The server and client are compiled with [runtime async](../bench/csharp/runtime_async), so an async method holds its own instructions, and each await is one call to `AsyncHelpers.Await`. [body.py](body.py) matches those instructions and names locals from the PDB. A name only selects a slot. Lean checks the bytes. **We assume the runtime keeps its contract at that call:** the code after it runs once, when the operand has completed, locals survive, and exceptions and cancellation surface there. [We test that](runtime_await) on the pinned runtime, for each kind of await the library uses. A test is not a proof. A few [fixture-only methods](../src/csharp/FixtureAsync.cs) keep generated state machines, and their extractors still read those. The Python extractors check instruction patterns and export selected inputs to [Lean](../lean). [Blood IR templates](ir) describe supported LLVM fragments. [grant_contract.py](grant_contract.py) translates selected Rattle clauses.

## Does the C# chunk parser consume the right bytes?

Start with [the split between the hexadecimal size and the extension](../spec/EXTENSIONS.md#where-does-the-size-stop).
`prove.sh` extracts the Release instructions, compares the library and
executable, checks the Lean proof and recompiles with a decimal parser.
Run `python evidence/check-chunk-caller.py` afterwards for the compiled
end-column and lookup controls. Run just `dotnet run --project verification/chunk -c Release`
to check the runtime assumption about overflow and consumed lengths.

## Additional checks

Run `python evidence/check-connect.py` after building the Release inspector and C# library checks. It [compares the two destination operands](../spec/CONNECT.md), rebuilds a changed Host call, and shows which wire checks distinguish it. The extractor assumes the pinned compiler layout.

For [CONNECT and Upgrade](../spec/HANDOFF.md#what-did-841-handoff-tests-miss), run `python evidence/check-blood-handoff.py` and `python evidence/check-handoff-gate.py`. The [Blood extractor](blood_handoff.py) checks the helper's instruction template and the immediate caller in three transport specializations. Lean checks the extracted constants and the native Rattle postconditions against [one classified-input rule](../lean/HandoffDecision.lean). The [portable adapter](../conformance/HandoffAdapter.lean) lets another implementation supply its own rule.

Run `python evidence/check-switch-deadline.py` for the [deadline experiment](../spec/SWITCH-FAILURE.md). The [extractor](blood_switch_clock.py) reads the unsigned comparison from all three specializations. [Lean](../lean/BloodSwitchClock.lean) checks equality and expiry. The caller still has to provide a monotonic time and the original deadline.

Run `python evidence/check-blood-server.py` to [replay the offer experiment](../spec/HANDOFF.md#can-a-server-select-an-unoffered-protocol). The [decoder](blood_server.py) checks the entry stores, restricts byte slots and matches each complete block in the pre-optimization helper. It also checks the [immediate caller](ir/classify_switch_call.template). [Lean](../lean/BloodServerIR.lean) starts with eight initialized slots and executes up to 64 blocks. The proof requires a defined result on every input. A missing label, uninitialized read or exhausted step budget cannot count as a refusal. This decoder is specific to the pinned compiler. New libraries can reuse the [server predicate](../lean/ServerHandoff.lean) and [portable observer](../conformance/server_handoff.py) independently.

The same server experiment also checks the [Upgrade quota](../spec/HANDOFF.md#can-a-line-break-change-the-decision). The [extractor](upgrade_quota.py) checks the empty-member branch and exception region, identifies writes to the counter and exports the field-entry bytes, the update block and the protocol lookup. [Lean](../lean/UpgradeQuotaIL.lean) checks the recognized byte patterns. The compiled model counts empty members used while the portable reader counts slots left. Their relation is proved from a fresh 16-slot budget over arbitrary sequences of field values. Token recognition and routing through the surrounding loop remain assumptions.

For [server handoff](../spec/HANDOFF.md#when-may-a-server-publish-the-channel), build the [Release assemblies](../tests/library#public-server-handoff) and run `python evidence/check-server-handoff.py`. [Lean](../lean/ServerHandoffIL.lean) interprets the eligibility helper. The [observer](../conformance/server_handoff.py) separately checks callback timing and bytes delivered. [Rattle and Lean](../spec/HANDOFF.md#which-decisions-can-a-new-server-test-on-the-wire) check the native postconditions, including a control that drops the requirement to reject a mismatched CONNECT Host. Run `python evidence/check-rattle-borrow.py` after the native build to compile the public example and test a callback that tries to retain the channel.

For [terminal client ownership](../spec/RETIREMENT.md), run `python evidence/check-retirement.py` after building the Release inspector and library checks. It extracts state operands from the Exchange and CompareExchange branches and checks the cancellation sample. Lean checks their interpretation against a first eligible owner rule. Three changed builds distinguish losing the claim, ignoring cancellation and losing the original exception.

For [client reuse](../spec/CLIENT-EOF.md#when-798-passing-tests-miss-one-byte), build the Release inspector and library checks and run `python evidence/check-client-boundary.py`. The [extractor](client_reuse.py) follows the count through each immediate C# and Blood call. The [decision proof](../lean/ClientReuseGate.lean) covers CIL, matched LLVM IR and native clauses. Changing the caller alone leaves the helper proof intact. Replay the [controlled read widths](../conformance#control-the-last-read) to observe the difference.

For [waiting for 100 Continue](../evidence/EXPECT.md#waiting-in-the-public-clients) and stopping an active upload, run `python evidence/check-upload-decision.py` after building the Release library checks. The script compares the translated Rattle clauses, selected CIL methods and matched Blood IR to independent Lean decisions and requires each of six altered inputs to fail its own theorem.

For [streaming response lengths](../spec/OUTBOUND.md#can-a-failed-writer-recover), run `python evidence/check-stream-length.py`. It checks the .NET debit method, the native Rattle fit clauses and the unsigned Blood IR comparison. A separate [event theorem](../lean/StreamCommit.lean) describes failure and completion for any adapter that meets the budget rule.

For [buffered lines](../evidence/LINES.md#can-the-c-reader-skip-the-byte-loop), run `python evidence/check-buffered-line.py`. The [extractor](buffered_line.py) reads the compiled limit check and the [inspector](inspect/BufferedLine.cs) measures the live search set.

For [buffered responses](../spec/OUTBOUND.md), run `python evidence/check-outbound.py`. The [extractor](outbound.py) translates native clauses for the body plan, field capacity, line width and trailer selection, checks the Blood helpers against their LLVM templates and exports the .NET method bytes. Lean checks [plan agreement](../lean/OutboundIL.lean), [line width](../lean/ResponseField.lean) and [ordered fields through the next response](../lean/ResponseHead.lean). The command checks a weakened contract, changes each of the four compiled decisions in CIL and Blood IR, then checks model changes to decimal rendering, field order and the cost of announcing trailers. [TrailerGate](../lean/TrailerGate.lean) relates the selected plan to the status and offer. [TrailerEnvelope](../lean/TrailerEnvelope.lean) covers the modeled declaration, section budgets and unread suffix.

The [declaration walkthrough](../spec/DECLARATIONS.md) links a new byte-level proof to the live test alphabet and [isolated writer mutations](../evidence/check-trailer-separator.py), including a [native Rattle control](../tests/library#native-rattle-separator-control). These checks expose a separator error that preserves the byte count and body round trip.

The [evidence guide](../evidence) describes the checks, deliberate mutations and assumptions. The executable HTTP implementations are in [src](../src).

## What reaches the switch decision?

Build the [public probes and .NET inspector](../tests/library#public-server-handoff). Run the checks from the repository root with the native Rattle build available.

```sh
python evidence/check-handoff-gate.py
python evidence/check-close-policy.py
python evidence/check-blood-handoff.py
python evidence/check-rattle-upgrade.py --close-policy
```

The [worked example](../spec/CONNECT.md#can-a-connect-setting-change-an-upgrade) follows one closing 101 through the public client. [ConnectPolicy.Matches](../lean/ConnectPolicy.lean) takes the raw close flag and the user setting independently. Its suffix theorem assumes a complete, well-formed head and classified inputs.

- [Native Rattle](../lean/ConnectGate.lean) composes the translated close and handoff contracts when the right arguments are supplied. The first control passes a false close flag for an opted-in 101, leaving both helpers intact. The second additionally lets the closing 101 reach this call through the shared reader. Both runs replay the temporary native build against the same checked dependencies.
- [Blood](blood_handoff.py) checks the options pointer in the three specialized exchanges and the close branch up to the handoff call. Its [Lean interpretation](../lean/BloodHandoff.lean) uses separate extracted bounds for the caller and helper. The control that changes only the upper bound edits temporary IR text. A separate control changes Blood source and rebuilds a client.
- [C#](connect_close.py) checks the options loads at the two async calls. [Lean](../lean/ConnectCloseIL.lean) recognizes the close and framing branches immediately before the Upgrade selector. The altered assembly still passes the selector proof. Failure to recognize the earlier block signals that its proof no longer applies. A [wire observation](close_control.py) determines whether that change matters.

## Upgrade across field lines

[Build the public probes and inspector](../tests/library#public-server-handoff) with the pinned toolchains. Use the native Rattle build for these checks. The changed Rattle caller reuses the checked dependencies of the original Bazel build. Run from the repository root.

```sh
python evidence/check-native-grant.py --upgrade
python evidence/check-native-upgrade.py
python evidence/check-rattle-upgrade.py
python evidence/check-server-handoff.py
```

The first command checks Rattle’s full and weakened contracts. The second translates the clauses, extracts Blood IR, checks [Lean agreement](../lean/NativeUpgrade.lean) and replays the changed Blood probe. The last two rebuild temporary Rattle and .NET callers. [The shared observer](upgrade_quota.py) requires the original and changed programs to agree on 16 empty members and on 17 in one line, then disagree on 17 across two lines in both roles. [The walkthrough](../spec/HANDOFF.md#can-a-proved-helper-get-the-wrong-count) explains the classifier and caller assumptions.

## Classifying an Upgrade member in .NET 11

Rebuild the [inspector](inspect) with `dotnet build verification/inspect -c Release` before running `python evidence/check-server-handoff.py`. The [extractor](upgrade_member.py) matches the [.NET Release method](upgrade_member.cil) by instruction offset, locals, branch targets, operands and resolved symbols. It accepts two possible opcodes at each name comparison. The [Lean interpretation](../lean/UpgradeMemberIL.lean) uses those opcodes, the punctuation literal from `Token`, the earlier counter decoder and the lookup interpreter. Unexpected code shapes stop the check. Review a compiler change against the model before revising the pattern.

The same experiment inspects the locations of the shared negotiation state in the client and server and the fields accessed by `Connection`. It builds two temporary changes, a case-sensitive name comparison and a reset inside `Connection`. See the [field order experiment](../spec/HANDOFF.md#does-the-order-of-connection-and-upgrade-matter) for the different observations. The instruction pattern, reflection and the meaning assigned to span operations are trusted. Static access checks alone cannot establish which path an asynchronous method takes.
