# Which part of the contract would have mattered?

[Regression tests and proofs by CVE](CVE-TESTS.md) · [GitHub tracking issue](https://github.com/davidfowl/wirelab/issues/7)

Twelve identifiers came from the earlier discussion before screening. Two additional cases came from the byte-range study and exposed a gap in the original vocabulary. The [handoff screen](SWITCHES.md) contributed two more. Three Node.js timeout records and one more line-ending record brought the total to twenty. The [interim response study](INTERIM.md) adds four. The RFC references use today's HTTP/1.1 rules as a design baseline. They do not assert what an older version of a product was required to implement when it shipped.

**Proof boundary across all 24 cases.** No case has an end-to-end prevention proof. Eleven rows have narrower [native component proofs](NATIVE.md) and corresponding Lean results. The [index](case-index.json) checks their source hashes and records their scope under component_proof. The native_rattle_verified flag requires the complete case invariant. The Lean column describes related, narrower properties. Each row names the missing link. The suite does not reproduce attacks against third-party servers.

| Published record and component | What the specification already says | Our explicit decision and acceptance criterion | Evidence and missing link |
|---|---|---|---|
| [CVE-2011-3192](https://www.cve.org/CVERecord?id=CVE-2011-3192) Apache HTTP Server | [9110 §17.15](https://www.rfc-editor.org/rfc/rfc9110#section-17.15) advises ignoring, rejecting or coalescing excessive ranges. | Count repeated members before coalescing. Ignore sets above 16 and emit at most one bounded slice. | [Budget study](RANGE-BUDGET.md) relates RangeBudget.overLimit and AnTT beyondQuota to the origin. No historical patch review or concurrent CPU and memory proof. |
| [CVE-2017-7529](https://www.cve.org/CVERecord?id=CVE-2017-7529) nginx | [9110 §14.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-14.1.2) requires handling large numerals without conversion overflow. | Check order using significant digits. Cap each conversion at the resource length and bound every intermediate before indexing. | [Budget study](RANGE-BUDGET.md) proves a bounded decimal step and tests a changed cap. The advisory does not localize the arithmetic to this step. No AnTT arithmetic or historical prevention proof. |
| [CVE-2018-12122](https://www.cve.org/CVERecord?id=CVE-2018-12122) Node.js | [9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) leaves timeout duration open. | Apply one head deadline across progress on an incomplete line and across fields. | [PhaseClock.absolute](../lean/PhaseClock.lean) and [listener checks](phase-main.log). Timer delivery, OS behavior and overload remain open. |
| [CVE-2019-5737](https://www.cve.org/CVERecord?id=CVE-2019-5737) Node.js | [9112 §§9.3–9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) cover persistence and timeouts. | Each new head gets a fixed time budget, including the second request on a connection. Progress within it cannot renew the budget. | [PhaseClock.persistent](../lean/PhaseClock.lean) assumes a permitted next request. [Repeated connection test](persistent-phase.log). Clock activation by real callers is unproved. |
| [CVE-2020-8251](https://www.cve.org/CVERecord?id=CVE-2020-8251) Node.js | [9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) supplies no application-level availability bound. | Cap each read phase and check that the listener accepts a fresh request after its workers were busy. | [PhaseClock.noRenewal](../lean/PhaseClock.lean) and [worker recovery](phase-main.log). The description of delayed submission is broad. No claim about the original trigger, accept queue fairness or sustained load. |
| [CVE-2022-22720](https://www.cve.org/CVERecord?id=CVE-2022-22720) Apache HTTP Server | [9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires consuming the request body or closing after the response. | Failed draining permanently disqualifies the connection from handling another request. | Lean Ingress.drainError and AnTT drainFailed cover the failure event. A changed transition breaks the Lean proof. [Discard tests](DRAIN.md) observe successful reuse, malformed closure and 32 incomplete bodies per server. [Streaming input](../spec/REQUEST-END.md) adds 48 handler schedules per library, local checks of .NET CIL, Blood IR and native Rattle clauses, plus controls for incomplete reads and lost reuse. Need to show every real discard error raises that event and closes the socket. |
| [CVE-2022-32213](https://www.cve.org/CVERecord?id=CVE-2022-32213) Node.js llhttp | [9112 §§6.1, 6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) define final coding and request length. | Validate the entire ordered coding list before deciding length. Unframeable requests fail and close. | [Codings.requestBoundary and CodingIL.uniqueFinal](CODINGS.md) cover ordered tokens and the compiled lookup. [CapabilityIL and live check bypass](CODINGS.md) distinguish decoder support from framing. Full list syntax and closure on all raw inputs remain open. [Native component and ChainBridge.request](NATIVE.md) |
| [CVE-2022-32215](https://www.cve.org/CVERecord?id=CVE-2022-32215) Node.js llhttp | [9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) preserves field order. [9112 §5.2](https://www.rfc-editor.org/rfc/rfc9112#section-5.2) gives specific obsolete folding rules. | Keep repeated field lines ordered and distinguish them from obsolete folding. Reject folded requests. | [Codings.ordered and AnTT codingSplit](CODINGS.md) cover token grouping. [Direct folding tests](../tests/framing/section_checks.py) reject continuation lines. Byte-level normalization proofs remain open. [Native component and ChainBridge.agreement](NATIVE.md) |
| [CVE-2022-35256](https://www.cve.org/CVERecord?id=CVE-2022-35256) Node.js llhttp | [9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2) allows LF tolerance for the start line and fields. | Specify strict CRLF consistently at the network boundary. | [StrictLineIL.completeIff, AnTT noBareLF, live tests and a changed C# build](LINES.md) cover the delimiter rule. Earlier normalization and peer agreement remain open. [Native component and LineBridge.scanner](NATIVE.md) |
| [CVE-2023-30589](https://www.cve.org/CVERecord?id=CVE-2023-30589) Node.js llhttp | [9112 §2.2](https://www.rfc-editor.org/rfc/rfc9112#section-2.2) excludes bare CR in a protocol element. | Require LF immediately after CR even across refills. | [Joint line proof](BLOOD-IR.md) and [lost CR control](line-split.log). The scanner model assumes callers preserve state and submit bytes exactly once. |
| [CVE-2023-39326](https://www.cve.org/CVERecord?id=CVE-2023-39326) Go net/http | [9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1) recommends reasonable aggregate limits. | Charge extension and framing bytes separately from payload, on both requests and responses. Splitting a read cannot replenish credit. | Ingress.account and noReset verify the abstract ledger. Need to prove every wire byte is charged exactly once and bound CPU work. |
| [CVE-2023-46589](https://www.cve.org/CVERecord?id=CVE-2023-46589) Tomcat | [9112 §7.1.2](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.2) defines trailers. [9110 §§5.4, 6.5](https://www.rfc-editor.org/rfc/rfc9110#section-6.5) address limits and processing. | Do not declare completion before the trailer terminator. A trailer limit failure must prevent reuse. | [Section limits](../spec/SECTIONS.md), Lean exactCharge and noRecovery, AnTT exactSection and needsFinalLF, direct overflow tests and one-byte mutations. [Trailer completion](../spec/TRAILERS.md) has Lean round-trip and AnTT abort checks. No proof tying exhaustion to the socket lifetime. |
| [CVE-2024-23326](https://www.cve.org/CVERecord?id=CVE-2024-23326) Envoy | [9110 §§7.8 and 15.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-7.8) distinguish an advertisement from a 101 selection. | Even with nomination and a matching layer, a 200 cannot authorize a non-CONNECT Upgrade. | [SwitchIL.exitIff](SWITCHES.md) checks the compiled local 101 block. Three clients refuse the 200 handoff. Proxy forwarding and the vendor patch remain outside this proof. |
| [CVE-2024-1135](https://www.cve.org/CVERecord?id=CVE-2024-1135) Gunicorn | [9110 §5.3](https://www.rfc-editor.org/rfc/rfc9110#section-5.3) and [9112 §6.1](https://www.rfc-editor.org/rfc/rfc9112#section-6.1) govern ordering and coding chains. | A single final decision must account for all Transfer-Encoding occurrences. | [Codings.duplicateReject and AnTT repeatedAnywhere](CODINGS.md) cover repeated chunked with negative controls and live regressions. Field extraction and complete chain handling remain open. [Native component and ChainBridge.duplicate](NATIVE.md) |
| [CVE-2024-22019](https://www.cve.org/CVERecord?id=CVE-2024-22019) Node.js | [9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1) gives no universal numeric extension cap. | Limit line length before allocating, impose an aggregate cap and a deadline. Ignoring an extension's meaning cannot waive accounting. | Ingress.account checks totals. [Metadata.exact, mutation and three live boundary checks](METADATA.md) cover delimiter accounting. Native Rattle, allocation and time proofs remain open. |
| [CVE-2025-22871](https://www.cve.org/CVERecord?id=CVE-2025-22871) Go net/http | [9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) uses CRLF after the size. The start-line and field exception does not extend to chunk sizes. | Require a complete CRLF after every size line. | [StrictLineIL.completeIff](LINES.md) covers the line including extension text. Chunks.sizeTerminated covers canonical sizes. Combined size and parameter interpretation and live parser refinement remain open. [Native component and LineBridge.scanner](NATIVE.md) |
| [CVE-2025-43859](https://www.cve.org/CVERecord?id=CVE-2025-43859) h11 | [9112 §7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires CRLF after chunk data. | A successful parse accounts for the exact payload followed by both delimiter bytes. | Chunks.validDecode covers canonical decoding. [StrictLineIL.payloadDelimiter](LINES.md) checks the zero-content line with the compiled lookup. Tests exercise 510 invalid delimiter prefixes per listener. Caller offset verification remains open. [Native component and LineBridge.delimiter](NATIVE.md) |
| [CVE-2025-55315](https://www.cve.org/CVERecord?id=CVE-2025-55315) ASP.NET Core | [9112 §11.2](https://www.rfc-editor.org/rfc/rfc9112#section-11.2) describes risks of inconsistent interpretation. | For each supported intermediary chain, prove accepted messages retain their boundaries when forwarded. | [Microsoft advisory](https://msrc.microsoft.com/update-guide/vulnerability/CVE-2025-55315) gives a high-level classification. The pinned Kestrel shows the fix: a [strict chunk extension parser](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/ChunkedExtensionParser.cs) behind a switch, where it once skipped to the line end. [cve_public.py](../tests/library/cve_public.py) sends the inputs of [Kestrel's tests](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/ChunkedRequestTests.cs#L24-L72) to our three servers. We read that source and did not run it. No proof for forwarding chains. |
| [CVE-2026-43974](https://www.cve.org/CVERecord?id=CVE-2026-43974) Gun | [9110 §15.2.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2.2) describes a 101 as agreement to a client request. | The local ordinary request path fails closed on any unsolicited 101, even with matching-looking fields. | [OrdinaryIL.refusal](SWITCHES.md) concerns the C# status check. Three ordinary clients refuse before publishing a successor. Routing to the correct parser remains assumed. |
| [CVE-2026-88092](https://www.cve.org/CVERecord?id=CVE-2026-88092) ASP.NET Core | [9112 §11.2](https://www.rfc-editor.org/rfc/rfc9112#section-11.2) is a starting point only. | Require evidence for the deployed parser version and its peer before attributing a particular rule. | [Microsoft advisory](https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-88092) identifies inconsistent interpretation. The root cause remains unconfirmed. The pinned Kestrel has one more smuggling fix behind a switch: [close after a request with a length and chunked](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1MessageBody.cs#L193-L202). Tying it to this record is our reading. We refuse such a request, and [cve_public.py](../tests/library/cve_public.py) checks that. |
| [CVE-2008-2364](https://www.cve.org/CVERecord?id=CVE-2008-2364) Apache mod_proxy_http | [9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2) describes interim responses and forwarding. | In our client, deny release after 16 informational replies. | [Grant contract](INTERIM.md) bounds eligibility. No forwarding, allocation or total work proof. |
| [CVE-2024-24791](https://www.cve.org/CVERecord?id=CVE-2024-24791) Go net/http | [9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) permits an immediate final. | Use a one-shot upload. Close without sending after a final before authorization. | [Lean and wire tests](INTERIM.md) cover the gate and sampled closures. [Go comparison](AFTER-FINAL.md) exercises a persistent path. No transport or reverse proxy proof. |
| [CVE-2025-55702](https://www.cve.org/CVERecord?id=CVE-2025-55702) Apache Traffic Server | [9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires consuming the request body or closing. | Close the client connection on early method refusal. | [FrontBoundary](INTERIM.md) and direct origin tests. No deployed proxy or parsing refinement. |
| [CVE-2025-31699](https://www.cve.org/CVERecord?id=CVE-2025-31699) Apache Traffic Server | [9112 §9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3) requires self-delimited exchanges for persistence. | Require evidence of origin consumption before returning a connection to a pool in the model. | [BackBoundary](INTERIM.md) is a conservative abstract rule. Our one-shot client has no pool. |

## Machine-readable crosswalk

[case-index.json](case-index.json) joins each selected record to the
normative text, policy, version declarations, related Lean and standalone
AnTT names, tests, controls and unresolved evidence. Rebuild with
`python evidence/case_index.py`. It checks record membership, declaration
names and file presence. It does not run proofs. Use `bash evidence/check-cases.sh` after building for a freshness check and the drain and delimiter experiments. A related control can
exercise only a narrower obligation. The metadata accounting rows have
no AnTT proof of the aggregate byte sum. The three timeout rows share a [native remaining-time proof](../spec/TEARDOWN.md#one-budget-across-many-reads). Clock sampling and placement in the socket loop remain assumptions. The two Microsoft rows have
no attributed parser rule, proof, test or control. Their null entries
make those gaps explicit.

Seven records also link to bounded TLA+ models. The index checks the
model source digest, a recorded successful baseline and a named
counterexample from a deliberate mutation. These checks narrow the
specification of the local implementation. They do not reproduce an
incident in the affected product.

| Record | Related model property | What that property leaves open |
|---|---|---|
| CVE-2022-22720 | [Reuse.Boundary](../tla/Reuse.tla) requires complete serial exchange boundaries. [RequestEnd.Boundary](../tla/RequestEnd.tla) covers early handler return | Apache filter and drain error behavior |
| CVE-2023-46589 | [Reuse.Complete](../tla/Reuse.tla) withholds completion until the final blank line | Tomcat size accounting and error recovery |
| CVE-2024-23326 | [Switch.Consent](../tla/Switch.tla) requires the correct status for an Upgrade | Envoy filter behavior |
| CVE-2026-43974 | [Switch.Consent](../tla/Switch.tla) denies an unsolicited switch | Gun process and mailbox semantics |
| CVE-2024-24791 | [AfterFinal.Written](../tla/AfterFinal.tla) checks the sender before it queues a successor | Go transport implementation proof and proxy scheduling |
| CVE-2025-55702 | [ExpectPool.FrontBoundary](../tla/ExpectPool.tla) checks the client side | Proxy request parser |
| CVE-2025-31699 | [ExpectPool.BackBoundary](../tla/ExpectPool.tla) checks the origin side | Pool implementation and visibility of consumption |

[Replay the bounded models](../tla/README.md). The other seventeen records
leave this field empty. Counts for native Rattle and TLA+ properties
describe different evidence and should not be added as a prevention total.

## Record provenance and remaining review

[Selected source metadata](record-sources.json) pins the SHA-256 digest
of each selected JSON record inside the baseline, its publication and
update dates, assigning authority and references matching a vendor or assigning authority URL
allowlist. Rebuild with `python evidence/record_sources.py ../scratch/cves.zip`.
Seventeen records have at least one matching link, including an assigning authority advisory. CVE-2008-2364, CVE-2011-3192,
CVE-2017-7529, CVE-2022-35256,
CVE-2023-30589, CVE-2024-1135 and CVE-2024-22019 have none in this
filtered extract. An empty list does not establish that a vendor omitted
an advisory. A listed reference does not imply patch review.

[Version declarations](record-versions.json) retain the selected CNA
product names, version ranges, status and available platform metadata.
The 24 records contain 35 affected-product entries with 138 version
entries. Multiple entries can refer to the same software. The extraction
preserves qualifiers including inclusive versus exclusive endpoints.
A custom range such as Gunicorn’s unspecified through latest is not a
usable fixed-version boundary. Microsoft’s 11.0 to before 11.0.0-rc.2
entry uses a custom comparator. Do not infer the status of an installed
runtime from sorting these strings. Affected version declarations and
reviewed patches are separate evidence.

## What qualifies as closed

1. Establish the actual failure from the vendor advisory and fix. Identify the affected version, role and preconditions. Separate historical normative requirements from new policy.
2. State the relevant safety property, including both acceptance and legitimate rejection outcomes. Test the specification against an independent grammar. Rejecting every request must fail.
3. Obtain a machine-checked proof about the executing implementation or a verified refinement from it. Account for dependencies, build flags, platform semantics, trust assumptions and delegation to other parsers.
4. Demonstrate that an isolated, synthetic change violating the rule fails for the intended reason. Retain positive and negative evidence with the build.
5. Review the proof and deployment assumptions independently. Track that review separately from formal coverage. A passing proof cannot establish that the property captures the whole incident.
