# What changed as we learned more

Start with a question, then follow the evidence to the implementation. CVE references identify historical cases that prompted a check. A passing test here says nothing about whether the original incident has been reproduced.

| Question | Decision | Evidence and remaining gap |
| --- | --- | --- |
| Can a field end with a bare LF? | Kestrel exercises two modes. We require CRLF in all three readers. | [Line grammar and CVEs](../evidence/LINES.md) · [Lean](../lean/StrictLine.lean) · [Rattle](../src/rattle/lines/src/lib.rt). Other recipients may normalize differently. |
| Can a small body still carry a lot of framing? | Charge the entire size line plus four delimiter bytes per chunk, with a separate trailer budget. | [Go, Apache and llhttp findings](../evidence/METADATA.md) · [Lean](../lean/Metadata.lean). The 1 MiB ceiling is a local choice. |
| Does a socket timeout bound the time to read a head? | The first Rattle library renewed on every read. All three now use a single budget across fields. | [Timeout cases](../evidence/CASES.md) · [PhaseClock](../lean/PhaseClock.lean). [Clock proof and transport assumptions](../spec/TEARDOWN.md#one-budget-across-many-reads). |
| Can the last Transfer-Encoding field override earlier ones? | Combine values in order, then check framing and decoder support separately. | [Kestrel tests and historical cases](../evidence/CODINGS.md) · [Lean](../lean/Codings.lean) · [Rattle](../src/rattle/chain/src/lib.rt). A token proof assumes correct tokenization. |
| Does the last chunk finish the request? | Read the complete trailer section before dispatch. Close on incomplete input. | [Trailer policy](../spec/TRAILERS.md) · [Discard experiments](../evidence/DRAIN.md). Live tests sample transport behavior. |
| Can a server reuse the socket and still deliver the wrong field? | Check the trailer in the application separately from the body. Blood now lowercases names in both paths. | [Production comparison](../comparison/boundary) · [What the handler sees](../spec/TRAILERS.md#what-the-handler-sees). The proof covers one compiled helper and the model. |
| Can 103 retire a request? | Keep the current request at the front. Counting outstanding and retired requests missed a wrong assignment. | [Counterexample](../evidence/OUTSTANDING.md) · [Lean](../lean/Outstanding.lean). The queue model assumes parsed events. |
| Does 205 mean the same thing as 204? | For GET, check both the selected framing and the eventual empty content. | [Reader mutation](../evidence/RESET.md) · [Lean](../lean/ReaderIL.lean) · [Rattle](../src/rattle/reset/src/lib.rt). The Rattle publication check alone cannot establish the read position. |
| Does a 201 followed by a 404 prove the replies arrived out of order? | Track when the GET handler looked up the item. | [Node application trace and fix](../spec/PIPELINING.md) · [TLC replay](../tla/check-effects.py). The model assumes one fresh key. |
| Can a successful GET return the wrong bytes? | Require the latest preceding write to the same key, including after a replacement. | [Equal-length counterexample](../spec/PIPELINING.md#when-both-gets-return-200) · [Lean](../lean/PipelineEffects.lean) · [Seven engines](../comparison/boundary). The serial model assumes completed writes. |
| Can two servers disagree on the length and both be right? | On HEAD the field is optional. An empty 205 after GET still needs framing for reuse. | [Production observations](../comparison/boundary#when-a-length-does-not-count-body-bytes) · [Compiled helper checks](../spec/OUTBOUND.md). Handler metadata and socket writes remain assumptions. |
| Can a client both publish 205 and report an error? | Check when the response becomes visible, even if the connection later fails. | [TLC trace and EOF replay](../spec/OUTBOUND.md#when-can-the-client-report-success) · [Live observations](../comparison/boundary#two-ways-to-send-an-empty-205). The model starts after the response head. |
| Does closing the connection always add a field? | Node dropped a field on close. Our writers add one. | [Observed fields](../comparison/boundary#does-closing-a-connection-cost-a-field) · [Capacity proof](../lean/ResponseBudget.lean). The generated fields depend on our writer policy. |
| Can the same size hide a different response? | Preserve repeated field order. Count even the spaces a recipient discards. | [Seven servers](../comparison/boundary#what-happens-to-spaces-and-repeated-fields) · [Reversal proof](../spec/RESPONSE-FIELDS.md). The full encoder loops remain unproved. |
| Who owns framing when a handler returns? | The library validates the response head and computes the wire length. | [Example programs](../examples) · [Consumer tests](../tests/library). The buffered callback path has no end-to-end proof. |

## Keeping the record current

When a decision changes, record the observation, the relevant RFC section, the old and new rule, the test or theorem that distinguishes them and the remaining assumption. Link the entry here and add a short comment where the implementation makes the decision. Keep dated or sequential observations in the [journal](JOURNAL.md) and reusable protocol rules in the [specification](../spec).

[Dafny prototype](PROFILE.md) · [Coverage](COVERAGE.md) · [Experiments](experiments.md) · [Release criteria](READINESS.md) · [Build guide](guide.md)
