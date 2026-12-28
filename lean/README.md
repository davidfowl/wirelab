# Lean proofs

Start with a decision and inspect what its theorem takes as input. A proof about parsed tokens assumes that the reader supplied the right tokens.

The [shared handoff contract](ConnectPolicy.lean) accepts the raw close flag and the option independently. Its suffix theorem applies to [Rattle contracts](ConnectGate.lean), [Blood IR](BloodHandoffAgreement.lean) and [C# CIL](ConnectCloseIL.lean) under the [stated assumptions](../spec/CONNECT.md#what-do-the-checks-establish).

Follow [CONNECT through a proxy](../spec/CONNECT.md) from [policy and suffix ownership](ConnectPolicy.lean) to the [Rattle close contract](ConnectGate.lean) and [C# operand check](ConnectDestination.lean). Run `python evidence/check-handoff-gate.py` and `python evidence/check-connect.py` to supply the generated inputs.

| Topic | Start here | Connection to executable code |
| --- | --- | --- |
| [When is a listener ready?](../spec/SHUTDOWN.md#when-is-a-listener-ready) | [Pressure.Startup](Pressure.lean) | Ordinary and graceful caller roles, failed launch and a premature readiness witness. Native observations check the gate separately. |
| [When can a listener reuse a slot?](../spec/CONNECTIONS.md#when-can-a-listener-reuse-a-slot) | [Pressure.Recovery](Pressure.lean) | Slot arithmetic and a possible refill schedule. The portable runner checks both release orders on live sockets. |
| [What may a proxy pass on?](../spec/PROXY.md) | [Proxy](Proxy.lean) | None yet. [Altered rules](../evidence/check-proxy.py) fail. |
| [When can a client send FIN after Upgrade?](../spec/UPGRADE-RELAY.md) | [EchoRelay](EchoRelay.lean) · [Relay](Relay.lean) | [Two proxies and three clients](../comparison/upgrade) |
| [Can the last read finish too late?](../spec/SWITCH-FAILURE.md) | [SwitchDeadline](SwitchDeadline.lean) · [BloodSwitchClock](BloodSwitchClock.lean) | [Blood comparison and test clock](../evidence/check-switch-deadline.py) |
| [Which claimant owns the transport?](../spec/RETIREMENT.md) | [Retirement](Retirement.lean) | [Extracted .NET 11 operands](../evidence/check-retirement.py) |
| [Delivery after retirement](../spec/DELAYED-DELIVERY.md) | [DelayedDelivery](DelayedDelivery.lean) · [PipelineWrite](PipelineWrite.lean) | [Two store orders](../comparison/boundary/pressure.py) |
| [Partial batch writes](../spec/CLIENT-PIPELINE.md#what-if-the-write-stops-at-byte-32) | [PipelineWrite](PipelineWrite.lean) · [VectoredWrite](VectoredWrite.lean) · [PhaseClock](PhaseClock.lean) | [Late completion controls](../evidence/check-pipeline-write.py) |
| [Pipeline ownership](../spec/CLIENT-PIPELINE.md) | [Outstanding](Outstanding.lean) · [ClientPipeline](ClientPipeline.lean) | [Three decision checks](ClientPipelineNative.lean) · [index and caller checks](../spec/CLIENT-PIPELINE.md#a-correct-helper-can-receive-the-wrong-question) |
| [Server request completion](../spec/REQUEST-END.md) | [RequestEnd](RequestEnd.lean) | [Rattle and Blood](RequestEndNative.lean) · [extraction and controls](../evidence/check-request-end-native.py) · [Release decision](RequestEndIL.lean) · [mutated build](../evidence/check-request-end.py) |
| [Replies during an upload](../spec/DUPLEX-RESPONSE.md) | [DuplexResponse](DuplexResponse.lean) | [BloodDuplex](BloodDuplex.lean) · [RattleDuplex](RattleDuplex.lean) · [Rattle contract and control](../evidence/check-rattle-duplex-rule.py) |
| [Source cursor](../spec/UPLOAD-SOURCE.md) | [SourceRead](SourceRead.lean) | [Rattle and Blood](SourceReadNative.lean) · [native controls](../evidence/check-source-native.py) · [SourceReadIL](SourceReadIL.lean) · [compiled .NET control](../evidence/check-source-read.py) |
| [Streaming downloads](../spec/DOWNLOAD.md) | [Download](Download.lean) | [ResetContent](ResetContent.lean) · [Late guard control](../evidence/check-download.py) |
| Line endings | [StrictLine](StrictLine.lean) | [LineBridge](LineBridge.lean) · [StrictLineIL](StrictLineIL.lean) |
| Ordered transfer codings | [Codings](Codings.lean) | [ChainBridge](ChainBridge.lean) · [CodingIL](CodingIL.lean) |
| Recovering the declared names | [TrailerNames](TrailerNames.lean) · [FieldWire](FieldWire.lean) | [Token alphabet, order and separator controls](../spec/DECLARATIONS.md) |
| Sending optional trailers | [TrailerGate](TrailerGate.lean) · [TrailerEnvelope](TrailerEnvelope.lean) | [Native clauses, Release CIL, Blood IR and model mutations](../evidence/check-outbound.py) |
| Initial fields, chunked content and response trailers | [ResponseSections](ResponseSections.lean) · [FieldValue](FieldValue.lean) | [Merge ambiguity, cuts and segmentation](../spec/RESPONSE-TRAILERS.md) |
| Trailer delivery | [SegmentedTrailers](SegmentedTrailers.lean) · [TrailerObservation](TrailerObservation.lean) | [Blood name conversion and controls](../evidence/check-trailer-observation.py) |
| Waiting for 100 Continue | [ContinueWait](ContinueWait.lean) · [portable adapter](../conformance/ContinueAdapter.lean) | [ContinueDecision](ContinueDecision.lean) · [artifact checks](../evidence/check-upload-decision.py) |
| Orderly EOF and read errors | [ReadEnd](ReadEnd.lean) | [Paired read results](../spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error) |
| Client reuse after the last byte | [ClientBoundary](ClientBoundary.lean) · [ClientWindow](ClientWindow.lean) | [ClientReuseGate](ClientReuseGate.lean) · [controlled reads](../spec/CLIENT-EOF.md#when-798-passing-tests-miss-one-byte) |
| Upgrade field values | [Raw member reader and composition](UpgradeFields.lean) · [.NET quota and table](UpgradeQuotaIL.lean) | [Per-line adapter](../conformance/UpgradeAdapter.lean) · [Reset control](../conformance/UpgradeControl.lean) |
| Upgrade name, version and field order | [First slash and delivery](UpgradeMember.lean) · [Compiled comparison modes](UpgradeMemberIL.lean) | [Reader controls](../spec/HANDOFF.md#does-the-order-of-connection-and-upgrade-matter) |
| Upgrade allowance across lines | [NativeUpgrade](NativeUpgrade.lean) · [Portable control](../conformance/UpgradeControl.lean) | [Rattle clauses, Blood IR and caller changes](../verification#upgrade-across-field-lines) |
| Server eligibility and ownership | [ServerHandoff](ServerHandoff.lean) · [Compiled .NET gate](ServerHandoffIL.lean) · [Blood IR](BloodServerIR.lean) and [agreement](BloodServerAgreement.lean) · [Native Rattle clauses](ServerHandoffGate.lean) | [Portable adapter](../conformance/ServerHandoffAdapter.lean) · [Flush experiment](../spec/HANDOFF.md#how-could-the-proof-pass-with-a-missing-flush) |
| Blood switch decision | [IR interpretation](BloodHandoff.lean) · [Agreement](BloodHandoffAgreement.lean) | [Extract and mutate](../evidence/check-blood-handoff.py) · [status 299](../spec/HANDOFF.md#what-did-841-handoff-tests-miss) |
| Authorize a handoff | [HandoffDecision](HandoffDecision.lean) · [HandoffGate](HandoffGate.lean) | [Portable adapter](../conformance/HandoffAdapter.lean) · [Rattle contract comparison](../evidence/check-handoff-gate.py) |
| Handoff to a new reader | [Handoff](Handoff.lean) · [HandoffReads](HandoffReads.lean) | [Upgrade branch](SwitchBoundary.lean) · [two-byte loss control](../spec/HANDOFF.md#what-if-the-first-byte-has-already-arrived) |
| Final response ownership | [Outstanding](Outstanding.lean) | [103 counterexample](../evidence/OUTSTANDING.md) |
| Pipelined PUT and GET | [PipelineEffects](PipelineEffects.lean) · [EmitPipeline](EmitPipeline.lean) | [Two-key histories](../comparison/boundary/histories.py) · [TLA+ schedules](../spec/PIPELINING.md) |
| Streaming response completion | [StreamLength](StreamLength.lean) · [StreamCommit](StreamCommit.lean) | [Rattle clauses and Blood IR](StreamDecision.lean) · [.NET debit](StreamLengthIL.lean) |
| Buffered response framing | [Outbound](Outbound.lean) · [OutboundIL](OutboundIL.lean) · [Final field and suffix](ResponseLength.lean) | [Native decision, .NET CIL and Blood IR](../spec/OUTBOUND.md) |
| Response field bytes, order and segmentation | [ResponseField](ResponseField.lean) · [FieldValue](FieldValue.lean) · [ResponseHead](ResponseHead.lean) | [What changes without changing the length?](../spec/RESPONSE-FIELDS.md) |
| Response field count and byte budget | [ResponseBudget](ResponseBudget.lean) · [Sections](Sections.lean) | [Exact fit and one-byte excess](../spec/SECTIONS.md#how-many-fields-can-a-handler-return) |
| Empty content on 205 | [ResetContent](ResetContent.lean) · [ResetBoundary](ResetBoundary.lean) | [ReaderIL](ReaderIL.lean) · [Changed reader](../evidence/RESET.md) |
| Permission to upload | [Invitation](Invitation.lean) | [BloodGrant](BloodGrant.lean) · [GrantBridge](GrantBridge.lean) |

The Emit files generate data for other languages. Files ending in IL check selected compiled decisions. Follow the [verification guide](../verification) to reproduce checks with their extracted inputs. See [trust assumptions](../evidence/TRUST.md) for what remains outside each proof and [TLA+](../tla) for interactions between peers.
