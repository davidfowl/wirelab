# When may a client release the body?

This is a source review and a local experiment. Initialize the nine comparison
submodules with `bash evidence/clone-sources.sh`. The [revision lock](sources.lock)
pins reviewed source and test revisions. The local [comparison trees](clone-sources.sh)
are source material. We did not build every server in those trees. The
Kestrel comparison runs the .NET 11 runtime recorded in [compat.log](compat.log).

## Normative contract and implementation choices

[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
prohibits sending the expectation without content. An HTTP/1.1 origin
receiving it with a body indication must promptly answer with 100 or a
final response determinable from the head. It cannot wait for content
before sending 100. It may omit 100 when some content has already arrived
or framing indicates none. A server sending 100 still owes a final
response unless the connection ends prematurely.

A client may send before receiving 100. Waiting forever is discouraged.
The single-use upload command chooses to wait with a socket deadline,
abort on timeout and close on an early final. This is a local policy.
The RFC recommends retry without Expect after 417. A general client
must address replay consent and source ownership. Our command reports
refusal to its caller and never retries the streamed POST automatically.

## What the implementations teach us

| Source at reviewed revision | Control point | Implication for our specification |
|---|---|---|
| [Kestrel MessageBody](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/MessageBody.cs#L108-L117) and [HttpProtocol](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/HttpProtocol.cs#L960-L974) | A flag is cleared before the asynchronous write. The protocol checks whether the response has started. | Reserve the transition before awaiting a write. Never issue an interim after a final. |
| [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L941-L983) | A shared helper guards repeat processing with expect_tested. Read and discard paths both call it at lines 51 and 656. | Reading and discarding must share the same per-request decision. |
| [Apache httpd](https://github.com/apache/httpd/blob/71d6b03b65533b8e6ac9ce75d2aa3b652cebad6f/modules/http/http_filters.c#L332-L376) | The input filter distinguishes a blocking read from a probe and can omit 100 when data has arrived. | Separate the withheld-body test from a client that sends a prefix early. |
| [Go client](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L2120-L2176) | Clears the notification channel on 100, treats 101 as terminal and considers reuse on an early final. | Suppressing an upload requires a connection policy. Our clients always close. |
| [Go server](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1070-L1094) | The body reader rechecks permission to send under a lock. | A concurrent final response can race an application read. A sequential proof alone cannot settle this. |
| [Node](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L1630-L1647) and [llhttp](https://github.com/nodejs/llhttp/blob/485eb19ecd469c37e40e3d5ae444415c7c4b2eae/src/llhttp/http.ts#L1185-L1194) | llhttp calls the header completion callback. Node can invoke checkContinue or send 100 before dispatch. | Proving header syntax leaves application scheduling and response ordering open. |

## Executable evidence

[Lean](../lean/Expect.lean) compares a state machine to an independent
trace decomposition. On an initially waiting request there is one release
exactly when the first non-hint is a grant. A terminal before that grant
ends the trace for this request. Once sent, arbitrary later events cannot
replay it. [Two controls](check-expect.sh) make hints release the body or
allow another release after a repeated grant. Both break proofs.

[Generation](../tools/generate_expect.py) evaluates all six cells. The
[C#](../src/csharp/Upload.cs) and [Blood](../src/blood/upload.blood)
clients consume generated tables. [Native Rattle](../src/rattle/grant/src/lib.rt)
expresses the decision in branches. [Lean](BLOOD-GRANT.md) compares
the extracted Blood thresholds, quota and table with the C# model and
the Rattle clauses. The complete IO loops still need refinement proofs.
The bounded implementations may abandon a trace after the interim limit,
socket failure or source failure. The trace theorem counts release decisions,
not successful writes.

[Scripted checks](../tests/client/upload_checks.py) queue data, send 103, observe a short
quiet interval, fragment 100, observe the exact first block before allowing
the suffix and then repeat 100. Other cases cover an early 417, unexpected
101, short response and empty input. The quiet interval samples one schedule.
The independent clients also exchange empty and 108,294-byte POSTs with
three local listeners. Python's HTTP parser is solely a test observer.

[AnTT](../antt/src/Lib.antt) independently checks noReplay, grantOnce and
earlyFinal for arbitrary hint counts and later events. The [checker log](antt-expect.log)
includes a changed rule releasing on hints. This remains an abstract model
until the native Rattle implementation is proved to produce the same trace.

## Which request heads qualify?

[Go's server tests](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/serve_test.go#L2104-L2133)
exercise mixed case, an unsupported expectation named a-pony, a zero
length and chunked framing. [nginx's helper](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L941-L983)
checks an exact length and a case-insensitive value. The original direct
servers likewise compared one whole value at a time. That misses two
bare expectations separated by a comma. Rattle also reported an
unknown expectation as 400 where C# and Blood used 417.

[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
defines a list. [§5.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1)
allows recipients to ignore a reasonable number of empty members and
[§5.6.6](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.6)
defines optional parameters following an assigned value. The RFC permits
417 for unfamiliar expectations. We choose the following local policy.

| Complete input after head validation | Decision |
|---|---|
| Absent or only empty members | Normal processing without an interim |
| One or more bare 100-continue members, any case, no other members | Pending. Send one 100 on an eligible body path when chunked or positive fixed length |
| A syntactically valid unknown member, including an assignment on 100-continue | 417 and close if framing and capability checks pass |
| Broken quotation, stray token, invalid assignment or more than 16 empty members | 400 and close |

A bare member cannot take parameters. Spaces around an assignment's
equals sign are invalid. An assigned value can contain a quoted comma
and escaped quote. Empty parameters after semicolons are allowed.
Validate every field occurrence before acting on a pending invitation.
A later invalid field defeats an earlier match. An unknown member
cannot override malformed framing. The handoff paths have additional
eligibility checks. Clients never treat a response Expect as a request.

### What the compiled proof covers

[Invitation](../lean/Invitation.lean) specifies the outcome by membership
and emptiness of the entire sequence. [Generation](../tools/generate.py)
emits six cells for [C#](../src/csharp/InvitationTable.g.cs),
[Blood](../src/blood/invitation_table.blood) and the
[Rattle dialect](../src/rattle/src/invitation_table.rs).
[InvitationIL](../lean/InvitationIL.lean) checks the observed C# Release
instructions, field token and table under the restricted Selector
semantics. For every list of lists of classified members, the compiled
fold reaches pending exactly for a nonempty sequence of bare members.
It reaches refusal exactly when some member is unsupported. The
[AnTT model](../antt/src/Lib.antt) proves denial survives arbitrary
prefixes and suffixes. The byte scanners, empty count, actual number of
calls and final socket write remain outside these proofs.

[Loopback tests](invite-live.log) enumerate all sequences of one through
three members over empty, bare and unknown, every comma versus field
boundary, and four framing choices. That gives 516 cases per listener.
Two further examples exercise 192 two-write splits per listener. Tests
withhold the last LF, hold back content until the first response, and
check a pipelined successor. TCP can coalesce writes. Rattle ran under
rustc. Native program verification remains open.

[Change one cell](check-invitation.py) so a later bare member revives a
refusal. With a-pony followed by 100-continue, an isolated build sends
100 where the original sends 417. [Observe the statuses](invite-mutation.log).
[Lean rejects that transition](invite-proof.log) in the combined mutation
build. [AnTT rejects a changed denial rule](invite-antt.log) independently.

```sh
source env.sh
python tools/generate.py
bash verification/prove.sh
bash evidence/check-antt.sh
python evidence/check-invitation.py
python -m tests.server.invitation_checks
```

The last command uses already built direct targets. Use `./verify.sh compat`
to include rebuilds and all compatibility tests.

## When Continue means stop

The original direct upload clients saw a 100 and released the waiting
body, even when that response carried `Connection: close`. All three
transmitted the six queued payload bytes in our local test. The earlier
proof of the upload table was still true. We had assumed every 100 that
reached it was eligible for a grant.

[RFC 9112 §9.6](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
distinguishes sending close in a **request** from receiving it in a
**response**. In the former case the client closes after the final
response. In the latter case it must close after reading the message
that contains the option. [RFC 9110 §15.2](https://www.rfc-editor.org/rfc/rfc9110#section-15.2)
ends a 1xx message at the header terminator. A server still owes a final
response unless the connection ends prematurely. Waiting for the next
status line after a closing 1xx would ignore the earlier boundary.

Our upload request itself asks for close. An open 100 still authorizes
sending the body. A 100 with its own close option ends the connection
without a grant. The same rule preempts processing of a closing 103 or
199. The bounded commands report failure and discard the pending work.
Aborting the operation without a new automatic attempt is a local policy.

| Current check | Evidence | Remaining assumption |
|---|---|---|
| Read the actual close field before returning the ordinary response head | [C#](../src/csharp/Response.cs), [Blood](../src/blood/head.blood), [dialect](../src/rattle/src/message.rs), [CloseIL](../lean/CloseIL.lean) | Correct field tokenization, classification and entry into the checked C# block |
| Only an open 100 can release this pending upload | [CloseUpload](../lean/CloseUpload.lean) composes the C# guard with the previously checked gate | The driver calls the gate only on successful return |
| Keep the same request across admissible notices and stop at the local quota | [NoticeIL](../lean/NoticeIL.lean) checks the tuple fields, threshold branch, counter and edge back to the method test | Successful awaits return the expected tuple and preserve captured fields |
| Closing suppresses the current event and everything after it | [AnTT](../antt/src/Lib.antt) proves noClosingGrant after arbitrary hints | Model of a classified trace, native refinement open |

The [controlled origin](../tests/client/notice_checks.py) keeps the connection open
while waiting to observe client closure. It sends repeated Connection
fields including mixed-case close, and tries the closing hint at three
positions with and without a buffered successor. It also exercises all
99 non-switch informational codes with both HEAD and GET. These scripted
responses isolate recipient behavior. They make no claim that a server
should send an unsolicited 100 or generate unregistered codes.

One [rebuilt C# control](check-interim-close.py) checks the nomination flag
where the close flag belongs. Its gate snapshot remains byte-identical.
Lean rejects the operand and computes a passing guard with a release for
the wrong build. Removing the corresponding checks from Blood and the
compatibility build reproduces the unwanted transmission. A [second
control](check-notice.py) treats 199 as final. In that experiment the
command can report success while assigning the first five bytes of the next
status line to the wrong body. Check the complete output trace.

Reproduce on the direct builds, with exclusive use of port 18093.

```sh
source env.sh
python -m tests.client.notice_checks
python evidence/check-interim-close.py compat
python evidence/check-notice.py
bash verification/prove.sh
bash evidence/check-antt.sh
```

[Recorded controls](interim-close.log) · [Page 34](../walkthrough.html)

## The last slot

The direct upload commands choose a maximum of 16 informational responses.
This is a local resource policy. RFC 9110 §10.1.1 does not prescribe that
count. [Go's read loop](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transport.go#L2120-L2153)
normally keeps 1xx and final response headers under an aggregate byte
limit. A successful Got1xxResponse callback resets the header budget
and the caller takes responsibility for limiting responses. A count
alone gives no bound on header size, elapsed time or callback work.

Our original clients left room for a final response after 16 informational
heads. They also allowed that last read to trigger an upload. With six
bytes queued and an otherwise valid open connection we observed the following.

| Response sequence | Prior builds | Revised builds |
| --- | --- | --- |
| 15 hints, 100, then 200 | Send once, succeed | Send once, succeed |
| 16 hints, then 100 | Send once, fail | Send nothing, fail |
| 16 hints, then 417 | Refuse | Refuse |

[Generation](../tools/generate_expect.py) emits a common limit and the original
six decisions. Every direct upload driver supplies the number of earlier
heads. At exhaustion, the action stops the interim loop. The driver can
still accept 200 for an already completed upload. A 100 cannot pass the
final-status check. This order matters because a write cannot be undone.

[Lean](../lean/BudgetGateIL.lean) checks the complete C# Step instruction
sequence, the numeric bound, status classification and selected
[Upload fragments](../verification/budget_path.py) including the loop counter,
argument loads and branch to SendBody. The trace proof composes the decoded
decision with the existing Lookup proof. Starting pending, exactly one
authorization occurs iff the first non-hint in the first 16 accepted
heads is a grant. This holds for arbitrary finite lists, including those
with no final reply. Inputs model nonnegative machine values on reachable
paths. The Python extractor, metadata resolution, async control between
fragments, reader, write completion and scheduling remain trust boundaries.
[AnTT](../antt/src/Lib.antt) checks noLateGrant and lastGrant for arbitrary
quotas and suffixes in the event model. It does not check the compiled client.

[Loopback checks](../tests/client/grant_checks.py) cover positions 1 through 17,
repeated grants and 417, with and without trailers. They split the final LF
at the boundary and observe bytes as well as the exit code. A short quiet
interval is a test observation, not a timing guarantee.
[Controls](check-grant.py) preserve the six lookup cells and raise the decision threshold and the surrounding interim limit together. Keeping the old loop limit can cancel the new writer before the peer sees it. Lean must reject the C# bound and prove that
the changed decision sends. The changed builds must transmit the six
bytes and still fail. See the [focused log](grant.log). Rust compatibility
results carry no native Rattle verdict.

## Native upload decision

The [Rattle function](../src/rattle/grant/src/lib.rt) takes an already parsed
status, whether the body has been sent and how many interim replies
preceded this one. Its contract covers all valid HTTP statuses. Result
0 waits, 1 releases the body and 2 stops waiting without granting a send.
The sixteen-reply limit is local policy. A final status and a switch
require further processing by the caller.

After building the native target, run
`python evidence/check-native-grant.py`. This reruns the native theorem
and typing steps with the checked logic and core contracts prepared by
Bazel. It requires both modified sources to fail their specific clauses
without producing a theorem. See the [hashes and diagnostics](native-grant.log).
The [Rust compatibility source](../src/rattle/src/gate.rs) is generated from
Lean and has separate tests. No equivalence proof connects the two.
The local theorem leaves parsing, closure policy, counter maintenance,
dispatch and actual writes to the caller.

## Does the contract say enough?

[GrantBridge](../lean/GrantBridge.lean) compares the ten postconditions
extracted from the native Rattle function with the C# Step CIL model.
For any parsed status of at least 100 and inputs in the shared machine
domain, satisfying the contract is equivalent to returning the modeled
C# result. On finite traces, a driver following those clauses and advancing
the count on each nonterminal head issues at most one authorization.
It authorizes exactly when the first non-hint in the first sixteen
responses is a grant. This counts authorizations, independently of
whether the transport succeeds.

The [extractor](../verification/grant_contract.py) translates the small
comparison and implication language into Lean. Its translation, the
mapping of native integers to naturals and the CIL interpretation are
trusted. Lean does not consume Rattle proof terms. The two checks
are the native proof of the source clauses and the Lean proof about
their translation. The compatibility implementation remains separate.

Run `bash verification/prove.sh` for the Lean comparison and
`python evidence/check-native-grant.py` after the native build for the
source checks. The [weakened specification](check-grant-bridge.sh)
drops the clause requiring an unexhausted client to wait on a hint.
Rattle still proves the function meets the remaining clauses. Lean
rejects agreement and checks the ambiguity for 103 Early Hints.

## Waiting in the public clients

The strict upload command above aborts on silence. A [public buffered client](../examples/client#waiting-for-100-continue) may release a body on silence. Reusing a theorem that requires an actual 100 for every send would have ruled out an allowed client policy. The reusable fact from [Expect](../lean/Expect.lean) is the single-use transition. In [ContinueWait](../lean/ContinueWait.lean), the event named `grant` represents either authorized release. The separate predicate `permitted` describes the input prefixes that justify one.

For example, with one informational slot left, a 103 followed by timeout permits sending. A 103 followed by a 100 fails the quota check. A 103 followed by a 200 delivers the response with no upload. Treating a timer as one more informational response would break the first example. Testing the quota before recognizing a final would break the third.

| Question | Check | Boundary |
| --- | --- | --- |
| Which inputs start content? | [ContinueWait.exactly and once](../lean/ContinueWait.lean) for arbitrary event lists and initial budgets, with a [replaceable decision](../conformance/ContinueAdapter.lean) | The parser must reject a closing interim, identify a complete head and signal failures. The transport supplies a truthful timeout. This counts modeled starts. |
| Does each decision match? | [ContinueDecision](../lean/ContinueDecision.lean) checks the seven [native clauses](../src/rattle/outbound/src/lib.rt), the Release CIL for [OnContinueHead](../src/csharp/ClientWire.cs) and matched [Blood IR](../verification/ir/continue_action.template) | The extractor, enum representation, branch interpretation and call sites require review. The comparisons use nonnegative machine inputs. There is no whole-program, optimizer, JIT or runtime proof. |
| Which mistakes are detectable? | Native Rattle rejected sending on a hint and rejecting a final at zero remaining slots. Lean rejected dropping the grant obligation, replacing 100 with 103 in extracted CIL and moving the final cutoff to 201 in extracted IR. | The artifact controls change the proof inputs. The unmodified programs run the wire tests. |
| What can a race change? | [TimedContinue](../tla/TimedContinue.tla) interleaves the first byte, completed head and timer. Its controls violate Once, NoPartial, NoHint and Deadline. | Two ticks, two slots and seven scripts. Weak fairness for work as a whole. The peer finishes started heads. A real clock, stalled parser and scheduler require additional tests. |

[The public client matrix](../tests/library/clients.py) exercises an Expect echo then a GET on the same connection in all nine pairings. [The independent origin](../conformance#waiting-for-100-continue) checks 13 schedules per client including a refusal that withholds content until FIN. A [controlled C# stream](../tests/library/csharp/ClientChecks.cs) suspends the first read and cancels it. The caller must see cancellation and the stream must end at the request head. TCP half-close is unavailable on an arbitrary Stream.

After building the [examples and test applications](../tests/library#client-and-server-pairs), run the following from the repository root with the native toolchains configured.

```sh
dotnet run --project tests/library/csharp -c Release -- client
python evidence/check-upload-decision.py
python evidence/check-native-grant.py --outbound
python conformance/check.py --lean --tlc ../scratch/tla2tools.jar
python -m tests.library.clients
```
