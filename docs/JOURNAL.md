# HTTP/1.1 research journal

[Walkthrough](../walkthrough.html) · [RFC coverage](COVERAGE.md) · [Release evidence](READINESS.md) · [Case ledger](../evidence/CASES.md)

## Can a new server be both safer and faster?

**Yes, for a defined threat model and workload, that is a credible engineering goal.**
We have no evidence that any of these servers already leads. A universal
claim covering every previous implementation, workload and future discovery
would require evidence beyond any finite test campaign.

My bet is on a single bounded parser that returns the exact consumed range,
the remainder and a capability to continue, close or hand off. An optimized
scan can skip ordinary bytes in blocks if it preserves all three outputs
and every error decision of a simple reference parser. This gives us a
specific way to remove repeated scans while preserving the safety argument.
The proposed refinement proof and performance win are open.

A new implementation can also lose ground. Mature servers have years of
work on cancellation, memory pressure and operational failure. A parser
that perfectly rejects ambiguity can still exhaust workers, and a fast
server can shift work to an unmeasured proxy. Kestrel is a baseline and
a dependency in the C# path. Blood uses its HTTP package. Those results
cannot establish what a server written entirely from scratch would do.

The [C17 server](../src/c/README.md#progress-on-issue-333)
gives us an early check on what transfers. The generated tables worked
with a checked C cursor. The portable [pressure schedules](../conformance/README.md#output-pressure-adapter)
passed even when the listener lacked a shared byte budget. Two additional
observations changed the implementation. The ninth concurrent chunked
upload now gets a refusal at admission. The slow-reader check finished
21 of 100 stalled 6 MiB replies under a separate 128 MiB allowance.
Both checks now run alongside conformance. The [reader evidence](../src/c/README.md#what-the-proof-establishes)
has narrower scope than these socket observations. The [C and nginx runs](../bench/scale/README.md#how-many-workers-help-with-four-senders)
show how the worker count affects each workload. A matched native Rattle
comparison and the [paired experiment](https://github.com/davidfowl/wirelab/issues/332)
remain open.

**What would change my assessment**

* Freeze a versioned threat model and contracts before examining a held-out
  set of fixes. Publish misses, false positives, unsupported cases, trusted
  code and independent review. Include legitimate requests to catch a
  reject-everything strategy. Compare identical roles and deployment
  boundaries. A CVE count confounds use, disclosure and years of exposure.
* Require the release binary to preserve the parser, lifecycle, resource
  and serialization contracts. Exercise the whole composition under
  load and cancellation, including proxies and application callbacks.
  Count security outcomes per property, with unresolved cases visible.
* Require those same builds to win a [predeclared benchmark](../bench/README.md)
  at equal response semantics, error budgets and tail latency. A win on tiny
  GETs may disappear with uploads or slow readers. Report the workload
  boundary even if it weakens the headline.

## 01 · A number can hide invalid syntax

**Starting rule.** Bound arithmetic so parsing a decimal length cannot wrap.
[RFC 9110 §8.6](https://www.rfc-editor.org/rfc/rfc9110#section-8.6)
also constrains which octets can form the numeral.

**Observation.** The earlier .NET 8 path accepted a leading sign. After
conversion, 3 and +3 can be indistinguishable. The arithmetic theorem
survived because its premise had already discarded the evidence.
This was a gap in our implementation argument. The RFC already required digits.

**Revision.** Check raw digits and verify the compiled digit predicate
separately from decimal accumulation. With .NET 11 both default and
hooked builds reject +3. That comparison no longer demonstrates that
the hook ran. A temporary hook rejecting 3 while accepting 2 supplies
a discriminating control. [Evidence and limits](../evidence/LENGTHS.md).
Universal invocation remains open.

## 02 · A boundary and a decoder answer different questions

**Starting rule.** Decide framing from the last transfer coding.
**Observation.** Repeated field lines must retain order. A quoted comma
can occur within a parameter. A chain ending in chunked can have a
determinate boundary even when an earlier coding is unsupported.

**Revision.** Compare a five-state scan with a count and final-token
specification. Preserve the decision across grouping into field lines.
Test the tokenizer separately. The theorem assumes valid tokenization.
The local limit on empty list members is a policy choice. The requirement
to close on a request with a non-final chunked coding comes from
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3).
[Implementation differences and upstream tests](../evidence/CODINGS.md).

## 03 · Observing bytes and accepting a message

**Starting rule.** A bounded relay forwards exactly the declared prefix
and retains the rest. That says little about when bytes become visible or
whether a client can accept the result.

**Observation.** A response can deliver every payload byte and still
be incomplete. Withholding the last empty line after a trailer separates
those cases. Waiting for the first two bytes at the receiving application
before supplying the suffix also detects a client that secretly buffers
the entire response.

**Revision.** Keep the relay proof. Add an inductive completion contract
and show the terminal decision agrees for all decoded byte segmentations
with identical end evidence. Lean rejects a mutant accepting chunked EOF.
[The client experiment](../tests/client/download_checks.py) checks three successful and
three interrupted streams on each path. [The proof](../lean/Pump.lean)
assumes the decoder supplied the right event. Proving the transition from
raw wire bytes to that event is the next obligation. A consumer that
already acted on provisional bytes cannot rely on rollback.

## 04 · Correct bytes can still arrive too late

**Starting rule.** Preserve byte order and close after response 100.
**Observation.** The compatibility server passed those checks while a
persistent health request took about 44 ms at the median. Its header and
body use separate writes. With TCP_NODELAY, the median was 19.2 µs in
the same one-lane smoke workload. This is consistent with small writes
interacting with delayed acknowledgments. We did not capture packets to
isolate the mechanism. [Before](../bench/before.csv) · [After](../bench/after.csv).

**Revision.** Retain functional proofs and add a separate latency experiment.
The ordering proof places no upper bound on delay. These short, shared-host
runs support investigating write strategy. They cannot rank native servers.
Next compare coalescing against immediate writes for staged bodies while
preserving prompt delivery for streaming bodies.

## Recording the next result

Append the starting rule and its RFC or local origin, a reproducer, the
observed delta, the changed proof or test, a negative control and the
remaining assumption. Preserve superseded results with their versions.

### Follow-up to 03

The earlier AnTT examples covered EOF immediately after a zero chunk and
one field before success. [The new induction](../antt/src/Lib.antt) covers
any number of data blocks and trailer fields. Resetting the parser to the
body phase after a field now breaks the proof. [Checker output](../evidence/antt-download.log).
These are abstract events. Neither this proof nor Lean establishes that a
native Rattle socket implementation produces the events correctly.

## 05 · The server accepted it. Was the sender correct?

**Starting rule.** Check that the echoed bytes equal the original stream
and that no bytes travel before the upload gate opens.

**Observation.** Every pairing accepted our empty chunked upload with
Expect. The round trip was green. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
forbids the sender from generating this expectation without content.
A tolerant recipient makes a poor oracle for sender obligations.

**Revision.** Read one bounded block locally and select Content-Length 0
without Expect for an empty source. Check the request head independently.
For nonempty streams, classify interim responses and generate a six-cell
decision table from Lean. Hints alone must never release a body under our
wait policy. Another 100 cannot release it twice. Lean and AnTT reject
mutations. [Six source trees](../evidence/EXPECT.md) show why scheduling,
discard, early finals and reuse belong in the specification too.

**Scope correction.** The previous Kestrel and Blood package paths are
comparison implementations. They supplied evidence on wire behavior but
delegated protocol decisions. [Direct clients](../src/README.md) now own
the upload exchange. The earlier confidence in each adapter does not
transfer to a replacement server. This remains a separate proof obligation.

## 06 · The last chunk has a different second delimiter

**Starting rule.** Charge each size line and four more bytes. The first
attempt to explain this as the two delimiters around the data breaks down
for the zero chunk, which has no data section.

**Revision.** The same arithmetic works because the empty line ending the
trailer section supplies the other two bytes. We reserve those bytes when
the zero size arrives. Acceptance must still wait for their arrival.
[Metadata.exact](../lean/Metadata.lean) checks the equation independently of
the accounting loop. The live tests hold payload length fixed and vary
metadata by a single byte. [Source comparison and controls](../evidence/METADATA.md).

## 07 · Move the proof to the executable under test

The earlier CIL checks inspected a Kestrel adapter. A new console program
can contain the same source and still have different compiled instructions
or metadata tokens. We now extract from Direct.dll and recheck the framing
selector and quota methods on that build. [GateIL](../lean/GateIL.lean) additionally
relates the compiled upload lookup to arbitrary classified traces. A disposable
build that treats a hint as permission fails. We still rely on correct
classification and calls. [Direct coverage](../src/README.md).

## 08 · A wrong client can conserve every request ID

**Starting rule.** Delivered requests followed by unanswered requests
must reconstruct the original ordered queue.

**Observation.** We deliberately retired the first request on 103 Early
Hints. The conservation theorem still held. A HEAD followed by GET makes
the consequence visible. The next 200 can inherit the wrong method and
therefore the wrong body boundary.

**Revision.** AnTT now requires a notice to preserve the front request.
Lean independently counts complete final replies before termination and
proves the exact prefix and suffix. Live tests require the whole batch
to be outstanding before supplying any reply. They exercise large HEAD
metadata, a partial trailer and serial recovery after closure.
[Evidence, policy and remaining assumptions](../evidence/OUTSTANDING.md).

## 09 · An empty body can still have an invalid head

A 103 with Content-Length 0 consumes exactly the same number of body
bytes as a valid 103. Our dialect path initially accepted both. Its
framing decision correctly returned empty, but we had no independent
test of the field prohibition at that boundary. The new guard separates
those obligations and all three clients now reject the invalid head.
A response to HEAD or a 304 can still carry a 100-digit representation
length without allocating that many bytes. [Rules and evidence](../evidence/OUTSTANDING.md).

## 10 · The last HTTP byte and the first opaque byte

**Starting rule.** Transfer the connection once the switching response
is accepted. Source review showed that the socket alone is insufficient.
Go retains the buffered reader, Node delivers a slice, and nginx checks
its existing input buffer. Dropping buffered bytes can silently lose
the first message of the new protocol.

**Revision.** Transfer the untouched suffix in order and permanently
leave the HTTP loop. [Lean](../lean/Handoff.lean) proves an exact delimiter
boundary across byte splits. [AnTT](../antt/src/Lib.antt) checks the last
CR and LF separately after abstract header lines. Switching on the CR
sends a spurious LF to the next owner. Both proof controls reject that
change. The live tests withhold LF, then send it together with a prefix
containing bytes that look like HTTP. [Trace and source review](../spec/HANDOFF.md).

**Compiler feedback.** Blood rejected the first client implementation
with `linear_not_consumed`. A failed read could bypass joining the
concurrent sender. The new version records the receive result and joins
the sender before deciding success. The linear check establishes that
the task handle is consumed. A blocked local input stream can still
prevent that task from finishing, so cancellation remains open.

## 11 · Validating Host and choosing a destination

The original Lean model handled four target forms while two direct
listeners only handled paths and one fixed tunnel target. We found this
gap by applying the comparison tests to the direct servers. The nginx
code separates a previously selected destination from the presence of a
Host field. That distinction mattered in Blood, where the buffer used to
store Host now sometimes holds an authority from the request line.
An independent flag records whether a valid Host actually appeared.

We added [46 live cases per server](../evidence/target-live.log) and a
[compiled selector proof](../lean/AuthorityIL.lean). Changing the selector
to return Host unconditionally still satisfies the origin-form theorem.
The absolute-form theorem catches it. [Lean](../evidence/target-cil.log) and
[AnTT](../evidence/target-antt.log) each rejected that change in their
respective domains. This improves the evidence for one routing decision.
It leaves the parser and the wiring from parser to selector outside the
proof. [Comparison sources and profile](../spec/TARGETS.md).

**A second view of the same request.** Reviewing Apache's vhost code
revealed a gap even after the first routing theorem passed. The Rattle
head could return the chosen authority through one property and the old
Host through its fields. The fixture used the right property, so all 46
requests passed. We added a projection invariant, changed the ordinary
request reader, and tested both views at every buffer capacity for a
sample head. Keeping the stale value now fails a Lean negative control.

## 12 · A boundary does not imply a decoder

A request ending its transfer-coding list in chunked can have an
unambiguous end and still contain bytes the application cannot use.
Our direct C# and Blood implementations originally rejected every chain
apart from a single chunked value. The new scanners distinguish a
framing error from a valid chain that needs another decoder. That
distinction also decides whether the client should begin sending data.

**What the proofs missed.** Removing one check in a temporary C# build
changed the first response from 501 to 100. The coding and framing
proofs still passed. We generated a third lookup for decoder availability
and proved the composition for any token list and length classification.
Lean now rejects a changed lookup that invites the unsupported upload.

**What remains.** Removing the caller's check again left all three
lookup snapshots identical. The [live negative control](../evidence/cap-live.log)
caught the difference. This narrows the next verification task to proving
how the caller handles the result before its first write. The [source
study and experiment](../evidence/CODINGS.md) distinguish the implementation
error from the additional list and resource policies we chose.

## 13 · What counts toward a section?

We had agreed on a line limit without agreeing whether it included
CRLF. The dialect reader counted delimiters within an 8,192-byte start
or chunk line, used a separate 32 KiB field budget, and did not impose
the same per-field cap. C# and Blood counted 8,192 content octets and
included delimiters in a 65,536-byte total. We chose the latter policy
for the direct services. These numbers come from the project.

We wrote the [accounting rule](../spec/SECTIONS.md) as a sum, then proved
it equivalent to debiting remaining bytes and field slots. Removing one
byte from the final charge breaks the [Lean](../evidence/sections-control.log)
and [AnTT](../evidence/section-antt.log) proofs. Stopping the count debit
also breaks Lean. A one-byte excess and a missing terminator are different
failures. Both must keep a staged client from publishing partial success
and a server from accepting the next request. The models still rely on
the parser to report each field at its actual width.

**Implication for the research claim.** Exact resource accounting closes
a specification gap we introduced ourselves. Host precedence and chunk
delimiters already have wire rules. Proving a chosen limit and enforcing
an existing rule answer different questions. Neither result measures a
change in vulnerability incidence or throughput.

## 14 · Can the caller get around a proven guard?

We kept the three lookup snapshots fixed and changed the C# caller in
three builds. Each build invited a body the server could not decode.
Each needed a different proof check.

* Discard the decision. The compiled caller no longer throws on a nonzero status.
* Jump around the guard. The original guard instructions still exist.
  A second entry path reaches the invitation.
* Invert the unsupported flag. The branch and paths still look right,
  but the call received the opposite answer about decoder availability.

The [new proof](../lean/CallerIL.lean) checks a 39-byte slice in the
compiler-generated state machine and a predecessor graph leading to
the invitation write. The [experiment](../evidence/CALLER.md) gives the
exact offsets and assumptions. We can now reject all three changes.
The parser could still supply a wrong classification, or the state
machine could associate it with the wrong request. Neither the
method checks nor this local proof close those gaps.

## 15 · Receiving a trailer is different from publishing it

The three direct readers consumed trailers and discarded them. That was
enough for a boundary test, but an application could not inspect the
fields. Kestrel has an explicit availability flag. Go distinguishes
reading a trailer from draining data. nginx creates the outgoing trailer
block when it finishes the body. We added ordered, separate trailer
storage and a [negotiated round-trip fixture](../spec/TRAILERS.md).

A client can see the entire payload and two complete field lines while
the message is still incomplete. When the final LF is withheld, no
trailer may be published. When the LF arrives with a following request,
that request must keep every byte. Lean proves the model's line order,
name and value recovery and exact suffix. AnTT rejects even a partial
list on abort. All nine pairings passed three payload shapes. This does
not establish a general field registry or a verified implementation
of the normalizer.

**Proof maintenance.** The new fields moved the compiled C# decoder
lookup from byte 1418 to 1660. Extracting the metadata and predecessor
graph again preserved the caller proof without a source edit. The three
incorrect builds still fail at the intended checks.

**Composing the proofs exposed another assumption.** Our old chunk
decoder consumed an empty line directly after the zero-size line. A
serializer supporting trailers needs to hand control to the section
reader at precisely that point. The [composed model](../lean/TrailerBody.lean)
makes this handoff explicit. It proves the old wire format is preserved
for an empty list. A decoder that drops the first byte of the section
fails the proof even if payload bytes still round-trip.

## 16 · A preference can span several lines

[Go's reverse-proxy test](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/httputil/reverseproxy_test.go#L125-L132)
provided a counterexample to our own implementation. Our three clients
sent the same simple opt-in. All nine pairings worked, yet every server
missed a valid opt-in in a mixed list. This was a gap in our specification
and tests. RFC 9110 already describes a list.

One tempting fix splits on commas. A parameter containing
`"a,trailers,b"` shows why that grants permission incorrectly. Another
fix stops on the first match. A later invalid weight then escapes our
strict rejection policy. We now validate the whole list with the existing
quoted-parameter scanner and keep preference state separate from framing.

[The proof](../lean/Preferences.lean) separates exact weight syntax from
membership after tokenization. AnTT checks that invalidity survives any
prefix and suffix. [Tests and limits](../spec/TRAILERS.md#negotiating-trailer-delivery)
record where the model ends. Running all 1,117 valid weight spellings
still leaves arbitrary invalid inputs and scanner refinement to prove.
The portable lesson is to vary the sender independently of the receiver.

## 17 · A correct body can still have an incomplete response head

Our interoperability tests accepted responses with no Date because the
clients did not depend on it. [RFC 9110 §6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
requires it even for an empty 204, a 304 and a successful CONNECT when
the origin has a clock. The Rattle writer missed all of these. This was
an implementation omission and a coverage gap in our model.

Kestrel tests distinguish a valid string from a fresh value. nginx makes
the limits of a four-digit year explicit. We chose a per-response sample
and added a [calendar model, executable controls and wall-clock checks](../spec/DATE.md).
The forward enumeration caught a deliberately invented leap day in 2100.
The month inverse proof failed on a one-character change that assigned
the first day of a new month to its predecessor.

Sampling and formatting on every request may cost throughput. A future
cache experiment should retain the refresh check, define tolerable staleness,
and account for clock adjustment. Earlier throughput samples predate this
change and cannot compare the updated implementation fairly.

## 18 · Two Expect lines and one permission to upload

[Go's tests and the nginx source](../evidence/EXPECT.md#which-request-heads-qualify)
suggested checking unknown expectations and bodyless requests separately.
The RFC adds a subtle requirement for our implementation. A list can
span lines or put multiple members on one line. Our former whole-value
comparison made those two representations behave differently.

We now parse first, then decide once per complete head. Choosing 417
for a supported grammar with an unknown member is project policy.
The proof asks whether the first unsupported expectation survives every
later member. A single changed table entry made a live C# build invite
the upload after an unsupported demand. Lean rejected that transition
in the compiled code. The earlier client proof still passed, as it
should. The client can correctly obey an invitation the server was wrong
to send. This is why both sides need independent contracts.

The proof still begins with classified members. A failure to recognize
a comma inside quotes belongs to the parser and needs its own proof.

## 19 · A retry belongs to a request, even across several sockets

Previously the direct clients recovered a closing reply but abandoned
the whole pipeline on silent EOF between replies. [Go's transport tests
and the RFC](../evidence/RETRY.md) distinguish idempotence, rewindability,
connection history and the point of failure. We added a narrow retry
for bodyless pipelined GET and HEAD when no byte of the next response
has arrived. Partial messages remain terminal.

The first retry can succeed yet erase the history needed by the next one.
Send four requests. Only the first gets a reply. Retry 2 serially and
receive a closing response. If the client remembers only that short
window, the next loss tricks it into sending 3 a third time. We reproduced
that with a changed C# binary. The actual client retains the largest
issued end. The previous queue proof tracked which requests finished.
It needed a second invariant to bound how many times an unfinished request
could be attempted. Lean checks two compiled methods and a serial recovery
model. The proof still depends on the caller obeying that discipline.

## 20 · What does the next CRLF mean?

Reading [Go and Kestrel's tests](../evidence/LINES.md) exposed a distinction
our original canonical chunk proof did not express. The first CRLF can
be data, the next can be a required delimiter, and a third can end a
field section. Their octets alone do not determine their role. In the
direct C# and Blood readers the old check for an empty line could wait
for an entire line even after one ordinary byte made success impossible.

The new grammar takes a content limit. Set it to zero immediately after
a chunk payload. The proof now covers arbitrary octets and suffixes and
checks the decision method in the .NET 11 assembly. One altered cell
allowed bare LF. Both builds passed the positive example, but the changed
build returned 200 where the original returned 400. The compiled proof
failed. The remaining gap is positional. Starting this proven operation
one byte too late could still corrupt the stream.

We also retained version entries for the twelve selected records.
Vendor-specific comparisons, wildcards and unknown endpoints make a
blanket version-based claim unsound. The evidence still supports no
estimate of CVEs prevented.

An earlier regression run compared assemblies built across a source
change and correctly stopped when their metadata differed. We restarted
from consistent inputs and retained the original comparison check.

The [unused-body tests](../evidence/DRAIN.md) also found a permitted difference at EOF. C# closes silently. Blood and the dialect return 400 before closing. Requiring one identical status would hide the actual obligation to retire the connection.

## 21 · When is a different version compatible?

Our equality check against HTTP/1.1 had combined three decisions. It treated a malformed spelling, an unsupported major and an unfamiliar minor alike. The [Kestrel, nginx and Go sources](../spec/START-LINES.md) made the distinction visible. We separated syntax from receive policy and kept transmission fixed at 1.1. A higher minor in the same major now gets ordinary framing and can share a connection with a subsequent 1.1 message.

The same distinction applied to status codes. A three-digit number can be outside the HTTP range. A number inside it can be unfamiliar. We checked both directions of decimal conversion against a canonical encoding, then replaced the arithmetic in the Lean reader with an interpreter for the compiled C# method. That still leaves the caller responsible for checking the actual bytes. The remaining gap is particularly visible in the client API, which currently reports invalid numbers as protocol failures instead of providing 5xx-equivalent handling.

This is an example of an underspecified receiving policy. The tests and proofs narrow what can regress. They provide no estimate of field failures or security advantage.

## 22 · A 405 that recommends the method it refuses

The [upstream comparison](../spec/METHODS.md) exposed a missing distinction in our handlers. We were returning 404 for an unknown path, a disallowed method and an unimplemented method. We added a capability list independent of the dispatch table. Resource OPTIONS and 405 use the same list. If a client is waiting for 100 and the route already refuses the request, we send the final status and close. Otherwise the server validates unused content before reuse. C# and the dialect now discard that content as it streams, matching Blood's behavior.

We then changed one string in a rebuilt .NET assembly. The compiled routing lookup and all twenty cells remained byte-for-byte identical. POST to /health still got 405, yet the response advertised POST. This was an implementation defect introduced deliberately to test coverage. We added a second proof over the compiled Allow lookup and its string array. Lean now rejects that build. The caller can still select the wrong row or omit the header entirely, so the socket oracle checks the actual field and the next response.

A separate experiment went wrong. Two concurrent checks shared a port, and a test expecting 501 received 100 while another run was exercising the deliberately altered caller. A successful connection proved that some listener was ready. It did not establish which executable answered. We added a shared per-port lock plus an exclusive bind check before launch, verified that a foreign listener fails setup and repeated the affected checks. These measures coordinate cooperating local runs. They do not authenticate a process against arbitrary interference.

## 23 · A bodyless response can be perfectly framed and still be wrong

Our original /status/304 fixture answered an ordinary GET with 304. It tested the next boundary while bypassing the rule that justifies the response. The direct route now serves a current representation. The pipeline test asks for revalidation with If-None-Match. Date and ETag survive a 304 when they would have appeared on the 200. We kept the comparison applications separate.

The [source study](../spec/CONDITIONS.md) led to a three-step experiment.

1. We used a tag containing a comma to force the reader to distinguish content from a list separator. We checked the single-tag grammar in both directions, including the untouched suffix, and tested every possible interior octet. A deliberately altered compiled classifier that allowed a space failed the proof.
2. The next proof related a scan of an arbitrary list to the existence of a matching tag. We added the difference between an untagged representation and an absent one. The star condition can tell them apart. We generated the precedence decisions and checked the compiled C# lookup.
3. Both lookup snapshots still passed when we deliberately changed the argument to the If-Match reader. A weak candidate had become sufficient. The response changed from 412 to 304, and both builds preserved the next response. We extracted the two argument sequences from the compiled async caller and checked the literal comparison mode at each site. The changed build now fails [TagCaller.comparison](../lean/TagCaller.lean).

[The recorded experiment](../evidence/conditions.log) illustrates how an observation changes the proof obligation. A caller can still pass the wrong value through the expected local, or a representation can change without its validator being updated. Closing those gaps will require a link to field parsing and an application contract for representation identity. This experiment uses a static value and no shared cache. It establishes no reduction in CVEs.

## 24 · A proof that cannot see the clock

The [comparison checkouts](../spec/VALIDATORS.md) led us to two questions.
Does a passing If-Match turn off every date test? What does a two-digit year
mean at the instant exactly fifty years from now?

The first question changed the data model. Each tag test needs three states.
A missing condition and a successful condition both allow progress, but only
the missing one delegates to the paired date. We proved the ordering in Lean,
checked both compiled lookups together and added AnTT examples that would
fail if an older date could undo a successful If-Match.

The second question exposed a limit of those proofs. Freeze the parser clock
at 1 March 2026 12:34:56 UTC. Using only the year keeps 2076 one second too
long. Changing the comparison to strict rolls back to 1976 one second too soon.
Both changes preserve the decision tables. We extracted the small arithmetic
method, bounded its intermediates and made the branch part of the Lean check.
The strict variant now fails both there and on the wire.

The remaining gap starts before that method. A reader could pass the wrong
month, misread a digit or consult an inaccurate clock. One representative
time on every calendar day gives useful coverage while leaving those obligations
open. This experiment identifies a missing input contract. It cannot estimate
how often real deployments get dates wrong or predict a CVE reduction.

## 25 · Can a satisfiable range return no bytes?

The first tempting rule was that a range is satisfiable exactly when its slice
has positive length. RFC 9110 §14.1.2 gives a counterexample. A request for the
last byte of an empty representation is satisfiable. The slice is empty.
[The corrected theorem](../spec/RANGES.md) needs a nonempty representation
to make the equivalence true. We keep the overstatement as a negative control.

Clipping a decimal as it arrives looks attractive for bounding arithmetic.
It preserves the selected octets but can erase the evidence that two large
offsets are reversed. The implementation will need both a validity decision
and a bounded offset. The range work is currently at the model stage.

## 26 · How a limit erased an ordering error

The [range implementation](../spec/RANGES.md) exposed a choice the slice theorem
could not settle. At length three, clipping turns both 99 and 98 into 3.
The reversed member in `bytes=1-1,99-98` then disappears as unsatisfiable.
A rebuilt C# origin returned only `k`. Our chosen invalid-set policy required
the whole representation. The compiled status table was identical.

We separated numeric validity from storage. Strip leading zeros, compare
significant lengths, then compare the digits left to right. Lean proves this
comparison agrees with unbounded numbers for every list of decimal digits.
Clipping remains useful when selecting the actual bytes. The proof still
assumes the reader supplies the right digits.

At the other end, a 206 with two bytes could describe positions 1–2 or 8–9.
The first client output format discarded that distinction. All three clients
now report the actual inclusive interval and stage the payload until the
decoded length agrees. The [delivery proof](../lean/ReturnedRange.lean) relates
each output index to its requested position. A proof about these indices
cannot certify that an origin supplied truthful content. The client still
needs a strong validator before combining stored intervals across responses.

## 27 · Counting bytes is necessary and insufficient

A streamed read can return every requested byte before it learns that the
trailer section was incomplete. Go tests this explicitly. For our bounded
range command we chose to withhold all output until framing finishes. The
cost is buffering. A user who needs a streaming API must also receive an
unambiguous final success or failure signal.

[Three changes](../spec/DELIVERY.md) made the gap between two proofs concrete.
The first changed the inclusive length. The other two left the length
predicate intact and changed the branch or the offsets passed to the writer.
Proving just the predicate would miss both. The C# publication decision now
sits in a synchronous method. We check the method and its caller together,
then use the independent byte contract to explain each counterexample.

The resulting proof reaches the call to Emit. We still trust the supplied
field values and must show that every path into this code awaited a successful
body read. In tests all three clients stayed quiet after the payload, after
the zero chunk and just before the final LF. The observation interval is
finite. It cannot prove that all schedules are safe.

## 28 · The inventory depends on the vocabulary

The original screen covered common framing and message-boundary terms. It
missed the published [Apache and nginx range cases](../evidence/RANGE-BUDGET.md).
We expanded the vocabulary and reran the same archive. The 1,209 prior
candidates were preserved. Of 99 range matches, two already had another
signal, leaving 97 additional records to consider. We mapped the two that
motivated the revision. They cannot serve as an independent recall test.

These records teach different lessons. Apache's record describes a resource
problem where HTTP gives guidance and the implementer must choose enforceable
limits. The nginx record describes an arithmetic failure. The current HTTP
specification explicitly addresses large decimal numerals, but the record
does not tell us which intermediate overflowed. We should review each
arithmetic boundary without claiming our decimal proof covers that incident.
The ledger now separates the hypotheses, evidence and missing work.

## 29 · Three requested bytes, 129 sent

The first range tests could never reach our 64-octet refusal boundary.
Changing the fixture to 130 octets exposed a distinction the original hull
theorem omitted. A streaming decision can depend on the order of the same
three ranges. A bridge in the last member arrives too late to reverse a
refusal. [Two concrete requests](../spec/RANGES.md#when-the-order-of-members-matters)
now serve as Lean examples and loopback tests.

The tighter theorem bounds the cost of a successful scan relative to the
requested lengths. The independent oracle checks every prefix against the
missing positions. Across 1,314 lists per build we received 104 full
responses, 1,185 partial responses and 25 unsatisfiable responses. This
leaves an engineering choice open. Coalescing saves MIME headers at the
expense of extra content. Measuring that tradeoff requires a workload and
a multipart implementation. The proof cannot choose the fastest policy.

## 30 · A valid symbol in the wrong production

The nginx IPvFuture examples made our previous URI profile visibly
incomplete. They also show why a generic host character predicate loses
information. A comma can appear inside a bracketed IPvFuture address. A
percent escape can appear in a registered name but is invalid in that
address. We wrote a grammar based on concatenation and proved that a
six-state scanner accepts exactly the same inputs. The C# lookup proof
now reaches the emitted instructions and all 768 table entries. Changing
one entry changed both live authority paths and broke the proof.

The exercise also separated optional URI ports from CONNECT ports. The
latter require digits. [Page 29](../walkthrough.html) and the
[authority notes](../spec/TARGETS.md) distinguish recognizing a literal,
preserving its bytes and resolving it. Our loopback services do the first
two only.

## 31 · A theorem that stayed true through a bug

Our initial CONNECT checks asked whether a tunnel could open. C# and Blood
rejected a forbidden destination before reading Host, returning 403 even
when RFC 9112 requires 400. The former 4xx test passed both builds.
[Port.sameGrant](../lean/Port.lean) proves why a binary decision could never
distinguish the two modeled orders. We needed to specify the reason as well.

After moving policy behind validation, we rebuilt both earlier orders and
replayed four requests. The same C# selector and literal lookup snapshots
gave different responses in three of them. The [results](../evidence/literal.log)
show a gap between a verified component and the service using it. Page 30
lets the reader remove Host and see the difference. This was a defect in
our own prototype and an omission in our original contract. It supplies no
evidence of a historical CVE prevented or of a change in incident rates.

We then checked the actual C# caller. The [control-flow proof](../spec/TARGETS.md#compiled-ordering)
follows all exported predecessors of the destination refusal back to the
Host branch. Moving the refusal earlier breaks the theorem while keeping
the two component snapshots identical. This narrows the gap to the state
of the Host slot, the exception path and the final HTTP write.

## 32 · One field, two questions

Our literal comparison rejected a case variation that the Go tests
explicitly exercise. A tempting fix was to search the entire list for
a supported protocol. That works for the server. The same search in a
client would silently authorize an additional layer.

Of 75 deliberately chosen lists, 25 were usable offers and unacceptable
selections for this fixture. This is a test design result, unrelated to
how often this happens in practice. We now generate one summary table
and prove two different readings of it. [Both controls](../spec/HANDOFF.md#offers-and-selections)
matter. Lean caught a bad cell. The second build kept every lookup byte
and used the wrong predicate. Initially only the wire test caught
that error. We then checked the getter and the actual 101 branch. The same
mutation now fails in Lean at the call target. That still leaves a concrete
question for the next proof. Did the parser store the right summary across
each asynchronous read?

The [h11 dual-proposal test](../spec/HANDOFF.md#which-owner-gets-the-suffix)
also made us distinguish an authorized stream with zero buffered bytes
from a refusal. Both can produce an empty byte trace. We now model the
result as an optional stream and check ownership over any finite list of
read buffers. This is a composition of the branch check and the delimiter
model. The socket loop still needs its own refinement argument.

## 33 · What the first search missed

Adding the words used in handshake descriptions found 96 more records
in the same archive. One selected case was already a candidate. The other
was invisible to all six earlier signals. A larger list alone tells us
little about completeness. The [two records](../evidence/SWITCHES.md) gave
us a useful experiment. Keep both response fields identical and change
only the status or the request that preceded it.

The handoff theorem already covered the first change. It said nothing
about the second because an ordinary request never called that method.
We checked the ordinary status guard separately and replaced its constant
in a temporary build. The changed client silently consumed 101 as an
interim response and published two subsequent replies. Lean rejected
the altered guard. Following the call sites expanded both the proof and
the vocabulary used for the historical review.

The coverage gap now has a precise form. We need to prove that the
request emitted on the wire determines the reader used for its reply,
including after interim responses, retries and pipeline advancement.

## 34 · The error arrived five bytes too late

We changed which pending method the reader selected and paused the
server five bytes into the next status line. The .NET client had already
written `HTTP/` to stdout. The exit code would eventually report failure.
The application could have consumed those bytes by then.

[Two other changes](../evidence/OUTSTANDING.md#before-the-client-reports-failure)
produced the same output, including one with a correct queue and an
incorrect 304 comparison. We extended the proof from counting finals
through the compiled method arguments and status tests to the selector.
The novel test obligation was to examine what the caller could already
observe **before** allowing the message to finish.

## 35 · The closing 100 was our bug

At first we deliberately tested that close on a 103 would be remembered
while the client read the final response. All three builds passed. Reading
the sender and receiver clauses of §9.6 side by side showed that the test
itself expected the wrong behavior. The response containing close already
ended at the blank line. On a 100 this mistake permitted an upload.

We preserved the earlier binaries long enough to observe the difference.
Six bytes went out before the fix. Zero went out afterward. With an open
100 both revisions sent six. A [changed caller](../evidence/EXPECT.md#when-continue-means-stop)
also released the body while the old compiled table proof still held.
The stronger theorem now includes the termination decision. This is an
implementation defect that the earlier local specification failed to
capture. The RFC text was available throughout.

The result argues for independent review of the properties themselves.
Agreement across three implementations, a green test and a machine-checked
component were compatible with the same mistake. This evidence cannot
rank our server by security or speed.

## 36 · One more read, one too many writes

We proved a pending upload releases only on Continue and only once.
That statement still allowed the send at a point where the client
could no longer read a successful final response. The extra read
reserved for a final head doubled as permission to act on a 17th
informational head. Three clients agreed and returned the expected
failure status. All three had already sent the queued six bytes.

We kept the six cells intact. We moved the quota check ahead of the
release decision and made every driver pass the number of prior heads.
The proof now asks which prefix can authorize a write. The last allowed
grant must still work. A policy that denies every upload would satisfy
the safety half and fail the other half.

[Page 35](../walkthrough.html) removes one hint. The [experiment](../evidence/EXPECT.md#the-last-slot)
checks both paths on the wire, including trailers. The changed C#
assembly has an identical lookup snapshot, so the old proof still
succeeds. Checking the compiled caller and Step adds evidence for the
new property. The proof still assumes the read loop supplies one accepted
head per transition and control reaches the checked code normally.

This was our implementation defect against a local resource policy.
It adds no CVE to the ledger. When comparing servers, specify the unit
of a budget, who consumes it and which effects it must precede.

## 37 · All the payload had arrived

The Go tests cut the input before each byte of a complete chunk stream.
Kestrel checks what a pending application read sees on shutdown. The
nginx tests use a later request to expose the boundary. Combining those
ideas gave us [three observations at each cut](../spec/STREAMING.md#every-cut).

A first draft used the expected payload alone. That misses a distinction
on page 36. After 46 wire bytes the application can see all 26 payload
bytes. Another byte is needed before the connection can be reused. Lean
now proves the property for every proper prefix of a body accepted at its
end by the batch decoder, under the model’s grammar and fuel assumptions.

The [earlier discard result](../evidence/drain-before.log) was permitted by
the RFC. We chose a common local response policy to make the three
servers predictable for callers. C# now turns premature body EOF into a
400 before final commitment. Moving that decision to the generic socket
reader would risk sending a reply on idle EOF. The catch belongs around
the body operation. A 100 keeps the error path available. A 200 closes it.

The proof moved from assuming a trustworthy completion event to checking
bytes in a restricted grammar and compiled response selection under
explicit assumptions. Connecting those two pieces still depends on the
actual pump raising the expected exception. The socket tests exercise
that connection. They do not establish it for every possible execution.

## 38 · When is a quote a delimiter?

The [Kestrel examples](../spec/EXTENSIONS.md) made us ask what should
happen after any number of backslashes. In a quoted extension, every
pair represents one literal backslash. A remaining backslash consumes
the next quote. Stopping at that quote can turn an unfinished value into
an accepted size line. This matters even for a chunk of size zero.

We wrote the grammar separately from the transition table. Lean checks
their agreement on arbitrary byte lists using a shared classification.
It also checks the compiled C# lookups. AnTT checks the parity argument
on events. Changing the end of line transition let an unfinished value
through on each tested build. The C# lookup proof failed as expected.
The new [round trip](../lean/ExtendedBody.lean) carries extensions through
data chunks, the last chunk and populated trailers. Splitting its emitted
fixture at all 78 positions exercised the socket readers. A sender's
writes do not determine the segmentation observed by a TCP receiver.

## 39 · Which function did we prove?

The Lean table and the Rust compatibility tests told us little about
the native Rattle proof path. We wrote a [total function](../src/rattle/grant/src/lib.rt)
with ten postconditions directly in Rattle. Changing one comparison
invalidated two claims. Returning permission twice invalidated a different
pair. The [recorded failures](../evidence/native-grant.log) name the exact
clauses. This is a useful review technique because it shows which change
each requirement can detect.

There are three separate questions left after a successful local proof.
Does the build link that function? Does the caller count earlier replies
correctly? Does the transport send only what the function permits?
A dependency audit can address the first question. The other two require
reasoning about caller state and effects. Even the right count is only
part of the decision when an interim response requests closure.

## 40 · The proof passed after we deleted a requirement

We left the upload implementation alone and removed the obligation
to wait on a hint. Rattle could still prove the remaining clauses.
What did the weaker contract allow? For a first response of 103,
both waiting and stopping satisfied it. A client could abandon a valid
upload before the next 100 and still pass that proof.

[Lean checked both answers](../evidence/grant-bridge.log). With the clause
restored, Lean showed the translated contract uniquely determines the
C# decision for every parsed status in the shared domain. This suggests
a useful review practice. Change the code to test whether the proof
detects a defect. Then change the specification to test whether a
separate requirement detects the missing obligation.

## 41 · Field boundaries are not coding boundaries

What if the three implementations see the same coding list partitioned
three different ways? We had a one-token transition proof and a table
of 48 framing decisions. Neither alone answered the question.

[The joint theorem](../evidence/BLOOD-IR.md) lets each implementation choose
a different partition. The only shared inputs are the ordered sequence of
classified tokens and the length category. Two occurrences of chunked
force rejection, even when they arrive on different field lines. Changing
order can change the answer. The next gap is proving the raw field readers
produce those same tokens, including quoted commas and empty elements.

## 42 · The status was right and the socket reset

We checked every two-write split of several repeated fields. One Blood
run passed the response checks and failed on the very last read. That
turned [RFC 9112 §9.6](../spec/TEARDOWN.md) into a separate transport
requirement. All three staged listeners now half-close their output and
discard a bounded amount of late input. This discard can never license
another request. We also held client write sides open to check whether
every worker could get stuck waiting for a peer.

Lean checked bounds on a model of the closing reads. The loopback test
checks the actual socket. Neither establishes that the peer always gets
the response under arbitrary scheduling. That distinction matters to
any claim about reliability or security.

## 43 · Ten seconds since when?

The socket timeout in the Rattle listener applied to one blocking read.
A client could make progress while an entire head remained incomplete.
In a loopback check one extra write kept the request open past thirteen
seconds. We moved the clock to the start of each HTTP read phase and
kept the existing unread buffer across phase boundaries.

[The staged checks](../evidence/phase-staged.log) exercised every worker in
each listener. The next question is how much work we permit between time
checks, especially when writing to a slow peer. A bounded read phase
alone cannot answer it. This is another reason a verified line parser
alone would be insufficient evidence for a production server.

## 44 · The search terms were part of the specification

The initial metadata screens did not select three historical Node.js
records about time and availability. Our question had been which bytes
belong to a request. A second question is how long a server will wait
for those bytes. The [additional screen](../spec/TEARDOWN.md#screening-for-missing-requirements)
added 72 candidates. The [case ledger](../evidence/CASES.md) now includes
three timing cases and a fourth case about CR without LF.

All three listeners retired an incomplete second head despite a partial
write five seconds in. That experiment was inspired by Node's test.
The test also highlighted a policy difference. Node expects a 408 in
that scenario. Our listeners silently retire the connection.

## 45 · What belongs to the field value?

A colon is illegal in a field name. Inserting one into the middle of a
name still leaves a perfectly valid field line. The name now ends
earlier and the original colon becomes part of the value. The tests
need to distinguish a byte's position from its role in the parsed message.

The [field proof](../spec/SECTIONS.md#from-line-decisions-to-a-complete-field-section)
preserves repeated names, optional whitespace and byte order. This let
us specify an exact round trip before normalization. A normalized map
would lose those distinctions. The model also pins down the two bytes
required for the last empty line. Forgetting either the name restriction
or the last byte broke a different theorem.

## 46 · A faster decision still needs the same proof

The Blood compiler emitted a local 512-byte table in the line step.
The range version used five byte comparisons. We kept the first version
as a benchmark reference and asked Lean to verify the comparisons in the
new compiler output. Both versions satisfy the same raw field theorem.
Changing the expected byte after CR makes the new proof fail.

The [paired measurements](../bench/README.md#blood-line-scanning) showed
lower process CPU time for the isolated range checks on each input.
The server trials were much noisier. On the binary echo workload each
build won four times. We adopted the simpler branch code based on the
local CPU result and preserved proof coverage. The measurements leave
the server-wide speed question open.

## 47 · When both hops count the wrong thing

What would catch a missing ownership rule? We [modeled three actors](../tla/README.md)
and gave the proxy and client separate counters. Either can retire on a 103
without exceeding the number of requests sent. With ownership enabled, TLC
catches that first mistake. With only counter bounds and progress checks,
TLC finds a later deadlock. A final reply is waiting and the receiver thinks
it has nothing left to read. All six bounded response histories passed on
each native client. This tests one projection of the model onto the wire.

## 48 · When the requirement is too strong

A tempting requirement says a rejected upload must never send a body.
[TLC found a counterexample](../tla/README.md#whose-decision-allows-the-upload)
with unchanged actors. A proxy grants permission, the origin rejects,
and the client receives only the grant before sending. Our earlier tests
covered refusal before permission. That ordering matters. The revised
client requirement refers to the replies it has consumed. A second 100
cannot authorize a second copy. The model also caught a proxy that waited
for the body before passing on the grant. Neither hop can progress in
that scenario without a timeout or external intervention.

## 49 · Can we repeat the build in another directory?

The [Blood replay](../evidence/blood-repeat.log) compiled the same 33 inputs
in two fresh project directories, compared the native bytes and checked
all 48 decisions against Lean. The verification script installs that
checked binary atomically. The [.NET replay](../evidence/dotnet-repeat.log)
compared all five Release outputs with the project path mapped to a
stable source path. The two clean roots matched and the normal project
produced the same DLL. [These hashes](../evidence/tlc-builds.log) identify
the clients that passed both sets of model histories. The experiment
holds the host and toolchains fixed. Rattle still needs a comparable
clean-build experiment. An earlier mismatch between Blood workspaces
with different build histories remains unexplained.

## 50 · All data arrived. Did the message finish?

[Go's TestBodyReadBadTrailer](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/transfer_test.go#L19-L43)
returns both halves of foobar before the trailer read fails. This is
expected streaming behavior. Our streaming echo can likewise send the
payload before knowing whether the upload will finish. It must withhold
the terminal response chunk on truncation. Our buffered pipeline client
has a different promise. It publishes a response only after the complete
message has arrived. We now check both directions at every byte cut of
a repeated trailer section. [Model, proof and controls](../tla/README.md#can-the-next-exchange-start).

## 51 · A relay has two header boundaries

Go retains a buffered reader, Node hands off a slice, and nginx checks
for unconsumed request bytes. [The comparison](../spec/HANDOFF.md) suggested
a test where a relay already holds opaque bytes before the second hop
switches. We chose a marker beginning with a complete HTTP status line.
A successful handoff must preserve those bytes as data. Losing the prefix
can leave the entire exchange looking successful. That is why the
[model](../tla/README.md#who-owns-bytes-after-a-switch) checks output equality
in addition to eventual completion.

## 52 · A perfect boundary can hide a corrupt body

Our first TLA+ receive rule accidentally required the next request token
on every read. TLC deadlocked on an empty message. After we grouped the
condition correctly, the model passed. Then we deliberately swapped two
payload bytes. Length, progress and the start of the following request
were still correct. We added byte order as a separate invariant.
[Lean and TLC controls](../tla/README.md#does-a-relay-preserve-the-body)
explain why both promises matter.

## 53 · What if the GC is wrong?

That question forced us to separate the theorem about selected compiled
instructions from the claim about the running program. The runtime is
one assumption. Another is that the caller actually passes the correct
state. A verified backend reduces the number of unchecked steps while
leaving the contract itself open to review. [Trust inventory](../evidence/TRUST.md).

## 54 · The same application from two empty roots

We checked the [Rattle application build](../evidence/NATIVE.md#rebuilding-the-native-rattle-application)
from scratch twice, including the four protocol libraries. Both verdicts
matched the Bazel executable. The earlier Blood and .NET comparisons
likewise held the host and toolchain constant. Repeating the same build
can detect stale local artifacts. It cannot reveal a systematic defect
in shared dependencies.

## 55 · A connection can be idle only between requests

The line classifier has no input byte for EOF. Even proving the action
for all 256 bytes in both states left a question open. What should the
caller do when the next read returns nothing? Blood and Rattle already
distinguished idle close from truncated headers. C# silently closed
both. We chose the same local policy for all three, without treating
either original choice as an RFC violation. [The compiled C# controls](../spec/STREAMING.md#an-incomplete-request-head)
show how moving that distinction by one call site changes observable
behavior. The 306 loopback checks include every possible cut of one
request head with and without a preceding request.

## 56 · A parser can choose 400 and the client can hear nothing

We repeated the same EOF cuts with Go and Kestrel. Go went silent for
one to three bytes on a reused connection. Its idle loop peeks at four
bytes. Kestrel sometimes produced no first response when we closed the
sending direction immediately, even with a complete request. The source
has separate paths for detecting an invalid request and aborting output
on transport completion. The wire alone cannot tell us which ran first.

The experiment changed how we describe an error proof. It can establish
the selected action under a precise EOF assumption. A claim about
delivery requires another model and assumptions about transport progress.
[Five listeners, three schedules and the complete controls](../evidence/HEAD-EOF.md).

## 57 · The method was right both times

We sent an empty POST with 98 caller fields. Host and Connection brought
the count to 100. The client still had to account for the length it
chose to emit, even though there were no content bytes.

We changed the field budget and Lean rejected the compiled method.
Then we restored the method and changed its caller to say there would
be no length. The same proof passed. Both changed clients put 101 fields
on the wire. A new check follows the Boolean local from the call to the
branch that writes the header. [Trace, controls and limits](../evidence/REQUEST-FIELDS.md).

That is a practical answer to the question about trusting the runtime.
We can distinguish an incorrect decision from incorrect inputs to it,
even while assuming the runtime works. The live test supplied the
observation that forced us to expand the check.

## 58 · Did we test the binary we intend to ship?

Checking Blood before building changed the executable. Linting first
did too. We repeated the tests on the clean build that the verification
script installs. Both passed. That does not explain why 64 bytes of
machine code differ in size. Until we understand the compiler behavior,
the build order belongs in the reproduction instructions.
[Five controlled builds](../evidence/REQUEST-FIELDS.md#why-two-blood-hashes).

## 59 · One omitted obligation, one real request

This time we kept the faulty Rattle sender fixed while we varied the
contract. Rattle rejected it, then issued a theorem after we removed
one clause. We linked and ran that second variant. A TCP peer received
101 fields. The unmodified client refused to connect.

Lean pinned down the omission for every count. The weakened contract
admits a wrong answer exactly when the caller supplies 98 fields and
the serializer adds a length. That is a different failure from the C#
caller passing the wrong flag in §57. Checking the caller alone would
miss it. [Native record and proof](../evidence/REQUEST-FIELDS.md#can-a-proved-native-client-send-the-extra-field).

## 60 · The rejection was already there

An 8 MiB upload stalled even though a complete 413 was available. The
client waited for its write before starting the reader. A five-second
test exposed the wait in all three implementations. Buffered response
parsing alone could never fix the ordering.

We added concurrent receipt to the one-shot clients. A second schedule
held back the error body until the client stopped sending. It forced
the shutdown decision to move to the response head. Waiting for the
complete response was still too late. A truncated error body must keep
the output private even after the upload has stopped.

TLC reproduced both circular waits without socket timers. Lean checked
the bounded graph and an independent progress argument over arbitrary
queue capacity greater than zero. The wire tests show why a claim about
new writes must be distinguished from a claim about bytes arriving at
the peer. Several MiB were already in flight.
[Four schedules, implementation changes and proof scope](../evidence/DUPLEX.md).

## 61 · Permission is observable before completion

Our replay test expected six bytes after a grant even if the next
response was already a refusal. That assumption came from the order
of operations in the old clients. Giving the response reader a chance
to run exposed the mistake in the test.

We kept the one-grant rule and separated three observations. The decision
can authorize once. The wire can carry any prefix of that one upload.
A server seeing EOF before the last blank line must reject the message.
Lean covers all strict cuts of the modeled encoding, including arbitrary
delimiter-safe trailer pairs. The server tests check the actual status,
connection close and output on every cut of two fixtures.
[Blocked clients, incomplete uploads and remaining runtime assumptions](../evidence/STREAMING-REFUSAL.md).

The one-byte control in [SegmentedTrailers](../lean/SegmentedTrailers.lean)
showed why checking the first response alone was insufficient. A reader
can return exactly the right body and drop the G of GET when it shares
a read with the trailer terminator. The theorem now preserves all remaining
bytes, and the regression waits for the second response.

## 62 · The wrong program can have the right function hash

The quota mutation changed what Blood does on reply seventeen. The
generated cells stayed the same. So did every byte of the gate function
in the emitted LLVM. Only the callee returning the quota had changed
in this pair of functions. A proof based on the table and a digest of the
caller would have missed the difference.

The reader now follows the quota call. Lean compares both decisions
against the Rattle clauses and checks concrete witnesses for three
deliberately wrong builds. One changed decision would grant twice,
but the post-grant Blood loop does not act on another send decision.
That distinction matters when reporting what a control demonstrates.
[Proof, controls and limits](../evidence/BLOOD-GRANT.md).

Then we left both the gate and its quota alone. We reset the count when
the writer started. All six over-budget cases reached success in the
changed Blood build. The lesson was to specify the entire leading run
of informational responses independently of where the implementation
splits its loops. [Two-phase model](../lean/GrantPhases.lean) · [Wire observations](../evidence/grant-count.log).

## 63 · A reader can see the refusal and still hang

The first deadlock reproduced what the old clients did. They waited for
more input or socket space while the peer was waiting for them to close.
The second control actually read the 417 and stopped the writer. It then
waited for all four units to be sent. That is impossible after cancellation.
Both failures produced exactly the same peer messages. A socket transcript
alone could not explain which one happened.

We initially expected both deadlocks to require a full socket in the file
case. TLC found that the second can occur with an empty queue. The test now
checks the different conditions at the point where each model stalls.

When we removed the one-grant requirement, the changed model authorized
the body twice and still passed every remaining check. Lean rejected the
extra authorization in the projected history. The observed prefix
103, 100, 100 was already sufficient, before a final reply arrived.
[Model, fairness and replay](../tla/README.md#what-happens-if-the-body-writer-cannot-finish)
· [Recorded run](../evidence/upload-race.log)

## 64 · Source identity was insufficient

The baseline suite finished with matching source manifests. After copying
the revised files, a successful incremental build still produced the old
C# DLL. The copied source retained a modification time earlier than the
baseline DLL. A byte comparison against the staged build caught the problem
before the new socket run. Forcing a rebuild restored the expected bytes.
A third build in an empty directory also produced the same DLL.

The [proof runner](../verification/prove.sh) now rebuilds the release DLL and the
instruction reader, logs both digests and compares the DLL to a clean build
from the copied sources before extracting instructions. The clean build
uses the same SDK and environment. This catches stale output here and
does not establish compiler correctness or independent reproducibility.

## 65 · A peer can see EOF while our reader is still waiting

One byte past the local upload limit, the C# writer had failed but its
response loop had no reason to wake. Blood signaled EOF to the server
while leaving its own reader waiting. Native Rattle shut down both sides.
We learned to test both the bytes the peer received and whether the
client could finish independently of a final reply.

Then we let a 200 arrive first. A complete response still cannot make a
failed upload a successful echo. The test now checks for empty stdout
and absence of a last chunk in all three early-response schedules.
[Source limit, proofs and controls](../evidence/SOURCE-END.md)

## 66 · The second await matters too

Closing on a failed writer while waiting for the status line solved the
first reproducer. A peer can also send an entire status line and all but
one byte of a response. The read then moves to the response body.
Removing the writer from just that second wait reproduced a stall with
a fully valid head. We now check both arguments in compiled code and
both schedules on a live socket. [Instruction checks and limits](../evidence/SOURCE-END.md#two-c-call-sites-two-independent-ways-to-lose-the-failure)

## 67 · Why would a client send the body after a 500?

Go's tests expect exactly that for a persistent connection. I had to
separate the application's interest in the body from the obligation
to finish a message on a shared byte stream. The echo client always
asks to close. Its rule would be incomplete if we simply added pooling.
Lean now constructs a trace for every covered sequence before proving
what all such traces allow. Dropping a 200 between a 103 and a 100
changes zero grants to one. [The experiment](../evidence/INTERIM.md)

## 68 · Finished at which end?

A proxy has all three bytes. The origin has consumed one. Both sides
have a complete response. The front connection can be eligible for reuse
while the back connection still owes two bytes. Swapping those counts
broke the model even though the proxy's local byte accounting was correct.
The real design question is what evidence the proxy could observe.
[Compare the decisions on page 51](../walkthrough.html) and [inspect the model](../tla/ExpectPool.tla).

## 69 · What can the proxy know?

We strengthened the mistaken rule to require forwarding every byte.
TLC still found a counterexample. Three received, three sent, zero
consumed. Lean checks every terminal row and proves a more useful
general result. With progress frozen at the final and no acknowledgment,
local counts cannot tell an unread body from a completed one. An
implementation cannot compute that exact predicate from those inputs.
A realistic persistence rule must account for what happens after the
final, including a peer's obligation to drain or close.
[Assumptions and theorem](../evidence/INTERIM.md#what-can-the-proxy-know)

## 70 · The 200 arrived before we sent a byte

The echo route gives us a way to watch progress after a final status.
We waited for 200, then finished or interrupted the request at every
cut in two fixtures. All three servers held back the final response
chunk on interruption and returned the next response in order on
completion. This route deliberately couples response completion to
request completion. We cannot assume other servers do the same.
[396 exchanges and the fixed-length proof](../spec/STREAMING.md#a-200-head-before-the-first-request-byte-of-content)

## 71 · Queued does not mean parsed

The frozen model needed to know whether the origin had read the last
byte. Letting the origin continue after a final changed the question.
A sender can finish the body and queue GET. The origin must drain the
body before parsing that GET. With three bytes in flight we observed
a legal queue operation when the origin had read only one. Go's
persistent path and our one-shot clients make different choices.
[Model and socket observations](../evidence/AFTER-FINAL.md)

## 72 · Every remaining step passed

At two bytes sent, one forwarded and zero consumed, both buffers are full.
Removing the origin read left no moves. A one-way test for the legality
of every move still passed. We now check equality of the available byte
moves in each active state. Lean rejected the omission, TLC reported
the deadlock and the unbounded model supplied a decreasing count for
all three stages. [Try removing the read on page 52](../walkthrough.html).

## 73 · An empty response can take five bytes

The Kestrel 205 tests led to two obligations. The origin must generate
no content, and a recipient still needs to read the correct framing.
An empty chunked reply takes five bytes after the head even with no
trailers. The wrong reader reports zero and leaves the next reader on
the digit 0. A content-length assertion misses that error.

Rattle also proved a reader that rejects every 205 once we removed the
positive clause. Lean showed that the same empty input admitted two
answers under that weakened contract. Restoring the clause made Rattle
reject the changed reader. [Evidence and boundaries](../evidence/RESET.md)

## 74 · When a second response is actually content

A GET and a HEAD can see the same 205 head followed by HTTP/1.1 200 OK.
Without a length or transfer coding, only HEAD can use those bytes for
the next reply. The GET case needs EOF and zero content before releasing
the pending requests to another connection. We added the transport event
and the remaining queue to the [proof and tests](../evidence/RESET.md#what-if-the-205-has-no-framing-fields).

## 75 · A publication check can see the wrong input

A changed reader grouped 205 with 204. It skipped the body and passed zero to the publication check. The predicate correctly accepted zero. We added a check on the earlier role selection in [ReaderIL](../lean/ReaderIL.lean). The [experiment](../evidence/RESET.md) separates deciding what to read from validating what was read.

## 76 · Moving the handler outside the server

The fixture routes chose responses inside the protocol loop. A library lets application code supply headers and content, which adds another place for conflicting lengths to arise. The three libraries now validate the head before writing it and compute framing themselves. The [consumer tests](../tests/library) send another request on the same connection to check the actual boundary. These handlers buffer bodies. The streaming fixture tests exercise a different path.

## 77 · The proof ran but the mutation stopped running

After the Blood package grew, the compiler emitted the 205 publication function with internal linkage. The extractor accepted its instruction sequence. The [negative control](../evidence/check-reset.py) searched for a hidden function and stopped before changing the comparison. Both now use the [same symbol checks](../verification/blood_grant.py) for the primary definition and any additional copies. The control still has to change the comparison and make Lean reject the altered decision.

## 78 · The same bug returned through a second entry point

[Entry 43](#43--ten-seconds-since-when) fixed the fixture. When we exposed a Rattle handler library, we reused the parser and missed the wrapper that held its deadline. All 65 two-write schedules still passed. Waiting six seconds between writes on a second request distinguished the two paths.

The library and fixture now share the [reader](../src/rattle/src/phase.rs). [Rattle and Lean](../spec/TEARDOWN.md#one-budget-across-many-reads) check the remaining time. The [application test](../tests/library/deadlines.py) checks where the clock actually starts. We still rely on the monotonic clock, scheduling and transport.

## 79 · What the second request tells us

The [three-byte example](../spec) separates payload from the chunk delimiter. All seven implementations delivered the expected bytes and handled a following GET in [29 cases each](../comparison/boundary). That observation alone could not tell us whether application code saw the trailer. The Kestrel, Go and Node handlers now report the observed trailer value through a test-only signal. The nginx WebDAV result remains limited to stored content and reuse. We record those observations in separate columns.

The production applications stored via PUT. The project examples echoed via POST. Keeping the body encoding fixed lets us compare framing behavior across those different routes. The exercises provide no throughput or security ranking.

## 80 · The fixture and the application saw different names

We gave the three examples the same job as the Kestrel, Go and Node handlers in [entry 79](#79--what-the-second-request-tells-us). Report whether a completed trailer has the name `x-note` and value `end`. Then swap `begin` and `end` between the initial fields and the trailers. A body comparison alone cannot tell those two requests apart.

The old Blood reader passed the body check and failed the [mixed-case control](../spec/TRAILERS.md#what-the-handler-sees). Its fixture normalized names while its public request kept the original bytes. We fixed the capture path and reran 35 cases on each of seven engines. The six applications with access to trailers agreed in all 35.

The [earlier theorem](../lean/SegmentedTrailers.lean) recovered exactly the wire pairs. Preserving capitalization satisfied it. The [new theorem](../lean/TrailerObservation.lean) goes one step further and specifies the application view. Lean catches a missing `Z` in the Blood helper even though our example name contains no Z. The live check still matters because the correct helper can exist while the caller copies the wrong buffer.

## 81 · Correct response order hid a stale result

The seven engines agreed when the client waited for the first reply. Sending GET with the PUT body changed the second status from 200 to 404 in our Node comparison app. The GET callback looked in the map while the PUT callback was still reading. Node sent both replies in order.

We added [a separate model of the lookup](../spec/PIPELINING.md). Removing the read-after-write rule lets the stale result pass every remaining check. Restoring the rule produces the same schedule we observed. The replay holds the PUT until GET enters, then demonstrates the effect of recording the pending write before yielding. If we later allow handlers to run in parallel, preserving the response queue alone will be insufficient.

## 82 · A stale GET can look successful

[Entry 81](#81--correct-response-order-hid-a-stale-result) started with an empty map. A lookup that ran too early returned 404. We repeated the same schedule after storing three bytes, then replaced them with three different bytes. Both versions of the application returned 204 then 200. Only the response content exposed the stale lookup.

We added `ExactValue` to [the TLA+ model](../tla/PipelineEffects.tla) and proved [the serial rule](../lean/PipelineEffects.lean) for arbitrary request histories. Blood and native Rattle now accept closures that can retain state across requests. We replaced the comparison's POST echoes with actual PUT and GET handlers. [All seven engines](../comparison/boundary) passed 57 cases each, including the 16 eight-request histories emitted by Lean. These observations check a serial application contract on a single connection. They leave concurrent writers and background work open.

## 83 · When does an empty response need a length?

We stored three bytes and sent HEAD followed by GET without waiting. In the [seven-server comparison](../comparison/boundary#when-a-length-does-not-count-body-bytes), our Node v24.22.3 application omitted Content-Length. The other six sent `3`. All seven put the next status line immediately after the blank line. Both choices are legal. We changed the comparison to check a length when present and always check the position of the next response. For conditional GET and HEAD, every application returned 304 without a length.

An empty 205 after GET looks similar, but the reader still needs a delimiter. Our buffered writer chooses `Content-Length: 0` so the connection can stay open. We removed that requirement and changed the writer decision to omit the field. Native Rattle proved the changed function. [Lean showed why](../spec/OUTBOUND.md#what-happens-if-we-leave-out-one-rule). The weakened contract accepts both decisions. One leaves the reader waiting for EOF.

The restored contract determines a unique decision. We connected it to the Blood and C# helpers and the reader model, then checked 2,004 exchanges per library over TCP. The proof assumes the writer encodes the chosen fields correctly. The socket checks exercise that assumption on concrete examples.

## 84 · The reader already knew the answer

[Entry 83](#83--when-does-an-empty-response-need-a-length) supplied the body length directly to the reader model. A writer could have formatted the wrong number and that proof would still pass. [The new theorem](../spec/OUTBOUND.md#from-decimal-digits-to-the-next-response) makes the reader recover the number from the last field. Declaring one extra byte now fails the proof. We checked the actual field and blank line in the three libraries across 12 sizes. The runtime formatters and earlier headers remain outside the proof.

Zero turned out to be the most informative size. Our Kestrel comparison handler threw on a zero-length PUT because it confused trailer support with availability. Skipping all empty bodies would have hidden trailers on a chunked PUT. [We added both cases](../comparison/boundary#can-an-empty-put-carry-a-trailer).

## 85 · A client can report both success and failure

The Node handler sent five framing bytes on a 205. The other six sent none after the header block. We captured the replies and [replayed them](../comparison/boundary#what-did-the-three-clients-read) in all three project clients.

In the [TLA+ experiment](../tla#when-may-a-client-publish-an-empty-response), we let the client publish success just after the zero chunk line. The client later rejected an interrupted response. Our final error check passed. We added an invariant for the moment the application first sees the 205, then replayed every premature EOF offset from TLC. All three clients kept the two earlier results and withheld the 205 at every cut.

## 86 · Closing a connection can free a field

We counted the fields on two GET responses for the same ten bytes. Kestrel and Go each added one on close. nginx kept eight. Node went from four to three because it dropped Keep-Alive. [The comparison](../comparison/boundary#does-closing-a-connection-cost-a-field) includes fields supplied by the applications. A universal rule that closing always adds one would describe only some of these writers.

Our library uses implicit persistence. Closing costs one slot whether the client requests closure or the server reaches its request quota. The original [length decision](../spec/OUTBOUND.md) could be correct while the caller ran out of room to write it. We now reserve the generated slots in a [native Rattle function](../src/rattle/outbound/src/lib.rt) and check the compiled C# and Blood calculations against the same limit.

We filled all 100 slots and all 65,536 bytes at once. All nine writer–reader pairings preserved the next response. Adding one byte to the last handler field made each writer discard the staged head, send an empty 500 and close. Our first test expected an empty reason phrase on that error. Rattle writes `Internal Server Error`. [RFC 9112 §4](https://www.rfc-editor.org/rfc/rfc9112#section-4) permits both choices. We kept the exact byte count for the successful cases and checked the 500 status, field set, empty content and EOF independently of the phrase.

## 87 · Four bytes disappeared and the value stayed the same

We gave seven servers a padded label and two Link entries. [Go trimmed four spaces](../comparison/boundary#what-happens-to-spaces-and-repeated-fields). Its reader could still extract the same label as everyone else. All seven kept the links in order. A comparison of raw bytes alone would flag the harmless difference. A comparison of field counts and lengths would miss reversing the links.

We split the claim. The [line proof](../lean/ResponseField.lean) counts the bytes our buffered writers choose to emit. The [ordered reader](../lean/ResponseHead.lean) recovers the raw pairs across any partition, then the body reader locates the next response. Reversing the list broke the order proof. Granting one extra byte broke the arithmetic checks.

Testing names exposed a different problem. Blood’s shared filter reserved Host and Expect, while the C# and Rattle library code allowed them. We adopted Blood’s restriction across the buffered APIs and [tested the names separately from size](../tests/library#response-field-limits). That choice came from API design. The proof could have supported either policy.

## 88 · A green client replay could discard every Link

The first 270 [client replays](../comparison/boundary#what-did-the-three-clients-read) compared status and body. Removing both Link entries from a client's result would have changed neither. We added [ordered field output](../tests/client) to the buffered fixtures and checked every occurrence against the captured response. Seven servers, three clients and both method orders gave 42 more replays.

We reused the [name and value rules](../lean/FieldValue.lean) from trailers. Lean proves that any amount of surrounding SP or HTAB leaves the same extracted value. Deleting all spaces and tabs would satisfy that claim too, so we added an interior tab to the model and socket test. Returning raw fields instead of normalized ones breaks the [ordered application result](../lean/ResponseHead.lean).

Timing matters here as well. The client received a 103 with a Link, then two more links on the 200, followed by a trailer. Only the two final Link entries belong in that header list. Ending the stream one byte early withheld the whole record in all three buffered clients. The timing of publication still has test evidence only for this example.

## 89 · All the values arrived in order, in the wrong place

Go, Node and nginx put `X-Note: start` in the initial fields and `X-Note: end` in the trailers. Even with no content, they sent 18 bytes of chunk framing and trailers. [Kestrel's HTTP/1.1 response API](../comparison/boundary#can-the-server-send-response-trailers) reported trailer support unavailable. We kept those two fixed-length replies as absence controls.

Our previous client output could only establish that the trailing value stayed out of the headers. Throwing the value away would have passed. We added [a second field block](../tests/client#preserve-both-field-sections). A flattened list loses the answer to a different question, which fields arrived after the content?

[Lean](../lean/ResponseSections.lean) proves this ambiguity for every nonempty trailer list. We deliberately merged trailers into headers. The segmentation and incomplete-input proofs still passed. [TLC](../tla#can-a-relay-change-which-fields-arrive) accepted the weaker requirement in 391 states, then caught the merge when we required both lists separately. The model produced eight distinct streams for each native client. The [walkthrough](../spec/RESPONSE-TRAILERS.md) distinguishes the statement over canonical bytes from those finite checks.

## 90 · When the client says nothing about trailers

We ran the [same GET](../comparison/boundary#can-the-server-send-response-trailers) twice, removing the TE offer and its Connection option the second time. Go, Node and nginx sent the note both times. Our ASP.NET Core handler used a fixed length both times because Kestrel reported no response trailer support for HTTP/1.1. These are observations of particular applications. [RFC 9112 §7.4](https://www.rfc-editor.org/rfc/rfc9112#section-7.4) separates accepting chunked coding from promising to preserve trailers.

We added an [ordered trailer collection](../examples#optional-response-trailers) to all three buffered libraries. The application supplies dispensable metadata. Our writers switched from chunked to fixed length when we removed the offer. We checked this with three bytes and again with an empty body. All seven servers preserved the next response. Across the full comparison we recorded 560 live cases, 396 complete client replays and 54 interrupted trailer sections.

The first question was whether to send trailers. [Rattle and Lean](../spec/RESPONSE-TRAILERS.md#what-did-we-prove-about-sending) caught changes to the negotiation and body plan checks. That left a separate question about space. One 8,184-byte name fits on an empty trailer line but overflows the declaration by a byte. Even a short declaration consumes one more header slot. Omitting that charge leaves the negotiation proof intact and breaks [the new budget theorem](../lean/TrailerEnvelope.lean).

The on-wire checks cover 460 handler outcomes per language. The compiled proofs reach selected decisions. The callers still have to validate extension semantics, pass the right flags, assemble the two sections and wait for completion before publication. There is no end-to-end refinement proof of those loops.

## 91 · A relay can hide a decision made on the wrong GET

The [writer proof](../lean/TrailerGate.lean) takes two flags from the current request. What if a caller reuses the first offer on the connection? We made exactly that change in [TLA+](../tla/TrailerOffers.tla). Without the origin selection rule, all 1,008 states passed. In one direction the relay drops the unexpected note. In the other there is no note for the relay to lose. A preservation rule alone cannot require the origin to generate anything.

We added `PerRequest` and checked that the second reply breaks it. The two changing pairs distinguish the faulty conditional writer from the intended one. The two unchanged pairs give controls. We projected 48 terminal choices to twelve origin cases, four for each of the three policies we observed.

All [28 extra pipelines](../comparison/boundary#can-an-offer-carry-over-to-the-next-get) passed. These bring the totals to 588 live cases, 480 complete client replays and 108 early EOF checks. The relay remains a model. The live test sends the projected GETs directly to each origin.

## 92 · A semicolon passed the envelope proof

We asked seven handlers to declare X-Zone and X-Note and send `west`, `red, blue` and `east` in three trailer occurrences. [Go grouped the zones](../comparison/boundary#what-does-the-comma-separate) after X-Note. Five other writers kept X-Note in the middle. The Kestrel handler used its fixed-length fallback. We separated order within a name, which HTTP makes significant, from our stronger promise to preserve the whole sequence. The comparison now covers 595 live cases, 501 complete client replays and 126 early EOF checks.

The earlier model let a single field named `X-A, X-B` produce the same declaration as two fields. This was a missing premise. The live writers already checked the token grammar. [Lean now proves](../lean/TrailerNames.lean) that the serialized head recovers the exact sequence of distinct token names in first-seen spelling, preserving the suffix. We checked the live tests' expected alphabet against the same grammar on all 256 inputs and ran 976 cases per writer.

Then we deliberately changed the separator from a comma to a semicolon. The old envelope proofs passed. Native Rattle produced a verdict for the changed caller. The checker needs to read the names back to catch the mistake. [All three changed implementations](../spec/DECLARATIONS.md#change-one-byte) preserved content, trailer occurrences and the successor, and all failed the two-name declaration check.

For this run we replayed the Bazel actions for the native library and test program with previously built dependencies. We compared the published executable with its verdict. The isolated native rebuild is a separate reproduction step. The normal verification script runs the Lean, C# and Blood negative controls and the positive native cases. Verifying the complete field-writing loops remains open.

## 93 · A proof about the bytes that change

The previous semicolon experiment gave us a concrete test for a stronger contract. We moved the [native write](../src/rattle/declaration/src/lib.rt) behind a postcondition describing the complete destination buffer. We changed the separator again. This time Rattle refused to issue a theorem. It also caught an inverted empty check and an omitted name.

We isolated the corresponding operations in [C#](../src/csharp/Application.cs) and [Blood](../src/blood/application.blood). The [extractor](../verification/declaration.py) recognizes each compiled helper and resolves its literal. [Lean](../lean/DeclarationAppend.lean) relates those modeled operations and the native postcondition to one append rule, then relates repeated calls to the earlier name recovery theorem. This still assumes successful standard library operations and the correct list of calls. See [the experiment](../spec/DECLARATIONS.md#what-changed-in-the-writer).

The native build replayed the Bazel actions for the changed component, library and three consumers with cached dependencies. The graph audit checks that the contract and typed proof reach the consumers. The separate mutation test reruns theorem checking on temporary sources.

## 94 · A server waiting for an acknowledgment looks cheap

Our library comparison started with a small GET and a puzzle. The Rattle application server spent just 0.3% of one CPU and managed 23 responses per second. Its median latency was 44 ms. The standalone fixture had already enabled TCP_NODELAY, but the library opened sockets with the default policy. With separate short writes for the head and body, that can leave a client waiting for content until an acknowledgment arrives.

Changing only that socket option brought the paired median to 50 µs. The process now used 33% of a CPU. Dividing server CPU time by completed requests told a different story. Each response cost 32 µs of CPU, down from 131 µs. We kept the same framing checks and deadlines. [The four pairs](../bench/nodelay.csv) measure this particular workload on loopback.

[All seven servers](../bench/LIBRARY.md) served 40,960 measured responses each. The order of Blood and Rattle by median CPU cost changed when we extended warmup. C# had the largest CPU cost and resident footprint of our three libraries, and its numbers were especially sensitive to warmup. The next useful distinction is how much time and allocation go to the runtime, parsing, application code and socket I/O. This experiment measures their combined cost.

## 95 · The cost of a complete line

[Our first CPU comparison](../bench/LIBRARY.md) included the whole runtime. To locate managed allocations, we exercised the public .NET 11 server over a stream with synchronous completions. A request with a 4 KiB field cost 45,347 allocated bytes. Of those, 43,248 appeared between the first read and entry to the handler. The reader grew a string builder for every line. The field parser then created a substring and trimmed it into a second string.

[The new reader](../src/csharp/Wire.cs) searches the buffer for the first byte outside the content alphabet derived from the checked line table. If it finds CRLF within the limit it creates one string directly. Otherwise the old loop begins at the same offset. The field parser now trims a span first. On the wide request, total allocation fell to 19,419 bytes. The [paired socket measurements](../bench/csharp) showed less CPU time in all six wide-field pairs but only two of six short GET pairs. We cannot claim an improvement across workloads.

One useful distinction emerged from [the new Lean proof](../lean/BufferedLine.lean). Replacing an inclusive length bound with a strict one can send every valid line at the limit to the fallback. Even the empty chunk delimiter takes the slow path. The fallback still produces the right bytes. An obligation to recognize **every** complete in-budget line in the available buffer detects this change. That is a property of the search decision, separate from a timing guarantee.

## 96 · When a compiler detail breaks the proof

Rerunning EOF checks exposed two problems with our evidence. A standalone run depended on Lean objects left by a previous build. With fresh imports, the proof then failed because the current Release assembly used different local numbers. We now rebuild the dependencies in isolation and [bind the typed stores](../evidence/HEAD-EOF.md#which-parts-of-the-compiled-code-should-stay-fixed). Lean requires the subsequent loads to read those same slots. A control changes a single reload operand and demonstrates rejection. We kept the original reversed-filter and wrong-caller experiments.

## 97 · A server that passes by waiting

We could explain what happens to the next request on a socket in considerable detail. We had no requirement for the next socket. The standalone fixtures had workers, but the Blood and Rattle library examples each waited for one connection to finish before accepting another. An idle client delayed a second GET in all three trials. Four idle clients did the same in C#.

We tried two deliberately wrong [schedulers](../tla/Isolation.tla). One waited before accept. The other accepted immediately and then waited for a lock. Both passed recovery after release. Leaving release optional and requiring progress with one free slot exposed both mistakes.

The fix also changed the API. Blood rejected sharing the old callback with a mutable capture. A shareable handler and a mutex around the store now make the ownership explicit. Rattle requires a shared callback, while the C# application already used a concurrent dictionary. We [tested the real listeners](../spec/CONNECTIONS.md) by keeping sockets open and reading each other's completed writes. The proof still stops at the scheduler model.

## 98 · A correct response can still waste a write

Replacing an inclusive capacity check with a strict one preserved every byte of the fixed response. The [new theorem](../lean/BodyWrite.lean) distinguishes whether an exact fit uses the existing buffer. The runtime checks separately suspend the transport before reporting an error or observing cancellation.

The [short GET experiment](../bench/csharp/response) dropped from 2,907 to 1,053 allocated bytes per request and from two writes to one. Socket CPU varied widely and the median increased. The allocation counters support a narrower claim than a speedup.

## 99 · Who owns a route?

The standalone servers need agreed paths so the test clients can ask for a range, a trailer or a protocol switch. A library consumer needs the freedom to give those same paths a different meaning. Looking at the example handler alone missed the fact that the C# project also compiled the command-line clients and sample resources into its library.

We separated [C# application policy](../src/csharp/FixtureApplication.cs) from the connection reader, specialized the [Blood parser](../src/blood/request.blood) for its two callers and moved Rattle's shared [worker loop](../src/rattle/src/phase.rs) out of the sample program. The [regression](../tests/library/separation.py) looks for selected fixture names in consumer builds and checks its detector against the standalone binaries. Then it asks each example for eight routes, including an Upgrade offer on `/handoff`. All 24 requests received the application's 404. The next GET on each socket still succeeded. This tests specific examples of leakage.

Moving a decision also moves the evidence we need. The [conditional request check](../spec/CONDITIONS.md) now follows a parsed field into the C# application's observer. Changing only the argument for `If-Match` still leaves the lookup tables intact, yet changes the response from 412 to 304. Lean rejects the changed call. The [Blood check](../evidence/check-trailer-observation.py) looks for the same byte normalizer in both specializations of the request reader and in the response reader. Those call sites alone cannot establish that every field reaches the right handler.

## 100 · The lifetime of a body

A handler can keep the first request's bytes after a second request arrives. Returning a pooled array as read-only memory would still let someone else overwrite it. The [body buffer](../src/csharp/BodyBuffer.cs) now grows with received bytes. When a validated fixed length fits the next allocation, the final array belongs to the request. For an unknown length, the reader uses rented storage and copies the completed bytes once for the handler. The public request shape is unchanged.

[Two POSTs per connection](../tests/library#retaining-a-c-request-body) exposed the cost of repeatedly growing a stream. With .NET 11 tiering disabled, a 65,536-byte fixed POST went from 256,456 to 66,904 managed bytes per request and its chunked counterpart from 256,072 to 67,120. These measurements cover 256 requests per case after 32 warmups at `0b8d39c` and with the replacement buffer. They count managed allocations on the executing thread, excluding retained pool capacity. They say nothing about socket throughput.

The [206 guard](../spec/DELIVERY.md) and the 205 checks now resolve the new length getter in the Release assembly. Their assumptions include an accurate length. They do not prove the storage or lifetime behavior. The [socket and retention checks](../tests/library) exercise those separately.

## 101 · Who should allocate the response?

We tried to remove a body copy. The right change depended on who owned the bytes. Rattle already wrote an owned vector to the socket. Passing an owned string now preserves the allocation. Blood's handler already had a writable body, but sending it used a second staging buffer. In C#, the handler can now write directly into the final response span. The public request shape stays the same.

A Blood send accepted 4,014,080 bytes of an 81-byte head and an 8,388,611-byte body, then the socket blocked. Continuing from body offset zero would repeat 4,013,999 bytes. [Lean checks the offset model](../lean/VectoredWrite.lean), including a proof that such a restart duplicates bytes. The [consumer test](../tests/library/consumers.py) checks the full payload and two successors. Socket scheduling determines how many bytes each individual write accepts.

The [measurements](../bench/WRITERS.md) explain why we need multiple release criteria. For 64 KiB, the C# callback matched the managed allocation of a reused array and halved the number of transport calls. On the separate three-byte socket workload, its CPU cost increased in every pair. The new response representation also added 24 allocated bytes per request to the [earlier POST probe](../tests/library#retaining-a-c-request-body). These are different workloads. Lower allocations alone cannot qualify a release.

## 102 · A correct response followed by a reset

The [teardown proof](../lean/Teardown.lean) and the Rattle fixture tests passed while the public library skipped the entire drain loop. We were checking the wrong entry point for [issue #2](https://github.com/davidfowl/wirelab/issues/2).

The [public socket regression](../tests/library/teardown.py) needed two observations to distinguish the old behavior. Send enough late input to leave data outside the request buffer, then check EOF after the exact response body. The short successor passed on the old build. A longer one ended in a reset.

The two paths now share the same bounded loop. Lean checks the discard prefix and byte limit for an arbitrary cutoff. The proof still assumes that the caller reaches the loop and that the clock and read sizes are accurate. The socket test covers those entry points on loopback. Neither can guarantee delivery over a failing network.

## 103 · When is the last worker free?

The first [progress requirement](../spec/CONNECTIONS.md) asked whether a waiting request could finish after a slot opened. A worker that waited forever for the client to close its sending side could satisfy that requirement. [TLC](../tla/WaitingRoom.tla) accepted the weakened contract and rejected the same worker when we required the entire finite batch to finish and return the slot.

The [native replay](../bench/RECOVERY.md) makes the cost of the fix visible. With prompt peer closure, a fifth probe completed in single-digit milliseconds at the median. With the same four clients holding their sending sides open, the medians exceeded 400 ms. Each worker bounded its own wait. The next client still paid for four sequential drains.

All socket counts returned to baseline. Memory did not follow the same pattern. We need separate evidence for a process memory budget and sustained service.

## 104 · What should another implementation inherit?

The first C# writer filled one span synchronously. That was useful for formatting a known result but gave an asynchronous producer no place to wait for transport capacity. We added a [streaming writer](../src/csharp/Http11#streaming-a-response) and separated three observations. The producer can finish, a transport write can finish, and a receiver can see a complete HTTP message. The order matters when an application returns with a write pending.

A three-byte declaration illustrates a missing obligation. One byte followed by one byte never exceeds the length. The receiver still waits for a third. The [shared proof](../lean/StreamLength.lean) now compares a sequence of writes with an independent sum. A candidate supplies its own transition and evidence for that transition. We tested this with the [compiled .NET check](../evidence/check-stream-length.py). Tightening one comparison to disallow equality breaks the proof.

The [portable kit](../conformance) starts with eight cases. Each native example passed 60 server schedules, and each client fixture passed six. The .NET streaming adapter passed three more. The archive ran outside the checkout with a Blood server, a Rattle client and the .NET streaming handler. The same exported proof modules and reuse model ran independently of those binaries. A new server still needs its own refinement argument. Blood and Rattle still need public async streaming APIs.

## 105 · How can a server stay under budget forever and still fail?

We gave the [listener model](../tla/Admission.tla) four bytes of capacity. An upload took three, failed, and never returned them. The next two requests each needed two bytes. Both got refused. Every request finished and the server stayed under budget. TLC accepted that behavior when we removed one invariant.

The missing rule was **free bytes plus all live charges must equal capacity**. With that rule restored, the first lost reservation fails the check. [Lean](../lean/BodyBudget.lean) generalizes the accounting to arbitrary charges and completion orders. It relies on atomic updates and actual releases. The executable models deliberately break those assumptions.

The [portable admission profile](../conformance#buffered-admission-adapter) also exposed a gap in all three previous listeners. While a two-byte upload was pending, each granted a chunked upload that could need three more. They enforced a limit per request. We added a configurable shared limit and moved the decision before Continue. All three now pass both schedules. A [C# regression](../tests/library/admission.py) pauses a response after one byte so a competing upload can test whether the reservation survived the first asynchronous write.

Finally, we [ran the same four uploads](../bench/UPLOADS.md) eight times in each server. Socket counts recovered in every wave. The C# process finished with over five times the content reservation in resident memory. We have a proof about accounting and a new measurement problem.

## 106 · What is keeping the memory alive?

We kept a weak reference to every array passed to the C# echo handler. After eight waves and a full collection, zero of the 32 arrays remained alive. The managed heap still held 72.2 MiB. In the same process the byte pool had allocated 71.7 MiB of large buffers with no observed drops or trims. A returned rental can still occupy memory.

[The reader](../src/csharp/BodyBuffer.cs) now keeps full blocks and a partial tail. It requests at most 128 KiB at a time from the pool. The smaller 64 KiB experiment dropped and replaced buffers repeatedly. In [four paired runs](../bench/csharp/uploads) median final RSS fell from 275.6 MiB to 148.6 MiB. The handler still receives one contiguous private body.

We needed different controls for different claims. [Lean](../lean/BodyStorageIL.lean) caught a change that allowed a large private allocation too early. The [wire test](../conformance#storage-and-reuse) checks exact content and the next message at sizes around storage boundaries. Neither tells us whether a cancelled request returns its blocks. Deleting cleanup in a temporary build produced a correct 400 response but left the [probe](../bench/upload_storage.py) counting 327,680 rented bytes and zero returns.

## 107 · Does an empty queue mean we can send again?

We wanted a fourth client to benefit from the same proofs without inheriting our implementation. We started by giving all three languages a [public connection](../examples/client) that sends one request at a time. That made an important distinction visible at the call site. A caller can own a complete, successful response and still have no connection left for the next request.

The smallest example needs only one event. A completed closing reply empties the outstanding queue. A rule that looks only at that queue allows another send. [Lean](../lean/ClientReuse.lean) proved the corrected rule against the general queue model. We changed the [sample client](../conformance/ClientAdapter.lean) to reuse a closing connection and Lean refuted the one-event example. On the wire we kept the origin open after sending a complete closing response. That separates acting on the field from waiting for EOF.

[All nine pairings](../tests/library/clients.py) completed five calls each. The [exported kit](../conformance) also ran 351 schedules across six profiles, including 16 per public client. The kit checks a new client's event model and observes its wire behavior separately. We still need to establish that each actual reader produces the modeled events and each caller honors the decision. The clients write before reading, so a peer replying during an upload remains an important gap.

## 108 · Can a client read an error while it is writing?

The fixture had already taught us how to handle an early 413. We shared the parser with the new public libraries and still repeated the scheduling mistake in all three. With 8 MiB to send and an origin that stopped reading after 64 KiB, each library waited past the eight-second observation deadline. We moved the [test into the portable kit](../conformance#uploads-with-simultaneous-responses) so the next implementation can run it against the entry point an application actually uses.

Stopping at the wrong moment produces a second wait. The origin can withhold four response bytes until the client stops sending. The client must act on the error head, yet wait for all four bytes before returning the error. A 200 head can also arrive early during an echo. Stopping every upload on any final response would break that exchange.

A [weakened Rattle contract](../evidence/DUPLEX.md#public-client-connections) let a writer ignore every refusal. Lean rejected the missing obligation. Changing the threshold from 400 to 401 revealed the opposite gap. All five wire examples use 200 or 413 as the final status. The proof covers the untested boundary. We now track the decision, the scheduling of the reader and the lifetime of the upload buffer separately.

## 109 · Does a 200 mean we can send the next GET?

The answer changes with the order of events. [Send a POST head and wait](../spec/CONNECTIONS.md#what-if-the-reply-arrives-before-the-upload-starts). If 200 arrives first, we can deliver the reply, but the peer might still expect five bytes. If a grant arrives first and those bytes go out successfully, the same 200 can leave the connection reusable. Our client adapter now records both the application result and permission to send again.

The [original proof](../lean/Expect.lean) assumed silence ended the operation. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1) allows the client to proceed. A late 100 after that timeout must never start a second writer. We reused the single-use transition, [specified which prefixes permit release](../lean/ContinueWait.lean) and left the silence and parser assumptions visible. [TLC](../tla/TimedContinue.tla) caught a timer reset on 103. The wire test that sends an immediate hint can still pass with that defect.

All three public clients passed [13 new schedules](../conformance#waiting-for-100-continue). All nine pairs completed a granted upload and a successor. The standalone kit ran 405 schedules across eight profiles, including C# alone for server streaming. We rebuilt the native Rattle examples using the recorded Bazel actions and cached dependencies, then compared the binaries to their verdicts. A clean release build and a proof of how real transport events reach the [checked decisions](../evidence/EXPECT.md#waiting-in-the-public-clients) remain open.

## 110 · Which implementation passed?

We could report 405 passing schedules while leaving a basic question unanswered. How many exercised the API someone would actually call?

The [project manifest](../conformance/project.json) separates the three public libraries from their direct client fixtures. The libraries ran 127, 124 and 124 schedules. The other 30 came from the fixtures. All three public clients ran the same tests. Only C# ran the three streaming server schedules.

The [portable runner](../conformance#replay-a-project-in-ci) records a missing adapter as untested. A failed case retains its error and the IDs of the cases that never ran. A startup failure leaves the entire profile outstanding. Require the profiles your project promises in CI so removing one cannot silently turn a failure into a pass.

## 111 · The length disappeared from the wire. Did the promise disappear too?

A handler promises three bytes and adds an optional trailer. A client offers to receive trailers. The server switches to chunked framing and removes Content-Length. If the producer writes just one byte and returns, an unconditional zero chunk turns an incomplete application result into a perfectly framed HTTP response.

We split the decision in two. Choose framing from the request, status and metadata. Keep the producer's original byte budget until completion. [StreamCommit](../lean/StreamCommit.lean) now covers failure, missing length and a producer that ignores a rejected write and retries. [The wire cases](../conformance#streaming-server-adapter) check the resulting bytes and the fate of the next request.

The [Blood callback](../src/blood#streaming-a-response) and [Rattle writer](../src/rattle#streaming-a-response) brought all three libraries to eleven streaming schedules each. We now require every profile for each named library in CI. The separate client fixtures cover their own ten schedules apiece. A passing run contains 405 public library schedules and 30 fixture schedules.

The [CPU and memory experiment](../bench/STREAMING.md) also changed the next question. Removing an explicit scheduler yield from the C# test producer had no consistent effect across framing modes. The worker models, runtime and connection setup differ. We still need to isolate where the CPU goes and measure behavior when writers stay blocked.

## 112 · How early can a new implementation use the framing proof?

Before it has a socket. A request and an ordinary response both lack framing fields. If both readers wait for EOF, the server can wait forever for a client that is waiting for a response. A suite about rejecting conflicting fields can pass while missing this distinction.

We took the 48 decisions already compared inside this repository and made them a [portable first adapter](../conformance#check-a-framing-decision-before-opening-a-socket). An implementer can now enumerate the inputs and supply a file of observed outputs. The checker names the first differing triple. Lean proves agreement across the observed table and rejects an altered request row. The .NET 11, Blood and native Rattle fixtures each supplied a matching table.

This is a useful place to separate two obligations. The table assumes the role and framing fields were classified correctly. A client that pairs a final response with the wrong method after a 103 can select the wrong row of a perfect table. Keep the wire test and require evidence for how a build reaches the selector.

## 113 · What if both sides run the same executable?

The original small-response comparison found higher .NET CPU in four of four pairs. Adding an identical-binary control changed what we could infer. In the [repeated trials](../bench/csharp/writer_cost) two launches of the revised binary differed by a median absolute 80.8 µs/request. The new build used more CPU in three of eight pairs. A synchronous stream isolated a reproducible eight-byte net allocation saving.

Changing one process setting on the current build lowered CPU in all 16 socket pairs. Voluntary context switches fell from about 2.6 to one per request. We left the runtime default in place. Running an application continuation on the socket thread raises a different question. How long can one slow handler delay unrelated clients? A correct byte sequence from one active connection gives no bound on that delay.

## 114 · Which slot did the next client use?

A slow client reads the first byte of a response, then waits for a second client to finish. A dispatcher that waits for the first write to finish can deadlock. The [Lean argument](../lean/Pressure.lean) identifies the point at which the second client must be able to advance. The [model](../tla/Pressure.tla) also follows the slow client through a disconnect.

Our first wire test connected a third client after the disconnect. All three servers answered. But an eight-slot server could leak a slot and still pass repeatedly. We changed the [portable adapter](../conformance#output-pressure-adapter) to keep every other slot busy, queue the third client before the disconnect and verify every surviving connection afterwards. We also replayed it with a deliberately incorrect seven-slot declaration for the eight-slot Blood server. The early reply exposed the mismatch. Removing capacity from the model allowed the same mistake to pass.

The [comparison run](../bench/PRESSURE.md) checked the slow connection's TCP send queue before and after measuring the other client. Every pressure sample had at least 3.79 MB queued. Process RSS alone misses that memory. The cost of withholding one reader varied by trial. A slot count, a process memory limit and a kernel socket budget each cover different resources.

## 115 · The health check passed while two clients waited

The [first socket comparison](../bench/csharp/writer_cost) made inline completions look attractive. A [paused TCP reader](../bench/PRESSURE.md) still left other connections usable. We then suspended a handler before its response, and a streaming producer after its first byte. Each experiment opened eight other connections and waited for a complete response on each. With inline completions and a synchronous wait, six clients finished and two consistently had to wait for release. A single successful health check could have missed both. [The measurements](../bench/csharp/DISPATCH.md) include a one-thread control where all eight waited. The default dispatch setting and asynchronous waits passed on this host.

The next question was whether a request can release a blocked writer when the content budget is full. We gave the listener four bytes. A three-byte request kept its charge while its response paused. The other byte went to a second upload. The release request needed zero bytes. Refusing all requests at zero balance deadlocked the [model](../tla/Dispatch.tla).

We also changed the observation after release. A new three-byte request fitting would miss a double return. Ask for one more byte while the earlier one-byte upload remains live. That request must fail. [Lean](../lean/BodyBudget.lean) proves when these paired decisions identify the exact balance. All three [test applications](../tests/library#independent-connections) now expose the same pause, success and failure paths. The public libraries passed both new schedules. This run reused the native Rattle dependency graph and checked the rebuilt handler executable against its verdict. A fresh release build and proof of the actual dispatch path remain open.

## 116 · The second handler ran. The client saw nothing.

We paused a streaming response with another request already queued. We stopped the listener, released the response and checked every remaining byte through EOF. Then we [removed both admission checks](../evidence/check-shutdown.py) from a temporary C# build. The same bytes passed. An application counter changed from zero to one. The canceled transport prevented a reply but the second request had already reached application code.

The [shutdown rule](../spec/SHUTDOWN.md) now names the last point at which a request can enter. A request waiting to send its body after 100 Continue has already crossed it. Its handler can start during shutdown. The queued request has a different identity even when its bytes are in the same buffer. That distinction matters for [Lean's history theorem](../lean/Shutdown.lean). Dropping the successor invariant from [TLA+](../tla/Shutdown.tla) also allowed the mistake to pass.

We kept separate tests for a producer awaiting an application signal and a socket write awaiting a reader. In the second test the adapter had to show that the write was pending across stop. The client withheld reads until the host reported a timeout, then checked the remaining bytes. The [portable contract](../conformance#graceful-shutdown-adapter) requires both the host and the peer to report what they observed.

## 117 · A cleanup block changed the compiled proof

After changing shutdown we extracted the compiled C# session again. The [Lean check](../lean/CallerIL.lean) requires the paths to the 100 Continue write to cross the transfer-coding decision. It failed. We rebuilt [the previous revision](https://github.com/davidfowl/wirelab/tree/b01bd13) separately and found the same problem. That build had two incoming edges to the checked region. One came from the successful decision. The other came from the async state machine's resume switch.

A nested `using` for the request reservation introduced another protected region between the decision and the write. The extracted graph tracks branch destinations, so it admits combinations of resume states that the runtime might never take. This failure alone gives no example of a server actually sending an incorrect invitation.

We moved the reservation release to the enclosing request's `finally`. It still runs after success, rejection, cancellation or a failed write. The [extractor](../verification/caller.py) now sees one incoming edge for 132 instructions in the checked region. The unchanged `CallerIL.mustCross` and `CallerIL.safeInvitation` checks passed. The [proof script](../verification/prove.sh) also compares the exact graph inputs of `mustCross` between the standalone server and public library. Only the standalone proof here includes the extracted selector tables. Neither result proves how a running scheduler handles shutdown.

## 118 · Who wakes a stopped worker?

The first eight [shutdown schedules](../spec/SHUTDOWN.md) assumed that a host can interrupt a worker waiting for a new request without cutting off an admitted response. A shared stop flag alone leaves the worker asleep. The empty-listener schedule makes the problem visible even with no traffic.

Blood registers a poll waker during accept and head reads. A lock covers nonblocking accept and closing the listener. Releasing a wake handle stays separate from closing a socket. Rattle keeps a duplicate of the listener and of each accepted socket. At the three-client barrier we counted eight socket descriptors for four sockets in Rattle. All eight were gone before rebinding. These choices have different costs even when clients observe the same bytes.

Then we filled all three slots with paused chunked producers. Waiting for EOF one peer at a time can hide an early abort on the second peer behind a correct timeout on the first. The [observer](../conformance/shutdown.py) now watches them together. A control closes just one peer early. A separate fixed-length case holds the receive window closed across stop. A pause in application code and a stalled transport exercise different waits.

We changed [Rattle's per-slot operation](../src/rattle/outbound/src/lib.rt) to interrupt an admitted exchange during grace. The full contract rejected the change. Removing the one positive requirement to preserve the exchange let it pass. [Lean](../lean/ShutdownDecision.lean) rejected the weakened clauses even though the rules for waiting heads and expiry still held. A new server can [replace the sample operation](../conformance#does-the-stop-decision-implement-that-rule) and run the same proof. The implementation still owes evidence that the slot and timer inputs describe the right exchange at the decision point.

## 119 · Three timeouts hid one shared lock

We asked all three clients to stop reading, then asked the listener to stop. Every write ended with an incomplete body, every client saw EOF and the host rebound successfully. We repeated this on a temporary C# build that serialized the writes after one byte. It passed too. The test had asked every writer to do the same thing.

The [TLA+ control](../tla/Writers.tla) exposed a smaller example. Start three pending writes and let only reader 2 resume. If every completion has to wait for writer 1, there is no way to serve reader 2 before writer 1 changes state. Time can still advance, so checking deadlock and eventual shutdown misses the defect. TLC accepted the serialized version when we removed the independence requirement.

We pinned that first state to [a portable regression](../conformance#can-a-timeout-hide-a-stalled-writer). Resume 2 and demand its exact body, completion and EOF. Repeat for 3. Keep 1 blocked until expiry. The [temporary build](../evidence/check-shutdown.py) delivered one byte to client 2. Each public listener delivered all 16,777,216 bytes to both readers while the first still had queued output. [Measurements and limits](../spec/SHUTDOWN.md#what-reached-the-clients).

The adapter also needed a change. A single pending-task field loses earlier writes. We now track each write through its terminal event. In C# the host joins the report task too, since cancellation can end the listener's wait before the producer continuation publishes its result.

There are three claims here. [Lean](../lean/Shutdown.lean) covers permission across arbitrary histories with the same clock events. TLC checks whether an action is enabled in a bounded model. Loopback asks for actual delivery before a real deadline. Each needs its own evidence.

## 120 · The second send was never tried

The client example returned an error and published nothing after receiving two of three promised bytes. The original observer saw no successor. Was the connection safe? The example had already exited, so the observer could not tell whether the library would have accepted another call.

We [changed the .NET client in a temporary directory](../evidence/check-client-boundary.py) to restore readiness after a failed transport exchange. The original short-body check passed. Feeding the same bytes to an adapter that always attempts another send exposed a GET on the wire. The new [EOF adapter](../conformance#eof-and-a-second-send) captures the API's readiness answer and the actual second call independently. In [TLA+](../tla/ClientEOF.tla), checking only the wire would let an incorrect readiness answer pass.

We needed a positive check as well. Rattle accepted a function that retired every connection when we deleted the requirement to reuse a clean persistent response. [Lean](../lean/ClientReuseGate.lean) rejected those clauses. The new native decision is called only after successful framing. Showing that every real failure path prevents reaching it still needs caller evidence.

The [streaming comparison](../comparison/eof) added another distinction. Both Go and h11 made the entire payload available at 19 offsets where the message eventually failed. For a response delimited by connection close, however, a clean EOF immediately after the head was already enough to deliver an empty body. The [walkthrough](../spec/CLIENT-EOF.md) follows both cases. Recording payload length alone loses the framing decision.

Six response examples produced 798 schedules per public API. The large increase in the test count comes from moving one boundary, one byte at a time. It does not mean that 798 new protocol rules were discovered.

## 121 · The same proof, the wrong argument

We changed the .NET client to tell its reuse helper that the buffer was always empty. We checked the built helper byte for byte. It was unchanged. The altered client passed all 798 EOF schedules too. Every test stopped at the exact boundary or earlier.

We then let a [test stream](../tests/library/csharp/WindowProbe.cs) offer 43 bytes for a 42-byte response. With two-byte reads the client consumed exactly 42 bytes. With four-byte reads it fetched the extra byte too. The same body reached the application in both runs. Only the second should retire the connection. The altered caller reported ready in both.

That changed what we ask the next implementation to bring. Along with the event model and the post-framing decision, show **how the reader knows the unread count**. [Lean](../lean/ClientWindow.lean) now proves the accounting invariant for one buffer design. [The adapter](../conformance#control-the-last-read) tests it with exact read widths. The [artifact checks](../verification/client_reuse.py) catch a discarded argument in .NET CIL and Blood IR. We still owe a proof that the actual readers preserve the invariant on every path.

This is a deliberate implementation change in a temporary build. The new check adds no historical CVE coverage. [Walk through byte 43](../spec/CLIENT-EOF.md#when-798-passing-tests-miss-one-byte).

## 122 · A zero-byte read and a failed read

We gave all three clients the same [scripted transport](../conformance#control-the-last-read). Blood already accepted an implementation of its network effect. Rattle required a generic [client transport](../src/rattle#client-transports), including the operations needed to stop an upload without giving up the response. TCP remains the default. We exercised that path separately with ordinary exchanges, Expect and simultaneous uploads.

Then we changed one line in a disposable .NET build. If a read failed during a close-delimited response, we returned zero. The connection retired in both cases. It passed all 798 orderly EOF schedules and all 745 controlled read widths. **It published an empty 200 response after an I/O failure.** A caller that checks only the connection lifetime misses this.

The [TLA+ model](../tla/ClientEOF.tla) now distinguishes a terminal error from orderly EOF. Removing the publication invariant lets the changed model pass. The full check finds a trace with a complete head and no content bytes. [The runner](../conformance/check.py) maps it back to byte 19 in the close-delimited vector. [Lean](../lean/ReadEnd.lean) explains why even this empty prefix distinguishes the outcomes. For a complete length-framed response, the failure can remain queued for the next operation.

The three public APIs passed 1,572 [paired read schedules](../spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error) each. They also passed the earlier 745 controlled read schedules each. This tests how they respond to a delivered error. Real reset timing, cancellation and bytes discarded by the OS remain separate questions.

One .NET `shutdown.stream.expire` run exceeded the two-second test limit while other work was running. Ten immediate replays of this case passed with times from 1,016.7 to 1,052.9 ms. The original failure recorded no elapsed time beyond the threshold. We kept the limit and added timing for the draining and stopped observations on future overruns. The cause is open.

## 123 · The next byte changes owners

A complete 200 response followed by one extra byte has two different obligations. For our sequential GET client, a byte fetched beyond a self-delimited reply has no outstanding request to answer. For a successful CONNECT, **the byte belongs to the tunnel**.

Moving the [handshake reader](../src/csharp/SwitchReader.cs) from the fixture into the public C# library forced a lifetime decision. The fixture can keep using its original reader. The library returns the HTTP buffer to a pool when the method exits. The returned stream therefore takes a private copy of the unread slice and drains it before reading the transport.

We deliberately handed over an empty buffer. The compiled Upgrade decision stayed identical. A [two-byte read](../spec/HANDOFF.md#what-if-the-first-byte-has-already-arrived) lost the first byte. The TLC discard trace lost both bytes, yet the exchange finished. Removing the exact-output invariant admitted that model. We now check the [compiled copy](../verification/client_reuse.py), replay the trace through the public API, and [prove the buffer accounting](../lean/HandoffReads.lean) separately. The remaining gap is whether the live reader maintains the right cursor and relinquishes ownership exactly once on every exit.

The reusable [adapter](../conformance#transfer-a-client-connection) reports status, the number of bytes fetched at transfer, application input and all outbound bytes. Successful transfer of an empty stream differs from refusal even though both provide zero input. Only the successful caller may write. Blood and native Rattle still need public handoff adapters.

## 124 · An implementation that always says no

We used the [same 841 schedules](../conformance#transfer-a-client-connection) for a second public client. C# copies unread bytes out of a pooled buffer. [Native Rattle](../src/rattle/src/client_handoff.rs) moves its reader into the new stream. Cloning a socket for concurrent writes would also give the caller another way to read past the buffered bytes. We restricted that handle to writing. Both clients completed CONNECT and Upgrade with all three fixture servers.

Then we removed one line from the [switch contract](../src/rattle/outbound/src/lib.rt). A client that declines every Upgrade still satisfied every remaining requirement. [Lean gives a witness](../spec/HANDOFF.md#can-refusing-every-upgrade-pass-verification) where either answer is legal. Restoring the positive obligation rules out the refusal and makes the decision unique. A new client can now supply its [own Lean decision](../conformance/HandoffAdapter.lean), replay the same bytes and report those two kinds of evidence separately. The contract still assumes correct field classification. Blood needs a public client handoff, and all three public listeners need a server handoff.

## 125 · Every cut of two examples still tests only two status codes

The [Blood client](../examples/client#taking-ownership-in-blood) now moves the HTTP connection into a handshake. A successful call moves the original descriptor and unread bytes into a new owner. We tried to query the original handle after the call. The compiler rejected the program. This is a useful guarantee even before reasoning about status codes or fields.

Then we made CONNECT stop one code early. [All 841 tests still passed](../spec/HANDOFF.md#what-did-841-handoff-tests-miss). The observer had covered every read width of 200 and 201 but had never supplied a 299. Lean proved the changed decision disagreed with the contract for that status. We added 1,000 portable cases, one for every valid status under each intent. They exposed the omission in the rebuilt binary.

For a new implementation, enumerate small semantic domains separately from byte segmentation. Use a proof over arbitrary inputs for the decision and challenge the adapter with a real implementation change. Preserve the original group so the next reader can reproduce the gap. This experiment found a gap in our tests. It adds no historical CVE and makes no claim about overall defect rates.

## 126 · A successful write can still leave the owner waiting

We gave the [public .NET server](../src/csharp/Http11#accepting-a-protocol-switch) a protocol callback and asked when it could start. The RFCs define the wire boundary. They leave the local transport API to us. We chose to wait until the switching head has flushed. Otherwise the peer could be waiting for a response while the callback waits for the peer.

We [changed two builds](../spec/HANDOFF.md#how-could-the-proof-pass-with-a-missing-flush). Lean and the observer both caught a missing Connection check. Removing the flush preserved the entire compiled decision. Even the captured output looked right. Recording **bytes flushed when the callback started** exposed the error. Future servers can reuse that observation without sharing our API.

The larger async method also changed compiler-generated field numbers and branch distances. The [EOF extractor](../verification/eof_path.py) now identifies the selector store and both skip targets by their instructions and passes the actual distances to [Lean](../lean/EOFIL.lean). We reran the head and body EOF controls. The changed error paths still failed. This was a change in the verification tooling, with no change to the EOF rule.

## 127 · Two servers, one callback contract

The [Rattle server](../src/rattle#accepting-a-protocol-switch) now accepts the same scripted transport as .NET through its own API. The key observation is still the number of bytes fetched and flushed **at callback entry**. We reused the observer unchanged for the original 1,234 schedules. Then we added [288 request combinations](../spec/HANDOFF.md#which-decisions-can-a-new-server-test-on-the-wire) for both servers. The method, Host, offer and framing have to agree before the new protocol can start.

The most useful pair has the same decoded body. A GET with a matching nominated offer and zero Content-Length may switch. Send an empty chunked body instead and our policy keeps it in HTTP. An application that tries to reconstruct eligibility from the decoded body length has already lost that distinction. The two APIs carry the parsed decision into the handler.

We [removed the Host obligation](../evidence/check-native-grant.py) from the Rattle contract and changed the helper to ignore a mismatch. Rattle proved it. Lean showed that the weakened clauses allowed either outcome. Restoring that single clause made Rattle reject the altered helper. The wire case has its own expected answer, so it can challenge an implementation even when the helper and its contract change together.

The same ownership rule also calls for different kinds of evidence. .NET revokes the channel and drains outstanding operations. Native Rattle [rejects a callback that tries to extend the borrow](../evidence/check-rattle-borrow.py) during compilation. Neither check proves the parser supplied the right suffix. That still requires observing the bytes and connecting the real reader to the model.

## 128 · Did the client actually offer the protocol?

The [Blood server](../src/blood#accepting-a-protocol-switch) now uses the same [handoff schedules](../conformance#transfer-a-server-connection) as .NET and native Rattle. The distinction worth carrying into a new implementation is between a connection option and an offer. [Two requests](../spec/HANDOFF.md#can-a-server-select-an-unoffered-protocol) differ by one header. Testing only the successful switch lets a duplicated nomination check stand in for the missing membership check.

We changed the Blood helper to read nomination twice. The original and changed compiler output both had 25 basic blocks. [Lean](../lean/BloodServerAgreement.lean) checks what the branches read and where they lead. It gave opposite answers on the missing-offer case. The independent observer saw an extra callback. Changing the caller to pass a constant instead left the helper proof intact. The [call-site check](../verification/ir/classify_switch_call.template) caught that change.

Adding a field to the request also moved the offsets in an existing client check. We had to review the [client call site](../verification/ir/accept_switch_call.template) even though its rule was unchanged. This is the maintenance cost of checking a compiler's concrete layout. Keep the shared predicate, executable examples and observation format independent of those offsets.

All three libraries passed 1,522 server schedules each. Each public client echoed 262,171 bytes in both modes against three public servers and three fixtures, for 36 loopback exchanges. Blood rejected retaining the write callback and reusing a moved descriptor. The library still relies on cooperative cancellation and uses a worker for the duration of a switch. We have no end-to-end proof of parsing, callback timing or network delivery.

## 129 · A proof that starts one field too late

What state does an Upgrade field inherit? [The portable reader](../conformance#check-the-same-upgrade-fields-in-both-roles) now takes the summary and the remaining empty-member allowance from earlier lines. A fresh-state proof let a reader reset the allowance on every line. [Lean proves](../conformance/UpgradeControl.lean) that this reader satisfies the weak rule and violates the stronger one. Asking whether joining two adjacent lines changes the result made the missing obligation concrete.

We [changed one assignment](../evidence/check-server-handoff.py) in a temporary .NET build. All 1,841 earlier client schedules and 1,522 earlier server schedules passed. On a list split into eight and nine empty members, the client accepted a 101 and the server reached its handler. The same list joined with a comma failed as intended. Our limit of 16 is policy. We are measuring the consistency of that policy across equivalent line layouts.

The original and changed .NET builds have identical server eligibility instructions, protocol lookup and 33-byte counter update. [Seven bytes at field entry](../spec/HANDOFF.md#can-a-line-break-change-the-decision) changed the outcome. Lean now checks the extracted counter policy and lookup together, assuming the reference byte classifier. Linking the real classifier and the calling loops remains open.

All three public libraries exercised 334 shared lists twice in each role. A new implementation can reuse the lists independently of Lean, or supply its own Lean reader and prove the composition law. The two observations answer different questions. The first checks a particular executable on concrete bytes. The second covers arbitrary field sequences in a model.

## 130 · The right helper can receive the wrong count

We moved the Upgrade counter into the field loop in temporary Blood and Rattle builds, repeating the [.NET experiment](../spec/HANDOFF.md#can-a-line-break-change-the-decision). All three changed readers passed the earlier 1,841 client and 1,522 server schedules apiece. They accepted 16 empty members on one or two lines and rejected 17 on one line. Splitting 17 across two lines exposed the reset in both roles.

Rattle rejected four changes inside the [two functions](../src/rattle/upgrade/src/lib.rt) with full contracts. It accepted the changed caller using the same checked functions. That caller gave a perfectly valid zero to a function whose job was to add one. [Lean](../lean/NativeUpgrade.lean) now makes carrying the previous count explicit when applying these contracts to an arbitrary sequence of fields. The Blood check also reads the entry store from emitted IR. The next missing link is how the real loops find, classify and pass each member.

[Two existing validation examples](../comparison/VALIDATION.md) helped separate application answers from protocol requirements. The example apps answered an unsupported Upgrade with 200. Our handoff fixtures decline an unsupported offer with 403. Both decisions keep HTTP in control. Encoding either status as the universal rule would exclude the other correct behavior.

## 131 · A field order the client never saw

We changed the .NET Connection reader to clear the Upgrade summary and empty-member count. The [compiled Upgrade reader](../verification/upgrade_member.cil) still matched its pattern. All 2,509 prior client handoff schedules passed. The old server suite already rejected this change at `mixed empty`. The difference was in the order of two headers.

[Lean](../lean/UpgradeMember.lean) explains why the 334 shared lists could never catch it in their previous layout. Connection arrived first, so the reset simply restored the initial state. The [new test](../spec/HANDOFF.md#does-the-order-of-connection-and-upgrade-matter) puts Connection into every gap among Upgrade lines. In `fields.list.m.0.at1`, a single valid offer arrives first. Both changed peers lose the match. The .NET field access check also detects the unexpected stores.

A second temporary build compared the name of a versioned protocol case-sensitively. The original counter, lookup and server eligibility checks could not distinguish it. Lean evaluated the two extracted modes on `ChAt/Ab`. Both observers rejected the changed build. To isolate the reason on the server, we stopped at the end of the head. With an HTTP-looking suffix, a refused switch could dispatch another request and fail the handler count first.

The unchanged C#, Blood and native Rattle libraries each passed 3,805 client and 3,486 server schedules. This round extends the tests in all three languages and the classifier evidence in C#. The proof still assumes delivery of the right fields across awaits. Blood and Rattle still need their own links from the byte classifier to the shared grammar.

## 132 · A failed response can still write five bytes

Our old 205 check asked whether the client returned a response. That was enough to keep a private response buffer out of the caller's hands. Once a caller supplied the destination, we needed a second question. What reached it before the failure?

We [removed the early guard](../evidence/check-download.py) in a temporary .NET build. Both versions failed and retired the connection. The changed build delivered five bytes first, with either a Content-Length or chunked framing. We now [observe the prefix](../spec/DOWNLOAD.md) in all three languages. A bad trailer is a useful counterexample to a blanket promise of no writes on failure. The application may already have every byte it expected.

[Lean](../lean/Download.lean) separates ordered delivery, the completed response and reuse. We reused the Rattle content predicate to choose a budget before delivery. The proof assumes correct byte classification. The tests observe actual calls. Proving the decoder and the lifetime of each borrowed slice remains open.

For a 1 MiB fixed response, the [.NET allocation probe](../bench/csharp#client-downloads) measured 1,376 managed bytes for a download versus 1,050,200 for a buffered send. The next measurement needs delayed destinations and real I/O. The Blood callback and Rattle writer still block their calling thread.

## 133 · Same request, different source cursor

We borrowed a stream containing `abcd` and limited an unknown-length upload to two bytes. The .NET client sent a chunk containing `ab`. It needed to read `c` to learn that the source exceeded the budget. Who owns `d`?

Changing one literal in the [compiled read decision](../evidence/check-source-read.py) consumed it. Both builds sent exactly the same bytes, rejected the upload and retired the connection. Monitoring the wire alone missed the difference. We now check the [application cursor](../spec/UPLOAD-SOURCE.md) as well. A fixed-length upload of two bytes has a different contract again. It can stop at `b` without checking EOF.

The [Lean argument](../lean/SourceRead.lean) applies to arbitrary finite sequences of successful writes followed by at most one overflow read. A pending read can consume a larger slice when a write fails or the caller cancels. The .NET checks exercise those ownership boundaries. We still need to verify the loop and bring the public source API to Blood and Rattle.

## 134 · Who owns the upload cursor?

The first Blood source callback tried to advance a captured local variable. The compiler rejected that write because the callback can run on a worker. The [test producer](../tests/library/blood/source.blood) now shares its cursor through an atomic and observes it after the writer joins. That resolved how to share the cursor. We still had to specify how far it may move.

We [changed the native Rattle reader](../spec/UPLOAD-SOURCE.md#what-if-the-contract-forgets-a-byte) to request two bytes at the limit. Rattle rejected that implementation. Removing just the clause for chunked uploads at zero remaining bytes let the same change pass. Lean caught the missing obligation by comparing the contract with an independent definition of the requested count. It also caught a changed return value in the Blood IR.

We made the cursor observable in the [portable suite](../conformance#how-far-can-a-client-read-from-an-upload). Each of the three clients passed 67 schedules. All nine client/server pairings also completed four streamed echoes and a follow-up GET on one connection. The remaining ownership problem is on the server. Today the handler receives an already buffered request. A streaming handler could stop early, leaving the server to decide whether it can safely finish reading the request before dispatching the next one.

The first replay used .NET examples carrying an older assembly revision than the test adapter inspected by Lean. The read decision was unchanged, but the assembly hashes differed. We rebuilt the examples and pressure adapter, then repeated the suite. [Verification](../verify.sh) now compares each application’s copy of `Http11.dll` with the one used by the CIL checks. This guards against combining results from different builds.

## 135 · The handler is done. Is the request?

Send one byte of a three-byte POST and wait for the server. A handler that has already decided on its response should be able to return it. We tried requiring the server to consume the other two bytes first in the [model](../tla#when-the-handler-stops-reading). TLC reached a deadlock. The peer had no reason to send more until the response arrived.

Kestrel and Go make [different choices about consuming unread data](../spec/REQUEST-END.md#how-do-other-servers-handle-unread-data). We made draining explicit in the .NET API. Without a completed read or drain, a normal return signals closure. With chunks even reaching the final payload byte leaves framing and possible trailers to read.

Our original safety question allowed a trivial implementation that closed every connection. [Lean](../lean/RequestEnd.lean) shows why, and TLC accepts exactly that change when we omit Useful. The new rule requires preserving eligibility after a complete persistent request too. Reversing the compiled .NET decision broke both the Lean check and the [TCP replay](../conformance#stream-a-request-into-a-handler). The decoder still has to supply the correct completion flag.

For a 1 MiB fixed body the [allocation experiment](../bench/csharp#reading-a-request-body) measured 1,712 managed bytes per streaming request against 1,050,626 buffered. The reader reused an 8 KiB application destination. We still need to measure readers that suspend, and applications that retain data. Blood and Rattle still buffer incoming public requests.

## 136 · Can a correct server close every connection?

The first [request completion contract](../spec/REQUEST-END.md#what-does-a-passing-proof-miss) said to close on incomplete input or an existing close reason. We removed the remaining clause and replaced the decision with a constant. Native Rattle proved the changed program. Lean rejected the incomplete contract against an independent definition of eligibility. The missing clause encodes a useful service guarantee we chose. HTTP still permits the connection to close for other reasons.

The [Blood handler](../src/blood/request_body.blood) receives a read callback. In [native Rattle](../src/rattle/src/request_body.rs) the checker could not justify lending the transport through a mutable trait object for the handler’s lifetime. Keeping the concrete transport type in the reader let the handler borrow it directly. Both readers retain a failure after a partial read and override a handler that ignores it. Our proof covers the last decision given correct flags. We still owe the proof connecting those flags to every consumed byte.

All three servers passed the same [48 schedules](../conformance#stream-a-request-into-a-handler). The peer withholds the first byte until dispatch and the suffix until the first read. [Draining 1 MiB](../bench/REQUEST-READERS.md) increased final median RSS by less than 0.17 MiB compared with 64 KiB for every server and framing in this run. That observation gives us a reason to measure many concurrent uploads next.

### The observer made a stronger assumption than HTTP

The first full replay failed on the existing client case for a 205 with a positive length. Native Rattle can reject the response at the head. If the final content byte arrives separately, closing with unread data can reset the connection. In 500 repetitions with the peer withholding FIN, the old observer failed 73 times while reading for a successor. It required a clean FIN even for this rejection.

The [revised observer](../conformance/run.py) still sends the entire response, checks for successor bytes and verifies the client exit and empty output. Only the final read for this invalid response also allows reset. All 500 repetitions passed with whole and bytewise writes. A [control](../conformance/test_runner.py) rejects a successor byte and a reset on a normal closing response. This was an observer defect. We changed no client code.

## 137 · A reply arrived early. Who owns it?

The single-send client retires a connection when its final response leaves bytes in the read buffer. Carry that decision into a pipeline and it can throw away a reply the application is already waiting for. The [new decision](../spec/CLIENT-PIPELINE.md) asks how many requests remain. A 103 also has an owner. Removing HEAD on that interim would make the next 200 look like a GET with 900 bytes of content.

We removed the clause requiring the client to advance on a persistent final with a queued successor. Native Rattle then accepted a change discarding the successor whenever bytes were buffered. The full contract rejected it. Lean rejected the weaker contract against the independent ownership rule. It also rejected changes to the advance result in copies of the Blood IR and .NET CIL.

The most useful control left the compiled C# helper unchanged. Its caller passed `false` for “more outstanding.” On an early closing 204, both programs published one 204 and closed. Only the altered caller reported that all three requests had completed. [The observer](../conformance/pipeline.py) needed a separate batch result. Omitting `Reported` from the [TLA+ checks](../tla#client-pipeline) let the corresponding fault pass.

All three public clients now accept bounded batches of bodyless GET, HEAD and OPTIONS requests. Each passed 160 schedules against the scripted origin. The .NET checks also varied the read width 138 ways and changed the input list during an awaited callback. These results leave flow control on large or stalled batches, recovery policy, protocol handoff after a batch and verification of the caller loops open. We have no pipeline speed comparison yet.

### How many requests actually ran?

In [27 local relay exchanges](../spec/CLIENT-PIPELINE.md#did-the-server-process-the-unanswered-requests), each origin answered every request. The relay withheld the last two answers, the last answer or none. All nine client/server pairs correctly distinguished a short batch from a completed one. From the client’s perspective, a server that stops after one reply and a relay that delivers only one reply can produce the same observation. A retry decision needs more information than the number of outstanding requests.

## 138 · When does an extra byte change owners?

The pipeline test asked whether another GET could run. Our switch test began with a fresh client. Neither tested the transition from a batch into a tunnel. We joined them with [one scripted transport](../spec/CLIENT-PIPELINE.md#can-we-switch-after-a-batch) and made the client attempt a switch even after retirement.

Two successful callbacks can leave the client unable to send. An extra byte already read past the batch has no outstanding request. A byte read past a successful switch belongs to the new owner. We now record the actual writes and the opaque stream, alongside the callback count and the result of the batch. All three clients passed 1,094 schedules each and all nine public pairs echoed the test payload after both switches.

We then [changed just one argument](../spec/CLIENT-PIPELINE.md#what-did-160-passing-tests-miss) in a temporary .NET build. Always reporting an empty buffer passed all 160 ordinary pipeline schedules. The changed client wrote both kinds of switch request when it should have refused locally. Checking only for a failed switch would still miss the defect.

The [model](../tla#switch-after-a-pipeline) exposed a missing obligation. We could prove that the new owner had an accepted response and still allow a request on a retired connection. Removing the permission invariant let that faulty model pass. The new adapter also rejects a single unexpected outbound byte.

We revisited the [caller experiment](../spec/CLIENT-PIPELINE.md#a-correct-helper-can-receive-the-wrong-question). Lean relates the queue suffix to the index test given a valid current index. We added regression checks on how the .NET and Blood callers construct those arguments and enabled the missing axiom-report check for the pipeline module. A wrong loop index or stale close flag can still reach a correct helper. Proving that neither happens in the full readers remains open.

## 139 · When the write completes after cancellation

A 63-byte batch has an interesting cut at [byte 32](../spec/CLIENT-PIPELINE.md#what-if-the-write-stops-at-byte-32). Exactly one request has been accepted by the transport. The application gets no answer. That observation alone cannot tell it whether the origin executed the first request. Each implementation now runs 189 portable write schedules that check the exact prefix and the next attempted operation.

The runtimes expose different evidence. Blood already reused a single exchange deadline, which we tested with a virtual clock. Rattle used a per-call wait inside a write-all loop. We changed the pipeline to share one budget across the write attempts and flush. Its clock contract rejects both renewal and allowing time at equality. Dropping the positive-time clause makes a broken clock that always expires provable.

The .NET API passes a cancellation token to the transport. A pending operation can still return success. We now check that token immediately after both awaits. Removing either check in a temporary build was caught independently by [Release instruction inspection and the pending-operation test](../evidence/check-pipeline-write.py).

The first property we wanted was that a cancelled exchange never proceeds to a response read. [TLC](../tla#writing-a-batch) showed what that misses. A client can start a flush after cancellation, then stop before reading. We added a separate obligation at the write completion. The model assumes I/O eventually returns. A real socket under sustained backpressure remains a separate experiment.

## 140 · One request became two after recovery

We had proved a statement about the bytes the sender accepted. We still needed to ask what was readable at the other end when the caller moved on. We stopped a TCP reader and waited for a GET on a fresh connection. At that instant the old socket held one complete request. Draining it after the client exited yielded two. We saw this in all 30 stopped-reader timeouts and all ten C# caller cancellations.

We added a deliberately false conjecture to TLC. Once the client retires, the server can never dispatch the old GET. TLC refuted it even with replay forbidden. The [new Lean proof](../lean/DelayedDelivery.lean) separates the byte boundary from the version of the value at that boundary.

[Replaying the same bytes](../spec/DELAYED-DELIVERY.md) against seven stores made the distinction visible. If an independent PUT finished before the final bytes were released, the old GET read the new value. Moving the PUT after the GET reply restored the old value. A caller can safely retire a connection and still know very little about the work it left behind.

## 141 · A failed close erased a 204

We made a duplex stream throw from disposal. A complete 204 disappeared. A failed write and a cancelled pipeline also reported the close error. All three had correctly retired the connection. Our previous tests could check the bytes and ownership and still miss what the caller learned.

[The C# client](../spec/RETIREMENT.md) now preserves the primary result and records a separate automatic cleanup failure. A second experiment cancelled while a custom stream was returning a valid CONNECT or Upgrade head. Both calls used to return a live stream. We added a final token check. TLC refuted our first wording because cancellation can still arrive between that sample and the atomic claim.

We extracted the claim and disposal constants from Release code. Lean rejected a change that left the HTTP client busy after handing the stream to another owner. It accepted a change that rethrew the cleanup error. The ownership theorem had no requirement about exception precedence. A separate TLC invariant and a public test both caught that change.

One earlier control changed meaning. Removing the post-flush check now passes the transport test because the reader also checks cancellation before fetching bytes. The instruction check still detects the omission. Removing both guards lets the pending flush start a read, which the transport test detects again.

## 142 · The last read used the rest of the budget

After a CONNECT request our scripted peer sent four bytes, `HTTP`, then reset the connection. Native Rattle reported invalid data. The parser had discarded the reason the read stopped. With a complete 403 and a failing close, Blood lost the refusal. Both clients had released the transport exactly once. We needed a second question in the spec. **Which outcome reaches the application?**

We added [two model changes](../tla#retirement-and-handoff) and replayed each failure against the old and new libraries. The three clients now pass [874 shared schedules each](../conformance#fail-a-client-switch). Reporting the close failure alongside the refusal required changing Blood's public pattern to `.Refused(cleanup)`.

Then we tried a 19-byte success with a 19 ms budget and charged a millisecond per byte. Blood used to hand out the stream. The last read started in time and finished at expiry. We added a check before transfer and changed its comparison from `>=` to `>` in a temporary build. **All 874 cases still passed.** A [virtual clock and a check of the compiled comparison](../spec/SWITCH-FAILURE.md) caught the change. Lean assumes the clock inputs are accurate. We still need to establish when the actual loops sample them.

## 143 · A successful Upgrade with an empty echo

[Go's half-close test and nginx's completion condition](../spec/UPGRADE-RELAY.md) suggested a question our direct tests never asked. Does an upgraded connection still carry bytes back after the client stops sending? We made an origin wait for EOF and then send `OK`. Through Go the two bytes arrived. Through nginx the client saw EOF.

The C# and Blood probes used to shut down the send side at the end of stdin. In [13 of 18 nginx trials](../comparison/upgrade/results.csv) a clean exit hid a short echo. Native Rattle already waited for the expected count. We added that option to the other two probes. All nine pairs through both proxies returned the full 262,171 bytes in each of three runs.

We almost turned that result into a general rule. [TLC](../tla#when-can-the-client-send-fin) showed a deadlock if the origin itself waits for EOF. [Lean](../lean/EchoRelay.lean) requires an ordered prefix. The observer catches a repeated byte even when the length matches. The actionable requirement is to specify how the next protocol signals completion and whether each intermediary supports it. The HTTP parser cannot decide that.

## 144 · A proxy and an origin shared one test value

We changed the C# CONNECT serializer to write the connection default into Host. All 3,805 existing handoff schedules still passed. In those checks the default was the destination. Changing status codes or moving read boundaries could never separate those expressions.

We added an explicit destination to the three public clients. [Lean checked the selected operands](../spec/CONNECT.md) in the C# build and the control. A new socket case caught the wrong Host. A TLA+ control still passed when we removed the destination invariant. For future protocols, give each role its own value before enumerating schedules.

Then nginx accepted CONNECT and all three clients refused the tunnel. Its 200 carried `Connection: close`. The [comparison](../comparison/connect) reads headers directly because the log variable also reported close for two keep-alive replies. We kept strict closure as the default and made the exception explicit. With the positive requirement removed, Rattle verified a client decision that ignored the option. Lean showed why both decisions fit. Restoring the requirement made the distinction testable.

All nine pairings completed HEAD, binary echo and GET through the opted-in tunnel. We still need independent release builds, more intermediaries, sustained pressure and evidence that the real callers supply every modeled input correctly.

## 145 · When a mutation never reached the caller

The CONNECT option raised a question about an ordinary GET. Could opting in to a tunnel also permit a switch on a 101 with `Connection: close`? Our Upgrade tests always left the option off. Our compatibility tests always sent CONNECT. We deliberately widened the exception in C# and Blood. Both builds passed all 3,805 handoff and 50 destination schedules. [One new case](../spec/CONNECT.md#where-can-a-wrong-decision-hide) caught both changes by enabling the option and reading a closing 101 one byte at a time.

In native Rattle, changing the caller passed even the 4,080 new schedules. We had previously credited the CONNECT work with rejecting closing interim responses. The [reader already did that](https://github.com/davidfowl/wirelab/blob/93e41c6/src/rattle/src/message.rs#L283), including for a 101. We let a closing 101 through that check as well. The same one-byte case now caught Rattle handing the stream to the wrong owner.

[Lean](../lean/ConnectGate.lean) explains why the first edit was invisible given the reader rule. [TLC](../tla/ClosePolicy.tla) found the bad handoff and accepted the altered model when we removed the safety property. The C# selector proof also passed because the change came before the selector. We extended the check to the preceding branch. We still have to establish that the actual readers deliver the classified inputs the proofs assume.

## 146 · Drained with a failed read

Stop a listener after the application has consumed one byte. Give it five seconds of grace with half a second left on the upload. All three hosts reported Drained. All three applications reported failure. [Both observations were correct](../spec/SHUTDOWN.md#can-a-failed-upload-count-as-drained). One describes retirement of the worker, the other describes completion of the HTTP message.

A temporary C# change reset the body timeout on stop. Success and grace expiry still worked. We had to let the older timer win to notice the extra half second, and we had to time it. The altered host still reported Drained. The same problem survived in the model when we removed the original deadline invariant. We now keep both clocks in the proof and test a blocked read and a blocked trailer drain separately.

## 147 · Handling a feature and offering it to applications

The [Go Early Hints test](../comparison/PARITY.md) made a useful distinction. Go exposed each 103 to its trace callback. Our three readers correctly kept both sets of hints out of the final response, then read the next reply. Our applications have no way to see the hints, and our handlers cannot produce the same sequence. A passing protocol test and an open API feature belong on separate rows.

## 148 · A smaller allocation is easier to show than a faster server

We removed the intermediate mixed-case field name in .NET 11. Host gets its existing canonical string. An exact comparison matters. A temporary prefix comparison caused a valid Host-X field to collide with Host. The Lean example and the public handler test both caught the change.

[Eight paired runs](../bench/csharp/fields) saved 64 bytes per short GET and 1,664 with fifty extra fields. A request with one wide field allocated less but had a worse median CPU time. The [seven-server run](../bench/csharp/fields#how-do-the-seven-servers-compare-now) put nginx first on median CPU and native Rattle first on peak memory for the short GET. The workload leaves many questions open, including which design handles slow readers best at the same offered load.

## 149 · When the proof reader stops recognizing the code

The network suite passed. The separate Blood upload check stopped before it could tell Lean which argument the compiled caller passed. The compiler had shifted the register numbers in both loops by one at the gate calls. We checked the loads and branches on each side of the 100 Continue grant. The caller still carried its count forward.

The [revised check](../evidence/BLOOD-GRANT.md) includes the status and deadline loads alongside the saved count. The reader rejects swapping these same-typed operands in the extracted instructions. Passing zero instead has a defined meaning in the model. We rebuilt that change and Lean rejected restarting the count. A broken connection between the executable and the model should stay visible even when every wire test passes.

## 150 · A correct destination can hide the wrong Host

We made the transport peer, the previous request and the destination all different. The [proxy observer](../conformance/forward.py) caught a .NET caller that passed the proxy authority through the correct selector. The origin would see a perfectly good Host after the proxy replaced it. Removing just the first-hop agreement property from [TLA+](../tla/Forward.tla) makes that error invisible.

A second question came from [Go's writer](../comparison/forward). Does appending a slash always preserve meaning? For server-wide OPTIONS the last proxy uses an empty path to recognize the asterisk form. Deleting that obligation let native Rattle prove a decision that kept the asterisk in the URI. [Lean](../evidence/check-forward.py) exhibited both allowed results. The repaired contract fixes the decision. The [socket test](../spec/TARGETS.md#why-does-a-trailing-slash-matter) still has to check what gets written.

The [first .NET comparison](../bench/csharp/forward) found an allocation deficit on all six pairs. Identical bytes on the wire gave us a way to investigate the client without changing the workload.

## 151 · Does pooling close the allocation gap?

Each of three internal .NET client operations has one consumer. That let us use a pooling async method builder without exposing pooled operations through the library API. The [controlled reader](../tests/library/csharp/ClientChecks.cs) checks earlier responses after later operations succeed or cancel. We still trust the runtime to recycle state machines correctly.

In [six matched groups](../bench/csharp/forward#what-if-the-internal-awaiters-can-be-reused), median allocation fell 19.8%. We still allocate almost twice as much as SocketsHttpHandler. Timing varied considerably, including a group where pooling almost doubled CPU time. The next measurement should separate inline completion from suspension and attribute the remaining allocations before making another change.

## 152 · The last byte can arrive after the deadline

Our old timeout tests made progress midway through a request and checked when the server closed. They never asked whether a successful response write could finish too late. Rattle's buffered path let successive writes spend a fresh wait. The .NET transport could ignore cancellation and report success while a whole second request sat in the reader.

We made [the final return a decision point](../spec/TEARDOWN.md#what-if-the-last-write-succeeds-too-late). The Lean model now accounts for the last interval and cancellation. In a changed .NET build, dropping only the completion check dispatched another handler after a cancelled HEAD. The test makes that visible without depending on a socket read.

Blood had a related cost. Its buffered trailer path copied the body into a buffer kept for later requests. A large body can now travel as a borrowed slice between validated framing and a separate trailer suffix. The controlled transport checks the actual slice length, cuts on both sides of it and replay of the next response. We still need process memory measurements with many slow readers.

The virtual clock also changed the compiled Blood test program. It generated two response encoders. The [IR check](../verification/outbound.py) used to assume exactly one. Each copy must now call the same checked helpers. Passing the same wire cases would not establish that link.

## 153 · What did the comparison actually measure?

The old three-byte GET asked Kestrel to route through Minimal APIs and allocate a fresh array. Our handler used a static writer. Even the GC settings differed. We could measure the applications, but we couldn't attribute a difference to the HTTP servers.

We put both handlers into [one .NET 11 executable](../bench/paired) and gave them the same precomputed responses. Each trial checked all response bytes, field order and connection closure. C# spent less CPU in 14 of the 16 pairs. Kestrel allocated about 221 managed bytes per small GET. Our library allocated over 1,150. On 64 KiB responses C# allocated less in all eight pairs. The small reply now gives us a concrete regression target. The two higher p99 medians are a reason to keep measuring latency independently of throughput.

## 154 · Which check actually rejected the request?

We wanted to stop allocating a string for every input line. The C# server now finds two spaces in borrowed bytes and materializes the values that must survive a refill. The [ownership test](../tests/library/csharp/RequestLineChecks.cs) reads the first request again after the next one has finished and the connection buffers have been returned.

That change gave us a useful experiment. We made the splitter reject a tab in the version suffix in place of a space. Public tests passed. An extra space reached the version reader, which rejected the request anyway. [Lean rejected the compiled operand](../spec/START-LINES.md#how-could-the-wire-tests-miss-a-changed-splitter). Changing the second separator as well would have hidden that distinction, so we used a separate build. Both checks caught that change.

This is a contract we chose for one helper. Blood and Rattle can defer the last space check to their version readers. All three public servers passed the same 237 additional request-line schedules each, including the fate of the next request on the connection. The proof covers the split under the stated runtime assumptions. Network segmentation, buffer lifetime and the other two implementations still require separate evidence.

## 155 · Did we get faster?

Parsing borrowed bytes saved 280 managed bytes on a short GET when every read completed inline. The application still owns its request values. It can keep them after the server returns the read buffer to the pool.

The first socket trials had lower allocation and usually higher CPU. We [repeated them](../bench/paired/reader) with one copy of the benchmark executable, longer batches and no concurrent proof jobs. Allocation fell in all 24 pairs. Small replies used less CPU in 10 of 12 pairs. For large replies the median p99 rose with both one and four outstanding requests.

In a separate run against Kestrel the same library used less CPU in every pair. That result coexists with a small-response allocation cost about three times Kestrel's. The measurements answer different questions. Before changing the writer, we should repeat the large transfer on dedicated machines and separate the cost of suspending a read from the cost of decoding fields.

## 156 · What would we see if the code never changed?

The earlier 64 KiB p99 increase [reversed when we repeated the comparison](../bench/paired/reader#does-the-64-kib-latency-increase-repeat). Then we copied the same server into both directories. With four lanes and a 64 KiB response, the median within-pair difference was still 258 µs in magnitude. We can reproduce the workload. We cannot yet attribute the earlier change in latency to the reader.

Allocation was easier to isolate. We split Host after its first two bytes in every request. The [test transport](../bench/csharp/SuspendedReadProbe.cs) can return a fragment inline or wait for the server to register its continuation. Removing the pool from ReadLineBytes cost nothing when only the first read suspended. It cost 144 B per GET when the second read suspended. The first wait happens before entering that method. The [other controls](../bench/paired/reader#what-does-pooling-save-when-reads-suspend) account for the rest of the 704 B difference when both reads wait.

The experiment relies on a single thread and a warm pool. It gives us a reproducible cost per path. It leaves open how often a real socket takes each path and which thread resumes it.

## 157 · Can every byte be correct and the write still fail?

Blood already offered multiple slices to its transport. Rattle sent a chunk's size line, payload and CRLF separately. We tried a vector of borrowed slices. The [first trace](../bench/rattle) showed four fewer sends per two-chunk exchange. It also showed that the writer built a vector for an empty fixed successor. We now write just the head when both other slices are empty. Checking the payload alone would lose the terminal chunk and trailers of an empty chunked response.

Then we changed one comparison in the [Lean cursor model](../spec/OUTBOUND.md#when-is-the-last-slice-finished). A write consuming exactly the remaining bytes left a single empty slice. All the byte-preservation claims still held. A writer waiting for the list to become empty could ask the transport to write again and treat the zero result as a failure. We added a separate condition for finishing and made the portable kit require that the altered model fail that condition.

Native Rattle passed 261 partial-write and fault schedules. In the longer loopback comparison the revised writer used less CPU in 13 of 16 chunked pairs. Fixed length split evenly. Final resident memory rose slightly in all three cases. The slice proof assumes a transport that reports the prefix it actually took. We still need to link that model to the compiled cursor and measure worker availability with many slow readers.

## 158 · How many slots did a disconnect return?

The [original check](../spec/CONNECTIONS.md#what-if-the-client-stops-reading) established that a spare worker could reply while a writer was blocked. With two writers blocked we need a stronger question. Can a single replacement make progress while the second writer stays blocked, without letting *both* replacements run?

We split disconnect, cleanup and release in [TLA+](../tla/Recovery.tla). Releasing early still satisfied the capacity and progress requirements once we removed the cleanup rule. [Lean](../lean/Pressure.lean) accounts for admissions and releases at every finite prefix. The [socket test](../spec/CONNECTIONS.md#when-can-a-listener-reuse-a-slot) checks eight combinations of order and outcome at the configured listener limits. All three servers passed. The test can see the responses and reuse. It cannot tell whether a worker finished cleanup before returning its slot.

Rattle had a separate startup problem. A worker could block in accept before another launch failed, leaving a scoped join waiting. The ordinary listener now admits workers only after the last successful launch. The [fault injection](../evidence/check-rattle-startup.py) forces a failure after one real worker starts. Setting readiness true prematurely lets that worker enter the loop. This check uses rustc. The native server ran the ordinary success path with cached compiler dependencies.

## 159 · Were the servers really faster with six paused readers?

[Every scheduled p99](../bench/occupancy) fell when we paused six readers. That held for both request streams on all four servers, even after moving the driver to a separate CPU. Then we looked at when each GET started. That delay also fell in every comparison. Each stream can only issue its next request once the previous response finishes. Its lag includes both missed wakeups and waiting behind prior requests.

We kept the original schedule and both recordings. Every paused peer had queued output at both samples. Every server handled eight live replacements after each interval and returned to its starting socket count. We still need longer trials, independent load generation and allocation measurements to explain the CPU and RSS changes.

## 160 · Did the worker really exit?

The ordinary Rattle listener waited for all child launches before opening the gate. The graceful listener could already have dispatched work by the time a later worker failed to start. We now use [one gate](../src/rattle/src/phase.rs) and keep the caller's role explicit. In ordinary mode the caller takes the last slot. In graceful mode it monitors shutdown. The [Lean sequence and TLC interleavings](../spec/SHUTDOWN.md#when-is-a-listener-ready) account for that difference.

We made the OS deny one worker stack after an earlier launch succeeded. The first version of our check required every worker to enter its Linux exit call before the process started exiting. Even explicit joins sometimes failed that check. Reading the pinned runtime explained why. The callback and thread-local teardown can finish before the kernel retires the task.

We changed the [host](../src/rattle/checks/shutdown.rs) to wait for permission to exit after the library returned an error. This left time to inspect every thread ID and bind the same address while the host was still alive. All seven ordinary and eight graceful failure positions passed. The measured virtual stack reservation was 8,400,896 bytes per child. That number is not resident memory. The [observer](../tests/library/rattle_startup.py) measures it on each run.

## 161 · Did shutdown end the read early?

During concurrent builds we pinned the server suite to CPU 0. The C# fixed-length upload schedule reported an active exchange ending before release or deadline. Several checks shared that error message. It could have come from the host control pipe or a peer socket. We cannot reconstruct the event from the old log.

We instrumented the [observer](../conformance/shutdown.py) to name the stage and every readable descriptor and report the elapsed wait. We kept the one-second body budget, the original 50 ms allowance and the failure condition. Twelve repetitions of that single schedule on CPU 0 passed. The time from the observer's paused checkpoint to its read result ranged from 994.9 to 1,058.9 ms. The body's timer starts earlier than the checkpoint. We have no evidence to attribute the initial failure to either the listener or the observer.

## 162 · Was the observer late?

The [previous check](#161--did-shutdown-end-the-read-early) waits until 50 ms before the deadline and fails if anything is readable when it wakes. It never compared the wake time with the deadline. An observer descheduled for longer than 50 ms sees a punctual host and reports it as early.

We left the C# host unmodified and stopped only the observer with SIGSTOP for 150 ms across the body deadline. All eight runs of `shutdown.read.deadline` and `shutdown.trailers.deadline` failed with the old message, about 1,084 ms after the request was sent against a budget of 1,000 ms. All eight runs without the pause passed. Six busy loops per CPU did not trigger it in 80 runs.

The [observer](../conformance/shutdown.py) now fails such a run as inconclusive. It does not pass it, because a late observer cannot rule out an early host either. With the pause, all eight runs reported inconclusive. A host given an 850 ms budget was still rejected as early in all eight runs. The budgets and the 50 ms allowance are unchanged.

This shows one way to produce the original message without a listener defect. The old log has no timing, so it cannot tell us whether that is what happened. Blood gave the same three results, eight of eight each.

## 163 · Why did this exchange fail?

`Drained` and `TimedOut` describe connection slots. A host that drained cleanly could have refused every upload. The C# listener now [counts how each exchange ends](../src/csharp/Http11/README.md#counting-how-exchanges-end) and separates deadlines, overload, application failures, refusals and broken connections.

The status code cannot supply this. A handler may return its own 503, and a failure after the head leaves no status at all. The exception type is not enough either. Our response producer reported both a peer reset and an application error as `IOException`. We now record whether a transport operation had failed first. A deadline that has already expired stays the cause when the application throws afterwards.

[39 schedules](../tests/library#how-did-each-exchange-end) compare every counter. One early altered build passed because a test never reached the branch it was written for. The replacement blocks past the deadline before throwing. Another was caught for the wrong reason. A short deadline had expired before the client sent anything. With that race fixed, the altered build passes, and the window between a complete head and dispatch remains [untested](../tests/library#how-did-each-exchange-end).

Our first version recorded refusals inside the exception handler. [Lean's proof of that handler](../lean/EOFIL.lean) and the [first-read check](../evidence/check-head-eof.py) both rejected the new instructions. We moved the counting outside and left the proofs alone. The inline probe allocated the same bytes per request as before and eight more per connection.

Two other checks failed on the unmodified sources. [One](../evidence/check-shutdown.py) looked for a write that an earlier commit had renamed. [The other](../evidence/check-stream-length.py) compared inline copies of a Blood function that carry fewer attributes in a fresh build. It now makes the exception already made for `upload_limit`, and still compares every copy's body and the full primary definition. It also expected one compiled caller. There are four, one per handler type, and each must now make exactly one checked call.

## 164 · Whose timeout was it?

Blood now [reports how each exchange ends](../src/blood/README.md#counting-how-exchanges-end) through a handler callback. A C# failure carries a cancellation token that identifies its deadline. Blood reports our deadline, a cancelled task and a kernel timeout with the same error kind. Only the clock separates them, so we compare it with the deadline when the error arrives.

A callback can also hide the cause. It may ignore a failed write and return success, or report failure only because the write failed. The reader and writer now record a transport error where it happens. [54 socket schedules and 26 virtual-clock schedules](../tests/library#how-did-each-exchange-end) caught all 20 altered builds.

The first run of the socket driver waited 15 seconds for a server and failed. It has not happened again. The likely cause is another process taking the chosen port, and the driver now retries when a server cannot bind.

## 165 · Can a stop be both too late and early enough?

[Issue #15](https://github.com/davidfowl/wirelab/issues/15) began with a missing test. Removing the line that counts a cancellation after a complete request head still passed all 39 C# schedules. To reach that instant, we let a temporary build stop its own listener on either side of the [admission decision](../spec/SHUTDOWN.md#where-the-rfc-ends).

That exposed a second problem in the original server. It read the flag once to count cancellation and again to decide whether to return. A stop between the reads skipped the handler and left the exchange to be counted as a rejection. The [server](../src/csharp/Server.cs) now reads once. If stop wins, the peer sees EOF and the host counts one cancellation. If admission wins, this GET runs once, sends a complete reply with `Connection: close` and counts one completion.

The first [check](../evidence/check-stop-window.py) accepted a 12-byte status prefix. An independent reviewer pointed out that even a truncated response would pass. The revised check compares the entire reply through EOF. A separate checkout reproduced both schedules at db84ad1 and caught both altered builds. These two orders exercise the local policy in an instrumented build. The Lean checks for nearby EOF handling leave cancellation timing and the runtime outside their proofs.

## 166 · Did the handler see the last byte?

A C# stream can finish a pending request read normally after the host has cancelled. On the original build the socket stayed silent, yet the buffered handler ran. The streaming handler could receive body bytes or see the final trailers. Every cancelled case in [#19](https://github.com/davidfowl/wirelab/issues/19) failed the proposed rule. All six live controls passed.

We [specified when the result becomes visible](../spec/TEARDOWN.md#what-if-a-cancelled-read-returns-bytes). The server samples cancellation after the await and before handing the result to the application. [Lean](../lean/ReadCompletion.lean) checks the two extracted instruction sequences against a prefix rule. Removing either check broke its theorem and exactly three [cancelled schedules](../tests/library/README.md#request-cancellation-at-completion). A reviewer reproduced both results and spotted that our first test sampled connection retirement too early. We moved that observation into the transport, just before it returns. A single observation still cannot prove the entire buffer lifetime.

Two questions remain. A clock can reach its deadline before a timer delivers cancellation. [Blood's related finding](https://github.com/davidfowl/wirelab/issues/20) makes this distinction concrete. And the new C# build used more CPU for a fixed 64 KiB streaming request in six of six [process pairs](../bench/csharp/README.md#cost-of-checking-for-cancellation-after-a-read). [#21](https://github.com/davidfowl/wirelab/issues/21) tracks whether that result survives identical-binary controls.

## 167 · Which happens first, expiry or the callback?

[The previous cancellation rule](#166--did-the-handler-see-the-last-byte) checked a signal. A successful read can arrive after the budget expires but before the callback delivers that signal. The [production sources](../spec/TEARDOWN.md#what-did-the-reference-implementations-contribute) suggested checking after the await, testing an attempted success after failure and preserving a pipelined successor in the same read.

The C# server now checks elapsed time before publishing the result. In a temporary build we moved a controlled clock to the last tick before the limit, the exact limit and one tick beyond it, without waking the timer. Allowing equality failed the Lean comparison and 15 schedules. Ignoring elapsed time failed 30. Review also caught a separate transition on empty requests. They still need to replace the header timer even when there is no body to time.

The [cost probe](../bench/csharp/README.md#cost-of-the-elapsed-time-check) measured 16 extra managed bytes per streamed request with one request per connection. All four streaming CPU medians rose. Whether a different clock representation or fewer samples can recover that cost while preserving the checks remains open.

## 168 · Was the read still in time?

[The C# finding](#166--did-the-handler-see-the-last-byte) made us ask the same of Blood. Its server checks the clock and cancellation before it reads a body, but it trusted any read that then succeeded. We moved a virtual clock to the deadline inside the read that returns the last bytes. A streaming handler received them, and a buffered handler ran on a request whose time was up. Draining already refused.

The server now [checks both again](../src/blood/request_body.blood) after a successful read. Blood compares the clock itself, so this covers an elapsed deadline as well as a cancelled task. Bytes published by an earlier read stay published.

[36 schedules](../tests/library/README.md#late-body-reads-in-blood) end that read one tick early, exactly on the deadline or cancelled. Six altered builds each fail them. Our first version jumped a full second past the deadline and would have missed an off-by-one. [The C# table](../spec/TEARDOWN.md#can-the-last-byte-be-too-late-before-the-timer-fires) showed us the gap. Our cancelled schedules hung at first. The scripted socket waited for a cancellation that Blood hides from cleanup code, and the server reads once more during cleanup. The library was right and the script was wrong.

The schedules run on a scripted socket with one connection. They do not show how often a real kernel read finishes in this window.

## 169 · Which TLC did we pin?

We pinned the TLA+ tools by hash and downloaded them from the 1.8.0 release. That release is a rolling prerelease. Its file was replaced, so a clean checkout could no longer fetch the build we had tested, and `verification/prove.sh` stopped there. The hash did its job. The address was the mistake.

We now pin [1.7.4](../tla/check.py), a fixed release from August 2024. Six of our ten model runners passed unchanged and four failed, so we compared the state graphs before touching them. The states and the moves between them are the same. When it checks liveness, 1.7.4 also draws one self-loop on every state. The [graph reader](../tla/state_graph.py) removes exactly one from each and fails if any is missing, so a loop in the model itself still reaches Lean.

The older build also reports that a temporal property failed without naming it. Matching the shorter message alone would accept the wrong violation. Each such change must now also pass with the named property omitted, which leaves that property as the only cause.

The recorded logs still name the build that produced them. We have not been able to rerun that build, and compared against the 1.8.0 build served on 24 December 2026 instead.

## 170 · What if we measure the same build twice?

The streaming request check in [entry 166](#166--did-the-handler-see-the-last-byte) cost more CPU in six of six pairs. We [repeated the experiment](../bench/csharp/request_cost/README.md) with two launches of the same binary in each group. With tiering disabled and one request per connection, only one of eight groups showed an increase after the cancellation change. That increase was 1.203 µs per request. The identical launches in the same group differed by 4.473 µs. The earlier result no longer supports attributing a slowdown to the extra check.

Changing how many requests shared a connection clarified [entry 167](#167--which-happens-first-expiry-or-the-callback). The clock change added 16 managed bytes per request with a fresh connection and one byte per request with 16 requests. Both handlers showed the same 16-byte cost per connection.

A separate [buffered case](https://github.com/davidfowl/wirelab/issues/24) went up in four of four groups with connection reuse and ordinary tiering. Only two increases exceeded the difference between identical launches. We need longer measurements to distinguish startup costs from steady-state CPU.

## 171 · Can we tell when warmup is over?

The [buffered comparison in entry 170](#170--what-if-we-measure-the-same-build-twice) led us to [record compilation and collection counters](../bench/csharp/request_cost/steady/README.md) around each measured interval. With 16 requests per connection, buffered CPU after the cancellation change rose in seven of eight groups over trials 1–5. Only one increase exceeded the difference between two launches of the same binary. In trials 36–40, CPU rose in three of eight groups and the median change was −0.127 µs/request.

All 32 processes in the extended experiment showed no JIT activity during trials 26–30. Every one recorded activity again in trials 31–35. Even the last five quiet trials only tell us about those intervals. We kept every window and recorded our final comparison window before starting the extended experiment.

A separate comparison with tiering off found [a possible cost in streaming reads](https://github.com/davidfowl/wirelab/issues/26) after the elapsed-time change. The next experiment should vary how often the application asks for data while holding the total upload size constant.

## 172 · Can a correct answer go stale?

We gave a native Rattle reader the right answer to the wrong question. Instead of checking the time remaining **after** a refill, a temporary build reused the value it had calculated **before** waiting. Both builds passed the native theorem and verdict steps. The [original sample placement](../tests/library/rattle/README.md) passed all 45 schedules. The altered one violated the rule in 22.

Four failures were invisible on the wire. The handler got late chunk data, then the next framing check closed the connection. Both versions sent zero bytes. [The diagram](../spec/TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) shows why we had to watch the handler too. Review also caught two ways the test could pass accidentally. We now check the full pair of reply heads and every untouched byte of the caller's destination.

The [Lean comparison](../lean/ClockBridge.lean) identifies exactly when the two results disagree. With time left before a read, a decision based on that observation alone cannot handle both immediate progress and completion exactly at expiry. [#27](https://github.com/davidfowl/wirelab/issues/27) tracks the missing connection between the time observation and the compiled caller.

## 173 · Is it enough to find both clock calls?

No. We [followed the clock result](../evidence/REFILL.md) through the native server's registers and stack slots. Changing a single reload in the decoded instructions kept both calls and tested the old answer. The reader could still report success at expiry. Lean rejected that trace, the reversed decision and the [recompiled stale reader](#172--can-a-correct-answer-go-stale) that passed Rattle's component proof.

For both compiled readers, the return decision after a modeled successful refill agrees with [the independent clock](../lean/PhaseClock.lean) for any number of gaps adding up to the observed elapsed time. We still trust the extraction and the clock. The result covers the return tag and timeout flag. We kept the handler tests to observe the actual bytes.

During independent replay at [1a7c05f](https://github.com/davidfowl/wirelab/commit/1a7c05f), reviewer `boundary_checks` spotted an equivalent change in our arithmetic control. Subtracting at equality gives zero either way. We reversed the comparison instead. Rejecting an unfamiliar instruction alone tells us only that it fell outside the decoder's vocabulary.

## 174 · How many times did we check the clock for nine reads?

It depends on whose reads we count. The transport served the same 64 KiB POST in nine reads every time. With an 8 KiB destination the C# handler got data nine times. With a 256-byte destination it got data 257 times. The server checked elapsed time **20 times in one case and 516 times in the other**. It checked twice per data read even when the next bytes were already in memory.

We [compared both widths inside each process](../bench/csharp/request_cost/pulls/README.md) so a fixed cost per connection would cancel. The deadline change added a median 74.8 ns of CPU per additional data read under default tiering and 100.3 ns with tiering off. All 16 groups showed an increase. Fourteen exceeded both gaps between repeat launches. Managed allocation stayed flat as reads got smaller.

That gives us a place to look for [an optimization](https://github.com/davidfowl/wirelab/issues/33). It still leaves the cost of each clock sample unknown. [Entry 173](#173--is-it-enough-to-find-both-clock-calls) shows why reusing the answer from before a wait can change the bytes a handler sees.

## 175 · Whose budget is it?

Each public listener limits the request bytes it holds. The process had no limit of its own. Two C# listeners could each reserve 128 MiB, and a host calling `ServeConnectionAsync` got a fresh budget for every connection.

A host can now [give several servers one budget](../spec/CONNECTIONS.md#what-if-one-process-runs-several-listeners). We first meant to keep the per-listener limit as well. That needs two reservations, and a request that holds one while failing the other can turn away a third that would have fit. So the shared budget replaces the listener's own, and one busy listener can starve uploads on the others. The spec says so.

[The checks](../tests/library/README.md#one-request-body-budget-for-several-c-servers) pair two listeners, two hosted connections and one of each. Four altered builds each fail with the message we predicted. One attempt crashed on a null reference instead, which looked like a catch until we read the output. The script now requires the message.

Rerunning the older C# checks found one that had stopped proving anything. [The shutdown control](../evidence/check-shutdown.py) removes the guards that keep a request from starting after a stop, and expects a late handler call. Since [§166](#166--did-the-handler-see-the-last-byte) a third check refuses that request on its own. The server got safer and the control kept removing only two. It now removes all three.

## 176 · Which of the two checks matters when the bytes are already here?

The C# handler reads `a`, spends the rest of its budget and asks for `bc`. We tried two changes. One started a transport read after expiry on an empty buffer. The other copied late bytes when the buffer already contained `bc`. A later check still prevented a reply. [The schedules and Lean checks](../spec/TEARDOWN.md#which-clock-check-can-the-c-reader-skip) distinguish both mistakes.

We kept the check before publication and removed the earlier clock sample only where fixed input is already present. For the 256-byte handler in [entry 174](#174--how-many-times-did-we-check-the-clock-for-nine-reads), elapsed checks fell from 516 to 267. [The matched comparison](../bench/csharp/request_cost/buffered_clock/README.md) saved a median 34.1 ns per additional data read under default tiering and 72.5 ns with tiering off. Allocation was unchanged in that comparison. [#34](https://github.com/davidfowl/wirelab/issues/34) tracks the different buffered result when we include warmup.

Reviewer `boundary_checks` independently ran the 75 deadline schedules and six altered builds at [aa85b79](https://github.com/davidfowl/wirelab/commit/aa85b79). We still rely on source review for the claim that the fixed input path cannot wait. After integrating [entry 175](#175--whose-budget-is-it), the deadline checks and .NET server suite passed again. We also recorded [a timing-sensitive budget control](https://github.com/davidfowl/wirelab/issues/35) and [20 extra allocated bytes per request](https://github.com/davidfowl/wirelab/issues/36) in a separate two-request lifetime check.

## 177 · Who still holds the upload?

A C# handler can outlive its deadline. The server closes the connection, but the handler's task keeps running and keeps the request body. We gave a handler three bytes of a four-byte budget and never let it return. The budget read four free while the handler still held three. A response producer did the same.

The charge now has [two holders](../spec/CONNECTIONS.md#what-if-the-handler-outlives-its-deadline), the exchange and the running application code. It returns when both are done. A handler that never returns keeps its share for the life of the process, so new uploads get 503 instead of memory running out. We preferred the failure that shows.

We also wrote a schedule for a protocol switch and it failed, which looked like a third leak. It was our mistake. A request with a body cannot switch protocols, so the handler had simply stayed in the first case. We removed the schedule and the code we had added for it.

The altered build that returns a charge twice was caught on every run, but by a different step each time. The check now looks for more free bytes than the budget holds instead of naming a step. We have not measured the cost of the extra wrapper around handlers that receive a body.

## 178 · Can another agent find the same test?

We [published the nine comparison trees](../comparison/sources) as optional Git submodules. A fresh checkout caught a broken Kestrel link. The [final-coding test](../spec/FRAMING.md) was under `Core/test`, one directory deeper than the citation. It also exposed three runtime links whose source belongs to the separate Rattle toolchain. The [audit](../evidence/TESTS.md#auditing-the-upstream-citations) now distinguishes those from HTTP comparison code.

A deliberately changed Git link failed the offline pin check. Fetching all nine references left the same 923 project input hashes in the fresh and uninitialized trees. The [sparse helper](../evidence/clone-sources.sh) fetches a missing pin at depth one. Asking a partial clone whether an object exists had triggered a large automatic download before we even requested a checkout.

## 179 · Who owns the budget in Blood?

C# takes a shared budget as an option. We wrote Blood the same way, with the options borrowing the budget. The pinned compiler refused to move options that hold a borrow, and every existing caller would have had to change.

So we turned it around. The [budget starts the servers](../src/blood/README.md), with `budget.listen(options, app)` and two relatives for graceful stops and custom hosts. The old entry points make a budget of their own and call the new ones. The compiler still checks that a budget outlives its servers.

[One driver](../tests/library/body_budget.py) runs the C# schedules over plain HTTP against six servers in one process. A Rattle probe can reuse it. Six altered builds each fail with the message we predicted.

## 180 · How many requests shared that connection?

The 20 extra bytes per request in [entry 176](#176--which-of-the-two-checks-matters-when-the-bytes-are-already-here) became 40 with one request and 2.5 with sixteen. [Four builds and one probe](../bench/csharp/request_cost/hosted) isolated 32 bytes for a private buffered budget and eight for a new field on an object we threw away. The hosted wire constructed default options before taking the caller’s settings. Skipping the unused object saved 152 managed bytes per connection.

The first fix passed the server gate and broke the [client dispatch proof](../lean/DispatchIL.lean). Passing a default token moved two compiler locals the proof recognizes by number. We kept an explicit constructor for callers that need defaults. The proof passed unchanged and all 630 allocation measurements repeated exactly.

The [two-holder rule](#177--who-still-holds-the-upload) costs another 152 bytes per nonempty buffered request, even if the handler returns immediately. That cost survives reuse. [The follow-up](https://github.com/davidfowl/wirelab/issues/40) has to preserve the late-handler and producer checks. The [release criteria](READINESS.md#production-exit-criteria) also ask what the process retains after load falls. An allocation counter cannot answer that question.

## 181 · Where did the returned bytes go?

Thirty-two Blood connections each sent 16 MiB, one after another. The body budget returned to full every time. The process ended at 552 MiB and kept it.

Nothing had leaked. The runtime tells the allocator to keep freed blocks up to 32 MiB with the thread that used them. Asking the allocator to trim only got us to 343 MiB, because it never trims the top of a worker thread's heap.

So the library now makes a large body too big to keep. Past 256 KiB it [reserves 34 MiB of address space](../spec/CONNECTIONS.md#does-returning-the-charge-return-the-memory), and only pages with data in them use memory. The same uploads end near 10 MiB. A 1 MiB upload costs about twice the CPU. [The check](../evidence/check-retained-body.py) removes the reservation and must see the memory stay.

## 182 · Can a busy handler report a peak of zero?

We made the [Blood probe](../tests/library/blood/body_budget.blood) report zero bytes held by handlers. All eight [original checks](https://github.com/davidfowl/wirelab/blob/f6de157/tests/library/body_budget.py) passed. The load test rejected peaks above seven bytes, so zero always looked safe.

The server reserves capacity before sending 100 Continue. A client can disappear before the handler sees a single byte. The [driver](../tests/library/body_budget.py) now starts with a fresh group, checks a zero peak, completes one three-byte upload and requires a peak of three. After 400 competing uploads the peak must be between three and seven. The [constant-zero control](../evidence/check-blood-body-budget.py) now fails after the first upload.

A counter that stops increasing at three could still pass. To test that case we would need to hold two handlers open together and observe their combined bytes. [Issue #41](https://github.com/davidfowl/wirelab/issues/41) checks the probe. Process memory remains a separate measurement.

## 183 · Can a shared budget be larger than a private one?

Our first cross-listener check put two bytes on one server and asked another for three against a limit of four. A 503 showed that the servers could see each other’s reservations. It left a question open. Could the first listener still be imposing a second, private ceiling of four?

We [gave the group seven bytes](../tests/library/body_budget.py). Two uploads on **one listener** each received 100 Continue for three bytes, with both bodies still pending. A hosted transport saw one byte left and refused an upload of two. A streaming handler consumed three bytes while that one byte remained free. Aborting both stalled uploads returned the balance to seven.

In [Rattle](../src/rattle/README.md#sharing-a-buffered-request-budget), cloning the budget shares its counter. The reservation borrows the counter it must refund at the end of the exchange. The [altered library](../evidence/check-rattle-body-budget.py) still exposes the shared balance but reserves from each server’s private counter. The other listener sends 100 instead of 503. The contract checks alone allow this change. The live schedule supplies the missing observation.

## 184 · Why did four clients never get an answer?

We asked Blood for 258 workers and 254 clients were served. The other four connected and waited. Nothing failed, because the runtime simply has no thread to give the last workers.

The listener now asks the runtime for its limit and [refuses a larger count](../src/blood/README.md#how-many-workers-can-i-ask-for) before it binds the port. We first left one thread for the host. The test then served 11 clients of 13, because the host was running tasks of its own. Leaving a quarter, as Blood's own HTTP server does, worked.

[The check](../evidence/check-blood-threads.py) lowers the real process limit, fills every allowed worker with an open connection, and then asks for a stop.

## 185 · Who noticed that the slot was gone?

We were testing whether a load test could catch a leak, so we made the C# library keep some memory for every connection. The load test caught it. The server also printed an `OutOfMemoryException` when we stopped it, from an upload that had failed much earlier.

A slot handled broken sockets and deadlines. Any other error ended the slot itself. The rest kept serving, and nothing reported the loss until shutdown. The unaltered library did the same. With a small heap and eight slots, two bursts of eight uploads took the whole server down.

Now an error costs [only its own connection](../src/csharp/Http11/README.md#what-if-the-server-itself-fails-on-a-connection), and the host can ask to hear about it. [The check](../evidence/check-slot-loss.py) runs more connections out of memory than there are slots, then requires every slot to answer.

## 186 · Can a balanced counter give the bytes back too soon?

Give a handler three bytes out of four. Cancel the exchange while the handler is still reading them. The counter allows a refund of three and the arithmetic still balances. A second upload can now take bytes that the first handler still needs.

[Lean](../lean/BodyBudget.lean) checks two different questions. Does the counter conserve bytes? When may an exchange issue its one refund? The [second proof](../spec/CONNECTIONS.md#what-if-the-handler-outlives-its-deadline) rejects both an early refund and a lost one. The first survives both changes. The second assumes serial dispatch and observation of the original task's completion. The [18 C# checks](../tests/library/csharp/BodyBudgetChecks.cs) exercise those assumptions, including a producer that outlives a cancelled wait and a final write that outlives the producer.

One pending task per connection was enough. Dropping the handler wrapper saved 120 managed bytes and replacing the heap charge saved another 32 per nonempty buffered request in the [inline comparison](../bench/csharp/request_cost/hosted/README.md#what-does-the-handler-wrapper-cost). A clean rerun reproduced all 720 rows. This is separate from the earlier 152 bytes saved per connection. We have no allocation result here for suspended tasks.

## 187 · What if the next handler never runs?

At [66fa798](https://github.com/davidfowl/wirelab/commit/66fa798) we removed the C# check after a response write. A cancelled HEAD reached the next handler. By [791fba7](https://github.com/davidfowl/wirelab/commit/791fba7) a separate cancellation check before dispatch hid the difference. Both builds passed all 32 tests.

We kept the preloaded successor and [checked the exchange outcome too](../evidence/check-response-deadline.py). The altered server reported the cancelled HEAD as completed. The correct one reported cancellation. A test about the first response had been relying on what happened to the second request.

## 188 · When must a refund be visible?

Three clients held nine bytes of a twelve-byte upload budget. We made the fourth upload fail after the server had read its three bytes. Every new request then saw three bytes free. Did the host see the same balance when the server reported the failure?

In one [altered C# build](../evidence/check-slot-loss.py), the reporter saw zero. Moving the refund until just after the callback left the next request and final balance unchanged. In another build the host heard twice about one failure. A counter of completed requests caught neither mistake.

We added the observation at the callback to [the model](../tla/README.md#can-a-reporter-cost-a-listener-slot) and the [listener check](../tests/library/README.md#c-slots-after-an-unexpected-error). Deleting that observation lets the late refund pass TLC. The unmodified cleanup path passed eight injected failures with a reporter that returned and eight with one that threw. The probe injects faults in temporary copies before dispatch. A handler still using the body after cancellation has a [different lifetime](../spec/CONNECTIONS.md#what-if-the-handler-outlives-its-deadline).

## 189 · Four connections, three workers

All four TCP connections opened. Only three clients received 100 Continue. The fourth waited until another upload finished. We had deliberately retired one worker after its first connection in [temporary Blood and native Rattle builds](../spec/WORKER-RECOVERY.md). One successful health check would have missed the change.

The original listeners served four simultaneous uploads again after all four response producers failed partway through their replies. A fatal application assertion or panic ended the whole process. The test parent restarted it on the same port and checked all four slots. This shows recovery after a restart. It leaves open what happens to connections queued during replacement.

## 190 · How much memory does a server need?

We filled every limit on 160 connections and divided. C# needed 512 KiB of heap for each, so we added that to the body budget and called it a plan.

Then we sent [a mix of good, slow and broken clients](../bench/soak). C# reached 263 MiB where the plan said 107. Nothing had leaked. The collector was in no hurry to pick up dead objects, and a test that holds everything in use can't show that. With a heap limit it stayed inside [the corrected rule](../spec/CONNECTIONS.md#how-much-memory-does-a-server-need) for ten minutes. We changed that rule before the long run and said so on [the issue](https://github.com/davidfowl/wirelab/issues/42).

## 191 · Did every reply survive the upgrade?

[Twenty times](../bench/rollout) we stopped a server under load and started a different build on the same port. Each build counted how often its handler ran, and the clients counted complete replies. The numbers matched for C# and Blood.

Our first run said C# had lost four. The clients were still reading 8 MiB replies from their socket buffers when we compared. Smaller replies had the opposite problem. They fit in those buffers, so a Blood server with no grace period lost none and our control passed.

We designed this test before reading the pinned servers. They showed what it was missing. nginx, Go and Kestrel can start from a port that is already open. Ours cannot, so new connections are refused during every swap. That is now [#48](https://github.com/davidfowl/wirelab/issues/48).

## 192 · Whose request was that?

We had tested our servers against careful clients and hostile ones, but never behind a real proxy. That is where a disagreement about length hurts somebody else.

[Four proxies](../comparison/proxies) sent 37 disguised requests each to C# and Blood. Our servers never disagreed with a proxy about where one ended. The proxies did much of that work, by refusing most of them and rewriting others.

We first wrote that no hidden request reached a handler. That was wrong. Go split four of them into two requests and sent us both. The driver looked only for requests the proxy had missed, so it dropped the ones the proxy had sent.

So we broke our servers to see if the test could tell. When they ignored the length of a GET, the hidden request ran behind all four. Only one of the 37 cases noticed. A long list of attacks is still a list, and each mistake needs its own entry.
## 193 · A port can stay open while a request disappears

A supervisor kept the listener open. We deliberately accepted a queued GET and discarded the connection. The upload already in progress completed. A fresh GET succeeded. Only the original client could tell that its request was gone.

In [TLA+](../tla/README.md#who-serves-the-queued-request-during-a-restart), a reset counts as a terminal outcome. Remove just `PreserveQueue` and the faulty model passes the remaining checks in 136 distinct states. We now check the [original connection](../spec/ACTIVATION.md) and distinguish losing a first reply from losing a request on a reused socket.

The [version swaps](../bench/rollout/README.md#what-changes-when-the-supervisor-owns-the-port) ran twenty times each on C# and Blood with a listener backport on the old build. All 40 queued GETs reached the expected replacements. All 1,019 ordinary connections got a first response. Yet 955 attempts on reused connections went unanswered. In one swap the first ordinary reply arrived 1,449.6 ms after the old process exited. A supervisor can preserve the queue while a client still runs out of time.

## 194 · How warm is a warmed-up server?

We removed a clock check on a streaming path. The [earlier comparison](../bench/csharp/request_cost/buffered_clock) also saw more buffered CPU in seven of eight groups when counting every trial. The buffered handler never enters that branch.

We [ran the buffered workload alone](../bench/csharp/request_cost/startup) and then interleaved it with 256-byte streaming reads. In isolation the candidate used 4.32 µs more CPU per request early and 2.32 µs less late. In each window only one of eight groups slowed down by more than both repeat gaps. We had set the threshold at six.

Even in trials 21–32 the runtime reported over 3,000 method compilations per revision across the isolated buffered intervals. A fixed warmup count tells us how much work we did. It cannot tell us when compilation stopped. The slowdown did not repeat consistently and its cause remains unknown.

## 195 · Which upload timed out?

We deliberately made one request's body timer cancel the other uploads on the same server. Both deadline tests passed. Each had just one active reader, so the extra cancellation had no visible effect.

We [staggered three uploads](../spec/READER-DEADLINES.md). The oldest ran out of time while the others could still finish. All four new schedules caught the altered C# build. Then we removed the independence rule from the TLA+ checks. The same mistake passed the remaining checks in 170 distinct states.

Review turned up another clock we had to account for. If starting the third upload takes too long, the second could reach its own deadline during the interval we attribute to shutdown. The observer now rejects that run as inconclusive. Even a correct outcome tells us little when two clocks could explain it.

## 196 · We hung up while they were still talking

A client sends an upload that is too large. We answer 413, keep reading for a moment so the reply survives, then close. We stopped reading after 64 KiB. A client still sending got a reset, and the reset destroyed the answer. Behind Apache, up to 22 of 40 refused uploads arrived as a 502.

The first guess was that 100 ms was too short. Five seconds changed nothing. The second suspect was our own test relay, and it did make things worse. With it removed the replies were still lost. Only lifting the byte limit fixed it, and then [none of 960 were lost](../spec/TEARDOWN.md#why-is-there-no-byte-limit).

We had a proof that the server read at most 65,536 bytes. It was correct. Nobody had asked whether that was a good thing to promise.

## 197 · What happens when someone leaves halfway?

We ran clients that quit, handlers that failed and connections that closed at the worst moment, [all behind real proxies](../comparison/proxies#interruptions-and-many-clients). Sixteen clients at once got 15,331 correct replies.

The run found two mistakes. One was in our servers, which hung up on refused uploads. The other was in our previous test, which had thrown away requests it did not expect. Checking the whole log, and not only the lines we were looking for, found the second.

## 198 · The first chunk was right. The next read failed.

We saw four resets in 256 tries after a C# producer threw. The client had already checked the expected chunk in the first failure. Reading one more byte was how it learned the connection had reset.

Why did the same test usually pass? Both requests could arrive in a single read. We [paused the producer](../spec/PRODUCER-CLOSE.md) until the client saw the first output and sent its next request. An independent replay on the fixed-length route saw clean EOF 32 times without that request and a reset 32 times with it.

The previous fix gave the server more room to drain. This exception skipped the drain entirely. The listener now ends HTTP processing and enters its existing bounded drain. Callers that supplied their own stream still get the exception and keep the unread request. In both cases the download is incomplete. We now check that separately from how the connection ends.

## 199 · Can an extra cancellation check make a server worse?

We changed C# to check cancellation once more, immediately after copying into the handler's buffer. The [existing checks](../spec/TEARDOWN.md#what-if-a-cancelled-read-returns-bytes) passed. Lean still verified the compiled guard. That guard had not changed.

Then we [cancelled from the destination](../spec/READ-PUBLICATION.md) itself. The handler got the bytes and lost the count. Four of 25 new schedules caught that. The client saw no reply either way. TLC also accepted revoking the grant when we removed just the requirement that an authorized read keep its result.

We considered moving the sampling point past destination access. That would assign a different meaning to a successful check and still leave a race before copying. We kept the existing rule. A later cancellation can stop the reply without taking back permission for the read.

## 200 · Same upload, eight waits

Our [8 KiB upload](../bench/csharp/upload_reads) took eight reads every time. We changed how often the transport made the server wait. With no waits the request allocated 1,120 managed bytes. With eight waits it allocated 5,944. A benchmark that always had the next block ready would have missed the difference.

We asked .NET 11 to pool the async state of one operation, the read into the handler's destination. With eight waits the total fell to 4,792 bytes. Every trial saved 144 bytes per wait. Immediate reads were unchanged.

CPU was harder to interpret. The eight-wait medians pointed in opposite directions with tiering on and off. The experiment tells us which allocation we removed. We still need socket measurements under concurrent load to learn what that buys us.

## 201 · Three statuses for one HEAD

We made the server send two [103 Early Hints](../spec/EARLY-HINTS.md) before the final 200. A GET was already queued behind the HEAD. After the five-byte length in the 200, the next bytes were `HTTP/`. They belonged to the GET's status line. A reader that forgot the original method could mistake them for the promised five bytes.

Checking how many requests remained at the end missed another mistake. Lean showed that dropping a hint can leave exactly the same queue. We now compare every emitted section and its owner. The loopback observer reads each hint before allowing the next callback to produce its response.

Adding this feature initially cost eight managed bytes on an ordinary suspended upload that never sent a hint. We stopped keeping a separate delegate across the await. The [upload probe](../bench/csharp/upload_reads) returned to 1,120, 2,664 and 4,792 bytes for zero, one and eight waits with tiering disabled.

## 202 · What can still arrive after a failed upload?

A .NET 11 application can now [read an upload and write a response at the same time](../spec/DUPLEX-RESPONSE.md). The first socket check withheld the next request byte until the peer saw a response chunk.

A different mistake passed. The Lean model stopped new output at a failed read. The test producer caught EOF and returned. At [c1678da](https://github.com/davidfowl/wirelab/commit/c1678da) an independent reviewer tried writing `after` inside that catch. Both fixed and chunked uploads got the extra response chunk. The server correctly withheld the zero chunk and closed, which was all our test had asked it to do.

We changed the test producer to attempt a write and a flush after EOF, then [fixed admission](https://github.com/davidfowl/wirelab/commit/3df3ac8). A write admitted before the failure can still finish. The [compiled check](../verification/duplex_response.py) now extracts the reader's volatile failure check and the writer's branch. Lean rejects an inverted comparison or branch. Then we deliberately disconnected the reader. The first compiled check still passed, even though the socket test failed. We now extract the caller's assignment and callback arguments too. Lean rejected the disconnected build. The route into these blocks and concurrent execution still need proofs.

We also removed one TLA+ obligation. Without checking who still held the reader or writer, an early release passed every other invariant and progress check. We now hold each operation open separately and check that the connection cannot return while the transport still has work.

As a regression check, the [ordinary upload probe](../bench/csharp/upload_reads) still allocated 1,120, 2,664 and 4,792 bytes per request for zero, one and eight waits at 3df3ac8. With tiering disabled, the median process CPU times in five trials of 4,096 requests were 4.8, 6.2 and 12.6 microseconds per request on a shared host. This probe sends an empty response. It tells us nothing about duplex throughput or retained memory under pressure.

## 203 · Eight quiet clients could close the shop

A Blood listener has eight slots by default. Eight clients that connected and said nothing could keep everyone else out for ten seconds. C# needed 128. Nobody had to attack us. A few browsers holding keep-alive connections would do.

Now a full listener [closes the connection that has been idle longest](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) when someone else is waiting. The wait fell from ten seconds to about a tenth of one.

The first Blood version was 8% slower, so we kept one poller open per connection. That version stalled after two seconds of load with about 20,000 open descriptors. Matching on the poller had quietly given us a copy, and whatever we added to the copy was never closed. We guessed wrong twice about that before an altered build that should have leaked, and did not, made us look. Our new test had passed the leak too, because it sent too few requests to notice. It now counts descriptors. The fixed version is about 15% faster than the one we started from.

One old check then failed. It held a slot by staying connected and doing nothing, which is exactly what no longer works. Its clients now [start a request](../conformance/README.md#output-pressure-adapter) instead.

## 204 · A complete response can still be too late

A Blood handler can now [send 103 Early Hints](../spec/EARLY-HINTS.md) while it prepares a response. Go flushes before returning to the handler. We took that boundary and gave each continuation fresh fields. One detail took two counters. A preceding 100 Continue spends one slot, but the first callback still needs to know that exactly one **hint** was flushed.

Our [clock test](../tests/server/hints/clock.py) charges one millisecond per byte and one per callback. At 186 ms the peer has all 184 bytes, including the final response. The last flush is still due. With 186 ms to spend the server stops. With 187 it can flush and start the queued request. Giving the final response a fresh clock loses that distinction.

Review exposed two questions the first tests never asked. Can the next request use its own hint slots after the first spends both? Does a closing 500 also have to finish on the original clock? We now replay both. [Lean checks the compiled admission branch](../lean/BloodEarlyHints.lean) before optimization. It assumes the counter is right. Forgetting to reset it would leave that proof intact.

Two observations remain open. The idle-slot test saw [one unexpected EOF](https://github.com/davidfowl/wirelab/issues/62) during concurrent work and passed three isolated reruns. Two clean Blood builds matched, but running [check or lint first](https://github.com/davidfowl/wirelab/issues/63) changed the executable. All five builds passed the same 17 exchanges.

## 205 · A sleep is a request to the scheduler

One Blood client got EOF instead of a status line. Our test said clients sent every 30 ms, well inside the 100 ms idle limit. In reality they asked to sleep for 30 ms. We had no timestamps for that failure.

We [paused one client after its seventh follow-up](https://github.com/davidfowl/wirelab/issues/62#issuecomment-8058743159) while seven kept going and another waited for a slot. In three runs the server measured 100.19–101.36 ms through its decision to give up a slot. The paused client came back after 250–253 ms and saw EOF every time. That explains how a correct listener can produce the symptom. We cannot reconstruct the original gap.

The [revised test](../spec/CONNECTIONS.md#how-can-we-tell-whether-a-connection-closed-too-soon) records the gaps and still fails on a missing reply. It also arranges for exactly one connection to be eligible. Measuring from before its last GET to EOF overestimates the idle time, which makes an early close particularly telling. We cut the interval to 10 ms in temporary builds. Blood failed at 11.48 ms and C# at 59.63 ms. Neither could have waited the required 100 ms.

## 206 · Same proof input, different server

Two Blood servers passed the same 17 exchanges. Their executables differed by 896 bytes. We exported the code that feeds our Lean check. All 46 LLVM files were byte-for-byte identical.

The clue was [which command ran first](../evidence/README.md#which-blood-program-did-we-check). A direct build can give itself a private history. A check or lint can establish a workspace history that the build then borrows. Those histories assign different IDs to definitions. In the same directory, we moved the checked store aside and recovered the first executable. Restoring the store brought back the second. Exporting LLVM takes another path.

The [replay](../evidence/blood_build/README.md) now starts in two fresh trees, fixes command order, compares binary hashes and exercises each server. It also sends every hints export through Lean. A reviewer removed the entry module and the proof still passed. We had asked whether a particular branch made the right decision. The entry point played no role in that theorem.

We now reject incomplete exports before running Lean. Whether the native execution reaches that branch and preserves its semantics through optimization remains open.

## 207 · A handler can accept before HTTP is finished

Kestrel's [request-body reader](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/src/Internal/Http/Http1MessageBody.cs#L144-L153) explains why it skips Upgrade on uploads. Someone still has to consume the body. We kept the bodyless GET default and added a [.NET opt-in](../src/csharp/Http11/README.md#upgrading-after-a-post). Now the streaming handler can see a matching offer, read the metadata it needs and decide whether to accept it.

Our first question was where to put the last byte. Our first discovery was about the **first** byte. A client waiting for 100 Continue will never send it if a host-supplied stream buffers the grant. We now flush 100 before asking for more input. Removing just that flush stopped the [controlled peer](../tests/server/upgrade/Transport.cs) at the first read after a 119-byte head.

Then we removed the final close check. Every open, complete upload still got the right decision. The changed server also sent 101 when the handler had read **zero** bytes of a three-byte body. [Lean](../lean/UpgradeAfterBody.lean) now checks the composition of two compiled decisions. It assumes the completion flag reflects the entire encoded request. On a reviewer's suggestion we also had the handler catch a failed drain and accept anyway. The library retained the failure and sent a closing 413.

In [TLC](../spec/HANDOFF.md#what-can-a-proxy-observe), letting the callback start before 101 flushed broke the publication invariant. Removing just that invariant let the same model pass. Every byte could eventually arrive and the callback could still run too soon.

One full .NET run during concurrent builds was inconclusive at `shutdown.olderFixed.finish`. Setup had used up the interval needed to distinguish two deadlines. The isolated rerun passed all 24 shutdown schedules with unchanged limits. The split, quota and handoff checks use controlled inputs and do not rely on that timing window.

## 208 · After you. No, after you.

A Blood worker decides alone whether to give up its idle connection. We thought that made it simple. Then a test failed once: one client was waiting and two connections had closed.

The first worker was already leaving, but its slot was not free yet. The second looked, saw a full listener and someone waiting, and left too. It took eight processes at once to see it again, in 7 of 968 tries. Now a connection on its way out [still counts](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot), and 1,088 tries closed one each.

C# has a single task that chooses, so nobody there can be too polite.

## 209 · What came out of the echo server?

We asked the [Blood handler](../tests/server/upgrade/blood/main.blood) to read three bytes and accept an Upgrade. For Content-Length the next byte belonged to the new protocol. For chunked input the same handler had read the same `abc`, yet HTTP still owned the chunk terminator, zero chunk and trailers.

We [removed the final close check](../tests/server/upgrade/blood/mutation.py) in a temporary build. Both complete uploads worked. Stopping after one byte of the fixed body made the new owner echo `bc`. Stopping after all three chunked data bytes made it echo [the remaining HTTP framing](../spec/HANDOFF.md#does-the-last-data-byte-finish-the-upload-in-blood). Checking the status catches the premature switch. Checking the echo tells us exactly which bytes crossed the boundary.

The .NET and Blood proofs now import [one eligibility rule](../lean/UpgradeRule.lean). C# passes a separate draining flag. Blood folds shutdown into the close decision. The proofs assume the callers do this correctly. We tested that assumption on the Blood listener by asking the handler to stop the server immediately before accepting a fully consumed upload. It closed with 500 and drained. We also checked that a buffered upload remains charged through the owner callback and that the charge is released even if a flush fails.

## 210 · Twenty-five bytes still in the buffer

The [proxy model](../spec/HANDOFF.md#what-can-a-proxy-observe) can deadlock after a successful write. We tried the same order on Rattle. Our new transport accepted all 25 bytes of 100 Continue and held them until flush. The old server asked for the request body. Our peer was still waiting for permission to send it.

The [old API](https://github.com/davidfowl/wirelab/blob/05a77b4/src/rattle/README.md#supplying-a-transport) explicitly required ordinary writes to become visible immediately. TCP had satisfied that assumption all along. We expanded the [public API](../src/rattle/README.md#supplying-a-transport) to handle buffering. Now the peer also waits for each final response before sending the next request. The [same observer](../src/rattle/checks/server_handoff.rs) catches either missing flush. A streamed response still needs just one final flush across multiple chunks.

The native compiler produced a verdict for both libraries with the same test code. The old one then stopped at the first body read. The [clock proof](../lean/ClockBridge.lean) had checked the arithmetic for a timed operation. It could say nothing about an operation we never called. The new server passed the transcript and [kept the direct TCP syscall counts](../bench/rattle/flush-calls.csv). The transport must still honor its timeout.

## 211 · Three servers, one hash

The Rattle compiler finished on this machine after being stopped twice. Its hash is the [recorded one](../evidence/rattle-bootstrap.log). Stages 4 and 5 are equal byte for byte. We resumed it with a local script that kept finished work, so it still doesn't count as the uninterrupted run that [#11](https://github.com/davidfowl/wirelab/issues/11) asks for.

First we built the server as it was and ran its checks. Then we [removed the limit of eight late reads](../src/rattle/src/phase.rs), as C# and Blood had done. The old native build fails the [1 MiB late upload](../tests/library/teardown.py) with a broken pipe and the new one passes. We also built a version that never stops reading. It kept a client that never stops sending for five seconds, and the same test caught it.

## 212 · Could we have found the double close without a busy machine?

The Blood double close showed up in 7 of 968 trials, and only under load. We wrote the [rule as a model](https://github.com/davidfowl/wirelab/blob/fc62fa15/tla/IdleSlots.tla) afterwards. With the closing mark left out, TLC found two closes for one client in seconds. It found the same when the slot is freed after the count, an order we had not tried in code. The fixed rule passed all 44,349 states.

We now model a rule like this before running it under load. A rule that several workers apply separately gets a model with its altered versions. The model doesn't replace the socket test, since it has no clock and trusts that the code follows its steps.

## 213 · Who owns the byte after an upload?

In [native Rattle](../spec/HANDOFF.md#when-can-native-rattle-send-101) a handler that reads three bytes can switch after a three-byte fixed body. For chunked input, those same bytes can still be followed by a terminator and trailers. The reader must finish first. We also found that the buffered path turned a configured body quota rejection into 400. Both paths now preserve the reader’s 413.

Rattle accepted a helper that ignored closure after we removed one clause. Lean showed that the weaker rule permits both outcomes for any missing nonempty suffix. Restoring the clause fixed that ambiguity. The proof still takes the reader's completion signal on trust. The TCP test withholds the last LF to check the caller. An independent replay of the first 8,422 read schedules at fd38ce4 prompted a positive custom-method case. The final build passed 9,246.

The [seven-server comparison](../bench/servers) changed another assumption. Blood served more GETs per second than nginx in every four-client trial but spent more CPU per request at the median. A throughput target alone would hide that tradeoff.

## 214 · A byte budget can hide a string per chunk

A [Go and Node issue we track](../evidence/METADATA.md) led to a separate budget for chunk framing. The old .NET 11 implementation passed the boundary tests and still allocated a string for every chunk-size line. Holding the application payload at 128 bytes exposed the cost. Dividing it into 128 chunks added 3,040 managed bytes compared with one chunk. [The new reader](../bench/csharp/chunk_lines) borrows each line until the next refill. The difference fell to zero in four pairs. The processor still has to parse every chunk.

We also changed the experiment. The streaming handler reads one byte, then drains the rest. All three servers accepted the exact limit with a trailer and a queued GET. One extra framing byte gave a closing 400. The [original Lean theorem](../lean/Metadata.lean) used an empty trailer section. The new theorem counts field lines separately and includes the final blank line in both budgets. A control that omitted that second charge failed. Connecting these lengths to the actual readers remains open.

## 215 · Did the reply finish twice?

Our [Blood duplex test](../spec/DUPLEX-RESPONSE.md#what-does-blood-guarantee) asks a client to send one record and wait for its echo. The hosted version passed by writing first. It could still stall with two full socket queues. The listener now runs one scoped writer alongside the input cursor. A test waits for the first response byte, then uploads 8 MiB before reading the rest. Review at bfe1c70 also found the listener budget counted only the reader. [Five workers fit ten available carriers](../bench/blood/duplex/). A sixth is refused when duplex is enabled.

We removed the input completion check in a temporary build. Lean predicted that every complete upload would still pass. The changed server sent the terminal chunk too early. With chunked input it then mistook the first chunk's remaining delimiter for a new request line and sent a second status. The TCP control now checks for both effects. The proof still relies on the reader and the failure flags.

A new response field renumbered an unrelated temporary in the [Early Hints check](../tests/server/hints/ir.py). The check now follows both references back to the same result pointer. Moving that pointer eight bytes fails the check.

## 216 · A larger listener changes who gets disconnected

We raised the C# slot ceiling from 1,024 to 16,384 and left the default at 128. At 10,000 slots the old rule could close 1,249 of 9,999 eligible idle connections in one sweep. The [nginx comparison](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) supplied the missing bound. The watcher now keeps at most the oldest 32 candidates. This caps work per sweep. A waiter that stays in the backlog can still trigger another sweep.

We [filled all 10,000 slots](../bench/connection_ceiling/README.md#how-much-do-10000-idle-connections-cost) and reused every socket before queuing another client. With one upload in progress, 32 idle peers closed. With 9,999 uploads in progress, only the lone idle peer closed. Every upload finished. The median post-collection RSS increase was 20.5 KiB per occupied slot. That measures replacing a pending accept with an idle HTTP connection on an already configured listener. The heap alone misses part of the cost and neither number includes kernel buffers.

The smaller timing test requested a 30 ms sleep. In one unmodified run the next send came 201 ms after the reply and saw EOF. That gap exceeds the 100 ms eligibility threshold. It cannot establish early closure. An unchanged repeat passed and caught five altered builds. Observing 100 Continue before withholding the body gives stronger evidence that a request is active than asking a client thread to wake up quickly.

## 217 · When can a second client see an upload?

In the [job monitor](../examples/apps/README.md#watch-an-upload-while-it-is-still-running), a client saw 100 Continue and immediately opened an event stream. C# sometimes reported idle. The HTTP server had granted permission to send the body. The handler had yet to admit the job. The [shared check](../examples/apps/check.py) now waits for a running snapshot, then requires progress before it sends the second record. With chunked input it holds back the final empty line and checks that two records can still mean running. An interrupted upload must publish aborted and release the slot.

For the [task board](../examples/apps/README.md#save-a-draft-without-overwriting-another-editor), checking a tag and updating the task are one operation. [Lean](../examples/apps/TaskBoard.lean) showed how doing the checks separately can accept two writes. The three handlers read the request outside the lock, then compare and store together. A temporary C# build that skipped the comparison returned two successes. The test caught it. The model assumes atomicity and fresh versions. It cannot establish that the language runtimes implement the locks correctly.

All three native hosts passed the same workflows. The [resource samples](../examples/apps/README.md#what-does-repeating-the-upload-cost) also explain why run length matters. C# resident memory kept rising over 200 jobs. In a longer run the readings at 500 and 2,000 were within 80 KiB. We did not measure live managed objects.

## 218 · The spare worker that cost nine percent

Rattle needed a way to notice a client when every worker is busy. Our first version gave the accepting to one thread. The [idle test](../tests/library/idle_slots.py) passed at once. Throughput fell 15% with eight clients that reconnect every 100 requests.

We blamed the idle marks, then the second descriptor, then a short sleep. Builds without each one were just as slow. A build with [no extra worker](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) matched the old speed. A worker that waits in `accept` takes the next client on a cold thread, and that was the whole cost. The extra worker now stays out of `accept` until the listener is full and a connection has been idle for 100 ms. In 16 paired runs the median was 2.5% lower, inside the spread.

Our load tool had also been sending a request after `Connection: close`. It counted the failure as a server error on old and new builds alike. The tool was wrong and Rattle was right.

## 219 · A clean drain can still leave a client guessing

In [twenty native Rattle swaps](../bench/rollout/README.md#what-happened-on-native-rattle), all 21 processes reported Drained. Handler calls and validated replies both totalled 20,868. The same run recorded 1,785 refused connection attempts and 480 unanswered attempts on reused connections. A process can finish every handler it started while clients are sending their next request. Without a reply, a client cannot tell whether its POST took effect.

The observer also needed a stronger rule. Matching zero handler calls to zero replies would let an initial process that served no ordinary traffic pass. The [replay](../bench/rollout/rattle/test_accounting.py) now requires actual work before the first swap, excludes the queued readiness marker from that check, and counts the last in-flight reply before comparing both generations. A timeout while connecting counts as an error but no longer inflates the refusal count.

Each Rattle process owned its port. The [inherited-listener check](../spec/ACTIVATION.md) needs a separate guarantee. A request queued while the old process is gone must receive its reply on the same socket from the replacement. That remains open for native Rattle.

## 220 · Which Go and Node.js CVEs do we already test for?

We [listed 40 published records](../evidence/cves/go.md) for Go net/http, the Node.js server and llhttp. 37 apply to a server with no proxy, HTTP/2 or TLS. Most parser records land on a test we already had. One test sends every byte value in a field name. Another breaks every line ending. Between them they answer most of the header and delimiter records. Three records do not apply: cookie counting, a JavaScript prototype crash and a reentrant parser call.

Five rows have no test, and four issues now track them. They sit at the edge of the parser: a space inside a `Content-Length`, trailing white space on a framing field, CR LF in a field that a handler writes, and an idle connection while slots are free. Go's source names no CVE ids, so those ids are from memory and the file says so. We read the fixes at the pinned commits and ran none of the upstream tests.

## 221 · Do thirty years of nginx and Apache httpd CVEs ask anything new of us?

We [screened 39 CVEs](../evidence/cves/nginx.md) from nginx and Apache httpd that concern reading HTTP/1.1 from a socket. 28 apply to a server like ours in full or in part. Most land on rules we already test: strict line endings, one fixed deadline for the head, limits on the head, trailers kept apart from headers, and closing after a failed drain. Seven rows share three gaps. Only the C# library tests a chunk size too large to count ([#94](https://github.com/davidfowl/wirelab/issues/94)). Nothing bounds empty lines before a request line ([#95](https://github.com/davidfowl/wirelab/issues/95)). No test shows that every error reply leaves out the request's own bytes ([#96](https://github.com/davidfowl/wirelab/issues/96)).

The pinned httpd commit is trunk, and its change log names no CVE. We read the 2.4.x change log instead and said so. Eleven rows come from memory and are marked as such. We read the fixes at the pins and our own tests. We ran none of them and built no altered server, so nothing was added to the 24 selected cases.

## 222 · A server timed out with no clients

The new [Rattle listener](../spec/ACTIVATION.md) let a supervisor keep queued clients across a restart. Then we stopped the server with an empty queue. With a one-nanosecond grace period, nine of ten native stops reported a timeout. The monitor had counted the worker polling for a connection.

Counting occupied slots fixes that case but loses information when the monitor runs late. Suppose the last peer retires exactly at the deadline. The monitor wakes up, sees an empty table and declares success. The worker now records expiry under the same lock before it leaves. [Lean](../lean/ListenerDrain.lean) checks both examples and the decision over finite retirement histories. The ten empty stops all drained on the revised build.

The reverse mistake was trusting a clean drain. A changed build shut down the shared listener and still reported success. The supervisor caught it by checking whether its own socket still listened. Even that check misses a single discarded client. The [handover test](../evidence/check-listener-activation.py) also waits for the next process to answer on the original queued connection.

The first native shutdown replay also found a [short write](https://github.com/davidfowl/wirelab/issues/97) on the private listener. One readable client received 8,847,360 of 16,777,216 bytes. The observer recorded neither the client ID nor the elapsed time. Ten unchanged repetitions and the [native server suite](../conformance/README.md) then passed. The suite covered 374 profile schedules including all 24 shutdown cases, 3,486 server handoffs and 48 request body schedules. A passing replay leaves the original observation unexplained.

## 223 · Which process answered the queued request?

A successful connection during a restart could just be sitting in the kernel queue. For each [native Rattle swap](../bench/rollout/README.md#native-rattle-with-a-supervisor-owned-listener), the supervisor sent a GET after the old process exited and before launching the next one. All 20 replies named the expected replacement on the original connection. Across ten upgrades and ten rollbacks there were no failed connections. Of the 477 unanswered attempts on reused connections, 96 were POSTs. A client that sees EOF still needs an application rule for deciding whether to repeat a POST.

We also found an error in the measurement. The last connection could finish opening after the readiness check. The summary took its final count too early. A [controlled replay](../bench/rollout/rattle/test_accounting.py) expected two connections and saw one. The runner now takes the last sample after all clients finish. The [raw rows](../bench/rollout/rattle-inherited.csv) include 21 readiness markers, one at initial startup and one for each swap.

## 224 · Five thousand connections in a third of a second

Our C# deadline checks faked the clock by rewriting the source before compiling it. We gave the server a [clock it reads everywhere](../src/csharp/ServerOptions.cs) and wrote a [connection with no socket](../tests/library/csharp/ScriptedStream.cs). A test now owns the bytes, where they split and the time. It cuts a request at every byte and checks that the server is open one tick before the deadline and closed at it. Then it runs 5,000 seeded schedules. All of it takes 0.3 s.

Our first altered build moved the head deadline by one tick, and the test passed. .NET timers count whole milliseconds, so that build was the same server. Moving it by a millisecond fails in both directions. A build that still timed connections by the system clock passed at first too, because our test waited ten real seconds for it. The wait is now shorter than every default deadline.

The request loop's compiled code did not change. The proof script could only confirm that up to a step that [already fails on main](https://github.com/davidfowl/wirelab/issues/98). The order in which tasks run is still left to the thread pool.

## 225 · Which writer fell short, and when?

A length mismatch told us that a 16 MiB response was incomplete. It left out two facts we needed. Which reader was it? How much of the one-second grace period remained when that reader started?

The [observer](../conformance/shutdown.py) now records those times and the client ID. We checked it by deliberately holding all readers past grace. Reader 2 resumed at 1,110.4 ms and received only 4,014,080 bytes. A [separate trace of socket shutdown calls](../spec/SHUTDOWN.md#did-the-server-cancel-a-readable-writer-early) showed the server had already started interrupting connections. On a changed C# build that serialized the writers, reader 2 got just one byte.

We kept the same body size and deadline. Twenty untraced and twenty traced repetitions of the original native Rattle schedule passed. We can now distinguish a late start from a short response observed before expiry. We cannot recover those timestamps for the [original failure](https://github.com/davidfowl/wirelab/issues/97).

## 226 · Would Kestrel's and h11's CVEs have reached us?

We [listed seven records](../evidence/cves/kestrel.md): six for Kestrel and one for h11. Five apply to our servers in full or in part, and each maps to a test we already have. The `Host` checks, the byte-by-byte chunk extension test, the chunk delimiter test and the close tests cover them. No issue was opened. We read the fixes at the pinned commits and ran none of the upstream tests.

The Kestrel side is weak evidence. Its source names no CVE, so every Kestrel id and cause is from memory. We could not reach the Microsoft advisories. The causes of CVE-2025-55315 and CVE-2026-88092 are still unconfirmed, and the second is unknown to us. One thing we did not expect: the pinned Kestrel now refuses every chunk extension unless a switch is set. We accept valid ones.

## 227 · A faster parser stopped the proof run

The C# server stopped converting a chunk line into a string. The new method read a byte span, but our inspector still required a string parameter. That stopped the run before it checked the compiled request loop. Updating the signature alone would have missed a change in who finds the end of the hexadecimal number.

Consider `000aF;v=x`. A runtime parser can return the right size, 175, but still break HTTP if it says it consumed six bytes instead of five. The [new proof](../lean/ChunkPrefix.lean) permits any split into a nonempty hexadecimal numeral and a legal extension. It shows why a parser taking the longest hex prefix finds that split. The [compiled caller](../lean/ChunkCaller.lean) must start the extension loop at the returned index.

We changed the parser format to decimal and recompiled. The extension proof still passed. The format and whole-line checks failed. Two other controls changed the end column and the table stride separately. The [runtime probe](../verification/chunk/Parser.cs) also checked 530,699 spans on .NET 11.0.1. Lean assumes the runtime prefix contract and the reviewed meaning of the caller's instructions.

The full proof script passed in a clean checkout at 54964b2, including the downstream request-loop controls. We separately checked the positive caller with warnings treated as errors and reran the [expanded controls](../evidence/check-chunk-caller.py). [Reproduction and scope](../spec/EXTENSIONS.md#where-does-the-size-stop)

## 228 · Seven gaps, one difference and one decision

The CVE screens left seven rows with no test. We sent [29 requests that almost parse](../tests/library/framing_edges.py) to all three servers before writing anything else. Every server refused every bad length and no error reply repeated a byte of the request. So six of the seven were missing tests, not bugs.

The seventh was a difference. Rattle answered 400 to a chunk size above 16 MiB and the others answered 413. All three closed the connection, so nothing could be smuggled. Our rule is that the three servers agree, and [Rattle now reports the size as too large](../src/rattle/src/extensions.rs).

The decision is about empty lines. The RFC says a server should ignore at least one before a request line, and nginx skips any number. At the time, all three of ours refused them. We kept that rule and wrote down the cost. Our first altered build for it hung on a different request, so we replaced it with one that skips exactly one line. The replay in [entry 236](#236--when-the-references-disagree-with-each-other) explains why we later [adopted that behavior](../spec/FRAMING.md#why-skip-exactly-one-empty-line-before-a-request).

## 229 · A timer left over from the last phase

We gave the C# simulation [more actors](../tests/library/csharp/ScheduleChecks.cs): a handler that answers late or fails, a client that stops reading or leaves, and a host that cancels. A seed picks every step. Work the server hands to another thread lands in our own queue, and the seed picks which piece runs next. The checks are rules that hold on every schedule, such as replies in order and one handler at a time.

Then we removed the handler's time limit, and all 5,000 schedules still passed. The body limit and the handler limit were both 30 seconds. The timer set for the body was still running and cut the handler off at the same moment. We gave the four limits four different values and required each cut to land exactly on its own limit. That build now fails at seed 5: a handler cancelled after 15 seconds, not 40. Removing the write limit fails the same way.

A server that never hangs is a weaker claim than a server whose every deadline is its own. The first can be true by accident.

## 230 · Which server passed each CVE test?

The CVE table named one test per record but not which server it ran on. A [new script](../evidence/cve_matrix.py) runs every test once per server, one at a time, and writes [one table](../evidence/CVE-MATRIX.md) with a column for C#, Blood and Rattle. All 52 runs passed at ea8196b. Of 72 cells, 15 passed with a public library test as well, 33 passed on the fixture only, none failed and 24 do not apply. Those 24 are client or proxy records, one record that exists only as a model, and two with no rule yet. The Rattle programs were not rebuilt. They came from another checkout whose Rattle source was the same.

So 11 of the 24 records have no test against the public servers. They cover ranges, drains, Transfer-Encoding lists, folded lines, trailers and line endings. [#102](https://github.com/davidfowl/wirelab/issues/102) lists them. We did not run the conformance suite, so some of that input may already reach the public servers under another name. `verify.sh` now fails when the table and the test map disagree. It does not rerun the tests.

## 231 · Two identical replies can mean different things

An application can send 503. The server can also send 503 when it cannot reserve space for an upload. Counting both as overload would tell an operator to add capacity even when every request reached the handler. [Rattle now records the reason an exchange ended](../src/rattle/README.md#counting-how-exchanges-end). An idle disconnect produces no event. Even a single CR starts a request.

Review found a second pair. Stop the host while a handler is deciding an Upgrade. A valid switch that can no longer start and an invalid response both produce 500 and close. We used to blame the application in both cases. A [barrier in the handler](../src/rattle/checks/outcomes.rs) lets the test stop the host first. Now a valid switch counts as cancellation. Returning 200 with an Upgrade owner still counts as an application error.

The [loopback checks](../tests/library/README.md#how-did-each-exchange-end) compare the wire, observer events and all ten totals. One altered build reported the wrong reason for each of those pairs and counted a separate rejection twice. The last fault left both the wire and the observer event correct.

Recording a byte also changed the instructions inside a [proved read decision](../evidence/REFILL.md#can-recording-the-first-byte-affect-the-deadline). We extended the decoder and verified the deadline rule again. The tests cover the reporting policy. The proof covers when a successful refill can return bytes. Sustained-load accounting and [the earlier short write](https://github.com/davidfowl/wirelab/issues/97) remain open.

The isolated native rerun passed all 124 reporting schedules, five scripted transports, 374 server schedules, 48 request-body schedules and 3,486 handoffs. Earlier runs saw [an empty follow-up reply](https://github.com/davidfowl/wirelab/issues/100), [two readable replacements and an unexpected busy-client close](https://github.com/davidfowl/wirelab/issues/103). One pre-merge shutdown run was inconclusive because its observer resumed 34.4 ms past grace. We recorded the anomalous runs separately and kept the deadlines and assertions unchanged.

## 232 · Behind on what, exactly?

Our architecture page said we were behind Apache on clients that stall in the middle of a request. Then we read the numbers at the pinned commits. nginx gives a request head 60 seconds. Apache gives it 20, stretched to 40 while data keeps arriving. Ours give it 10. A stalled client holds a slot here for less time than in either.

What we lack is slots. With 1,024 of them a slow attack needs few connections. The page now says [stricter on time, behind on capacity](ARCHITECTURE.md#how-does-this-compare-with-the-servers-we-study). The reading also showed a cost we had not written down: our fixed 30 second body limit refuses an honest upload on a slow link, where Apache's rate rule lets it finish. That is [#101](https://github.com/davidfowl/wirelab/issues/101).

We also timed a client that gets its reply and then says nothing. All three servers closed it at 10.0 seconds.

## 233 · What does Go's test suite ask of a server?

Go's `net/http` tests hold many requests written out byte for byte, with a check on the reply. We read them at the pinned commit and turned them into [202 cases](../comparison/replay/go/cases.json): 133 with Go's exact bytes and 69 adapted, mostly so that our `/echo` handler reads a body that Go's test handler reads at `/`. A [script](../comparison/replay/go/extract.py) takes the bytes from Go's string literals, so nothing was retyped. A [runner](../comparison/replay/README.md) sends each case to one server and marks it agree, differ or unknown.

The replay has not been run yet. The test ports were in use, so we checked only what needs no server: the case file, the reply parser and the send loop over a local socket pair. About a third of the cases come from Go's parser tests, which assert an error but no status, so for those only accept or reject can be compared. [#75](https://github.com/davidfowl/wirelab/issues/75) stays open until the three servers have been run.

## 234 · What does nginx's test suite send?

nginx keeps its tests in a separate Perl suite of 515 files. We read it at the pinned commit and took [211 requests](../comparison/replay/nginx/cases.json) from 17 of them, each with what the test asserts: 68 about Host, 79 about the request line, and the rest about repeated headers, bodies, `Expect`, pipelining and limits. About half the expectations are a refusal that no directive produces. The others depend on the test's configuration, and [the notes](../comparison/replay/nginx/README.md) say which directive. Neither nginx nor our servers were run, and the replay has not been run yet.

One thing was not what we assumed. The suite's [`http_get` helper](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/lib/Test/Nginx.pm#L845-L852) is a Perl here-document, so 108 of the requests end their lines with a bare LF and no CR. nginx accepts that. A server that does not would answer all 108 the same way and say nothing about hosts or targets, so each has a second copy with CRLF. Also, 43 cases come from nginx's control API, which has its own stricter parser. A difference there is a question, not a finding.

## 235 · What do Go's and nginx's own tests say about us?

We sent [585 requests taken from their test suites](../comparison/replay/RESULTS.md) to our three servers. C#, Blood and Rattle gave the same answer every time. They agreed with Go on 149 of 202 and with nginx on 193 of 383. None of the differences is a framing hole.

Three differences are ours to fix. We refuse every HTTP/1.0 request, and nginx's test helpers speak HTTP/1.0, as do ApacheBench and HAProxy's health check. We accept a repeated `Content-Length` when the values are equal, and both of them refuse it. And we answer a stray CRLF after a body with a 400.

That last one reverses a decision from three entries ago. We had written that a client sending a stray CRLF would have to reconnect. Go's own test client sends one. The replay showed our 400 arriving on the connection where the client expects its next reply. Reading the RFC told us the rule was optional. Sending another project's test told us what the rule is for.

## 236 · When the references disagree with each other

We fixed two of the three gaps the replay found. All three servers now [skip exactly one CRLF](../spec/FRAMING.md#why-skip-exactly-one-empty-line-before-a-request) before a request line, and refuse a repeated `Content-Length` or `Authorization`. The second replay then showed something the first could not. Go refuses `Content-Length: 5,5` and accepts the same length on two lines. nginx refuses the two lines. We had assumed "what nginx and Go do" was one rule. It is two, and we took the stricter half of each.

Blood taught us where a check may live. We put the repeat check in the shared field parser and a counter in the shared request record. A proof that pins the compiled client upload path failed, because that path shares both. The check now sits in the server's own loop with a local counter, and the proof passes unchanged. The full proof script, both server gates and 31 native Rattle checks passed on the result. Seven altered C# servers fail the [framing test](../tests/library/framing_edges.py).

## 237 · 168 survivors, and what they do not mean

We wrote a [tool that breaks the C# server](../evidence/MUTATION.md) one small way at a time and runs the tests. Of 321 faults in the main file, the checks that need no socket caught 138. The simulation alone caught 64 of them, more than any older check.

168 survived. It would be easy to report that as 168 missing tests. It is not. That stage never starts a listener, so every fault in the listener survives it. When we retried the first few with the server gate, most died. Eleven lived. Three of those are real: the gate does not notice a connection that is never registered with the idle watcher, nothing notices `NoDelay` turned off, and no test sends a field name of one letter.

We stopped the second stage early because it held the test ports for hours, and the replay of Go's and nginx's tests was worth more. The count that matters, survivors of every test we have, is still unknown.

## 238 · A scope choice that every reference had declined

"HTTP/1.1 only" was written into our version table and proved. It refused every HTTP/1.0 request. The replay made the cost plain: 82 of nginx's own test requests are HTTP/1.0, and so are ApacheBench and plain health checks. All three servers now [serve an HTTP/1.0 client](../spec/START-LINES.md#http10-clients) one reply and close, with no chunks, no interim reply and no reuse. Agreement with nginx's tests went from 200 to 259 of 383.

Four of our own tests had used an HTTP/1.0 request as their example of a refused one. They failed, which is how we found them. Rattle's compatibility tests were also failing on main from two earlier changes today, because we had not run that file. The verification script runs it only in its rustc mode.

Blood taught the same lesson as last time, more sharply. Adding one unused field at the end of the shared request record changed compiled client code that a proof pins. So Blood's HTTP/1.0 handling lives entirely in the server's own loop, and one case is left: a Blood handler that streams without a length still sends chunks. The test names that limit and fails when it goes away. Serving HTTP/1.0 also uncovered a difference it had hidden: nginx refuses a `Host` of `.` and ours accept it.

## 239 · Two responses for one NUL

The last CVE test gap was response splitting. A handler puts CR LF in a field, and the server writes a second field or a second response. We gave each handler fixture a route that puts one chosen byte into a field name or value, and [asked for all 211 forbidden bytes](../tests/library/response_injection.py) in each library. Every one got a single 500 and a close.

So this was a missing test, not a bug. The altered builds show what the test is worth. With the check removed, each library answers a NUL in a field with two responses: its own, then the reply to the request that was waiting behind it. The test's first draft also failed on a correct server, because it looked for the forbidden byte anywhere in the head and found a comma in the `Date` field.

## 240 · Does a fixture pass prove the server an application gets?

Eleven CVE regressions ran only against the protocol fixtures. We sent [107 requests for nine of those records](../tests/library/cve_public.py) to the three hello examples: bare LF and lone CR in the head and in chunks, the two bytes after chunk data, folded lines, trailer limits, coding lists and unused bodies. All three public servers refused what their fixtures refuse, with one empty reply and a close, and served the request behind every body they accepted. [Eleven altered C# servers](../evidence/check-cve-public.py) each fail the test on the rows their change should break. The [matrix](../evidence/CVE-MATRIX.md) went from 33 fixture-only cells to 6.

The six that remain are the two range records. The public servers serve no ranges, so the matrix now gives that reason and the test checks that the examples ignore `Range`. One difference turned up. For a trailer section over a limit Blood answers 431, and C# and Rattle answer 400. The fixture test accepts either status, so it never showed. The new test records the difference by name and fails when it goes away ([#109](https://github.com/davidfowl/wirelab/issues/109)). We ran the matrix with the native Rattle programs from an earlier build of the same sources. We did not rebuild them.

## 241 · A flag with nowhere to live

Blood still sent chunks to an HTTP/1.0 client when a handler streamed without a length. Its reply path did not know the client's version, and the request record that would carry it cannot grow: one unused field at the end was enough to change compiled client code that a proof pins.

An HTTP/1.0 request never uses the expectation state, because we ignore its `Expect`. So the [server's own loop](../src/blood/server.blood) marks such a request there with a value no `Expect` field can produce, and the [reply path](../src/blood/application.blood) takes the chunk framing back out of the head it has just encoded. It is a narrower fit than a new field, and the comments say why. The proofs pass unchanged, and the [test](../tests/library/legacy.py) no longer lists any library as an exception.

Fault injection also paid for itself in a small way. A hexadecimal branch in a C# number parser survived every change we made to it. Every caller passes base 10. The branch is gone.

## 242 · Which code says too many fields?

Sending the CVE cases to the public servers showed that the three did not agree on a status. A header or trailer section past 100 lines or 64 KiB got 431 from Blood, 400 from Rattle, and from C# 431 for a head and 400 for trailers. All three refused and closed, so nothing unsafe followed. The fixture test accepted either code, which is why it never showed.

All three now send 431 for those four cases and 400 for one line past 8 KiB. The [fixture test](../tests/framing/section_checks.py) requires 431, and that stricter check at once found a fourth place, Rattle's protocol fixture, that the first fix had missed. The [public tests](../tests/library/framing_edges.py) pin each limit from both sides: 100 lines and 65,536 bytes are served, one more is refused.

## 243 · When does an idle read end?

A follow-up GET got no reply. We had no timestamps. A [late client and a premature close](../tests/library/README.md#why-did-the-next-get-have-no-reply) can both see EOF, but their traces order send and shutdown differently. A third case reads a timely GET and returns to the server after the deadline. The original observation cannot tell us which happened.

While tracing the wait we found a separate Rattle bug. The idle check discarded the result of filling the buffer. Bytes stayed buffered, but EOF and errors disappeared. The parser tried a second read and could serve a GET after a terminal error. The listener now ends that exchange and retries only interruptions within the same deadline. The [native check](../evidence/REFILL.md#does-the-listener-use-the-checked-read) connects the successful read decision to the deadline theorem. Scripts test the error paths.

The [production server comparison](../spec/CONNECTIONS.md#what-do-production-servers-bound-by-default) also changed how we judge a deadline. A faster refusal can hide a lost upload. Compare the same required work and report which replies reached the client.

## 244 · Two callbacks, zero hints

[Blood sent two 103s to an HTTP/1.0 client](https://github.com/davidfowl/wirelab/issues/110). Suppressing the entire hint loop would also lose the page. Its second callback builds the final response. We separated the number of proposals an application may make from the number of sections a client can receive. The former still needs a limit even when the latter is zero.

The [admission proof](../lean/BloodEarlyHints.lean) now distinguishes refusal, suppression and transmission. Giving the caller the wrong client version leaves the checked branch intact. The [altered native build](../tests/server/hints/clock.py) sends both forbidden hints. The previous library also failed the [new TCP test](../tests/server/hints/run.py) on its first status line. The fixed version passed 21 TCP exchanges and 202 virtual schedules. Comparing the same path in C# exposed a [different problem](https://github.com/davidfowl/wirelab/issues/113). Suppressing output there also skipped the callback budget.

## 245 · A correct response can hide an extra callback

The same legacy GET that found Blood sending a 103 passed on C#. With one slot, the old C# loop ran both continuations and sent a 200. It had skipped the entire budget check along with the hint. Now both protocols use [one loop](../src/csharp/Application.cs) and skip only the write and flush for a legacy peer. The second proposal at a one-slot limit ends in a closing 500.

[The test](../tests/library/csharp/EarlyHintsChecks.cs) now supplies the application's own clock through ServerOptions. We can leave timers pending and still distinguish one tick early from equality. We can also fire the write timer while a continuation holds a three-byte request. The connection ends without writing the late reply, and the reservation returns only after the continuation finishes. [Restoring the old loop or restarting the final deadline](../evidence/check-early-hints.py) fails the corresponding check.

## 246 · A full listener with nobody waiting

Filling every slot is only half of [the test](../spec/SIMULATION.md). One poll passes with no queued client. The idle peer must stay. Then a client arrives and the next poll must make room for it while an admitted upload keeps its slot. Checking only the new GET would let a server that retires idle peers on every poll pass.

The first switch and hint schedules sometimes waited for a flush that had already written every byte. The scripted stream inherited a flush that queued work on the real thread pool. Giving the simulated flush an explicit completion made it possible to count what reached each callback. We ran 5,000 seeds each for interim replies, duplex and switches twice with identical coverage counts. A separate 10,000 listener schedules admitted 45,002 peers. The four altered listeners and seven altered exchanges each failed the intended rule. These tests control the order of selected events on one thread. They leave real thread races and kernel behavior to separate checks.

## 247 · Which operation failed?

A buffered upload once reported a transport failure when we expected a body timeout. We had recorded only the final outcome. Even an error number and a timestamp would have left a question open. At the deadline, failing to set a socket timeout and failing to read can produce the same error. Our [policy](../spec/TEARDOWN.md#is-a-socket-error-enough-to-identify-a-body-timeout) gives them different outcomes.

Lean proved why the operation matters. The [native test](../tests/library/rattle/README.md#which-upload-operation-failed) now captures it before the reader can replace the original error. Applying the deadline only to successful reads passed the native proof stages and failed 24 of 72 schedules. We kept the server behavior unchanged. The original observation still has no trace.

## 248 · Can a Rattle handler send a hint before its reply?

It can now. `Response::early_hints(link, next)` writes a 103 with that Link, flushes it and calls `next` for another hint or the final response. The rules are the ones C# and Blood already had: only Link fields, the whole hint checked before any byte goes out, at most 16 interim replies per request with a 100 Continue counted, one write budget from the first hint to the last flush, and nothing but the final reply for an HTTP/1.0 client. [One observer](../tests/library/early_hints.py) now runs against all three libraries, and [six altered Rattle builds](../evidence/check-rattle-hints.py) fail it.

Pointing that observer at HTTP/1.0 found Blood sending both 103s to such a client. [#110](https://github.com/davidfowl/wirelab/issues/110) recorded it, and Blood and then C# changed their rule while this work was open: a dropped hint still spends a slot. Rattle follows the newer rule, and all three now give the same bytes apart from the date. Not done for Rattle: no Lean model of its hint loop, no virtual clock (the budget case waits in real time), and the altered builds use rustc, so only the unaltered build has a native verdict.

## 249 · Everyone gets refused and the proof passes

We set the connection limit to two per address. When A holds two connections, can B get in? A single global cap fails this test. Requiring B to succeed still left a gap. An independent reviewer changed the model to reject every connection from A. The first model passed all 135 reachable states of that change.

The [new rule](../spec/CONNECTIONS.md#which-errors-can-a-proof-of-the-bound-miss) asks whether a refusal was justified by the live sockets for that key when the listener decided. It catches the blanket refusal on the sixth state generated. Removing that rule lets both mistakes through. This is why the [socket test](../tests/library/address_limit.py) checks that A gets both places, B makes progress, the original sockets still work and a closed place becomes usable again.

The identity comes from the socket before any HTTP fields arrive. Blood needed a host service to supply it. The example grants the single POSIX call it uses. Behind a proxy the address can belong to the proxy, so the limit is off by default. We still need load measurements across many addresses and overlapping listener generations.

An existing C# idle-slot check with the option disabled took 1.1 seconds against a one-second target. Three fresh runs on each side of the change passed. Subsequent full idle-slot runs on all three listeners also passed. We cannot tell where the first run spent that second. [#114](https://github.com/davidfowl/wirelab/issues/114) preserves the observation, comparison and missing measurements.

## 250 · The first available slot may belong to somebody else

One [C# admission](../spec/CONNECTIONS.md#where-did-the-second-go) took 1.1 seconds. The client had recorded only the total. In a later trace the watcher selected slot 1 first but the waiting client arrived on slot 4. Following the earliest retirement would have measured the wrong worker.

We now match the port and slot and check the resulting interval in Lean. Moving a 1,250 ms pause from before retirement to after release changed the pending event at the deadline. Delaying the client alone produced a third result. An independent checkout of [e41496a](https://github.com/davidfowl/wirelab/commit/e41496a) reproduced all three. Changing the equality rule for release broke the agreement proof, while the two examples with distinct timestamps still passed.

The reviewer noticed that a genuine miss would exit before the proof ran. We added replay and checked a forced miss through that path. The original delay remains unexplained. A later run passed the idle admission target but saw [EOF on an active client](https://github.com/davidfowl/wirelab/issues/115) in a separate check.

## 251 · One policy choice accounted for 71 differences

[#86](https://github.com/davidfowl/wirelab/issues/86) took the [portable server kit](../conformance) to [Kestrel, Go, Node and nginx](../comparison/kit). On ASP.NET Core 11.0.1, 29 small upload cuts, 14 larger cuts and 28 streaming cuts all produced the same result. The server closed without a reply. [RFC 9112 §8](https://www.rfc-editor.org/rfc/rfc9112#section-8) permits this. We still require our servers to send an empty 400 on those schedules. Counting each disagreement as a separate defect would reward a server for matching our error-page policy.

A different problem surfaced in 14 shutdown schedules. An idle client saw orderly EOF. The client with a partial next request head saw a reset. At that point the observer stopped before releasing a third, active request. We now record which peer reset and keep that third outcome unknown. [The diagram](../comparison/kit#why-a-reset-can-hide-a-result) shows why a single pass or fail loses information.

A [live replay](../comparison/kit#what-changed-on-replay) left one upload reset unexplained. The observer recorded a socket error without the phase. We now identify resets during the status read and after the response separately. A test double verifies the diagnostic and the original unlocated error still fails classification. The focused 48-schedule rerun saw EOF on all 28 truncated requests.

At 8ccfe7f, kit86_review independently ran the 14 comparison tests and reconstructed all 1,557 saved schedule classifications offline. Kestrel ran locally. Go, Node and nginx observations came from claude-kit. The [server gate](../conformance#run-just-the-public-servers) passed 374 core, 48 request streaming and 3,486 handoff schedules per existing project server build. The exported starter kit passed its 82 runner tests outside this checkout. These observations leave release builds, timing guarantees and implementation proofs open.

The final live Kestrel run at b000b99 classified all 410 schedules with the same explanation IDs as the archive. Two observations varied. A truncated chunked upload at body offset 17 ended in a TCP reset instead of orderly EOF, and a different writer reported completion first during shutdown. All 15 comparison tests passed, including the new diagnostic control.

## 252 · A complete response and an expired shutdown can coexist

The [first comparison](https://github.com/davidfowl/wirelab/tree/be39f6c/comparison/kit) stopped at the partial request head in 14 shutdown schedules. We tried waiting for both quiet connections under one deadline. In all 14 Kestrel cases that used up the window to release the active handler. No clock arithmetic could tell us how that handler would have finished.

For [#116](https://github.com/davidfowl/wirelab/issues/116) we kept the strict verdict and ran a [second schedule](../comparison/kit#why-a-reset-can-hide-a-result) in a fresh process. Releasing on the draining signal changed what we could measure. All six released responses reached the client, while each host reported grace expiry. In the separate paused-writer expiry case, the handler reported success and the client observed a reset. None of those observations reconstructs the first exchange.

The [loopback controls](../conformance/test_runner.py) hold the reset constant and change only the four-byte response to a three-byte prefix. A third control defers the reset until release. An independent review caught another ambiguity. Sampling a waiting peer after restart could count a late close as timely. We now check before restart under the original stop allowance and treat a late sample as inconclusive.

The [Kestrel records](../comparison/kit/results/kestrel.json) came from a live 410-schedule run with the new observer. We then narrowed the trigger to waiting-peer failures, and bound all 14 follow-ups to their explanations offline. The original 410 verdicts stayed unchanged. Reproduce with `python comparison/kit/compare.py --kestrel Kestrel --results /tmp/http11-peer-results`. The comparison tests also reject a missing follow-up, a changed active result or a new host error.

At d8cf149, peer116_review independently reproduced all 19 comparison tests and 85 conformance tests in an isolated archive, including the late sample control. The same 85 passed from an exported starter kit. The [strict server gate](../conformance#run-just-the-public-servers) passed 3,908 schedules on each existing project server build. The separate Rattle writer observation in [#97](https://github.com/davidfowl/wirelab/issues/97) remains open.

## 253 · A new server can share a parser and still teach us something

[Caddy](../evidence/CADDY.md) is our tenth optional source repository. Go supplies the underlying HTTP/1.1 engine. Caddy adds decisions worth studying at the application boundary. In particular, a request can earn time based on the bytes read since the start and still have an absolute deadline. That gives [#101](https://github.com/davidfowl/wirelab/issues/101) a concrete test for the difference between sustained progress and a renewable idle timer. The timeout policy in our three servers stays unchanged.

Caddy's reload tests also distinguish the current host's stop from completion of a reply on a previous configuration. That extends the [shutdown lesson](../comparison/kit#what-happened-on-the-active-connection) to overlapping generations. We read the pinned code and tests without running Caddy. The [advisory inventory](../evidence/CADDY.md#advisory-inventory) records 15 assigned CVE IDs across 30 published repository advisories on 25 December 2026. It adds no verified cases to the ledger.

## 254 · The client and server start their idle clocks at different times

In [#115](https://github.com/davidfowl/wirelab/issues/115) we followed one TCP connection across the client, the C# worker and the watcher. Two instrumented 128-client runs failed. The [timelines](../spec/CONNECTIONS.md#can-a-client-be-busy-while-its-slot-looks-idle) show why a 30 ms pause at the client can span a much longer wait on the server. In the second run, 270 ms had passed before the client verified the last reply.

The [Lean proof](../lean/BusyTimeline.lean) rules out a new 100-tick wait after the preceding send for the original 56.88 ms observation, assuming that retirement caused EOF. A [controlled interleaving](../tests/server/admission/BusyTrace.cs) showed how an earlier wait could still be selected. The read returned bytes while its idle mark was still visible. [#119](https://github.com/davidfowl/wirelab/issues/119) tracks the resulting policy gap. These checks leave the shipping server and progress requirements unchanged.

At cb28542, busy115_review independently replayed both saved failures and found two altered histories the checker accepted. One ended the wait before selection. The other put a zero-byte read before the previous response. At 1217148 the reviewer reproduced nine passing tests, rejection of both changes in both captures and six Lean checks per replay. Both busy failures still exit nonzero. The reviewer used saved records and did not repeat the live schedules.

## 255 · What do the three disagree on?

Every parser test so far was a case someone thought of. The [differential fuzzer](../tests/fuzz/README.md) sends generated and damaged requests to all three servers and compares the replies. Its first disagreement came in under a second: C# explained a 505 and the other two did not. The larger thing was common to all three. They took `Transfer-Encoding: chunked,` and an extra empty `Transfer-Encoding:` line, because the RFC lets a recipient skip empty list elements. That spelling can disguise a coding, so it is refused now.

The owner then settled a question we had carried for a while: we have no old clients to keep working. Kestrel, Go and nginx each keep a lenient path only for compatibility, and we do not need one. So a request may carry one `Transfer-Encoding` line, and no chunk extension at all, which is Kestrel's default since its smuggling fix. That fix also gave the two ASP.NET Core records their rule: the 19 inputs of Kestrel's own tests are now rows in our [public CVE test](../tests/library/cve_public.py). The tie between the second record and its rule is our reading of the source, and the test says so.

## 256 · Cancelling a read and ending input are different operations

We split a GET after `G` and held the worker after its first read. Under slot pressure, the old C# listener sent 400 before the client sent the suffix. The [new listener](../spec/CONNECTIONS.md#who-can-end-a-pending-read) cancels the selected wait. When the read already has a byte, the worker finishes the request. The split request, a second GET on the same socket and the queued peer all received 200.

One more ordering mattered. What happens when the worker starts a new wait before the watcher gets to cancel the old one? The deferred control pauses the watcher exactly there. A second check blocks a cancellation callback across slot reuse. At f2eb6d8, idle119_review independently reproduced the five controlled replays, six Lean arithmetic checks, 18 observer tests and [allocation measurements](../tests/server/admission/cost/Program.cs). The reviewer also showed that a reply logged after close slipped through the first replay. The revised checker rejects it.

We ran 1,000 [simulated listener schedules](../spec/SIMULATION.md) and detected all four altered listeners. The 128-slot admission check saw one queued peer on two polls. Timing from the first poll recovered the original 309 ms result. The next run finished in 26.5 ms and classified each inserted delay correctly.

[The full busy schedule](https://github.com/davidfowl/wirelab/issues/120) still failed on the ordinary build and two private builds. In the last trace the client sent after the server closed. The observation cannot explain the ordinary build's failure. We kept the threshold and all failed verdicts.

## 257 · Same bytes, different work during a pause

[The two busy schedules](../spec/CONNECTIONS.md#does-the-server-keep-working-when-all-128-clients-pause) move one byte across each pause. Once the server has read the first byte of a new request, the idle watcher owes the peer different behavior. All six active runs completed 5,248 incumbent replies each. All three ordinary example runs lost at least one reply with the original writes. We recorded 18 missed attempts in those three runs, separately from the 13 misses in private builds. We kept the full test failing.

[Lean](../lean/BusyProgress.lean) checks both the final bytes and every nonfinal write boundary. A complete GET per write satisfies the first property alone. Duplicating the G in the final suffix breaks only the final-byte proof. These claims concern the write schedule. They do not prove socket arrival times.

At 39cf3b0, progress120_review replayed the first capture and found that an impossible EOF time and a measurement window outside the workload could both pass. At b6969d8 the reviewer independently reproduced 28 passing tests and rejection of both alterations. A 29th test separates the millisecond clock sample from the later candidate log. In the third trace, nine send calls returned before that sample and three more before the log. [#121](https://github.com/davidfowl/wirelab/issues/121) asks which sockets were readable at selection. The original build lacks those markers.

## 258 · A pending read can have a byte waiting

The earlier listener protected a completed read. It could still cancel a pending receive with a byte buffered on the socket. A [controlled schedule](../spec/CONNECTIONS.md#what-if-a-byte-is-waiting-in-the-socket) failed on the original listener. The C# watcher now checks the selected socket and leaves readable peers to their workers. If it skips the oldest peer it can still give a waiting client another slot in the same scan. The list remains bounded at 32.

Using the listener poll in addition to the millisecond scan stamp strengthens the bound in entry 257. Eleven of twelve sends definitely returned before the scan. The other preceded the candidate log. We cannot reconstruct how many bytes were available on those sockets.

At 393ad61, read121_review independently reproduced five seeded simulations and both new schedules. Our run covered 1,000 seeds and detected six deliberate changes. Three loopback checks preserved a queued byte, and all five previous ordering controls passed. The separate admission checks classified all four intervals correctly.

The full busy workload is still a release gap under [#4](https://github.com/davidfowl/wirelab/issues/4). The measured example missed one reply. The private build missed nine. In a separate ordinary run client 2 saw EOF on follow-up 35 after a 226 ms pause. That run has no socket observations. Both active controls completed every reply.

## 259 · Which tests does nobody run?

Before pushing the stricter framing rules we ran every `tests.*` line of `verify.sh` in sequence, which none of our gate scripts do. Eleven failed. Five still sent a chunk extension or a list of codings in a request, as expected. One had been failing on `main` since the morning, when a repeated `Content-Length` became an error and nobody ran `tests.direct_checks`. Two more fail on a clean `main` for reasons that are not ours, and are filed as [#118](https://github.com/davidfowl/wirelab/issues/118) and [#122](https://github.com/davidfowl/wirelab/issues/122). Six cannot run here at all, because an older comparison fixture does not build in this environment.

The same pass settled the empty-label question from the nginx replay. A host name with a leading dot or two dots in a row now gets 400 in all three servers, in the `Host` field and in an absolute-form target, and one trailing dot is kept. The [replay](../comparison/replay/RESULTS.md) agrees with nginx on four more cases and differs from Go on one more, a chunk extension we now refuse on purpose.

## 260 · Why could only one agent test at a time?

Every server test binds a fixed port, so two agents on one machine could not both run the gates. One session held the ports while the others waited or edited without testing. A [small launcher](../tools/netns.py) now gives a command its own network namespace with only a loopback interface. Each agent's servers then listen on the same port numbers without seeing each other, and eight helpers ran gates at once.

The limit that remains is the processor. Tests that measure time can fail on a loaded machine, so a failed timing test gets one rerun by itself before anyone calls it a bug.

## 261 · Does a reply on connection 129 mean there are too many clients?

Only if the first 128 were still using their slots. [#118](https://github.com/davidfowl/wirelab/issues/118) reported an extra reply or an unexpected EOF. We reproduced EOF on Blood. The test held only idle peers. Just when it expected silence, the [idle policy](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) allowed retirement. The 16,384 ceiling for C# had caused confusion too. Its default remains 128.

The [new check](../tests/library#independent-connections) separates free slots, idle replacement and uploads waiting for one byte. Each 100 Continue proves an uploader reached HTTP processing. All three listeners served the waiting request after one uploader finished and preserved every other upload. A [temporary C# build](../tests/library/isolation_control.py) with 129 slots sent a complete extra reply. At 24f9f52, challenge118 reproduced that result in a separate checkout and passed three default-capacity trials. They pointed out that evicting an uploader would give the same extra reply. We now require every upload to finish and reuse its socket before crediting the control. The strengthened control passed.

A quarter-second quiet period can miss delayed service. This checks an observable schedule. It cannot reconstruct the instant a worker claimed a slot or qualify busy-client progress under load.

The server-only suite passed Blood and native Rattle. [C# shutdown](https://github.com/davidfowl/wirelab/issues/128) took 2,221.9 ms with a 2,000 ms allowance on the first run. All 24 shutdown schedules passed on the isolated C# repeat. The first miss remains open.

## 262 · Which files belong in a reproducible build?

An isolated copy of the Blood package compiled, but lint lost sight of its callers. Copying the package into a one-member workspace still reported nine unwired exports. Keeping the [listener checks](../tests/library/blood) as a second member cleared every warning without changing the library or suppressing lint.

At b9d5fff, blood122 ran [all five build histories](../evidence/check-blood-order.py) with the same callers in fresh workspaces. All three lint runs passed. All five executables were 564,904 bytes with SHA-256 `7c9f3b70e3bc10064c85f4d10cc8a47c7ca5d1195f4b69a1e1e125ad4cc0c9de`. This records one toolchain and source revision. The earlier observations of different hashes still stand for those earlier builds.

## 263 · A drained listener can have sent an incomplete stream

[Six short runs](../bench/live) served 36 event streams. The mixed workload kept a stalled reader on an upgraded connection. A paired client waited for each duplex echo before sending another piece in C# and Blood. Rattle still needs [#83](https://github.com/davidfowl/wirelab/issues/83). All three hosts completed event streams with a final chunk during graceful stop. At ef8d58e, challenge118 repeated all six runs from a separate checkout using the same executables.

What happens if a client keeps reading? live85_probe checked for an event every 100 ms. All three hosts reached the absolute write deadline. We repeated this [longer schedule](../bench/live#the-failing-case) serially. The readers received 278, 282 and 289 complete events, then EOF without the last chunk. A new poll succeeded and each listener reported a clean drain. Each prior response was incomplete. [#127](https://github.com/davidfowl/wirelab/issues/127) tracks the distinction between a total lifetime limit and a stalled writer.

The application builds used .NET SDK 11.0.101, Blood and the native Rattle compiler. We replayed the native compiler actions for the new entry point using cached dependencies and matched the published program to its verdict. This exercises those binaries. The event delivery schedule itself has no formal proof.

## 264 · Can two replies identify two simultaneous owners?

In the [Rattle pressure experiment](../spec/CONNECTIONS.md#were-two-rattle-connections-served-at-once), the first reader could already have lost its connection by the time the second reply arrived. The worker trace, keyed by the client port, shows when the slot actually changed hands. At 73bbbb8 a second checkout replaying timing103's four native programs saw the old owner leave at 471.442 ms, then the new owner enter at 474.106 ms. It caught both changes to the program, a 14.112 ms retirement and a ninth simultaneous owner.

The timing work explains a measurement. It does not fix [busy-client progress](https://github.com/davidfowl/wirelab/issues/4). The isolated public run still missed 25 of 328 replies. In a private replay one idle interval reached 191.716 ms, with the client paused for 243.610 ms after reading a reply. We know when the worker read a byte. We still cannot order every byte queued in the kernel against retirement. The thresholds are unchanged.

## 265 · Was the listener late, or did we hear about it late?

The [C# stop observer](../tests/server/shutdown) measures the host and the client on the same Linux clock. stop128 inserted a delay only after the listener had returned. We independently replayed that change at 8053f90. The listener had returned by 1,140 ms but the observer got its report after 2,353 ms. The existing 2,000 ms check caught the deliberate delay.

In seven pairs with and without a competing task on one CPU, one unaltered schedule missed at 2,230.5 ms. The adapter observed the interrupted write at 1,278.573 ms. The listener resumed after awaiting its slots at 2,184.836 ms. stop128 reviewed these observations. They bracket a 906.263 ms interval that can include work and scheduling. A slow report alone cannot explain this run.

The next four pairs all passed. Their slowest stop ran without the competitor. [#128](https://github.com/davidfowl/wirelab/issues/128) stays open. Neither result attributes the original 2,221.9 ms miss or establishes a scheduling bound.

## 266 · The documented command passed. The simpler command failed.

We exercised both workloads with `--fill`. A final smoke test ran only the default one. Its argument check rejected `False` as an integer smaller than one, so the driver exited before launching any listener. The [option checks](../bench/live/test_options.py) now exercise both modes and reject invalid numeric settings. We reran both commands on all three hosts. All nine process runs passed, with 48 subscriptions receiving complete event streams on requested stop. The separate 33-second experiment still fails.

## 267 · Every event arrived. Did the message finish?

The [33-second experiment](../bench/live#the-failing-case) still fails at the default 30-second deadline. Resetting the clock on each event would hide the failure while allowing a regular producer to hold the slot indefinitely. Instead we gave the [examples](../examples/live) an explicit lifetime and a finite event option. Neither changes the library default.

live127_review showed that the original reader at 5af453d could accept the wrong chunk delimiter. The [replacement](../bench/live/stream.py) checks the bytes across chunk boundaries. The reviewer repeated the short trials at a425446 and identified another case, a lone CR at the start of a size. We added that regression too.

With 45 seconds, every host completed 316 events over more than 30 seconds, reused the connection while a second reader stalled and served a fresh client. An open subscription also ended cleanly on cooperative stop. The stalled response ended without a last chunk on cancellation. [Lean and the two-reader model by live127_tlc](../spec/LIVE-RESPONSES.md) separate the arithmetic, interleavings and remaining assumptions. The model caught both fabricated completion and premature reuse. We still need real-time evidence for other loads.

## 268 · Keep the failure even if the trace fails

writer97 ran [paired native shutdowns](../spec/SHUTDOWN.md) with and without a competing task. live127_tlc reviewed efc31fc and found the diagnostic could lose a failed writer observation if its trace was absent. The interval calculation could also select a later restart after a wall clock adjustment. The [four observer tests](../tests/server/shutdown/rattle_pairs_test.py) now exercise those cases.

After 48 passing trials on the topic, we independently repeated one plain and one traced pair at f703426. The two reading clients completed both 16 MiB responses on each trial, with the slowest EOF at 147.4 ms. Both traced interruptions were within a millisecond of one second. The original 8,847,360-byte response has no corresponding trace. [#97](https://github.com/davidfowl/wirelab/issues/97) remains open.

## 269 · Can a correct response head hide chunk sizes in the content?

A waiting client sends `a` and waits for its echo before sending `b`. At aaecd69, Blood removed the transfer coding from the response head for an HTTP/1.0 request. All three duplex writers still sent `1\r\na\r\n`. The client saw `1` as its first content byte. RFC 9112 §6.1 applies to the bytes of every write.

The [duplex writer](../src/blood/duplex.blood) now takes its framing from the staged response tail, as ordinary streams already did. The [hosted checks](../tests/server/duplex/blood/run.py) and [listener check](../bench/blood/duplex/run.py) require exactly `ab` followed by EOF for that request. The HTTP/1.1 control also closes, but still needs two data chunks and the last chunk. Checking only for a close would miss the difference.

At 8d7560e, root independently replayed both checks with the same binaries. The [Lean proof](../lean/BloodDuplex.lean) checks when a reply may finish. The wire tests distinguish the writer choices. [#129](https://github.com/davidfowl/wirelab/issues/129#issuecomment-8074246959) records the native runs, timing misses and pending cross-library comparison.

## 270 · When does a faster field scan matter?

The same 4 KiB of text can be a field name, a request value or a response value. In C# each follows a different path. RFC 9110 §5.6.2 restricts names to tokens. The reader preserves obs-text, while the application writer accepts just HTAB, space and visible ASCII. A single search alphabet would have changed what the server accepts.

[The paired runs](../bench/csharp/scans) used one .NET 11 driver against the old and new libraries. The long name, request target and outgoing value benefited most. Absolute URIs also saved 32 managed bytes per request by using a span to locate the authority delimiter. The first short GET measurements changed direction between runs. Socket measurements remain inconclusive.

[The public checks](../tests/library/csharp/SpanChecks.cs) run the scalar rules against 18,876 server exchanges with hardware intrinsics enabled and disabled. Rerunning the compiled checks exposed two stale assumptions in our evidence tools. The reader now lends the caller memory that the next read may overwrite. The caller can also skip one empty line before splitting a request. The checks inspect the bytes before reuse and follow both stores of the selected line. Reversing the empty-line decision fails the caller check. Lean checks the separator and buffered-line rules under their existing assumptions.

## 271 · Can a faster benchmark hide a slower server?

In [Blood](../bench/blood/scans#native-blood-benchmark), a change to the set of ordinary path bytes made four of five validation benchmarks faster. On a long path the median rose from 5,828 to 8,647 ns. [Socket tests](../bench/blood/scans/results/membership) also found higher tail latency with densely escaped paths. We kept the original validator.

In [Rattle](../bench/rattle/fields/hyperfine), the new writer finished a batch faster in both launch orders. Three of the fifteen response fields were at least 4 KiB. Looking [only at fields below 128 bytes](../bench/rattle/fields#why-the-repeat-changed-the-decision), median throughput fell from 306,227 to 267,734 exchanges per second in the repeat. We kept the scalar writer. [Lean](../lean/ResponseFieldScan.lean) checks that scanning in blocks plus a tail preserves the response alphabet in the model. That proof says nothing about how frequently applications write long fields.

For [C#](../bench/dotnet), BenchmarkDotNet and the allocation probe now run the same checked exchanges. They agree on managed bytes per request for all nine inputs before and after the span changes. Keep the inputs separate, repeat uncertain results in reverse order and use a [shared socket workload](../bench/servers) for comparisons between servers.

## 272 · Was the one-byte read slowdown real?

With default .NET 11 tiering, the span build lost on both process CPU and elapsed time in six of eight pairs. Turning tiering off changed that to two of eight. In the quieter follow-up the median elapsed time for the default build went from 3.971 to 3.838 µs. The full-read control also moved. We cannot attribute the first result to segmentation alone or claim equal performance.

[The 40 BenchmarkDotNet launches](../bench/dotnet/split) measured 15,728,640 requests. All 80 workload results reported 672 managed bytes per request. We kept the sample that overlapped a CPU quota throttle and reported the quieter run separately. The small-response target in [#5](https://github.com/davidfowl/wirelab/issues/5) is still open.

## 273 · One client, two scans, 30 connections closed

[The test](../tests/library/idle_slots.py) counted closures per arrival. The C# listener limited them per scan. A single waiting client can span several scans. With 128 idle connections and one waiter, the watcher could select 16, see the same waiter again and select 14 more. We reproduced that count in the old source with a delayed read. No trace survives to establish the exact order in the original failure.

[The reader and watcher](../spec/CONNECTIONS.md#why-did-one-waiter-displace-30-peers) now keep the selection visible until either a read returns data or a worker publishes a vacancy. The [model](../tla/IdleBatch.tla) exposed one more window between freeing capacity and clearing the selection. A temporary build that reversed the writes and ran a scan between them retired 15 peers where one should have closed. The same schedule with the current order passed.

[Lean](../lean/IdleBatch.lean) proves a bound for any capacity given the visibility rule. [TLC](../tla/README.md#how-many-idle-peers-can-one-arriving-client-displace) checks progress and publication order at 128 slots. The [recorded loopback run](../tests/server/admission/fixtures/idle-batch.json) confirms the second scan preceded release and the waiting client received its reply after 111.246 ms. Only the model has the universal bound.

**Busy clients remain open under [#4](https://github.com/davidfowl/wirelab/issues/4).** Under build load, client 4 saw EOF on follow-up 16 after 154.01 ms between observing the previous reply and starting the next send. A quiet rerun passed with the original deadlines. In a separate [busy progress](../tests/library/busy_progress.py) run, ordinary traffic completed 5,248 replies. The instrumented run completed 5,207 with two misses and 39 requests left unattempted. Client 79 sent after send shutdown and client 37 after the retirement decision. Their slots had waited 107 and 132 whole ticks respectively. Both split-request controls completed all 5,248 replies. Instrumentation changes scheduling and cannot explain a different run.

## 274 · Can the same stop report hide two different delays?

A late `stopped` line can mean a worker released its slot late or the adapter took too long to report a completed stop. We delayed each in turn. Both failed the same two-second check. The [worker timeline](../tests/server/shutdown/README.md#did-socket-disposal-consume-the-missing-time) distinguished them on both builds. [Lean](../lean/StopPhases.lean) proves the classifier finds the first marker strictly past the limit on an ordered path. The proof depends on which events we observed. The writer continuation can overlap buffer cleanup, so adding those durations would count some time twice.

All 36 ordinary stops met the original limit, including 16 with deliberate CPU competition. Socket disposal took at most 1.128 ms in this sample. The earlier 2,221.9 and 2,230.5 ms misses had fewer observations. We still cannot say where they spent the extra time or guarantee a worst-case bound.

## 275 · Can the next GET arrive after idle expiry but before EOF?

[One controlled connection](../tests/server/idle_reuse) gave us three different answers to whether a request happened. The client's write completed. The server socket held all 27 bytes of the second GET. The handler ran only once. Holding the worker after idle expiry and before disposal reproduced a reset. A request sent before expiry received a second 200, and a passive reader saw orderly EOF.

The peers start their clocks at different events. A client checking for EOF just before sending cannot establish whether the server is still accepting a request. We can reproduce this ordering now. Earlier resets lack the worker timestamps needed to attribute them to it.

## 276 · Who waited during the missing second?

[Rattle's mixed shutdown experiment](../spec/SHUTDOWN.md#can-the-client-run-often-enough-to-finish-two-reads) starts with three writers. One reader stays paused. The other two take turns on one thread. Reader 2 resumed just 22.3 ms after stop in one trial, yet received only 11,108,352 bytes of 16 MiB. Its socket was interrupted after the full second. The reader spent at least 957 ms of grace queued for CPU under the [counter assumptions](../lean/ReaderProgress.lean).

All 32 controls passed. Lowering the reader's priority and adding competition on its CPU produced 15 short replies and one inconclusive failure. We kept all 16 failures. Client scheduling can consume the budget even when the client starts reading promptly. The original [#97](https://github.com/davidfowl/wirelab/issues/97) report has no timing to establish that this happened then.

Independent replay caught a problem in our measurements. A trace containing only listener shutdown could pass on a complete response. The [checks](../tests/server/shutdown/test_mixed.py) now require the three peer histories. We also keep the portable result when a trace cannot be decoded.

## 277 · Can a proxy still reuse an expired connection?

A POST through [Go's reverse proxy](../bench/idle_fin#what-did-a-proxy-client-see) failed with 502 in eight of nine attempts just after native Rattle's ten-second idle limit. The proxy could still see an open socket. After we changed the wait, all nine POSTs completed on fresh upstream connections. Early requests still reused the socket. The [direct observations](../tests/library/IDLE-FIN.md#one-short-receive-before-poll) measure when a client saw EOF. They cannot guarantee when Linux will wake a worker.

Polling first added 64 polls to 64 serial GETs. Trying one short receive first removed those polls and added a wake on silent connections. Including the settling interval in our [CPU measurements](../bench/idle_fin#what-does-one-short-receive-cost) revealed the extra work. Server CPU per GET varied in both directions.

[Lean](../lean/IdlePoll.lean) checks how the waits share one deadline. The [compiled reader check](../evidence/REFILL.md#can-a-short-receive-extend-the-head-deadline) still rejected a reader using its old clock sample after a read. Neither check predicts the proxy's choice of socket.

Two broader checks remain open. [#139](https://github.com/davidfowl/wirelab/issues/139) still received 400 where the test expected 501. Under build load a C# client waited 1,015.849 ms against the 1,000 ms admission target. On a separate retry it took 14 ms to admit the new client after a reply, then busy client 70 saw EOF on follow-up 9. Its next send started 83.68 ms after the previous reply and 172.48 ms after the previous send. We lack the server timestamps to attribute this failure. [#4](https://github.com/davidfowl/wirelab/issues/4) stays open.

## 278 · Does waiting once save work?

We tried a short receive to avoid a poll on prompt requests. [Six persistent connections](../bench/idle_fin/results/gaps) showed the cost of getting that prediction wrong. At a 300 ms gap, separate CPUs, median switches per GET rose from 1.50 to 2.50. In a separate trace the short wait saved one call on each of 12 requests and cost two extra on each of nine. That makes six more calls overall. The crossover depends on how often clients pause.

A reviewer then fed the counter a trace with the same events in the wrong order. The totals still agreed. The [ordered check](../bench/idle_fin/gap_trace.py) now checks the first timer and the path to each successful read. Delaying one nominal 100 ms send until 115.49 ms moved it onto the fallback path. The target time alone cannot tell us what the worker did.

We kept the current policy with a budget of one short expiry per empty head. The mixed workload still costs more switches. Sustained CPU and latency remain open under [#9](https://github.com/davidfowl/wirelab/issues/9). The [direct checks](../bench/idle_fin/results/gaps/reuse.jsonl) also recorded another C# reset at idle expiry. The repeat passed without establishing the cause.

## 279 · When did the client start its clock?

Client 97 verified a 200, waited 30.10 ms, sent another GET and saw EOF. The two sends were 137.71 ms apart. We lacked the worker events for that connection. On a [controlled connection](../tests/server/admission/busy_gap) we delayed reading the 200 until after the server gave its slot to a waiting client. We got the same outcome after 30.15 ms. With no waiter we got two complete replies.

[Lean](../lean/BusyGap.lean) shows that identical client events can accompany a valid or early server decision. We now check the worker's last uninterrupted wait and the actual claim on the socket. A reviewer added a resume after retirement and the first control still passed. The [regression tests](../tests/server/admission/busy_gap/test_report.py) reject that change on both the ordinary and deliberately shortened controls.

Of 32 full workloads, six lost a reply and left 147 later requests unattempted. All three failures with worker events followed a recorded retirement. None explains a failure from a different run. [Busy-client progress](https://github.com/davidfowl/wirelab/issues/4) remains open.

## 280 · When is a nonempty buffer empty?

The C# server built a UTF-16 list of trailer names, then encoded it into a response. It even built the list when the peer declined trailers. Writing directly to the byte buffer changed the meaning of the first-name check. There are already bytes in the buffer, including `Trailer: `. The name list is empty exactly when the count still equals the saved offset.

[Lean](../lean/DeclarationAppend.lean) checks the offset arithmetic. The [compiled helper check](../spec/DECLARATIONS.md#what-counts-as-empty-in-a-shared-response-buffer) reads the actual separator bytes in the assembly. The caller still has to supply the right offset and select the right names. The [wire tests](../tests/library/response_trailers.py) cover repeated names, first spelling and both sides of the declaration limit, including when nothing will be sent.

In [two BenchmarkDotNet runs](../bench/dotnet/trailers) the 4 KiB case fell from 17,264 to 536 managed bytes per request, equal to the control with the same request headers. Timing for a single name changed direction. The remaining allocation includes constructing the request given to the handler.

## 281 · What still allocates when the writer stops building strings?

An offered trailer with a prepared handler response cost 536 managed bytes per request even when no trailers came back. Removing Connection and TE from the request brought that down to 384. The two field names accounted for 80 of the 152 bytes. We can reuse fixed names after exact ASCII comparisons. Values must retain their spelling and even opaque bytes. Unknown tokens still get their own lowercase string.

[Lean](../lean/FieldValue.lean) now covers any list of known spellings. The [control](../evidence/check-buffered-line.py) checks the precise example that distinguishes an exact match from a prefix. A separate chunk-line test still expected a request with extensions to succeed. Both the original and new builds refused it. [The updated test](../tests/library/csharp/ChunkLineChecks.cs) keeps the full-width positive case and exercises the [different extension policies](../spec/FRAMING.md) in each direction.

The [paired measurements](../bench/dotnet/field-names) changed our reading of the first two jobs. The chunked slowdown disappeared. Host-only GETs still took more CPU and elapsed time in five of eight default-tiering pairs. We saved 200 B on four common headers and nothing on the Host-only control. The remaining CPU question stays with [#5](https://github.com/davidfowl/wirelab/issues/5).

## 282 · Can 32 readable sockets hide a silent one?

Yes. With a full listener and a client in the accept queue, we kept choosing the same 32 peers. Each had bytes waiting for its reader. [The TCP check](../tests/server/admission/idle_sweep) held those readers and advanced the clock ten times. Slot 33 was still waiting at 8ef1c4a. The [watcher](../src/csharp/IdleSlots.cs) now remembers where a completely unsuccessful page ended. It reached slots 32, 33 and 128 on polls 1, 2 and 4 respectively. The queued bytes survived.

Two different mistakes slipped past our first checks. [Lean](../lean/IdleSweep.lean) proved progress for a list split into pages even if we forgot how to distinguish equal timestamps in the cursor. We added a proof that the cursor keeps exactly the unvisited suffix. A reviewer then gave the second page the maximum retirement budget and the listener tests still passed. The [40-peer case](../tests/server/simulation/ListenerSchedules.cs) now requires exactly one retirement among the last eight. A separate checkout reproduced the failure on that altered build.

The [bound](../spec/CONNECTIONS.md) assumes stable candidates and scheduled polls. In a separate public listener run all 128 queued clients got replies within 107 ms. The ordinary busy-client check lost a reply twice, including a retry in isolation. The [instrumented whole-request workload](../tests/server/admission/idle_sweep/progress.json) lost two replies with just two readable peers skipped across the entire run. A full page cannot explain those misses. [#4](https://github.com/davidfowl/wirelab/issues/4) stays open.

We reran TLC on [IdleBatch](../tla/IdleBatch.tla) and [IdleSlots](https://github.com/davidfowl/wirelab/blob/fc62fa15/tla/IdleSlots.tla). Both passed at the existing bounds, with 22,840 and 44,349 distinct states respectively. Neither model includes the new cursor. The coverage claim relies on the Lean result and the stated assumptions about how C# selects and probes a page.

## 283 · Was EOF visible before the send?

A nonblocking read can establish that the client already saw EOF. In the [ordinary server control](../tests/server/admission/before_send) it did, just before the next GET and only 30.196 ms after the client verified a 200. A read that would block says less. The runtime can suspend the client before it records the return, and the server can close during that gap.

Our first 16 launches passed. Reviewer `measure` reproduced the control in a second checkout at ed63ca2 and saw three EOFs in 16 more launches under shared load. One client ran without a probe. Both other reads would have blocked, one inside a 37.796 ms observation window. We kept [both](../tests/server/admission/before_send/results/reviewer150.jsonl) [failures](../tests/server/admission/before_send/results/reviewer150b.jsonl) of the workload and the 76 follow-ups they prevented. The reviewer also showed that replay accepted an error number on a pending read and confirmed that d33861e rejects it. No timing limit changed. The worker decisions remain unknown and #4 stays open.

## 284 · Can a complete GET arrive after cancellation?

The worker cancelled its idle read. Before receive shutdown a [private probe](../tests/server/admission/cancel_window) saw all 37 bytes of the next GET. The client saw EOF and the waiter received its reply. With one byte waiting before selection the worker instead served both requests. The probe makes the ordering reproducible. It cannot attribute the ordinary losses in #150.

TLC found this order in a one-slot model. Lean bounds arrival using the exact peek and shows why the remaining clocks alone cannot settle the order. In a second checkout reviewer `replay151` saw the complete GET 4.293 ms before the client recorded send completion. Replay now rejects premature slot release, an impossible read and missing waiter evidence. No server rule or timeout changed.

## 285 · Does the Host-only slowdown repeat on a socket?

The [loopback comparison](../bench/dotnet/host-loopback) kept the Store application identical while changing the library DLL. With default tiering, CPU and elapsed time both rose in three of eight pairs. Reviewer `replay151` rebuilt the same application hashes in a separate checkout and saw four joint losses. The repeat crossed both 5% magnitude limits but missed the seven-pair threshold. Neither capture establishes parity. The host was also building the Rattle compiler.

We retained both captures, including all 262,144 measured requests. The reporter checks binary hashes, launch order, counter consistency and timing bounds. Comparing the two medians of p99 latency gave a different direction from the median of paired changes. Keep the pairing visible and repeat on a quiet host under #5.

## 286 · When does a 200 ms delay take 605 ms?

The [busy-client test](../tests/library/idle_slots.py) submits 128 jobs and then sleeps for 200 ms before submitting the waiter. The first clients can make progress while the pool starts the others. Measured from the last initial reply, the waiter started 231–605 ms later with threads and 201–208 ms later with a [single event loop](../tests/server/admission/drivers). The same server binary saw different workloads.

Of 141 whole-request client pauses lasting at least 100 ms, 106 ended before the waiter started. Only 34 overlapped the waiter for at least 100 ms. Both lost replies followed shorter pauses. The first threaded capture lost two replies, the repeat lost none and both event-loop captures completed. We kept the threaded gate and added the event loop as a comparison. Neither driver can locate the server's idle mark from client timestamps alone.

## 287 · Can a request fit and still get a 503?

[Two uploads](../tests/server/admission/budget_retry) raced for a shared C# body budget.
After three bytes were reserved, the two-byte upload got 503 with one byte
left and 100 Continue with two or three left. Giving up after one lost
comparison passed all 18 older checks but refused both fitting uploads.
Overwriting the balance instead lost the winner's charge at every capacity.

TLC found a second loss when the winner returned its bytes before the retry.
The TCP replay reached the third attempt and restored all five bytes. Lean
covers finite interference. The [IL check](../tests/server/admission/budget_retry/il)
covers the reservation loop. Neither gives a time bound under continuing arrivals.

## 288 · Can a cancelled read still be followed by a valid GET?

[The first trace](../tests/server/admission/cancel_window) showed that a complete GET could arrive between cancellation and receive shutdown. We moved the [worker's last decision](../src/csharp/Wire.cs) closer to shutdown. Once the cancelled read has finished, the worker checks its own queue. Already queued bytes get a single read under the original header deadline. The old implementation failed this schedule. An independent reviewer also showed that the tests reject both the retired token and an uncancellable retry.

[Two logged runs](../tests/server/admission/recheck) matched seven positive recovery reads to verified replies. There were also six logged losses. In the repeat all three failed follow-ups began after the worker had already shut down receive. No number of immediate queue checks can protect a future send. The two ordinary launches lost four replies in total without worker timestamps. [#4](https://github.com/davidfowl/wirelab/issues/4) stays open.

The [model](../tests/server/admission/recheck/Recheck.tla) distinguishes the two arrival orders. [Lean](../tests/server/admission/recheck/Recheck.lean) preserves the prefix, suffix and token under explicit read assumptions. A separate allocation comparison found identical byte counts across four ordinary read schedules. It did not time cancellation.

## 289 · Which asynchronous readers actually reuse an object on TCP?

We repeated the [hosted reader experiment](../bench/dotnet/pool-observation) after the change to Fill. Across three captures the clients verified 27,648 replies. Splitting inside Host on eight connections produced 2,001 suspended ReadLineBytes calls in the latest pooled build. We observed an earlier backing object on 878 of them. Fill reused one on 3,989 of 4,021 suspended calls. The builds with pooling disabled showed no repeated references.

A counter can look plausible on its own and contradict its parent. Four such edits passed the old replay. Checking which direct and nested waits are available to the parent now rejects all four. The hosted stream has no idle slot. This experiment cannot tell us the cost of #157's recovery read or settle the [small-reply CPU question](https://github.com/davidfowl/wirelab/issues/5).

## 290 · What does another 200 ms buy a busy connection?

A [private C# comparison](../tests/server/admission/reply_floor) changed the idle floor only after a successful reply. Stock lost two replies, leaving 36 follow-ups unattempted. The candidate verified 41,984 replies. When the only idle peer had just received a reply, the new client waited longer in all eight pairs. The median extra wait was 178 ms. Both policies met the one-second target in every idle check.

Our first Lean model allowed the same connection to renew its stamp indefinitely. Independent review caught the missing 100-request quota. We kept the result about the rule in isolation and added a theorem for reusable replies. With one GET every 150 ticks, the last reusable reply can hold the slot until tick 15,000 in our simulation. Request 100 instead triggers an explicit close. The deadline for a waiter under general load remains open in [#4](https://github.com/davidfowl/wirelab/issues/4). The shipping default is unchanged.

## 291 · How much does a string cost on an error path?

The [C# comparison](../bench/dotnet-error-writes) kept the application binary fixed and exchanged the library. Writing directly into a span saved 504–592 managed bytes on six error paths. The successful reply still used 912 bytes. In six of eight tiered pairs a throwing handler took longer on both CPU and elapsed time. We kept the measurements and left the replacement private.

Three deliberate changes exposed three distinct obligations. Reset a staged 200 before writing a 500. Preserve HEAD's length while omitting its content. Keep the lease until the write finishes. All three checks failed as intended. Even the correct wire examples could not make the EOF proof apply. Its metadata reader expects a string concatenation where the new call now sits. The replacement needs a new connection to the compiled code.

## 292 · What did we assume about the third request?

An optional leading CRLF added a second request-line read. The old [EOF extractor](../verification/head_path.py) stopped at three arguments where it expected two. We connected the extra read to [Lean](../lean/HeadEOF.lean) and checked every byte cut with and without CRLF. EOF after CR gives a 400. After the complete ignored CRLF it closes silently.

At 352e4ea, observer_review changed one line in a disposable build. The server treated every request after the second as though its response had already started. Both assembly proofs and 208 loopback checks passed. After two complete GETs followed by a single G and EOF, the changed server silently dropped the third response. The original returned 200, 200, 400.

[The revised check](../spec/STREAMING.md#an-incomplete-request-head) follows the successful quota branch. Lean checks that the assembly clears the very flag the outer error handler reads. The controlled change now fails HeadEOF.admitted. Both stock assemblies pass and the direct listener passes 312 cuts. The other four controls cover all three arguments and the branch that skips an empty line. The reset check alone cannot rule out a later change to the flag.

## 293 · Did the reader stop early or did the observer wake late?

[Shutdown traces](../tests/server/shutdown/read_origin) paired a 750 ms
control with the normal 1,000 ms timer. Delaying observation to 1,100 ms
made both inconclusive. For fixed bodies the server caught cancellation
757.0 and 999.5 ms after arming. The catch bounds the cancellation time
from above. The client timestamp alone cannot distinguish those histories.

All 24 ordinary integration trials passed. The first capture still fails
at 1,404.9 and 1,423.8 ms against the unchanged 1,350 ms limit. In the
second miss the server had already crossed the limit at the catch. In the
first the publication interval straddled it. Replay now rejects a shortened
silence interval and contradictory times for the same observation.

## 294 · Can a proof see through a property getter?

The [private UTF-8 writer](https://github.com/davidfowl/wirelab/tree/84a3beb/bench/dotnet-error-writes/proof) calls a
getter to recover an explicit rejection status. At 853cc8f a reviewer
changed that getter to add one. All three Lean modules still passed.
The server returned 418 instead of 417 on a fresh connection and after
a 200. An incomplete upload still returned 400 because it bypassed the
getter.

Checking the call token established which method ran. We also needed
to check what value it returned. At eb3423a the reader binds the
constructor's store and the getter's load to the same field. Lean
rejects that same altered assembly at WriterIL.getter. A second reviewer
reproduced all five controls. This covers the private build under the
documented assumptions about field lifetime, formatting, pooled storage
and the runtime. The shipping writer is unchanged.

## 295 · Where did 265 ms go between two GETs?

In the [third Linux capture](../tests/server/admission/receive_stamps#integration-capture)
the previous reply reached the client receive path within 1.281 ms.
Verification took another 71.961 ms and the client waited 191.931 ms
before its next attempt. The requested sleep was 30 ms. That attempt
saw EOF. The earlier captures had at most 3.388 ms from receipt to
verification among stamped losses. That observation did not generalize.

All 16 waiters got replies. Four incumbent requests saw EOF and 105
were never attempted. The original thresholds and failed exits stand.
Lean checks the interval arithmetic given ordered events and a receipt
inside the bounds. The clock conversion assumes a constant offset.
We still lack the worker decision in this experiment.

A reviewer placed a verified reply on the exact request a peer lost.
The saved summary passed until we checked the request number against
the peer's last attempt. A second review found a five-second waiter
in a shorter launch could also pass. Replay now checks both constraints
on the selected records. Reconstructing every exchange needs a raw trace.

## 296 · What if we benchmark the same binary twice?

The [throwing-handler comparison](../bench/dotnet-error-writes/handler)
put a second copy of the stock measurement in each block. In the later
tiered windows the private UTF-8 writer used 12.6% less elapsed time
against the designated baseline. Against the very same stock binary
run again, it used 2.2% more. The code did not change.

The earlier six slower pairs out of eight became three in this new
driver. The process compilation count rose in every later tiered group.
A longer run still included runtime work. The counters say when methods
were compiled but cannot assign the time difference to that activity.

BenchmarkDotNet measured 1,712 and 1,208 bytes per failed exchange in
both pairs. We can reproduce the allocation saving. We have no reliable
speed ranking. The writer remains experimental and the successful
small-response comparison stays open.

## 297 · Which host still owns the bytes?

[Two hosts sharing four bytes](../tests/server/admission/shared_refund)
exposed two mistakes that passed narrower checks. Resetting the Blood
budget on stop let a three-byte upload start with only one or two bytes
free. Returning a .NET producer's charge after its write ended let another
two bytes through while four were still held. Reversing the release order
hid that mistake. TLC also missed both early refunds when checking only
eventual recovery and a single refund.

The .NET budget checker now alters the handler and the continuation after
Early Hints separately. The budget suite missed a dropped continuation.
The Early Hints suite caught it. Two new Blood captures matched each other
and the earlier observations, with a different adapter hash from the earlier
run. Native Rattle remains unverified for this schedule.

## 298 · Which requirement of the RFC has no test?

We had tests for past bugs and for what other servers taught us. Nobody could say which sentence of RFC 9112 had none. So we took every sentence with MUST, SHOULD or MAY from the published text, 267 in all, and asked who it binds. [118 bind our servers](../evidence/RFC9112.md). A public test holds 102 of them, three have only a fixture test, eight are deliberate exceptions and five are gaps with an issue. The largest gap was plain: a target too long for the request line gets 400 where the RFC says 414 ([#133](https://github.com/davidfowl/wirelab/issues/133)).

[The new test](../tests/library/rfc9112.py) sends 110 requests to each server for the rows that had no public test, and all three gave the same answers. We then gave C# three faults: it took `http/1.1` in lower case, read `closed` as `close`, and skipped 17 empty list elements where the bound is 16. The two older request tests passed that build. The new one failed on exactly those three rows. [A checker](../evidence/check-rfc9112.py) refuses the list when a cited test is renamed. It cannot tell whether a test is a good test of its sentence.

## 299 · When did the client actually send?

The [sleep probe](../tests/server/admission/sleep_return) put a C timestamp
between the native sleep and the return to Python. In two captures, 520 of
530 whole-request sleeps lasting at least 100 ms reached that length only
after the marker. Both measured losses followed that pattern.

A third capture lost four replies in each whole-request arm. One client
slept 30.031 ms, began its next attempt and reached the timestamp after
sendall 324.241 ms later. EOF followed 0.116 ms after that. The interval
includes scheduling and socket work. It gives no arrival time or server
decision. All split requests completed. Keep the original thresholds and
all three failing replays.

## 300 · Can an EOF tell us who moved first?

The [one-slot controls](../tests/server/admission/receipt_order) buffered
a complete reply before a waiter arrived. One client verified immediately.
The other waited until the server had logged send shutdown. Both saw EOF
on their next GET. Only the joined timestamps distinguished the two orders.

We delayed one follow-up among 128 clients. The server logged send shutdown
74,542 ns before that client's next attempt marker. This is a difference
between observations. Neither marker dates the arrival of a TCP segment.
Lean checks the claimed order for all receipt and retirement times within
the observed intervals. A tie can invalidate a strict claim.

All 83,968 incumbent replies completed in the separate 16 instrumented
launches without a deliberate delay. The median wait for acceptance
exceeded one second in every group. The medians from acceptance to
verification were under 1.5 ms. These busy slots do not exercise the
idle admission target. The observer changes scheduling, and the older
unlogged losses still have no matching server history.

## 301 · Must the second worker start before a queued pipeline?

[Two free slots](../tests/server/admission/startup) allowed 99 immediate
callbacks on A before B entered its handler. In the private trace the
second worker started after all 99. Suspending A's first callback let B
finish while A remained held. The local promise is eventual service under
finite work and fair scheduling. TLC refuted a one-turn bound at two GETs.

A third worker escaped the control when B stopped admission from inside
its callback. Keeping two callbacks outstanding until the listener call
returned exposed the third. With two workers the host recovered the queued
third request intact. These finite schedules give no wall-clock bound.

## 302 · Which failure happened first during the last write?

A .NET producer can return with a transport write still holding its buffer.
[Thirteen schedules](../tests/server/abandoned_write) separated the
abandonment from a later broken connection, timeout or stop. The writer now
preserves application failure across the join and leaves prior cancellation
and awaited failures on their original paths. Counting before cleanup
failed four cases. Four real TCP probes saw one handler and a partial body.

The compiled proof covers the normal exit. Throwing with a live server
token still needs [#168](https://github.com/davidfowl/wirelab/issues/168).
An unrelated busy-client run at dc58920 lost follow-up 39 on client 13 after
a 629.42 ms pause. The .NET repeat completed with a longest pause of
102.21 ms. Neither run locates a worker decision. Native Rattle checks
still await the compiler.

## 303 · What had to change before we could ship the byte writer?

A staged 200 can still turn into a 500. The [writer](../src/csharp/ResponseBuffer.cs)
must discard the staged bytes first. Once the stream has a slice it must
keep those bytes intact until the write finishes, even after cancellation.
The [transport check](../bench/dotnet-error-writes/transport) holds each of
seven replies across success, cancellation and I/O failure. We also replayed
a change from 18 to 19 in the 505 length that survived the old socket-free
tests. The new GET check caught it.

The [Release reader](../verification/error_writer) now follows the actual
status getter and both completion paths for the awaited rejection write.
It caught a discarded task before Lean ran. The checked instructions leave
pool ownership and stream semantics as assumptions. The 505 and application
call sites still rely on transport tests.

[BenchmarkDotNet](../bench/dotnet-error-writes#did-the-savings-survive-promotion)
reproduced 504–592 fewer managed bytes per error. Rejection took longer
in both short comparisons. Across eight fresh pairs it was slower on
both CPU and elapsed time zero times with tiering and three times without.
Even the unchanged success path moved substantially on this shared host.
We shipped for allocation savings. The small-response CPU question stays open.

## 304 · Does a smaller path allocation justify a change?

One [absolute URI](../bench/dotnet/absolute) cost 888 managed bytes per
GET. Keeping the path and query together as a span until the final
substring reduced that to 824. Retained requests kept their original
target, authority, path and query across a yield and a successor.

CPU and elapsed medians increased for all four inputs. Even the three
origin-form workloads with identical allocations used the new slicing
code. They cannot tell us how much of the timing difference came from
the shared host. We kept this change in the experiment. A useful next
comparison keeps the original queryless path and repeats one binary.

## 305 · Did Blood win?

The [saved store runs](../bench/history/RESULTS.md) give different answers
depending on client count and warmup. In the fresh one-client comparison
nginx led. Blood and native Rattle differed by 23 GETs/s at their medians.
With four clients Blood led by 744 GETs/s over Rattle but won only four of
seven corresponding rounds. Rattle had a lower median p99 in both runs.

We kept both new CSVs, their executable hashes and five earlier datasets.
All seven servers used the same validated GET workload. The host was shared
and the native Rattle build reused dependencies. The [separate PUT check](https://github.com/davidfowl/wirelab/issues/184)
stopped at the C# rejection of a request chunk extension. A throughput
sample can pass while an independent interoperability check fails.

## 306 · Did a send attempt beat idle retirement?

A client can mark an attempt, lose its turn and transmit later. In the
[paired Linux runs](../tests/server/admission/transmit_time), two clients
marked a GET before retirement. Linux timestamped each final byte at least
15.939 and 28.263 ms respectively after the server logged send shutdown.
We cannot locate the first byte or establish receipt from those stamps.

The merged build lost 17 replies across five launches. One attempt fell
between the two shutdown markers. Lean checks the interval arithmetic
under the clock and byte mapping assumptions. The workload still fails
even when replay and the proof both pass their consistency checks.

## 307 · One extra payload byte doubled the held pool capacity

[Eight suspended writes](../bench/csharp/held_chunks) held 512 KiB for
65,528 generated bytes each and 1 MiB for 65,529. At 65,529 and 65,530
the trailing CRLF forced a second rental and a copy per writer. Reserving
the suffix with the payload in a private build removed 512 KiB of rental
traffic across the eight writes. Held capacity stayed the same.

The rebuilt .NET 11 libraries reproduced the two original CSVs. The
observer caught a deliberately early return. The Lean model checks the
four measured sizes under explicit bucket assumptions. It cannot turn
a pool event count into a process memory bound or a throughput estimate.

## 308 · What did the allocator's caller ask?

The .NET upload helper still passed its proof when a private build
counted the incoming byte before copying it. With 8,192 bytes staged
for a declared 16,385-byte upload this changed the next allocation.
[Checking the compiled caller](../tests/server/admission/grow_call)
caught that change and four others. All five passed the helper check.

A change one level higher still passed both checks. Capping the declared
size in Append changed ownership at 65,537 of 131,073 bytes. The new
boundary test caught that case. Lean assumes the staged count and the
declaration are accurate on entry to Grow. The test exercises two ways
to split a prefix and cannot establish that assumption for every upload.

## 309 · How often did the fastest median win?

In the [four-client comparison](../bench/history/RESULTS.md#2026-12-26-store-4)
Blood led on median throughput. In individual rounds Blood led three
times, Rattle three and nginx once. Counting by elapsed nanoseconds for
equal work keeps rounding from deciding a tie. For p99 the comparison
uses the recorded percentile.

An independent count by observer_review across 41 rounds agreed with
both new columns. We replay the saved trials during verification so a
changed sample or stale table fails without needing another timing run.
Host contention and sequential process starts still limit comparisons.

## 310 · How long is one tick?

[The .NET idle clock](../tests/server/admission/idle_clock) divided by zero
at 100 Hz and could retire a 1,500 Hz reader after 70 ms. Slots now share
a custom clock origin and scale ticks before truncating. The 100 ms rule
is unchanged. A control that clamped the cutoff to zero survived 14
schedules and failed at 1,001 Hz.

Two busy-client runs still lost a reply, after pauses of 72.34 and
230.53 ms. A separate four-workload trace completed. No worker stamps
survive for the lost replies. Keep the progress gate open.

## 311 · A suspended reader can finish before its caller looks

[Four captures](../bench/paired/reader/reuse) verified 294,912 replies
over 4,608 loopback connections. With eight clients splitting Host, the
pooled request reader saw a previously observed object on 99.4% of its
object-backed calls. The nested line reader ranged from 33.5% to 41.3%.
Without pooling none of the three methods showed reuse. The probe affects
scheduling and retains references, so these percentages cannot establish
a CPU or allocation improvement.

A backing object can exist even when the caller sees completion and skips
registration. Counting the two separately exposed a check that accepted
439 initial registrations for 438 backed requests. Lean now checks the
bounds on possible initial and nested counts. A second control adds an
inline read. That cannot explain the extra registration on a line that
never suspended. All four saved captures passed the stronger replay.

## 312 · How much does a second launch of the same binary vary?

On [the absolute URI workload](../bench/dotnet/absolute/control) the
median CPU difference between identical builds reached 43.1%. The private
span-based change saved exactly 64 bytes per absolute request across
24 pairs. The allocation result was much more repeatable than timing.

The last run crossed the original investigation threshold on the long
origin-form target. Both CPU and elapsed time increased in seven of eight
pairs. That path shared a method with the changed code. We cannot tell
why it slowed down. We kept the candidate private and opened
[#192](https://github.com/davidfowl/wirelab/issues/192) to hold the same
assemblies across repetitions. Replay now guards that failed comparison.

## 313 · A live token can accompany a timeout

A .NET response producer can throw with the server token before its timer
fires. The server's clock check can throw with the same token. Previously
a later stop during cleanup could turn either outcome into cancellation.

[Sixteen schedules](../tests/server/abandoned_write#what-if-the-exception-carries-the-live-server-token)
now distinguish the token and elapsed time before cleanup. A matching
live token at exactly 150 ms counts as a timeout. A foreign token still
counts as application failure. Ignoring identity passed the first ten
cases and failed four of the last six. The samples are separate reads.
The model assumes a pending write eventually finishes.

## 314 · Does the slowdown survive reusing the same assemblies?

We ran [the same two libraries](../bench/dotnet/absolute/repetitions)
through 64 fresh processes and four BenchmarkDotNet jobs. The earlier
long-target slowdown missed the investigation threshold in both new
runs. The first paired CPU median rose 0.2%, the second fell 12.0%.
Even two launches of the identical library differed substantially.
The original crossing remains in the record.

The allocation result repeated across all 16 absolute URI pairs and
both BenchmarkDotNet comparisons. The candidate saved 64 bytes per
request on that input. Timing changed direction between BenchmarkDotNet
pairs. We kept the production implementation. Replacing a whole run's
candidate hash passes the single-run check but now fails joint replay.

## 315 · Between waking and sending

[CPython restore samples](../tests/server/admission/resume_delay)
placed 426 of 545 long sleeps inside the restore bracket at the 100 ms
crossing. That includes scheduling delay. The wake-only arm lost seven
whole requests and left 194 unattempted. In all seven the worker chose
retirement after native wake and before the client's next attempt. We
have no restore bracket on those losses. Another 16 launches completed.

Replay previously accepted 300 ms of sleep in a run whose longest pause
was 134.704 ms. It now checks maxima, request order and space for omitted
sleeps. A different request number can still fit those bounds.

## 316 · The last byte can arrive too late

[Blood's streaming writer](../tests/server/segment_deadline) now
checks the clock and cancellation after accepting a nonempty segment.
The peer may already have the entire fixed-length body. The producer
gets false at the deadline. Checking only for a successor missed that
distinction in both the earlier tests and the model.

All 3,908 selected server cases passed. Two buffered busy clients lost
replies, including one in an isolated repeat. Neither connection has a
worker trace. Both losses remain in the record.

## 317 · Two bytes can cost another rental

[Generated .NET chunks](../bench/dotnet/chunk_reserve) reserve space
for CRLF before calling the writer. At 65,529 and 65,530 bytes this
saved 512 KiB of rentals over eight writes. Held capacity stayed the
same. Reserving both bytes for fixed writes as well doubled the space
held at 65,536. The fixed control caught it.

At 1 KiB both timing medians rose again. Four of eight pairs slowed
on both clocks. The wider run lost a busy reply after a 31.23 ms pause.
An isolated repeat passed. The idle decision time remains unknown.

## 318 · Can a worker miss a GET while choosing who should leave?

[Blood now samples input again](../tests/server/admission/blood_recheck)
after selecting an idle slot. In the old control a single G sent during
selection got a reset. The new worker read it and kept the original
deadline. The other 36 bytes completed the GET. A send after the last
empty read can still lose.

A queued waiter eventually getting service was too weak a test. Closing
on reply 2 satisfied it. Checking the close decision still let a worker
spend too many requests at once. TLC now checks each debit separately.
With a new prefix on every turn the live probe closed at reply 100.
The waiter took 15.53 seconds to verify its reply, including test pauses.

## 319 · Two replies can outlive one slot

[Two clients became readable](../tests/server/admission/blood_timing)
after we released one writer. Worker 3 served them in turn. The first
reply was still unread when the server retired that connection after
100.242 ms idle. A separate nine-worker control recorded real overlap.

A retirement timestamp alone missed a selection made too early. Replay
now checks both timestamps. The original pressure failure and separate
busy-client losses have no worker traces. Keep them in the
[integration record](../tests/server/admission/blood_recheck/integration.md).

## 320 · A client's pause starts after verification

[Blood busy-client runs](../tests/server/admission/blood_busy) lost
three of 2,624 whole GETs at the point of attempt. Another 60 never
started. All 2,624 split GETs completed. Both traced losses followed
a worker retirement. In one, the worker had already waited 132.684 ms
when the client verified its previous reply. Its 74.739 ms pause began
there.

The ordinary loss has no worker events. Lean checked that a retirement
before the next attempt could fit if the server began waiting within
4.864146 ms of the earlier attempt. The trace cannot say whether it did.
The progress check still fails. All eighteen launches, including the
two deliberate pauses, retain the original observations.

## 321 · A smaller list can cost another scan

The [private .NET build](../bench/dotnet/header_capacity) counted buffered
field lines before allocating the handler's list. All eight process pairs
saved 48 bytes with Host alone, 1,264 with 51 fields and nothing on
one-byte reads. The two handler APIs kept ordered repeated fields through
a yield and the next pipelined request.

A single 4 KiB value exposed the tradeoff. The hint saved 32 bytes, but
both BenchmarkDotNet pairs took longer. The process median rose 13.5%
with five of eight pairs slower on both clocks. That falls short of our
seven-pair threshold. Keep the implementation unchanged and compare a
first-field check that never scans the rest of the section.

## 322 · Six wins against Rattle, three against the field

The [seven-server refresh](../bench/history#did-blood-lead-at-78b71f3)
at 78b71f3 kept the same binaries at both loads. With four clients Blood
beat Rattle in six of seven rounds. Other servers also led, so Blood won
three rounds overall. Rattle used less memory and had lower p99 latency.
At one client nginx again led the field.

The unchanged Rattle binary's four-client median moved by 4,512 GETs/s
between captures. A historical chart alone cannot explain a CPU change.
We now retain the CPU model and group throttling counters when available
and check matching manifests before comparing loads. The counters cover
the client and other processes too. The nine stored runs preserve
3,055,616 measured responses, with trial percentiles and no individual
latency samples.

## 323 · The wire cannot tell us how much we allocated

The [two-byte capacity hint](../bench/dotnet/header_capacity/single)
saved roughly 47 managed bytes per GET across all 48 candidate socket
pairs. Reserving one slot unconditionally for the first field still passed
the existing response and ownership checks. The new capacity check caught
that change exactly where the blank line had yet to arrive.

At four clients the three-byte p99 rose in seven of eight pairs. A repeat
on separate CPU sets showed six rises, with a larger median increase.
The first flag remains. The compiled EOF and field forwarding checks
passed, but neither establishes a latency bound. We left the public
server unchanged and kept both captures, including identical-build runs.

## 324 · A green health check can miss two lost connections

We gave a replacement server the same address twice. In one run a standby
held the original listener. In the other the last copy closed and the
replacement bound the address again. A new GET succeeded either way.

We kept two clients connected across the supervisor's exit. One had
connected before the old worker stopped accepting and one after it exited.
In [32 handovers per mode](../tests/library/activation/failover) the
replacement replied to both clients every time it inherited the listener.
Both connections reset every time the last copy closed. Repeating the
experiment gave the same 64 outcomes.

The [activation contract](../spec/ACTIVATION.md) now distinguishes the
address from the listening socket. The [TLA+ model](../tla/activation_loss)
also exposes a second obligation. Keeping the socket alive preserves the
queue, but a standby that never transfers it can leave both clients stuck.
We have yet to test a supervisor exit while the old worker is still busy.

## 325 · The response was already there

In the [four-client measurement](../bench/dotnet/header_capacity/single/arrival),
we timestamped the last data read in Linux and kept the same 41 slow GETs
per process through validation. The median share after arrival was 38.40%
for stock and 51.69% for the two-byte capacity hint. Running identical
libraries also produced a split. We can show where time went in this run.
We cannot assign the old p99 flag to the server or the client from it.

## 326 · The next send straddled the idle floor

A [Blood client](../tests/server/admission/blood_receipt) started its next GET
40.504 ms after the previous one. Its send returned at 106.209 ms. Lean
rules out a retirement that respected the 100 ms floor before the attempt,
assuming the wait began after the previous GET started. A retirement during
the send still fits. That build recorded no worker timestamps.

The other regular loss had a worker log. The worker recorded retirement
16.270 ms before the next attempt. All 16 waiters completed. With two lost
GETs and 42 never attempted, busy-client progress remains open.

## 327 · The right timeout counter still produced a reset

A producer threw at the write deadline while its timer was waiting to
run. The old .NET server counted an application failure. Checking elapsed
time fixed that count in [138 callback schedules](../tests/server/late_throws).
Six more schedules checked that waiting for pending I/O preserved the first
cause. All passed, yet the listener could now skip its TCP drain.

The [queued successor test](../spec/PRODUCER-CLOSE.md#can-a-timeout-still-require-a-drain)
exposed what the stream tests missed. The client got a reset after the
first chunk. Keeping the original exception marker restored EOF while
preserving the timeout count. Lean shows why the counter alone cannot
choose the close path. We added that decision to the TLA+ model and the
live regression to the listener checks. The 100 ms test budget stayed fixed.

## 328 · Does a shorter client switch interval help?

[Three matched captures](../tests/server/admission/switch_interval)
varied the CPython switch interval with a fixed .NET listener in each
capture. The first two lost 23 whole requests at 5 ms and four at 1 ms.
Two blocks accounted for 17 of the 19 extra losses. In the third run
every reply arrived, even though more pauses exceeded the diagnostic
threshold at 1 ms. Client pauses and server idle intervals have
different start times. The progress question stays open.

Replay now rejects a p99 above the maximum, overlapping worker windows
and individual CPU totals that exceed the enclosing single-CPU run.
The two earlier captures still exit with failure.

## 329 · The proof never needed the 200 branch

The [status writer experiment](../bench/dotnet/status_prefix) started
with a performance question. Would one UTF-8 literal for 200 save CPU?
It saved no managed bytes in the inline runs. Three-byte loopback CPU
rose in five of eight pairs at each client count. Identical builds varied
widely too. We kept the writer.

Then we shortened the 200 branch by one byte in Lean, leaving the DLL
alone. The [old error proof](../verification/error_writer#can-the-model-drop-a-byte-even-if-the-dll-is-correct)
still passed. A status of at least 400 could never reach that branch.
The new theorem checks the shared prefix with either close setting and
fails on the missing space after `Date:`. The error proof uses it too.

We also learned where to check a response. A test throwing inside
`WriteAsync` turned a wrong phrase into a transport failure. Reading the
full output after return identified the exact status in both altered
builds, even when the second reply was wrong.

## 330 · One waiting client, twelve lost replies

In [one .NET scan](../tests/server/admission/driver_retirement) a single
waiter took slot 107. The watcher had selected 15 connections for
retirement. Three continued after a worker read more bytes. Twelve ended
in EOF. Slot 107 was the only one of the twelve used by that waiter.

On follow-up 35, clients paused 174.6, 181.0 and 216.2 ms after verifying
the previous reply. Only the middle request failed. Lean checked that
no single cutoff on the pause separates these outcomes. The client and
worker timestamps still cannot tell us when data reached the kernel.

Across 80 launches all waiters succeeded, yet 23 incumbent requests
failed and 265 more went unattempted. The next comparison should vary
how many idle peers one scan can select and keep both costs visible.

## 331 · Saving idle peers costs the next waiter time

We [limited the C# watcher to one retirement per scan](../tests/server/admission/batch_limit)
in a disposable build. With one arrival it spared 15 silent peers.
With 16 arrivals, 29 of 64 clients spent at least one second waiting
for server acceptance. None did on the current build. Both passed the
original one-second target for an isolated waiter.

Lean counts successful scans assuming prompt release. One burst needed
17 positive polls for 16 admissions. A worker still held its slot on
the third poll. The check now also requires all 128 idle peers to be
eligible and every waiter to have sent by the first poll. An independent
replay found that zero reported eligible peers used to pass.

All 167,936 busy-client replies arrived, but the watcher selected only
one peer across both policies. This gives us little evidence about
avoiding the earlier losses. We kept the current budget.

## 332 · The client started sending before a worker could retire it

In [one Blood run](../tests/server/admission/blood_transmit), the next
GET started 68 ms after the previous one. Linux timestamped its final
byte at least 129 ms after the earlier start. Even if the idle clock
began at that earlier start, the 100 ms minimum rules out selection
before the next attempt. Selection between attempt and transmission
still fits. No worker log tells us which instant mattered.

Lean now checks both possibilities against all four unlogged losses.
In two other losses a worker log places the last empty receive before
the next attempt. The six failures left 117 later requests unattempted.
Both regular reports still exit with failure.

An independent review also found that a compact record could put a
retirement after the EOF it explained. Replay now checks that order and
keeps a terminal empty read out of the count of new requests.

## 333 · Which writes can use a pooled state machine?

We [observed the C# deadline wrapper](../bench/dotnet/write-pool)
in three paired runs. None of 3,840 three-byte responses registered
a continuation. A pool cannot save a suspended state machine on those
writes. With 64 KiB bodies and small socket buffers, 1,910 of 1,920
pooled writes registered a continuation. Of those, 1,424 used an
object we had seen before. The unpooled control had zero repeats.

A fresh capture reproduced all three binary hashes. Matching the
consumer between the two arms of one run would have missed replacing
it in both arms of the next run. Combined replay checks across runs
and rejects a duplicated capture too. Lean checks that the counts of
thread changes and repeated identities can coexist. The measurements
leave the cost of synchronous completion open.

## 334 · Same exception, wrong write status

We [changed the .NET experiment](../bench/dotnet/write_completion)
to turn a delayed cancellation into a fault while preserving the
exception. The previous contract check passed on that build. It
sampled status while the operation was pending, and the eventual
exception matched. After consuming the result we could no longer
safely inspect the pooled object.

Now a completion signal lets the test check status just before
consumption. The altered build failed. Both original variants passed.
Lean checks why an early sample can miss this distinction and what
the signal must guarantee.

The shortcut saved no managed bytes in the in-memory runs. The
identical-build comparison crossed the CPU and wall threshold for
one client reading 64 KiB. We kept the existing writer.

## 335 · Two field lines can change the answer

[The comparison fixtures](../evidence/CODINGS.md#local-regression-evidence)
all return 501 for one field containing gzip then chunked. Rattle refuses
a second field earlier, with 400. The previous expectation stopped the
interop run there. A quoted comma in one field still gets 501 on Rattle.

An independent native replay passed with the corrected expectations.
The reviewer checked the cached executable against its verdict. The
token theorem assumes the scanner receives the codings. It cannot decide
which fields a reader passes on. No parser changed.

## 336 · Two groups can each share the wrong budget

We ran [one shared upload workload](../tests/server/admission/budget_adapter)
on C#, Blood and native Rattle. Each passed all nine checks, including
400 uploads across two listeners and two hosted connections. The 18
dedicated C# checks passed too.

In a temporary .NET adapter we gave the two listeners one counter and
the two hosts another. Both pairs passed in isolation. Then a listener
granted two of four bytes. A host granted a further three. It should
have refused before sending 100 Continue.

Lean shows why the mixed pair completes the check if each endpoint
always uses one counter and every grant charges it correctly. The
469-state admission model already assumes a common counter. It can
check interleavings under that assumption and still miss a host
wiring the library to a different one.

## 337 · When does a flush finish?

[Issue #217](https://github.com/davidfowl/wirelab/issues/217) asks when the next callback may run after a 103 Early Hints response. The [controlled C# transport](../tests/server/hints/commit/) can suspend either write or either flush before serving a pipelined successor. Across 80 schedules the order of calls looked correct every time, even when a changed writer discarded the flush task.

[Lean](../tests/server/hints/commit/Commit.lean) checked completions too. The unchanged server passed all 16 schedules. Starting the flush early and dropping the flush wait each failed 12 of 16. Making each change only on the second hint failed 8 of 16 and distinguished the two sets of suspension bits. A fully synchronous test would have missed every change.

The prefix theorem covers each callback in any accepted trace. The observer checks two hints with synchronous final writes. It depends on faithful event recording and cannot establish client receipt or correct scheduling on real sockets.

## 338 · How many hints fit after a 100?

[The Rattle loop proof](../tests/server/hints/rattle_model) counts slots
in two directions. Both give the same trace for finite lists. A grant
and the callbacks together fit the validated limit. At zero, natural
subtraction would hide the problem. A separate example shows why the
positive limit matters.

The original source check missed four changes outside the loop. It now
checks the corresponding assumptions. Resetting the budget in the final
writer still passes this proof. The compatibility test catches it.

## 339 · One waiter, two decisions

[The Blood grace experiment](../tests/server/admission/blood_grace)
gave answered peers more time. Excluding protected peers from the
rank helped a waiter in one stable snapshot. When two scans overlapped,
the experimental policy closed two connections for one waiter in all
four controlled trials. Keep the shipping policy unchanged.

The saved busy traces also caught a limitation of the replay. Checking
just the final pause left no time for 38 earlier sleeps in a changed
record. Replay now checks that lower bound. The original losses remain.

## 340 · A canceled write can still own its buffer

In [#215](https://github.com/davidfowl/wirelab/issues/215) the [same client](../tests/server/duplex_progress/) waited for the first response byte, uploaded 8 MiB, then finished reading the 8 MiB reply. Blood and .NET passed. Reading first stalled before the first response chunk. Writing first stalled during the upload. [TLC](../tests/server/duplex_progress/model/) also showed why a larger socket queue can hide the second stall.

When the client ended its upload early and stopped reading, the original .NET producer waited for its write. The new overload lets the producer cancel that write independently. [Holding the transport](../tests/server/duplex_progress/Lease.cs) across cancellation showed why we must still wait for completion before releasing the buffer. Both listeners passed the early end, blocked output and graceful stop schedules. Native Rattle remains open in [#175](https://github.com/davidfowl/wirelab/issues/175).

Two controls changed the design. Passing the linked token to the deadline check turned a timeout into an application failure at the exact boundary. Keeping the clock's original token passed six [timing cases](../tests/server/duplex_progress/WriteClock.cs). Adding cancellation increased the original API's suspended writes from 168 to 216 managed bytes each. Pooling the outer operation brought the [same-thread measurement](../tests/server/duplex_progress/allocations/) to zero after warmup. The result excludes linked token allocation and cross-thread completion.

The [busy-client test](../tests/library/idle_slots.py) still fails intermittently on the buffered C# example. The broad run failed twice, with 150.76 and 63.54 ms from reply to attempted send. In an initial comparison both baseline launches passed and both revised launches failed. In 16 further balanced launches the baseline failed 2 of 8 and the revision failed 3 of 8. This path uses a buffered GET. Neither the timing nor this sample establishes causality or performance parity. Keep [#4](https://github.com/davidfowl/wirelab/issues/4) open.

## 341 · Which buffer did the server return?

In [#216](https://github.com/davidfowl/wirelab/issues/216) eight connections exhausted a 4,100-byte request budget. An extra payload byte per generated response crossed a pool boundary. The eight arrays together grew from 512 KiB to 1 MiB. Once all eight writes settled, four canceled producers could still read their uploads. The server kept 2,050 request bytes reserved until those producers finished. All credit then returned.

The [experiment](../bench/csharp/joint_leases/) reproduced the same 56 snapshots after the writer changed in #215. Of 112 admission attempts, 80 got an exact echo and 32 got a refusal before 100 Continue. Three altered builds exposed independent budgets, early refunds and early array returns.

[Lean](../bench/csharp/joint_leases/Joint.lean) checked the aggregate balances. It also showed that two different writes can release the same number of bytes and yield identical counters. The live observer checks the stream and array identities. Total process memory remains outside this experiment.

## 342 · Run the mixed workload overnight

[#221](https://github.com/davidfowl/wirelab/issues/221) schedules [the existing soak](../bench/soak/) daily at 03:17 UTC. Blood and .NET get separate jobs. Each keeps the same 20 periods of 30 seconds and recovery limits. A missed limit fails its job. Completed periods are flushed as they arrive so an interrupted run can still leave useful evidence.

Both adapters built locally. Six offline checks exercised the reporting path, including a simulated miss and an interruption. The first hosted run remains unverified. Shared loopback results cannot separate generator scheduling from server progress. Native Rattle still needs an adapter and [#9](https://github.com/davidfowl/wirelab/issues/9) remains open.

## 343 · What should a URL that is too long get?

The [RFC audit](../evidence/RFC9112.md) listed two rules we did not follow. A target too long to parse gets 414, and a method too long gets 501. All three servers sent 400 for both, which tells the client nothing. They now follow the RFC, and a line that was already malformed before the limit still gets 400.

Our first version was wrong at exactly one byte over the limit. There the cut falls inside `HTTP/1.1`, and the line looked malformed. The [test](../tests/library/framing_edges.py) walks the limit across the version one byte at a time, and it caught that.

## 344 · What do we refuse on purpose?

Servers usually keep accepting odd input so that old clients go on working. We have no old clients, so where the RFC allows a lenient and a strict reading we take the strict one. Until now that choice was spread over many rows and issues. [One page](../spec/NOT-SUPPORTED.md) now lists what we do not support, the published CVEs that show why the feature is risky, and the test that holds each refusal. It also says what the list does not claim: refusing a feature removes code, and that is not a proof about the code that is left.

The [differential fuzzer](../tests/fuzz/README.md) now compares our three servers only with each other. A mistake that all three share is left to the RFC and CVE tests, which hold them to an outside standard.

## 345 · How much of the client's wait came before retirement?

Linux charged a busy client 22.244 ms of runnable wait while it returned to Python. The server was already choosing a connection to retire. If all the recorded wait fell inside our clock readings, at most 0.516 ms of it came before selection. In an earlier run another client had at least 22.392 ms before selection. The same counter can tell two very different stories.

[The experiment](../tests/server/admission/client_runqueue/) keeps both outcomes and a third case where two candidate events made the order ambiguous. Lean checks every possible selection time between the worker's readings. Moving the calculated lower bound by one nanosecond failed even with both endpoint checks unchanged. A reviewer also moved a recorded attempt so late that the remaining sleeps could never fit. Replay now rejects that change.

All 16 waiters in the new run received replies. Three whole GETs failed and another 38 went unattempted. Every split GET completed. Sending the first byte before sleeping changes the workload. [Busy progress](https://github.com/davidfowl/wirelab/issues/4) remains open.

## 346 · How many idle peers can we spare?

An isolated arrival at a full 128-slot listener can displace 16 idle connections. [Limiting the first successful scan to one](../tests/server/admission/first_claim/) spared the other 15. Then we tried two arrivals. At the second poll the server knows someone is waiting. It cannot tell whether one client remains or fifteen. The experimental build displaced 16 for two.

Lean puts a number on the tradeoff. For a fixed queue of arrivals, with successful claims, settled batches and no returning peers, the worst excess falls from 15 to 14 across any number of scans and watcher restarts. The scripted .NET listener reached both bounds. Changing the model's first budget to two broke the isolated and burst examples.

The new busy run verified all 167,936 scheduled replies but saw just one retirement selection. The first run lost three replies. We kept both results and left the shipping policy unchanged. One isolated launch also illustrates why we check the experiment separately from the service target. Its reply took 48 ms, yet its send marker missed the first poll by 21 microseconds. The repeat met both conditions.

## 347 · How much time can a deadline reset give back?

Imagine a three-tick budget. Writing a 103 costs one tick and flushing costs another. Generating the final body takes two. At tick four, renewing the deadline after the write would still time out. Renewing it after the flush lets both the late final response and the queued request through.

[The deadline replay](../tests/server/hints/deadline/) began with one delay per run. Pairing delays exposed four ways to write a whole tick past expiry that the single-delay cases could never reach. TLC stops at its first violation, so the runner checks each late cost separately. The .NET server matched all 84 observations across four builds. The shared deadline admitted no late write. The three temporary clock resets admitted 3, 6 and 9.

The budget is local policy. RFC 9112 §9.2 keeps the 103 associated with the current request. TLC modeled an ordered proxy, while the .NET replay used a manual clock and an in-memory transport. We checked Rattle's handoff in source. Its streaming producer can run after the final head, so we cannot infer identical bytes from the common budget rule.

## 348 · Expiring the grace period does not guarantee a slot

We tried giving recently active peers on a full listener an extra 200 ms for the first 500 ms of observed pressure. With a reply every 150 ms, that [experimental policy](../tests/server/admission/pressure_window/) admitted a waiter at 600 ms. With a reply every 75 ms through tick 600, the grace period expired at the same instant but the last idle mark was only 75 ms old. The ordinary 100 ms floor still applied. Lean predicted eligibility at 700 ms. The scripted .NET listener admitted the waiter then.

We also checked the recorded timestamps for eight retirements after the last response. Their ages met the policy. None could tell us whether a later GET would have survived, because there was no later attempt. The next capture verified all 167,936 incumbent replies but left one stock retirement unmatched. We kept the incomplete verdict and left the shipping watcher unchanged.

## 349 · Did the first idle claim end the connection?

A watcher selects an idle connection. The worker reads another GET and answers it. The watcher selects the same connection again, and this time the worker stops reading. Did the first claim succeed?

[We forced both orders](../tests/server/admission/repeat_selection/) on one .NET slot. The first swap either failed against a new idle timestamp or succeeded while the worker already held the GET bytes. Both yielded two verified replies, EOF on a deliberately late third GET and a reply for the queued client. Lean proves the final outcome alone cannot distinguish those first decisions in the model.

The observer used to accept a missing read for the queued client. It now checks which connection owned the slot, starting with the readiness check. The three builds reproduced both histories, but the older #220 loss still lacks the worker log needed to identify its history.

## 350 · How long may an honest upload take?

A fixed 30 seconds for 16 MiB refused any client below about 4.5 Mbit/s ([#101](https://github.com/davidfowl/wirelab/issues/101)). Now [a body earns one second for every 64 KiB that arrives](../spec/TEARDOWN.md#how-long-may-an-upload-take). One byte a second still ends at 30 seconds, and no 16 MiB body can hold a connection longer than 286. Apache and Kestrel use much lower rates without a cap, so slower clients finish there and not here.

The same 60 schedules run against Blood and Rattle, and the C# simulation covers the same rule. Altered builds that renew the deadline, never move it or trust the declared length all fail. Lean proves the bound for the rule as we wrote it. A streaming handler in C# still stops at its own 30 seconds unless the host raises that limit.

## 351 · Can native Rattle answer before the upload ends?

It can now. `Response::duplex` flushes the response head, then lends the producer the rest of the upload and a writer that flushes each record. The last chunk goes out only after the whole upload was read and the producer succeeded. That decision has a native contract, and [Lean](../lean/RattleDuplex.lean) compares it with the rule C# and Blood already follow. [One wire test](../tests/library/duplex.py) runs the same cases on all three libraries. Its first run found Blood sending chunk framing to an HTTP/1.0 client ([#129](https://github.com/davidfowl/wirelab/issues/129), fixed). Rattle reads and writes in turn on one thread, so two large transfers at once can still wait on each other ([#175](https://github.com/davidfowl/wirelab/issues/175)).

Merging the upload rate from [#101](https://github.com/davidfowl/wirelab/issues/101) gave no text conflict in the Rattle files and was still wrong. The reader would have kept earning time after the transfer while the writer kept the old deadline. Rattle now takes the moved deadline and freezes it, as C# and Blood do. Two cases check this on all three, and [sixteen altered builds](../evidence/check-rattle-duplex.py) fail the test.

## 352 · What can an idle age predict?

[Two connections in the same scan](../tests/server/admission/selection_history/) both reached follow-up 36 at an idle age of 168 ticks. Client 88 saw EOF. Client 125 verified the reply after the worker rechecked the socket. Across three captures we found 28 pairs with matching poll, scan tick, idle age and follow-up number but opposite outcomes. Lean checks that no function of those four inputs can predict both. Some pairs share clients.

Our replay initially stopped on three successful GETs. Each client paused for less than 50 ms while the server measured at least 104 idle ticks. One client had yet to verify the preceding reply when the server scanned. We now keep the three short pauses alongside the original summary. All 60 EOFs remain visible. The server can use idle age to decide which connections to consider, but it still has to account for what the workers read after a claim.

## 353 · When does polling sooner cost time?

[One earlier poll after a successful claim](../tests/server/admission/short_poll/) spared 60 idle peers across four isolated arrivals. In the fresh burst runs median reply verification took 129 ms with the change and 57 ms on stock. We observed 16 positive polls per burst with the short watcher and one with stock.

The simpler two-slot case surprised us. If the first retirement clears in time for the 110 ms poll, the second client gets in 90 ms sooner. Miss that poll by one tick and the watcher waits another 100 ms, admitting at 210 instead of 200. Lean proves this reversal repeats for any number of pending polls under exact timers. The scripted listeners matched all 18 measured boundary cases.

We kept the shipping listener unchanged. A busy client on the experimental build attempted its next GET 0.410 ms after receive shutdown. The shorter timer had yet to run. Changing the next poll cannot rescue a connection lost on the first claim.

## 354 · What did three more test suites ask us?

We took [1,054 requests](../comparison/replay/RESULTS.md#kestrel-llhttp-and-h11) from the public tests of Kestrel, llhttp and h11 and sent them to our three servers. We did not run those projects. Their expected answers were read from their tests. Every difference now has one written reason, and a script fails when a case has none. Most are things we [refuse on purpose](../spec/NOT-SUPPORTED.md). C# and Blood were ordinary builds. Rattle was a rustc build, so the native program still has to give the same answers.

Two questions came out of it. All three servers accept `%00` in a path, which RFC 3986 suggests refusing ([#229](https://github.com/davidfowl/wirelab/issues/229)). And when a client sends a bad request line and then stops, C# and Blood answer at once while Rattle waits for the rest of the head ([#230](https://github.com/davidfowl/wirelab/issues/230)). The first draft of the case list also described some skipped tests wrongly. The scripts for Kestrel and h11 now stop if an upstream test is neither used nor explained.

## 355 · Can we see a failure after a retry?

[#232](https://github.com/davidfowl/wirelab/issues/232) adds a [dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) and a [recorder](../bench/soak/dashboard/) for the overnight workload. Each attempt keeps its own numeric samples and verdicts. In the offline controls a retry passed while its earlier failure stayed visible. An omitted job had no measurements. A simulated traffic step failure still failed with 20 good rows.

Replaying [the first hosted soak](https://github.com/davidfowl/wirelab/actions/runs/51909024818) at 02bb13d recovered 20 periods each for Blood and C#. Both recovered all 32 MiB every time. One run gives no trend. Native Rattle needs an adapter. No release criterion closes from a shared runner.

## 356 · Can the client finish uploading before reading the whole reply?

[The same client](../tests/server/duplex_progress/) waits for one byte of an 8 MiB reply, sends 8 MiB, then reads the rest. On native Rattle at `fd87908`, reading first stranded the client before that first byte. Writing first stranded it during upload. A second connection still worked in both cases. A responsive listener can hide a stalled exchange.

For [#175](https://github.com/davidfowl/wirelab/issues/175), [Duplex::parallel](../src/rattle/src/duplex.rs) keeps the connection worker reading and gives one scoped writer a duplicate TCP socket. With two blocked writers, the Linux listener went from four threads and four descriptors to six and ten, then back to four and four. The serial API pays neither extra cost.

An early end to the upload must wake a blocked writer. A failed writer must also wake a blocked reader. [Changing shutdown to one direction at a time](../tests/server/duplex_progress/rattle_controls.py) in rustc builds showed why we test both. The [15-state TLC model](../tests/server/duplex_progress/model/Join.tla) checks that both callbacks return before completion and the first failure survives. Progress assumes weak fairness of the combined work step and callbacks that return. Lean checks the completion rule. The mapping from socket outcomes to that rule and the actual wakeups still depend on the implementation and OS.

## 357 · Did the listener wait, or did the worker finish first?

[The C# startup experiment](../tests/server/shutdown/slot_start/) queued a GET before launch and forced a slot to fail. The stock loop could return while an earlier accept was pending, or wait on the remaining accepts, depending on where setup failed. Two temporary gates kept the GET available for a replacement listener. Neither ships yet.

We then removed the cleanup wait only when one worker had started. Reviewer `recheck231` ran the original inline cases three times at `c28503a`. All passed. The worker could finish before the listener returned by chance. In [TLC](../tests/server/shutdown/slot_start/Startup.tla), requiring only completed workers allowed that ordering in the changed model. Requiring a join caught it.

The new check pauses one worker just before exit. At `55ad384` the same reviewer reproduced all four early returns in the changed build. The queued GET still got exactly one correct reply in every case. That reply tells us which generation served the request. It cannot tell us when the previous generation released its tasks.

In the [timing rerun](../tests/server/shutdown/slot_start/recheck.jsonl) both gates reached the last handler sooner with 128 queued clients, yet the front client read its reply later. Keep both clocks when choosing a launch policy for [#10](https://github.com/davidfowl/wirelab/issues/10).

## 358 · Which host did the client ask for?

A request can name a host twice: once in a full URL as its target and once in `Host`. The RFC says the target wins. Our C# and Blood servers told a handler the right authority but left the other name in its list of headers. Now all three servers put [the same host in both places](../spec/TARGETS.md#which-authority-does-a-handler-see). The test that found this was written because an audit showed that no public test asked the question.

Two rules came with it. A target that says `https` gets [421](../spec/TARGETS.md#what-does-an-https-target-get), because these listeners speak cleartext and cannot vouch for it. A handler that answers 426 no longer sends a reply without the field the RFC requires. The library [names the protocol](../spec/HANDOFF.md#what-does-a-426-say) or sends a 500.

## 359 · When is one line really two?

We refuse a request with two `Authorization` lines, because two readers could each trust a different one. HTTP also lets a recipient on the way join repeated lines with a comma. Then one line arrives with two credentials in it, and our rule saw nothing to refuse. The handler got both in one value.

A comma in that field may now only separate `name=value` parameters, in all three servers. We did not take the whole grammar of the RFC. AWS signatures break it, and real clients send them. The [public test](../tests/library/framing_edges.py) keeps both sides: eight joined forms are refused in each field, and five single credentials with commas, quotes and slashes still work.

## 360 · Whose reply is this?

Our three clients read 8 KiB at a time. When a reply ended exactly there and the peer had already sent another one, the client's own buffer was empty and the extra reply waited in the socket. Each client then sent its next request and returned the waiting bytes as the answer ([#185](https://github.com/davidfowl/wirelab/issues/185)). Now each looks at the socket before it uses a connection again, and closes it if anything is there. That costs one system call. A reply that arrives a moment later still cannot be told from the real one.

The clients also stopped being generous about framing ([#186](https://github.com/davidfowl/wirelab/issues/186)). They skipped empty `Transfer-Encoding` elements and took equal lengths twice, which the RFCs allow. Our servers refuse both in a request, and now the clients refuse both in a response. Seventeen altered builds each fail the [new tests](../spec/CONNECTIONS.md#what-if-the-peer-sends-a-reply-nobody-asked-for).

## 361 · Three clients agreed, and all three were wrong

A [response fuzzer](../tests/fuzz/README.md) now serves the same generated bytes to the C#, Blood and Rattle clients and compares the replies they print, whether they send again and how they exit ([#123](https://github.com/davidfowl/wirelab/issues/123)). It found no difference between them. It catches 22 altered clients, each within 1,500 inputs.

The two faults it led us to were in all three clients at once, so the comparison could not show them. We saw them by asking whether each reply should have been taken at all. Tests with fixed answers hold them now. A comparison finds the parser that is different, not the rule that is missing.

## 362 · Would the tests catch the same mistake in the other two languages?

Most altered builds removed a rule from C# only. We now [remove each framing rule from C#, Blood and Rattle](../evidence/MUTATION.md#altered-builds-in-three-languages) and require a public test or the fuzzer to fail for the right reason. Every build was caught. No test of the public servers compared the text of a 505, so the framing edge test gained a row. The Rattle builds use rustc, not the native compiler.

The languages do not always allow the same edit. Blood compares two lengths even without its check, while C# and Rattle take the first. A timeout no longer counts in the CVE test, because a busy machine can cause one. One altered C# build had been failing its own checker since it began to send three replies instead of two. [#138](https://github.com/davidfowl/wirelab/issues/138) lists the rules that still have an altered build in C# only.

## 363 · What does the first response cost when every slot starts together?

The [.NET listener](../src/csharp/Server.cs) now registers every slot and creates the aggregate wait before allowing any accepts. A failed launch releases earlier workers without serving requests and waits for their exit. [#233](https://github.com/davidfowl/wirelab/issues/233) covers ordinary and graceful listeners. The [tests](../tests/server/shutdown/slot_start/) hold one worker at a time so that returning too soon is observable, even when the replacement would still serve the right GET.

**Registration and service order differ.** In one [traced trial](../tests/server/admission/startup/) both workers registered before either attempted an accept, yet all 99 callbacks on A ran before B's first callback. The seeded simulator had assumed that slot zero accepted the first peer. It now records the actual worker before checking tie breaks. Lean checks the launch trace for arbitrary pool sizes. TLC checks competing exits and pre-publication stops through three slots. Both rely on workers eventually running and on successful cleanup.

With 128 waiting clients the [repeat](../tests/server/shutdown/slot_start/#repeat-without-other-project-jobs) reached the last handler sooner, but the front reply rose from 0.31–0.59 ms to 0.90–1.51 ms across two process medians. The delay persisted with a dedicated reader. [#234](https://github.com/davidfowl/wirelab/issues/234) tracks that cost.

One .NET mixed-writer shutdown failed during concurrent builds. [All 20 isolated comparisons](../tests/server/shutdown/slot_start/mixed.jsonl) and the portable server rerun passed at the original thresholds. [#235](https://github.com/davidfowl/wirelab/issues/235) stays open until we understand the failure.

## 364 · Which write finished when the last byte arrived?

After the failure in [#235](https://github.com/davidfowl/wirelab/issues/235), we knew reader 2 had consumed all 16 MiB and EOF. Then it saw `interrupted 3`. We needed a separate observation for the result of writer 2.

[Two .NET controls](../tests/server/shutdown/mixed_clock/) produced the same transcript up to that failure. Delaying the report left writer 2 successful. Delaying its final cancellation check left it interrupted. All twelve controlled trials failed the original test as intended. Six ordinary trials passed. An independent run confirmed both outcomes and caught a replay gap when the reviewer moved EOF ahead of the transport returning.

The [model](../tests/server/shutdown/mixed_clock/model/) rules out inferring either result from that transcript alone. We now [separate the observations](../spec/SHUTDOWN.md#does-a-complete-body-and-eof-establish-writer-success). We still need a trace under the original build load. Neither the deadline nor the release decision changed.

## 365 · What does each server do with a connection it should have closed?

Fifteen framing rules had an altered build in C# only. Each now has [one in Blood and one in Rattle](../evidence/MUTATION.md#altered-builds-in-three-languages) too ([#138](https://github.com/davidfowl/wirelab/issues/138)), and the public tests catch all thirty without a new row. The Rattle builds use rustc, not the native compiler.

Removing the same rule does not give the same server. We let each one keep a connection after refusing a broken body. The refusal was the same 400. The next reply depended on the byte where that server had stopped reading: C# sent three replies, Blood and Rattle two. After a bad request line, Blood read the same line again and refused it 100 times. A test that looked for the C# answer would have missed the other two. The [CVE test](../tests/library/cve_public.py) asks for one reply and a close, so it caught all three.

## 366 · Which checks fit on a push?

[#236](https://github.com/davidfowl/wirelab/issues/236) selects [fast checks](guide.md#fast-checks-on-main) since the previous passing push. One standard Linux job has five minutes for setup, checks and caches. A change to a budget implementation selects the server plus the accounting proof and concurrency model.

Locally, C# and Blood each passed the consumer checks and 340 schedules across four profiles. The Rattle sources passed the same checks using rustc. The native compiler and contracts remain separate. Lean caught early and missing refunds. TLC explored 469 distinct states for the normal case. Removing Accounting let the leak pass even though the bound still held. These checks leave the full verification and release requirements in place.

## 367 · How much of the shutdown budget did the reader get?

[Two native build runs](../tests/server/shutdown/mixed_clock/BUILD-LOAD.md) overlapped 16 of 32 .NET mixed stops with the Blood checks build and the Rattle wire theorem step. All passed. On the plain adapter the median time to reader 3 EOF rose from 85.8 ms before compilation to 292.5 ms during it. The median time the client spent queued for CPU during the reads rose from 2.3 to 103.8 ms. The slowest individual read pair came after the builds.

The [portable observer](../spec/SHUTDOWN.md#does-a-complete-body-and-eof-establish-writer-success) preserves the first disagreement and collects later reports within the remaining stop allowance. A second agent caught the private reader losing that disagreement if the host exited before dumping its trace. Both configurations now retain the failure. [#235](https://github.com/davidfowl/wirelab/issues/235) remains open because no natural recurrence identified the cause.

## 368 · Can waking fewer workers get the first reply out sooner?

In [2,000 measured .NET startup cycles](../tests/server/shutdown/slot_start/front/), the reader saw a full response before the server resumed its write 122 times. A first handler ran before the launcher finished signalling 314 times across 1,400 gated cycles. These are valid orders. We record the events separately. None of the three private alternatives consistently reduced first reply latency, so the shipping gate stays in place and [#234](https://github.com/davidfowl/wirelab/issues/234) stays open.

Waking groups of workers raised a new question. Who wakes the next group if the first worker sees stop? [TLC](../tests/server/shutdown/slot_start/front/model/) stranded the second worker in an altered model. The compiled control did the same in all 14 multi-slot cases. Independent review then found a different mistake that passed every normal stop case. A worker could receive the wrong decision and still exit. The probe now checks what each gate decided.

## 369 · Does a bad request have to finish?

Send `GET ? HTTP/1.1` and nothing more. C# and Blood answered 400 at once. Rattle said nothing for up to ten seconds, because it read the whole head before it looked at any of it. All our tests sent complete requests, so they saw the same answers. Rattle now [judges each line as it arrives](../spec/TEARDOWN.md#when-is-a-bad-request-refused), and a new test stops at the bad line on all three.

The same test found that Rattle put its faults in a different order. A body over the limit with an unknown expectation got 413 from Rattle and 417 from the others. The order is now the same and written down. All three also refuse [an encoded NUL](../spec/TARGETS.md#can-a-target-hold-an-encoded-nul) in a target.

## 370 · Did the first socket take longer to accept?

[Separating the client and listener](../tests/server/shutdown/slot_start/front/PLACEMENT.md) made a startup tradeoff measurable. With 128 GETs queued, the shipping C# gate reached the front handler later than the previous loop in 12 of 12 groups and the last handler earlier in 11. Comparing two runs of the identical shipping binary put eight of the twelve client observations inside the range we considered inconclusive.

A second repeat followed the worker that served the first queued request. It reached AcceptAsync later in every full-queue group. The accept duration itself was longer in only two. Optimize registration and dispatch while preserving ownership of the borrowed backlog. [#234](https://github.com/davidfowl/wirelab/issues/234) remains open.

## 371 · Which checks actually ran?

The [readiness dashboard](https://github.com/davidfowl/wirelab/tree/soak-history#fast-checks) now distinguishes the latest fast attempt from the last result for each step. In the [retry control](../bench/soak/dashboard/test_fast.py), the second workflow passed but skipped Lean. Its earlier failure remained visible with the original revision. A missing or renamed step supplies no evidence.

[#241](https://github.com/davidfowl/wirelab/issues/241) replays job metadata without rerunning builds. The first two jobs took 86 and 83 seconds including setup. Rattle still uses rustc for these checks. The Lean and TLC results apply to shared admission models. The release decision stays open.

## 372 · What did the worker hear before stop?

The [per-slot startup experiment](../tests/server/shutdown/slot_start/front/SIGNAL.md) failed its performance test. In twelve full-queue groups it never clearly improved front handler entry and delayed the last handler in six. The C# listener keeps the shared decision.

A clean shutdown hid a wrong decision in an altered build. The last worker saw rejection while the others saw success followed by stop. Every worker exited. [TLC](../tests/server/shutdown/slot_start/front/model/Fanout.tla) caught this only after we required agreement. Independent review then removed the stop guard and the checks still passed. The model now checks each attempt after stop. The compiled regression counts calls even when the cancelled accept yields no socket. [#234](https://github.com/davidfowl/wirelab/issues/234) remains open.

## 373 · Did every busy client finish and every shared charge return?

The [manual check](../tests/server/admission/qualification/README.md) keeps client
pauses separate from worker decisions. Replaying whole requests still fails
six C# and three Blood launches. Four have no worker trace to explain the loss.

In a separate eight-byte experiment, two queued connections took over on
different hosts. Stopping one listener and finishing the survivors returned
all eight bytes on .NET 11, Blood and Rattle source compatibility. Lean
matched seven balances. TLC showed how a signed sum can still balance
when nine bytes are live. These checks leave [#4](https://github.com/davidfowl/wirelab/issues/4)
open.

## 374 · Which library did Lean check?

Two [shutdown measurements](../tests/server/shutdown/mixed_clock/BUILD-LOAD.md)
had different .NET adapter hashes. In a [controlled rebuild](../evidence/dotnet_build)
the checkout path alone changed all four DLLs and symbol files. Mapping
the paths made all 21 outputs identical. A one-byte change to the greeting
still changed the example. We cannot attribute the historical mismatch
without its binaries.

Both builds passed the public server suite. Checking the saved library then
failed before Lean ran. The overlong-line filter had moved the request-line
await. The extractor now checks the new exception regions and verifies that
the filter excludes EOF. The same three Lean modules passed on the tested
library. This links specific checks to the served bytes. [#11](https://github.com/davidfowl/wirelab/issues/11)
still needs a complete candidate build and independent review.

## 375 · Can a reusable worker be observed twice?

The [pooled worker experiment](../tests/server/shutdown/slot_start/front/POOL.md)
made the first handler clearly faster in only one of twelve full-queue
comparisons. At one queued request and 128 slots it allocated 13–17 KiB
more per cycle. Keep the current C# listener.

[Lean](../tests/server/shutdown/slot_start/front/model/PoolJoin.lean)
proved exactly one consumption per registered index in the model. Counting
completed awaits in C# still misses a status check after a worker has been
returned to the pool. Following independent review, the compiled test
checks those accesses as well. It caught all three altered joins.
[#234](https://github.com/davidfowl/wirelab/issues/234) remains open.

## 376 · Did the server stop early, or did the reader run out of time?

One .NET shutdown schedule failed during native builds, and 32 later runs
passed. On two CPUs shared with looping compilers [it fails often](../tests/server/shutdown/mixed_clock/CONTENTION.md),
151 times in 460 stops across all loads. None of the responses ended inside
the grace.

In two traced failures the third write succeeded before cancellation. Its
report came after the paused writer's. Holding only that report gave the
same result six times without load. The original failure was at the second
writer, which we have not reproduced. [#235](https://github.com/davidfowl/wirelab/issues/235)
and [#10](https://github.com/davidfowl/wirelab/issues/10) stay open.

## 377 · When does a spare byte become available?

A final balance of four bytes can hide a premature refund. While a
response was paused we tried to reserve one byte, then two. With three
decoded bytes in a four-byte budget, only the fixed-length request left
one byte available. All three libraries kept the full chunked reservation
through both successful and failed output. [Six pairs of builds](../tests/server/admission/short_chunks/)
show the same result before and after request field selection.

Returning one byte early changed only the paused one-byte decision.
Lean explains why adjacent observations distinguish the balances under
the stated assumptions. TLC accepts the altered model when that probe
is omitted. The socket checks caught it in each altered library.
[#158](https://github.com/davidfowl/wirelab/issues/158) measures credit
at specific instants. Process memory and busy-client progress remain open.

## 378 · Can a server return every byte of credit and still miss the memory plan?

Yes. [Native Rattle under mixed load](../bench/soak/rattle/) returned
32 MiB of upload credit twice. All 20 steady clients made progress in
each period. The driver checked 9,526 successes and recorded 80 upload
refusals. No reply errors appeared. A control with 1,900 successes on
19 clients and zero on the last one fails the new progress check.

The rehearsal failed. Peak RSS was 6,564 KiB above plan and quiet RSS
grew 37.1% against a 10% allowance. The second period completed more work.
[#254](https://github.com/davidfowl/wirelab/issues/254) will compare
matched work across periods. These samples cannot establish a leak or
qualify sustained traffic under [#9](https://github.com/davidfowl/wirelab/issues/9).

## 379 · How much quiet memory is reclaimable?

[Equal rounds](../bench/soak/rattle/retention/) still grew quiet RSS
on three fresh native Rattle starts. In six further starts we compared
a no-op with a diagnostic call to return unused allocator memory.
RSS fell by a median 24,544 KiB across the call and by zero across the
no-op. Every start still missed the 10% growth limit.

The allocator can give back freed large blocks. One worker cannot
trim all the others. We have no live-object counts and no basis for
adding a trim to the server. [#254](https://github.com/davidfowl/wirelab/issues/254)
remains open. The harness now checks every RSS sample against the peak
plan because a later high-water reading sometimes fell below a prior sample.

## 380 · Which workers can return unused memory?

[The native diagnostic](../bench/soak/rattle/retention/LIVE.md) observed
zero free credit before any upload body arrived. After eight handlers
had decoded their bodies, the counter showed 32 MiB of live payload.
It returned to zero before recovery in all 27 rounds.

With zero or one worker returning unused allocator memory, all six
starts missed quiet growth. With 64 participating workers, all three
stayed within 10%. Independent reviewer `live_review` pointed out
that the graceful listener has an extra worker for admission. The
barrier only establishes participation by 64 of 65 workers. This supports
a worker-local effect without identifying every allocation. The original
build still misses. [#257](https://github.com/davidfowl/wirelab/issues/257)
tracks a solution that keeps requests moving.

## 381 · Why did the Blood client see one field twice?

A Blood client that asked for the fields of a reply got `Connection` and
`Transfer-Encoding` twice. Requests and replies had just moved into one
list, and two functions each added the same line to it. Framing was right.
Only the report was wrong. [#249](https://github.com/davidfowl/wirelab/issues/249)
stores each field once.

An existing case, `client-api.sections`, failed from the commit that
introduced this. The short server scripts do not run the client cases, so
nobody saw it until a [check of client rules](https://github.com/davidfowl/wirelab/issues/224)
ran them.

## 382 · Should every Rattle worker release pages at connection close?

[The native comparison](../bench/soak/rattle/worker_recovery/) rejected
the change. All 28 periods returned the full upload budget. Both mixed
candidate runs settled at 4,812 KiB, yet peak RSS reached 120,888 and
139,220 KiB against 67,072 KiB. One small GET exceeded two seconds.

For 320 fresh connections the candidate used more total process CPU per
checked GET in both pairs. Reusing 20 connections gave a different
result. We kept both the active clock and the process clock because
cleanup can continue after the client sees a reply. The baseline also
missed the memory plan. [#9](https://github.com/davidfowl/wirelab/issues/9)
remains open. The patch is confined to the experiment.

## 383 · Can the caller still send the next GET once?

[The .NET 11 example](../examples/client/reuse/) replaces an observed idle
EOF before submission. [Plain reuse failed on all three native servers](../tests/server/admission/renew/).
The example completed the next GET and reused a quiet connection without
a waiter. A deliberately repeated GET gave one success for two submissions.

The three traced C# sends returned before the worker logged cancellation.
When bytes were already queued, the existing worker recheck kept the GET.
We cannot establish that ordering from client send times alone. The nine
original losses remain open under [#4](https://github.com/davidfowl/wirelab/issues/4).

## 384 · Did the process peak fall at join?

[Three native Rattle samples](../tests/server/admission/qualification/#what-if-the-kernel-reports-a-smaller-high-water-mark)
failed when Linux reported a lower VmHWM. Their original verdicts stand.
The collector now preserves every reading and checks a separate running
maximum. An earlier excess still fails even if later readings fall.

## 385 · Does a buffer that fits the grant bound resident memory?

[Lean and 16 native Rattle trials](../bench/soak/rattle/worker_recovery/burst/)
separate three questions. Given a sufficient initial capacity, the modeled
vector never grows. All 44 measured periods returned the full upload budget.
Yet ten trials exceeded the 10% quiet RSS growth limit.

With the grant all four full-size trials passed, starting from higher
first quiet readings. One baseline finished 2,740 KiB lower and still
failed. Both builds missed on one-byte chunked uploads. Mixed traffic
ended with less resident memory on the candidate but higher worst-period
GET p99 in both pairs. Keep the ordinary server unchanged and
[#257](https://github.com/davidfowl/wirelab/issues/257) open.

## 386 · Can a client say goodbye?

Our clients own the `Connection` field, so a caller could not send `Connection: close` and the server waited for its idle limit ([#226](https://github.com/davidfowl/wirelab/issues/226)). Each request now has a close option. The library writes the field, reads the final response, ends the connection and refuses another send, even if the response says `keep-alive`.

A pipeline takes the option on its last request only. The [test](../tests/library/client_close.py) uses a peer that never closes first, because a peer that closes would hide a client that does not. Fourteen altered builds fail it.

## 387 · What if the wait before a retry fails?

A C# connection slot that cannot accept waits a moment and tries again. The wait is a timer from the host's clock, and nothing caught an error from it. The slot ended and the listener went on with one fewer ([#240](https://github.com/davidfowl/wirelab/issues/240)). The watch that frees idle connections had the same gap. We found the first by reading, and the second by looking for more of the same.

Both now [pause for a moment without a timer](../spec/WORKER-RECOVERY.md#what-if-the-wait-before-a-retry-fails) and try again. A test with a clock that refuses timers failed on the old code in both places. The waits in the Blood and Rattle listeners have no error to miss.

## 388 · Can we time a failed shutdown from just one side?

[Two single-CPU series](../tests/server/shutdown/mixed_clock/OUTCOMES.md)
kept server and client timestamps for all 16 missed stops under compiler
load. In one, writer 3 succeeded at 907 ms but the client observed its
report at 1,009 ms. In another, the server began arming its timer 760 ms
after the client sent stop.

A separate incomplete run delivered every byte of response 3 but its
application write failed. Holding the last cancellation check reproduced
that outcome three times. The historical [writer 2 failure](https://github.com/davidfowl/wirelab/issues/235)
still lacks the clocks to distinguish those outcomes.

## 389 · Can we remove an allocation and still delay a reply?

[Two .NET 11 comparisons](../tests/server/shutdown/slot_start/front/REGISTRATION.md)
saved exactly 40 bytes per worker by passing its index and slot explicitly.
The savings occurred once at startup. With 128 queued GETs, the front
reply improved clearly in zero of 24 groups and regressed in four.
Registration cost alone cannot justify changing the listener.

A [separate check](../tests/server/shutdown/slot_start/front/identity/)
associated the socket with its accepting worker before calling Serve.
It caught a rotated index and slot even when the two agreed with each other.

## 390 · Which small mistakes in the C# server would no test notice?

We changed one small thing at a time in the [C# connection loop](../src/csharp/Server.cs) and ran the tests, 421 times. The tests caught 343 of the altered servers. For the other 78 [we wrote down why](../evidence/mutation/server-survivors.csv): 60 behave the same, 10 sit on a path that only our own test fixture uses, and the rest are settings or paths that other tests look at. In the request body reader every one of 14 faults was caught.

Earlier survivors showed missing tests, so the framing test, the simulation and two new checks now cover exact size limits, over-long request lines, bytes that arrive at the deadline and a stopped listener. No server bug turned up. The file that writes responses is [still to do](../evidence/MUTATION.md#not-done).

## 391 · Can more rounds turn a miss into a pass?

[One native Rattle process](../bench/soak/rattle/worker_recovery/fixed_length/)
served 12 rounds of tiny uploads and short echoes. Resident memory rose
in every round. Growth was 29.6% across the first three rounds and 2.5%
when we compared the highest reading in each half of the full run.
The first six rounds already contained most of the increase. The same
10% rule gave opposite answers. Keep the starting level, early increase,
peak and longer trend together.

In a separate 40-start comparison, delaying a fixed upload's buffer
until the first byte still missed a memory target in 16 of 20 starts.
The ordinary build missed in all 20. Every period returned the full
upload credit. [Lean](../bench/soak/rattle/worker_recovery/fixed_length/FirstSlice.lean)
shows that every complete fixed upload has the same modeled capacity
under eager and delayed reservation. Only a prefix check distinguishes
them. Neither result tells us when the allocator returns pages.

The [dashboard](../bench/soak/dashboard/) now checks every quiet reading
against the peak allowance. A control exceeded it by one KiB and still
passed the old replay. [Release evidence](READINESS.md) keeps the
earlier hosted results separate from these development builds.

## 392 · Can a full server ask someone to leave politely?

With 160 clients on 128 slots and 10 ms of delay each way, the C# listener [lost 109 requests in four short runs](../tests/server/admission/handover/). It closed idle connections to let new clients in, and some of those clients had already sent their next request.

A reply can carry the warning that an idle close cannot. A full listener with a client waiting now puts `Connection: close` on the next finished reply and gives up that slot ([#264](https://github.com/davidfowl/wirelab/issues/264)). The same runs lost none, and the longest wait fell from 2.2 s to 1.0 s. The median wait rose, because clients now take turns.

Three socket tests had assumed that a full server never ends a working connection. One is our portable pressure profile, which other servers can run. It passed twice before we noticed that it was running an old build of the store. It now accepts a close that was announced while someone waits, and still fails a silent one.

## 393 · Can a body be free and still count against the limit?

Yes. With the [experimental Rattle handler](../bench/soak/rattle/worker_recovery/pool/),
the application borrows a request. The server can take the vector back
when the callback returns. It still owes the client a response. In three
native runs we paused after 16 KiB of a 16 MiB reply. A separate connection
saw the 4 MiB vector in the pool and the full charge on the ledger.
The next marker showed full credit again. Adding these counts would
count the same reservation twice.

[Lean and TLC](../bench/soak/rattle/worker_recovery/pool/MODEL.md) separate
the two lifetimes. Removing the idle cap left three vectors where two
were allowed. Refunding at callback return broke the credit invariant.
Neither model tells us how many pages remain resident.

The pool build missed memory targets on four of twelve starts. The
ordinary build missed on ten. Full uploads improved, but tiny chunked
uploads still exceeded the growth threshold even with short replies.
The patch stays outside the public library.

[Eight additional starts](../bench/soak/rattle/worker_recovery/pool/#does-the-small-body-miss-require-a-buffer-checkout)
kept the grants and connection schedule fixed. Even an empty chunked
body, which never takes a vector, reproduced the growth miss. The largest
resident reading in this follow-up was 5,044 KiB. Worker activity remains
a hypothesis to measure.

## 394 · Can a server pass by using memory sooner?

[Yes, in the native Rattle comparison](../bench/soak/rattle/worker_recovery/workers/).
We sent the same 130 credit queries over either two or 130 connections before
repeating identical traffic. One ordinary process ended at 5,024 KiB
and failed the growth limit. Its partner ended at 5,028 KiB and passed.
The difference was how much memory was already resident after wave one.
All four pairs changed verdict. Keep startup, the first quiet reading
and the absolute peak when comparing runs.

We counted workers to test whether the increase required a new worker
to handle its first request. Lean checked how to combine the observations
without counting a worker twice. In both instrumented mixed runs all 64
regular workers handled traffic in the first wave. With no new worker
in the second wave, quiet memory still rose 22.1% and 19.0%. The counters
can rule out that explanation as a requirement for growth. They cannot
tell us which allocations kept pages resident.

## 395 · What can four megabytes of zeroes hide?

[Eight uploads on the same connections](../bench/soak/rattle/worker_recovery/resident/)
let us separate live handler data from memory left after replies.
When eight handlers released 32 MiB of bodies, RSS never fell between
the two observations in 36 waves. The other clients also did work
between those readings. With no barrier, the largest increase from
wave one to wave three was 6,156 KiB. No connection had changed.

We rewrote the checksum handler using Rattle’s public streaming reader.
Full-upload peaks fell 86–89%. One-byte uploads cost more CPU and memory.
All streaming starts still missed the 10% quiet growth limit after we
closed and reopened connections. The streaming handler skips the buffered
reservation and cannot stand in for an application that keeps the body.

The timed 4 MiB upload uses zeroes. A [deliberate reset on each read](../bench/soak/rattle/worker_recovery/resident/#which-mistake-did-the-benchmark-miss)
passed that case. Lean gave us a two-byte example. Send 1 and 2 in
separate chunks. The correct result is 31 × 1 + 2. The altered native
adapter returned 2. We kept the original timing input for comparisons
and added nonuniform uploads and exact successor checks.

## 396 · Do eight grants mean eight bodies overlap?

[The native comparison](../bench/soak/rattle/worker_recovery/turnover/)
gave all eight clients permission to upload before the first body
byte arrived. One request could finish and return its buffer before
another needed storage. With two idle slots, 67 of 72 waves showed
this kind of reuse. When all eight callbacks waited for each other,
none did. The number of grants was the same.

TLC found a three-client trace that refutes the assumption of full
overlap. Lean proved the hit rule under the missing ordering condition
and a separate bound for arbitrary orders. A socket test confirmed
three concurrent grants, one reuse and two idle buffers.

The pool lowered the observed peak in all 16 comparisons. It raised
CPU per success in six. All eight starts with forced overlap passed
quiet growth. Three of eight under normal scheduling missed. The
next comparison needs an identical borrowing handler with zero idle
slots to separate the effect of preallocation from the effect of reuse.

## 397 · Did the pool deserve the credit?

[The control](../bench/soak/rattle/worker_recovery/turnover/#did-reuse-itself-reduce-the-peak)
kept the borrowing handler and the allocation strategy. We changed
one number, the idle limit. The two-slot pool reused half of the
576 requested vectors. It reduced peak RSS in zero of eight pairs
against the zero-slot build. Four peaks tied. CPU per success split
evenly. Both builds missed quiet growth five times.

The first comparison was accurate about the two builds. It could
not tell us which change mattered. Keep the simpler public API
while we test allocation timing separately. The proof that a pool
stays bounded and the measurement of whether it helps answer
different questions.

## 398 · Does any test hold the C# response writer to its exact limits?

Now one does. Of 250 small faults in the [response writer](../src/csharp/Application.cs), 24 survived at first. Sixteen of those were missing tests. Among them were a 204 sent with content, a connection kept open after a refused CONNECT, and a reply that left after its deadline. A new [set of checks](../tests/library/csharp/ResponseEdgeChecks.cs) holds each of these at its exact value, and the server passed all of them at once.

[Eight faults](../evidence/mutation/application-survivors.csv) still survive, and all eight behave the same as the real server. That finishes the request path of the C# server. The client and the switch code have [not been tried](../evidence/MUTATION.md#not-done).

## 399 · Did the server get its memory back?

Eight uploads got permission to use all 32 MiB. We sent a byte on
each connection and waited. Twenty other clients finished two GETs
each before the uploads resumed. All eight checksums matched, and
each upload connection served another request. Both native Rattle
builds returned every byte of credit in all 80 periods.

Yet [21 of 28 process starts](../bench/soak/rattle/worker_recovery/allocation/)
missed the quiet memory target. Asking for the full charge on first
data lowered all eight full-upload peaks. It also turned an eight-byte
vector into a 4 MiB vector for a one-byte chunked request. Both mixed
runs completed fewer requests with the change. Keep it experimental.

[Lean](../bench/soak/rattle/worker_recovery/allocation/First.lean)
can establish when the model asks for storage and that the bytes
survive every split. The admission counter tells us whether a new
request can start. To find out what memory the process still holds,
we need a third observation from the operating system.

## 400 · Can a server use more memory and still pass?

Two starts of the same native Rattle build each served nine waves
of eight 4 MiB requests on persistent connections. The one that
passed the growth limit ended 4,100 KiB **higher** than the one
that failed. Its [first quiet reading](../bench/soak/rattle/worker_recovery/allocation/bounded/#why-can-a-higher-final-reading-pass)
was already 12,352 KiB higher. The original 10% check stays. So do
all three quiet readings and the absolute peak.

We also found a way to make a [Lean prediction](../bench/soak/rattle/worker_recovery/allocation/bounded/Growth.lean)
observable. A nine-byte body can use nine slots or sixteen depending
on the slices the decoder supplies. Both answers satisfy the general
bound. Send nine one-byte chunks and the new collector must grow
from eight to sixteen. The [replay](../bench/soak/rattle/worker_recovery/allocation/bounded/capacity.py)
checks the exact prediction against the native adapter. A deliberate
change to nine passes the bound and fails that check.

This connects the model to a specific server behavior. An allocator
can still keep memory after the last vector is gone. The release
decision depends on what the process holds after repeated work.

## 401 · Does the client hang up?

We gave every rule for a client in the two HTTP/1.1 RFCs [a row of its own](../evidence/RFC9112.md): what C#, Blood and Rattle do, and the test that shows it. Six rows said that a client closes a connection it will not use again. A reviewer compared them with the code. The Blood client refused a second send but left the socket open until its caller closed it, and no cited test could tell ([#261](https://github.com/davidfowl/wirelab/issues/261)).

[A test that never closes the socket itself](../tests/library/client_hold.py) now shows it. Its first version was weak too. The client gave up after one second in every case, so a timeout could pass for a reaction to a bad reply. Another reviewer found that by sending no reply at all.

Nobody had written a connection pool either. [All three libraries have one now](../spec/CLIENT-POOL.md), with one shared test ([#266](https://github.com/davidfowl/wirelab/issues/266)). A request that may have reached the peer is never sent again. Review found one real bug: the Rattle pool kept a new connection whose first request had been refused locally, and later reused it without a look. 34 deliberately broken pools must each fail the test.

## 402 · When can we stop watching memory?

The ordinary Rattle server finished 36 waves of uploads per process.
Every quiet reading showed all 32 MiB of credit available. All twenty
steady clients progressed. [Six of eight processes](../bench/soak/rattle/worker_recovery/long_run/)
still gained resident memory in the final period.

One process sat at 64,804 KiB through periods 10 and 11. In period 12
it jumped to 68,132 KiB and crossed its limit. Every extra resident page
we observed in the quiet snapshots was anonymous. That category includes
memory the allocator could reuse. We cannot tell how many live objects
were behind it.

[Lean](../bench/soak/rattle/worker_recovery/long_run/Recovery.lean)
verified both growth decisions from the saved readings. It also showed
why a longer wait alone cannot settle the question. The same history
can precede a constant level or repeated jumps within a fixed ceiling.
We need a reason in the implementation for memory to stop growing.

## 403 · Can all eight final readings improve and the change still lose?

[Yes](../bench/soak/rattle/worker_recovery/targeted/). We asked each
native Rattle worker to release unused allocator pages when a connection
that delivered a full buffered request retired. Lean checked the
one-call rule. A separate native build confirmed the counts for nine
examples. Neither establishes how many pages the process returns.

In eight matched pairs, the experimental server always held less
resident memory at the last quiet reading. But replacing the upload
sockets between waves pushed all four experimental peaks over budget.
One process looked stable for six periods before its quiet reading
rose from 4.1 to 55.5 MiB. A rule about the end of a connection needs
a workload that varies how often connections end.

We left the library unchanged. Keep both growth windows, the peak and
the [interrupted ordinary run](../bench/soak/rattle/worker_recovery/targeted/interrupted/).
Its client saw EOF while waiting for a GET response. The completed
repeat cannot tell us why.

## 404 · Can Blood and Rattle ask someone to leave politely too?

Yes, and both needed more than a copy of the [C# rule](#392--can-a-full-server-ask-someone-to-leave-politely). With 10 ms of delay each way and 8 slots, twelve short runs of the old builds [lost 18 requests in Blood and 8 in Rattle](../tests/server/admission/handover/README.md#blood-and-rattle-8-slots). The new builds lost none, and the longest wait fell from 3.4 s to 0.6 s ([#268](https://github.com/davidfowl/wirelab/issues/268)).

The first Rattle version still lost 3 requests, and the first Blood version still closed connections silently in 24 of 80 runs. An idle worker could act before a busy one had finished its reply. Now it looks again 50 ms later. Rattle had also let new clients overtake those it already held, so one waited 4.8 s. They now go in order.

One set of Rattle numbers had to be thrown away. The build had failed, but the command that ran it reported success, so we compared the old server with itself. The rerun first checks that the two files differ.

## 405 · Why did deleting test code break a proof check?

The C# server had six ways to handle a request body. Only two reached
public applications. [#269](https://github.com/davidfowl/wirelab/issues/269)
moved the other choices to the test origin. It now uses the public
duplex writer, switch callbacks and drain operation. A resource can
still refuse an upload before Continue. That policy stays in the fixture.

The [compiled reader](../verification/error_writer/) stopped at a missing
instruction. Four awaits were gone. The compiler could now encode the
last state number, eight, in the opcode itself. We traced both the fast
and suspended paths to the same completion check and updated the reader.
The Lean claims stayed the same. Both assemblies passed. A build that
discarded the asynchronous write still failed before Lean ran.

One wire example shows why the [choice of owner](../src/csharp/#who-reads-the-request-body)
matters. Across 47 incomplete prefixes of one chunked request, buffered
echo sent a 400 and closed. Duplex echo had already sent its final
status, so it closed without a terminating chunk. The complete message
allowed the next request in both cases.

## 406 · Whose startup time did we improve?

The [listener comparison](../tests/server/shutdown/slot_start/front/)
had five warmups. What would the first client of a new .NET process
actually experience? We ran the [same public library](../tests/server/shutdown/slot_start/front/cold/)
in 540 fresh processes. One group served a private GET before offering
the target socket. The others went straight to work.

With 128 queued requests and a separate reader, a client sending the
first GET waited 5.63 ms instead of 99.78 ms at the median. A supervisor
timing from process launch waited 205.85 ms instead of 171.48 ms for
that same reply. The old generation would need to cover preparation
for clients to see the benefit. Keep both clocks in the rollout test.

The review changed what counts as a trial. Copying an observation
under the next trial number used to pass replay. Now each listener
needs its own set of timestamps, including the warmup. All original
samples survived that check. The startup proof still concerns ownership
of the backlog. It sets no time limit on the first reply.

## 407 · Why could a clean replacement still lose an upload?

An old worker had sent 100 Continue. The uploading client needed a
queued GET to finish before sending the body. The supervisor waited
for the worker to exit before letting its replacement answer. In the
[model](../bench/rollout/overlap/model/) each participant waited
forever. On [TCP](../bench/rollout/overlap/) the five-second timer
broke the cycle by aborting the upload. No POST handler ran and no
final reply arrived. Comparing those two totals hid the interruption.

We let the replacement serve the original queued GET as soon as the
old process had cancelled accepts. The client then finished its upload
and the old process drained. A veto after the private readiness check
left the old process serving both clients.

Warming up before the switch also shortened the first queued client's
wait in 48 of 48 comparisons with an already staged replacement. Only
19 finished sooner when we included preparation. The two processes
together showed about 74 MiB of resident memory just before stop.
Keep that cost visible when choosing how to deploy.

## 408 · How much does a successful readiness check tell us?

All 120 queued requests reached the intended process during replacement
and rollback. Seven other new connections received no first GET reply.
Each server passed one run and missed the other. The supervisor knew
when the client finished connecting but could not say whether a server
had accepted the socket. [Track that gap separately](https://github.com/davidfowl/wirelab/issues/273).

[Recording each POST](../bench/rollout/receipts/) answered a different
question. The probes recorded 22,912 IDs and clients validated the
same IDs exactly once. Another 576 attempts had neither a record nor
a reply. In a control we withheld one reply and one request. The
client saw EOF twice. The application recorded one POST.

[Lean](../bench/rollout/receipts/model/) showed what we had to assume
before equal totals meant anything. Each reply must have the matching
record and each record a unique attempt. The earlier 274 unanswered
POSTs have no such evidence. We cannot reconstruct it from a rerun.

## 409 · The client finished sending before we asked the server to stop

All seven clients from the previous experiment had reconnected before
the replacement launched. Starting the replacement faster could help
queued work. It could not recover an accepted socket already closed by
the previous process.

We [isolated the first GET](../bench/rollout/first_request/) on the
same binaries. In 80 of 120 trials a client finished writing before
the stop signal and saw no reply. No target handler ran in those 80.
The application had already served a readiness request in 41 of them.

The [model](../bench/rollout/first_request/model/) let the server close
admission between acceptance of the socket and validation of the head.
That preserved all admitted work and still lost the first GET. The old
records cannot show whether this happened in the original seven cases.

[The next experiment](https://github.com/davidfowl/wirelab/issues/274)
separates giving up the listen queue from closing request admission.
Measure the extra preparation time as well as the requests it saves.

## 410 · Can the replacement answer before the old server stops?

[Two .NET processes](../tests/server/shutdown/handover/#does-this-work-across-processes)
shared one listening socket. We held back the last blank line of a GET
on A and queued another GET for B. After we asked A to stop accepting,
B answered. Then we sent the blank line. A answered on the original
connection and closed it. Both handler shapes passed. Stopping A
directly instead closed the partial request without a handler call.

The [library change](../spec/ACTIVATION.md#preparing-a-borrowed-c-listener)
lets the host buy time for already accepted peers. It adds a preparation
timer before ordinary grace. In a separate [paired experiment](../tests/server/shutdown/handover/#compare-immediate-stop-with-25-ms-of-preparation)
under build load, that bought us 63 replies in 64 attempts compared with
9 on immediate stop. The remaining client got no reply and no handler
ran. In a quieter repeat the counts were 64 and 1. The [TLC trace](../tests/server/shutdown/handover/model/)
still permits a lost GET when the scheduler delays admission.

Review changed the implementation and the questions we asked. A clock
that refused to arm preparation left a silent peer waiting. We now begin
ordinary shutdown and report the exception. A new guard also stopped our
deliberately late accept. We had to bypass both checks in the altered
build to exercise the same failure. Finally, we waited for the server to
close the first socket before the client closed its side. Reversing the
order could have hidden a server waiting for the client.

The [regular shutdown observer](https://github.com/davidfowl/wirelab/issues/277)
missed a reader deadline under load and passed in isolation. We still
need to separate expiry from observation and to measure both processes
through real version changes and rollback.

## 411 · A late timestamp can belong to the test

The observer in [#277](https://github.com/davidfowl/wirelab/issues/277)
reported that an old request body outlived its estimated deadline by
422.1 ms. It had already waited for both the application's failure
report and the socket to close. Which step was late?

We paused the client after EOF in one trial and held the server's
timer callback in another. The [two traces](../tests/server/shutdown/reader_clock/#where-did-the-400-ms-go)
look nearly identical at the final check. In the first, the client
had seen EOF 32 ms past the estimate. In the second, the server had
yet to deliver its timer 400 ms past the estimate. Both failed the
same 300 ms allowance.

[Lean](../tests/server/shutdown/reader_clock/Observation.lean) admits
both histories given only the original observation. We now record
the intermediate events. Independent review found that the replay
would accept a timer that fired before its request. We added checks
for that ordering, the age of the first reader and the rounding of
the displayed time.

The ordinary build passed nine focused repeats. The test assembly
missed a different deadline in the pilot and once in nine further
runs without a deliberate delay. We kept both. [#278](https://github.com/davidfowl/wirelab/issues/278)
asks how much time the instrumented build itself adds between grace
expiry and the last reader closing.

## 412 · What did the handler complete?

We timed [four versions of the same shutdown test](../tests/server/shutdown/reader_clock/grace/)
for [#278](https://github.com/davidfowl/wirelab/issues/278). Exporting
JSON lengthened the interval from EOF to the stop report in seven of
seven matched pairs. One of 32 schedules missed the grace allowance.
The handler caught cancellation at +430.2 ms and the portable check
sampled at +485.8 ms. Both exceeded +300 ms. The handler was already
late before export began. Four setups could not separate the clocks.

An independent run caught all four deliberate delays again. Two of its
four undelayed schedules failed. One process began printing just inside
the cutoff and the observer read the line just outside it. In the other,
reader three reported failure before the observer saw reader two's
`complete 1`. That line meant the handler had read the trailers.
The exchange itself ended as cancelled. We now replay both histories.
The remaining question is what the client received on its original
connection. Neither the handler nor the observer recorded that answer.

## 413 · The handler read the trailers. What reached the client?

[Two captures](../tests/server/shutdown/reader_clock/reports/) answered
this for fresh runs of [#279](https://github.com/davidfowl/wirelab/issues/279).
All 36 handlers read the trailers before grace expired. Only the 12
undelayed clients received the expected reply. Pausing after input let
the server cancel the exchange before the handler returned. Pausing
before writing let the observer see the expected application report
and then EOF without a status line. Both delays were deliberate.

We keep the original verdict and inspect the same socket before teardown.
A separate test queues a complete response behind an unexpected report.
That observation preserves both facts. The schedule failed and the
client got its reply. The missing observation from entry 412 remains
unknown.

## 414 · The report appeared to arrive before EOF

A [writer timeline](../tests/server/shutdown/mixed_clock/BUILD-LOAD.md#two-time-origins-can-reverse-the-apparent-order)
showed a report at 889.7 ms and the preceding EOF at 890.6 ms. The
stopwatches started at different points. With the same start the
observations were 889.714 ms and 889.247 ms respectively. Replay now
requires every portable elapsed time to fit a common start and checks
that cumulative client counters never move backwards between reads.
Two new tests failed on the previous verifier.

[The third capture](../tests/server/shutdown/mixed_clock/native_load.jsonl)
passed all 16 stops, eight during concurrent native Rattle and Blood
builds. The slowest stop occurred afterwards at 1,912.6 ms. The
ordinary .NET server passed the full server conformance suite after
the builds. [#235](https://github.com/davidfowl/wirelab/issues/235)
remains open. No new run identified the original writer two mismatch.

## 415 · A worker can accept while another returns memory

The [native Rattle trace](../bench/soak/rattle/worker_recovery/handoff/)
recorded a replacement accept inside another worker's cleanup interval
in 21 of 24 waves. Preemption can extend that interval. The longest
connect to accept and clone took 8.28 ms. A steady GET waited up to
302 ms for the client coroutine to run.

Two captures checked 2,592 responses. All eight starts exceeded 10%
quiet growth. Cleanup cut final RSS, but its CPU cost changed direction
in the independent repeat. The reviewer found that swapping two waves
let replay miscount overlaps. The new check orders grants and steady
replies across waves. [#257](https://github.com/davidfowl/wirelab/issues/257)
remains open, including the earlier EOF and peak misses.

## 416 · Two clocks disagreed on a shutdown deadline

[The mixed writer check](../tests/server/shutdown/mixed_clock/BUILD-LOAD.md#how-can-we-check-a-copied-eof-when-the-rounded-ranges-overlap)
now keeps the exact portable clock readings. A reviewer moved a report
to one nanosecond before the trace deadline. It passed despite arriving
18,186 ns after the portable deadline. Replay now rejects that change
and a 0.1 ms edit that fits the older rounded ranges.

All 16 .NET stops and restarts passed. Eight ran during simultaneous
native Rattle and Blood builds. Both compiler counters advanced around
each resumed read. The latest loaded EOF took 736.3 ms of the original
1,000 ms. [#235](https://github.com/davidfowl/wirelab/issues/235)
remains open because the original interruption did not recur.

## 417 · Taking the first socket sooner left the client waiting

A [disposable .NET listener](../tests/server/shutdown/slot_start/front/first_accept/)
let one worker accept before waking the others. Yielding before the
handler or retry kept host callbacks off the launcher’s stack. Across
two series with 128 queued GETs, the front socket arrived earlier in
14 of 24 comparisons. The interval from acceptance to session entry
grew in all 24. Only two replies clearly improved.

The reviewer swapped opposite Lean decisions without changing the
totals. Replay now checks each comparison as well. Keep the shared
signal and leave [#234](https://github.com/davidfowl/wirelab/issues/234)
open.

## 418 · A refused PUT left the key absent

The [seven-store replay](../comparison/boundary/#current-store-policy)
completed 595 cases three times with the same binaries. Kestrel, Go, Node
and nginx stored all 35 uploads. C#, Blood and native Rattle stored
34 and refused one valid extension under the local request policy.
After each 400 and EOF, a fresh GET for that key returned 404 and EOF.

The comparison now requires complete response heads and both close
decisions. It preserves the historical seven-store result and the
later six-store run that stopped before Rattle. The native store
matched its compiler verdict with cached dependencies.

## 419 · A relay can hold the first byte while the origin goes idle

[The relay experiment](../tests/server/admission/prefix_relay/) passed
nine schedules twice on the three public examples. When the relay held
the G, the origin closed the idle connection and the relay sent the
whole second GET once on a fresh connection. When the origin received
the G, the suffix completed the request on the same connection.

On Blood and Rattle the waiting socket became readable before the relay
finished delivering the second response in both runs. The client read
it later. Replay now checks those observations separately. It also
rejects a Blood trace relabeled as Rattle, which used to pass because
both examples have eight slots.

## 420 · Returning upload buffers still left quiet memory growing

[Eight fixed uploads](../bench/soak/rattle/worker_recovery/live_buffer/)
paused one byte short while 20 other clients completed their requests.
Calling the Rattle allocator after all eight successors finished coincided
with a 32,800 KiB drop in resident memory in every one of 36 waves.
During the pause the median drop was 1,666 KiB in the first series and
774 KiB in the repeat. All 12 starts exceeded the quiet growth limit.

Replay used to accept a first connection timestamp of 1 ns. It now checks
that setup, traffic and turnover fit inside the sampling interval.

## 421 · Reserving once lowered peak memory in both build orders

[First-byte reservation](../bench/soak/rattle/worker_recovery/live_buffer/first_slice/)
lowered peak RSS in all 12 pairs of fixed-length Rattle uploads. With
the buffers still live, one worker released no measurable memory in
36 calls on the new build. With incremental growth, RSS fell in 32.

After recovery and cleanup the new build ended at 4,868 KiB in all
four starts. That was still 13.5–14.9% above the first quiet reading.
CPU improved in five pairs at first and two on repeat. Keep the
ordinary collector and both memory limits.

## 422 · A complete report can wait in the pipe

[Sixteen .NET stops](../tests/server/shutdown/mixed_clock/decision/affinity/)
passed, eight while both native compilers advanced. All 32 resumed
writer reports were already queued at the sample. One took a further
10.4 ms to observe. The longest gap from the final write check to the
application observing success came after the compilers exited in each
series. The original second-writer mismatch remains unexplained.

## 423 · Blood can hand back the queue and finish a partial GET

A worker waiting for an accept needs a different wake from a worker
waiting for the rest of a request. In [eight paired handovers](../tests/server/shutdown/handover/blood/)
the replacement answered a queued GET before the first client finished
its head. Direct stop left that client without a reply in every pair.
With preparation the old server answered exactly once in every pair.
A reviewer interrupted both waits in a disposable native build and
the first reply disappeared again.

The [accept model](../tests/server/shutdown/handover/blood/model/)
also caught a worker registering too late to receive the last wake.
The model assumes the poller retains a wake until the worker waits.
Separate [full-listener trials](../tests/server/shutdown/handover/blood/admission.csv)
lost reused GETs on both builds without any shutdown. Keep
[#300](https://github.com/davidfowl/wirelab/issues/300) open.

## 424 · Earlier acceptance still left the front GET waiting

[Two .NET launch series](../tests/server/shutdown/slot_start/front/first_accept/handoff/)
traced the slot serving the front GET. In 1,153 of 1,200 candidate
launches the yield took more than half the interval from acceptance
to session entry. With 128 prequeued requests the candidate accepted
earlier in 11 of 24 comparisons. The client got its reply earlier in
none, later in ten and within the control spread in fourteen.

Removing the yield put the handler or retry timer on the launcher's
stack in the forced schedules. Keep the shipping gate.

## 425 · The idle worker and the client run on different schedules

In [five failed Blood trials](../tests/server/admission/handover/clock/),
three reused GETs went unanswered. Five peers saw EOF before sending.
All eight workers released their slots before the clients woke. In one
case the worker finished its last empty read before even the intended
wake time. Client scheduling alone cannot explain the result.

Lean checked both idle decisions for each peer. A longer wait after a
handover would have ruled out all 16 decisions at those times. In the
native experiment it also pushed a new client's wait from about 150 ms
to over a second twice. We kept the current server and both failures
in the [release decision](READINESS.md#why-each-server-is-still-experimental).

## 426 · Blood made fewer calls than nginx on reused GETs

[Server traces](../bench/blood/syscalls/) counted fewer calls in all
27 Blood/nginx comparisons despite higher Blood CPU in the earlier
scale trials. Blood made one send per response at both sizes. With
100 open connections the Blood/Rattle order reversed in an independent
capture. Keep the CPU question open in [#297](https://github.com/davidfowl/wirelab/issues/297).
The traces cannot price a wait or see the work of copying a body.

## 427 · Our Kestrel comparison ran two different garbage collectors

Kestrel's project type turns on server GC and ours did not, so
[every .NET application here now uses it](../bench/csharp/collector).
It took 12% to 17% less memory with four connections and about 13%
more with 1,000 open. CPU did not clearly change.

The first attempt ran three comparisons at once and nearly tripled
the CPU per request, so we threw it away. The second hinted at 19%
more CPU with 1,000 connections, but two copies of the same setup
differed by 11%. Ten quieter rounds put the difference at 2%.

## 428 · Rattle missed recovery even with 4 KiB uploads

[Two matched captures](../bench/soak/rattle/worker_recovery/live_buffer/body_size/)
changed the size of eight paused uploads on one native diagnostic build.
All 12 small-body starts exceeded the 10% quiet RSS limit. With cleanup
after the replies, all four large-body starts missed too. The other eight
large-body starts kept about 36 MiB resident after the first period.
Their relative increases were smaller even with similar absolute growth.

All 7,776 counted replies passed. Large bodies are unnecessary for this
miss. The three periods leave the cause and longer-term behavior open.

## 429 · Keeping a connection costs somebody else time

In the [Blood admission experiment](../tests/server/admission/handover/window/),
a 700 ms wait after progress kept all eight controlled reuses. When
nobody returned, the next queued client waited 753–858 ms. Our current
listener took 147–159 ms but lost all eight reuses. The earlier
one-second experiment missed every queued deadline.

The candidate passed 66 launches. Lean showed why the remaining
150 ms for scheduling delays and service matters after two poll
allowances. Native Blood agreed on 72 clock inputs and failed when
we changed the comparison at equality.

We kept the candidate out of the library. It used more CPU per reply
in four crowded pairs with competition. In six later groups it never
beat both baseline processes. Measure identical amounts of work next.

## 430 · Equal work did not settle the Blood CPU question

[All 36 launches](../tests/server/admission/handover/window/#does-it-still-cost-more-for-exactly-640-replies)
delivered 640 verified replies each. The 700 ms candidate used 10.9%
less CPU in the median comparison without a competitor and 22.4% more
with one. Two launches of the current binary differed by 32.2% and
14.3% respectively. The comparison counts actual reconnects. A close
announced on the last reply never causes one. Keep the current listener
while we separate worker decisions from run-to-run variation.

## 431 · When does the write finish?

In [two .NET shutdown runs](../tests/server/shutdown/mixed_clock/decision/affinity/completion/)
the longest gap between the final check and application observation
was 80.7 ms. Buffer reset accounted for 78.5 ms of elapsed time. In
the next stop, 53.8 of 57.3 ms passed before reset began. Neither
measurement tells us how long the thread spent on CPU.

All 16 stops passed. Holding the writer after it released its buffer
let cleanup start before the public task completed. The reader saw
the original unexpected report even though the write later succeeded.
Lean bounds when publication was possible. TLC shows why a producer
waiting for the buffer may resume before the writer leaves its lock.
We still lack a trace of the original failure under compiler load.

## 432 · A different idle threshold rarely changed eligibility

[Lean replay of eight crowded Blood launches](../tests/server/admission/handover/window/attribution/)
found 19 eligibility differences in 6,482 checks. One became a first
selection. None led to the final read. The returning-client controls
still caught both expected retirements with the shorter wait.

We ran 100 more processes with worker logging off. All 64,000 replies
passed. With a competing job the two separate builds went from +13.9%
server CPU to −6.3% in reverse order. Changing the wait on one executable
moved the median less than the variation between identical baselines.
The traces cannot explain the CPU cost of another process. The longer
queue wait remains a reason to keep this change experimental.

## 433 · A head start for the worker seldom reached the client

[Deferring the other 127 workers](../tests/server/shutdown/slot_start/front/first_accept/followers/)
let the first .NET worker resume before the broadcast in 530 of 600
full-queue launches. Only 165 complete replies arrived by then. Across
24 comparisons the first reply improved three times, regressed eight
times and stayed within the control spread thirteen times.

The experimental continuation also escaped the simulator's queue.
Two runs failed the accept capacity check. Returning to the captured
context passed all 1,000 schedules. A separate stop control gave every
follower the wrong decision and still returned the expected public
result. Checking each decision caught it. Keep the shipping gate.

## 434 · The right clock can still belong to the wrong peer

[Timing from the last handover](../tests/server/admission/handover/window/gap/)
saved about 300 ms over the previous Blood experiment when nobody
returned and the handover was immediate. Both returns scheduled at
550 ms failed. The waiting client already had its reply before either
return was due. The experiment stays out of the shipping listener.

Two of six handovers followed the client's start. We revised the Lean
budget to charge that delay. An independent reviewer then swapped two
workers' idle starts and recomputed their thresholds. The timing
checks passed with the wrong worker selected. Replay now checks the
oldest observed peer at both selections. It still cannot identify the
socket from the worker number alone.

## 435 · Rattle memory grew again with the same 64 workers

In [two native captures](../bench/soak/rattle/worker_recovery/live_buffer/body_size/workers/)
all 16 quiet memory misses appeared between the first two readings.
During that interval 10–19 more workers handled their first request.
A prediction of 52 KiB per additional worker left 20–24 KiB unexplained
in the independent 4 MiB repeat and 92–100 KiB in the 4 KiB repeat.

All 24 processes then grew another 24–100 KiB without any new worker
handling a request. More workers saw their first upload. Counting those
alone predicted the changes poorly. The measurements cannot assign
resident pages to a worker. Keep the cold limits and measure stacks and
allocator mappings separately.

## 436 · Two clients start their clocks at different times

[Following the sockets](../tests/server/admission/handover/window/gap/identity/)
connected 35 idle retirements and 13 announced replies to the next
occupant. One 550 ms return succeeded after a late handover. We held
the return target fixed and delayed client nine by 200 ms. The Blood
candidate went from 0/8 to 8/8. The current rule stayed at 0/8. All
96 queued clients met the one-second target.

The independent replay accepted handler entry before the client could
send. TLC showed why using send completion as the lower bound would
also be wrong. Replay now uses the client timestamp before the send
call and tests both event orders. How long a client can count on an
idle connection remains an open policy decision.

## 437 · Returning memory made the relative growth check harder to pass

[Two short native Rattle runs](../bench/soak/rattle/worker_recovery/live_buffer/body_size/workers/maps/)
matched a prediction of 2,052 KiB more virtual space per worker that
had handled a request. After all 64 ordinary workers saw traffic,
resident memory rose another 20–100 KiB without any increase in that
group's virtual size. The group includes both stacks and allocator
mappings. The measurements cannot separate their contributions.

All 12 small starts and all four large starts with release after
replies exceeded the original 10% growth limit. The other eight
large starts passed with 32,800 KiB more resident in a separate
group at the first reading. All 7,776 checked replies passed.
Keep the cold and absolute limits. The ordinary server is unchanged.

## 438 · A quiet connection needs no thread

Rattle gave every open connection a thread, so eight silent clients
filled its default listener. Now a quiet connection waits in one epoll
set and a worker takes it at the first byte
([#270](https://github.com/davidfowl/wirelab/issues/270)).

With 1,000 open connections memory fell from 56 MB to 1.6 MB and CPU per
request from 23.0 to 10.1 µs. In a [separate run beside
nginx](../bench/scale) Rattle was ahead on throughput, CPU and memory.

Two things surprised us. Handing a connection to a poller thread first
made 100 open connections slower. Letting the free workers wait on the
set themselves did not. And with a queue of 128, a burst of reconnecting
clients overflowed it and waited a second for TCP to try again, so
workers now empty the accept queue in one go.

A [model](../tla/Room.tla) checks the hand-over in every order. Clients
that are slow inside a request still hold a worker. That is
[#291](https://github.com/davidfowl/wirelab/issues/291).

## 439 · When the test waits before starting the clock

[A uniform 600 ms idle minimum](../tests/server/admission/handover/window/floor/)
protected every scheduled 550 ms return. The old admission test slept
600 ms after filling the listener. Sending the ninth GET immediately
exposed about 500 ms of extra waiting, even with eight silent peers.

Suppressing closing announcements used to produce a silent close.
With a longer minimum, the same altered build produced no close at
all. Its busiest client got 72 replies while another got one. Checking
the first handover reply directly caught the missing announcement.
All 61,440 mixed replies passed on ordinary builds. The CPU comparison
reversed, and fresh p99 was higher for the candidate in both orders.
Keep the current listener.

## 440 · When the two startup controls are too far apart

[Replaying 1,200 candidate launches](../tests/server/shutdown/slot_start/front/first_accept/followers/cost/)
showed that even a zero-latency reply could not beat both controls
by their spread in seven of twelve full-queue comparisons with a
shared reader. The separate reader left room for improvement in all
twelve. Holding later delays fixed and removing the entire registration
time would change one of those results. Removing all time through the
front socket's acceptance would change seven.

These are hypothetical savings. They do not establish a speedup.
Keep both placements, the original decision rule and the shipping gate.

## 441 · A complete third body after a long reset

[Thread clocks around .NET response writes](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/)
recorded a 366 ms reset with 254–359 ms of worker CPU under the clock
assumptions. The post-reset probe itself took 95 ms. Writer 2 succeeded.
The client resumed writer 3 at 961 ms of the shared second. It got all
16 MiB, but the last write check saw cancellation. The first unexpected
report was from writer 1. Neither load compiler had started.

An independent repeat passed all eight stops. Another series passed
its stops but missed a required compiler counter advance. Keep both
failures. The original interruption while waiting for writer 2 remains
unexplained. Use a smaller timing probe before assigning cost to the
ordinary server.

The earlier probe could not always distinguish a 20 ms sleep from
a 20 ms CPU loop. Taking the CPU readings closer to reset separated
them again in the short controls. Keep the wider original intervals
and check the revised probe under build load before attributing cost.

## 442 · A quiet socket keeps the last writer too

[The C# retention probe](../bench/csharp/idle_buffers/) followed the
same 1,000 sockets through several reply sizes and close. A three-byte
body kept two 8 KiB buffers per peer. Changing just the writer's first
rent to 256 bytes reduced occupied managed memory at reuse from 19.39
to 11.82 MiB. The independent round reproduced that saving and reversed
the small-reply CPU result. A 1 KiB reply also needed a second write.
Keep the current writer while CPU is unresolved.

After close and collection, 2.22 MiB of managed data remained in the
ordinary build. Proportional process memory was still 71.65 MiB. A
release needs a recovery deadline and a process budget. Counting live
objects alone would miss most of what the machine still holds.

## 443 · How long do we need the bytes?

[The C# ownership trials](../bench/representations/ownership/) compared
two ways to lend a complete fixed body to a synchronous endpoint.
Keeping the slice on the connection cost 16 bytes even on a split body.
Passing it directly to dispatch avoided that cost. A 4 KiB echo then
allocated 528 bytes instead of 4,768 in the synchronous probe.

On the client, consuming a status line as bytes and transferring the final
trailer array saved 80 bytes on a small fixed response. Reusing a cleared
request head for upload reduced outstanding byte rentals from 24 to
16 KiB while allocation stayed flat. The CPU comparison reversed between
runs. Keep the trials separate from the library until we measure suspended
operations and mixed traffic and check the compiled contracts.

## 444 · What fits now and what could fit after growth

[A smaller initial writer](../bench/csharp/idle_buffers/capacity/)
split a 1 KiB response into two writes. Giving the placement decision
the original 8 KiB allowance let the writer grow only when appending
the body. Lean checked the arithmetic. A second agent reproduced the
20 cases for each passing build and the split on the compact control.

Keeping a client process alive during measurement did not establish
that it still held every socket. The rerun checked one more GET on
each original peer after the sample. All 36,000 returned. The growing
writer used less proportional memory than both controls in all twelve
comparisons. Its 1 KiB CPU result reversed, and its three-byte p99
exceeded both control medians. Keep the library unchanged.

## 445 · Full upload credit can coexist with excess memory

[Native Rattle after #270](../bench/soak/rattle/worker_recovery/room/)
returned all 32 MiB of credit in 720 waves. The first two ordinary
series still missed quiet growth on 29 of 32 full starts. A separate
paired run found that capping vector growth lowered the peak in 14
of 16 full pairs. Eight capped starts still missed growth. Keep the
ordinary server and both memory checks.

The credit probe runs before eight granted uploads send their bodies.
It needs a ninth worker while the uploads keep theirs. The Lean
assignment check explains why these results leave the eight-worker
default open. Two one-byte controls also missed growth in the
independent repeat. Keep #257, #291 and sustained qualification open.

## 446 · A memory parameter costs more when the write waits

[The suspension check](../bench/representations/ownership/dispatch/)
held every combined C# response write until a continuation registered.
Passing a borrowed body separately cost 16 bytes per suspended request,
including routes with no body to borrow. Assigning the response body to
the same parameter after the callback removed that cost. The underlying
input still belongs to the connection until the write completes.

A complete 4 KiB echo allocated about 4,569 bytes on sockets in the
original and 327 with the shared slot. Mixed CPU moved from 8.3% lower
to 8.0% higher on repeat. Final RSS rose on the longer run. Keep the
library unchanged and use the suspension check on future dispatch designs.

## 447 · An unserved client has no first-reply latency

[Six servers under the same offered client counts](../tests/server/admission/handover/comparison/)
showed why a first-reply percentile needs a count of clients who never
got one. With eight slots and 16 clients, the capped Go and Kestrel hosts
had first successes under 47 ms. Half the clients got no reply at all.
All three WireLab servers served everyone. nginx also did so and got
there sooner, but 57 of 74 reuse attempts received no bytes.

This changed the comparison at default settings too. Blood had no empty
response on reuse, yet 115 and 116 of 256 clients never received a reply.
Native Rattle served every client at default. With nine clients and eight
slots it missed two reuses in one round. Keep those attempts in
[#309](https://github.com/davidfowl/wirelab/issues/309). The driver modeled
application travel and cannot locate the retirement decision on the wire.

## 448 · Is the session handoff the reason receipt is late?

[The startup replay](../tests/server/shutdown/slot_start/front/first_accept/followers/cost/#could-an-earlier-session-change-receipt)
made the front session start at acceptance while keeping later costs
and client entry fixed. It changed one of 24 decisions with 128 queued
GETs and five of 24 with one GET. Removing just the observed yield
produced the same win counts. The full queue needs an improvement
beyond this interval for consistent earlier receipt under that assumption.
Keep the listener unchanged and the seeded simulation failures open.

## 449 · Both written reports arrived before a late stop

[The .NET shutdown probe](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/cost/)
received both reports within 151 ms. It observed the stop at
2,787.8 ms, above 2,000 ms. Both compilers advanced during both
reads. The diagnostic discarded its worker dump on that exit path.
We still cannot tell where the rest of the time went.

Delaying the observer after reading the stop line reproduced the
lost trace. The revised capture retains the original failure and
its complete dump. Skipping scheduler reads shortened seven paired
median probe times but left a larger maximum. Keep the control
that failed to separate sleep from spin and its passing repeat.

## 450 · A drained write can follow an idle retirement

[Native Rattle traces](../tests/server/admission/handover/comparison/trace/)
matched 2,371 attempts to 425 sockets. All 50 clients got a reply.
Five reused GETs got no bytes. In four the listener chose retirement
before the client chose reuse. In one the decision fell between the
planned and actual write. All five writes drained locally. An independent
run reproduced both orders. The two original misses remain unexplained.

A fresh GET reached dispatch 4.25 ms after its client stopped waiting.
Keep it pending. Lean shows why a decision before a write rules out
prior delivery, and why even a completed write leaves a later decision
ambiguous. The traces use shared loopback. The isolated repeat with
10 ms of real delay each way remains open in #309.

## 451 · Eight workers can serve eight uploads and still miss recovery

[The credit probe](../bench/soak/rattle/worker_recovery/room/eight/)
needs its own worker. Moving it before the eighth Continue allowed the
default worker pool to serve 12,960 checked replies across two captures.
Keep the separate nine-worker check for zero free credit at eight grants.

The ordinary build exceeded 10% quiet growth in 13 of 16 full starts.
Capping collector growth lowered peaks in 12 pairs and still missed
quiet growth nine times. Two capped runs ended at 34,276 KiB. Their
different first readings put them on opposite sides of the growth
limit. Keep both the cold and absolute limits and leave the server
unchanged.

## 452 · Two ways to observe the same late shutdown

[Delaying the .NET host](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/)
before the stop write produced a 2,243.8 ms timeout. Delaying the
reader after receipt produced a 2,242.2 ms timeout. Both listener
awaits had resumed by 1,016 ms. An independent repeat confirmed
both orders. The two-second check caught both failures.

All eight unforced stops passed. The slowest took 1,610.9 ms after
both compilers finished. The paused transport returned about 376 ms
after the deadline callback. At most 8 ms elapsed from stop line
delivery to the reader's return marker. Keep the original writer
mismatch and the earlier timeout without a worker dump open.

## 453 · Releasing a thousand clients together

[Active clients](../bench/scale/active/) checked 890,000 replies
without reconnecting. Every measured trial finished. Blood's worker
limit excluded the five 1,000-client trials. C# had all 1,000 clients
between write return and reply check in 15 of 100 waves. Rattle
reached 998. Lean exhibits serial and concurrent service schedules
with identical client clocks. These timings alone cannot count
simultaneous handlers.

At 1,000 clients both C# and Rattle finished more GETs per second
than one four-worker nginx series and fewer than its identical
repeat. Keep both controls. Measure dispatch separately and repeat
with dedicated capacity before ranking servers.

## 454 · How much does faster dispatch buy the first reply?

[Replaying 3,600 .NET launches](../tests/server/shutdown/slot_start/front/first_accept/followers/cost/)
showed that a shorter path to the first write would help only some
full queues. The candidate won three of 24 comparisons. Removing the
entire interval from session entry to write start raised that to four.
Capping acceptance to write start at the faster control median raised
it to six. All three additional wins came from the repeat.

This calculation holds later costs and client scheduling fixed.
Measure the reader and transport separately before changing startup.
Keep the gate and the earlier last-handler regressions.

## 455 · The first quiet seconds cost more

[After warming 100 sockets](../bench/scale/idle/), we kept those
same connections open across three two-second windows. CPU use fell
from the first window to the third in ten of ten .NET process starts.
C# went from a median of 145.3 to 3.8 CPU ms/s. Kestrel went from
338.6 to 13.3. The first reading alone overstates later cost.
We have not attributed that change to a runtime component.

The wider comparison checked 530,000 GETs on their original sockets.
At 10,000 connections, one C# peer waited 7.35 seconds between its
warm reply and its next write despite a two-second common pause.
Lean proves that the shared interval only gives a lower bound.
Blood could run the 100-client trials but its worker limit excluded
the two larger sizes. Keep process PSS separate from kernel socket
memory and the RSS recovery gate.

## 456 · Can one worker return memory after a burst?

[Two native Rattle comparisons](../bench/soak/rattle/worker_recovery/room/eight/refund/)
checked 12,960 replies. Both settings returned all credit in 360 waves.
With capped collection, one cleanup at the final full refund lowered
final RSS in 16 of 16 pairs. All 16 passed the memory limits. Without
cleanup ten missed quiet growth. Server CPU per reply rose 4% in the
first series and 31% on repeat. No one-byte upload triggered cleanup.

Counting calls alone accepts cleanup by the first worker. Checking the
old balance from the atomic refund distinguishes the last worker. A new
charge can still arrive before cleanup runs. Compare overlapping arrivals
and the ordinary server before changing the allocator policy.

## 457 · How could every upload pass while the store served old data?

A length check accepts an earlier value of the same size. [Lean](../bench/scale/requests/Fresh.lean)
shows that changing the first byte on each PUT distinguishes the values
in one run. The driver checks the entire GET on the same connection.
It rejected a stale body and a stale final byte in controlled tests.

[All 4,050 pairs](../bench/scale/requests/) matched. One client owned
the key, so this leaves competing requests open. C# and Blood used
more CPU for a fresh connection and GET than both four-worker nginx
controls in every round. The two controls themselves disagreed on
short GETs by more than a factor of two at the median. Keep the
individual rounds and separate client setup from the wait through EOF.

## 458 · A closed socket can still hold up shutdown

[Tracing the paused .NET write](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/exit/)
reproduced two late stops. Delaying cancellation left the transport
pending past two seconds. Delaying slot release let the socket close
at 1,018 ms but held the slot until 2,234 ms. Both timed out again on
independent review. A separate control series failed its CPU clock
bound by 1,373 ns. Keep that failure.

All eight unforced stops passed. The slowest came after compilation.
A diagnostic callback spent 230 ms before its first task sample.
Measure the observer's effect before assigning this delay to the
ordinary server. The original writer 2 mismatch remains open.

## 459 · How late was the reader?

[Two .NET startup comparisons](../tests/server/shutdown/slot_start/front/first_accept/followers/reader/)
kept the full request and reply checks. In one full queue the listener
resumed from its write at 0.449 ms. The client entered its receive at
10.054 ms. The gap cannot be assigned to the server's write.

Using scheduler execution plus runnable wait exceeded the enclosing
interval in 604 of 900 paired full queues. Reading thread CPU directly
made all 900 sums fit. Under additive accounting, some runnable delay
had to fall between write start and receipt in 141 of 450 shared
launches and two of 450 separate launches. The candidate improved
complete front replies in zero of 24 full-queue comparisons across
both series. Keep the shared gate.

## 460 · When is a server warm?

After 20,000 GETs, the [C# tiered JIT thread](../bench/csharp/cpu/)
still used a median 52.61 µs per request. Two windows later it used
0.80 µs. Pool worker CPU fell in only three of the five processes.

The original comparison also replaced about 400 C# connections
per 40,000 GETs, about 40 for nginx and none for Go. Asking all three
to close after 100 exchanges put the counts between 398 and 402.
[Lean](../bench/csharp/cpu/Lifetime.lean) explains why resetting the
counter after warmup can leave a difference of up to three.

C# used more CPU than both references in every first window. In the
third it used less than Go in four rounds and less than nginx in two.
Keep early traffic, later traffic and replacement counts separate.

## 461 · What if the wall clock goes backward?

A [Date cache](../bench/dotnet/date/) that refreshed only when time
advanced passed 1,600 status lines. A one-tick reversal across midnight
caught it serving tomorrow's date. Testing the encoded bytes against the
sampled instant added a requirement that a syntax check could never see.

Equal-second reuse passed that check. Lean proved the model under a
coherent cache assumption. The compiled writer reader still rejected
the changed method, and the small GET showed no consistent CPU saving.
Keep formatting directly into the response buffer. The experiment also
repaired the shared 426 test by configuring an upgrade protocol.

## 462 · Can the shutdown observer delay cancellation?

A [1,200 ms pause in a task sample](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/exit/observer/)
made four .NET stops time out. Inside the deadline callback the pause
delayed forwarding to writer 1. After the host joined the reports,
the listener had already returned at 1,143 and 1,245 ms.

All 16 unforced stops passed around native compiler work. The earlier
230 ms before the first sample did not recur. Keep the original writer
2 mismatch and the 2,787.8 ms timeout open under #235.

## 463 · Was the reader already waiting?

[Waiting for the front receive](../tests/server/shutdown/slot_start/front/first_accept/followers/reader/wait/)
before launching the .NET listener removed 45 late receive entries
in 450 shared-CPU launches with 128 queued GETs. The candidate
accepted earlier in eight of twelve comparisons. Complete front
replies improved in two and regressed in two. Client CPU also rose
with the helper. Keep the current gate and the original reader order
as a control.

## 464 · Can every client succeed while requests go unanswered?

[With 10 ms of packet delay each way](../tests/server/admission/handover/comparison/trace/network/),
all 100 native Rattle client runs got a first reply. Two reuses got
no bytes and five fresh requests were still pending. Three waited
for a slot and two had no recorded accept. One empty reuse drained
locally before retirement. Delivery order remains unknown.

An independent repeat also exposed a flaw in our clock readings.
Sampling one completion twice made the trace disagree with the
summary by 3.13 ms. We kept the failed capture and the 1 ms check,
shared one sample and repeated both runs.

## 465 · When does the last upload matter?

[Seven full uploads and one byte](../bench/soak/rattle/worker_recovery/room/eight/refund/overlap/)
returned all 32 MiB in 216 native Rattle waves. With the capped
diagnostic, finishing the one-byte upload last skipped cleanup every
time. Finishing a full upload last lowered final quiet RSS in four
of four pairs against cleanup disabled and raised CPU in three.

Two fixed starts both passed the 10% check at 1,524 and 26,120 KiB.
Keep absolute readings beside growth. The ordinary server missed
growth on seven of eight starts. Keep #257 open.

## 466 · Does giving back the input array move the cost to the next GET?

[Waiting for socket readiness](../bench/csharp/idle_buffers/input/)
let eight .NET connections hold zero input arrays between requests.
With just the first byte of the next request each needed one again.
Even a cancelled wait needs a replacement because the worker can
still read queued bytes before retirement.

With 1,000 open sockets, the candidate used less proportional memory
than both controls in twelve steady comparisons and six bursts. In the
bursts, paired median PSS fell 13.7% after the replies, while CPU per
GET rose 6.8%. The identical controls varied too much to establish
CPU parity. Keep the current reader. Record client scheduling separately
and check completion percentiles against the bounds in Burst.lean.

## 467 · The C# library now uses .NET runtime async

[Eight rounds](../bench/csharp/runtime_async/) on a quiet host put the
server's CPU per GET 5 to 15% below the generated state machines, with
one exception in 32 pairs. At 16 connections with inline completions it
served about 6% fewer requests per second and p99 rose from 576 to
747 µs. The first trial had claimed a fifth less CPU. .NET still calls
the feature a preview, and the project chose to use it anyway.

Two earlier runs disagreed about the pooling annotations. With runtime
async on, the compiler ignores them. The two builds had the same method
bodies, so the difference between them was noise.

An async method now keeps its own instructions instead of a generated
MoveNext, so the proof extractors read a new shape. Their altered
builds are still rejected. What happens inside `AsyncHelpers.Await` is
[assumed, not proved](https://github.com/davidfowl/wirelab/issues/288).

The CONNECT ordering check had stopped working when HTTP/1.0 requests
without Host were first accepted. Rewriting its
extractor showed that. It reads the current check again,
and its theorem now states the HTTP/1.0 exception.

## 468 · Can a later grant hide a lost cleanup decision?

[Native Rattle](../bench/soak/rattle/worker_recovery/room/eight/refund/carry/)
remembered earlier full bodies in the low bit of a disposable adapter's
credit counter. All 72 enabled waves requested cleanup. When one byte
finished last, final quiet RSS fell against the last-body guard in
four of four pairs. CPU rose in all four. One packed trim start still
missed 10% growth. Keep the ordinary implementation and #257 open.

Independent review found a grant could lose the bit and the next full
return would restore it. A tiny intervening upload exposes that mistake.
Lean checks the projected updates. TLC retains fair overlap that never
restores all credit. Neither result promises eventual reclamation.

## 469 · Can a smaller reader improve p99?

[Starting at 512 bytes](../bench/csharp/idle_buffers/input/adaptive/)
cut proportional memory in all 24 runtime-async comparisons. Median
paired p99 fell 24.1% for steady 1 KiB replies and rose 15.5% for
three-byte replies. On bursts of 1,000 senders it fell 36.0% and
34.2% in opposite orders. The clients also started writing earlier.
Keep the current reader. A faster load generator can look like a
faster server on the completion clock.

The [alternative that returns the array while idle](../bench/csharp/idle_buffers/input/cleanup/)
needed an independent disposal rule. A failed replacement rent left
two other arrays leased. The corrected experiment returns each once
even if disposal runs twice.

## 470 · A slow request needs no thread either

Eight clients that sent half a request could still occupy all eight
Rattle workers. Now such a connection waits like a quiet one and [takes
its bytes along](../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow)
([#291](https://github.com/davidfowl/wirelab/issues/291)). With 160
unfinished requests on 8 workers a new client is served within 50 ms.

The first version made 1 MiB uploads 20% more expensive. It asked the
kernel whether bytes were there before each 8 KiB read, and it gave the
worker back at every short gap. Now a known answer replaces the timeout
call, content earns a short wait, and large bodies skip the 8 KiB
buffer. With four or eight clients they cost 17% to 20% less CPU than
before the change. With 32 clients the CPU is the same and throughput
is about 10% lower.

One of our older checks counted workers by counting uploads in progress.
It stopped noticing a lost worker, because the uploads no longer needed
one. Its handler now reads the body itself.

## 471 · Three ways to avoid temporary storage

[The same endpoint consumers](../bench/representations/gains/) now
exercise three smaller representations
([#315](https://github.com/davidfowl/wirelab/issues/315)). C# saves a
24 B string for the exact root. Blood saves a 264 B allocation when
a single selected field is present. The Rattle compatibility build
saves 4,122 B per exchange for a contiguous 4 KiB field, even when
the application needs its value.

The repeat with short alternating bursts lowered CPU in all six pairs
for a small selected field in Blood and a large one in the Rattle
compatibility build. Longer separate runs sometimes went the other way.
The byte savings are more consistent than the timings. Native Rattle
timing and verification are still open.

## 472 · What if one upload stays charged?

[Overlapping grants](../bench/soak/rattle/worker_recovery/room/eight/refund/interval/)
kept the Rattle budget partly occupied through 21 full refunds. On
the earlier listener a disposable counter requested cleanup after
each eight full bodies and once on restoration. Memory before the
final refund fell in 11 of 12 paired periods against the previous
bit. CPU per reply rose in all four comparisons. The batch counts
cannot separate the eighth refund from the ninth. A serial control
observed the eighth directly.

After #291 the worker receiving the body can change. The ordinary
fc62fa15 build passed all 1,296 replies but missed quiet growth on three
of four starts. One fixed start peaked 1,248 KiB above the smaller
plan. The two chunked starts ended 4 KiB apart and disagreed on
growth. Keep #257 open and follow the grant across a worker change.

## 473 · Where did the slow GETs spend their time?

The 512-byte C# reader moved p99 down 15.2% in one instrumented
comparison and up 21.4% in the next. We kept the stock reader and
[matched the timings](../bench/csharp/idle_buffers/input/adaptive/latency/)
of each GET on both ends. Across the two series, 720,000 timed GETs
and 468,000 warmup and follow-up requests passed.

The server can resume after the client already has its answer. Including
that continuation made 3,059 server spans longer than their exchanges
in the first series. Stopping at write submission gives a nested span.
A Lean proof bounds both remaining intervals assuming a constant clock
offset. Two deliberate client pauses checked the measurement.

In 14 of 18 launches in the second series, over half the slowest 1%'s
total time passed between starting the client write and observing the
first read. That leaves scheduling on both sides and the socket in
scope. We still need to separate those costs before crediting a change
to the server.

## 474 · Can a callback handoff keep the socket thread free?

The [C# scheduling comparison](../bench/csharp/threadpool/latency/)
held the reader fixed on 1,000 connections and ran four senders.
One inline socket thread reduced paired p99 by 69.4% in the first
series and 61.1% in a repeat. One first-series round was 120.7%
slower. The interval before the first observed read narrowed in the
instrumented runs, although only four of eight inline upper bounds
beat both default lower bounds. Lean checked how the common clock
offset affects p99 on each side of the server.

Then one blocking callback stopped all eight unrelated GETs until
release. A disposable build yielded at buffered handler and producer
entry. All eight now completed during each wait, but the tiny GET
allocated about 720 bytes instead of 384. Paired CPU rose 5.3% and
p99 rose 8.3% against the defaults. A later write can still resume
on a socket thread. We left the library unchanged and kept
[#295](https://github.com/davidfowl/wirelab/issues/295) open.

## 475 · Does the cancellation probe still run?

The [startup experiment](../tests/server/shutdown/slot_start/front/first_accept/followers/)
for [#234](https://github.com/davidfowl/wirelab/issues/234) stopped
before compilation after the runtime async change. Its hook still
looked for a property read. The listener now stores the launch task
before workers await it. The probe now records the result of that await.

Two checkouts distinguished all twelve cases. Ordinary and graceful
stop at 2 and 128 slots each exposed the false decision and the missing
broadcast. The missing broadcast stranded followers until the probe
released them for cleanup. This restores a cancellation check on the
experimental launch path. The shipping gate stays in place and the
first queued reply still needs a measured improvement.

## 476 · Was the report waiting while the client read the body?

We sampled the control pipe without consuming a byte during the
[.NET mixed shutdown check](../tests/server/shutdown/mixed_clock/runtime_async/).
On the repository server GC build both compilers advanced around every
loaded read. Two of sixteen stops failed. Both involved writer 3.

In one failure the client had all 16 MiB and the pipe was still empty
at 1,020 ms. At EOF the pipe held both reports. The client read
`interrupted 1` before `written 3`. It had spent only 0.30 ms runnable
and waiting for CPU during read 3. In the other failure it spent
728 ms waiting and saw a short body. Both placements passed in isolation.

An empty pipe bounds publication, leaving the task's completion time
unknown. Keep [#235](https://github.com/davidfowl/wirelab/issues/235)
open for writer 2. The earlier run without the repository GC property
remains separate, including its late observer and missing compiler tick.

## 477 · What happens after the producer awaits a write?

[The one-byte test](../bench/csharp/threadpool/latency/) let a
producer block on a worker while eight other GETs finished. When we
[forced an 8 MiB write to suspend](../bench/csharp/threadpool/latency/reuse/),
the same producer resumed on the single inline socket thread. None of
the eight finished until release. A separate check before returning
from each successful write let all eight finish. Removing just that
check reproduced the stall.

The Lean model captures the difference between starting on a worker
and returning to one after each write. It assumes the handoff works
and says nothing about when a worker becomes available.

Reuse of a completion source lowered allocations against the earlier
session yield in all 16 pairs. Both alternatives still allocated more
than stock. Reuse beat both defaults on p99 in eight of 16 rounds.
Keep the default runtime dispatch and the new backpressure test.

## 478 · Can body credit recover while memory stays resident?

Yes. In [two captures](../bench/soak/rattle/worker_recovery/room/eight/refund/parked/)
one Rattle worker served an independent GET while two unfinished uploads
held the entire body budget. All three servers refused one more byte
before Continue and restored each charge in either completion order.
A controlled release immediately followed by reacquisition escaped
the external samples. The checks cannot exclude a transient accounting
error between GETs.

The same native Rattle binary restored all 32 MiB of credit at every
quiet sample in the separate eight-worker regression. All 1,296 replies
passed. Quiet RSS grew 26.5–63.8% over the four starts. Only one peak
exceeded the smaller plan, by 76 KiB. Keep the 10% threshold. To explain
the retained pages we still need to identify which workers allocate
and release each buffer as requests suspend and resume.

## 479 · Where does a producer catch a failed write?

[One earlier experiment](../bench/csharp/threadpool/latency/reuse/)
checked the thread after a successful write. What happens if the
peer disconnects while the write is suspended? In the
[exception experiment](../bench/csharp/threadpool/latency/reuse/exits/),
that check never ran. With a single inline socket thread, blocking
in the catch held up all eight independent GETs. The default runtime
served all eight. A disposable inline build that also checked before
rethrowing served all eight in both runs.

TLC allowed the same stall after application cancellation. All 24
observed cancellations resumed on workers. We kept that trace in the
model and recorded the limit on what the experiment established.

The server also kept the exchange open when graceful stop arrived
during the pause. After release each disconnect counted once as a
transport failure and each application cancellation once as an
application failure. Neither became a successful response or a host
cancellation. The shipping defaults remain unchanged.

## 480 · What did the executive review cover?

The [26 December review](reports/2026-12-26/) preserves the animated
HTML and 17-page PDF at the time of the assessment. Its source snapshot
was c1233729. Later entries record further shutdown and memory misses.
Use the [current criteria](READINESS.md#production-exit-criteria) for
a release decision. The report adds no scheduled build.

## 481 · Can two identical cancellations mean different things?

In the [queued dispatch experiment](../bench/csharp/threadpool/latency/reuse/queued/)
we stopped a buffered POST while its worker waited. The client saw EOF,
the server counted one cancellation and the body budget recovered.
Removing the cancellation check gave exactly the same observations.
Only the application knew it had been called with a cancelled token.

We added handler entry to the observations. Lean matched all ten guarded
cases and rejected the observed counts from both altered builds. TLC
also showed why a stronger promise fails. An abort can arrive between
the check and the call. We replayed that order in C#.

The performance test kept the scheduling decision intact. With four
senders rotating over 1,000 connections, the version guarding both
writer exits beat both stock p99s in 1/8 rounds for 3-byte replies and
3/8 for 1 KiB, allocating about 32–33 extra bytes per request.
Keep the current defaults. The CPU target in #295 remains open.

## 482 · Can waiting to grow the upload buffer fix recovery?

[Two temporary Rattle builds](../bench/soak/rattle/worker_recovery/room/eight/refund/parked/window/)
passed 24 credit trials. On one worker, moving growth into the read
callback cut parked fixed capacity from 24,576 to 8,192 bytes. With
four workers and time to attempt a read, both kept 24,576. Across
eight separate process starts all 2,592 replies passed, but seven
exceeded 10% quiet growth. The only pass failed on repeat. Keep the
ordinary collector and leave [#257](https://github.com/davidfowl/wirelab/issues/257)
open.

## 483 · Can server CPU fall while clients wait longer?

Yes. With the [same C# server](../bench/csharp/cpu/runnable/) and
1,000 open connections, four senders used 35 µs less server CPU per
GET than one sender and saw 908 µs higher p99, by median paired
difference. The direction held in all six rounds. Client threads
spent more time waiting for a CPU per GET.

We held the sender count at four and changed only Go parallelism.
The p99 difference ranged from −723 to +943 µs. Thread waits overlap
and cannot explain individual slow requests. Keep the original settings.
To locate the delay, match client and server timestamps on the same
tail requests and preserve the early and later windows separately.

## 484 · Was the writer finished when its report pipe was empty?

[Paired .NET shutdown checks](../tests/server/shutdown/mixed_clock/runtime_async/report/)
found seven empty samples at the end of writer 2's body. Four followed
a successful final deadline check and three preceded it. By EOF all
eight traced stops had ten bytes waiting. A full body and an empty
pipe alone cannot identify which step is still pending.

All eight ordinary stops passed. In the traced copy, one stop took
2,097.0 ms and another delivered a short third body. Both failures
remain in replay. The two placements passed twice in isolation.
The original writer 2 mismatch still needs an unforced trace under
build load in [#235](https://github.com/davidfowl/wirelab/issues/235).

## 485 · Does an await do what the C# proofs assume?

Yes, in every case we ran on .NET 11.0.1. The proofs read the call to
`AsyncHelpers.Await` and assume what it does. [A new check](../verification/runtime_await/)
runs all 12 kinds of await the library uses, completed and suspended,
with a result, an exception and a cancellation: 335 cases, each with
tiered and with fully optimized code. It catches 22 altered builds and
fails if the library starts using a kind of await it does not test.

The first version hit [a published runtime bug](https://github.com/dotnet/runtime/issues/135215).
Awaiting a `Task<int>` call as a plain `Task` throws before the method
runs. It is fixed for .NET 12. The runtime accepts all 127 runtime async
methods in our two assemblies, and the check now tests that too.

## 486 · Where does a slow streaming GET wait?

The [matched probe](../bench/csharp/cpu/runnable/tail/) followed the
slowest 200 client exchanges in each of 36 windows. In 34 windows
more than half their combined time elapsed between the client starting
its write and C# observing the read. That interval includes work on
both sides of the socket. The next check is how much of the interval
the client spends inside its write, allowing for a read that resumes
before the write returns.

Even the choice of endpoint mattered. In at least 5,382 of 720,000
timed exchanges the client finished checking the body before the
server recorded producer completion. The server can resume after the
last byte has reached the client.
We used the start of the body write for the nested timing
and proved bounds on the overlap separately.

## 487 · Can a control outlive the behavior it tests?

Yes. [One control](../evidence/check-ext.py) lets a chunk size line end
inside an open quote and checks that only the changed reader accepts it.
It ran against the servers. Once they refused every chunk extension, no
request could show the difference, and the control failed on `main`.
It now runs the clients, which still read extensions in a response.
Only the changed C#, Blood and Rattle clients accept the open quote,
and Lean still rejects the changed C# table (#311).

## 488 · Did a missing accept mean a missing worker?

In the [.NET launch comparison](../tests/server/shutdown/slot_start/front/first_accept/followers/context/),
the simulator checked capacity as soon as its queue drained. Moving
the owner's continuation to the thread pool left only one visible
attempt. Pumping the queue again after publication exposed every
slot. When followers received a false decision, the count stayed
at one. Keep the first failure in both cases.

The stored gate and captured owner each passed 1,000 listener schedules
twice. They differed in how often an idle peer had already replied.
All 24 stop checks distinguished the three decisions. Keep the current
gate until [#234](https://github.com/davidfowl/wirelab/issues/234)
has evidence for first-reply latency and progress to the last handler.

## 489 · Can a response start before the client observes its write returning?

[Yes](../bench/csharp/cpu/runnable/tail/RECEIVE.md). In one loopback
exchange, C# reached body submission by 4 ms. Go recorded the request
write returning almost 16 ms after starting it. Subtracting the whole
write would have assigned a negative wait to the read.

The follow-up bounds the overlap directly. With four senders, the
median share of tail time in the read after the write return stamp
was 51.51–51.88%. With one it was 26.63–26.92%. The pre-read stamp
preceded the send on all 7,200 tail requests. Socket readiness and
runtime scheduling remain unresolved.

## 490 · Did accepting the first connection sooner help?

[Two .NET startup runs](../tests/server/shutdown/slot_start/front/first_accept/followers/context/timing/)
compared a captured owner yield with the stored launch task. With 128
queued requests, the candidate accepted sooner in 34 of 48 comparisons.
In 33 of those 34 the wait from accept to handler grew. Most of the
extra time came before session entry. Only four comparisons improved
the complete front reply, eleven regressed and 33 were unclear.

The independent repeat checked the owner options in the loaded
assembly. A deliberately detached library kept the console label
but failed that check. Keep the current gate. [#234](https://github.com/davidfowl/wirelab/issues/234)
still needs a repeatable improvement or a reviewed startup budget.

## 491 · What if two callbacks block the pool?

[One blocking callback](../bench/csharp/DISPATCH.md) left eight
independent probes responsive with the default .NET pool. With two
blocking callbacks, [four of eight probes](../bench/csharp/cpu/readiness/)
missed 500 ms. In one longer trial the socket had bytes by 0.095 ms
and the read resumed at 935.286 ms. The measurement separates a late
read from a late client send. It cannot identify the scheduler event.

The fixed two-worker model stalls without an external release. Both
async waits and bounded dedicated threads let every measured probe
finish before release. The [C# example](../examples/blocking/) tests
whether HTTP itself can carry that release. Reserve capacity for the
dependency and refuse excess work. Keep the server defaults and the
[CPU comparison](https://github.com/davidfowl/wirelab/issues/295) open.

The first recovery check admitted one more job. A [deliberately lost
slot](../bench/csharp/cpu/readiness/#would-a-lost-slot-pass) still passed.
Requiring a second full batch exposed the missing capacity.

## 492 · How many late requests never got to start?

With two synchronous waits, [3,403 of 4,096 scheduled requests](../bench/csharp/cpu/readiness/mixed/)
were still behind an earlier reply at the 500 ms deadline. A second
build found 3,304. Measuring from send alone hides that backlog.
The synchronous server used less CPU per exchange and missed the
most deadlines. All replies eventually arrived.

Use the planned start, the previous reply on that connection and
the actual send to separate backlog from client delay. Moving a single
miss between those categories preserved the totals. The Lean replay
caught the change. Its theorem covers sequential connection timing.
Runtime progress and sustained throughput still need separate evidence.

## 493 · Does a closing connection still count?

Yes, in all three client pools, and no library code had to change. Each
[test adapter](../tests/library/client_pool.py) can now hold a close
open. At the maximum nothing else opens until the held close ends, for a
connection that was retired, expired, stale or never answered (#290).

[Six altered pools](../evidence/check-client-pool.py) free the place
first, two in each language. The first version of the test missed two.
In Blood, the request that closes an expired connection is also first in
line, so the early place came back to it. That mistake only shows when
the pool holds a second connection that is still good.

## 494 · When is an idle worker worth starting?

[Four pairs of 32-slot hosts](../bench/csharp/cpu/readiness/standby/)
used 753–1,080 KiB less proportional memory after warmup by waiting
to create workers. Median time to first use rose from 4.167 to
7.631 ms. Keep eager startup for the two-slot example. Applications
with rarely used capacity can opt in to [on-demand startup](../examples/blocking/).

Size workers from outstanding reservations. Two callers can both see
an empty queue before either publishes. The TLC control missed one
worker at state seven. The first compiled tests checked recovery but
never asked whether an idle thread still held its previous callback.
The new one-worker check exposed that gap. Both modes now release the
completed callback and restore the original worker context.

## 495 · What happens when callers outnumber connections?

Our thread-based pools lose their lead. [Six client pools](../bench/clients/pool/)
sent small GETs to one origin. With a connection for each of 64 callers,
Rattle used 12 µs of CPU per request and Blood 18, against 24 for Go.
With the same callers on 8 connections Rattle rose to 45 and Blood to 36,
while Go stayed at 23. A waiting request holds a thread in both. That is
the likely cause and #320 is there to test it.

C# was level with `HttpClient` at all four levels and behind Go whenever
requests ran at the same time (#271).

## 496 · Can a full worker pool release itself over HTTP?

[All 256 rounds](../bench/csharp/cpu/readiness/standby/saturation/)
filled 32 application slots, refused excess work and then released
all jobs through the same listener. The probes reused each connection
across 503 and 200 responses. Spare listener capacity mattered.

Every reply eventually arrived, but 264 probes missed their 500 ms
window. At the deadline, 86 were behind earlier replies, 37 were
eligible to send, and 141 had started without a verified response.
Releasing the jobs after all probes finish cannot establish timeliness
by itself. Keep the planned deadline in the replay.

Both modes kept all 32 workers after the first burst. Memory rose in
all four runs. The next question is where it levels off under repeated
load and how much remains after the connections close.

## 497 · A quiet connection needs no thread in Blood

Eight silent clients filled a default Blood listener, and four CPUs
could never hold more than 190 connections. Now 512 can stay open on 8
workers ([#270](https://github.com/davidfowl/wirelab/issues/270)).
Rattle's design does not carry over, because a Blood poll set has one
owner. [The workers take turns at watching](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection).

The first two versions had a thread that only watched. They were slower
than a thread per connection, because each request crossed between
threads twice. Counting futex calls showed why: 5.9 for each request. A
worker that serves what it finds avoids most of that.

The [model](../tla/Watch.tla) found a bug that every test had missed. If
all other workers were blocked, the one that watched could leave a
request in the queue until some client happened to send. A socket test
then showed the same on the real server: 16 requests at once with one
free worker timed out. Now a worker empties the queue before it watches.

Large replies became slower, and a slow request still holds a worker.
[The numbers](../bench/scale/README.md).

## 498 · The cost of counting threads

We wanted to know why [the C# blocking example](../bench/csharp/cpu/readiness/standby/saturation/RETENTION.md)
kept growing. We ran four waves in each process, closing all sockets and
waiting two seconds between waves. The code sampling threads and working
set between rounds allocated 15.78 MiB in the server. Asking the client
to read those counters from Linux brought that down to 13,200 bytes.
In-round allocations stayed close to 60 million bytes in both runs.

Even after disposal and full collections the externally measured host
held 60.48 MiB of proportional resident memory. The managed estimate was
0.59 MiB. In a separate run, collecting after the second wave cut the
managed estimate by about 12 MiB while resident memory barely moved.
Keep these quantities separate when comparing runtimes.

The three processes completed 222,540 exchanges. Of the 196,608 probes,
261 missed the original deadline, including 100 that had yet to send.
Lean replayed the schedule and deadline accounting. These short runs
leave steady-state memory and the cause of the remaining latency open.

## 499 · Why did a waiting request sleep three times?

It was woken too early. When callers outnumbered connections, the
[Rattle and Blood pools](../bench/clients/pool/#what-does-a-waiting-request-cost)
notified the next request while they still held the lock. It woke, found
the lock taken and slept again. Counting context switches showed 2.8
sleeps per request in Rattle and 2.4 in Blood, where taking turns needs
two.

Both now free the lock first. Rattle fell from 49 to 30 µs of CPU per
request and Blood from 39 to 32. Both pass Go on throughput and p99, but
not on CPU, because a waiting request still holds a thread. An altered
pool that forgets the wakeup now fails. The old test would have passed
it, because its wait was short enough to end by itself (#320).

## 500 · How long should Blood wait for a returning client?

With eight slots full, one client finishes its last request and a
ninth takes its place. A tenth client is waiting. In [ten trials on the
shared watcher](../tests/server/admission/handover/window/watch/),
the tenth had its entire reply before the oldest idle client tried
another GET. That client lost its turn ten times.

A 600 ms minimum idle interval **only after a handover during that
interval** preserved all ten returns. Without a return the next client
waited another 404 ms. Keeping a full second instead missed both
one-second deadlines. Lean checked the threshold decisions against a
separate diagnostic build. The proof assumes enough time for the
watcher to run and the reply to finish.

The original load comparison lost one reused request. A repeat without
compilation lost none and the CPU ordering reversed between rounds.
Keep the current default pending larger listener and sustained tests.

## 501 · How many clients are waiting when the listener is readable?

One is enough to make it readable. With all 512 slots occupied,
Blood used that single observation to retire 64 idle connections.
Waiting longer after a previous handover made no difference in a
fresh room.

We tried [filling each vacancy](../tests/server/admission/handover/window/watch/batch/)
before deciding whether to make another. Across 468 arrivals this
preserved 556 more connections that answered a further GET. A ceiling
of 32 attempts made bursts of 33 wait about 300 ms. Raising the ceiling
to 64 kept the same connections and brought the wait back to 150–154 ms.

Lean bounds closures in a turn with fixed demand. The experiment
checks the set of closed sockets. It cannot establish closure order
or pair each vacancy with a particular arrival. Keep the live policy
unchanged until the candidate faces sustained traffic and peers that
leave while the watcher is deciding (#303).

## 502 · A slow head needs no thread in Blood

Eight clients with half a request head could still hold all eight Blood
workers for ten seconds. Now the head [waits with its
connection](../spec/CONNECTIONS.md#what-if-the-request-itself-is-slow)
([#291](https://github.com/davidfowl/wirelab/issues/291)). With 160
unfinished heads a new client was served after 42 ms, and whole requests
cost the same as before. The change removed the handle that each worker
needed to be woken from a slow head.

One altered build passed every test: a scan that misses the end of a head
when it arrives in pieces. It does no harm, because a parse follows at
each end of a line and finds the end too. We dropped that build.

## 503 · Eight clients leave. Did the server need to retire anyone?

The answer changed when we moved those departures by 200 ms. On a
full 512-slot Blood listener, eight newcomers sent a GET. When eight
original clients left 20 ms later, both builds kept every other socket.
At 220 ms all eight newcomers already had their replies. They needed
places before the others left. The current watcher had retired 64
connections and the experimental one had retired eight.

[Lean and TLC](../tests/server/admission/handover/window/watch/batch/traffic/)
helped separate two questions. How many sockets had to leave, and did
the watcher refill each vacancy before making another? The client can
check the totals. It cannot distinguish eight retirements followed by
eight admissions from eight alternating pairs.

Over 30 waves the candidate kept 1,032 more GETs on existing sockets.
It used more CPU per GET in all four comparisons at this load. Varying
the idle pause changed which build had the slowest arrival. Keep the
live watcher unchanged while we measure the CPU cost and check the
order of events on the server (#303).

## 504 · The same socket counts can hide a different order

We [recorded the slot number](../tests/server/admission/handover/window/watch/batch/traffic/phases/)
after each retirement and successful admission in five Blood bursts.
Every one of 110 retirements was followed by an admission into the
same slot. We then moved a second retirement ahead of the first
admission. The slot lists, counts and timestamps still matched.
Lean rejected the order. These traces cover fixed demand. Clients
leaving voluntarily still need a different argument.

The earlier CPU result also needed a control. Was current cheaper
because more of its slots were empty by the time clients came back?
We varied the order of restoration and reuse. We also held the same
448 active clients and varied only the silent ones. Neither explained
the difference consistently. Refill cost less CPU per GET in the
long series and more in the short pairs. Keep the live rule unchanged
pending a more stable CPU comparison (#303).

## 505 · The busiest worker changed while we measured

We tried to [profile the store](../bench/blood/profile/) by following
the nginx worker that had used the most CPU through warmup. It once
produced zero samples during the next 20,000 checked replies. We changed
the harness to follow all four workers and kept the idle ones visible.

Blood used less CPU than nginx in all ten 100-open pairs. At 64 KiB
it used more in eight. Among 849 Blood samples for that reply, 428
landed on send paths, 136 on synchronization and 22 on parsing.
Separate timing runs also showed high runnable delay. Next isolate
the store copy from the socket write. The native Rattle control is
older and has no stack profile here. No server or release gate changed
(#297).

## 506 · Five wins turned into five losses

We [moved a 64 KiB copy](../bench/blood/profile/copy/) outside a mutex
and measured the same bytes with one sender. Keeping the copy inside
the lock used less CPU in every pair. We reversed the launch order
with the same binaries. Keeping it inside now cost more in every pair.
The four-sender result changed direction too. The measurements do
not justify changing the mutable store.

Prepared immutable responses ended 504–512 KiB lower in process PSS
than direct copies in all ten large-reply pairs. This includes memory
the allocator kept. A prepared response skips handler dispatch and
still uses the normal encoder and write deadline. The timing client
caught a change to just the final byte. CPU and latency remain open
in #297.

## 507 · Seeing contention through the latency noise

One Blood host [alternated two lock scopes](../bench/blood/profile/copy/paired/)
and ran a control with identical code under two labels. With four
senders, copying 64 KiB while holding the visibility mutex pushed
mean callback entry to 2,323 ns across the three inside labels.
Copying after release took 48 ns to enter. With one sender both
averaged 48 ns.

The uninstrumented control still swung by hundreds of microseconds
at p99. Keep the evidence local to this mutex. The mutable store
would need a stable snapshot through replacement before using that
shorter critical section. No release threshold changed (#297).

## 508 · A faster lock can still lose a request benchmark

The [mutable Blood experiment](../bench/blood/profile/copy/snapshot/)
retained a version under the mutex and copied it after unlocking.
The 64 KiB median p99 fell from 1.46 to 1.26 ms. Yet only three of
six pairs used less CPU, five small-reply p99s rose, and the 1 MiB
median p99 rose from 6.29 to 7.18 ms. Keep the simpler store (#297).

Two readers finished the right 1 MiB version across each replacement
and then got the new bytes on the same sockets. A deliberately stale
store failed. A serialized server could still pass, so keep this as
a check on application behavior. Concurrency needs its own evidence.

## 509 · Which change saved the memory?

The [direct Blood writer experiment](../bench/blood/profile/copy/snapshot/DIRECT.md)
kept the selected version alive through the paired socket write. With
1 MiB replies the median end PSS fell from 11,207 to 3,136 KiB against
staging the same selection. The difference repeated in all eight rounds.
At 64 KiB the direct writer beat the current handler on p99 seven times
but beat the staged snapshot only twice. Keep it experimental (#297).

A reply can have the right length and splice bytes from two versions.
Lean rejected the rule that lets PUT replace outstanding bytes. A native
test caught an ignored write failure and checked release after the error.
The model assumes a stable reference. The tests sample its lifetime
and leave cancellation during partial output open.

## 510 · Readers can pin different versions of one key

Six slow readers all asked for the same URL. With one shared version,
[direct writes](../bench/blood/profile/copy/snapshot/PRESSURE.md)
saved about 6 MiB against staging. Interleaving six PUTs left a different
version behind each reader. Median savings dropped below 1 MiB in both
runs. Budget for the number of live versions, even with one key.

Pausing a client by itself says little about server progress. Sampling
both TCP queues showed incomplete handoff on all 432 large replies.
A separate native cancellation test stopped during an 8 MiB GET, checked
the exact prefix through EOF and observed the extra reference released.
The second pipelined GET never ran.

The [combined test](../bench/blood/profile/copy/snapshot/replace_tests.blood) completed an HTTP PUT on a second
connection before cancelling the old writer. Its reference count fell from three to
two to one, leaving just the test's observation reference. A store that
acknowledged PUT without installing the new value passed the standalone
cancellation test and failed this one. The order of events determines
which mistakes a passing test can rule out (#297).

## 511 · A smaller read can leave the same allocation

The [Rattle read experiment](../bench/soak/rattle/worker_recovery/spare/)
used spare vector space before asking for more. It improved GET p99
in both first runs and lost both repeats. All eight uninstrumented
starts exceeded the 10% quiet memory growth limit. Keep the original
collector (#257).

Across 126 fixed uploads in separate diagnostic builds, every 4 MiB
body ended with 7.5 MiB of capacity. Lean gives a conditional explanation.
Once three full direct reads bring the vector to 120 KiB, each subsequent
growth doubles capacity. A 4 MiB body must cross the 3,840 KiB boundary
even if later reads are short. Changing when a read grows the vector
cannot change that last step. The counters record final capacity,
while the starting sequence remains a model assumption.

## 512 · Cutting 3.5 MiB of vector space did not fix recovery

The [last-growth experiment](../bench/soak/rattle/worker_recovery/last_growth/)
kept the read sizes and capped the vector when doubling would exceed
a fixed Content-Length. Lean proved the modeled bound across arbitrary
partial reads and parks. Native 4 MiB uploads finished with 4 MiB of
capacity instead of 7.5 MiB. An 8,193-byte case caught the need to
apply the same policy to buffered appends.

Each build missed quiet memory recovery in seven of eight starts.
The candidate exceeded the smaller peak plan once and improved GET
p99 in just two of eight pairs. All 5,184 checked replies succeeded.
Keep the ordinary server. The proof covers one vector's capacity.
Process memory after it is released is still open under #257.

## 513 · An idle worker can still own a cleanup obligation

[Returning unused pages after an idle wait](../bench/soak/rattle/worker_recovery/idle_return/)
reduced median final quiet RSS from 30,118 to 2,148 KiB across eight
matched starts per build. In a separate single-worker test an 8 MiB
unmap appeared in a trace. The untraced RSS drop was 4,100 KiB. Mapping
size, live request credit and physical memory each answer a different
question.

Keep this result experimental. The new policy missed the quiet growth
limit six times. CPU per reply rose in five pairs. TLC found both
workers able to begin cleanup before a request arrived. A modeled
atomic reservation kept a worker available for that arrival. The
native policy has no such reservation. The next test must cover
worker availability during reclamation, including the single-worker
case (#257).

## 514 · Reserving a worker has a cost

[The native reservation experiment](../bench/soak/rattle/worker_recovery/keep_one/)
turned the two-timeout TLC trace into a third-connection test. Our
first marker fired on a guest visit. A worker can park that socket
before reading it. We moved the marker to an advance in the session
index after a successful response send. This distinction matters
whenever a test claims progress.

Lean proves that cleanup alone cannot consume the last counted
worker. With one worker it also proves why this policy never cleans
up. In 36 eight-worker starts all 11,664 replies passed. Against the
ordinary server the guard lowered median final quiet RSS from 31,602
to 1,932 KiB. Median worst-period steady GET p99 rose from 15.36 to
20.27 ms. Eleven of twelve guarded starts missed quiet growth. Leave
#257 open and keep the server unchanged. To explain the tail, record
client scheduling and server progress for the same requests.

## 515 · A request can wait without a thread

Blood and Rattle now each have [a second client pool](../spec/CLIENT-POOL.md#how-does-a-request-wait-without-a-thread)
in which one loop owns every connection (#321). With 1,000 requests
waiting 100 ms each, Rattle went from 1,001 threads to two. Blood's
runtime had been running only about 253 of them at a time. We kept the
blocking pools, because one caller on Rattle's costs less than half.

Blood cannot store a closure, so results arrive in a callback of the
call that runs the loop. That also saves a hand-off, and makes it the
cheapest client we have measured. The parser stays the same in both.
The new code finds the end of a section and then calls the old one.

One altered build got away at first. It kept the connection of a
dropped request, and the exchange timeout closed it before the test
gave up. The test now asks for a prompt close. A new Blood test found
a waiting request reported as closed when its task was cancelled.

## 516 · We measured the compiler, not the client

We had published that our C# client pool was behind Go on CPU. The
benchmark gave .NET 20,000 requests of warmup, and it was still
recompiling hot code in the measured part. With 200,000 requests C#
[takes less CPU than Go](../bench/clients/pool#why-did-net-look-slower-before)
at 8 and 64 callers. The number for one connection moved much less.

The clue was a cost that rose from one caller to eight, although the
work per request stayed the same. Vary the warmup before explaining a
number. We also tried an epoll loop of our own under the C# client. It
gained little over .NET's sockets, so we did not build it (#271).

## 517 · What did we time?

The [two executables](../src/#which-server-am-i-looking-at) can both
echo the same binary POST. Put `GET /health` behind it on the same
connection. The fixture returns 200 and the example returns 404. In
all three languages a deliberate substitution passed the echo and
failed on that second response. Check the application boundary before
drawing conclusions from a protocol test.

Blood now keeps routing decisions on the fixture. Moving those fields
out of the request changed the offsets in the compiled Upgrade checks.
We updated and replayed the affected IR checks. Rattle separates the
route plan from the socket adapter and excludes both from the library
target. C# shares the session source. The other two still run separate
fixture loops, so test the public listener directly for scheduling and
connection reuse.

That distinction mattered in the [store comparison](../bench/history/#does-every-get-exercise-the-same-application-work).
We timed a GET that never looks up a key. Two handlers still locked a
map before recognizing it. Moving that decision ahead of storage made
the work more comparable. At four clients Blood's throughput, CPU and
p99 improved in both passes. An unchanged Rattle build also varied by
nearly a factor of two. Keep the old measurements and record the order,
warmup and trial lengths alongside the new ones.

## 518 · When may the client send the body?

The two original echo pipelines sent everything in one write. A server
could wait for content before replying 100 and still finish both. We
added a client that withholds content until the blank line ending the
interim response. A closing GET follows the upload on the same socket.

The [TLA+ model](../tla/ContinuePipeline.md) exposed two different
mistakes in controlled variants. A server waiting for content deadlocked
after consuming the request head. A client sending content immediately
after the status line could still see the expected responses in order.
Removing just the grant rule let that client pass every remaining check.
The waiting rule belongs to this particular client profile.

All six programs at a7eba2d9 passed the [48 schedules](../conformance/#can-the-client-wait-for-100-continue).
Reviewer `address_blood` repeated the 288 exchanges in another checkout
with the same binaries. Swapping the expected application in either
direction failed on the successor for every language. The model counts
encoded bytes and assumes a fair, reliable channel. It cannot establish
that the fixture and application use the same session implementation.
That work remains in #323.

## 519 · Change the client order, move the wait

The [worker experiment](../bench/soak/rattle/worker_recovery/progress/)
gave each small GET a marker shared by both sides. The driver creates
twenty GET tasks beside six large uploads. Its old stopwatch starts
when the task runs. With uploads first, one request waited 111 ms to
start and then took 8 ms to finish.

We made the six upload tasks yield once. On the ordinary diagnostic
server the median timed GET rose from 1.98 to 36.65 ms. The median from
scheduling through verification went from 33.01 to 37.01 ms. All 2,880
GETs in the second series spent over half their timed interval between
the server recording a successful send and the client reading the head.

Lean shows how identical client observations can hide arbitrarily
different times to dispatch. We need both clocks and a separate driver
for steady traffic. The guard still missed the quiet growth limit in
12 of 16 starts. Keep the original thresholds and leave #257 open.

## 520 · What does “during six uploads” mean?

In the [separate driver experiment](../bench/soak/rattle/worker_recovery/progress/#do-gets-run-under-the-same-load-in-separate-processes)
2,840 of 2,880 GETs overlapped an upload. Zero started with all six
checksums outstanding. Even queuing the signal behind the six writers
only got us to 791.

The third schedule saved each final payload byte until all 20 GETs
in the wave were verified. All 2,880 finished inside the six pauses.
Lean relates that client interval to server dispatch and send entry.
It cannot tell us how many workers were processing uploads.

Holding back a byte makes a repeatable progress test. Keep the free
running traffic for performance comparisons. The guard cut median
final quiet RSS from 36,082 to 2,338 KiB in this control and failed
the original growth check in all eight starts. No server change.

## 521 · What has passed on the way to release?

The [dashboard](https://github.com/davidfowl/wirelab/tree/soak-history)
now pairs each criterion with a result and the remaining work on a
candidate. Blood and Rattle each served 320 connections on eight
workers in the [socket test](../tests/library/quiet_connections.py).
The default limit is 512. These numbers answer different questions.

Replaying [the December 27 soak](https://github.com/davidfowl/wirelab/actions/runs/52050410983/attempts/1)
showed 4,026,373 checked replies for C# and 2,593,956 for Blood. The
[reporting check](../bench/soak/dashboard/test_record.py) caught a
removed criterion and a dropped failure. Changing 374 schedules to
375 passed. Reviewers still need to check the figures against the linked
runs. No release decision changed.

## 522 · The load generator has to prove its part too

We ran the [same progress test](../bench/soak/held/) on three
unmodified public libraries. The upload writer keeps one byte back on
each of six connections. A separate process checks twenty small GETs
before the writer releases those bytes. Lean checked the resulting
19,440 interval containments and rejected a one-nanosecond early resume.

All three served every GET in the required window. Native Rattle used
the least median active server CPU per counted reply in both framings.
Blood had the smallest final quiet footprint. The test includes large
body checksums, startup effects and client pauses. It measures one
schedule with spare capacity.

We skipped forced collection for all three. Quiet RSS grew over 10% in
16 of 18 starts. The C# thread count also exceeded the allowance in two
chunked starts. Keep these local limits and distinguish startup growth
from long-term retention in follow-up work.

## 523 · A new baseline can hide a thread increase

In the [C# repeat](../bench/soak/held/threads/) we counted the same
threads immediately before and after each of 48 quiet observations.
The net increase across eight processes was 40 pool workers and 13
GC threads. Seven processes exceeded their original allowance and
none returned within it by the end of the second batch.

If we had reset the allowance to the fourth observation plus four,
every repeat would have passed the thread check. We kept the original
baseline. An increase during startup and a leak can both produce
rising counts in this short window. The thread labels alone tell us
neither the cause nor how long those threads will stay.

## 524 · The smallest C# startup footprint still grew under load

The [deployment comparison](../bench/deployment/) took the same .NET 11
store through four publishing options. Native AOT used 6.25 MiB before
the first HTTP request, below four-worker nginx at 8.19 MiB. With 1,000
warmed connections after 20 waves it used 36.17 MiB beside nginx at
8.78 MiB. Changing how the application ships leaves most of the cost
of serving those connections unexplained.

We included Blood despite an older benchmark's worker limit. All three
public libraries served the same workload. Repeating the identical C#
build kept the final memory reading within 3% in every pair. Its p99
latency varied by more than a factor of five in one pair. This is why
we can report a repeatable memory saving while leaving CPU and latency
claims open.

## 525 · Count the system calls first

Our C# client sent a POST in two calls and read 64 KiB in ten. A
profile had only said "sockets". [Counting calls](../bench/clients#which-system-calls-does-a-request-need)
beside hyper and `HttpClient` showed both in a minute. Now one call
sends the POST and four or five read the reply (#271). Rattle and Blood
have the same work waiting (#328).

Reading straight into the body would hide bytes sent past the end. The
last 4 KiB therefore go through the ordinary buffer. Seven altered
builds test this. The first version of the test missed a reply cut in
the middle, because it only ever dropped the last byte.

One run said the new POST cost 19% more. Nine more rounds said the same
as before. We publish both.

We had also written that .NET cannot go below Go's memory. With Native
AOT and a 1 MiB first generation the client peaks at 9.8 MiB, Go at 13
([#299](../bench/clients/memory#how-small-can-it-get)).

A refactor for #321 had broken an altered-build check we did not rerun.
After moving code, search the check scripts for the old text.

## 526 · A grant follows the request across workers

At 83a89442 the [Early Hints check](../tests/server/hints/rattle_model/)
stopped before Lean ran. Another writer now had the same expiry test.
Restricting both lookup and mutation to the reviewed loop preserved its
digest and all 64 decision combinations. The earlier 100 guard had
changed too. A worker can now resume another worker’s admitted upload.

At a limit of one, an upload granted a 100 must get no second 100 and no 103.
Dropping the first-visit guard still produces the expected refusal of
the hint. Counting grants as well catches the duplicate. Forgetting the
debit instead permits a callback. Lean checked all four combinations
and proved the budget for any finite number of resumes, assuming one
initial visit, stable parsed head and successful grant. Both verification
modes run the [source projection](../spec/EARLY-HINTS.md) for #330.
It leaves replay of the head and native execution outside the proof.

## 527 · One arrival, one retirement?

When clients left independently, the [Blood watcher trial](../tests/server/admission/handover/window/watch/batch/departures/)
saved 586 existing connections. Each answered another GET. For 82 new
clients per build, the ordinary watcher closed 640 sockets. Refilling
a vacancy before choosing again cut that to 54. All 164 arrivals on these
builds finished under 173 ms. On eight slots the same candidate
protected all ten returns but raised the no-return wait to 652 ms.

A retirement followed by a voluntary departure can leave a spare slot.
Swap those events and the retirement is unnecessary. Lean checked the
observed order in a separate instrumented build. TLC caught stale checks
of both demand and occupancy. Earlier CPU comparisons reversed during
reuse. Keep [#303](https://github.com/davidfowl/wirelab/issues/303)
open until the listener change can be integrated and verified.

## 528 · One thread waits and serves in C#

The C# server cost three to four times nginx's CPU for a small reply. We
knew why: .NET reads a socket event on one thread and continues the
request on another. A loop of 40 lines that waits and answers on the same
thread cost 6 µs per request where our server cost 36, so the runtime was
not the limit.

The listener now has [its own epoll loop](../src/csharp/SocketWatch.cs) on
Linux, built like the watch in Blood
([#295](https://github.com/davidfowl/wirelab/issues/295)). Once .NET has
compiled the server, a small reply costs 13.0 µs instead of 37.7. One nginx
process took 12.7 in the same run.

**What went wrong on the way.** The first version was barely faster. A
second thread takes over when the first is stuck for a millisecond, and
the pool then serves everything for a while. Compiling a method, or losing
the processor, also takes a millisecond. The server spent most of its time
in that fallback. Now the second thread asks the kernel whether the first
one is asleep.

**What got worse.** In the first second of a process, small replies are up
to 6% slower, while .NET is still compiling the server. We measured this
and left it. Memory did not change.

One rule needed no code. We reset a handler's context after each request,
as the thread pool does, and no test could see a difference without it. The
async methods already keep it to themselves, so we removed the reset and
kept the test.

## 529 · The other 8 KiB

A pending read explained only half the buffers. After a small GET,
[heap inspection](../bench/deployment/heap/) found one 8 KiB input and
one 8 KiB response array on each of 1,000 C# connections. After disconnect
the remaining 140 arrays were all in the pool.

On the new Linux watcher a suspended zero-byte read let us return the
input and cut median quiet PSS from 55.8 to 48.2 MiB. Releasing the
completed response too brought it to 38.2 MiB. That version had the
highest active p99 across four rounds, 64.6 ms against 49.5 and 40.7 ms
for two runs of stock. Keep the library unchanged. Repeat the reader
alone under sustained load before deciding [#296](https://github.com/davidfowl/wirelab/issues/296).

## 530 · One tick before a Blood watcher can choose

At 599,999,999 ns an idle peer can still be protected by a handover.
Skipping that peer can cost a younger client its connection. Waiting
an extra tick at 600 ms also changes the decision. The [native check](../tests/server/admission/handover/window/watch/batch/departures/boundary.py)
runs the generated refill watcher’s selection and budget functions on
tables with ties, empty seats, closing peers and unfinished heads.
Lean supplied 75 timing decisions and 201 budgets. Five altered
functions diverged. A second checkout reproduced the result.

These checks cover sampled tables. They leave the final readiness poll,
live integration and the full server suite open for [#303](https://github.com/davidfowl/wirelab/issues/303).

## 531 · How does a 4 MiB upload keep nearly 8 MiB?

A fixed-length upload can finish with 8,384,704 slots because
the Rattle vector doubles when another read needs space. In
[the native experiment](../bench/soak/rattle/worker_recovery/size_class/)
we asked for the charge once when growth would enter a large
allocator class. With six uploads paused, this eliminated all eight
quiet growth misses. The turnover comparison exposed five failing
launches out of eight. A 258,047-byte chunked upload also asked
for 4 MiB instead of 262,144 bytes.

Returning unused pages when the last full upload restored credit cut
median final quiet RSS in a second comparison from 33,650 to 4,352 KiB.
The driver printed 10.0% in one run and correctly failed it. The rise
from 4,784 to 5,264 KiB was 10.033%. An unfinished one-byte chunked
upload kept the same cleanup guard from firing during overlap.

Waiting for actual input before the large fixed allocation still missed
both a rotating fixed run and a rotating chunked control. Keep
[#257](https://github.com/davidfowl/wirelab/issues/257) open. The
shipping collector has not changed.

## 532 · Does a faster socket setup help the first queued client?

In [720 fresh .NET 11 processes](../tests/server/shutdown/slot_start/front/watch/),
portable sockets got from accept to session entry clearly sooner in
17 of 24 matched groups. Only one group showed a clear improvement
from first send to complete reply. Starting the Linux watch before
offering the listener shortened that wait in four groups, but increased
time from process launch to first reply in six.

Only one of the 48 groups improved client wait, total startup time
and last handler entry together. None did with a full queue. Build
competition changed during the run. Keep the default listener and
[#234](https://github.com/davidfowl/wirelab/issues/234) open.

## 533 · Wait before renting

A zero-byte read can wait for a socket while the connection holds no
pooled buffers. The C# listener now gives back the receive window,
partial-line scratch and completed response storage when that wait
suspends. A cancelled idle wait needs no replacement unless it leads
to a final read. [Lease checks and the Lean model](../bench/deployment/heap/sustained/)
cover both paths. Readiness alone cannot decide EOF.

Across 2,592,000 timed GETs, median memory at the final reply fell
from about 99 to 78 MiB PSS. Total CPU per GET rose 2.7%, with a
14.3% increase in the first group per process. Median group p99 rose
from 36 and 44 ms in the two stock launches to 71 ms. Keep the
[CPU](https://github.com/davidfowl/wirelab/issues/295) and
[memory](https://github.com/davidfowl/wirelab/issues/296) targets open.

## 534 · One receive per warm GET

[Tracing the C# watcher](../bench/deployment/heap/sustained/receive/)
counted two receives for each small GET. A disposable build read
directly after the report and cut that to one in both mirrored trials.
TLC caught a dropped report and a lease held while asleep.

The one-call build cost 1.1% more CPU overall on the store. It beat the
paired control mean with four senders and 64 KiB replies, but the same
binary launched twice gave widely different times. Keep the current
reader and repeat on a quieter machine before changing the library.

## 535 · Which byte earns the large allocation?

The [compact Rattle collector](../bench/soak/rattle/worker_recovery/compact/)
waited for actual input and skipped intermediate heap sizes when
the request gave a length. Sending byte 8,193 of a declared 4 MiB
body increased the process’s virtual size by 4,608 KiB and resident
size by 20 KiB. All four fixed turnover starts met the memory limits.
Median final quiet RSS fell from 5,278 to 1,682 KiB against the
previous refund build, while CPU per reply and GET p99 rose.

With chunked input the large jump came at byte 258,049. Two of four
turnover starts missed recovery. One also exceeded the peak allowance
by 1,820 KiB. Both builds passed every launch with six uploads paused.
Across both schedules 11,664 checked replies produced zero
traffic errors. The samples cannot identify any particular allocation
still held after a burst. Keep [#257](https://github.com/davidfowl/wirelab/issues/257)
open and the change experimental.

## 536 · How much does nginx gain from sendfile?

The [64 KiB store comparison](../bench/scale/copy_path/) changed
only the sendfile setting between nginx launches. Disabling it
raised CPU clearly in four of five rounds on each of two series.
The separate call counts showed file reads and vector writes in
place of sendfile. The C# store used sendmsg.

With the latest reader at 51223297, nginx without sendfile still
used clearly less CPU than both C# controls in three of five rounds.
The other two were inconclusive. There were about 20 replacement
connections for nginx and 200 for C# per 20,000 GETs. These short
runs include compilation and cannot settle the warmed CPU target
in [#295](https://github.com/davidfowl/wirelab/issues/295).

## 537 · Eight workers, 512 places

The public isolation checks set the Blood connection limit to eight so
that one upload can hold each worker. The [refill trial](../tests/server/admission/handover/window/watch/batch/qualification/)
also ran the example without that override. With one place free all 511
original connections answered again in each of three trials. Set the
limit to 513 and the same check passed. Filling 512 places then caught
the change. No client needed to leave.

All 374 portable server schedules passed. The trial also preserved 511
partial heads while the one idle client made room. The ordinary
eight-place checks and all twelve altered handover and idle checks
gave their expected results. Running the old changes directly against
the refill watcher exposed two stale control targets and a check that
tried to apply the same wait policy twice. The disposable build now
checks the original and generated watchers separately. Coordinate the
live integration with #270 and #291 before closing [#303](https://github.com/davidfowl/wirelab/issues/303).

## 538 · Is a zero-byte read enough to save memory?

For 1,000 warmed connections the [JIT reader comparison](../bench/deployment/heap/sustained/split/)
originally reported 2,001 arrays before returning buffers and 18 after.
The per-object correction in §540 gives 2,000 and 17.
The live heap fell from 18.62 to 3.09 MiB. Total CPU per active GET was
34.8% higher than the mean of two ordinary-reader controls in this short
run. The [longer run](../bench/deployment/heap/sustained/) saw a 2.7%
increase. Both estimates varied across rounds.

All 1.28 million timed GETs passed in the separate eight-round rerun.
Against the original deployment series, last-reply PSS fell from 66.27
to 49.80 MiB on .NET 11 and from 36.17 to 17.42 MiB on Native AOT.
Several library changes separate those builds. The comparison kept the
original Blood, Rattle, nginx and Go driver binaries. The identical .NET
repeat varied too much for a speed ranking. [#296](https://github.com/davidfowl/wirelab/issues/296)
remains open.

## 539 · The same calls, in Rattle and Blood

Rattle's client sent a small POST in two calls and read 64 KiB in nine.
Blood read it in eleven. [Now](../bench/clients#which-system-calls-does-a-request-need)
it is one, four and five or six (#328). In paired native runs Rattle's
POST costs 14% less CPU, and 64 KiB costs Rattle 14% less and Blood 6%
less. Each was lower in nine of nine rounds. hyper is still about a tenth
cheaper on 64 KiB.

The last 4 KiB go through the ordinary buffer, as in C#. One new test
covers all three clients with scripted reads, cut replies, an extra byte
and a 16 MiB length that never arrives. Our scripted reader had refused
any buffer smaller than its next piece. A socket never does that, so the
script now gives what fits.

We had guessed that Blood's standard library opens an epoll set for each
wait. Our own code does.

## 540 · Which bytes survive an idle wait?

Reading each [GC graph node](../bench/deployment/heap/sustained/split/live/)
revealed two errors in treating a grouped size as an individual size.
The byte array row includes one smaller array. The .NET runtime async
continuations span 40 to 448 bytes. Multiplying the first size by 6,041
would miss 810,232 bytes. Together the continuations account for 32.5%
of the 3.09 MiB managed graph with 1,000 warmed connections.

[Smaller initial rentals](../bench/deployment/heap/sustained/buckets/)
cut the pooled bytes cleared for a tiny GET from 16,384 to 768. With
a 1 KiB field the candidate used 17,152 bytes. A deliberately fixed
512-byte reader passed every echo. Only the exact refill check caught
that it never grew. Lean bounds growth between releases. Releasing a
buffer permits another promotion on the same connection.

The shared-runtime experiment used 7.9% more CPU overall. The Native
AOT candidate failed to improve consistently over both controls.
Keep the defaults. Leave [#296](https://github.com/davidfowl/wirelab/issues/296) open.

## 541 · What does a free worker cost?

Eight paused 1 MiB downloads occupied the default Blood listener.
In [two paired runs](../bench/blood/profile/copy/snapshot/listener/)
a separate GET missed the 200 ms diagnostic window eight times out of
eight. With a 2 MiB send buffer request on the inherited listener
it completed eight times out of eight. The transmit queues held
about 6.86 MiB more across those sockets. At 4 MiB per reply the
larger queues held about 25.5 MiB more and both settings missed
every window. With seven 1 MiB readers both settings worked.

Keep automatic sizing. Each run checked 248 paused replies and their
successors. The CPU comparison reversed on the independent run.
Queue counts measure outstanding TCP data, and the client clock
cannot tell which worker ran. The CPU target in
[#297](https://github.com/davidfowl/wirelab/issues/297) stays open.

## 542 · When is the first queued request faster?

With 128 queued GETs and the reader on separate CPUs, the first
client waited a median 234 ms on .NET 11 JIT and 27 ms on Native
AOT. Across [360 fresh processes](../tests/server/shutdown/slot_start/front/native/)
all three clocks improved together in six of twelve full-queue
comparisons. Six were inconclusive. An independent rebuild repeated
two full-queue comparisons and cleared the spread in one.

The two builds agreed on 62 rollback and stop schedules. Both exposed
early return on 18 altered schedules that omitted a join. Keep the
launch gate. Precompiling the application helps cold starts here.
It leaves the cost of launching another listener within a running
process [open](https://github.com/davidfowl/wirelab/issues/234).

## 543 · Can two cached prefixes cover a burst?

A [native Rattle comparison](../bench/soak/rattle/worker_recovery/prefix/)
kept each paused upload's staging buffer with its connection. Two
idle slots passed all ten turnover starts, eight held starts and both
mixed starts. With zero slots the rotating chunked case grew 16.6%
once. Both mixed starts also missed quiet growth. The ordinary
collector exceeded peak and quiet in both mixed starts.

All 87,874 checked replies succeeded. At 64 workers the two-slot
build still missed both partial starts and one one-byte start. At
8,193 received bytes a parked chunked upload could hold 258,048
slots. The chunked turnover median fell from 3,766 to 2,232 KiB
after the bursts, but server CPU per reply rose. Keep the patch
experimental and [#257](https://github.com/davidfowl/wirelab/issues/257)
open.

## 544 · Which CPU comparison is close?

In the [paired replay](../bench/scale/targets/) of 940 existing
measurements, all three servers tied four-worker nginx for CPU per
64 KiB reply after the longer warmup. One nginx process cost less
than any of the three. With 100 connections open the same warmed
servers all used less CPU than four-worker nginx. For C# that result
reversed with a short warmup.

In the earlier 64 KiB comparison, Blood used less CPU than four-worker
nginx in nine of ten rounds. Its paired median advantage was only
6.28%. Keep the scale study’s 10% tie range. Lean checked all 90
classifications. The CPU targets for [C#](https://github.com/davidfowl/wirelab/issues/295)
and [Blood](https://github.com/davidfowl/wirelab/issues/297) remain open.

## 545 · How much work should wait for the next request?

The [C# experiment](../bench/deployment/heap/sustained/parked/)
kept runtime async and the zero-byte read. Waiting before entering
the full handler saved about 400 bytes of live continuations per
warmed connection in both captures. The response probe allocated
about 25% fewer bytes per GET with small and 64 KiB replies.

CPU per GET rose 8.6% in the first group of 1,000 connections and
fell 9.6% in later groups. The combined difference was within the
spread between identical builds. A skipped refill after a blank line
changed EOF behavior exactly where Lean predicted. The new check
links that one choice to the compiled caller. The existing head and
EOF extractors still reject the split layout. Keep the listener
unchanged and [#296](https://github.com/davidfowl/wirelab/issues/296)
open.

## 546 · Does a smaller socket reader fix quiet growth?

With a [4 KiB reader](../bench/soak/rattle/worker_recovery/visit/)
the native Rattle server passed all six one-byte starts. With the
ordinary 8 KiB reader it passed four. Both readers missed quiet
growth on every partial and mixed start. The smaller reader reduced
mixed peaks but still exceeded both allowances for those starts.

The 52 socket probes took 795 successful reads with 8 KiB and
1,406 with 4 KiB. Small chunks accounted for 565 of the extra 611
reads. The direct-read threshold stayed at 8 KiB. All 69,961 checked
replies in the separate recovery trials passed. Keep the original
reader and [#257](https://github.com/davidfowl/wirelab/issues/257)
open.

## 547 · Can a worker reuse the last response allocation?

A [disposable Blood store](../bench/blood/profile/copy/reuse/) carried
64 KiB of empty response capacity into the next callback. Keeping it
for one visit helped only within the pipeline. Keeping it on the worker
also reached a new connection. Neither design kept a larger allocation.
Lean predicted all three capacity readings in each mode. Omitting the
clear operation doubled the second declared length to 131,072 bytes.

Keep fresh responses. The worker version used less CPU in three of
six 64 KiB pairs and more in three. The median paired ratio was 1.161
despite a lower standalone median. Builds shared the measurement host.
All 1,080,000 timed replies passed, with similar end PSS across the
three modes. No change to the live listener or the CPU target in
[#297](https://github.com/davidfowl/wirelab/issues/297).

## 548 · Does Native AOT help a second listener?

Both [repeated listener builds](../tests/server/shutdown/slot_start/front/native/repeat/)
checked 139,320 replies each. Native AOT beat ordinary JIT on resident
memory in all 24 triples per build and on allocated bytes in every
full-queue triple. Front reply and last-handler medians improved
together beyond control variation just twice on each build. In one
such group only 12 of 25 launches cleared both thresholds at once.

Keep precompilation as a deployment option. Retain the ordinary JIT
comparison and the reader accounting discrepancies for
[#234](https://github.com/davidfowl/wirelab/issues/234).

## 549 · A slow upload needs no thread in Blood

Bodies now wait like heads ([#291](https://github.com/davidfowl/wirelab/issues/291)).
The connection keeps its head, the content so far and what it reserved.
Every body test passed on the first run, and yet the change was not ready.
An 8 MiB upload cost three to five times the CPU, because it gave up its
worker whenever the sender fell behind for a moment. Now content that has
arrived earns a short wait, as in Rattle, and the cost is back to what it
was.

A late report from the head change had hidden from the tests. The worker
that queued it then slept on the connections, and nobody else was free. It
failed once in a full run and never alone. The new test does not wait for
that luck: it measures how long after the close the report comes.

## 550 · A slow reader needs no thread either

A reply that the client does not take now waits with its connection in
[Blood and Rattle](../spec/CONNECTIONS.md#what-if-the-client-reads-slowly)
([#291](https://github.com/davidfowl/wirelab/issues/291)). Twenty stalled
6 MiB replies on eight workers leave a new client served at once. A memory
limit ends the oldest replies when there are too many.

**A name bound by a pattern is a copy in Blood.** `if x is .Some(v)`
followed by `v.sent = n` compiles and changes nothing in `x`. Replies
repeated bytes, and an upload whose worker came late lost the time that it
was owed. The first showed at once. No test had asked about the second. We
now move the value out, change it and put it back, and there is a test
where the only worker is busy past the deadline of a body that had arrived.

**Two tests passed for the wrong reason.** One held Blood's workers with
slow uploads, which stopped holding them. The other asked what a stop does
to a waiting reply, on a host with four bytes of memory for such replies, so
the reply never waited. An altered build that should have failed did not,
and that gave it away.

## 551 · Does the waiting method matter after native compilation?

The [Native AOT repeat](../bench/deployment/heap/sustained/parked/native/)
ran stock twice and split once in every launch order. After one GET
on each of 1,000 sockets the idle difference was about 0.14 MiB.
After successive groups of 96,000 GETs, split used less process
memory in all six rounds. The median paired reduction was 35.8%.
A separate application allocated about 25% fewer bytes per GET
for both 3-byte and 64 KiB replies.

The CPU comparison stayed inside the 10% tie range. First group p99
rose from about 11.2 to 12.9 ms. All 5,544,000 timed replies passed.
The native probes caught the missing refill after an empty line.
Lean checked the retry choice extracted from the compiler input.
Native code generation remains trusted. Keep the split experimental
until the moved proof connections and the latency cost are addressed
on [#296](https://github.com/davidfowl/wirelab/issues/296).

## 552 · Can we still build yesterday’s experiment?

The slow-reader changes moved a worker call used by the
[Blood response experiment](../bench/blood/profile/copy/reuse/).
Its source test failed during the Native AOT integration replay.
The build and regression now extract the measured commit. The
generated source digest matches the archive. Two local builds
produced identical binaries, but their hash differs from the original.

All three capacity results matched Lean. Removing the clear still
failed in both reuse modes. The original timing samples remain tied
to the original binaries. This restores replay of the old experiment
and leaves the current listener’s CPU target [open](https://github.com/davidfowl/wirelab/issues/297).

## 553 · How much faster is the stored GET than Kestrel?

The [Kestrel source comparison](../bench/scale/kestrel/) found that
our reference application hashed every value on each GET. Removing
the ETag cut its paired CPU per 64 KiB reply by 31.6%. Going on to
a minimal delegate still left WireLab C# ahead on that body by
29–35% in throughput, using about 32% less CPU. Switching WireLab
to portable sockets put both metrics within 10% of the delegate.

With three bytes the throughput lead reversed on the identical repeat.
Kestrel used less CPU in both paired summaries. Compiler activity,
connection replacement and shared CPUs matter. All 2,160,000 measured
replies passed. The [comparison](https://github.com/davidfowl/wirelab/issues/294)
does not establish a steady-state or tail latency win.

## 554 · A waiting request holds nothing

With 1,000 requests waiting, our C# client peaked at 150 MiB. `HttpClient`
took 112. Each request held two 8 KiB buffers it had no use for. Now it
holds none, and [the peak is 90](../bench/clients/pool#what-does-a-waiting-request-hold-in-c)
(#331). With Native AOT and a 1 MiB first generation it is 25, against 54
for Go. CPU per request is the same with 1 and 8 callers and 10% lower
with 64.

We thought .NET touches the memory of a read only when bytes arrive. It
touches it when the read starts. The first version looked good in the
benchmark, 113 MiB, and still held a buffer for every request. The test
that counts rented buffers said so on its first run. Now the array goes
back while the read waits.

That test needed three tries itself. .NET does not clear a new large
array, so old bytes in one prove nothing. And one array served every step,
so the last step wiped what an earlier one had left. The test now looks at
each array as it comes back.

## 555 · What can we say about security?

Less than we hoped. [One matrix](../evidence/SECURITY-MATRIX.md) now has our
three servers beside nginx, Kestrel, Go and Node, from results we already
had (#298). We parse more strictly and have shorter default deadlines.
We are behind on slow streams, TLS and real traffic.

The most important row is empty. We never ran our tests for published CVEs
on the other servers, so passing them all is no lead. The row where we look
best uses a kit we wrote ourselves, and the page says so.

## 556 · What if the wait and the error handler live in different methods?

The [split C# proof](../bench/deployment/heap/sustained/parked/proof/)
follows the first wait through Session and the retry through
ProcessRequest. Moving the handler changed the selector’s local slot
and shortened two instructions. The writer still emitted 400, but
the old decoder read the wrong offset. Counting back from the checked
end of the handler works on both builds.

Lean checked the measured JIT library and the managed input to Native
AOT. The stock and split fixtures each passed 312 loopback cuts.
The checks caught all five deliberate changes. Inverting one branch
byte dropped the second pipelined reply. That example shows why
checking only the error writer would miss a decision in the caller.
The shipping listener is unchanged. [#296](https://github.com/davidfowl/wirelab/issues/296)
still needs lifecycle checks and a better first-batch latency result.

## 557 · What did we save by removing a receive?

The [client’s LateBuffer on the Linux listener](../bench/deployment/heap/sustained/late/)
cut warmed socket calls from two receives per GET to one. Across
2,592,000 checked timed GETs it still used 1.7% more CPU than the
paired controls. Median p99 rose. Memory between requests barely
changed. We kept the zero-byte read and left [#296](https://github.com/davidfowl/wirelab/issues/296)
open.

The cancellation model explained why testing only a queued client
misses a decision. We held the original connection’s worker until the
first byte of its next request arrived. The worker recovered that byte
and served both clients. An altered build skipped the check and closed
the first connection. The queued client still got its reply.

## 558 · Can we ship Blood’s change to refill one place at a time?

No. [The trial](../tests/server/admission/handover/window/watch/batch/qualification/parked/)
excluded parked uploads and replies from the idle count. A native
fixture checked stale timestamps too. With 16 places and three new clients the
first two verified replies within 130 ms. The third took 2,731 ms.
The one-second rule still applies.

In a repeat each of 242 arrivals displaced just one idle peer. The
slowest reply took 276 ms rounded up. But two requests on reused
connections went unanswered in separate eight-place tests. We know
the client woke late in another trial. That cannot explain these two
losses. We need the server's last readiness check alongside each
client's wake and send times. Blood keeps its existing watcher and
[#303](https://github.com/davidfowl/wirelab/issues/303) stays open.

## 559 · Which reply gives up its place?

[Blood and Rattle](../tests/server/slow_replies/) kept 21 replies at
exactly 128 MiB. One more byte cost the oldest client its reply.
Each survivor got every byte and the next reply in order. Reversing
the selection in both stores passed the old crowd count at least
once. At 22 equal requests the new test found peer 21 cut off in
place of peer 1. Lean checked the required prefix. TLC found the
wrong age, a missing refund and a successor sent too early.

Serving a fresh client promptly is a separate question. During two
misses, the packet carrying the first byte already had a timestamp
more than one second after the client started its GET. Even after
the builds ended, Blood missed the one-second check and Rattle
timed out with 100 slow readers. Other runs passed. Both servers
remain unchanged and [#291](https://github.com/davidfowl/wirelab/issues/291)
stays open.

## 560 · Can fewer large remaps keep Rattle inside its memory plan?

The [collector trial](../bench/soak/rattle/worker_recovery/parked_collect/)
waited for 258,049 decoded bytes before reserving the whole charged
body. Two socket captures on the same native binaries saw no
large remaps on that path. The shipping listener made twelve per
capture. Fixed bodies and single chunks needed more reads in the trial.

Mixed peaks fell from 80,468 and 82,592 KiB to 68,376 and 60,912 KiB.
The first trial missed the peak limit by 1,156 KiB. The second missed
the 10% quiet growth limit. All four partial starts missed growth.
Those separate failures rule out the change even with 53,316 checked
replies and full credit after each period. Rattle keeps its current
collector and [#257](https://github.com/davidfowl/wirelab/issues/257)
stays open.

## 561 · Did Blood still need a worker per connection?

Our scale driver was still answering yes before starting the listener.
The [new run](../bench/scale/workers/) used eight workers. Blood held
10,000 warmed connections in 5.73 MiB of process memory at the median
and answered every client after the pause. With 1,000 clients released
together, Blood used about 23% less CPU per GET than either four-worker
nginx run and served about 30% fewer GETs per second.

Replay now distinguishes the old unsupported cases from new attempts.
Lean also showed how to check latency when the slowest client to start
writing and the slowest exchange belong to different requests. We kept
24 spare slots, so the [admission misses](https://github.com/davidfowl/wirelab/issues/303)
remain open alongside the [broader comparison](https://github.com/davidfowl/wirelab/issues/294).

## 562 · Did the client miss its turn or plan to come back too late?

[Two Blood clients](../tests/server/admission/handover/window/watch/batch/qualification/parked/trace/)
sent at about 950 ms. Both sends succeeded. Neither got a reply.
One client woke at 350 ms and the test held it for another 600 ms.
The other was due at 950 ms. The watch had already given up both
connections by 701 ms. Lean agreed with both eligibility decisions.

Review caught a gap in replay. Adding an unanswered send to the end
of a stream went undetected. We now check how each stream ends.
Fresh tests with 585 and 2,048 replies saw no forced retirement.
They cannot explain the two losses in entry 558. [#303](https://github.com/davidfowl/wirelab/issues/303)
remains open.

## 563 · The copy had already finished

[Twenty slow readers](../tests/server/slow_replies/dispatch/) kept
replies open. By the time the usual 300 ms pause ended, all 20 body
copies had finished in 31 of 32 traced Blood trials. We kept that
schedule and added another that sends the small GET immediately.

Changing one byte of its key on the same executable moved the small
GET to a separate map. Median latency fell from 75 to 58 ms in the
plain build. Server CPU for the whole burst and drain rose from 750
to 855 ms. The trace still showed a wait for a worker. Lean checked
the arithmetic that keeps overlapping copies from counting twice.

All 128 probes met the one-second limit. The earlier misses remain
open under [#291](https://github.com/davidfowl/wirelab/issues/291).
We kept the experiment out of the shipping store.

## 564 · Does sharing formatted Date bytes pay off?

A [shared immutable Date](../bench/scale/kestrel/dated/) saved 18 ns
on a hit. A miss took 70 ns and allocated 88 bytes. Across 72 processes
and 294,912 measured GETs it never cleared the CPU improvement threshold.
Publishing a different second between two operations exposed a broken
copy even when all 800 ordinary status pairs passed. Lean and TLC check
the local snapshot rule. The compiled writer proof still rejects this
candidate. We keep direct formatting.

With one executable and the same closing policy, both stock C# launches
used less CPU than both terminal Kestrel launches in every round.
Kestrel allocated about a third as much for the short reply. Both C#
copies won on throughput in all six large rounds and three short ones.
Each timed batch lasted less than a second. The earlier small-response
CPU reversal remains relevant to [#295](https://github.com/davidfowl/wirelab/issues/295).

## 565 · Can Rattle skip the middle worker allocations?

[The new collector](../bench/soak/rattle/worker_recovery/shared_stage/)
moved large grants into shared heap storage after 32 KiB of
confirmed input. It needed one large remap per framing in the
single-worker capture, compared with four each in the ordinary
build. The 64-worker mixed peaks fell from 99,076 and 97,596 KiB
to 50,220 and 45,264 KiB. Both new mixed starts also held
quiet growth below 5%.

One partial start grew 32.3% and one tiny start grew 25.5%.
Tiny requests cost more CPU in both orders. Keeping the original
10% limit rules out shipping this version. Rattle keeps its
current collector. [#257](https://github.com/davidfowl/wirelab/issues/257)
stays open.

## 566 · What if all eight new clients stay?

At eight places the [previous Blood trial](../tests/server/admission/handover/window/watch/batch/qualification/parked/cadence/)
could replace only one idle connection per turn. The eighth
decision needed at least 1,100 ms from the first positive scan
if nobody left. We moved the next look earlier after a full refill
and kept both checks. Lean verified the spacing between decisions.

The slowest of eight new clients waited 756 to 988 ms across five
bursts, down from 1,110 to 1,296 ms. All 26 separate controls passed.
An independent test at 16 places saw an announced close on a new
connection. A complete repeat passed that case. We kept the failed
run and the earlier lost requests. Blood keeps its current listener
and [#303](https://github.com/davidfowl/wirelab/issues/303) stays open.

## 567 · A shorter wait left more memory behind

[Blood can hand a blocked write back sooner](../tests/server/slow_replies/wait/).
That sounded useful after the worker delay in entry 563. Neither
alternative consistently helped the waiting GET. One second after
the second burst of 6 MiB replies to prompt readers, the ordinary
server used 56 MiB of process PSS. A 1 ms cap left 110 MiB resident.
Immediate handback left 116 MiB. We kept the original policy.

One detail mattered in every version. After clearing a writable
notification, try the send again before leaving the connection.
TLC showed exactly where a worker that skipped this step could miss
the only notification. A native Blood test now plays that order
and rejects the altered build. The [earlier progress misses](https://github.com/davidfowl/wirelab/issues/291)
still need an explanation.

## 568 · Can GETs alone miss cold recovery?

[Yes, on the ordinary native Rattle listener](../bench/soak/rattle/worker_recovery/cold_get/).
The same 320 markers per burst grew quiet RSS by 16.7% with reused
connections and 28.9% with fresh ones in two of four starts. In
the latter, 18 more threads read their first bytes after the first
quiet measurement. They recorded 252 minor faults. Prior readers
recorded four. Resident memory rose by 1,024 KiB.

An independent repeat passed all six starts. One tiny upload workload
gained 160 KiB with no new readers. Another gained 12 KiB less
than counting one page per fault predicted. First use helps explain
the growth but cannot explain it all. Keep the server, the original
10% limit and all three misses, including the one-byte control.
[Issue #257](https://github.com/davidfowl/wirelab/issues/257) stays open.

## 569 · What survives a quiet connection?

[Remembering one target and Host](../bench/scale/kestrel/reuse/)
saved 98 to 102 managed bytes per repeated GET. Changing one input
at a time cut the saving to 46 or 47. Both faulty builds passed on
identical requests and served 32 stale replies when the corresponding
field changed. Lean and compiled helper samples distinguished the
two mistakes.

The ordinary .NET reader already kept both strings alive on 128
quiet connections. They became collectible after the next request.
At 10,000 peers the populated heaps differed by about 16 to 17
bytes per peer. Uneven empty baselines made growth much noisier.
The candidate missed the CPU rule in every changing round.
We keep the current reader and [#295](https://github.com/davidfowl/wirelab/issues/295)
open.

## 570 · Why did a new connection announce a close?

[Three clients](../tests/server/admission/handover/window/watch/batch/qualification/parked/cadence/first/)
queued behind sixteen idle Blood connections. Pausing the watcher
for 130 ms before the first acceptance kept all three. Pausing it
after acceptance made the first reply announce closure in four of
four trials. The worker saw a waiting client after holding a place
for at least 130 ms. Removing the third client prevented the close.

Sending readable work directly to a worker kept all three connections
through that pause. The slowest reply took 373 to 392 ms, up from
183 to 280 ms when one newcomer gave up its place. TLC found that
a late worker could still announce closure. The interrupted run in
entry 566 lacks those clocks. We kept the trial out of the server
and [#303](https://github.com/davidfowl/wirelab/issues/303) open.

## 571 · The replies finished. Why did memory stay high?

[All 9,000 traced GETs finished](../tests/server/slow_replies/wait/retention/).
With immediate handback, 1,849 of 3,000 replies finished on a different
worker. Every wave ended with zero bytes charged to parked replies.
An altered Blood build that returned one byte too little on each
resumption still delivered every response correctly. Its final
charge was 363 bytes.

Changing just the server's glibc allocation threshold cut quiet PSS
from 122 to 8.4 MiB with immediate handback. Server CPU rose from
2.66 to 5.16 ms per GET. The ordinary build also paid more CPU.
We kept both defaults. The next comparison for
[#297](https://github.com/davidfowl/wirelab/issues/297) is to avoid
the copy while keeping the stored version alive through the last send.

## 572 · How small can the C# server get?

[7 MiB with four connections and 38 with 1,000](../bench/deployment/smallest),
with Native AOT and the server GC we use. Our usual build holds 57 and
74 to 85, and nginx with four workers 9 and 10. The workstation collector
gets 1,000 down to 21, but only with a small first generation. Without
that it held 100. We keep server GC.

Most of it is garbage. After a full collection the same 1,000
connections fit in 9.1 MiB with server GC. .NET never ran one by itself,
and memory was still growing with traffic. The library will not force
one, because it stops every request (#296).

We left out two series. The load client had let go of its connections
before we read the memory, and our first fix let Go collect them.

## 573 · What should a worker do with one byte?

[Three versions of the Blood example](../tests/server/partial_heads/)
saved exactly the same prefixes in 993 suspensions. Handing the
receive buffer straight to the listener left a single byte holding
16 KiB. Reading into spare space and moving only a reasonably sized
buffer cut the logical handoff copies from 145,832 bytes to 69
across the same 331 suspensions per build.

The runtime copy counter read zero on every build. Checking the
actual handoff mattered. So did checking a second client. With the
server and client on separate CPUs, the median worst probe went
from about 2.5 ms to 5.1 ms with the bounded version. All 4,224
probes passed across both placements. We kept the current listener
and [#291](https://github.com/davidfowl/wirelab/issues/291) open.

## 574 · Fewer workers at first, more to wake later

[Limit entry to Rattle's shared wait](../bench/soak/rattle/worker_recovery/activation/)
until another worker takes an event. All 64 handlers could still
meet at a barrier. TLC also showed why two places for idle workers
can leave three in the wait. Someone already waiting can stay
there when a busy worker returns.

The experiment ended with fewer resident pages in five of six
pairs. Yet three starts on each build missed cold recovery.
One repeat added 344 KiB to 3,448 KiB and passed by less than
one page. Fresh connections cost less CPU in both orders, but
one-byte uploads cost more. We kept the ordinary listener and
the 10% limit. [Issue #257](https://github.com/davidfowl/wirelab/issues/257)
remains open.

## 575 · Why did Blood serve fewer large replies than Rattle for the same CPU?

Both spent about 23 µs on a 64 KiB reply, but Rattle kept 1.19
processors busy and Blood 0.80. A Rattle worker waits for its client's
next request. A Blood worker went straight back to the shared poll set,
where one worker then served nearly everyone in turn.

A Blood worker now [stays for up to 5 ms](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection)
after a large reply while two others are free. The store copies a value
outside its lock. [In 15 quiet rounds](../bench/scale/README.md#blood-after-it-stays-with-a-client)
that gave 35% more requests at 64 KiB and 26% more at 1 MiB. Small
replies did not change. Each 64 KiB reply costs 14% more CPU.

**What the earlier work saved, and what it missed.** The TLA+ model of
the watch needed two new steps and one variable, and then checked every
order of the new hand-over in under three minutes. The socket tests for
quiet and slow clients ran unchanged. Neither found the first bug: a
failed call left the connection closed and its poll set open. The
benchmark did, on its third load. The model has no failing calls. The
[new test](../tests/library/large_replies.py) counts descriptors.
[#332](https://github.com/davidfowl/wirelab/issues/332) asks how much
all of this saves someone who starts again (#297).

## 576 · Can the next Blood worker take a waiting GET immediately?

[Reserve a worker before offering a newly accepted connection](../tests/server/admission/handover/window/watch/batch/qualification/parked/cadence/dispatch/).
A third client got its reply while two held back the end of their
requests. All 60 bursts met the one-second limit and every surviving
connection answered again. Direct dispatch lost all four latency
comparisons at the default 512 places despite lower median server CPU.

The 26 earlier controls passed, yet two split waiters took 1.15 and
1.23 seconds and one crowded round reached 1.11 seconds at p99.
Those checks measure progress under active traffic. The trials
predate the large-reply change above. Both watcher versions matched
Lean on 90 native samples. The live listener keeps its existing
dispatch. [Issue #303](https://github.com/davidfowl/wirelab/issues/303)
remains open.

## 577 · Would reading the wrong field change the reply?

[All seven handlers](../bench/scale/kestrel/fields/) passed the two
requests we timed. Every custom field had the same value. With two
occurrences of the selected name and a different field between them,
varying the values exposed 36 wrong replies in 64 from a handler
reading the neighbor and 32 from one reading only the first value.

For 50 fields, asking C# to keep just one name cut median managed
allocation from 5,257 to 574 bytes per GET. A synchronous handler
borrowing the request used 483. On the short request even that handler
used 415 bytes against 179 for terminal Kestrel. No comparison met the
CPU rule in all five rounds. We kept the listener defaults and left
[#295](https://github.com/davidfowl/wirelab/issues/295) open.

## 578 · What does it mean to double a buffer?

We thought a Blood worker would only need to copy an unfinished head
once. After that, it would read into spare space or at most double the
buffer, always small enough to transfer. Then we stopped after 65 bytes
and got **31 copies**.

The buffer said 65. Its allocation class held 96. Growing it produced
192 bytes and the worker copied again to stay within twice the 66
bytes received. [Lean and the native traces](../tests/server/partial_heads/size)
now separate the requested capacity, the allocator class and the
capacity the worker actually sees. Checking only the last receive of
each visit missed this distinction.

Rounding the first copy to a power of two brought 100 copies down to
eight across eight splits. Lean proves why under an explicit assumption
about backing storage. Rounding also kept more space at 200 of 495
handoffs. In a separate comparison we saved most of the allocated
bytes simply by asking for less space on reads. Other clients sometimes
waited longer. Keep the existing listener while we measure that cost
on the newer worker schedule (#291).

## 579 · Which clock did we measure?

[What we’ve learned about HTTP/1.1](reports/2026-12-27/) follows
two late observations through the server and client. In one, the
client had already seen the socket close before the 400 ms delay
began. In the other, the timer itself ran late. The same distinction
between an event and its measurement matters when we compare
admission, keep-alive, CPU and memory recovery across the three servers.

The [report](https://github.com/davidfowl/wirelab/issues/334) points
to evidence at 2391602a. The [release criteria](READINESS.md) remain
the place to check current status.

## 580 · What if the worker never waits?

Blood can stay with a client after a 32 KiB reply. We raised the
threshold by **one byte** in a disposable build. All 2,092 replies
still passed. At exactly 32 KiB the worker saved 50 partial requests
right after the reply, yet it never called the private poll. The
[trace check](../tests/server/partial_heads/after_reply/) caught the
change. The 5-byte and 64 KiB tests alone would have passed it.

The Watch model still passed with local waiting disabled entirely.
A worker can make progress by returning the connection to the shared
set. We need separate evidence for an optimization the model lets the
worker skip.

In 512 plain launches all 22,016 probes on open connections took
under 27 ms. In a follow-up five individual connection attempts took
over a second. The first probe starts too late to see that delay.
The smaller reads and rounded transfers from §578 sometimes helped
and sometimes cost latency. We kept the existing listener (#291, #303).

## 581 · Why did a ready GET wait more than a second?

[Bracket each successful Blood accept](../tests/server/admission/handover/window/first_accept/)
and record the first worker visit. All eight places held partial
requests. Even the first client to finish sending its last request
waited past the newcomer's one-second target in all four runs.
After acceptance the worker arrived in 0.026 and 0.101 ms in the
two traces. With one extra place all four waits were under 7 ms.

In a separate workload six requests on reused connections went
unanswered and six clients saw EOF before sending. For all four
unanswered requests with server clocks a new client took the place
before the old client woke. We cannot time the other two departures.
The fixed-work retry passed. All three earlier failures remain in
replay. No listener or limit changed.
[Issue #303](https://github.com/davidfowl/wirelab/issues/303) remains open.

## 582 · Can a smaller listener still miss recovery?

[Combining the shared upload stage with guarded idle release](../bench/soak/rattle/worker_recovery/shared_idle/)
cut mixed Rattle peaks from 90,256 and 96,392 KiB to 54,444
and 54,620 KiB. In separate traces the lone worker skipped
release. With two workers, one unmapped 4,608 KiB after its first
timeout. Across both orders, 79,628 counted replies passed and
all 66 periods recovered their credit. The combined listener
still missed **four of eight** cold growth checks. Partial uploads
cost more CPU per reply in both orders.

The first fixed start went from 2,608 to 2,880 to 4,908 KiB. Even
if the extra 2,048 KiB of anonymous huge pages disappeared at the
last reading, the middle one would still miss by 12 KiB. The same
37 readers had already been active by the first reading. Lean checks
the remaining gap separately for every later reading. No pages are
deducted from the verdict. We kept the shipping server and left
[worker recovery](https://github.com/davidfowl/wirelab/issues/257) open.

## 583 · What did all three servers teach us about HTTP?

The [revised engineering report](reports/2026-12-27/) starts with
a client that waits for 100 Continue. All three languages had to
finish the upload and answer a different request on the same socket.

Blood showed why a ready worker can still leave a client waiting.
Native Rattle returned its upload credit while resident memory grew.
C# gave us two different causes of the same late observation.
The slow-reader comparison asks which client lost its connection.
Counting completed replies alone missed the changed selection rule.
The [first edition](https://github.com/davidfowl/wirelab/blob/0f21f890/docs/reports/2026-12-27/README.md)
remains available (#334).

## 584 · Which lessons would we take to the next server?

[Seven lessons about HTTP/1.1](reports/2026-12-27/) start with the
clocks behind a single request and end with five questions about
ownership and progress. A client can give up a worker and still hold
the last connection slot. A server can return its upload credit and
still hold memory. A test can miss a deadline after the server has
finished on time.

The [detailed edition](https://github.com/davidfowl/wirelab/blob/5dd2285d/docs/reports/2026-12-27/README.md)
keeps the measurements, controls and assumptions behind each example
(#334).

## 585 · Did the idle reader consume a byte?

The C# [live recheck](../tests/server/admission/recheck/) stopped before
it could answer that question. The shared receive in #331 changed the
two source locations used by the [probe](../tests/server/admission/busy_probe.py).
The probe now records the result after the receive completes. An empty
read still signals readiness only. The cancellation retry has its own event.

In a fresh capture the retry read one byte of a split GET and 37 bytes
of a whole GET. Each original client received both replies. The waiter
took 160.457 and 198.522 ms from the respective fresh idle marks.
These controlled schedules leave the earlier loaded misses open.
Only the test changed (#335).

## 586 · Would smaller pages fix worker recovery?

We [disabled transparent huge pages](../bench/soak/rattle/worker_recovery/process_pages/)
only in the native Rattle listener. The guarded shared-stage
experiment stayed below its peak plan. It still missed cold growth
in **four of eight starts**, by 8 to 50 KiB. One set of paused uploads
settled at 2,340, 2,592 and 2,488 KiB. Checking only the last reading
would have missed the failure.

In the reverse mixed run the listener gained 452 KiB with no new
readers. Mappings with huge-page advice gained 468 KiB without
reporting a single anonymous huge page. All 153,301 counted replies
passed. The client polls left time for a 500 ms timeout in fixed-count
periods, but the measurements cannot say which workers timed out.
Keep the timer, listener and deployment settings unchanged. The
[recovery issue](https://github.com/davidfowl/wirelab/issues/257) remains open.

## 587 · Did the Blood client return before the server made room?

[A native clock on each side of the last poll](../tests/server/admission/handover/window/first_accept/retire/)
separates two lost GETs. In one the listener retired the connection
before the intended return. In the other it retired it after that
target while the client was still waiting to send. Both local
writes succeeded.

Giving a returning client 400 ms after another reply freed a place
saved the 850 ms return in both orders. The disposable watcher passed
26 existing controls. It still took 1,400 ms for the slowest of
eight arrivals, and at 512 places it closed 64 connections for one
arrival. Keep the six burst failures, the invalid client schedule
and the existing server. [Blood admission](https://github.com/davidfowl/wirelab/issues/303)
remains open.

## 588 · Does keeping one header make the store faster?

The C# comparison store only needs one initial field. Giving it that
field [preserved the tested replies](../bench/scale/store_projection/).
Giving it the wrong field still passed every ordinary GET. Following a
conditional GET or HEAD with another request exposed six wrong statuses.

With 50 fields, median server CPU fell from 150 to 111 µs per GET.
Two launches of the unchanged store in a single round differed by
93 µs. Only one of five rounds separated the two designs. The 64 KiB
nginx comparison with the full store cleared the CPU threshold in
all five rounds. Keep the store unchanged and the broader
[scale comparison](https://github.com/davidfowl/wirelab/issues/294) open.

## 589 · What does waiting for the next request cost?

About 200 bytes per GET on the C# server, in two saved calls. One of
them belonged to the method that reads a line, which had nothing to do
yet. The session now waits itself. A GET allocates 96 bytes less, and
[a Native AOT server with 1,000 connections](../bench/csharp/continuations)
holds 34 MiB instead of 38. CPU did not rise (#296).

The step was already known. An earlier experiment had measured it as
half of a larger change and left both out, because the proofs did not
accept the new layout. This half needed changes to two extractors and
one Lean file. The other half stays an experiment.

## 590 · Did the slower requests even run the changed code?

A Blood worker counted 527,872 backward comparisons as one field grew
a letter at a time. [Saving a position](../tests/server/partial_heads/cursor/)
cut that to four. Skipping the search when the entire prefix fits in
one line cut it to zero. Lean checked both length decisions. The latter
also kept the original slot size.

That version used less CPU for fragmented requests. With the server
and client on separate CPUs, ordinary GET throughput fell 10.1% and
6.5% in two batches. Separate diagnostics counted 240,000 whole GETs
and zero visits to the changed branch. Splitting the first byte
activated the counter. The timings alone cannot tell us why throughput
fell. We kept the original listener and added the boundary tests (#291).

## 591 · Why was C# slow in its first second?

.NET was still compiling the server. With
[Native AOT](../bench/scale/README.md#c-compiled-ahead-of-time) the
first second goes from 29,230 small replies to 59,320, level with
nginx, and a small server holds 12 MB instead of 45. Kestrel gains from
AOT too, up to 34,538. Once warm, AOT is about 6% slower on small replies.

The library needed no change to its code. The conformance kit, the CVE
tests and the socket tests [run unchanged](../tests/library/native.py)
on the compiled programs. One check failed at first because it counts
buffers through event tracing, which AOT leaves out by default (#295).

## 592 · Can Blood keep returning clients and make room for new ones?

[Combining the recent-handover wait with one refill per vacancy](../tests/server/admission/handover/window/first_accept/retire/refill/)
kept 252 additional original connections across four bursts at 512
places. Eight arrivals at eight places took at most 852 ms in both
orders, down from more than 1,200 ms. The diagnostic watcher retired
all 74 clients in measured idle order.

One reverse return started with its waiter 239 ms late. The retry
met the intended schedule. Keep that invalid setup and all six earlier
policy failures. The disposable watcher passed 26 existing controls.
[Qualification](https://github.com/davidfowl/wirelab/issues/303)
and the shipping decision remain open.

## 593 · When does the first client start waiting?

The client already had a GET in the queue when the host decided to
[start the C# listener](../tests/server/shutdown/slot_start/front/caller/).
In the independent run with 128 clients and a separate reader,
scheduling the call on the thread pool looked faster from inside the
call. The median front reply dropped from 2.36 to 1.06 ms. From the
host decision, it rose from 2.36 to 4.03 ms.

None of the 24 full-queue comparisons improved both the front reply
and the last handler. Keep the direct call. The scheduled caller
preserved the backlog in the tested launch failures. The held-worker
control caught all 18 skipped joins. The [startup budget](https://github.com/davidfowl/wirelab/issues/234)
remains open.

## 594 · Did saving a continuation shrink the heap?

[Two pairs of .NET 11 GC graphs](../bench/deployment/heap/sustained/parked/live/)
gave different answers. Both versions already used runtime async.
Moving the wait into the session removed 1,000 continuations of 96
bytes with 1,000 open peers in each pair. In one pair 12 more array
objects outweighed that saving. Total live bytes fell by 88,454 in one
pair and rose by 25,008 in the other.

In a separate run the shared pool held all 11 of the 8 KiB arrays.
After disconnect the server had zero Wire objects, yet the heap still
contained 1,003 socket objects. Checking their disposal flags left one
active socket, the listener. The process memory target in #296 stays open.

## 595 · Did Rattle workers miss their chance to return memory?

[Counting cleanup decisions](../bench/soak/rattle/worker_recovery/return_credit/)
on a disposable listener found no denials. All 2,181 intervals in
which a worker handled a guest also included a completed cleanup on
that worker. We cannot tell which happened last or how many pages
the allocator gave back.

One extra attempt after another 500 ms idle still missed quiet growth
in both mixed starts and exceeded the peak limit in one. Keep the
shipping listener unchanged. The ordinary listener missed a slow
request deadline in two reverse blocks. One also had an incomplete
read. Both blocks still fail replay and need an isolated repeat
before attribution (#257).

## 596 · Can the full Blood build repeat the eight-place result?

The [candidate without an experiment selector](../tests/server/admission/handover/window/first_accept/retire/refill/qualification/)
passed all 26 earlier controls. It still missed the one-second
deadline on three of eight first replies and on one in reverse order.
All eight sends had completed within 1.12 ms in both bursts.

On the same binary with fewer compilers active, the slowest reply
took 808.337 ms. The host was shared throughout. We need watch
wake and vacancy times beside client receipt before assigning the
delay. Keep both loaded failures and the two failed 512-client
setups. [Blood admission](https://github.com/davidfowl/wirelab/issues/303)
remains open and the shipping watcher stays unchanged.

## 597 · Which .NET method is still waiting?

[Follow the continuations](../bench/deployment/heap/sustained/parked/live/methods/)
in the JIT store. With 1,000 peers, all 1,000 Fill objects now point
directly to Session. The original wait included RequestLine. Excluding
the fixed slots, the chain shrank from 920 to 824 bytes per peer.
Session alone takes 448. The first attempt to find it by the exact
base type name missed the derived runtime layouts.

Two series of eight dumps agreed on the chains. In the first, five
to seven arrays per dump had unknown owners and one socket count
failed to reconcile. Both observations cleared on repeat after a
concurrent build released memory. No causal explanation yet (#296).

## 598 · Do our CVE tests find anything in the servers we compare with?

No. We sent [the same 130 requests](../comparison/cve) to nginx, Kestrel,
Go and Node. All four held up. They accept more than we do, mostly where
the RFC lets them. Every difference had a public explanation, and we
would have stopped at one that did not (#298).

It corrected us instead. We had written that refusing every chunk
extension is Kestrel's default. That is so in the newer source we read.
The release we ran accepts them. Reading a source and running a release
are two different checks.

Our first table was also wrong. It counted two requests per server as
accepted against our rule, when only the text of a 404 page differed.

## 599 · Why can the same one-second check fail three ways?

[Clocking Blood's eight-place queue](../tests/server/admission/handover/window/first_accept/retire/refill/qualification/poll/)
showed a client already late at accept, another late by worker entry
and a third only late at receipt. Each kept its own clock through the
verified response. All 128 replacement clients completed another GET.

In a disposable watcher we requested a 35 ms pause on each positive
first scan. Refreshing the clock afterward kept both uninstrumented
bursts on time. Removing the refresh made both late. The refresh
also gave the correct relative waits in the traced builds, yet both
held traces still missed. Keep all eleven late replies and the earlier
qualification failures. No shipping change (#303).

## 600 · Can another server use the kit without our checkout?

The [export](../conformance/README.md#5-check-the-kit-away-from-the-checkout)
at 51a942a2 passed Lean. TLC stopped when it reached Forward. Both
the model and its configuration existed only in the checkout.

The package test now follows the driver's schedule and compares each
model and configuration with the ZIP. Restoring the old list failed
on exactly those two files. At ea7d22fd a clean extraction passed 91
observer tests, the portable Lean checks and 191 TLC cases across 29
models, including the deliberate faults and weakened rules. Exporting
again from the extracted kit reproduced every byte. This checks the
portable suite. Connecting a new server still requires an adapter and
live observations (#336).

## 601 · What did C# do twice for one reply?

For each 64 KiB reply it woke another thread about twice and read the
socket twice. The first read was a one-byte peek by .NET, to learn what
epoll had just said. Requests also went to another thread once they cost
more than 30 µs, which is what handing them over costs.

Without the peek and with the limit at 50 µs, [a 64 KiB reply costs 22%
less CPU](../bench/scale/README.md#c-compiled-ahead-of-time) and small
replies about 1 µs less. A new altered build drops the bytes behind an
empty read, and the watch checks catch it (#295).

## 602 · Did doubling the .NET worker minimum help the front client?

Keep the default. With 128 queued GETs, [raising the minimum from two
to four](../tests/server/shutdown/slot_start/front/native/workers/)
improved the first reply and last handler across all five clocks in
two of 24 comparisons. A second agent reversed the order with the
same binaries. None of 24 improved. Each run served 46,440 GETs.

With Native AOT and a shared reader the first reply from the host
decision fell from 7.59 to 3.53 ms, then rose from 5.29 to 6.98 ms
in reverse. Managed allocation rose in 35 of 48 full-queue comparisons
and fell in none. The timed builds lacked the socket watch change in
entry 601. The release budget stays open (#234).

## 603 · Did moving a reservation earlier fix Rattle's growth?

[On a quieter host](../bench/soak/rattle/worker_recovery/quiet_repeat/)
the incomplete read and two late requests did not recur. All four
mixed starts still missed a memory limit. Keep both rejected comparisons.

For large grants a disposable listener entered shared storage after
16 KiB of accepted input instead of 32 KiB. The first mapping moved
earlier without an extra remap in three traces. Mixed peaks fell in
both orders but CPU per reply reversed direction. Both builds missed
four of eight starts on quiet growth. A paused upload run went from
2,296 to 2,612 to 2,504 KiB. The last reading alone would pass. We
kept the middle miss and left the server unchanged (#257).

## 604 · Which wait does a fast first reply hide?

[With eight places](../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/known/) nginx served eight
new clients within 5 ms in both orders. Shipping Blood missed three
one-second deadlines. Waking a disposable Blood listener on new
demand cut the longest wait to 771 ms or less in these two bursts.
Every survivor and newcomer answered another GET.

When 16 clients kept coming back, nginx completed the most replies
but 61 of 81 reuse attempts returned no bytes. Both Blood builds
answered every reuse attempt and each left one fresh request pending.
Retries hide those costs. A separate 1,104.618 ms reply and an idle
close noticed before writing keep the revised watcher experimental.
Keep the deadline and distinguish the two outcomes (#303).

## 605 · Which clock missed the shutdown cutoff?

The .NET single-reader expiry test once failed during other work.
It measured when the observer checked a line from the host. The old
message said the read survived shutdown. We had no timestamp for that.

[Two fixed-body runs](../tests/server/shutdown/reader_clock/single/)
show why this matters. In one, the observer received the line at 1,006 ms
and checked it at 1,507 ms. In the other, the server delivered the timer
callback at 1,409 ms. Both failed the same 1,350 ms cutoff. Lean gives
two ordered histories with identical observer times and opposite answers
about the catch. The observer now reports its own times. All 24 ordinary
schedules passed on each server. The original miss remains unexplained
(#337, #10).

## 606 · Could smaller readers keep Rattle within the cold limit?

[Halving only the reader on a bare socket](../bench/soak/rattle/worker_recovery/guarded_visits/)
left the buffered handoff alone. Both disposable builds checked the
same 52 request pairs. For 13,882,612 wire bytes the smaller reader
needed 1,448 positive reads instead of 835.

On the first fixed upload start the smaller reader reached five new
workers after the first quiet sample, down from eleven. Yet it needed
a further 168 KiB saving to pass growth, up from 114 KiB. Neither
start recorded any anonymous huge pages at rest. Keep the original
limits and server unchanged (#257).

## 607 · When does a fixed reply pay for itself?

[Six private responses](../bench/scale/kestrel/fields/replies/) cost
552 managed bytes to prepare after first use. Creating each response
around an existing body cost 72 bytes. With a fixed read-only menu
the table saved allocation by the eighth GET, or the ninth including
first setup. Both builds agreed on all 28 isolated measurements.

Across 245,760 measured GETs both cached copies allocated less than
both controls in 14 of 15 comparisons. The CPU rule passed once in
five short rounds, never for 50 fields and once for large replies.
Keep the library unchanged. Reusing a response requires the handler
to leave its bytes and metadata alone (#294, #5).

## 608 · How much delay can the next Blood observation absorb?

[At eight places](../tests/server/admission/handover/window/first_accept/retire/refill/qualification/wakeup/pair/) one scan can retire only one
owner. Starting the next observation from the previous scan clock
and keeping a separate floor after refill preserved both 100 ms
intervals. The ordinary eight-arrival comparison reversed on repeat.
All 26 controls and 374 server schedules passed on the disposable build.

With two deliberate 35 ms pauses per refill the earlier observation
reduced the wait in all three completed pairs. Client eight still
waited over a second before acceptance in all four revised runs.
The fourth comparison stopped on an announced close on the previous
build. Keep that failure separate from late replies. No shipping
change (#303).

## 609 · Why does an idle connection pay for shutdown?

[Separating the last discard loop](../bench/deployment/heap/sustained/parked/live/drain/)
reduced the .NET JIT continuation for Serve from 160 to 88 bytes.
At 1,000 open connections, both heap pairs saved about 70 KiB in total.
Client socket counts agreed with the kernel before, between and after
the two diagnostics. The library still returned its pooled buffers.

The split used less CPU across 5,184,000 persistent GETs. With a fresh
connection per GET it used 9.6% more in short runs. After a longer warmup
the direction changed across rounds. Keep the server unchanged (#296).
One regression check survives the experiment. Hold the first client's
write half open after FIN. Dropping the await on cleanup let a second
GET finish on the only slot during the first client's drain.

## 610 · Can a handler run after a badly ended line?

Not in C#, down to .NET IL. [Lean follows every path](../evidence/HEAD-PATHS.md)
from the bytes on the wire to the three handler calls. Each one has read
a whole head, with CRLF after every line. That is the rule behind two
published Node.js CVEs. The parts were proved before. What was missing
was the loop for a line in several reads, and that nothing goes around
the reader.

One altered build copies bytes unchecked after a CR. It serves a request
with a bare CR when the bytes come in three reads. A reader test caught
that already, but no proof did. Now one does (#298).

## 611 · Does Blood still leave clients without a reply?

No. With 256 clients at the default settings it used to leave 115 and
116 of them waiting for the whole run. [Now it answers all of them](../tests/server/admission/handover/comparison#what-changes-at-the-defaults)
in three rounds out of three, because a quiet connection no longer holds
a thread (#270). The slowest first reply takes about a second in Blood
and 2.8 in C#, where 128 places are the default.

## 612 · What does packing two segments on the stack save?

[A disposable .NET 11 writer](../bench/csharp/stack_pair/) saved eight
managed bytes per connection and 56 more after a separate body send.
Two builds matched on short writes, suspended 6 MiB writes and a
shifted-body control. Both first stopped in the allocation probe
before we warmed the constructor invocation.

At 64 KiB paired median server CPU fell 14% on a busy host. Comparing
the two independent medians gave the opposite answer. In zero of six
rounds did both candidates beat both controls. Keep the portable API
and Linux writer unchanged (#296, #295).

## 613 · What do the fastest GETs cost while nobody is asking?

The [Hyper comparison](../bench/scale/hyper/) added a second event-driven
store and repeated the whole schedule at 7780e93a. Earlier results
excluded Blood beyond 190 connections. All ten entries now completed
all five rounds. Replaying a new run rejects a missing server or an old
worker-limit placeholder. The original archives still replay separately.

At 1,000 active clients Hyper used 9.39 µs per GET against native
Rattle’s 11.33. With 10,000 quiet connections Hyper held 102.86 MiB
of process memory against Rattle’s 3.83. On a fresh connection C#
spent 300.56 µs of server CPU per GET against 28.81 on a reused
connection. Follow accept and teardown in [#295](https://github.com/davidfowl/wirelab/issues/295).
The same nginx build moved 3.86× on paired p99. Use the
[gap report](../bench/scale/hyper/#follow-a-gap-to-github) to select
experiments. The [sustained load gate](https://github.com/davidfowl/wirelab/issues/9)
still needs a separate client machine.

## 614 · Can fewer initial readers prevent Rattle's later growth?

[Let pending returns through an idle worker gate](../bench/soak/rattle/worker_recovery/active_return/).
All 64 blocked handlers could still enter. In a separate four-worker
trace, each worker reached its 500 ms expiry before a second wave.
The gate passed every cold start in one order. Reversing the builds
kept fixed upload RSS 408 KiB below the comparison at the last
reading but still missed the growth limit by 48 KiB.

In the reverse mixed pair the gated process added **no** readers.
All 53 returned, yet quiet RSS grew 824 KiB. Anonymous huge pages
rose 2,048 KiB while unnamed mappings with huge pages disabled fell
1,224 KiB. The gate missed two of eight starts, the control four.
Tiny uploads cost more server CPU in both orders. Keep the server
unchanged (#257).

## 615 · Why did a drained listener wait two seconds?

Eight clients saw EOF almost immediately. The native Rattle keeper
retired the quiet sockets after about 100 ms, then waited for someone
else to wake it. A client returning FIN could hide that wait. Now the
keeper asks the monitor to recheck active workers once when the last
seat empties during stop. [Two paired runs and a model](../tests/server/shutdown/quiet/)
show why checking on every empty round would spin. A held handler
still received its full grace period (#338).

## 616 · Does less work on a partial head make other clients faster?

[Combining a saved line offset with a rounded buffer](../bench/blood/resume/)
cut explicit handoff copies from 614,517 bytes to 115 across 1,094
Blood suspensions. Both broken controls returned every expected
reply. Counting the work caught the lost offset and repeated copies.
The largest saved buffer grew from 8,233 to 16,384 bytes.

Both combined launches used less final process memory than both
originals in all 16 fragmented rounds. All 4,224 probes met one
second. The worst probe on separate CPUs rose from 99 to 167 ms.
Pairing launches by round reversed the pooled CPU result on shared
CPUs. Keep the shipping listener and the existing deadlines (#291).

## 617 · Who owns the bytes of a stored file?

Blood copied a stored file into every reply. Now a handler can return a
shared reference, and the server releases it after the send. [A 1 MiB reply
costs a third less CPU](../bench/scale/README.md#blood-without-a-copy-of-stored-content)
and 29% more of them fit in a second. At 64 KiB the gain is 7%.

Holding that reference for a slow reader would have changed how waiting
replies are kept. Taking one copy at that moment changes nothing there, and
it is as costly as every reply was before. Sixteen waiting clients got the old
file through three replacements. Three altered builds lose the copy, do
not count it, or mix two contents. The checks catch each (#297).

## 618 · Can a request disappear between two tables?

The worker had removed an upload from its seat and had yet to publish
its slot. Both tables were empty. The old listener reported a drain
while the client still had one byte to send. Even reading both tables
at the same instant would miss this request.

The [new rule](../tests/server/shutdown/quiet/transfer/) follows the
connection from admission to release. Holding the worker at the handoff
made the old failure repeatable. The new listener lets the upload finish
or cancels it at expiry. TLC also found the reverse transfer. Lean shows
why the count works for any finite history of the modeled steps, assuming
the implementation keeps the count accurate.

A second stop command could also hit a closed pipe. With one command,
the original listener passed 118/120 paired cases and the changed listener
passed 120/120. The controlled schedule explains the upload. We still
cannot attribute every incomplete large reply to the same cause (#339).

## 619 · Can the first receive skip the idle wait?

[Trying a full window on a new Linux socket](../bench/csharp/first_window/)
cut receive calls from 241 to 163 for 80 closing GETs in a separate
trace. Both .NET 11 builds kept 160 epoll control calls. When the
first receive found nothing, the candidate had to return an unused
buffer before waiting.

Two stock launches missed the watcher observation. Keep that series
and the complete repeat. In zero of six repeated rounds did both
candidates beat both controls on CPU for closing GETs. The allocation
samples overlap too. Keep the existing listener (#295, #296).

## 620 · How much memory can a 12-byte record keep live?

A Rattle worker received events into a stack buffer. [Keeping one event
on the heap](../bench/soak/rattle/worker_recovery/poll_storage/) might
let the worker reuse its allocator segment after idle cleanup. With
64 workers that asks for at most 768 bytes of payload.

Quiet memory rose in 21 of 22 matched samples. Both builds read on
50 tasks in the first mixed period, yet the one keeping the record
used 1,788 KiB more. Only once did it finish lower, when the stack
build gained a 2 MiB huge page. We cannot tell which pages the
allocation kept live.

In both orders combined, retaining the record missed the growth limit
five times in eight starts, against two on stack. Keep the stack
buffer. The disposable builds predate the handoff fix in §618.
No shipping change or relaxation of the recovery rule (#257).

## 621 · How many connections survived the faster reply?

[Checking Blood's oldest idle connection sooner](../bench/blood/eligibility/)
cut the median for one queued GET from 184 to 128 ms. When the oldest
owner also sent a request, the change helped in only two of eight
pairs. In one trial both got replies in time, but two owners closed
for one arrival. In another, the fifth newcomer got an unexpected
close announcement. Keep the existing server (#303).

The reader can miss a deadline with data already waiting. Pausing
it for 550 ms made three verifications late. With delays on the
server instead, the eighth connection was still waiting for accept
at one second. Neither control explains the untraced failures.

## 622 · Can two programs agree while testing different code?

The old fixture and Hello already passed the [same 48 pipelines](../conformance/#can-the-client-wait-for-100-continue).
But each Blood and Rattle fixture had its own session loop. Now an
ordinary echo and health request pass through the [library session](../src/#how-much-code-does-a-fixture-test-exercise).
In disposable builds we changed just the shared decision to close at the
second response. Both programs in both languages closed there. The fixture
still returned 200 for health and Hello returned 404.

Reviewer `allocation_review` replayed the [lifetime control](../tests/library/README.md#does-the-fixture-use-the-public-session)
from a separate checkout of 6f09eef6 using the same native Rattle binaries.
Substituting the ordinary fixture failed at the second response. We also
caught the reverse substitution. The reviewer pointed out that a special
reply could inherit an ordinary writer's remaining timeout. A socket
trace of GET /health, /status/204 and /status/205 on one connection now
shows fresh ten-second send timeouts for both special replies.

The first native fixture theorem rejected seven groups of missing
obligations when we added the library module. The [fixture proof](../src/rattle/fixture/proofs/Lib.antt)
uses the same poll argument as the library under the new name. Both
targets passed with cached dependencies. That does not prove every
callback or make the blocking hosts equivalent to the public listeners.
All six programs passed the original schedules. The unchanged C# control
varied by over threefold in one [matched store run](../bench/history/#did-sharing-the-fixture-session-change-the-public-store).
The performance question remains open (#323).

## 623 · Did one waiting GET cost two connections?

A Blood worker about to announce close and a watcher about to retire
an idle connection can both see the same waiting client. [Pausing
each in turn](../bench/blood/return_seat/) made both give up a seat
even though both replies arrived on time.

Counting departures caught a refill that made the table look full
again. The first guard also stopped the watcher after one retirement
per scan. With 65 waiting clients the slowest reply took 9.2 seconds.
Fill each place before checking for another waiter and count the
watcher's own refills separately. The combined trial took 144 and
186 ms on the shared-session build and all 512 survivors answered.

Four recent eight-client bursts went from 1219–1274 to 854–929 ms,
at a higher median server CPU cost. Advance the candidate to review.
Public integration and the full server checks remain open (#303).

## 624 · What did it cost to release a worker's upload buffer?

On the Rattle listener after §618, a paused upload can outlive
its first worker's turn. [Moving its prefix into mapped storage](../bench/soak/rattle/worker_recovery/resident_entry/)
at the pause worked in all four eligible probes. It cost five more
reads in each than the earlier staged build. Keep the first rejected
timer trace too. A small unmap came after the final wake.

In two mixed runs the shipping listener used 93,204 and 99,292 KiB
at final quiet. With shared staging, guarded reclamation and the
new pause together that fell to 14,644 and 13,096 KiB. Both still
missed the growth limit. One also exceeded peak. Every candidate reader in
both last periods had already read in the first.

Reviewer `root` reversed the order from f71d2ac2. In both orders
the candidate completed fewer replies per active second and spent
more server CPU per reply. Reject it. The builds predate §622.
Recovery remains open (#257).

## 625 · How long should a slow batch affect the next request?

A single 16 ms operation alone can leave the .NET watch sharing for
47 more batches, even if each costs nothing. [Voting on four recent
batches](../bench/csharp/batch_vote/) forgets the delay after two
light ones. We saw the vote send a ready side to the pool before
the 200 µs cutoff. All 64 independent probes per build finished
while another callback waited. Without standby, all 16 waited too.

Twice on tiny replies both vote copies used less CPU than either
original. Each time the originals differed by more than the saving.
At 64 KiB the paired median saving was 1.46%. With an expensive
handler the median cost rose 7.18%. None of 18 comparisons cleared
the existing CPU rule. Only one of 72 runs had a watch thread we
could match across both scans. Keep the current listener and count
handoffs through watcher turnover before tuning again (#295).

## 626 · When does an accepted socket belong to the old generation?

A successful send still [does not establish dispatch](../bench/rollout/first_request/).
On the [native Rattle listener](../spec/ACTIVATION.md#preparing-an-inherited-rattle-listener)
we now separate giving back the queue from closing request admission.
The old generation must count an accept that won the lock even before
a worker has published the socket. Otherwise an apparently empty
listener can retire while it owns the first client.

In [eight matched pairs](../tests/server/shutdown/handover/rattle/) at
2b786b13 the replacement replied first. Finishing the old head then
worked eight times with preparation and zero times with direct stop.
Replacement median latency rose from 11.63 to 18.50 ms on a shared
host. The ranges overlap. Combined median child CPU was 3.09 and
3.14 ms respectively. Neither run bounds the cost under sustained load.

Reviewer `address_blood` compared the archived sources to the build inputs,
checked the executable against its verdict, replayed 112 rows and reran
all 14 schedules independently with that binary. The reviewer asked what
happens if expiry precedes the keeper's wake. In a disposable native build
we paused the keeper at expiry. The worker refused the late head. Removing
its deadline check admitted it. In the separate accept barrier, ignoring an
unpublished accept lost the first GET. TLC checks the ownership rules in a
[bounded model](../tests/server/shutdown/handover/rattle/model/). Refinement
to the compiled scheduler remains open.

The server suite passed on Blood and Rattle. On .NET, setup consumed
the separation needed for `olderFixed.finish` during builds. A .NET-only
rerun alongside other checks instead recorded `held.expire` at 2,137 ms
against 2,000 ms. With the other runs finished, all 24 .NET shutdown
schedules passed. A separate native buffered read-failure timeline saw
unexpected response bytes once. All 22 timelines passed when repeated.
No threshold changed and neither cause is established (#10, #291).

## 627 · Did fewer transfers to the pool save CPU?

[Counting dispatch decisions](../bench/csharp/watch_ledger/) survived
44 watch replacements in 10,000 small GETs and 13 in the same number
with 64 KiB bodies. Leaving out the replacement counter still passed
the blocked-handler check. Reconciling ownership counts caught it.

The watcher tried a second ready side itself before sharing on cost,
keeping the original 200 µs budget and standby. Pool dispatches fell
from 4,755 to 2,781 on the 64 KiB windows. In separate runs without
counters, both copies used more CPU and had worse p99 than either
original. Client scheduling and JIT cost also varied sharply, and the
candidate occupied the middle two runs. Keep the original policy.
The counts explain where transfers occur, without isolating how much
CPU they cost (#295).

## 628 · Can a late reader explain the wrong writer report?

The [mixed shutdown experiment](../tests/server/shutdown/mixed_clock/pressure/)
now puts either endpoint or both on the CPU shared with a Blood build
and a native Rattle theorem action. All twelve loaded stops passed
with the original 1,000 ms grace. The longest client runnable wait
during read 2 was 260.35 ms. In that stop the server had already
returned from printing by 442.83 ms. The client observed EOF at
491.84 ms and consumed the expected report at 492.49 ms. Waiting to
read a line cannot change its position in a FIFO.

The .NET diagnostic had stopped compiling. Its source edit selected
the final deadline check of a different overload. We now follow the
sampled transport call. Reviewer `allocation_review` rebuilt both
adapters at d279f9fd and reproduced the forced controls in reverse.
Both deliver all of body 2 and report interruption of 3 first. One
passes the final check on 2 and one fails it. Lean distinguishes
orders forced by disjoint print intervals from overlapping intervals
that admit either order.

These builds did not reproduce the unforced mismatch. Leave #235 and
#10 open. A future failure needs the remaining lines and the write
decision on the same stop. None of these observations identifies the
cause of the separate held-handler overrun in §626.

## 629 · Can the eighth waiter still get a reply in time?

The [guarded Blood refill](../bench/blood/public_refill/) passed the
six public server profiles, 26 pressure checks and 13 ordinary bursts.
All 242 arrivals got a complete reply within 151 ms. A second build
matched the public programs and repeated the capacity and reuse checks.

Eight waiters behind eight owners need seven intervals between turns.
With two deliberate 35 ms pauses per cycle, one can overlap the wait.
Lean puts the earliest eighth accept 995 ms after first notice. All
four runs missed one second before the server began that accept. In
three the measured completion intervals alone were already enough to
miss. Every admitted client could reuse its connection. Preserve both
checks and keep the candidate outside shipping (#303).

## 630 · Did the worker need five more reads?

[Resizing at the buffered append](../bench/soak/rattle/worker_recovery/worker_pages/)
saved five reads at each of four eligible pauses compared with the
first promotion in §624. All four still mapped one 512 KiB unit. Two
matched shipping read counts and two needed one more read.

In one mixed run all 57 second-period readers had already served.
Anonymous huge pages rose 10,240 KiB while other RSS fell 140 KiB.
A fresh listener with huge pages disabled still missed quiet growth
by 234 KiB. Reviewer `root` reversed the order and all eight candidate
starts passed. Across both orders the candidate missed four of 16
growth checks and no peaks. Shipping missed 15 and four respectively.

Keep the read repair for further tests. The native builds include
§622 and predate §626. The changes stay outside shipping (#257).

## 631 · How much does an empty connection slot cost?

[Holding four clients constant](../bench/deployment/footprint/) exposed
a second variable in our earlier C# memory comparison. We raised the
connection limit as we added clients. In two orders the collected JIT
heap grew 1.40 MiB just raising capacity from 28 to 1,024. Filling 996
more slots at that capacity added 1.30 and 1.32 MiB.

At 1,000 clients the unmodified JIT dumps each contained 2,000 Wire
objects. In separate runs after collection we found 1,000. None held
nonempty buffers. A control skipping the idle return retained 2,000
arrays. Codex session_review reproduced both ownership results.

The 3 MiB collected heap leaves much of the process footprint unexplained.
Keep the two interrupted runs separate. Measure pending accepts next
and preserve rollback before publication. No shipping change (#296).

## 632 · Can compiling two transport loops sooner save CPU?

Kestrel asks for full optimization on two long-lived socket loops.
[Trying that hint in the .NET 11 store](../bench/csharp/early_tier/)
changed the initial tier on the watch and send loops. All 903 method
bodies matched in IL. Both builds served eight independent probes
while a synchronous callback was blocked.

First-window CPU was 54% and 22% lower in the two pairs. Including
startup and warmup through both windows, the differences shrank to
4% and 11%. Later CPU changed direction between pairs. The tiered
JIT thread was still active, and client scheduling varied sharply.
None of the three comparisons cleared the existing repeatability
rule. Leave the runtime default and #295 open.

## 633 · How many idle connections should one queued GET cost?

A batch limit controls how many owners a watcher can retire. It cannot
tell the watcher when demand has run out. [With 24 idle peers](../bench/blood/one_waiter/),
shipping Blood closed three for a single arrival. Refilling between
retirements closed two when the last queue check was missing. Keeping
the check closed just one. At eight slots all three looked identical.

A reviewer rebuilt all three and reproduced the counts in reverse
order. All 54 arrivals across both orders met one second. The refill
kept eight more connections than shipping but spent more server CPU in
these short runs. Keep the standalone regression and the earlier four
delayed admission misses. No listener change. Leave #303 open.

## 634 · Can four pending accepts feed 1,024 slots?

[Yes, if the permit returns before the handler runs](../bench/deployment/footprint/accepts/).
Holding it through the handler stopped a 16-way barrier at four, in
TLC and on loopback. Both ordinary builds reached all 16 handlers,
refilled the slots and left the queued client to the next generation.

With four peers, capping pending accepts saved about 397 kB on the
collected JIT heap. With 1,000 peers only 24 slots were still waiting.
Replacing 20 accepts with semaphore waiters saved 6,080 shallow bytes
in those queues. Total managed savings changed sign across orders.

Keep the existing listener. Across 54 launches the limited copy never
beat both controls on PSS in either persistent workload. Retain the
interrupted timing series and the failed Linux thread-name check on
both builds. A separate managed count found six live watchers. #296
remains open.

## 635 · How much did delaying one worker save?

The [post-handover Rattle comparison](../bench/soak/rattle/worker_recovery/worker_accept/)
kept two workers eligible when quiet and tried one spare instead of
two while busy. With four held requests, the third worker first
polled after the second connection instead of the first. The narrower
gate still admitted all 64 blocked handlers and passed 14 handover
schedules.

It passed both partial-upload runs that missed quiet growth with
the previous gate. But mixed replies per second fell from 1,186 to
1,036 and from 1,256 to 1,075 in reverse. The repeat still missed
growth by 1,400 KiB. Anonymous huge pages rose 2,048 KiB while
other RSS fell 232 KiB. That identifies a mapping class without
identifying its owner.

Across eight starts each, shipping missed seven quiet checks, the
previous gate three and the narrower gate one. Keep the experiments
outside shipping and leave #257 open.

## 636 · How did zero threads serve the other requests?

The [failed Linux count](../bench/deployment/footprint/accepts/#a-failed-linux-check) and the managed counter disagreed. Setting the name before thread startup left the host name visible to Linux on this runtime. Moving the assignment into the running watcher made six threads visible with twelve handlers blocked on four processors. Reverting just that change restored zero.

[Three deliberate changes](../bench/csharp/watch_count/) separate the questions. Hiding names produced zero, removing the worker cap produced fourteen, and preventing takeover timed out. A generic failure in the same test used to conflate them. All 288 warmed probes completed within 500 ms. The earlier listener already passed the smaller dispatch check, so this is better evidence about worker counts, with no demonstrated speedup. [#295](https://github.com/davidfowl/wirelab/issues/295) still needs the CPU comparison.

## 637 · Can resident memory grow without another reader?

[Yes, even without huge pages](../bench/soak/rattle/worker_recovery/paired_pages/).
During one mixed Rattle start the wider gate went from 4,140 to
4,700 KiB. All 56 tasks that read bytes had already done so at
the first sample. The listener could not use transparent huge
pages. Neither a new reader nor a huge page was necessary for
this miss. We still cannot assign the increase to an allocation.

Across both page settings and both orders the narrower gate had
fewer readers in all 16 pairs. It passed all 16 starts where the
wider gate missed seven. Keep the earlier narrow miss in §635.
The narrower gate used less CPU per reply in only two of four
mixed comparisons, with different amounts of work delivered.
Leave #257 open. Compare equal completed work next while retaining
the timed windows and the middle readings.

## 638 · Can Blood save its place without a larger slot?

The [packed cursor](../bench/blood/resume/packed/) kept the 376-byte
slot. Over 1,094 handoffs it matched the larger design's 33 backward
line-feed comparisons and 115 bytes explicitly copied. Stock used
560,711 comparisons and copied 614,517 bytes. A maximum field still
left 16,384 bytes of capacity parked instead of 8,233.

Both packed launches used less proportional memory after fragmented
replies than both stock launches in all 16 placement-round pairs.
All 4,224 probes finished within one second. Ordinary GET throughput
fell 8.0% shared and 2.6% apart by median paired change. Pooling the
apart launches gave a much larger drop, from 54,639 to 39,151 GET/s.
Paired p99 rose about 14% on both placements. Keep the shipping
listener and #291 open. Compare the two cursor layouts directly
with the same buffer policy next.

## 639 · Can starting Blood's refill clock earlier save the eighth client?

With eight slots, each scan can retire one idle owner. Confirmation
takes 50 ms. Seven more turns take at least 700 ms. Losing 35 ms
per turn on either of two clocks leaves just 5 ms of a second from
the first observation. The client's deadline starts before connect.

[Lean and the native controls](../bench/blood/next_turn/) explain
why changing the refill timestamp alone cannot rescue the four
recorded misses if the observation gaps stay fixed. The observation
clock already puts all four past one second. In twenty new bursts all
160 newcomers answered a second GET. Seven initial replies were late
under deliberate delays. Six missed before accept. In the seventh the
watch accepted just inside the deadline and the first byte arrived
just outside it. Both ordinary orders passed. Keep the original limits,
the earlier ordinary reuse failures and [#303](https://github.com/davidfowl/wirelab/issues/303) open.

## 640 · Does Rattle still deliver more replies when every client does the same work?

The [equal work comparison](../bench/soak/rattle/worker_recovery/equal_mix/)
first caught a mistake in our test. A client owed 102 requests, but
Rattle closes after 100. Both orders now require the announced close,
EOF and one fresh connection for the last two replies.

Across 6,144 replies per start the narrower gate beat shipping by
17% and 6% in replies per second. Both experimental gates met the
memory limits. Shipping exceeded both limits twice. In reverse the
narrower gate had just 6 KiB left under the quiet growth limit.
Its CPU cost per reply rose 11% against shipping in one order and
fell 18% in the other. Keep [#257](https://github.com/davidfowl/wirelab/issues/257)
open. Separate staging and worker return costs from the gate change.

## 641 · Can a write return after the peer closed?

[The Blood reuse experiment](../bench/blood/reuse_clock/) separated
a TCP state sample, the client write, the reader's EOF notification
and the watcher's final decision. Twelve unpaused launches completed
16,341 replies without reproducing the two old losses. Pausing the
client loop for 300 ms made three writes return after the kernel
already showed CLOSE_WAIT and before the reader reported EOF.
Moving the pause changed the outcome to a noticed close.

Requiring 400 ms of idle time after service protected the returning
owners in four controls. It cost 15 late admissions in 48 attempts
after fresh replies. Lean exposed a conflict even at 300 ms. If the
first retirement waits that long after all eight clients arrive and
each of the next seven needs another 100 ms, the last decision is
already too late. Keep the shipping listener, both checks and
[#303](https://github.com/davidfowl/wirelab/issues/303) open.

## 642 · A remembered timeout that was wrong after a hint

[Rattle now sends stored content without a copy](../bench/scale/README.md#rattle-without-a-copy-of-stored-content).
1 MiB replies are 48% faster for 37% less CPU, and 64 KiB replies 13%
faster for 15% less (#297).

The same change skips a socket timeout that is already set. The first
version trusted the value too far. A 103 or a 100 Continue puts the
long write timeout on the socket, but the reply after it still
believed in the short one. Eight slow readers could then hold four
workers. Every existing test passed. A new one sends a plain request,
a hint and a large reply on each connection, then asks from another.
It timed out without the fix (evidence/check-slow-requests.py).

The [proof about late reads](../evidence/REFILL.md) stopped at the new
field, as it should. It now also checks that a read has its timeout set,
which it never did before. Two other native checks had stopped working
when the fixture gained two libraries (#323). Both run again.

Joining a small body to its head, to save one buffer in the call, cost
CPU and saved none. We left it out.

## 643 · When can returning owners help the next client?

In [eight-place Blood bursts](../bench/blood/announced_turn/), one
announced departure could leave the queue slower than none. The
experimental listener protected the remaining owners after that first
move. Lean showed why three returns still leave too little time under
the traced schedule. Four can fit if the listener notices eligibility
soon enough. One ordinary run began its last connect outside the proof's
50 ms premise. We kept its measured miss.

Rechecking when protection expires brought late replies from 22 to 16
of 192. Median server CPU rose from 4.46 to 5.51 ms per burst on this
host. Keep #303 open and leave the shipping listener alone. The next
experiment needs to change how quickly the queue can advance after
confirmed demand while preserving the single-waiter and reuse limits.

## 644 · What did packing the line cursor cost?

The [two Blood layouts](../bench/blood/resume/layout/) have the
same buffer transfers. The smaller slot saved 4 KiB over 512
connections. Both packed launches used less proportional memory
after ordinary GETs than both wide launches in six of eight
shared rounds and all eight apart.

Median paired GET/s rose 11.8% shared but fell 33.5% apart.
Paired p99 fell 13.6% shared and rose 71.6% apart. Keep the
shipping listener. The timing reversal leaves #291 open.

All 4,224 timed probes passed. A separate guard reported 1,077 ms
starting before 160 slow connections opened. In twelve fresh
runs the total stayed under 95 ms and the first verified GET
under 57 ms. The original wait remains unexplained.

## 645 · Does time spent queuing work change the next decision?

The [C# watcher experiment](../bench/csharp/watch_prefix/) stopped
the cost clock just before the first pool submission. Six of 911
mixed batches crossed the 50 µs threshold in the one-step comparison.
In five of those six, serving the prefix had already used more than
the 200 µs budget.

Both orders disagreed on CPU in every comparison. Later in the same
process the 64 KiB candidate cost 44% less in one pair and 26% more
in the other. All 288 warmed probes finished within 500 ms with a
callback blocked. Keep the original rule and leave #295 open.

## 646 · Can a smaller worker change keep Rattle inside its memory limits?

With the same worker gate and cleanup, [restoring the ordinary
upload path](../bench/soak/rattle/worker_recovery/ordinary_body/)
saved 12% and 19% of active server CPU per equal reply. Delivery
changed direction. Both experimental paths missed quiet growth
twice in ten starts each. In one ordinary mixed miss all 63
readers had already read bytes and no huge pages were resident.

A separate comparison of the shipping listener before and after
#297 completed all 24,576 replies and 96 planned refusals. Both
orders on both revisions exceeded quiet growth and peak memory.
On bd5c8d55 the peak excess was 21,184 and 9,304 KiB. Keep
[#257](https://github.com/davidfowl/wirelab/issues/257) open.
Trace what stays resident on workers that have already served a
request. Limiting first use alone cannot rule out another miss.

## 647 · A reply can arrive on time and the next GET can still fail

In the [Blood queue experiment](../bench/blood/confirmed_queue/) we
kept 50 ms to confirm demand and started checking again as soon as a
protected place was refilled. Late replies dropped from 24 of 288 to
zero. In one burst a newcomer then saw EOF on its second GET.

Two owners had returned almost together. With a longer reuse guard,
five of eight deliberately compressed trials still lost a newcomer.
Allowing a new queue check after a claimant released its place passed
all eight. The client timestamps alone cannot establish which worker
checks shared a millisecond.

Keep #303 open. When the client read EOF and left its end open, the
latest example missed 12 of 48 deadlines. Lean's sufficient budget
depends on when places become available. No shipping change.

## 648 · Can a prompt reply skip saving a line cursor?

The [Blood experiment](../bench/blood/resume/lazy/) keeps the
poll place unchanged. It fits the cursor next to the bounded
request count and writes it only for an unfinished head.
The slot stayed at 376 bytes. Two distinct pipelined replies
at the request limit ended with an announced hundredth close
and EOF.

Both candidate launches used less proportional memory after
fragmented replies than both stock launches in all 16 rounds.
All 4,224 probes passed. Paired ordinary GET/s fell 11.5%
shared and 1.1% apart. Pooled apart throughput moved the other
way. The first apart round coincided with competing compilers.
Keep all samples and the shipping listener. Leave #291 open.

## 649 · Which client waited 50 ms?

With one place draining and seven idle owners, the previous Blood
schedule missed 12 of 48 deadlines. [Overlapping observations](../bench/blood/drain_clock/)
met all 48. Both examples still missed the expected announcements.
The overlap build also used more median CPU in this sample.

Lean put the last decision past one second in both original traces.
TLC found a distinction the time bound could not express. A replacement
can arrive after a refill but before the next poll, so the queue appears
busy at every observation even though it emptied. We delayed the native
watcher to replay both orders. Inheriting earlier observations gave a
decision about 40 ms after connect. An empty poll first gave 51 to 54 ms.

Keep #303 open. Specify whether confirmation belongs to the queue or to
a particular arrival before changing the listener.

## 650 · How much of Rattle’s quiet growth is near the worker stacks?

[Return idle memory](../bench/soak/rattle/worker_recovery/guarded_residency/)
while leaving another waiter counted. Keep all workers eligible and
the shipping upload path. At equal work, final quiet RSS fell by
over 90% in both orders. CPU and throughput changed direction.
Guarded cleanup missed 6 of 10 starts and shipping missed 9 of 10.

Checking only the last reading would have passed the first guarded
equal start. The middle reading missed by 328 KiB with no new
readers. Even removing every newly present page near the blocked
worker frames would leave 184 KiB over. Mixed exceeded peak in
both orders. Keep #257 open and the shipping loop unchanged.
The earlier incomplete observation and traffic errors are retained.

## 651 · Does the C# request loop benefit from full optimization on entry?

The [Session experiment](../bench/csharp/session_tier/) changed one
method flag. Both .NET 11 libraries had the same 906 IL bodies. The
store compiled the request loop itself first at Instrumented Tier0
or FullOpts as requested. All 32 warmed probes completed while a
handler was blocked.

We kept the launches that shared CPUs with other builds and repeated
the comparison on two reserved CPUs. On the repeat, lifetime CPU
per 64 KiB GET rose 18.50% in one pair and fell 17.48% in the other.
Later CPU and sampled peak server PSS rose in all four pairs across
both series. Neither series cleared any CPU gate. Keep the shipping
default and #295 open. Which methods compile twice remains unknown.

## 652 · Does a full Blood buffer have to grow while it waits?

The [one-byte probe](../bench/blood/resume/full/) kept 4 and
8 KiB blocks at their original sizes when a receive found no data.
Both orders agreed. On EOF the original and probe listeners
returned an empty 400 and closed.

One new byte still doubled the block. The probe spent an extra
144 heap bytes across the wait and resumption. With 17 new bytes
it took two positive reads where the previous listener took one.
Both served the same ordered replies. Keep the shipping listener
and the earlier receive check unchanged. Leave #291 open.

## 653 · Does removing the listener closure shrink the process?

[No reliable saving in these runs](../bench/deployment/footprint/idle/).
We traced 1,000 empty reads in each of four .NET 11 dumps. The shared pool
held nine or ten 8 KiB arrays. No Wire held a nonempty buffer. Our first
replay overcounted peers at startup. One stream and both of its sides
survived a readiness exchange even though no peer was connected. The
reader now requires the socket, slot and waiting read to agree.

Passing the slot explicitly saved 40 bytes in a closure and added eight
to its runtime async frame. At 1,024 slots that saved 32 KiB regardless
of whether zero or 1,000 peers were connected. At 1,000 peers the median
process cost rose to 87.62 MiB beside 76.24 and 76.76 MiB for stock.
CPU reversed between rounds. Keep the current listener. Leave [#296](https://github.com/davidfowl/wirelab/issues/296)
open for further work. Compare ordinary process mappings before drawing
a conclusion from smaller managed objects.

## 654 · Who owns the reply that closes a busy connection?

[The socket that sent the request](../tests/server/admission/qualification/REUSE.md).
After #264, one client can finish 41 GETs across several connections.
The original checker missed a queue observation on the reply path and
counted requests only on the initial socket. Its meter also needed
startup hooks enabled for the JIT sample. Keep the eight failed launches.

The first corrected run and its independent repeat passed. Review then
found two impossible event orders that passed too. We added both as
controls and repeated the experiment in two checkouts. All 83,968 busy
replies and 16 waiting replies passed, including 38 announced reconnects.
One launch reached 318 ms p99. A 426 ms client pause in a different
launch tells us little about the server's own idle clock.

Lean proves the abstract attribution rule for any list of changes.
The live checker still depends on trace completeness and socket identity.
Close [#341](https://github.com/davidfowl/wirelab/issues/341) for this
workload. The earlier unexplained EOFs and sustained-load criteria stay
visible. No server change.

## 655 · Which C# loop compiled twice?

[Native .NET 11 JIT records](../bench/csharp/jit_repeat/) show one
Session compilation per process. Watch compiled again at two loop
locations across the stock launches. The portable symbols place
them at the locked event scan and the dispatch loop. Early
optimization of Watch alone yielded one 1,026-byte entry. Both
libraries passed the eight warmed probes with a blocked handler.

Keep the default. The two identical stock launches used 349.22
and 122.16 µs per GET over process lifetime. In all three comparisons
even zero CPU would fail the existing spread rule. JIT cycle counters
cannot attribute that process cost. Leave #295 open.

## 656 · Who paced the next Blood request?

The [Blood watcher experiment](../bench/blood/drain_dispatch/) passed
the held-open serial bursts with all three policies. The last owner
sometimes sent over half a second late because the client waited
for an earlier reply. Independent writers exposed lost reuse and
late admission. Keep both workloads.

Wait for the previous seat before looking for its drain. In the
quiet repeat, that order preserved 32 announced closes and 32
second GETs, yet two arrivals still missed one second. The model
rejected the reversed lookup order and still permits an overlap
at timeout. Leave #303 open and the shipping watcher unchanged.

## 657 · Does earlier allocation help fixed Rattle uploads?

The [fixed reservation experiment](../bench/soak/rattle/worker_recovery/fixed_stage/)
kept the §650 guarded workers and requested 256 KiB after 16 KiB
of accepted content on large fixed requests. Traced read widths
matched. Both orders reduced the worst fixed quiet excess,
from 812 to 75 KiB and 422 to 122 KiB. Both still missed the 10%
limit and used more server CPU per fixed reply.

Both mixed peaks came under budget, but quiet memory still grew
alongside anonymous huge pages. With 74,060 checked replies and no
traffic errors the staged build missed six starts out of ten, the
guard five. Keep the shipping code and #257 open.

## 658 · Is one less receive worth keeping a buffer per worker?

The [Blood window](../bench/blood/resume/window/) took a 17-byte
continuation in one positive receive at both full boundaries. On
a warm worker an empty read charged zero instead of 72 bytes.
Starting cold changed the result. Across four larger cases the
window charged 94,288 bytes forward and 90,184 in reverse against
82,560 for the probe. The first 8 KiB visit bypassed a 4 KiB growth.

Lean bounds requested space and reconstructs the input stream under
the receive contract. A separate replay reproduced the reverse trace
and prompted a correction. EOF checks must allow different workers
between runs. All 4,224 prompt probes passed, but ordinary GET/s
fell 0.07% on shared CPUs and 2.34% on split CPUs in paired rounds.
Keep both experiments out of the listener and #291 open.

## 659 · Did anonymous huge pages account for Rattle's quiet growth?

[The same guard and staged fixed uploads](../bench/soak/rattle/worker_recovery/stage_pages/)
missed all four mixed quiet checks under inherited settings.
Disabling huge pages for the listener alone passed all four,
but three fixed and one partial start still missed in that mode.

On fixed work, stage used less active server CPU per upload in
both inherited runs and more in both disabled runs. Only one
comparison kept its sign under every single-period omission.
Keep all 13 misses in 32 starts, the original defaults and #257 open.

## 660 · Does the C# Watch comparison settle after a pause?

[Compilation counters](../bench/csharp/jit_quiet/) advanced across
all 16 request brackets and by 617–670 methods per one-second
pause. A separate stock control with tiering disabled reached
three quiet brackets. First use of a fresh method still registered
after each run.

Early Watch beat both stock copies in the final window but lost
both pairs in the preceding one. Neither cumulative CPU comparison
passed. The brackets include warmup, so the counts cannot isolate
compilation during the timed GETs. Keep the defaults and #295 open.

## 661 · Can Blood recover the time by serving the first report first?

[Changing only the held order](../bench/blood/drain_budget/) kept
later reports behind earlier ones. With independent writers all
32 ordinary arrivals met one second and all 32 reused. In the
timestamped reverse run two connections closed before reuse and
two other arrivals were already late at first-byte receipt.
The client launched every return within 0.33 ms in that burst.

With one return there is no pair to reorder. The eighth newcomer
still took 1,014.095 ms once. Eight focused repeats with zero or
one return passed. Keep every miss and the existing listener.
Leave #303 open.

## 662 · Was the shutdown report already waiting?

In the [extended .NET 11 runs](../tests/server/shutdown/mixed_clock/pressure/late/)
47 of 48 loaded stops passed. Both writers reported success on the
miss, yet the client saw the last report at 1,159.99 ms. A deliberate
client pause reproduced that verdict with a line queued before grace
expired. Lean applied to the actual pipe observations distinguishes
the two. The first unread byte was visible by 67.59 ms in the control
and only after 1,026.31 ms in the loaded miss. That rules out a
timely report waiting unread. It cannot attribute the delay.

The ordinary replay had required reader 3 even when an earlier
mismatch prevented it from running. Four TLC witnesses now exercise
both writer 2 outcomes and both remaining report orders. Keep the
failed verdict in all four. All 3,908 standalone server schedules
passed. The original first-line mismatch remains unexplained.
Leave #235 and #10 open. No change to the listener or time limits.

## 663 · Do uploads account for Rattle’s fixed recovery misses?

[Separate the same eight uploads from twenty pairs of GETs](../bench/soak/rattle/worker_recovery/fixed_phases/).
Seven of eight concurrent starts and four of eight separated starts
missed quiet growth. Every reply and peak passed. With huge pages
disabled for the listener, staging took less CPU through the eighth
upload but more for the original concurrent work in both orders.

The reverse guard’s middle quiet sample grew by 588 KiB. No new
reader added pages in the measured worker bands then. Even crediting
all fresh band pages leaves a 246 KiB miss. Check the other resident
pages before changing allocation policy. Keep #257 open and retain
the shipping listener and original thresholds.

## 664 · Did compilation stop during the timed GETs?

[Reading the counters again after warmup](../bench/csharp/jit_window/)
found two flat intervals in 16. Including warmup hid both. In one,
Linux still reported 255 ms on the .NET tiering thread across the
wider scheduling samples. The process clock leaves at least 238 ms
for that group or unassigned work. A flat reading cannot certify
execution without JIT activity.

Turning dynamic PGO off kept tiering on and changed the first
native Session and Watch bodies. It won only the third window.
After all 34,816 GETs per process the CPU reductions of 9.38%
and 30.08% missed the paired rule. Keep the default and #295 open.

## 665 · Can the next Blood worker overtake a slow return?

[Holding one worker for 35 ms](../bench/blood/drain_events/) let
the next worker start first in all four delayed FIFO traces.
Keeping the seat check until the existing cutoff prevented all
four overtakes. Without diagnostics, all 32 arrivals in the delayed
comparison met the deadline and reused on the revised listener.

One delayed trace still failed. The final held owner started
before the preceding drain finished because the common deadline
had passed. Newcomer one lost reuse and eight waited 1,336 ms.
The revised listener also missed once without a hold or trace.
Keep #303 open and leave the shipping watcher unchanged.

## 666 · Can a quick first reply hide a slow launch?

In one start with 128 queued GETs the first client saw its reply in
3.53 ms. The last handler entered at 197.69 ms. Across two runs the
[paired startup screen](../tests/server/shutdown/slot_start/front/budget/)
met its declared targets in all 32 combinations. Each run still had
one measured start beyond 100 ms. Lean and Python agreed on the joint
decisions. Review exposed missing checks for collapsed timestamps and
undersized inputs. Both now have controls.

Keep #234 open. Reported process peak memory decreased in three of
192 processes, each switching from 128 requests to one. Keep both
rejected archives. Compare the process and kernel readings at batch
boundaries before deciding how to qualify the unchanged listener.

## 667 · What does the C reader prove before it has a socket?

The first stage of [#333](https://github.com/davidfowl/wirelab/issues/333)
adds a [bounded C17 reader](../src/c/README.md) for Linux. A checked
cursor reports the consumed prefix and leaves the next request in
place. Lean supplies the framing and exchange decisions. The reader
matched 256 frame reports and 48 chunk prefixes in release, ASan,
UBSan and TSan builds. Nine direct altered builds were detected.

CBMC checked three transition harnesses. Eva reported zero alarms
under the [reader assumptions](../src/c/README.md#what-the-proof-establishes).
The [local installer](../src/c/setup-proofs.py) reproduced those checks
in a fresh directory. These results cover the reader. Connection
handling and socket ownership come in later stages.

The wider run also caught two stale test dependencies. Supply the
ordinary mode in the Rattle first-byte fixture and follow all eight
Blood wrappers to their four shared encoders. The timeline and outbound
checks passed separately. The native repository gate is still open.

## 668 · When can the C handler see the next request?

Stage two of [#333](https://github.com/davidfowl/wirelab/issues/333)
adds the [buffered connection](../src/c/core/connection.h) and a C handler.
The transport reports how many bytes it wrote. The connection holds
the next request until the last write completes, even when the next
head is already in its input buffer. A handler can borrow the body
until the response ends. The [direct checks](../src/c/tests/test_connection.c)
cover short writes, the interim grant, absolute deadlines and storage.

The serial adapter passed 297 server and 28 storage schedules from
the unchanged kit in release, ASan, UBSan and TSan builds. The reader
proofs passed again and 14 direct changes were detected. This adapter
isolates connection behavior. It cannot measure progress under contention.

## 669 · Does a quiet C socket need a worker?

Stage three of [#333](https://github.com/davidfowl/wirelab/issues/333)
adds the [Linux listener](../src/c/core/listener.c). The acceptor and
eight workers share a bounded set of slots. A one-shot epoll event
identifies a slot and its generation. A partial read or a stalled
write returns the worker to the pool. A synchronous handler still
occupies a worker until it returns.

With 16 incomplete requests, a probe completed on the eight workers.
The serial and epoll adapters each passed 297 server and 28 storage
schedules in release, ASan, UBSan and TSan builds. The pressure checks
also passed with a single worker. An earlier release run saw EOF on
busy follow-up 15. Three isolated repeats and a full rerun passed
after separating the compiler and tests on different CPUs. Keep
the 250 ms idle rule and the original test. The cause is unresolved.

## 670 · What did the C socket checks add to conformance?

Stage four of [#333](https://github.com/davidfowl/wirelab/issues/333)
adds stop, address limits, protocol handoff and streaming to the
[C library](../src/c/README.md). The portable suite passed 3,908
server schedules. The shared pressure cases alone did not check
aggregate memory. Concurrent uploads and stalled replies now exercise
separate budgets. A direct completion check also distinguishes staged
shutdown from immediate disposal after a short stream.

The [nginx comparison](../bench/scale/README.md#how-many-workers-help-with-four-senders)
favored one C worker with four active senders across 1,000 sockets.
Single-process nginx led at 64 KiB. Retaining one small slot per quiet
connection helped memory. Batching epoll events gave mixed results.

Release remains open. The native Rattle build, full repository verdict,
remaining applicable controls and independent reproduction are pending.
See the [run history](../src/c/README.md#current-evidence) for the
timing misses and scope of the release, ASan, UBSan and TSan runs.

## 671 · Can the reported high-water mark move down?

Yes. During 36 of 384 pauses the Linux value fell between two reads.
In one process both Linux readings moved down at the next pause
while the .NET peak went up. The runtime reads the same status file.
The independent rollup measures current RSS and cannot recover a
historical peak. Keep both rejected archives from §666.

[Two new runs](../tests/server/shutdown/slot_start/front/budget/accounting/)
passed the original strict .NET check without an exception. At depth
128 the median front replies took 0.360 and 0.314 ms and the last
handler entered at 3.879 and 3.842 ms. Even charging the largest
constant clock offset allowed by the two pauses, all 32 timing
combinations passed. Independent replay and the lifecycle controls
support accepting this local startup cost for #234. Keep the registration
gate. The server code and production release criteria are unchanged.

## 672 · Does the rest of each worker stack explain quiet growth?

[Check all 2,051 pages per worker](../bench/soak/rattle/worker_recovery/worker_spans/).
Across 48 quiet cuts, the original bands accounted for all growth
in the merged worker mapping. In one reverse run with huge pages
disabled, RSS rose by 1,024 KiB. Only 136 KiB came from that
mapping. Another 884 KiB came from separate anonymous mappings
whose sizes were multiples of 2 MiB.

The largest resident amount in a single separate 2 MiB mapping
fell from 456–476 KiB per start to 60–64 KiB with staging. Three
of eight staged starts still missed quiet recovery. Five of eight
guarded starts missed. CPU costs changed direction, and a mapping
size cannot identify its allocator. Keep #257 open. Isolate the
first reservation before taking either change into the listener.

## 673 · Can buffered request lines skip a second async wrapper?

[Passing a pending ValueTask](../bench/csharp/buffered_head/)
cost 128 more bytes whenever a split field read suspended.
Passing just the stop offset restored the four stock allocation
counts. A deliberately dropped result passed two schedules before
suspension in the middle of Host caught it.

The direct branch passed the first CPU window and cumulative cost
through two windows. Through four, reductions of 19.27% and 37.09%
missed stock spread. In the one flat JIT counter interval a matched
tiering thread still recorded 25,568 ns strictly inside the client
clock. Keep the stock server and #295 open.

## 674 · Did an earlier accept get the client to a worker sooner?

[Trying one accept before the next poll](../bench/blood/drain_refill/)
cut the median vacancy to admission time from 57 to 46 µs in
32 traced arrivals per listener. The time through first worker
entry went from 122 to 123 µs. In the independent unlogged order,
one client waited 1,401 ms and another lost reuse. All eight serial
bursts passed on the candidate.

Keep #303 open. The pinned nginx idle comparison gives a speed
target for idle pressure. The returning clients here need a separate
comparison. Test whether drains can overlap without shortening any
owner's protection. Leave the listener unchanged.

## 675 · How much exchange CPU could a faster line reader save?

[The §673 direct branch in memory](../bench/csharp/buffered_head/cost/)
cut short-head line CPU from 268 to 153 and 244 to 114 ns in the two
orders. Even the most favorable line medians would save only 5.62%
and 8.65% of hosted CPU if the remaining work stayed fixed. Fifty
small fields left more room, but the stock line cost nearly doubled
between copies in one order.

None of the six complete exchanges passed the CPU rule. Keep the
shipping reader and #295 open. Measure the full field collection,
including parsing and creating header values.

## 676 · Did a complete response mean the write succeeded?

[Two .NET shutdown traces](../tests/server/shutdown/mixed_clock/pressure/share/)
both show 16 MiB, EOF and `interrupted 1` where the client expected
`written 3`. In one the final check saw cancellation. In the other
it passed. We had encoded only the successful tail in ordinary replay.
Now we retain both as failures and check the recovered line against
the task when the server clock is available.

Ten of 18 attempts passed under compiler load. All 16 surrounding
controls passed. No loaded stop reproduced the original writer 2
mismatch in #235. Keep #10 open. Capture writer 2's final check and
report even when the process never finishes dumping its clocks.

## 677 · Can a worker be overtaken before it has a claim?

[Pause the first returning worker](../bench/blood/drain_overlap/)
for 35 ms. In four traces a second worker started about 23 ms
earlier. Marking the first place before handing off the watch
put the second worker about 101 ms later. Keep one close claim.
Two positive polls can still mean one waiter.

Both ordinary marked repeats lost an announcement and a reuse
even with at most 1.05 ms of launch lag. A separate clock audit
failed on a successful delivery. Keep #303 open. Check reports
collected in one poll before the first marker can be installed.

## 678 · Can we keep just the first body reservation?

[The initial-only listener](../bench/soak/rattle/worker_recovery/first_reservation/)
kept resident amounts in separate 2 MiB mappings small. But a fixed
length of 262,145 bytes made a 512 KiB mapping grow to 1 MiB. The
full stage avoided that remap. A 4 MiB body never exercises the
final cap under the modeled growth rule.

Guarded, initial and staged each missed quiet recovery in three
of eight starts. Every peak and response passed. The two changed
builds missed only with concurrent GETs. Growth in the worker
mappings could cover those six excesses at a fixed baseline.
Keep #257 open and shipping unchanged. Separate new and returning
readers' stack use while keeping the final cap.

## 679 · Can an already owned name replace a fresh string?

[The private C# reader](../bench/csharp/fields/neighbor/) reused the
preceding name on an exact ASCII case-insensitive match. Fifty repeated
fields saved 49 strings, or 1,568 bytes per exchange. Both collection
runs cleared the CPU rule. Neither full exchange did. A length-only
mutation mislabelled the fourth field after Host. Keep the current
reader and #295 open. Revisit this if actual requests show frequent
runs of identical names.

## 680 · What would a client-only dashboard miss during rollout?

[The 1% rehearsal](../bench/rollout/canary/) returned the expected body
on 24,000 local GETs. We stopped each of the three examples. The edge
covered 59 failed attempts with its local response. Counting only final
status would have reported zero failures. A second run covered 64.
After disabling the route, neither run made another upstream attempt.

For a first real deployment, monitor the upstream result separately.
The switch can stop new routing decisions. A request already forwarded
can still finish after the next local request. The fixed greeting and
loopback tests leave real traffic, sustained pressure and application
behavior open in #9 and #10.

## 681 · Can the two C# field savings clear the CPU rule together?

[Combining direct lines and adjacent name reuse](../bench/csharp/fields/paired/)
saved 1,568 allocated bytes per request for fifty repeated names.
Complete exchange CPU fell 22.37% and 15.72% against the faster
stock copy. Both reductions missed the spread between stock copies.
In forward order with distinct names, both combined copies cost
more CPU than both stock copies.

All four split schedules matched stock allocation. A length-only
comparison still mislabelled the fourth field after Host. Keep #295
open and the listener unchanged. Look for work paid by every short
exchange before revisiting repeated names.

## 682 · Is there a deployment switch for the C# memory gap?

[The 1,000-socket Native AOT trial](../bench/deployment/footprint/conserve/)
isolated GCConserveMemory from first-generation sizing. At 1,000 senders
the median paired memory saving was 1.14%. Server CPU rose 6.84% and
release p99 rose 12.07%. In both workloads the option used less memory
than both defaults in only two rounds of six. Keep the default.

Both stock copies held less memory than Go in every round. After one
GET per socket the stock median was 8.22 MiB at 1,000 senders, below
nginx at 8.75. After another 96 GETs per socket it was 17.46 MiB versus
8.79. Track how anonymous memory grows through later waves before
attributing that difference to idle connections. #296 stays open.

## 683 · Does a smaller download frame pay for itself?

[Share one immutable pattern](../bench/soak/rattle/worker_recovery/worker_frames/)
across the staged Rattle listener's responses. The native callback
reserved 40 bytes on the stack instead of 16,392. Both programs
returned every byte with the same write sizes over all 251 offsets.
Returning readers gained no extra pages in the measured stack bands
by the final cut, down from 23 to 60 pages per start across those
readers.

Quiet misses fell from six of eight to one of eight. Keep an earlier
interrupted observation and the original callback's miss with it.
The shared listener delivered fewer replies per active second in
all eight pairs and cost the client more CPU in each. Its remaining
miss exceeded the limit by 72 KiB even after crediting all worker
mapping growth. Keep #257 open and the original callback. Separate
receiver costs from retained memory outside the worker mappings.

## 684 · How much time does the last Blood follower have?

[Marking the first owner during collection](../bench/blood/poll_pair/)
kept two reports in one watch turn from starting together. The
second worker entered 100–106 ms later. All seven followers joined
in every marked trace. Seven full drains take 700 ms, leaving at
most 50 ms for other work before the 750 ms cutoff when the group
forms before the first drain.

At full capacity and zero offset, both orders still retired a
newcomer. In one burst 130 ms elapsed between dispatch and the
start of a single drain. In the other a drain finished 35 ms late.
Two further misses had timely first bytes and late verification.
All 36 matrix cases passed. Keep the listener unchanged and #303
open. Separate wake delays from reply work at the slow handoffs.

## 685 · Is a pending read a one-time cost?

[Move the first wait into the C# connection loop](../bench/deployment/footprint/first_fill/).
A JIT heap walk had found a 104-byte Fill continuation per waiting
connection. On Native AOT the experiment saved 102–106 allocated bytes
**per GET**. End memory fell below both controls in all 12 rounds.
With 1,000 senders the paired median fell 15.70%. With four senders
it fell 3.99% and server CPU rose 3.25%, missing our threshold.

The two builds passed the same reuse and handover checks. Only the
original kept the three proof links for the first wait, EOF handling
and head reads. Keep the current server and #296 open. Separate
client and server cores before interpreting the timing.

## 686 · Who turns off a failing canary when every client gets 200?

[Watch the upstream result](../bench/rollout/canary/automatic/).
After stopping each of the three example servers, nginx returned
the local greeting and recorded a 502. The monitor removed the sample
flag. All 60 selected requests among the next 6,000 stayed local.
An independent rerun observed three fallbacks in one trial and an
8.28 ms interval in another with a 5 ms poll. A controlled 503
showed that an earlier forwarded request can finish
after a later request has already been served locally.

The first termination test left the switch on. The command now handles
ordinary termination. Abrupt monitor death and a same-size wrong
response remain outside the guarantee. This was loopback traffic.

## 687 · What happens if the rollout monitor dies?

[A separate helper now expires the sample](../bench/rollout/canary/automatic/#what-if-the-monitor-itself-dies).
Before this change nginx still forwarded a GET on the same connection
250 ms after the monitor died. After killing or pausing the monitor
with the helper in place, all 387 selected GETs sent after disarming
stayed local across C#, Blood and native Rattle.

TLC found an ordering mistake in a deliberately changed model.
A delayed monitor could create the switch after cleanup had checked
for it. The same trace failed against reversed Python operations.
Withdrawing the source of the hard link first prevents that late
publication. This assumes the helper gets to run and one owner
controls the directory. The experiment used loopback only.

## 688 · Does Rattle agree with the proxies too?

Yes. [Behind nginx, HAProxy, Apache and Go](../comparison/proxies/) native
Rattle gives the same answer as C# and Blood to every ordinary request
and to all 37 with a hidden one. Refused uploads keep their 413, and no
cut upload counts as complete.

One control had gone stale. Blood moved the code that collects an upload,
so the build meant to accept a cut one no longer did. It is repaired, and
all nine faults are caught again (#79).

## 689 · Can C# move less work around a 64 KiB reply?

[Keeping slices local until a send blocked](../bench/csharp/reply64/)
lost both forward pairs and won both reversed pairs. Neither order
cleared stock spread or beat the pinned nginx sendfile process.
Keeping ready reads on the watcher until its budget check also
missed the CPU rule. Both listeners served eight probes while an
unrelated handler was blocked.

One window had flat compilation counters. A matched tiering thread
still spent 1.31 seconds on CPU strictly inside it. The shared host
gave no matched quiet comparison. Keep #295 open and both changes
outside the shipping listener.

## 690 · When does a 40 ms burst miss a 50 ms target?

[Repeat the C# first-read comparison beside nginx](../bench/deployment/footprint/first_fill/paced/).
A burst starting 20 ms late and finishing in 40 ms misses its target
by 10 ms. Across 4,608,000 timed GETs, 279 of the 557 missed waves
fit inside 50 ms once released. Lean and Python agreed on all 5,376
wave decisions including separate allocation probes.

The inline wait used less process memory than both stock launches
in every round. At four senders its paired CPU rose 1.43%, missing
the same gate as §685. The stock Native AOT store used less idle
memory and CPU than four-worker nginx in all 24 pairings and ended
above it on memory in every one. Keep #296 open. This experiment
changed no shipping code or proof links.

## 691 · What if the digest is wrong after the whole file was sent?

A client streams a file and adds its digest as a trailer. The server
already has every byte when the client finds a bad value. The client
still holds the last chunk. If it never sends that chunk, the server
sees an upload that was cut short and not a complete request.

So [all three clients](../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end)
check the whole trailer section before any of it goes out ([#340](https://github.com/davidfowl/wirelab/issues/340)).
A peer compared every byte of 16 sections from each client. All nine
pairs of our clients and servers delivered trailers to a handler.
Removing one of nine checks from any client fails the test.

The [RFC table](../evidence/RFC9112.md) had two sender rules marked as
not binding our clients because they could not send trailers. That
stopped being true with this change, and both rows now cite the test.

## 692 · When is a hint any use?

A server sends `103 Early Hints` with the address of a stylesheet and
then works on the page. Our clients read the hint, counted it and threw
it away. The caller could have fetched the stylesheet in the meantime.

[A caller can now see each interim reply as it arrives](../examples/client/README.md#see-early-hints-as-they-arrive)
([#342](https://github.com/davidfowl/wirelab/issues/342)). The test peer
sends one hint and nothing more until the client has printed it, so a
client that saves them for the end fails.

An altered client that ignored the caller's failure passed at first. It
kept waiting and closed the connection when its time ran out, and the
test only asked whether the connection was closed. It now requires the
close at once. All 15 altered clients fail.

## 693 · Can an upload reuse its reader between workers?

A [native Rattle candidate](../bench/soak/rattle/worker_recovery/upload_reader/)
kept the empty 8 KiB reader with a parked upload once it had collected
16 KiB. Both fixed starts still missed recovery. Reuse raised active
server CPU per fixed reply and lowered throughput in both orders.
A one-byte upload could never qualify, yet one tiny run gained 2 MiB
of anonymous huge pages.

The first mixed candidate logged six errors. Strict replay rejects
that order. One control also saw three idle expirations instead of
two. Its repeat passed. Keep the original failures, all four mixed
growth misses and both mixed peak misses. The measurements use
3d50286b and the staged collector. No shipping change. #257 stays open.

## 694 · Can the C server build without a fixture or application?

Yes. [The core](../src/c/core) builds a static library from a clean
directory with no handler, routes or entry point. The [example](../src/c/app)
and [fixtures](../src/c/fixtures) share an [echo handler](../src/c/handlers).
The [build check](../src/c/tests/build.sh) copies only each target's
dependencies and checks the linked executables. GCC 14 and Clang 19
passed. The hardened release passed 3,908 portable server schedules.

[Memory ownership](../src/c/README.md#memory-safety-and-release-builds)
remains a caller obligation. The [socket runs](../src/c/README.md#current-evidence)
passed in release and each sanitizer mode across repeats. Busy-client
closes and shutdown timing misses remain unexplained. See [#333](https://github.com/davidfowl/wirelab/issues/333).

## 695 · What is left after the sockets go quiet?

The first [paced run](../bench/deployment/footprint/first_fill/paced/)
ended with about 15–17 MiB of stock Native AOT memory. Using the exact
same binaries for [three groups of 1,000 connections](../bench/deployment/footprint/first_fill/paced/retained/)
in each process pushed that to 39.36–41.52 MiB. Two quiet seconds
changed little. Four-worker nginx stayed near 8.8 MiB.

All eight diagnostic processes reached that quiet point without a
Gen 2 collection. After two forced collections stock reported about
3 MiB of managed memory with all 1,000 sockets still established.
Every socket served another GET. Returning buffers and closing peers
can leave the process holding pages. Size a trial from ordinary runs
over repeated traffic. The diagnostic intervention supplies no bound
on when the runtime will return memory on its own. #296 remains open.

## 696 · How can a 61 ms pause exceed the C listener's 250 ms idle minimum?

The client times from receipt of a reply. The server times from its
write. In [two ASan observations](../src/c/README.md#when-did-the-idle-clock-start)
the server had counted 270 and 264 idle ticks when it retired the
connections. Both closes preceded the next attempted send. These are
still failed busy-client checks. A client clock alone cannot attribute
earlier misses.

The [test build](../src/c/tests/idle_timing.py) joins the two clocks by
peer port. The [direct check](../src/c/tests/test_quiet.c) exercises 249
and 250 ms without sleeps. A queued byte kept the connection alive.
The listener and shared test are unchanged. See [#333](https://github.com/davidfowl/wirelab/issues/333).

## 697 · Did the sample reach the application?

A 200 response with the expected length can still carry the wrong
body. The [opt-in monitor](../bench/rollout/canary/automatic/#try-a-sample-without-stopping-the-application)
now probes the running example directly while watching nginx.
A changed last byte switched the original client connection back
to the local reply without restarting either process. A late body
also stopped the sample.

Across two loopback runs all 24,000 replies matched. Only 125 of
12,000 requests in the enabled windows went upstream. Of the next
12,000, nginx selected 132 and forwarded none. The direct probes
are excluded from those counts. A run with zero candidate replies
is inconclusive. A real trial still needs an approved route and
window, an operator and checks from outside the proxy. #346 covers
the local command only.

## 698 · Can we inline the first wait and still verify it?

Inlining the first C# wait saved about 104 allocated bytes per GET.
The compiled caller no longer contained the call our checks looked for.
The [new comparison](../bench/deployment/footprint/first_fill/checked/)
matched the emitted code to the original read, including the branch
for pipelined bytes and the shared exit through cancellation cleanup.
It allowed the three existing Lean checks to run on the folded model.

The compiler also reused the cancellation selector for a field name
length. Lean checked that every read of that slot follows a store
since the change of use, across 1,199 instructions. A missing store
failed even when we recomputed the proposed proof data.

This experiment trades a simple call check for a trusted comparison
of two IL layouts. The timed Native AOT executable remains separate.
The [four-sender CPU gate](../bench/deployment/footprint/first_fill/paced/)
still failed by 1.43%. We kept the shipped code and #296 open.

## 699 · Did the Native AOT compiler see the code we checked?

The timed server was a native executable. The first replay of the
proofs used a separately built DLL. We [rebuilt both servers](../bench/deployment/footprint/first_fill/checked/native/)
in clean trees and kept the exact DLL named in each compiler response
file. Both DLLs matched the proof inputs. Both executables matched
the three measurement archives. The folded IL checks and Lean passed
again. The compiler, linker and runtime remain trusted.

The first loopback pass used a control route. We repeated the check
on the measured GET with the actual stored bytes. Each build passed
535 EOF cases, including waiting for previous replies before starting
the next request. The paired CPU gate still failed. This changes the
evidence for #296 and leaves the server unchanged.

## 700 · Can a successful sample fail after we turn sampling off?

Yes. nginx had already forwarded a GET when we switched sampling off.
The [controlled origin](../bench/rollout/canary/automatic/test_late.py)
finished with 503. nginx supplied the usual greeting and a 200.
The first count saw no failure. The completed log recorded a fallback.

The [final check](../bench/rollout/canary/automatic/#did-any-upstream-replies-finish-late)
compares the original prefix with the drained log, counts the later
replies and checks an optional independent total. It can withdraw a
success. It cannot promote an inconclusive observation. The operator
still has to establish that the route has drained.

We kept both early misses, one traffic window and one 221 ms direct
check against a 200 ms budget. The rebuilt examples and a separate
same-host replay passed 24,000 loopback GETs together. All 12,000 after
disarm stayed local. #347 covers this rehearsal. A live trial still
needs a designated endpoint, operator and window.

## 701 · What did hardening cost the C listener?

The [paired trials](../bench/scale/README.md#what-do-the-c-release-protections-cost)
did not resolve a consistent cost. At 1,000 open sockets the throughput
change went from +6.3% to −15.8%. At 100 sockets even two copies of the
same executable differed by 11.6%. The three runs checked 5,760,000
measured GETs. Keep the release flags. The [test-only timing probe](../src/c/README.md#when-did-the-idle-clock-start)
left the release binaries byte-identical. See [#333](https://github.com/davidfowl/wirelab/issues/333).

## 702 · Can a small reply skip the pending writer?

The [.NET 11 experiment](../bench/csharp/scalar_write/) tried the socket
before recording a single buffer. Both warmed writers already measured
0 B/op. At 100 open connections, median server CPU rose from 30.75 to
36.51 µs/GET. At 1,000 it fell from 36.46 to 31.26, but the improvement
failed the repeat rule in both orders. Only four GETs were in flight.

Keep the existing writer. Keep the new regression too. A full socket on
the first send must preserve the whole buffer. A short send must preserve
only its suffix. [Lean](../bench/csharp/scalar_write/Scalar.lean) shows
how advancing one byte too little duplicates a byte. The loopback check
caught that change in a real DLL. The next question for
[#295](https://github.com/davidfowl/wirelab/issues/295) is how much
reader and dispatch CPU remains when no client reconnects.

## 703 · Why did C# sometimes cost twice as much?

.NET was still compiling. In [28 trials](../bench/scale/README.md#when-has-net-finished-compiling)
with 1,000 open connections, the four above 20 µs per request had 335 to
617 ms of compilation inside a measurement of 0.6 s. The socket watch
handed over the same small share of the work in all of them. Our warmup
of 200,000 GETs ends near the last large burst. Use 500,000. We did not
reproduce the 37 to 47 µs of the slow run, so that link is likely, not
shown. No server change. See [#295](https://github.com/davidfowl/wirelab/issues/295).

## 704 · What did 100 requests per connection cost?

4% to 16% of CPU per request, for a number nobody had justified. C#,
Blood and Rattle now carry 1,000, like nginx. Pairs of builds that differ
only in the limit show the saving in [all three](../bench/scale/README.md#what-did-the-higher-limit-change).
On a full listener a client still gives up its slot after 100, so nobody
waits longer than before. In the [run of all servers](../bench/scale/README.md#all-servers-at-e5ca4181-with-1000-requests-per-connection)
Blood and C# used less CPU than one nginx process on small replies in
every round, and Rattle did on 64 KiB. The machine slowed during that
run. See [#350](https://github.com/davidfowl/wirelab/issues/350).

## 705 · What does a waiting request promise?

[The 27 December report](reports/2026-12-27/README.md) ends with five
questions about every request: who owns it, what it holds, what can
advance it, by when, and what happens if that never comes. Prose kept
leaving one of them out. [Vigil](../vigil) is a small language in which
the only way to block is a `wait` that answers all five, and the
compiler refuses one that does not. It runs a scenario under every
schedule on a clock of its own, or under many seeds when the scenario
is too large, and each scenario states the outcome it expects.

The compiler and explorer are Blood with the standard library only.
Facts about the machine are not in the language. A processor, a thread
per connection, an event loop, a crash and a supervisor are
[modules written in Vigil](../vigil/std), and so is the HTTP listener.
Thirty-two files hold 91 scenarios. A deliberate mistake is a `mutant`
in the same file with a scenario that must fail.

Two results came out that nobody put in. The first `100 Continue`
client waited only for 100, so a 408 left it waiting for ever. Limiting
a worker to two requests a connection did not stop a busy client
overtaking a waiting one until the pool served waiters in the order
they arrived.

Only one scenario is checked against a build: three deadlines over the
[27 recorded reader-clock trials](../tests/server/shutdown/reader_clock/README.md)
give the recorded verdict on each. The ninth-client scenario gives
1,221 ms at eight places beside 1,240 and 1,039 ms in the two traced
Blood runs, with its 41 rounds and 30 ms pause read from that
experiment. The rest restate designs and add no evidence about C#,
Blood, Rattle or C17. Exhaustive search still cannot take five
identical clients acting at one instant. [The README](../vigil/docs/trust.md#what-does-this-establish)
lists what each check does and does not show.

## 706 · Does the C17 listener stop the way the scenario says?

The [shutdown scenario](../vigil/models/shutdown.vigil) was a model with
round numbers. A [host](../tests/server/shutdown/vigil/README.md) for the
C17 listener now records the scenario's marks through the public API,
and `vigil judge` holds five recorded stops to it. In each, the request
in hand got its 200, the one that could not finish was cut when the
1,000 ms grace period ended and its client was told, and a client that
came after stop was refused. Five controls whose handler ignores
cancellation returned 2,900 ms after stop and fail `gone_in_time`.

`wl_serve` returned 1,050 ms after stop every time. The model had said
exactly the grace period. The allowance is now a named policy, set to
the 1,000 ms of [SHUTDOWN.md](../spec/SHUTDOWN.md), and the client's
patience is one too. The cause of the 50 ms was not looked for.

`judge` used to apply deadlines only. It now also applies any `always`
or `finally` that reads marks alone and names the properties it cannot
ask of a recorded run. Here that is `workers_return`. This is one
schedule on one machine, and C#, Blood and Rattle are still open. #351.

## 707 · Can a slow download leave its worker?

Yes, in Blood and Rattle, if the handler makes the content one piece at a
time. A callback that writes a whole reply is stuck in its own loop, so
the server cannot take the worker away. The new handler gives the next
piece [when asked](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes).
Twenty clients that stopped reading 24 MiB downloads kept four workers
free, and a new client waited 1 ms. Uploads that a handler reads itself
still hold a worker ([#356](https://github.com/davidfowl/wirelab/issues/356)).
See [#291](https://github.com/davidfowl/wirelab/issues/291).

## 708 · Do Blood and C# stop the way the scenario says?

[Entry 706](#706--does-the-c17-listener-stop-the-way-the-scenario-says)
held the C17 listener to the shutdown scenario. The
[same host](../tests/server/shutdown/vigil/README.md) now exists for
Blood and C#. Five recorded stops of each meet every judged property.
Blood returned 1 ms after its 1,000 ms grace period and C# 3 to 8 ms
after, beside 50 ms for C17. No handler started for the late client in
any run.

The first controls passed when they should have failed. A Blood handler
waiting on a flag has its wait ended at expiry. A C# handler awaiting a
delay that ignores its token is abandoned. A handler holds either
listener only by keeping its thread, so the controls now spin and block.
Each then returns 2,900 ms after stop and fails `gone_in_time`.

A C# host that lent the library its own listening socket left the late
client unanswered until the host closed it. The recorded runs let the
library open the listener. A Blood handler has no clock, so a watcher
stamps its marks up to 200 microseconds late. Rattle is not run yet.

## 709 · Does a real server find the end of each request at every cut?

Yes, for the scenario's two requests. [framing.vigil](../vigil/models/framing.vigil)
cuts them at every place. We [sent the same pieces](../tests/framing/marks/README.md)
to C#, Blood and Rattle, and `vigil judge` accepts all 112 cuts of each.
A driver that swaps the two replies is refused. So is each server when
altered to take a body to be one byte short, at every cut.

The scenario needed a correction first. Its requests had no `Host`
field, so a correct server must refuse them. With one there are 112 cuts
in place of 94.

The altered servers also corrected the driver. A byte left from a body
joined the next method, and `oPOST` is a valid name. The driver compared
only targets and bodies, so it called the buffer empty. It now compares
methods too. #352.

## 710 · Do the connection scenarios describe our servers?

Two of the four did not. They were written from a report, and
[CONNECTIONS.md](../spec/CONNECTIONS.md) says something else.

- [credit.vigil](../vigil/models/credit.vigil) let an upload wait up to
  five seconds for body credit. The page says 503 at once. The model now
  refuses, and waiting is one of its mistakes. So the scenario that gates
  on resident memory now refuses the second burst where it used to delay
  it by 190 ms.
- [slow.vigil](../vigil/models/slow.vigil) ended a slow reader when the
  listener had no free place. The page ends the oldest waiting reply when
  those replies pass 128 MiB. The model now does that, and its
  expectations stand.

[ninth.vigil](../vigil/models/ninth.vigil) and
[workload.vigil](../vigil/models/workload.vigil) take our 10 s deadlines
from [the listener module](../vigil/std/http.vigil) and gave the same
results to the millisecond. Each number that still differs from a
server's default says why. The rule for slow readers is in the module too.

[pieces.vigil](../vigil/models/pieces.vigil) called 10 s the default write
deadline of both servers. It is 30 s. These are still models. Nothing
here was run against a build. #353.

## 711 · Can a server's tests ask the scenario?

Now they can. `vigil vectors` prints what one function of a scenario
returns for the inputs its file lists. We gave it `body_len` from
[framing.vigil](../vigil/models/framing.vigil) and
[sent its 12 heads](../tests/framing/vectors/run.py) to C#, Blood and
Rattle. All three agree with it, and none agrees with an altered value.

The scenario was wrong first. It looked for `content-length: ` anywhere
in the head, so `x-content-length: 7` promised seven bytes. It also took
the first of two different lengths, which
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3) makes
an error. Its own two requests never showed either.

Writing the lines as JSON showed that `observe --trace` did not. It left
line ends inside strings, so 20 lines of the framing trace could not be
read. Both now use one writer. #355.

## 712 · Can Vigil search five clients that act at once?

Yes. Five clients of the thread-per-connection design at one instant took
140,003 states and now take 1,381. Our listener module with five did not
finish in 400,000 and now takes 4,356. When processes differ only in a
number, `vigil check` tries one of the orders that differ only in which
is which.

That is wrong for a model that can tell the numbers apart. So the search
makes them opaque and starts again without the shortcut if the model
calculates with one, orders them or compares one with a plain number.
Fifteen small models that do so are
[tests](../vigil/src/vigil_tests.blood). Five breaks of that rule are
caught. All 98 explored scenarios keep their verdicts and worst cases.

The work found an older mistake. Two requests marked at one instant were
kept in one order only, so an `order` property could miss a violation.
The search now keeps both. No scenario here changed its verdict.
[credit.vigil](../vigil/models/credit.vigil) starts its uploads from one
process now, which took its unreduced search from 21 s to under a second.
#354.

## 713 · Does Rattle stop the way the scenario says?

Yes, in five recorded stops of the native build. The request that could
finish got its 200. The one that could not was cut when the 1,000 ms
grace ended and its client was told. The late client was refused within
0.9 ms, and the listener returned within 1.4 ms of the grace period.

Five controls whose handler sleeps through the stop hold the listener
for 2.9 s and [miss the budget](../tests/server/shutdown/vigil/README.md).
A Rattle handler has a thread of its own and has to look at the shutdown
handle. All four servers now have this trace, on one machine and one
schedule. #357.

## 714 · Does nginx reuse its connection to our servers?

Not with our canary settings, which send `Connection: close`. With one
kept connection it does. In [three loopback runs](../bench/rollout/canary/reuse/README.md)
each of C#, Blood and native Rattle answered all 12 to 28 sampled GETs
on one socket, with no fallback and nothing forwarded after the switch
went off. The older trials could not show this. They kept the browser's
connection open and never looked at ours.

An origin that closes each time and an nginx that keeps no connection
past one GET both send correct replies, and both fail the check.

Running as root hid the switch from nginx and nothing was sampled. The
driver handles that now and the README says so. Codex wrote the check
and could not run it. We reviewed it and ran it. #349.

## 715 · Does the C17 server find the end of each request at every cut?

The [framing scenario](../vigil/models/framing.vigil) had been sent to
C#, Blood and Rattle. A [small server](../tests/framing/marks/c17/marks.c)
on the C17 library's public API now takes the same 112 cuts.
`vigil judge` accepts the marks of each, and the first request was
answered between the pieces in all 60 cuts that leave it whole.

Two controls fail as they should. Swapping the two replies in the driver
breaks `replies_in_request_order`. A copy of the library altered to take
each body to be one byte short is refused at all 112 cuts. This is one
run of each cut on one machine, with a build at `-O2` and not the release
flags. #358.

## 716 · Did replies in pieces slow anything down?

No sign of it. In a new [run of all servers](../bench/scale/README.md#all-servers-at-33f09d0b-with-replies-in-pieces)
Rattle, Blood and C# with Native AOT beat one nginx process on throughput
and CPU in every round with 1,000 connections open. So did all four
servers with 1 MiB replies. C# spent 13% to 40% less CPU than nginx on
small replies. The machine was unsteady, so only differences that hold
in every round count.

## 717 · Does a reused connection answer each request as itself?

[reuse.vigil](../vigil/models/reuse.vigil) had three mistakes that
identical requests cannot see, and only assertions to catch them. It now
marks each reply as the answer to its own request or not, so a recorded
run can be asked. [A driver](../tests/framing/reuse/README.md) sends the
four schedules to servers on the C#, Blood and C17 public APIs, and
`vigil judge` accepts all twelve runs.

A small server with each mistake passes the identical GETs and is
refused on one schedule, the one the model names: a changed target, a
changed Host, or two requests in one write. The controls are a Python
server and not altered builds. Each schedule ran once on one machine.
Rattle is not run. #359.

## 718 · Is the next server easier with our material?

We could not measure it. Two builders wrote the same small server in Java,
one from the RFCs and one that also had our specification, models and kit.
[Both passed](../comparison/next_server/README.md) the gate at the first
try and all 80 checks we had set aside before they started. A careless
server passes 32.

The builder with our material took 18 minutes and the other 33. Most of
the gap was one hunt for connections that the kernel reset for lack of
memory, while both were load testing on the same machine. So we claim no
saving. One piece did show in the code: that builder read
[credit.vigil](../vigil/models/credit.vigil) and reserved the whole upload
at once. The other gave out memory in parts, and stalled uploads blocked
the rest until its load test showed it.

Its notes were the useful part. Rules were hard to find among the
evidence, so the [kit](../conformance/README.md#start-a-new-server) now
says what to read first. SECTIONS.md and START-LINES.md seemed to disagree
about a long request line, and no longer do. A next pair needs a harder
task, with streaming and a stop, and two machines. #332.

## 719 · Why did the Blood checks fail on main?

Vigil had joined [the Blood workspace](../workspace.blood). There
`blood test` in `src/blood` also runs the tests of every other member,
and 38 of Vigil's failed because they look for models in their own
folder. Lint and the [build order check](../evidence/check-blood-order.py)
failed for the same reason. Nothing was wrong in a server. Vigil has left
the workspace and is still checked by [its own script](../scripts/ci/vigil.sh).

## 720 · Can C# save memory without spending more CPU on a small GET?

For [this paced run](../bench/deployment/footprint/first_fill/writer/),
yes. We combined the first read inside the session loop with an initial
256-byte response rent. That left the input window alone. The two
changes together saved about 105 allocated bytes per GET. End PSS was
below both stock launches in all twelve comparisons. Paired CPU fell
7.88% with four senders and 3.54% with 1,000.

With 1,000 senders, p99 from the scheduled start rose 3.46%. One round
reached 99.66 ms even with a lower write-to-reply p99 than both controls.
We need both clocks. The small reply also never forced the new writer
to grow. Keep the change experimental and measure that cost before
changing the library. [#296](https://github.com/davidfowl/wirelab/issues/296)
stays open.

## 721 · How many places does one arrival need?

With 24 idle owners, [the Blood listener](../bench/blood/current_refill/)
closed three connections for one arrival. Refilling one place and
checking the queue again saved two owners. Omitting that last check
closed two. At eight places all three builds passed, even when every
client had begun its next request. We need both sizes.

Both guarded repeats at 512 places passed. They cannot explain the
earlier ordering and busy reuse failures. The candidate stays out
of the listener pending [#303](https://github.com/davidfowl/wirelab/issues/303).

## 722 · Does a resumed Rattle upload repeat socket setup?

[Both forced pauses](../bench/soak/rattle/worker_recovery/first_nodelay/)
led to another TCP_NODELAY call when the upload was the first request.
Moving one GET before that same upload removed both calls. All four
starts returned the exact credit and served a successor. The extra
call after the header varied. These traces count work and cannot
price it or show that memory returned to the OS. Reapplying the
setting can flush queued output. The listener is unchanged and
[#257](https://github.com/davidfowl/wirelab/issues/257) remains open.

## 723 · When does a smaller C# response buffer rent more memory?

With a 78-byte head, one extra body byte took the writer from 4,352
bytes rented at 4,018 to 8,448 at 4,019. At 8,115 the body stayed in
its own slice and the writer needed just 256 bytes. Lean predicted
the range under the measured pool sizes. All 112 observations matched
on the two socket paths. These counts include reused arrays.

In the [1 KiB comparison](../bench/deployment/footprint/first_fill/writer/growth/),
the combined build used 9.52% less CPU per GET and 7.22% less end PSS
in the median paired comparison with 1,000 senders. In the first
round it used 10.56% more end PSS than the mean of the two controls.
We required lower PSS than both controls every time. Keep the library
unchanged and [#296](https://github.com/davidfowl/wirelab/issues/296) open.

## 724 · Can a handler read a slow upload without keeping a worker?

Yes, in Blood and Rattle, if it takes the upload
[one piece at a time](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives).
The server calls it with what has arrived. With 160 unfinished uploads
on eight workers, a new client got its reply within 60 ms of the first
one. A handler that reads in its own loop still holds a worker.

The tests found two mistakes before this landed. Blood told the handler
that a chunked upload was whole when only the trailers were missing, if
the client paused there. Rattle kept the end of a chunk back until the
next chunk began, on a socket that the caller accepts itself. Both are
now [altered builds](../evidence/check-slow-requests.py) that must fail.
#356.

## 725 · Why did a returning Blood client miss a reply?

The client was on time. In [four traced runs](../bench/blood/current_refill/#the-waiter-can-be-fast-because-the-wrong-client-paid)
the listener retired its connection 87–89 ms before it was due to
send. Only checking the number of idle closures missed this case.

Keeping an owner already idle at handover until 600 ms of idle age
let it return at 350 ms. Waiting a full second missed the admission
target if it stayed quiet. The result held after the upload-handler
merge. Split busy admission left under 5 ms on a repeat. Keep the
candidate experimental and [#303](https://github.com/davidfowl/wirelab/issues/303)
open pending the shipping checks.

## 726 · Which C# change saved 104 allocated bytes per GET?

The [four builds](../bench/deployment/footprint/first_fill/writer/split/)
separated the effects. Both builds with the inlined first read allocated
about 306 bytes per GET. The other two allocated about 410. Only the
combined change met the CPU and memory requirements at both sender
counts here. The prior memory miss remains unexplained. Keep
[#296](https://github.com/davidfowl/wirelab/issues/296) open.

Reducing the caller's write budget by one byte left the selector's
compiled code identical. Its proof still passed. The new Lean check
on the caller caught the change, and the stream observed two writes
for a closing reply that should fit in one.

## 727 · Did the C sanitizer runs include the shared observers?

They did not. [The C gate](../src/c/README.md#what-did-the-shared-scenarios-add)
now links the framing, reuse and shutdown observers to each build's own
archive. All four builds passed after an empty-body correction in the test
host. The C quota test now takes its limit from the adapter because the
shared port list includes servers with different limits.

The [write comparison](../bench/scale/README.md#can-one-send-replace-two-for-fixed-c-replies)
found no median CPU savings from combining two sends. One worker used
less CPU on small replies but served fewer large ones. The server is
unchanged. The native repository gate remains open for [#333](https://github.com/davidfowl/wirelab/issues/333).

## 728 · Does draining every socket return C# memory to baseline?

[Three groups of 1,000 peers](../bench/deployment/footprint/first_fill/writer/repeated/)
left the experimental Native AOT build at 33.01–34.02 MiB with an
empty listener, against 36.52–41.20 MiB for stock and 8.77–8.82 MiB
for nginx. Reversing launch order reversed the CPU comparison.

On separate probes the managed estimate after forced collection
fell from about 3 MiB with 1,000 peers to 1.6 MiB without them.
No full collection happened naturally. The last GET sweep, elapsed
time and cleanup all contribute to that difference. Keep the earlier
memory miss and [#296](https://github.com/davidfowl/wirelab/issues/296)
open. The server does not force collections.

## 729 · Can a reused connection give the right response for the wrong reason?

All three [controls](../tests/framing/reuse/) answer three identical GETs
correctly. Change the middle target or Host and a handler that remembers
the first value gives itself away. Send two requests together and the
control that discards read-ahead misses a reply.

The [native Rattle handler](../src/rattle/README.md#checking-connection-reuse)
returned the expected target and authority in all 12 replies. That connects
the fourth server to the same four [Vigil schedules](../vigil/models/reuse.vigil)
for [#362](https://github.com/davidfowl/wirelab/issues/362). One write
on the client still tells us nothing certain about how many reads the
server made.

## 730 · How long did the driver wait to issue a GET?

During [144 native Rattle upload waves](../bench/soak/rattle/worker_recovery/current_bursts/),
2,875 of 2,880 small GETs waited longer for the driver to start them
than to finish the exchange. The longest took 170.942 ms, of which
164.263 ms elapsed before dispatch. Keep both clocks and try a
separate GET process before attributing the delay to the server.

All 5,184 operations passed and every wave restored 32 MiB of credit.
Quiet RSS grew after every period in all four starts. All four missed
the 10% cold growth limit. Both fixed-length runs also exceeded the
peak and full growth limits. Lean agreed with all eight growth checks.
Keep [#257](https://github.com/davidfowl/wirelab/issues/257) open.

## 731 · Does less spare capacity help a fixed upload?

[Two explicit reservations](../bench/soak/rattle/worker_recovery/buffer_trial/)
cut native Rattle's final quiet RSS by 52.4% and 51.5% across the two
orders of a fixed 4 MiB workload. Ten smaller fixed controls and 23
chunked controls ended at the same vector capacities on both builds.
Both staged fixed processes met peak and longer growth limits.

The first three quiet readings still grew by 14.84% and 14.86%, above
the 10% ceiling. In both runs most of the increase came between periods
one and two. A stalled upload can also reserve the full 4 MiB after
delivering just 256 KiB. Keep the patch experimental and
[#257](https://github.com/davidfowl/wirelab/issues/257) open.

## 732 · Which flag did the Blood Early Hints proof read?

The [103 host](../tests/server/hints/) passed its socket tests while
the admission proof stopped before Lean. The compiler put the flag
at byte 226 of Response. The check still expected 130. We now match
the setter and the reader against one pinned layout in every exported
copy. Reviewer `memory_direction` reproduced the Lean check and rejected
a stale offset in the secondary setter alone. A later write outside
the checked prefix still escapes this comparison. [#366](https://github.com/davidfowl/wirelab/issues/366)
changes only the verification of the host.

## 733 · What does an idle disconnect cost?

[Keep GETs fixed](../bench/deployment/footprint/first_fill/writer/reconnect/)
and replace 1,000 peers once. Stock Native AOT held 32.18–32.59 MiB
after drain, up from 16.42–16.55 MiB. The collected empty heap on
separate probes stayed near 1.6 MiB. Turnover, pauses and the mix of
warmup and paced GETs all changed.

[Returning on idle EOF](../bench/deployment/footprint/first_fill/writer/reconnect/idle/)
saved 215–230 allocated bytes between groups per replaced peer but
added 6–10 bytes per paced GET. With seven groups the candidate beat
both stock processes on end memory in zero of six rounds. Keep the
shipping code and [#296](https://github.com/davidfowl/wirelab/issues/296) open.

Moving the ordinary exit to the retry after a blank line and removing
the active guard changed four counters without changing any replies.
Lean checked that distinction in the model. Two ordinary extraction
checks still stop on the experimental build. A separate comparison of
the compiled guard and its caller let us replay the existing head proofs.

## 734 · Why did the single-stop check fail?

The [shutdown driver](../tests/library/outcomes.py) now tests both fixed
and chunked replies. The mock returned a fixed body for both and expected
only two reports. The [test](../tests/server/shutdown/quiet/transfer/test_driver.py)
now checks both paths, the two reads that finish, four stop reports and
one command per stop. It failed at 5846192d and passed with the updated
mock. The driver and server are unchanged. Found during [#333](https://github.com/davidfowl/wirelab/issues/333).

## 735 · Did uploads in pieces slow anything down?

No sign of it in a new [run of all servers](../bench/scale/README.md#all-servers-at-c4b7d29c-with-uploads-in-pieces).
But it corrects the last run. There Rattle and C# seemed to serve more
small replies than nginx in every round. nginx was unsteady then. This
time it was steady, and all three are level with it on throughput.
C# still spends less CPU in every round, and Rattle about a quarter more.
A lead in five rounds out of five can still be a slow neighbour. #292.

## 736 · Why did memory stay high after the last upload?

In a [native Rattle repeat](../bench/soak/rattle/worker_recovery/stage_owners/),
seven simultaneous 4 MiB reservations became eight, then seven again.
Ordinary resident pages rose by 3,812 KiB and stayed there. Each wave
ended with zero owners and the full 32 MiB credit. The measurements
cannot identify the retained pages.

[Guarded idle cleanup](../bench/soak/rattle/worker_recovery/stage_owners/guard/)
cut final quiet RSS on fixed uploads from about 37 MiB to 2–4 MiB.
Both independent repeats still exceeded 10% growth. Both guarded
mixed peaks exceeded the plan. Keep the listener unchanged and #257
open. Cleanup after an idle interval cannot control an earlier peak.

## 737 · What changes when the first byte arrives?

[Two C# reader experiments](../bench/deployment/footprint/first_fill/writer/reconnect/frames/)
explain why a smaller wait can cost more. Moving the idle EOF decision
to the caller saved eight bytes on the first suspension but added a
64-byte wrapper on a required refill. The larger cost was the partial
line. Saving the G of GET held two 8 KiB arrays per peer. Starting
the second rental at 256 bytes saved 7.57 MiB across 1,000 peers until
the line grew. The Lean prefix proof passed. The existing compiled
reader check stopped, and the CPU result reversed with launch order.

We also saw two idle peers holding input arrays in one snapshot per
build in the rental comparison. The other eight idle snapshots across
both experiments were empty. All 56,000 replies passed. The [idle
gate](../bench/deployment/footprint/first_fill/writer/reconnect/frames/report.py)
still fails. Keep the shipping reader and #296 open.

## 738 · Why did byte 257 cost more than the whole saving?

With 1,000 peers paused on the same X field, the [Native AOT
experiment](../bench/deployment/footprint/first_fill/writer/reconnect/frames/scratch/native/)
used 19.76% less process memory at 256 bytes and 22.26% more at 257.
The direction reversed in all six rounds. The earlier heap walk counted
equal direct array sizes at 257. It used a fresh process for each width.
Here each connection had already held the shorter prefix. The counters
cannot identify every resident page left by that history. Sending
the same prefix in one write cut the paired difference to +1.02%.
The final field size alone did not predict the cost.

The [compiled comparison](../bench/deployment/footprint/first_fill/writer/reconnect/frames/scratch/)
checked the growth helper and both append sites. Lean connected the
saved prefix to the split reader's reversed list. Passing those checks
still left a performance decision. On prompt GETs the candidate beat
both stock launches on end memory in zero rounds. Keep the current
reader and #296 open.

## 739 · Can a partial line stay in the input buffer?

[Keeping the prefix in the receive window](../bench/deployment/footprint/first_fill/writer/reconnect/frames/window/)
avoided the jump at byte 257. Across six paired rounds with 1,000 peers
paused there after shorter writes, median process memory fell 23.55%.
In a separate lease check, only the full 8,192-byte prefix needed a
second array to make room for CRLF. Lean checked the prefix and unread
suffix across a refill. The compiled comparison checked the new paths
in the managed input to Native AOT.

That space comes out of the next read. With 32 prefix bytes and six
more bytes of field and delimiters, the [echo](../bench/deployment/footprint/first_fill/writer/reconnect/frames/window/borrowed/)
could still borrow 8,154 body bytes. One more byte forced a copy.
On ordinary paced GETs paired median server CPU fell 1.74% but end
memory rose 1.58%. Only one of six rounds beat both controls on memory.
Keep the shipping reader and #296 open.

## 740 · Were the idle buffers just passing through?

Two of 30,000 stock [idle pauses](../bench/deployment/footprint/idle/duration/)
showed the same pending operation and the same 8 KiB destination at
three observations spanning at least three seconds. Both sockets then
served two more GETs. The test checks the operation version as well
as the array. A pool can lend a new operation the same array.

With the zero-byte wait removed in a control, all 6,000 pauses had a
nonempty destination. Keep the wait. The stock misses were one array
each in two different processes. This bounds the observed cost at
those samples, without explaining the rest of the footprint. The
zero-retention check still fails and #296 stays open.

## 741 · Can a decoded prefix predict the last chunk?

[Two reservation thresholds](../bench/soak/rattle/worker_recovery/chunk_stage/)
reduced peak resident memory on both eight-upload rotations. At the
first threshold a 24 KiB body could finish with 384 KiB reserved.
Across 126 paired completions the guard met every capacity bound and
the candidate missed 17. Lean located both ranges where the explicit
request alone is too large.

All 72 waves restored credit. In the first order quiet memory still
rose from 2,264 to 2,564 KiB before falling back. The independent
reverse passed, and the CPU direction reversed. Both short mixed
peaks broke their plans. Leave the native reader unchanged and keep
#257 open.

## 742 · Can a smaller idle frame cost more on every GET?

[Splitting Session](../bench/deployment/footprint/idle/session/) saved
304 bytes per idle connection on the .NET 11 JIT. The split also passed
both ordinary Native AOT gates. End process memory fell 17.08% and
paired median server CPU fell 2.88%. Then we made a field read suspend.
Both methods now needed continuations. Allocation rose by 419.375 bytes
per GET in all six rounds. Keep the shipping loop. The next experiment
should keep a partial head in one frame through the end of the fields.

The split introduced a return value. Zero meant stop and the updated
request count meant continue. [Lean](../bench/deployment/footprint/idle/session/Step.lean)
checked that the compiled quota increment avoids a collision on every
admitted counter. We compiled the mistake of returning the old count.
The first response looked fine. The second never came, on either
pipelined GETs or consecutive POSTs. The existing request-line check
also had to follow the parser call into the helper. The broader caller
proofs remain tied to the shipping method.

## 743 · Does cancellation end a reservation?

The producer has finished. Its last chunk is still waiting on the
transport. With three of four bytes reserved, can another connection
upload two bytes? [Vigil](../spec/vigil/response_credit.vigil)
expects 503 until the write settles, then 200 on retry. Asking the
transport to cancel changes the expected final chunk. It does not
return the reservation. Ordinary completion missed two of the five
deliberate mistakes. Adding cancellation caught both.

[Recorded C# traces](../bench/deployment/footprint/idle/session/after_fields/vigil/)
matched on both loop shapes. An altered build that returned credit
before dispatch admitted the second upload early. All three builds
ended with four bytes free. Checking just that final count would miss
the difference. Even the 503 could hide a return just before the write
settled. We added a checkpoint inside the transport to catch that case.

[Moving the split past the fields](../bench/deployment/footprint/idle/session/after_fields/)
removed the GET allocation penalty in entry 742. Suspending on the
body or write now cost 207.125 extra bytes per POST. The JIT saved
88 bytes per idle session but two idle reads still held arrays in
one snapshot. Native AOT process memory beat both controls in only
three of six rounds. Keep the current server and #296 open.

## 744 · What can a successful GET hide about the preceding wait?

We gave the C# Linux watch one readiness report on a quiet connection.
Both readers returned 200 for the next GET. Until that GET arrived, the
[stock reader waited with 8 KiB](../bench/deployment/footprint/idle/retry/)
and a private build waited with zero. The same distinction held on EOF
and graceful stop. These controlled reports can explain how a positive
wait arises. They do not establish the cause of the earlier snapshots.

[Vigil](../spec/vigil/idle_retry.vigil) checks the window separately
from the outcome. The [TLA+ replay](../bench/deployment/footprint/idle/retry/race.py)
asks what happens if the next GET arrives just before the reader waits.
We deliberately consumed a fresh notification without checking again.
All 27 bytes sat in the socket while the reader slept. The [Lean model](../bench/deployment/footprint/idle/retry/IdleRetry.lean)
separates the two obligations over arbitrary finite prefixes. An empty
receive destination alone cannot establish that the next arrival will
wake the reader.

The first retry added 24 bytes to each suspended JIT Fill. Reloading
the stream after the await cut that increase to 16. Both variants
passed the idle target in ten launches each. [Reload](../bench/deployment/footprint/idle/retry/reload/)
passed the paired Native AOT CPU checks, but end memory beat both
controls in only three of six rounds. Keep the shipping code and the
original targets in #296.

## 745 · Can Vigil prove a fact for every input?

Vigil explored the schedules a scenario lists. It could not say a fact
held for every input. [It now can](../vigil/docs/proofs.md#can-it-prove-a-fact-for-every-input)
for two shapes, with no solver. A fact under `forall`s over finite
domains is tried in every case. A machine with a start and a step is run
under every input until no new state appears, which covers input of
every length.

[lines.vigil](../vigil/models/lines.vigil) proves that the line reader
takes the one action the rule permits for each of 256 bytes in both
states, in 2,048 cases, and that it ends a line exactly where a
recogniser written from the grammar does, over 196 states. A reader that
holds one byte more than its limit is refuted by 65 bytes of content,
the shortest input that shows it.

A search that does not close fails and says how far it got. Three
deliberate breaks of the prover each fail a test. This is not
[LineBridge](../lean/LineBridge.lean): the limit is the one the file
writes, both sides are machines, and nothing checks the prover but its
tests. Facts about unbounded data stay with Lean. Vigil's checks now
live in `vigil/check.sh` and need nothing outside that folder. #369.

## 746 · Did the reader need help to return 200?

All 16 [loopback runs](../spec/vigil/traces/idle_race.trace) returned 200.
Eight altered readers needed another wakeup from the test. We made
the intervention observable. The [Vigil model](../spec/vigil/idle_race.vigil)
now checks the response, order, time and need for help separately.

The new induction support in entry 745 found the same missed wakeup
as TLC. A stale report wakes the reader, the receive would block,
a GET arrives and the watch reports it. Discard that report at rearm
and the reader can sleep with bytes queued. The buffer rule needs a
different test. A reader can preserve every notification while still
holding an unused destination. [Both checks](../bench/deployment/footprint/idle/retry/model.md#what-about-repeated-notifications)
cover 13 reachable states under five events each, for any finite
sequence before the first successful read. They assume one reader
and say nothing about when the OS will schedule it.

In a clean export of a442d2e0, `admission_gap_reviewer` reproduced
the measurements from the archives and checked the compiled inputs.
Two synthetic traces slipped through. One delayed the answer ten
seconds and one put the rescue after the answer. On the tree published as 240d981d the
reviewer confirmed both now fail, all three deliberate changes are
caught and the 16 regenerated traces match expectations. The review
replayed evidence without repeating the traffic.

The [shared readiness await](../bench/deployment/footprint/idle/retry/common/)
still used 120 bytes per suspended JIT read against 104 in stock.
Paired Native AOT CPU fell 12.34%, within the variation between identical
builds. Open memory beat both controls in three of six rounds, empty
memory in four. Keep the shipping reader and #296 open.

## 747 · Why does Rattle spend more CPU than Blood on a small reply?

We have [half an answer](../bench/scale/README.md#rattle-keeps-its-socket-timeouts).
With many connections open, Rattle set two timeouts per request that the
socket already had. Now they stay with the connection, and CPU fell 11%
with 100 open and 6% with 1,000. With four connections nothing changed.
There each worker sleeps and wakes once per request. Leaving the client
sooner, as Blood does, doubled the CPU, because every request then woke
another worker. #367.

## 748 · How much memory goes away when the clients leave?

Our earlier probe collected while clients were still connected. This
changed what we could learn from the empty listener. We [moved the
first forced collection](../bench/deployment/footprint/residency/)
past the final sweep and at least seven seconds of silence. After
seven groups of 1,000 clients, two Native AOT probes still held about
40 MiB. Two full collections took them down to about 7 MiB with
1.6 MiB of managed data. The ordinary hosts stayed at 39–41 MiB.

[Changing only the GC budget](../bench/deployment/footprint/residency/limit/)
on the same ordinary binary reduced paired end memory 67.35% under
turnover and 9.11% with persistent clients. The median CPU checks
passed. A different cost showed up in the scheduled p99. With persistent
clients it rose 59.87% paired and was worse than both controls in five
of six rounds. Seventeen late waves took at most 50 ms once released.
A delay can carry into later waves. These clocks cannot tell us where
the first one began.

`admission_gap_reviewer` replayed both archives at 356e4f6f in a clean
export and independently calculated the memory and latency changes.
The paired latency calculation now runs in the report. This review
used recorded traffic. Only the diagnostic hosts reported their
effective GC configuration. The 32 MiB budget fits this 1 KiB GET
experiment, far below [full capacity sizing](../spec/CONNECTIONS.md#how-much-memory-does-a-server-need).
Keep the defaults and #296 open.

## 749 · Why did 65 arrivals wait nearly four seconds?

A Rattle room held one new client while an old connection drained.
The next client paid that wait all over again. With four rooms and
512 places full, [48 of 65 arrivals](../bench/scale/rattle_watches/balance-burst.jsonl)
missed one second. The slowest took 3,784 ms. Let distinct waiters
serve their own grace periods concurrently and overlap the drains.
The [final trial](../bench/scale/rattle_watches/release-burst.jsonl)
took 346 ms at worst. Exactly clients 0–64 left. All 512 remaining
or new connections carried another checked reply.

That buys time with extra sockets. Each room can stage up to 16
waiting and 16 assigned to drains outside its occupied places.
[The model](../bench/scale/rattle_watches/Leave.tla) still permits
an extra retirement when a worker's claim expires before promotion.

In [the two active orders](../bench/scale/rattle_watches/#reverse-and-combined-results)
four rooms beat pinned Hyper in 8 of 12 pairs at 1,000 clients and
5 of 12 at 100. At 100 they spent 36% more CPU per GET. The larger
workload's paired rate advantage did not hold on standalone medians
in reverse order. Keep #368 as a measurement of the 441d535b adapter.
It predates entry 747. The shipping server is unchanged.

## 750 · Did a GC suspension start the missed deadlines?

The [diagnostic Native AOT runs](../bench/deployment/footprint/residency/pauses/)
had 30 late waves. Fourteen would have passed if the driver had counted
from release. In one case the last check came just 15 ms after release,
84 ms after the scheduled start. The [Vigil rule](../spec/vigil/pacing.vigil)
catches a clock reset when the previous wave stalls.

Only one of 16 first misses overlapped a recorded server GC suspension,
even when counting the time before release. Seventy on-time waves also
overlapped one. [Lean](../bench/deployment/footprint/residency/pauses/Overlap.lean)
checks what follows from the clock bounds. The trace cannot attribute
a delay to the server or rule out effects outside recorded suspensions.
The ordinary persistent p99 regression from entry 748 stands.

The independent reviewer `admission_gap_reviewer` replayed 2e4ec167
and found a 25 ms target passed the 50 ms upper bound. An exact target
check in the projection now rejects that change. This guard matters
when reusing the benchmark. Vigil alone still permits an early target.
On c786c994 the same reviewer reproduced the rejection, all 11 tests,
1,140 Vigil judgments, 1,152 Lean wave decisions and 15,552 interval
comparisons from a fresh export. The review reused the archived data.

## 751 · Can a target be too early?

Entry 750's standalone trace passed because an upper bound permits
any earlier time. [Vigil now checks exact durations](../spec/vigil/pacing.vigil)
with `deadline fixed: from origin to target exactly period`. The scheduled
target is fixed. A reply may still arrive early. We left the independent
[grid check](../bench/deployment/footprint/residency/pauses/pacing.py)
and the recorded times intact.

The five scenarios catch both resetting the clock and halving the
period. Replacing equality with an upper bound in the checker failed
all four new tests. The span test also caught matching a reply for
request 10 to request 1. Recorded scenarios now keep explicit policy
overrides when rebuilt for judgment.

On a fresh build of 58513f06, `admission_gap_reviewer` reproduced all
1,140 judgments. Standalone Vigil accepted 50 ms and rejected 25 ms
and 50 ms plus or minus one nanosecond. It still accepts an instantaneous
reply. The [archive check](../bench/deployment/footprint/first_fill/paced/clocks.py)
separately requires positive wave durations. No new server measurement
or change to the latency verdict follows from this replay.

## 752 · Who owes the next client a place when a worker is late?

An expired timer cannot tell us whether a worker has finished giving
up its place. In [the Rattle trial](../bench/scale/rattle_claim_expiry/)
one volunteer announced its last reply, then paused before releasing
the slot. After the 100 ms claim expired, the keeper closed another
idle connection for the same arrival. The independent run reproduced
both extra closures, with a 350 ms pause and with no return during
observation.

The keeper can promote that same waiter and count the finishing
worker against the staging space it leaves behind. On return the
worker refunds only that credit. Both runs with this change checked
512 live connections each time. With 65 simultaneous arrivals the
four-room variant took 296 and 343 ms at worst. A stalled worker still
costs its room a worker, a staging credit and further voluntary
handovers. The check assumes a responsive keeper and another worker.

With eight rooms and 1,000 active clients, the median paired rate
was 65% above stock and 1.7% below pinned Hyper. The same adapter
won five of twelve pairs against Hyper at both 100 and 1,000 clients.
The shipping server is unchanged. #370.

## 753 · Where was the request at the deadline?

Of [34,910 late GETs](../bench/deployment/footprint/residency/progress/),
22,414 had yet to begin the write on the Go driver. In 15 of 38
missed waves no client had started writing. In seven others every
handler had entered. Keep the whole deadline. It tells us what a
client experienced, even when the HTTP library has yet to see a byte.

We added a handler timestamp to the comparison host. The Go driver
and managed HTTP library hashes stayed the same. [Lean](../bench/deployment/footprint/residency/progress/Bounds.lean)
shows why the tenth handler needs ten writes to have started, even
when requests change order. This let us bound the clock offset with
anonymous ranks. The argument assumes one entry per exchange and a
constant offset. Neither identifies time spent sending the reply.

On 689a7e75, `admission_gap_reviewer` reproduced 1,152 wave classifications,
2,304 Vigil endpoint checks and the reset control from a separate export.
Changing 999 checked replies to zero left the last reply late, so the
wave verdicts still passed. We now check the published totals separately.
The original events were discarded. This replay cannot independently
recount them. Keep the earlier ordinary latency regression open. #296.

## 754 · Can the client finish before the server records its send return?

[Yes, in at least 42 GETs](../bench/deployment/footprint/residency/reply/).
One client checked the last byte at 63.94 ms while the server recorded
the successful return at 72.22 ms. Either thread can run first after
the kernel makes data available. A deadline on the return timestamp
alone would not tell us when the client got its reply.

Of 58,500 late GETs, 42,776 had yet to begin writing at 50 ms. For
13,544 others the send had returned and the client had yet to record
a complete status line. Keep the deadline and separate the two clocks.
The [Lean proof](../bench/deployment/footprint/residency/reply/Reply.lean)
assumes a constant offset and a correct pairing. Five classifications
changed within the offset bounds and remain uncertain.

On 1e806223, `admission_gap_reviewer` replayed 2,554 Vigil judgments
and independently recounted the 1,152,000 timed requests. A duplicated
witness escaped the grouped replay. It now fails a separate check.
The first limited pilot ran out of memory formatting the timing log
after drain. Both configurations were measured again with bounded
formatting. This changes the diagnostic tooling only. #296 stays open.

## 755 · What happens when all the busy clients land in one room?

With eight request workers, four independent poll sets leave only
two workers eligible when one room holds all the busy clients. In
[the native Rattle comparison](../bench/scale/rattle_active_skew/)
we warmed 1,000 sockets and kept 100 active. We checked their poll
sets before and after timing and reused all 1,000 at the end.

Concentrating the requests on one room lost all 16 pairs against
spreading them over four. The paired median rate fell 26% and
exchange p99 rose 74%, with server CPU per reply almost unchanged.
Two rooms helped compared with eight under concentrated demand,
but reached only 78% of pinned Hyper's rate. With work spread over
four rooms Rattle split the wins with Hyper, eight each.

The next question is whether workers can share ready work while
one poll set keeps responsibility for each connection. The measurements
do not establish which workers actually ran or whether a socket moved
between the two samples. The production code did not change. #373.

## 756 · Can a smaller upload buffer still leave more memory behind?

Yes. [The Rattle experiment](../bench/soak/rattle/worker_recovery/decoded_steps/)
allowed growth only after enough decoded bytes arrived. It met the
capacity bound in all 160 native comparisons, including every earlier
miss. In the independent reverse rotation the chunked peak fell from
43,432 to 33,232 KiB. CPU per completed request rose in both orders.

After the same run, quiet resident memory grew from 2,564 to 4,612 KiB.
Both short mixed runs exceeded their memory plan and the 10% growth
limit. All 72 rotation waves returned their credit. The capacity of a
live vector and the credit available for the next request tell us
different things from the pages the process keeps. We did not measure
which allocations held those pages. Keep the shipping policy and the
recovery gate open. #257.

## 757 · What does an eight-byte saving buy on a live server?

[Four C# response factories](../bench/deployment/footprint/response_size/)
each allocated eight fewer bytes in BenchmarkDotNet. The Native AOT
store allocated about seven to eight fewer bytes per GET. After collection
with 1,000 peers, both builds held about 3 MiB of managed data. A smaller
short-lived response can reduce allocation per request while doing little
for idle memory.

All 2,156,000 GETs passed. The candidate missed both CPU and both memory
targets. Its median scheduled p99 looked better in isolation. Comparing
each launch with the two controls in its own round reversed that result
to a 24.44% median increase. The independent recount by
`admission_gap_reviewer` at 12252438 caught this. We now show both views.
Keep the current library and target objects that survive a quiet period.
The focused checks caught a deliberate error that confused an
unknown length with zero. We did not run the full verification suite. #296.

## 758 · Does the saving in Rattle show beside nginx?

Yes, with many connections. In a new [run of all servers](../bench/scale/README.md#all-servers-at-3c4a16e3-with-the-timeouts-kept-in-rattle)
Rattle used less CPU than one nginx process in every round with 100
open, where it was level before. With 1,000 open it used 15% to 24%
less. On small replies over four connections it still needs 17% more.
C# with Native AOT was ahead with 1,000 open in every round last time
and is level now, so that lead did not hold. #292, #367.

## 759 · Can we catch stale listener controls before compiling them?

The [simulation](../tests/server/simulation/listener.py) passed 1,000
schedules, then stopped during its controls. Two source references had
moved when #350 distinguished a peer that had received its share.
A third substitution would have left the new condition attached to
the wrong check. All 27 controls now have the expected result, including
26 detected changes and one equivalent ordering.

Run `python -B tests/server/simulation/listener.py --check-sources` to
report every missing or ambiguous reference before rebuilding. The gate
runs it early and still exercises the compiled controls. This checks
the source text only. Found during [#333](https://github.com/davidfowl/wirelab/issues/333).

## 760 · How can a free slot still hold the last client?

[Twenty .NET 11 processes](../bench/deployment/footprint/after_drain/)
reached zero established connections. After 1,000 clients, the stock
listener had all 1,024 accepts queued again. The suspended slot methods
still directly referenced 1,001 disposed sockets including the setup PUT.
Four peers at a time over 250 groups left the same count. Setting the
local to null before waiting dropped that count to zero and reduced
the collected heap by 472–481 kB. No live descriptor was needed for a
managed object to stay referenced.

All 16 loaded [Vigil traces](../spec/vigil/traces/previous_peer.trace)
distinguish rearming from releasing the reference. The independent
reviewer `admission_gap_reviewer` reproduced the recount at 56282883,
then moved stop before rearm. The original final counts still passed.
The new sequence invariant catches that order across separate ticks.

All 7,092,000 ordinary GETs passed. Fresh connections used 6.76% less
paired PSS. With four persistent connections, paired CPU rose 5.86%
amid wide variation. Keep the candidate experimental and #296 open.
The Vigil suite and focused C# checks passed. Full verify.sh and
Native AOT measurements were outside this run.

## 761 · When is an idle worker really spare?

A [Rattle helper](../bench/scale/rattle_ready_helper/) could take a
neighbor's ready socket just when its own room counted it as free.
With demand spread across four rooms, 23 of 320 waves had an exchange
of at least 100 ms. Excluding workers polling two rooms from the
spare count brought that to zero in another 320 waves. This supports
the scheduling explanation. It does not identify the call that waited.

Across two orders the revised helper reached 99.5% of pinned Hyper's
rate with demand spread and 76% with demand concentrated. CPU per
GET was higher in both. All 28 admission observations passed. The
one-room delay control disables help. The independent reviewer rebuilt
the first helper and used the supplied revised binary for the reverse.
Keep the experiment off the shipping path. [#374](https://github.com/davidfowl/wirelab/issues/374)
leaves the scaling work in #292 open.

## 762 · Did we predict which sockets survived?

[The JIT heap walk](../bench/deployment/footprint/after_drain/) showed
that a free accept slot could still hold its previous socket. On Native
AOT we could count weak targets, but eight surviving sockets after
1,001 accepts could be any eight. We recorded the order of assignments
and asked [Lean](../bench/deployment/footprint/after_drain/native/Slots.lean)
for the last peer on each visited slot. A test swaps two peers without
changing the count. The comparison catches both the missing peer and
its replacement.

At 8, 128 and 1,024 slots the prediction matched every surviving peer
after drain on both stock builds. Clearing the local left zero on
Native AOT and one on JIT in these runs. That JIT object survived
graceful shutdown too. The weak targets tell us which objects survived.
Only the earlier JIT frame walk supplies direct ownership marks for Vigil.

[54 ordinary Native AOT launches](../bench/deployment/footprint/after_drain/native/)
showed 17.47% lower median paired PSS after draining fresh connections,
but CPU per GET rose 5.48%. The two persistent workloads also missed
the CPU target. Stock repeats varied enough that the cost remains
uncertain. An independent reviewer (`admission_gap_reviewer`) reproduced
the calculations from the saved samples. Keep the shipping server
unchanged and [#296](https://github.com/davidfowl/wirelab/issues/296)
open. Next, measure how often ordinary collections actually reclaim
these objects between bursts.

## 763 · Should Rattle work more like Blood?

With four connections Rattle spends 17% more CPU than nginx on a 3-byte
reply. Each worker sleeps and wakes once per request. Blood and C# let one
thread serve everything it finds, so we tried that in Rattle.

It [saved 15% of the CPU](../bench/scale/README.md#should-one-rattle-worker-serve-everything-it-finds)
and cost 11% of the throughput, in all five rounds. With more connections
or larger replies nothing changed clearly. Blood against Rattle shows the
same trade. We kept Rattle as it is.

Two early measurements were wrong. In the first, workers fell back to the
old way after the watch had changed hands once. In the second, the rule
for large replies read a counter that had just been reset. A system call
count and a 40% drop at 64 KiB showed them.

#367 also has its last check now. It counts the timeout calls: two for six
requests on one connection.

## 764 · Where should a Rattle helper look next?

After serving a local client, an immediate check of the same room
found another ready guest in 646 of 656 attempts with concentrated
demand. After serving a neighbor, checking home found none in 725
attempts. These [diagnostic runs](../bench/rattle/ready_probe/) counted
actual guest takes. An empty check cannot tell who else got there first.

Without marks the extra check won 12 of 16 concentrated pairs over
the previous helper, but the median gain disappeared in reverse.
It won only five of 16 against pinned Hyper in each demand pattern.
All 256,000 timed responses and 128,000 reuses passed. The independent
reverse used the supplied native binaries. Keep the shipping scheduler
unchanged. [#375](https://github.com/davidfowl/wirelab/issues/375)
leaves #292 open.

## 765 · Would normal traffic collect the closed sockets?

The earlier [slot study](../bench/deployment/footprint/after_drain/native/)
forced collections. This time we watched the same 741 closed socket
objects through a one-second pause and 131,336 more GETs. At most eight
connections were open. With 1,024 slots, all 741 objects survived on
both stock builds even after a generation 2 collection. With eight
slots, the server reused those slots and the entire first group
disappeared. Clearing the local also removed the original group on
both builds with 1,024 slots.

The [32 launches](../bench/deployment/footprint/after_drain/native/natural/)
checked 4,250,112 GETs. Repeating with fewer measurements changed total
survivor counts in nine of 16 pairs. The exact first-group survivors
agreed in every pair. Reviewer `admission_gap_reviewer` reproduced the
result from a fresh extraction of a8c22720. Lean predicted the last
assignment per slot. Only the direct JIT frame observations in the
earlier Vigil traces identify an owner.

We [predicted a partial result](https://github.com/davidfowl/wirelab/issues/296#issuecomment-8141757356)
before trying 512 slots. The first 741 clients used every slot and
260 later clients displaced 260 of them. All eight runs retained
exactly the predicted 252 original objects after forced collection.
Before the control, 256–476 were visible. Scan frequency affected
the original set in three of four pairs at this budget.

Leave [#296](https://github.com/davidfowl/wirelab/issues/296) open.
A smaller listener would admit fewer clients and the candidate missed
the earlier CPU gate.

## 766 · Do fewer empty checks mean less work?

A Rattle worker that just helped its neighbor usually found nothing
when it looked straight back at home. [Checking immediately only
after local service](../bench/rattle/local_probe/) cut empty probes
from 355 to 12 in the concentrated diagnostics. The worker then
polled both sets more often. That path needs two calls. Across 4,000
checked replies the calls represented by completed waits rose from
4,652 to 4,721.

In separate unmarked runs, with 100 active peers among 1,000, the
new rule beat pinned Hyper in 12 of 16 spread pairs at 5% higher
CPU per GET. Concentrated on one owner, it won four. It had no
consistent advantage over the earlier probe. Keep the shipping
worker unchanged and [#292](https://github.com/davidfowl/wirelab/issues/292)
open.

## 767 · Can a successful replacement request hide a wrong retry?

A listener can see the same exception while accepting a client or
while setting up its HTTP session. We simulated the second case
after admission on a listener with one place. A [deliberate change](../bench/deployment/footprint/after_drain/handoff/check.py)
let the listener retry it like a failed accept. The replacement client
still got a complete 204. The host lost its error report and the
listener requested an unnecessary timer. [Vigil](../spec/vigil/accept_retry.vigil)
caught the wrong decision from those two counters.

The [experiment](../bench/deployment/footprint/after_drain/handoff/)
narrowed the scope of the socket local and tracked the handoff explicitly.
It removed 1,001 disposed socket references from waiting JIT frames
after 1,000 clients left. That saved 460–473 kB on the collected heap.
New allocations per connection did not consistently fall.

All 7,092,000 GETs passed in ordinary processes. With fresh connections
PSS fell 7.50% but CPU rose 2.89% and p99 rose 22.38%. Stock repeats
varied widely. Reviewer `admission_gap_reviewer` independently reproduced
the analysis from 6331bfed. Keep the shipping listener and the original
CPU target. [#296](https://github.com/davidfowl/wirelab/issues/296)
remains open.

## 768 · Why did half a megabyte of sockets look like twelve?

Moving the client to its own CPU and running longer preserved the
[scoped handoff's memory advantage](../bench/deployment/footprint/after_drain/handoff/split/).
Across 1,080,000 fresh GETs, PSS with four peers waiting fell 15.19%
on JIT and 33.16% on Native AOT. The new build used less memory than
both controls in every round, even after drain.

Eight separate probes saw more Gen 0 collections and 9–13 MiB less
heap capacity at the last GC. After two forced collections the
difference in process memory was under 1 MiB in every pair. We cannot
attribute the full saving to disposed sockets. Allocations per GET
moved in both directions.

Vigil also caught the missing retry guard in a native consumer that
still served the replacement GET. Server CPU per GET rose 0.53% on
JIT and 0.64% on AOT. Both changes were smaller than the variation
between identical builds. Keep the CPU target and shipping listener.
[#296](https://github.com/davidfowl/wirelab/issues/296) remains open for a
quieter repeat and the separate 1,000-connection comparison.

## 769 · What did one more Rattle helper buy?

A helper watching both neighbors reached the busy room more often.
On concentrated demand the number of borrowed guest visits rose
from 731 to 1,063 in [separate diagnostic runs](../bench/rattle/two_neighbors/).
The completed waits represented 315 more calls per 4,000 replies.

With tracing off and the same eight workers, the median paired
rate fell 5.7% against the single-neighbor version under concentration
and 13.9% with demand spread. The additional helper won four of
16 concentrated pairs and five of 16 spread pairs against pinned
Hyper. All 256,000 timed replies and 128,000 reuses passed. Leave
the shipping worker unchanged. [#292](https://github.com/davidfowl/wirelab/issues/292)
still needs a cheaper way to share the work.

## 770 · Who checks the checks?

The first [clean rebuild](../evidence/CLEAN-REBUILD.md) ran all of
`verify.sh`, which takes hours, and found checks that had been failing on
`main` unseen. Repairing those showed more behind them
([#363](https://github.com/davidfowl/wirelab/issues/363)). None was a fault
in a server. The tests had fallen behind the code.

Most were controls. A control edits one line of a server by its exact text
and expects a test to fail. When a change rewrote the line, the control
stopped, and so did every control after it. Some still ran, but edited a
reader that the example server no longer used. One was caught only when a
read happened to leave bytes behind, so it depended on load. It now gives
the pool turns of 8 KiB, and the pool without the fault has to pass with
them too. The Blood pipeline check was reading a wrapper, because its loop
had moved.

[A new step in the fast checks](guide.md#fast-checks-on-main) names the
controls whose text a push moved. Over 477 earlier merges it reports 13,
among them two of the breakages repaired here. It cannot see a control on
compiled code, such as the pipeline check, and it does not show that a
control still catches its mistake. That needs a scheduled run
([#371](https://github.com/davidfowl/wirelab/issues/371)). A whole pass of
`verify.sh` on one commit is still to come.

## 771 · How many late requests were waiting their turn?

The [paced 1 KiB experiment](../bench/deployment/footprint/budget26/paced/)
reused the earlier Native AOT binaries. At one deadline four client
writes had returned and their responses were still unchecked. Another
372 requests were waiting behind them on the same four senders.
With one sender per socket, a different wave had 723 replies unchecked
after all writes returned. Counting both as server delays would hide
what the driver was doing.

Lean checked the five client states and the bound for serial senders.
Vigil replayed the original 50 ms targets, including missed deadlines.
All 4,608,000 timed replies passed. The experimental store ended near
8.95 MiB with 1,000 open connections, 136–243 KiB above four-worker
nginx. It saved 41–44% of end PSS against paired stock processes.
Server CPU passed the paired rule, but latency missed at both sender
counts. Keep the shipping settings. [#296](https://github.com/davidfowl/wirelab/issues/296)
remains open. The result covers one value read repeatedly.

## 772 · What happened to the 9 MiB server when clients reconnected?

We replaced all 1,000 clients twice. The experimental C# store grew
from 8.82 to 15.05 MiB and held 15.13 MiB a quarter second after
the last clients left. Changing the application and library roughly
halved allocation per read. The Gen 0 budget accounted for most of
the difference in resident memory after turnover.

The [eight settings](../bench/deployment/footprint/budget26/factors/)
let us change one factor at a time in six orders. Lean checked that
the three contributions add up to the measured difference. The orders
share observations and cannot substitute for another measurement.

Only the library edits with a 2 MiB Gen 0 budget passed initially.
In 36 fresh processes that setting saved about 34% of end memory.
Scheduled p99 rose 9.12% with four senders and 22.33% with 1,000.
All 3,456,000 timed replies across the two series passed. Keep the
shipping configuration. [#296](https://github.com/davidfowl/wirelab/issues/296)
remains open.

## 773 · Can Rattle finish a second visit on a busy neighbor?

A helper that just finished a borrowed visit can try that room
once more before polling both rooms. On [one busy room](../bench/rattle/follow/)
283 of 287 extra checks found work. With eight workers and 1,024
slots the median paired rate rose 23% over the earlier local probe.
CPU per reply fell 13% and exchange p99 fell 31%. Client dispatch
p99 rose 25%. Spreading work across four rooms erased the rate gain.

The independent native rebuild matched the timed executable and
verdict after the first attempt ran out of scratch space. Both orders
checked 256,000 replies and 128,000 reuses in total. Rattle reached
89% of pinned Hyper's rate in both demand patterns while holding
about a fifth of its end PSS. One extra visit can delay a new home
arrival. Its duration has no bound in this model. Keep the shipping
worker unchanged and [#292](https://github.com/davidfowl/wirelab/issues/292)
open.

## 774 · Can a pause explain a deadline already missed?

A C# wave that finished late overlapped a GC suspension. Stopping the
comparison at the 50 ms deadline changed the answer. The suspension
began at least 35.548 ms too late to explain the miss. Across six
pairs, none of the 12 initial misses had a recorded suspension during
its budget. The barrier then carried delays into 27 more waves.

[The diagnostic replay](../bench/deployment/footprint/budget26/factors/progress/)
separates requests waiting to write, waiting for handler entry and
waiting for reply checks. Lean explains why the last two ranges must
use opposite endpoints. Vigil matched both possible entry extremes,
including missed deadlines. Keep the ordinary CPU and latency failures
on [#296](https://github.com/davidfowl/wirelab/issues/296). Next
measure when sender and server threads actually run during the first
stall. A timestamp alone cannot distinguish work from waiting.

## 775 · Why did Rattle stay large after uploads?

Some forty experiments on #257 looked for the cause in workers, buffers
and connections. Most of them failed one check: resting memory may grow
by 10%. The process starts at 1.6 MB, so a trial that rested at 5 MB
failed it and the server that rested at 53 MB stayed.

We asked instead [whether it stops growing](../bench/soak/rattle/worker_recovery/ceiling/).
It does, at about 60 MB, with 4, 8 or 16 workers. So the workers were not
the cause. The allocator keeps freed large blocks in one cache for the
whole process and never returns them on its own.

Rattle has a thread that serves nobody. It now returns that cache half a
second after the last large message. Eight uploads of 4 MiB at once leave
3.7 MB instead of 58. The first large upload after a pause takes about
4.3 ms instead of 2.4. We replaced the 10% check for this issue with an
absolute one, and say so where the results are.

## 776 · Does the same rule work in Blood?

No. Blood rests at 55 MB after the same uploads, so we let its watchdog
[trim the heap](../bench/blood/large_blocks/) after half a second of rest.
That left 45 MB. The library's own buffers already go back. What stays is
the copy that the handler makes, at the top of each worker's arena, and
glibc trims that only for the main arena.

A setting of the host works: `MALLOC_MMAP_THRESHOLD_=131072` leaves 5 MB
and costs about 40% more CPU for each large upload. We documented it and
kept the server as it is.

## 777 · Which side was waiting when a wave first fell behind?

We sampled the same C# server and Go driver from outside both processes.
[During 15 of 16 first misses](../bench/deployment/footprint/budget26/factors/cpu/),
the sender accumulated more runnable wait than the median prompt wave
on the same sockets. Server process CPU exceeded its own median in 12.
The sender's wait counter can include a prior delay charged later.

Lean checked the inner and outer bounds on counter movement. We kept
53 windows without an outer reading in the medians as unknown. Vigil
matched the pacing decisions, including the misses. With the observer
running, the candidate missed seven waves against 19 in the earlier run.
Keep [#296](https://github.com/davidfowl/wirelab/issues/296) open.
Vary sender capacity with server capacity fixed before attributing the
difference to either side.

## 778 · Can the load generator change the verdict?

We turned off sampling and fixed the C# server on three CPUs.
[Letting the driver use either of two CPUs](../bench/deployment/footprint/budget26/factors/capacity/)
while keeping one Go execution slot reduced first misses from 21 to
7. Of 18 matched launches, 11 improved, six tied and one got worse.
Adding a second slot reduced median scheduled p99 but gave 10 first
misses. One late check can hold the next thousand GETs behind a barrier.

Lean reconstructed the starts of late runs from finish times. Vigil
matched the adjacent waves. All 2,916,000 replies passed validation.
The candidate saved about a third of final open memory, but release
p50 rose 1.07% with two Go slots. Keep the original limits and leave
[#296](https://github.com/davidfowl/wirelab/issues/296) open. Compare
each single driver CPU with the wider setting before generalizing.

## 779 · Did the sender placement improvement repeat?

[No](../bench/deployment/footprint/budget26/factors/capacity/#did-the-improvement-repeat).
With Go limited to one execution slot, the sender on CPU 3 saw 16 first
misses, CPU 4 saw 14 and allowing either CPU gave 20. Against CPU 4
alone the wider setting improved two matched launches, tied ten and
worsened six. Our original comparison had improved eleven of eighteen.

Allowing either CPU still gave the fewest late GETs. Delayed releases
amplify a single first miss into many late requests. Keep both counts.
The C# candidate saved about a third of final open PSS and missed
release criteria under all three placements. Keep the shipping defaults
and [#296](https://github.com/davidfowl/wirelab/issues/296) open.

## 780 · Does a smaller reader pay for its idle memory?

[Rattle retained a 2 KiB reader](../bench/rattle/lazy_reader/) only
after reuse. At 1,000 active clients, eight rooms beat the previous
helper build in 11 of 12 paired rounds and saved 3.3% CPU per GET.
With the sockets still open it cost about 2 MiB. Against pinned Hyper,
both four and eight rooms split the throughput pairs evenly and used
4–5% more CPU. Concentrated traffic still lagged by 23% at four rooms.

All 14 admission checks passed. A second native build matched the
published verdict. Lean counted requested bytes and TLC checked two
workers and two peers. Neither measures allocator cost. Keep this
[experiment](https://github.com/davidfowl/wirelab/issues/383) off the
shipping path. Both reader builds predate the large-block change in
#257. A fresh comparison is needed for that revision.

## 781 · Which zero lets us stop reading?

Both an empty readiness wait and a receive into a nonempty window can
return zero. Only the latter, with a successful socket status, confirmed
EOF for the [C# cleanup experiment](../bench/deployment/footprint/after_drain/eof/).
Stock set up another drain after all 3,000 client disconnects. Setup
alone allocated a mean 144 bytes per close.

A disposable build kept send shutdown and skipped those 3,000 drains.
When the server sent FIN first, it still read all ten late bytes.
Vigil caught a version that treated readiness as EOF. The wrong build
had returned the same HTTP replies. We still need ordinary process
measurements before changing the library for
[#296](https://github.com/davidfowl/wirelab/issues/296).

## 782 · Does doing less work at close shrink the process?

The timed GET clock stops at the last reply, before any socket
closes. A [second client barrier](../bench/deployment/footprint/after_drain/eof/native/)
separates the last 1,000 reuse GETs from the cost of releasing the
connections. In Native AOT the patch used less CPU during release than
the mean of two stock runs in 11 of 12 pairs. It beat both in five.

The probes recorded 134–150 fewer bytes allocated per socket during
release. At the fourth Gen 0 collection, the GC reported more committed
memory in every pair. In ordinary runs the patch increased final open
PSS by 1.51% with four senders and 2.07% with 1,000. Both workloads
failed the original gate. Keep the current library and
[#296](https://github.com/davidfowl/wirelab/issues/296) open.

## 783 · Does the memory result depend on where we stop?

The [EOF sweep](../bench/deployment/footprint/after_drain/eof/native/turnover/)
allocated less in every matched pair. Yet final open PSS fell at two
waves, rose at eight and sixteen, and went both ways at thirty-two.
At two waves the patch had one fewer collection by the empty sample.
A managed heap estimate over 10 MB higher shrank to a difference under
76 kB after two forced full collections. Only the diagnostic processes
ran those collections, after all natural samples.

The [3 MiB Gen 0 trial](../bench/deployment/footprint/budget26/factors/stock3/)
kept the server binary fixed. It reduced open PSS by about 29% and
empty PSS by about 28% in a six-round comparison at each sender width.
The probes reached eleven young collections instead of four. Both
widths missed whole-run CPU. At 1,000 senders scheduled p99 rose 11.64%.
The controls varied too widely to estimate a precise penalty. Keep the
shipping library and runtime defaults unchanged for
[#296](https://github.com/davidfowl/wirelab/issues/296).

## 784 · Did giving memory back slow Rattle down?

No sign of it in a new [run of all servers](../bench/scale/README.md#all-servers-at-5e515661-with-large-blocks-given-back-in-rattle).
The machine was a few percent slower this time, for nginx too, so only
the ratios within a round count. With 100 or 1,000 connections open
Rattle, like Blood, served more than one nginx process on less CPU in
every round. On small replies it served more, but still at 14% more CPU.
C# lost its small lead over nginx on CPU for 1 MiB replies. Nothing in C#
changed, so that lead was within the noise. #292.

## 785 · Can a failed writer start again?

We removed the first check in Rattle's `ResponseBody::write` in a
disposable build. The native verification and all 261 previous vector
schedules passed. The producer caught an error and immediately returned,
so the tests never asked the writer to do anything else.

[The new producer](../tests/library/writer_retry/) tried an empty
write and a data write after a zero return. Both succeeded on the
altered build and the transport received another call. The original
writer refused both. We repeated this after a late positive write and
checked that the server still counted a timeout.

The reviewer asked what would happen if an empty retry made later data
writes fail. Both empty-first scenarios let that [Vigil
mutant](../spec/vigil/writer_retry.vigil) pass. Both data-first
scenarios caught it. Keep both orders. These are bounded observations
on a scripted transport for [#385](https://github.com/davidfowl/wirelab/issues/385).

## 786 · Does Rattle's memory level off now?

The earlier [long run](../bench/soak/rattle/worker_recovery/long_run/) could
not say. Its processes kept rising, and three of eight crossed their limit.
We repeated it with the builds before and after the change that gives
large blocks back. After 36 waves of uploads the old one rested at 52 to
73 MB, the new one at 11 to 18, and [none of its eight starts](../bench/soak/rattle/worker_recovery/ceiling#does-it-level-off-after-many-uploads)
crossed the limit. The new one still rose in the last period. Five times
as many periods showed the curve go flat, near 20 MB for fixed lengths
and 13 for chunks. One reading in those longer runs was 2% over.
A short run that ends on a rise shows neither a leak nor a plateau.

## 787 · Can a timeout hide a missing writer guard?

An expired clock can reject the next write even when the writer forgot
the previous failure. Give the transport time to spare and stop one byte
short instead. With the guard removed, the C# producer saw both retries
succeed after its first exception. Blood reached the retry assertion
after a zero return. Both controls had passed 32 earlier checks.

[One Vigil rule](../tests/library/writer_retry/) now judges the same four
cases on each library. Only C# uses an exception for the transport case.
The public Blood producer sees a Boolean, so we had to look at the last
vector return and the scripted clock to tell a timeout from a zero write.
Using the final metric as the first observation would have made the
comparison circular.

All twelve recordings passed. They cover two orders of two retries with
one pipelined successor. The [separate TLC check](../tests/server/segment_deadline/)
still allows a stop after the final sample. [#387](https://github.com/davidfowl/wirelab/issues/387)
adds evidence about the public API and leaves the shipping libraries unchanged.

## 788 · Can an application change the server's memory result?

The [task board experiment](../bench/deployment/footprint/board/) held
the HTTP library and runtime settings constant. Building the response
when a revision changes and indexing headers saved 221–226 allocated
bytes per timed GET. With 1,000 connections after two replacements,
the process used about 21 MiB of proportional resident memory instead
of 34 MiB. The saving survived the last disconnect in all twelve pairs.

A read-heavy benchmark hides the extra work at PUT. It also hides
the requirement to leave a shared response untouched. We kept the
experiment out of the sample. At 1,000 senders scheduled p99 rose 48%
against paired controls. Of 10,925 late GETs, 5,328 had yet to start
writing. Vigil checked that a delayed wave still kept its original
target. Moving the target would erase part of the delay we need to
understand. [#296](https://github.com/davidfowl/wirelab/issues/296)
still needs a matched comparison with nginx.

## 789 · Can the load driver change which build passes?

On a [two-CPU task board](../bench/deployment/footprint/board/cpus/)
we kept the server, client and requests the same. With the driver on one
CPU, caching passed the final comparison. Allowing the driver a second
CPU with one Go slot turned a 15.52% improvement in scheduled p99 into
a 39.34% regression. The two identical controls also varied widely.

Using both Go slots reduced late GETs across the three builds from
15,960 to 12,287 but cost about 12% more CPU per GET on each side.
One late reply can delay an entire subsequent wave. Recording both the
number of times that starts and the number of affected requests explains
how more episodes can affect fewer requests.

Lean checks the client event ordering at the deadline. Vigil checks
the schedule across waves. Neither tells us when the server received a
given write. The memory saving repeated in every pair. The latency result
still depends on the driver, so [#296](https://github.com/davidfowl/wirelab/issues/296)
stays open and the example stays unchanged.

## 790 · Can a client finish before the server's write returns?

Yes. In the [task board recordings](../bench/deployment/footprint/board/marks/)
one client checked the whole response over a millisecond before the server
resumed from writing it. We can use the instant before the send to constrain
the clock offset. Using the return instead would rule out a valid exchange.

Of 9,572 late GETs, 7,432 had yet to start writing on the client. Another
1,617 had a completed server write and an outstanding client check. The
measurement says where each request was observed. It cannot tell when
the kernel delivered the bytes. The server stage was uncertain for two
GETs even with the clock bounds from 16,000 requests per process.

We also caught a mistake in Vigil. Dating input at the start of the client
write hid a missed deadline. The mutant added no new violations, so the
tool said it passed. The [scenario](../vigil/models/board_progress.vigil)
expects that miss. Vigil now reports a missing expected violation too.
[#296](https://github.com/davidfowl/wirelab/issues/296) stays open. This
diagnostic build leaves the shipping library and the earlier failed
latency checks unchanged.

## 791 · Which GETs are in the denominator?

We [compared task board reads with nginx](../bench/deployment/footprint/board/nginx/).
Both served the same 1 KiB revision. Across six paired rounds, the
cached board used 12.36% less server CPU per GET in the last group of
timed reads and 7.50% more when we included all three groups, opening
the connections, warming them, checking reuse and closing them.

We split each server's CPU time into timed reads, close and everything
else. The first saving disappeared in the other two columns. Those
columns also show why counting only the nginx master would be wrong.
Its workers held all 1,000 connections and did the measured work.

After two replacements nginx held 5.20 MiB, the original board 33.55
and the cached board 23.81. The gap remained after drain. A file served
with sendfile and a mutable task board differ in application work. The
[comparison](https://github.com/davidfowl/wirelab/issues/296) supports
a choice of where to measure next. It leaves the release gates open.

## 792 · What is Vigil, and what is our use of it?

[vigil](../vigil) held two things: the tool with its library and general
examples, and the scenarios, traces and tests that are about our
servers. It is to become a repository of its own, so they are now apart.
The tool keeps `std`, HTTP included, and the examples its own tests
need. [spec/vigil](../spec/vigil/README.md) has the 24 scenarios written
for our servers, the 20 traces recorded from our builds and the vectors.

Seven tests in the tool's test file were evidence about our servers.
They now [run from our side](../spec/vigil/check.py) against the built
tool, with the same counts and the same wrong recordings that must not
pass. `vigil/check.sh` passes with `spec/vigil` moved away. Every
scenario, proof and recorded run that was checked before is still
checked. #388.

## 793 · How much CPU goes to a connection before its first GET?

We held the driver until the server owned all 1,000 sockets. In the
[task board experiment](../bench/deployment/footprint/board/nginx/phases/)
both .NET 11 Native AOT builds spent more CPU than nginx during
setup and close in every round. The cached board saved 21.71 µs
per connection in the 16 paced reads but spent an extra 32.18 µs in
setup and 15.33 µs in close. The new pause changes the workload.

This narrows what to measure next. It cannot say which operation
caused the gap. Lean checks how the CPU charges add up and Vigil
checks the recorded deadlines. Neither can tell us why two runs of
the same build differed. The cached board also missed the memory
target in round four. Keep the original and leave #296 open.

## 794 · Can clearing fewer bytes make the server use more memory?

On an immediate EOF the [small first read](../bench/deployment/footprint/board/drain/)
cut the requested capacity returned for clearing from 8,192 to 256
bytes. A single late byte reversed the saving. We then needed two
rentals totalling 8,448 bytes. Lean checked byte counts on 24 successful
drains. Vigil checked when the listener returned the arrays, including
eight cancelled reads. A correct total alone would miss an early return.

Close CPU fell 10.94% in the paired comparison. Final open PSS rose
1.99% and timed CPU rose 1.25%. The experiment failed the original
gates. An initial late-input run stopped at a client shutdown error.
The next 28,800 connections completed, leaving its cause unresolved.
Keep the original listener. The next measurement should isolate the
cost of accepting and parking sockets before any HTTP bytes arrive.

A reviewer reproduced the listener checks, then changed the recorded
return from reader 1 to reader 2. Vigil accepted it because the first
model counted events and checked their order. The new reader rule
rejects that trace. The fixture still checks array identity in C#.

## 795 · How can a measurement change who waits?

We stopped the [task board](../bench/deployment/footprint/board/park/)
at several points before receiving any HTTP bytes. In 47 of 48 groups
the first interval cost the most CPU. In every group the last interval
allocated the most. Agent `drain_repro` independently replayed the
archive at eafd6d40 and checked that Vigil rejects a premature release
and a count of 999. The timing runs were not independently repeated.

The pauses changed the arrivals. Dialing 1,000 peers took over a second
in 18 of 48 groups without intermediate pauses and only two with them.
A [separate run](../bench/deployment/footprint/board/park/backlog/)
kept the server binary fixed and changed the listen backlog. At 128,
22 of 36 groups took over a second. At 1,024, none of 18 did.

Faster connection establishment also changed when HTTP traffic began.
The larger queue missed more HTTP deadlines. Most of those requests
had yet to start writing. Keep the default and test a common release
time before attributing that difference to the server. #296 stays open.

## 796 · Which clients had even started dialing?

In the [common warmup run](../bench/deployment/footprint/board/park/backlog/release/)
we timed each of 54,000 calls. At backlog 128, one second into
each group, 96 calls were active across the 36 groups and 6,377
were still waiting to start. Four workers opened the sockets.
Lean proves that when all four are busy, a later dial with positive
duration must wait for at least one to finish. The replay checks
that the recorded intervals obey the four-worker bound.

Vigil checked that the driver waited for both permission and the
three-second target. It caught three ways of getting that wrong.
We still saw 20 late HTTP waves on one control and none on its
identical repeat. Neither a common earliest start nor a faster
connection wave settles how much time the server needs per GET.
Keep the default and #296 open.

## 797 · How can a correct echo hide a premature upload?

The [100 Continue probe](../spec/vigil/continue/) can send a body
after reading only the status line in a controlled replay. It still
gets the right echo. The new Vigil scenario puts the grant at the
empty line ending the interim response. The partial read now places
the first body write before the grant, which violates the waiting
client's rule. TLC allowed the same mistake when we removed just
the Granted invariant from ContinuePipeline.

All 138 waiting exchanges and 150 no-Expect controls passed on the
fixture and example for C#, Blood and native Rattle. We select the
scenario from the request. Selecting it from the reply could let a
missing grant pass as a no-Expect control. The marks establish order
at the client. Checking the worker's deadline still needs a server
observation.

## 798 · Why did memory come back in the test and not in the soak?

This morning's rule returned Rattle's large blocks once uploads had
stopped for half a second. The test did exactly that: a burst, then small
requests. The first full [mixed soak](../bench/soak/rattle/worker_recovery/ceiling#what-did-ten-minutes-of-mixed-traffic-show)
never stopped uploading. All 4.6 million replies were right, and memory
peaked at 113 MB against a limit of 67. New uploads kept moving the time.

We changed the rule and wrote a test for steady uploads. The old build
passed it. A trace of the calls that return memory showed why: a worker
stays with its client while others are free, and it only noted a large
message when it left. So the time never moved, and for the same reason
one client could hold the memory by going on with small requests. Both
are fixed, and the test now fails on the old build for each.

A test that passes on the broken build was worth more here than the fix.
Over ten minutes the peak is 79 MB, down by 30% and still over its limit. #4.

## 799 · Did returning credit return the pages?

The [C# upload experiment](../bench/deployment/footprint/credit/)
filled the body budget before sending content. Eight handlers then
waited together. A one-byte upload got 503 and a health GET got 200
before the gate opened. All 128 waves restored the full balance.
Vigil checked that order. Lean checked the observed debits and refund.

The large chunked case ended at a median 333 MiB PSS with all
128 MiB of credit free. In a separate build, a full collection
cleared the remaining weak targets for all 512 application arrays.
For the large chunked case in that build, median managed heap fell
from 239 to 10 MiB. PSS was still 275 MiB. This leaves a question
for #296. How much of that footprint serves the next wave without
new allocation, and how much goes back to the system during idle?

## 800 · Does a high idle footprint buy reuse?

After two waves of eight 16 MiB requests, [four C# processes](../bench/deployment/footprint/credit/idle/)
gave up only 4 to 32 KiB of PSS between one and fifteen seconds of
quiet. No collection ran during the pause. In separate observer runs
the next chunked wave rented 127.5 MiB of large byte arrays, but only
10.125 and 13 MiB of that volume was reused. Most returns were dropped
while serving the waves. None were trimmed during the pause.

A process can keep pages even when the pool gives up the arrays.
The counts tell us how much volume was reused. They cannot establish
which objects or pages survived between waves. #296 remains open.

## 808 · What else can run at night?

Only when somebody had four hours. [A control breaks a server on
purpose](../evidence/altered.py) and expects a test to notice, and entry
770 found several that no longer broke anything. The quick check for moved
text finds the ones whose text is gone. It cannot tell whether a control
still catches its mistake.

[Four jobs](guide.md#controls-every-night) now run them every night. The
list is read from `verify.sh`, so it cannot fall behind it. A trial of all
126 lines on one machine found no stale control. Of the 32 that failed,
30 wanted a program or a compiler the trial had not built. The soak
control failed beside two other jobs and passed alone, so the jobs do not share
a machine. The slow request control passed 30 minutes, so it now runs
in two pieces.

Twenty lines need the native Rattle compiler and stay out, and so does
the Rattle half of two more. Each run lists them. The parts of `verify.sh`
outside `evidence/*.py` do not run at night yet. #371.

## 802 · When can a worker reuse a response buffer?

After 13 bytes of a 73-byte response head, the worker became free
to serve other connections. The unfinished reply still owned its buffer.
In a [native Rattle experiment](../bench/rattle/head_scratch/) a
scripted short write took the ordinary parking path. Delivery resumed
at byte 13 and finished before the worker reclaimed the cleared
vector. A second connection could use the 288-byte capacity left by
the first. A 2,176-byte allocation was discarded.

Keeping one spare of at most 512 bytes per worker bounds idle scratch
at 4 KiB for eight workers. Parked replies still cost memory. Sixteen
slow readers kept the original bytes through three replacements on
the uninstrumented candidate. That check cannot identify which worker
resumed each reply. #390 establishes the ownership rule for the cases
tested. The effect on throughput remains open.

## 803 · Which limit stopped the ninth upload?

All eight buffered uploads had a slot and a share of the byte budget.
Allowing a ninth slot in a [separate application build](../bench/deployment/footprint/consume/)
still produced 503. The byte budget alone could explain the result.
Streaming left the budget untouched. The same change turned 503 into
100 Continue, exposing the difference predicted by Vigil.

The validator could forget each slice immediately. With eight 16 MiB
chunked uploads, streaming used 43 MiB of peak RSS versus 323–325 MiB
for two buffered controls. Streaming never beat both controls on
throughput in the three 1 MiB chunked batches. The Lean argument covers
validation across arbitrary slices. Applications that retain the entire
body still need their own storage. #296 remains open.

## 804 · Does the zero-byte wait still cost CPU?

With 1,000 original sockets and 1 KiB replies, the [Native AOT reader](../bench/deployment/footprint/idle/prompt/)
used 16.8% less paced CPU than the paired control mean in the median
round. Total paced CPU fell 18.35%. The earlier JIT result of +2.7%
still stands for that workload. In separate probes the two readers
allocated about 410 bytes per GET, yet managed memory after collection
with clients open was about 3 MiB with buffer return and 18.6 MiB without.

Before traffic the C# process occupied less memory than nginx in every
round. With clients open it occupied more in every round. Releasing the
leases helped even though process PSS barely moved after drain. The
same direct-read executable twice gave very different p99 results.
#296 remains open.

## 805 · Would another three batches change the answer?

Yes. In the [JIT reader repeat](../bench/deployment/footprint/idle/prompt/jit/)
the first three batches put total server CPU 4.20% above direct reads.
The next three put it 5.73% below. Each half already put shipping in
each launch position once. Even the two control labels run the same
binary. We cannot attribute the swing to launch order.

Together they pass both CPU checks, but omitting one batch can flip
the result. The first group of 1,000 connections still cost more in
both halves. Memory after the third group was lower than both controls
in all six batches. Keep the zero-byte wait and the separate first-group
results. #296 stays open.

## 806 · Does the first group cost more when the driver has its own CPUs?

[Separate CPU pairs](../bench/deployment/footprint/idle/prompt/jit/separate/)
reversed the first-group JIT result from +1.58% to −18.36% server CPU
with the same binaries. This also changed how many CPUs the runtimes
saw. We cannot assign the change to contention alone. The overall
saving survived every single batch omission on separate pairs. It did
not on shared CPUs. Lean checks the arithmetic on the recorded batches.

[Native AOT page accounting](../bench/deployment/footprint/budget26/#what-fills-the-smallest-measured-footprint)
also changed where we would look next. The experimental store had
less anonymous memory than nginx in all 12 paced pairs, but its
file-backed pages erased that advantage. Shipping still had more
anonymous memory. Keep the latency misses and the open memory target.

## 807 · How much of a lead survives a second run?

A new [run of all servers](../bench/scale/README.md#all-servers-at-ac763390-with-large-blocks-given-back-during-uploads)
after Rattle's second memory change shows no cost from it. It also shows
how much one run can say. nginx served 18% less on small replies than a
few hours before, on the same machine with the same binary.

Three leads held in both runs, in every round: C# on CPU for small
replies, Rattle and Blood on throughput at 64 KiB, and both with 1,000
connections open. Others moved. Rattle lost its lead with 100 open and
its deficit on CPU for small replies, where Blood went from level to
ahead. Blood had not changed at all, and Rattle does one more test of a
flag per request. So a lead that one run shows is a guess until the next
one repeats it. #292.

## 808 · What else can run at night?

Almost everything. The nightly jobs began with the scripts in `evidence/`.
Two more [run the other commands](guide.md#controls-every-night) of
`verify.sh` in order, because some read a file that an earlier one wrote.
The runner knows three kinds of line: a build, a script in `evidence/`
and the scaffolding of the shell. Anything else is a command to run. A new
kind of line is run, not missed.

A trial of the 381 commands found no stale check. It did find that many
tests compare a Rattle program with the verdict beside it. A copy of the
program under that name would have passed them all. We build Rattle with
rustc there and write no verdict. Eight tests run for C# and Blood alone,
and the ones that are only about Rattle stay out, by name.

The first run on GitHub also failed where our machine does not. A test
attaches `strace` to a server, and the hosted machine forbids that until told
otherwise. #371.

## 809 · What did the slow reader get before it disconnected?

[Six live writer checks](../tests/server/writer_pressure/) now run in
native verification. The soak driver used to drop the socket without
reading the reply. Keeping the same listener alive let us check an
independent GET, the exact resumed response or truncated prefix, the
queued successor and a new connection after each case. The server
libraries passed without changes.

Two host adapters could still report a clean stop after grace expired.
Blood and .NET now check the result. With only 20 ms of grace and a
blocked write both exited unsuccessfully, with no success line. The
recorded queue samples show when output was pending. They cannot tell
us whether a worker was occupied continuously.

## 810 · Would one successful request hide a lost worker?

Yes. The [two-worker check](../tests/server/writer_pressure/#do-both-writers-give-up-their-places)
keeps both old readers paused and holds each replacement inside the
handler until the other enters. Blood and both native Rattle listener
modes regained both places within 110 ms of the last timeout report
in the recorded run. Stopping during a write instead gave two
cancellations and an expired grace period. Returning success from
the producer after the write failed changed neither result.

The [Vigil model](../spec/vigil/producer_exit.vigil) catches a driver
that releases the first handler too early. The live check ties retry
failure to each producer, while the outcome counters describe the
listener as a whole. The server libraries needed no change.

## 811 · Why rent a buffer after the last response?

A client can keep sending after the server sends FIN. The .NET listener
rented 8 KiB for the whole wait, even if the peer was silent. It now
waits for readiness first. That signal can be stale. A test supplies one
such signal and cancels the pending receive to check that the array
stays with the reader until it settles.

The first change cleared the array on every read. At 64 KiB of late
input, median paired CPU rose 10.25%. We now keep a full window for
bytes already queued. [Six paired rounds](../tests/server/drain_window/)
saved a median 10.57 MiB of process PSS with 1,000 clients paused after
FIN. CPU varied widely. The longer test deadline exposes the cost of
simultaneous drains. The ordinary keep-alive comparison remains open.

## 812 · Does one worker keep the next GET in the queue?

[No](../spec/ACTIVATION.md#who-owns-what). The Blood activation fixture
at `8059012a` used one worker but allowed 512 connections. In a
Blood-to-C# overlap run A answered the GET we expected B to take.
Waiting 250 ms before stop reproduced the old reply three times in
three tries. A had room to admit the GET when the upload yielded.
Setting one connection in the fixture made the premise explicit.
The new delayed-stop check failed on the original host. The corrected
hosts passed all 32 rollout schedules and 640 gap connections.

For [#393](https://github.com/davidfowl/wirelab/issues/393), C# can lend
a listener to an endpoint plan and native Rattle can stop a server
serving an endpoint table. Blood already supported both. The
[nine ordered pairs](../tests/server/shutdown/handover/plans.py)
passed ten times each. A's upload finished after stop. B answered the
same queued socket, enforced the endpoint limit before Continue and
echoed streamed content. [Vigil](../spec/vigil/plan_handover.vigil)
caught a wrong owner, a second grant and a premature drain. These runs
check observation order on loopback. They establish no rollout latency
bound or shared quota between processes.

## 813 · Does a reply that fits in the socket need a waiting writer?

[The #296 experiment](../bench/csharp/lazy_send/) deferred allocating
the C# Linux writer until the first short, blocked or two-buffer send.
Retrying an accepted prefix duplicated bytes in the socket control.
The candidate kept only the unsent suffix and passed the same check.

After a collection the candidate saved 155–164 bytes per open connection.
The whole process used less memory than both base launches in four of
six batches. We required all six. The two identical builds differed by
up to 16.59% in the same batch. Keep the current server. This allocation
alone cannot account for the several MiB still separating it from nginx.

## 814 · Can we give the first GET back if a Blood worker never enters?

An open port told the host that clients could queue. It said nothing
about how many tasks had entered. [#394](../spec/SHUTDOWN.md#can-a-blood-listener-accept-with-a-missing-worker)
adds an opt-in wait for every request worker and the guard. A cancelled
wait can end well before the startup deadline. We caught that distinction
in review and now report cancellation separately from expiry.

In [18 native cases](../tests/server/shutdown/blood_start/check.py),
four generations started normally. Two invalid intervals and 12 cases
with a task held before entry left the original GET for the replacement.
Allowing just one fewer arrival reported ready without the guard.

[Vigil](../spec/vigil/blood_start.vigil) explored 107 states across six
scenarios and caught four altered rules. Its last clock check and decision
are one step. The native task can pause between them. The test holds a
task before entry. It cannot force an OS thread creation failure or put
a time limit on joining a stalled task.

## 815 · Does the end of a blocked write give the process its memory back?

[Two runs for #4](../bench/occupancy/#what-memory-remains-after-refill)
kept six readers paused while two streams made progress. All 64 refills
returned to the baseline socket count. Comparing server socket identities
also ruled out an original descriptor surviving in place of another one.

Roughly 22 MiB of TCP payload sat outside each process. Half a second
after refill, paired process PSS differences were +12 and +10 KiB for
native Rattle, +1,050 and +1,800 KiB for Blood. C# changed sign between
launches. These are changes relative to the control's own growth.
Use the measurements to size a follow-up load test. They establish
neither an allocation limit nor what kept individual objects alive.

## 816 · Should a Rattle worker remember the last Date?

[#384](https://github.com/davidfowl/wirelab/issues/384) proposed keeping
one rendered second per worker. It saved CPU: 2.2% on single GETs and
7.0% on batches of 16. We then wrote the 29 bytes digit by digit instead
of using `format!` twice. That [saved the same](../bench/rattle/date/),
2.7% and 6.3%, with nothing to keep fresh or hand between workers. Rattle
now does that. C# and Blood already did.

Ask what makes the work slow before remembering its answer.

## 817 · Can every request be late when p99 is under a millisecond?

[Yes, if the clock starts at send](../bench/rattle/writer_reuse/).
One blocked Rattle push callback held the only worker. One probe waited
two seconds while 998 others became due behind it. In the second trial
the send-to-reply p99 was 0.21 ms. The scheduled p99 was 2,017 ms.

The piecewise API let that worker serve every probe on time. Taking away
the space for one piece brought the stall back. Both native recordings
preserve four failed trials each. Vigil distinguishes progress from
eventual recovery. Lean checks when the first wait alone implies that
every remaining target has already been missed.

## 818 · Should a small upload limit slow down downloads?

A Rattle listener used the upload limit twice. It also decided whether
a worker could leave a partially written reply to serve someone else.
We kept that default for existing callers and added a [separate reply
allowance](../src/rattle/README.md#sizing-pending-responses).

With upload credit fixed at four bytes, one byte of [chunk framing](../bench/rattle/writer_reuse/#how-much-room-does-a-piece-need)
changed the result. At 65,544 bytes all 1,998 probes were late. At 65,545
every probe met its deadline. Another upload still got 503 while the
four bytes were held and succeeded after release. A synchronous producer
still held its worker. This experiment covers one stalled writer.

## 819 · Does giving downloads more room take credit from uploads?

[Two paused downloads](../tests/server/writer_pressure/mixed/) occupied
both Blood workers when each reply could wait with only four bytes.
Giving pending replies a separate allowance let the server handle a
four-byte upload. A second upload still got 503 until the first finished.

Blood, Rattle and C# then reused the upload connection and delivered
both downloads with their pipelined replies intact. The same observable
rule works for an async writer and a worker pool. The internal resource
models differ, and two queue observations cannot prove a memory bound.

## 820 · Can a shutdown be too fast?

A [mixed stop](../tests/server/writer_pressure/mixed/#does-the-next-listener-get-the-upload-credit-back)
returned every upload reservation, retired all three active sockets and
passed our first run. An independent run caught C# reporting expiry
before one second of promised grace. A test checking only the two-second
upper limit would have missed it.

We made the timer fire at 750 ms. The old listener cancelled its handler.
The new listener checks the original monotonic deadline before cancelling
and rearms for the remaining interval. The same test now passes, including
a second wake half a millisecond early. The live test still includes the
original failure. The C# memory increase around generation 13 remains
unattributed even though all tracked sockets and upload bytes returned.

## 821 · When does returning a buffer reduce process memory?

We saw a [17 MiB jump after restart](../bench/deployment/footprint/mixed/)
even though all three tracked sockets had retired. In four process dumps
after collection and trim, the managed objects together occupied at most
1.06 MiB. Most of that was pooled byte arrays. No inspected Wire field
held a nonempty buffer.

In one pair, disabling the JIT slab cache saved 19 MiB at stop 16. In
the opposite order it saved less than 1 MiB. The biggest clue came
from glibc. With the cache disabled, a 20,072 KiB rise in resident PSS
coincided with 20,061 KiB more free space in allocator arenas.
We left buffer ownership and runtime defaults alone. The separate
1,000-peer comparison with nginx remains open.

## 822 · Can a timer change which request runs?

We had fixed early cancellation of a running handler. The same reasoning
also applies one step earlier. During a [listener handover](../tests/server/shutdown/handover/#what-if-the-preparation-timer-wakes-early),
the old generation gives up new connections but can still admit a GET
on an existing socket. On the previous C# build, delivering the timer
one tick early lost that GET. In a separate trial it also started the
handler's grace period too soon.

Both phases now recheck elapsed time from their own starts. The test
finishes the GET during preparation and checks the full response and EOF.
The model checks the two changes of phase independently. A rule about
cancelling active handlers alone cannot catch the loss of a request
that never reached a handler.

## 823 · What would a rollout health check miss?

We filled the [accept queue](../tests/library/activation/failover/#what-survives-a-full-queue-and-a-supervisor-exit-during-a-post)
while the old worker waited for an upload it had already granted.
The primary supervisor exited before the client sent the body.
Every upload finished and every fresh check turned green. The
difference appeared only on connections already waiting for service.
Keeping a listener descriptor preserved both. Rebinding the same
address lost both.

That gives the release test three separate questions. Did the old
worker finish the admitted request? Did the new worker answer each
waiting socket? Could a new client connect? A fourth client was still
connecting when we abandoned its attempt. We cannot count it as a
successful request or infer its eventual outcome.

## 824 · Which executable passed?

A server run starts the example for parsing, the store for pressure
and the library harness for shutdown and handoff. Comparing just the
example misses two of the three. We [compared the files we actually
launch](../evidence/server_build/) in two builds per language. All six
passed the same 3,908 schedules. Moving a split from one case to another
kept the total green in a control. Checking each case count caught it.

An extra .NET run lost the time window needed to tell the older reader's
deadline from the shutdown grace period. The isolated repeat passed
with the same library digest and deadlines. Matching bytes tells us
which code ran. It cannot tell us whether the observer got enough CPU to distinguish two events.

## 825 · Who closed the listener?

A dead process always gives its descriptors back. Waiting for exit
could make a broken cleanup path pass. We [paused the Blood host
after join](../tests/server/shutdown/blood_start/) and checked for
the listening socket while the process was still alive. Giving the
host a spare copy made the check fail.

Linux refused new threads in 24 trials. An early refusal produced an
invalid-input error. A later one let the startup deadline expire.
In both cases the supervisor retained the queue and a replacement
served the original GET. The existing Vigil model checks what happens
when a participant never arrives. It cannot tell us whether the OS
refused a thread or who still holds a descriptor.

## 826 · How many children does a one-worker server need?

One in both public Rattle listeners. The caller looks after waiting
connections. Our old ordinary startup model still gave the caller
the first worker slot. At one worker that meant no thread to launch
and no launch failure to observe. The protocol fixture still uses
that convention, so [the models](../spec/SHUTDOWN.md#does-the-calling-thread-count-as-a-worker)
now distinguish it. Removing the caller-role invariant let the old
arrangement pass for the public listener too.

Both public listeners recovered from a failed launch at every position
in an eight-worker pool. The [live check](../tests/library/README.md#when-a-worker-cannot-start)
also counts descriptors. A free port alone tells us nothing about a
poll set or wakeup descriptor. Our first Vigil control grouped the
observations into one step and missed an early process exit. Separating
the observations made that mistake visible without assuming how fast
the OS retires a thread.

## 827 · Did the host miss the stop deadline?

We got the same two-second failure twice on one .NET build. With the host
paused, neither the stream nor the control pipe was readable at 2,102 ms.
When we delayed the observer instead, the full stop reply was already
waiting at 1,014 ms. Six [ordinary trials](../tests/server/shutdown/stream)
and all 24 shutdown schedules passed. The limit stands.

The failure in [entry 122](#122--a-zero-byte-read-and-a-failed-read) has
no timestamps to distinguish those cases. More passing reruns cannot
recover them. Future stop overruns retain the [EOF window](../spec/SHUTDOWN.md#did-the-server-take-two-seconds-to-stop)
so we can see which part of the exchange consumed the time.

## 828 · Can a caller log in to a proxy and hear why it was refused?

Our clients could open a tunnel or a WebSocket, but not add a field to the
request, and a refusal was only an error. [#395](https://github.com/davidfowl/wirelab/issues/395)
adds [one call](../examples/client#adding-fields-to-a-handshake) to each.
It takes the caller's fields and returns the open stream or the peer's
whole reply. A broken reply is still an error.

[One script](../tests/library/client_handshake.py) plays the peer for all
three: 36 bad requests, 32 refusals and 27 broken replies. Sixteen
deliberate mistakes fail it.

Four checks read the compiled C# around this code, and our first version
changed what they read. We could have taught them the new shape. Moving
the new work into its own method left three of them untouched and made
the code simpler too.

## 829 · Why did a full room keep 19 replies when 21 fit?

A hosted run failed a test that had always passed here. We could have
called it a slow machine. The cause was ours, in
[Rattle and Blood](https://github.com/davidfowl/wirelab/issues/396).

A worker counted its reply, took the excess from that count and then ended
the oldest replies for it. Two workers at once saw one excess twice. Now
each looks at the count again under the lock. With the workers held back so
that they overlap, the old rule kept 10 of 21 replies in Blood.

[Vigil](../spec/vigil/make_room.vigil) found the mistake with two replies,
and a second one that we might have made in the fix: lowering the count
after the lock is given back.

## 830 · What can the next listener spend?

A C# listener stopped, eight clients saw EOF, and 512 KiB of uploads
still belonged to handlers that ignored cancellation. We changed a
temporary build to return those bytes at shutdown. All 18 existing
body budget checks passed it. The [new restart check](../tests/library/README.md#upload-credit-across-restarts)
caught it on the first expiry.

The unchanged server kept the charge through 16 replacements. While
the old handlers waited, each replacement refused an upload and served
a GET. All 128 old handlers checked their bytes before returning. The
last listener served eight full uploads and drained. [Vigil](../spec/vigil/generation_credit.vigil)
checked the order and balances in the recorded run. A refund between
samples could escape this check. The balance measures admission capacity,
not how much memory the process has returned to the OS.

## 831 · Can 208 replies hide a client that made no progress?

Yes. In one period we gave a second client the ten replies owed to the
first. The nightly workload still passed because the per-client check
only ran when we asked for extra resource columns. [The regression](../bench/soak/progress/)
keeps both the CSV format and totals unchanged. A client missing from
the count now fails the run too.

All 20 steady clients made progress in each of two short periods on
each native server. Admission capacity recovered in every period.
Process memory told a different story. Quiet RSS grew 39.41% on C# and
18.11% on Rattle, both over the 10% limit. Blood grew 5.96%. We kept
the failed run. Two periods cannot establish a leak.

## 832 · Why did three bytes hold 8 KiB?

The C# writer borrowed an application's payload but rented a full line
buffer to send `b\r\n` before it. Eight hex digits and CRLF cover every
supported chunk size. Asking the pool for ten bytes reduced [capacity held
by 1,000 paused writes](../bench/dotnet/borrowed-chunks/) from 8,192,000
to 16,000 bytes. The suffix still uses the same CRLF after the payload.
Managed allocation stayed at 337 B per request in the inline benchmark.
The fixed-length GET workload never takes this path.

## 833 · Which build should a second machine compare?

Use [f6bc52f2](../evidence/server_build/f6bc52f2/). All three servers
produced matching files in two separate builds. All six passed 3,908
schedules each. We ran them one at a time after compilation. The previous
inconclusive shutdown remains in the [earlier record](../evidence/server_build/).
Lean checked selected error paths on the same DLL that served the tests.

The Rattle handler now includes a handshake adapter. We regenerated
the build plan for each tree and checked that both the handler and
adapter were inputs to its theorem. The compiler and standard library
were cached. A second host still needs to reproduce the outputs.

## 834 · Was it only the slow machine?

The first complete hosted runs of our controls left three failures, and
"a slow machine" would have explained each. Only one was that: a test that
expected a close after 4 seconds and saw 5.

One was [our own mistake](https://github.com/davidfowl/wirelab/issues/396)
in Rattle and Blood. The last was a check that built C# in a copy without
the repository's build settings. It measured another garbage collector, at
153 MiB instead of 110, and passed its limit on the larger machine.

Looking at that one also explained a request that failed now and then in
C#. [A cold .NET process](../bench/soak/README.md#what-does-a-cold-c-process-do)
can hold one request for almost two seconds while it serves thousands.
Native AOT does not. The limits stayed as they were.

## 835 · Was the tested library the one that restarted?

Our original replay accepted a substituted library hash. It required
two different builds but had no reference to compare them with.
The [new pressure check](../tests/library/activation/failover/#upgrade-and-roll-back-the-servers-from-the-shared-suite)
ties both C# DLLs to their independent server records. Blood and Rattle
use separate activation programs built from the same source revisions.

We upgraded and rolled back between ca6abbd3 and f6bc52f2. After the
primary exited during drain, the standby preserved 32 queued GETs.
Closing the last listener reset all 32 in the control runs. All 32
fresh probes passed, including the ones after those resets.

## 836 · How much can a smaller executable save?

The [Native AOT size build](../bench/deployment/footprint/idle/prompt/size/)
cut 90,624 bytes from the executable. With 1,000 peers open it still
used 16.53 MiB against 8.74 MiB for nginx. The median gap in anonymous
pages was 6,477 KiB. Total paced CPU rose 1.34% against the C#
controls. Keep the defaults.

## 837 · What does a successful drain tell the application?

C# handlers that select initial fields can now [borrow a listener and
drain](../src/csharp/Http11/README.md#serving-a-listening-socket).
In the [overlap test](../tests/server/shutdown/handover/Projected.cs)
the replacement served a queued GET. The old listener then granted an
upload and started draining. The upload occupied the whole shared
budget, so the replacement returned 503 on a second upload. Both
listeners drained. The overload still appeared in the request counters.

Swapping the two signals in a temporary build closed the first socket
before 100 Continue. The three [two-process overlap checks](../tests/server/shutdown/handover/process.py)
also connect the order from the [TLC example](../tests/server/shutdown/handover/model/)
to Vigil. They check one occupied slot and one queued GET. Scheduling
and racing accepts can change which generation gets the second socket.

## 838 · Can we reproduce the binaries behind the nightly results?

[Three Ubuntu runs](../evidence/server_build/hosted/) gave us six .NET
assembly hashes to compare on Debian. Mapping compiler paths matched
none. Mapping the Git root for Source Link too matched all six in two
fresh locations.

The Blood compiler itself matched. Each of the three executables
differed from its hosted counterpart. At `d90d202e` setting `BLOOD_CC`
alone changed the local executable even with the same LLD version.
Record the native compiler selection alongside the Blood compiler hash.

## 839 · Did one new client cost one existing connection?

The [Blood candidate](https://github.com/davidfowl/wirelab/commit/9f7ec608590c1e5867f42c896607259d4572c977)
checks the queue after each refill and starts confirmation again when
a slot changes hands. Keep it off main. In one [14-check run](../tests/server/admission/handover/window/#test-a-new-blood-build)
on 28 December 2026, it passed 13 against six on `2b71bc0e`.
The original one-second deadline still fails.

| Check | Current | Candidate |
|---|---:|---:|
| Closures for one arrival at 24 places | 3 | 1 |
| Closures for eight arrivals at 512 places | 64 | 8 |
| Slowest of eight arrivals at eight places | 1,204.6 ms | 764.4 ms |
| Returning owner at 350 ms | Lost | Answered |
| Second waiter with no return | 250.4 ms | 651.5 ms |
| Split, ordinary | 1,017.5 ms | 1,070.3 ms |
| Split, client timestamps | 1,057.3 ms | 999.9 ms |

The candidate ran first. Its ordinary split used 31.84 ms of server CPU
and peaked at 2,648 KiB RSS against 15.43 ms and 2,560 KiB. Four earlier
alternating pairs each gave both builds three ordinary passes out of
four. The candidate missed all four timed repeats. Its first final
attempts came at 1,000.8 to 1,011.2 ms. Holding measured sleeps fixed and
removing exchange time put those attempts within budget. No watchdog
change can recover a slot before that suffix under these conditions.

Both native examples used Blood 0.0.19, check, lint and build in a fresh
store per tree. The busy runs pinned the server to CPU 1 and clients to
CPU 0. SHA-256 began `ac59ba0d5717133a` and `20a84609b53e8b5c`
respectively for current and candidate. Vigil caught stale confirmation
and extra delay in the candidate model. It assumes immediate service.
The complete integration suite remains outstanding.

## 840 · How many reads pay for preparing a task reply?

Counting replacements changed the answer to [#399](https://github.com/davidfowl/wirelab/issues/399).
In the [native board runs](../bench/representations/board/), preparing
both C# replies and indexing headers added 352 allocated bytes per
request with no reads. One read still cost 65 extra bytes. Two saved
38 and eight saved 165. Sharing the Rattle vector saved eight 1 KiB
copies at eight reads and added one allocation per edit. Blood retained
its streaming handler and served as a reference.

Neither candidate earned a default change. At eight reads, CPU rose
29.6% in C# and 12.3% in Rattle. Reversing the order reduced those
increases to 4.8% and 6.6%, within control variation. Rattle throughput
still fell 10.3% on the repeat. One sequential client cannot establish
performance with many concurrent readers.

## 841 · Would a company proxy have let us out?

Two of three would not. Our clients had passed tens of thousands of
CONNECT schedules, and nginx had opened tunnels for them. Then we put
[Squid, Apache and Tinyproxy](../comparison/forward_proxies) in front.
Apache and Tinyproxy say yes in HTTP/1.0, and we refused that version.
[It was a written choice](../spec/START-LINES.md#http10-replies), copied
from the servers, which had already dropped it.

The test had its own mistake. Its recorder turned a reset into a clean
close, so a reply that was cut short looked complete. Running the client
once without the recorder showed it. The client had been right.

The hosted run caught something else. Two earlier changes of ours, the
handshake fields and the count of waiting replies, had broken a proof
and a recorded source hash. We had run the checks we thought they
touched, and missed `verification/prove.sh`. It now also checks the new
place where Blood can refuse a 205 with content.

## 842 · Which leads came back?

A new [run of all servers](../bench/scale/README.md#all-servers-at-2b71bc0e-with-separate-reply-limits-and-a-cheaper-date) followed a day of
changes to C#, Blood and Rattle. We compared it with the run before and
asked only one thing of each lead: did every round of both show it?

C# still answers small replies on less CPU than nginx, and Rattle and
Blood still serve far more at 64 KiB. Other leads did not come back. C# was
ahead with 1,000 clients last time and is level now, as it was before that.
Blood lost one round of five on small replies.

One line in our architecture document was too strong. It put Rattle and
Blood ahead of every server on CPU at 1 MiB. Node is level with both.

## 843 · Three slow machines or one quiet one?

Our full benchmark took an hour of a machine we also build on. It now runs
[in CI](guide.md#benchmarks-in-ci) instead. Hosted machines are shared and no
two are alike, so their raw numbers say little.

We use that. Three machines each measure every server, and only ratios to nginx
within one round count. A lead has to hold in every round on all three. One
quiet machine could never show that a lead survives a change of hardware.

Rattle is built with rustc there, because its native compiler has no download.
Those numbers say nothing about the native build.

## 844 · What if we hang up on our own clients?

Our clients had tests for a cut body here and a timeout there. Nothing walked
through a whole exchange. [A new test](../tests/library/client_interrupt.py)
stops four replies after every byte, an upload at five points and the wait for
`100 Continue`. Then the peer goes silent, ends or resets, or the caller gives
up. It found no defect in the five clients of our three libraries.

It found two in itself. A C# client that ignored a cancelled call passed at
first, because its own deadline ended the call soon enough for us. A pool that
kept a dropped connection for two seconds passed too. The test now wants both
within a second and a half, and [29 altered clients](../evidence/check-client-interrupt.py)
fail it.

[The scenario](../spec/vigil/client_places.vigil) for the pool's places found
a third mistake, in Vigil. After `else if` it skipped the condition and always
ran the body. No scenario of ours had used it, so no result changes. It works
now, and anything else after `else` is an error.

A hosted run of our checks also stopped on a new `await` in the C# server that
[the await test](../verification/runtime_await/README.md) had never seen. It has
a probe now.

## 845 · What did other machines say?

The [first benchmark in CI](../bench/scale/README.md#all-servers-on-three-hosted-machines-at-ef9522b3) ran on two AMD machines
and an Intel one. For small replies Blood and C# beat nginx in every round on
all three. At 1 MiB the machine decided. Our servers used no more CPU than nginx
on AMD and at least 58% more on Intel. From one machine we had called that
a lead.

An [hour of mixed traffic](../bench/soak/README.md#does-quiet-memory-level-off) answered the memory question for C#: it levels
off. Rattle, built with rustc, held 250 MiB. We feared a leak. It was the C
library, which keeps a separate pool for many threads. With one pool it held
12 MiB, and served more. The native build has its own allocator and still
needs its hour.

The summary failed on its own file name, `cold.csv`. The test had used made-up
names. It now takes them from the workflow.

## 846 · What if the caller is the slow one?

Our pools took whole requests and whole replies. A large download needed a
connection of its own, outside the maximum. Now [all five pools stream](../spec/CLIENT-POOL.md#how-does-it-stream)
an upload, a reply or both ([#401](https://github.com/davidfowl/wirelab/issues/401)).
A 16 MiB stream adds less than one MiB of memory.

The two pools with one loop were the hard part, because a slow caller there
would hold up every other request. Such a caller can now say "later" and resume.
The client then stops reading, and the peer waits too.
[A scenario](../spec/vigil/client_resume.vigil) covers the resume that comes at
the same moment.

The shared test found one mistake in the new Rattle code. It passed content on
only when more arrived. The first version of the test let six altered pools
through, among them a late cancel, a lost length and a whole reply in memory. It
fails all of them now.

## 847 · Who shares this connection?

Our client was built for one caller. Inside a proxy, users who do not trust
each other share its connections, and one leftover byte reaches the wrong
person. The owner put [a secure proxy client](https://github.com/davidfowl/wirelab/issues/412)
in scope. Our RFC matrix already listed the rules that bind a proxy, more than
40 of them, all marked out of scope. They are the starting list now.

## 848 · Why was nginx cheaper on one processor?

On an Intel machine nginx needed far less CPU than our servers for 1 MiB. We
guessed at `sendfile`, which hands a file to the kernel without a copy. One local
round said the opposite. [Six machines and 60 rounds](../bench/scale/README.md#what-is-sendfile-worth-to-nginx) said yes, every time.

Our servers beat an nginx that has to copy. What they lack is a way for
a handler to reply with a file at all. That is the next change, and not a faster write.

## 849 · Who closes the file?

A C# handler can now [reply with a file](../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file)
([#417](https://github.com/davidfowl/wirelab/issues/417)). Sending it took one
system call. Closing it exactly once took the thought, because a handler that
missed its deadline can still open a file for a reply nobody waits for.
[A scenario](../spec/vigil/file_reply.vigil) states who closes it then, and
[twelve altered builds](../evidence/check-file-replies.py) fail the test.

The test first blamed the server for reading the file itself. Those reads were
.NET loading its own libraries. Now it looks only at the file it sent.

## 850 · Where does this name point now?

Our clients took an address or left opening to the caller. They now
[connect by host name](../spec/CLIENT-CONNECT.md). One limit covers the lookup
and every attempt, and a silent address costs a quarter of a second instead of
the whole limit.

A name's owner decides where it points and can change it at any time. Checking
the name and then connecting to it are two lookups, and the second can lead into
our own network. So the rule sees the address that is dialed, after the lookup.
A rule that allows only public addresses comes with the library.

The altered clients improved the test. Five of them passed at first:
a head start that was missing on loopback, a delay that stayed after a refusal, a
limit that grew with each address, an order that only looked wrong and a place
in the pool that a failed connection never gave back. And one
was caught for the wrong reason. The C# compiler had made a program from it that
the runtime refused to run, so nothing had been tested.

## 851 · Did it leave?

A failed payment is worse when nobody knows if it was made. Our pools never
send a request twice, but their errors did not say whether it was sent once. They
now give [one of two answers](../spec/CLIENT-POOL.md#is-it-safe-to-send-again):
nothing was sent, or it may have been.

The test asks the peer. It interrupts each client hundreds of times, and in
none of those cases may a client claim that nothing left. Three answers were
wrong or vague before. Blood's async pool said the same for a cancelled request
in the queue and one already with the peer. Rattle's async pool would have called
a request unsent if its loop had died around it. And Rattle's blocking client
took a connection that ended for a reply that broke the protocol.

## 852 · What may a proxy pass on?

Before anyone builds the proxy client, [PROXY.md](../spec/PROXY.md) decides all 43
rules that the RFCs set for a proxy or tunnel. nginx, Go, Apache and Caddy were
read at their pinned revisions, and 25 published advisories got the rule that
prevents each. Three of them, in three products, are one mistake: write our
fields, then remove what the client named.

[Proxy.lean](../lean/Proxy.lean) states that and the other rules as functions,
and eight altered rules fail. No code is proved, since there is none. One
advisory, about a crash after an aborted request, has no rule yet and is left to
the tests of failures.

## 853 · Who says "go ahead"?

C# can forward a request to another server now, by [the rules of the last
entry](../spec/PROXY.md). The client got a call that returns the head of a reply
before its body. 70 cases pass and 30 altered proxies each fail one.

The proxy found two limits in our own server. It sent 100 Continue before the
handler ran, so it told the client to go ahead before the origin had a say.
`ContinueOnRead` leaves that to the first read. And a handler that was waiting for
a slow sender could not answer at all without losing the connection. It now waits
for the socket to have something, which it can give up.

It drops a 103 and all trailers, which our server cannot send late. Blood and
Rattle have no proxy yet.

## 854 · Why did the same source cost three times as much?

With its own compiler, Rattle needed three times the kernel time of its rustc
build for a 1 MiB reply, on one AMD processor only. [The cause](../bench/scale/README.md#why-is-native-rattle-slow-on-one-processor)
is where the two builds put the content in memory. Our benchmark's head is 81
bytes. If the content starts 1 or 17 bytes before that in its page, this
processor copies slowly. No other change to the program matters.

We had written that the address does not matter. That test never got slow, so it
could not tell. An experiment that rules something out must first show the
problem it is about.

## 855 · Which language finds the leak?

Blood and Rattle [reply with a file](../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file)
now too. We put the open file beside the client's socket in Blood and asked the
compiler. It named every place that would have dropped the file without closing
it, before any test ran. In C# only counting open files shows that.

A Blood handler may not touch the system at all, so it cannot open a file. It
names one, and the server opens it.

The native Rattle prover refused the change twice. A trait method that takes a
file or lends out the socket is more than it can follow yet. Handing over the
socket's number is not.

## 856 · Is a recording a run of the scenario at all?

`vigil judge` asked a recording the properties that read only marks. A
build could meet each and still do what the scenario forbids, and a
property that reads the model's state went unasked. A trace that says
what its recorder `observes` is now
[replayed](../vigil/docs/builds.md#is-a-recording-a-run-of-the-model-at-all):
the scenario is searched for the runs that give exactly those marks in
that order. A handler that starts after stop meets every judged
property and is refused, with the mark the model could have given.

All 448 recorded framing cuts and all 25 reuse runs are runs of their
scenarios, and each of 7 controls is refused. Shutdown is not so tidy.
The scenario reported `stopped` in the step that ended the work, which
no recording shows. It was corrected. After that C17 and Blood match
in 5 of 5 stops, Rattle in 3 and C# in none: those two close the
connection themselves and the handler notices afterwards, in C# 2.1 to
2.9 ms after the listener has returned. Every property still holds for
all four. What the scenario should say is [#419](https://github.com/davidfowl/wirelab/issues/419).

A matching run says the marks fit. It does not show the build's
insides, and time is not compared. Four of five deliberate breaks of
the search failed a test. The fifth, letting the explorer skip orders,
changed nothing a test sees. #418.

## 857 · Can a scenario pass because nothing happened?

Yes. If no run reaches a wait's deadline, every property about that
deadline holds. Vigil had no way to say that something must happen.
[`sometimes`](../vigil/docs/language.md#what-can-a-property-say) fails
unless some state of some run, in some scenario of the file, makes it
true. A scenario run with a mutant is no witness. The idea is
[Antithesis's](https://antithesis.com/docs/best_practices/sometimes_assertions/).

It came from [comparing Vigil with its neighbours](../vigil/docs/comparisons.md#what-have-other-tools-taught-it),
which also showed four rows of our own comparison table to be out of
date. Four deliberate breaks of the search for a witness each failed a
test. The other four lessons are open as #421 to #424. #420.

## 858 · Where does a rule apply?

"After stop, no handler starts" could not be said over marks. The
shutdown scenario kept it as an assertion inside the model, which no
recording can be asked, and entry 856 built a replay partly to reach
it. A property now takes a scope:
[`never started after stop_began`](../vigil/docs/language.md#what-can-a-property-say).
The three scopes, after, before and between, are those of the
specification patterns. A scope mark covers the marks whose arguments
begin with its own.

The shutdown scenario states its rule this way. `judge` refuses a
recording that breaks it without a replay, and the mutant is caught by
the property as well as the assertion. All forty recorded runs of the
four servers meet it. Three deliberate breaks each failed a test.
Monitors, of which these forms would be instances, are still open in
#421.

## 859 · Why did a small file cost more than sending it from memory?

`sendfile` cannot send the head, so our servers sent it first and alone. The
client woke up, found no content and slept again. Linux has a flag that says
more follows, and with it both share a packet. [Files up to 64 KiB now cost 7%
to 20% less CPU](../bench/scale/README.md#what-does-one-packet-for-head-and-file-save)
in C# and Rattle. A preloaded library that adds the flag showed that in a few
minutes, before we touched a server.

The new test read the system calls and found the first Rattle version still
sending the head the old way. Every byte had been right, so nothing else could
have told us.

## 860 · Which of two stamps came first?

The replay of entry 856 took a recording as one order. Two Rattle stops
were refused over marks 196 and 653 µs apart that two processes had
stamped. A trace can now say
[`stamped within 1ms`](../vigil/docs/builds.md#is-a-recording-a-run-of-the-model-at-all):
a stamp is written up to that long after what it records, so entries
nearer than that are tried in either order. With it all five Rattle
stops are runs of the shutdown scenario. C# stays at none, since 3.7 ms
is an order under any such figure. The 1 ms is round, not measured, and
the pinned counts are the strict ones.

A trace can also carry what its recorder saw of the state, as
`saw free(worker) == 2`. The model's state must agree there. That rules
runs in or out, so it settles a property the marks left open without a
new mark. No host records such a line yet. Four deliberate breaks each
failed a test. #422.

## 861 · What is the short version of a failing seed?

A sampled scenario that fails gave a seed and a timeline of hundreds
of events. [`run --shrink`](../vigil/docs/observing.md#a-failing-seed-is-a-long-story-is-there-a-short-one)
looks for a simpler run that breaks the same property. It leaves out
processes the scenario starts, by halves and then singly, and then
takes the first alternative wherever the run still fails and gets
shorter. A worker that is never given back, first seen among 200
clients after 323 events, is shown by one client in 38, in 36 runs. It
is a search with a budget, and the smaller scenario can fail for
another reason, so the run it prints has to be read.

The first printed replay line did not replay. A seeded generator
recorded its warm-up draw as a choice, and every choice after it was
one place out. A test of replay found it before it was pushed.

The reuse driver had the model's four schedules typed out again.
`vigil scenarios` writes what each scenario is made of, and
[the driver](../tests/framing/reuse/README.md) reads that. Runs
generated for a driver to follow step by step are still open in #423.

## 862 · What did our benchmark not send?

Headers. Each request carried only `Host`, so a faster field parser in
Rattle showed nothing. With [a browser's header lines](../bench/scale/README.md#why-does-native-rattle-need-more-cpu-on-amd)
it saves 3% to 4% of CPU, and CI now runs that case for every server.
The first trial of it also misled us. It gave C# 44 µs per request
because .NET was still compiling. Warmed up it takes about 15.

## 863 · Who goes first in a proxy?

C# and Rattle can hold a connection and hand the head of a reply to the caller.
Blood's handlers have no access to the network, so there the
[proxy](../spec/PROXY.md) works the other way round: the handler says yes, and
the listener does the work. The client calls back with the head before it
delivers content. All three pass the same 70 cases, and a test notices each of
the 88 altered versions.

Two of our own mistakes came out. An altered Rattle proxy passed once, because
the origin refused before the upload had begun to wait. The test now waits for
that. And a change of ours to the kind of an error had broken the native handoff
test. No check on GitHub runs the native build, so only a later local run showed
it.

## 864 · What if the client stops in the middle of a hint?

The [proxy](../spec/PROXY.md) now passes on a 103. That gives it two writers to
one client: the upload sends 100 Continue, the reply sends the hints. They take
turns, which was easy. The hard part was a client that stops reading. A write
that runs out of time may have sent half a message, and our next status would
have become part of it. Now the connection ends there.

To test that, the buffers between the two have to be full before the hint
comes. Linux takes no new bytes until about a third of a full buffer is read, so
the test fills it, reads until it moves again and fills most of the gap.

## 865 · Did the timer do the work of the rule?

Our proxies now face [the hidden requests](../comparison/proxies/README.md#and-our-own-proxies)
that other proxies faced before them, and 24 bad replies with a second reply
inside. No user got somebody else's reply. But a new test missed a client that
keeps a connection with bytes left on it. It waited up to ten seconds for the
connection to close, and the pool closes an idle one after five. The timer did
what the rule should have done. The test now waits a second and a half.

## 866 · Who tells the proxy that nobody is waiting?

Our proxies kept waiting for a silent origin after their client had gone. Now
they [look once a second](../spec/PROXY.md#what-if-one-side-leaves-or-is-slow).
Writing that rule as a scenario showed a second case that no test had: a client
that gave up in the queue. Its request still went to the origin once a place was
free. Blood and Rattle now look before they send it.

A test that aborts 20 uploads found the third. When an upload failed, the C#
server dropped the reply, and the exchange behind it lived on until its time
limit. A failed connection now cancels the token that its handler was given.

## 867 · What does a second try owe the first?

A caller can now let a client pool [send a request again](../spec/CLIENT-POOL.md#can-the-pool-send-it-again)
when a used connection ends without a word. When to do it took a table of six
conditions. What the second try may do took more thought. It shares the time of
the first and keeps its place in the pool. And if no new connection opens, the
answer is still that the request may have been sent, although the last thing
that happened sent nothing.

A test marks what the peer receives, and the model judges those marks for all
five pools.

## 868 · What if the network layer lacks the call we want?

Blood has no `MSG_MORE`, so the head of a file reply always left alone.
For small files a copy does the same job: up to 8 KiB now goes out in
one write with the head, for [13% to 20% less CPU](../bench/scale/README.md#what-does-one-packet-for-head-and-file-save).
Two deliberate breaks of that write passed at first, because no test
filled the socket with small replies. A new one does. It also led us to
an older flaw: a test sometimes counted 41 open files instead of 40,
because a client can finish reading just before the server closes the file.

## 869 · Can the reply overtake the request?

An origin may answer while its client is still sending. Blood's proxy passed the
answer on at once, and the C# and Rattle proxies [held a success back](../spec/PROXY.md#what-if-the-origin-answers-before-the-request-has-ended)
until the request had ended. Two peers that take turns would wait for each other
until a time limit. Now the upload pauses between two pieces, the reply begins,
and the upload goes on.

The pause showed something older. After a whole chunk only its line end was here,
and the reader took that and then waited for the next size, where nothing could
interrupt it. So even a refusal waited for the client's next chunk. The first
test of this had used a request with a length.

The new danger is a reply that is over before its request. Rattle's pool would
have lent that connection to the next request, into the middle of the first one.
It now stays out of the pool until both directions have ended, and a test asks
for it in between.

## 870 · Who can tell a cut connection from a finished one?

Before anyone writes TLS code we compared the libraries, and [a proposal](../spec/TLS.md)
says which one each language should use. One question decided more than speed did.
A reply without a length ends with its connection, and anybody on the path can
end a connection. TLS has a closing message for that. We cut a connection below
four interfaces. Three told us. .NET's `SslStream` reported the same end as after
a proper goodbye.

It can still be used, because our own stream sits below it and sees whether the
network ended first. That is a rule for the C# client, with a test before it has
any other.

## 871 · Is the oldest request first in line?

[One client now serves many hosts](../spec/CLIENT-HOSTS.md), with a limit for each
and one for all. When the shared limit is reached, first come first served sounds
fair. But a host with a thousand waiting requests came first a thousand times, and
everybody else waited behind it. So a request now queues at its own host first, and
only a few of each host stand in the common line.

The scenario for this passed at once, with every mistake in it. Its deadline named
a mark that never occurred, so it had measured nothing. A property that can't fail
says as little as a test that can't.

## 872 · Whose fault was it, the compiler's or ours?

We had blamed the native Rattle compiler for much of its CPU. A profile of
[requests with a browser's headers](../bench/scale/README.md#why-does-native-rattle-need-more-cpu-on-amd)
put the same function on top under both compilers: the one that finds the end
of a line, one byte at a time. Eight at a time saves 9% to 12% of CPU per such
request in Rattle, and 10% to 12% in Blood, which had the same loop. The
proved table still decides every byte that is not plain text, and
a test compares the two for every byte at every place.

## 873 · What does a rule say when nobody it covers shows up?

Nothing, and that looks the same as agreement. A deadline in the scenario for
[one client and many hosts](../spec/vigil/client_hosts.vigil) began at `asked(9)`,
while the model recorded `asked(9, "b")`. It held in every run, also with each
mistake switched on, because it never measured a thing.

Vigil now fails a property over marks that had nothing to compare in any
scenario of its file, and names the mark it waited for. No other scenario had
one. We know that only because we asked.

## 874 · How often must you look at the clock?

Rattle looked twice for every header line: how long may I wait, and did it come
in time? Both questions are about a read. But a browser's thirteen lines arrive in one,
and for the other twelve there was nothing to wait for. Without them
[a request costs 8% to 11% less CPU](../bench/scale/README.md#why-does-native-rattle-need-more-cpu-on-amd).

Our first version changed the function that a proof follows through the
compiled server, and would have cost the proof. The second asks one line earlier
and leaves that function as it was.

One old check disagreed, and it was right to. It breaks the reader on purpose, and
expected the next line of framing to catch the mistake in 12 of 30 cases. Those extra looks at the clock had been a second guard that nobody had
planned. Now one check stands alone, and [the test](../tests/library/rattle/README.md#why-the-altered-build-fails-30-cases) says so.

## 875 · Why did we test with 64 workers?

Because once a silent client held one. Then we changed that, and nobody told the
soak. Native Rattle ran for four hours and failed it: 99 MiB at the peak, where
66 were planned. Each of 64 workers kept about 1 MiB of small freed blocks.

With the 8 workers that we ship, [the same traffic](../bench/soak/README.md#does-quiet-memory-level-off)
gave as many replies and left 7 MiB. Blood answered 1.7 times as many for less
than half the CPU. The test had been measuring a server that nobody should run.

## 876 · Which compiler did we measure?

The wrong one. Our profiler cannot run native Rattle, so it counted the build that
rustc makes, and blamed 39% of a browser's request on storing its header lines.
We wrote a compact store and that build got 16% cheaper. The build we ship
[got 2.5% cheaper](../bench/scale/README.md#why-does-native-rattle-need-more-cpu-on-amd), because its own allocator hardly minds small blocks.

We did not keep the change. Ten minutes with a server that stores nothing, built by the
right compiler, would have told us that before we touched thirty files.

## 877 · When is a limit too small for what it guards?

Our clients gave the framing of all chunks 1 MiB together, so that a peer can't send
us a gigabyte of framing around nothing. That was plenty while content ended at 16 MiB.
[Now a caller can ask for more](../spec/CLIENT-POOL.md#how-large-may-it-be), and the
same limit would have ended an honest reply in small chunks after a while. Go lets
each chunk pay for its own framing, and ours now do too.

The old sizes were in a proof as well. The C# parser of a chunk's size was proven for
32 bits. It reads 64 now, and the first thing to fail was the proof's own reader,
because the compiled method no longer had the shape it expected. An altered client
that kept only the low 32 bits of a length answered `200` with five bytes, where
4 GiB and five were promised.

## 878 · What did widening the clients leave behind?

Once the clients could read more than 2 GiB, the C# server could not say how long
such a reply is. Its proxy hid that by sending chunks. [A file or a stream can now
have any length](../spec/CONNECTIONS.md#can-a-handler-reply-with-a-file) in C#, as it
could in Blood and Rattle, and the proof of the count that each write is taken from
reads 64 bits. No test had sent a file above 8 MiB from any of the three. One now
sends more than 4 GiB, mostly holes, so it takes seconds and almost no disk.

A size line for a chunk had doubled from 16 bytes to 32 as well. The method that
writes numbers now makes room for 64 bits, and a chunk of the C# server borrowed it.
The test that found this is from the change that made the line small in the first place.

## 879 · Can one loop serve every host?

A request that waited for one of many hosts held a thread in Blood and Rattle, because
[the client for many hosts](../spec/CLIENT-HOSTS.md) was built on the pools that block.
The pools with a loop had one host each. [The loop now serves many](../spec/CLIENT-HOSTS.md#how-do-they-differ),
and a pool is the same loop with one host that never goes away.

Hosts share more than connections. A lookup cannot be stopped, so a name that never
gets an answer keeps a thread after its request gave up. With names from outside
that adds up. Rattle limits those threads, and Blood drops a name that nobody waits
for any more. Without that, two names that hung held up a third that had an answer.

## 880 · Who checks the checker?

[Vigil](../vigil) had a fixed menu of properties. A rule outside it, such as "work that
was cut is never answered", had to be an assertion inside the model, which no recording
can be asked. [A monitor](../vigil/docs/language.md#what-is-a-monitor) is a small machine
that reads marks. The shutdown model now says with one what each client is owed, and all
forty recorded stops of the four servers meet it.

The menu's own forms can be written as machines too, so a test compares the two on 3,125
short runs. The menu was wrong twice. `order` passed an answer that came before its
request. `fair` counted such an answer as overtaking.

A third mistake was worse. When two things happened at one instant, the search kept only
the first order it met. A `never` rule could be broken in the other order, and the search
said it held while sampling showed otherwise. No scenario of ours was hiding a failure:
all give the same verdict with the three mistakes fixed.

## 881 · What holds for ever?

A server's loop has no end, and every search in [Vigil](../vigil) stopped at a horizon.
States held the time on the clock, so a loop never came back to one. A scenario can now
say [`forever`](../vigil/docs/language.md#can-a-scenario-run-for-ever). Its states hold how
long ago things happened, and three clients that share a worker for ever have 157 of them.

A request that is never served then has a shape: a loop that the run can repeat, with the
request waiting all the way round. Without a line for the worker, the tool finds the 4 ms
in which two clients hand it to each other and the third waits.

The state had one more gap. `alive` and `stop` go by what a process was started with, and
the state held only what its variables say now. Two processes that had overwritten theirs
looked the same. No scenario of ours did that.

## 882 · Can the model drive the build?

[Vigil](../vigil) could ask whether a recording is a run of a model. Going the other way,
a driver knew a scenario's parameters and had to know for itself what a client does with
them. A file can now say which marks are the environment's and which the system's, and
[`vigil plans`](../vigil/docs/builds.md#can-a-driver-be-told-what-to-do-step-by-step)
writes each run as steps: do this, expect that.

[The connection reuse driver](../tests/framing/reuse) walks them. It records what it wrote
as well as what came back, so the judge also sees that it did as planned. C#, Blood, C17
and Rattle give a run of the model on all four schedules, and each of the three wrong
servers is refused at the reply that betrays it.

## 883 · Is `SslStream` slow, or did we measure it badly?

Both. Our first test turned resumption off, and then .NET makes a new OpenSSL context for
every connection. With that put right [it was still slow](../spec/TLS.md#why-is-sslstream-slow):
a new connection costs a C# server twice the CPU that rustls does. Most of a handshake is
OpenSSL itself, so there is nothing for us to tune. The proposal for C# now names rustls
first. The owner has not decided.

Blood's own TLS was the surprise. It is written in Blood alone and is as fast as rustls at a
handshake. It is also unaudited, and says so.

## 884 · What if a request arrives as the server is told to stop?

Every shutdown test of ours kept the requests well away from the stop. Now [sixty clients ask
within a few milliseconds of it](../tests/server/shutdown/vigil/#what-if-a-request-and-the-stop-collide).
A request either starts and is answered, or its client is told to go elsewhere. That held in
forty stops of each server, and copies we broke on purpose were caught.

The first Blood run passed too, and meant nothing: the host had answered 404 to nearly
everyone. A race that one side always wins is not a race, so the driver now refuses one.

## 885 · What does a compiler's hash promise?

Two machines had the same Blood compiler, byte for byte, and built different servers. We had
noted that and left it. Rebuilding [the release candidate](../evidence/server_build/819e2e5d/other-hosts.md)
on a third machine showed the reason. Blood looks for an LLVM library in the usual places and
lets the one it finds write the machine code. Here that was version 20, installed for a graphics
driver nobody uses. Clang then adds the startup files of the newest GCC.

`env.sh` now names both. C# and Rattle needed nothing: a different system gave the candidate's
own files. The hash that counts is that of everything which writes into the program.

Two Ubuntu machines were then still one byte apart: the last digit of GCC's patch, in a
comment. And a tree in which we had built before gave other code than a fresh one, from the
same source. Release builds now begin with a fresh tree and drop the comment.

## 886 · Why did a check miss a server we broke on purpose?

One of our broken servers [ends too many slow replies](../tests/library/slow_replies.py) when
memory runs out. The test sends 92 requests, then 8 more, and counts the replies that survive.
If the first burst ended eight too many, the last eight filled exactly that room and the count
came out right. The nightly run missed it once in Rattle, and here Blood got away with it once in 12.

The test now also starts from a server that is just full, where nothing can hide a missing
reply. It caught both broken servers in 12 of 12 runs, and no correct one failed.

## 887 · Where did the ninth client's second go?

Eight clients kept eight requests in progress. In [one Blood run](../tests/server/admission/handover/window/first_accept/#how-much-did-the-integrated-listener-wait)
the ninth waited 1,162 ms for a place and another 1.69 ms for a checked reply.
An earlier reply would have required a slot. Closing a started request to
create one would have broken the other promise we were testing.

We [kept both clocks](../spec/CONNECTIONS.md#what-waits-when-the-listener-is-full).
A late reply still counts in the latency results. When every slot holds a
partial request the service deadline runs from the first vacancy. Otherwise
we keep charging from the connection attempt.

That distinction still left [seven failures on RC1](../tests/server/admission/handover/window/#what-changed-after-rc1).
For eight arriving clients it retired 64 idle connections. The revised watcher
refills one place before deciding whether to close another. It retired eight.
The extra protection for a returning owner also cost a quiet second waiter
about 401 ms. We have yet to measure the trade under sustained traffic.

## 888 · When is a grace period over?

Not before it is over, which none of our checks could say. Vigil knew "within" and "exactly".
Now a monitor can [move on by time alone](../vigil/docs/language.md#what-is-a-monitor), and a
rule can forbid something until then.

Then we let [the period run out](../tests/server/shutdown/vigil/#what-if-the-grace-period-runs-out-just-then)
on thirty handlers and thirty uploads at once. C17 cut clients off up to 0.6 ms early: its
clock drops what is short of a millisecond. It now counts from the next one. C#, Blood and
Rattle had it right.

A broken Blood server passed our first version, because our uploads were silent during the
stop. They now send a byte, and it fails every time.

## 889 · What if the server runs out of files?

A process may open only so many files, and every connection is one. In C# the last one was
fatal: .NET could not start a thread, threw where nobody can catch it, and ended the process.
The server now [counts before it listens](../spec/CONNECTIONS.md#what-if-the-process-may-not-open-enough-files)
and says which limit to raise. Blood and Rattle stayed up in the same test.

## 890 · Which certificates should a client turn away?

The owner chose rustls for TLS. Before we write a client we wrote down [43 servers](../conformance/tls)
that one may meet: expired, misnamed, silent halfway, or cut off where the end should be. A
client must get the whole reply, refuse, or say that it was cut.

rustls got all of them right once we gave it a deadline. OpenSSL, .NET and Go each needed more
from us, for instance to tell a cut from an end. Nine careless clients show that the cases work.

## 891 · Can the C# client speak HTTPS?

Yes, on Linux x64. [A small Rust library](../src/tls) holds rustls and our policy, and C# moves
the bytes. A pooled connection is where TLS makes trouble. A ticket on an idle connection is
harmless, half a record is not, and the socket shows only that something came. The library
follows the records, so the pool can tell.

The pool's own cases ran again over TLS and three failed. The client had said goodbye before it
closed, as it should, and the test took that for a mistake.

Two of our altered builds were not caught at first. One had removed code that did nothing, so
we removed it too. The other shared sessions between clients, and rustls refused them itself.

The hosted run also found a slip of ours. The [stop races](../tests/server/shutdown/vigil/race.py)
asked for the verdict of a compiler that those machines do not have, so Rattle now runs apart
from the others. While fixing that we saw a C# trace whose title had swallowed a mark, because a
handler wrote after the listener had returned. The recorder now reads one line.

## 892 · Was the C# server late, or only the machine?

RC1 has one failure we could not explain: a C# stop on a busy machine that ended a read 837 ms
late. We ran the same stop about 9,200 times under load, with C#, Blood and Rattle side by side.
All three were at most 113 ms late. Load alone does not do it.

Then we let handlers block their threads. .NET runs its timers on the same threads, and the end
of the grace period had to wait for a new one, in 4 of 16 stops for about a second. We cannot
show that this happened in RC1. It was wrong all the same. The end of the grace period now has
[a thread of its own](../spec/SHUTDOWN.md#what-if-handlers-block-every-thread).

## 893 · Where does TLS go in the Blood client?

Below it. The client asks a service for the network, and Blood lets a layer stand in for that
service. So [TLS is such a layer](../src/tls/blood/tls.blood), and only programs that want HTTPS
link the library.

Three things could not stay below. A socket that says "readable" may bring only a ticket, so the
wait for `100 Continue` now asks for content. The pool with one thread learned about an end from
the socket's event, and a close message has none. And someone will forget the layer. With
`secure: true` the client looks for it, and sends nothing if it is not there.

The shared cases found a mistake within seconds. A read that brought a ticket and no content
returned zero, which means the end. The first fix was wrong too: it stopped looking, and an end
right behind the ticket went unseen.

## 894 · May two hosts share their TLS sessions?

A client for many hosts could make TLS settings for each host. That costs 0.4 ms and 76 KB each
time, for reading the same roots, and the sessions would go when the last connection closes. So
[the C# client](../spec/CLIENT-HOSTS.md#can-it-speak-https) makes them once and gives the name with
each connection.

Then the sessions of all hosts live in one place, and a mistake there offers the session of one
host to another. The store keeps them apart by name. Two altered builds take any session they
find, and the test sees the second host resume. We also asked for a session of port 443 not to
serve port 8443, and dropped that: the certificate names a host and no port, so the server behind
both has proved the same.

## 895 · How does a layer learn the name of the host?

Blood does TLS in [a layer below the client](#893--where-does-tls-go-in-the-blood-client). That
layer sees a descriptor and an address. A certificate is for a name, and only the client knows it.

A service of its own for the name would reach into the type of every function that sends, also for
programs without TLS. Sending the name through the socket's functions would leak it if the layer
is missing. So the two share a small table: descriptor to name. The client writes when an attempt
begins, and the layer takes the entry before the handshake. No entry means no handshake.

A program can still forget the layer. The client for many hosts turns `secure` on by itself, and
an altered build that does not sends cleartext to a test that waits for it.

## 896 · Can `SslStream` keep the same promises?

It is [the fallback](../spec/TLS.md#what-if-our-library-cannot-load) for a machine that cannot load
our library. Two of our promises are about things that it does not say. A cut looks like an end,
and an idle connection gives no sign of content.

Both can be seen from below. Our stream under it knows whether the transport ended, and where a
record ends. To ask whether an idle connection is quiet, we begin a read of nothing. `SslStream`
takes in any ticket and comes back for more, and there our stream makes it wait. If it waits
between two records, the connection is quiet. If anything else happens, it is not used again.

The shared cases found two mistakes. Closing after a changed record threw an exception we had not
listed, and the socket stayed open. Now no failure of the goodbye keeps it. And a read that began
without a token reported a timeout as a broken connection.

## 897 · Can Rattle use a Rust library without giving up its proof?

It can for the programs that do not use it. [TLS for the client](../src/tls/README.md#how-does-rattle-use-it)
is a crate that `http11` does not know. A program that takes it calls foreign code and has no
verdict, and the one that does not is the same as before.

The first link failed. Our library has Rust's standard library inside, and Rattle links foreign
code with Rust's own, so two of them had the same names. One object that shows only our thirteen
functions solves it. Rattle can hold a type of Rust without seeing inside, so no Rattle code has
a pointer.

Almost every shared case passed at once, which showed little. The altered builds showed more. The
line that sent an alert was not needed, because closing sends it. A client that lost what a proxy
had added to its answer failed anyway, but only at the limit of the handshake. And nothing filled
the socket while content was offered without waiting, where TLS has to remember what it has
already encrypted. There are [cases for both](../tests/library/client_tls.py) now.

## 898 · How does a pool that owns its sockets take TLS from outside?

Rattle's async pool opens its own sockets and hears from the kernel only when something changes.
It cannot know our TLS crate, because then every program would link it. So it takes
[a layer](../src/rattle/src/client_layer.rs): something that gets an open socket, says when a
request may go out, and never waits.

Two habits of the pool are wrong above such a layer. After a short read it stops, since the
kernel will call again. But the layer may hold more, and nobody calls for that. And after a write
that would block it offers the same bytes again, though the layer has encrypted them already. The
layer has to go on where it was.

The handshake belongs to connecting and has the same limit. So a server that says nothing costs a
request no more than one that cannot be reached, and nothing was sent. [Every client](../tests/library/client_tls.py)
has a case for that now.

One altered build was first caught for the wrong reason. The script had kept a library from the
change before it. The message gave it away, and not the word "caught".

## 899 · What do four hours with eight workers show?

Two bugs that 64 workers had hidden. We used to give the soak a worker for each client, so one
was always free. With the eight that we ship every reply was still right, but some took too long.

In Blood a worker takes several requests at once. If the first one blocked and nobody else was
free, the watchdog left the others where they were and let later ones go ahead. A small GET then
waited up to two seconds.

In Rattle a request head that is late may be late because of us, so it gets more time, once. It
got its whole limit again. A client that sends a byte at a time could have it for the asking.
Our first try could not reproduce this. The byte has to arrive just as the time is up,
and on our own machine the client was always a little too slow. A smaller gap between the bytes
showed it.

Now the batch is queued first, and a late head gets only the time that it can have waited for us.

The test for the batch found a third bug, in Rattle. It stops the server for a moment, so that
several requests are there when it goes on. Linux ends a waiting read when that happens. Rattle
took this for a client that had left and dropped the upload. Now it reads again.

## 900 · Which work did the second read avoid?

[The follow-up to #399](../bench/representations/board/first/) separated
indexing the C# request headers from constructing a 200 or 304 on first
use under the board lock. Indexing saved 30–36 allocated bytes per
request across mixes with reads. Caching saved a further 55 at two reads,
138 at eight and 141 at eight matching conditional reads. With no reads
or one read, the cache never served a second request.

In [#435](https://github.com/davidfowl/wirelab/issues/435), none of the
CPU savings exceeded the variation between identical controls. At eight
reads the cache raised CPU 23.5% in one order and lowered it 5.9% in
reverse. Retained memory varied both ways. Keep both changes experimental.
Blood already indexes fields and Rattle borrows its vector. Neither
shares the entire reply on this route.

## 901 · Where does a reply go when we give up on it?

**Into the kernel, for minutes. C# and Rattle now take it back.**

One case in [the duplex test](../tests/library/duplex.py) failed about once in 10,000 runs of Rattle, with a client that waited 8 s for an end that never came. We expected a lost wake-up in the server. A snapshot of a stuck connection showed no server thread waiting at all. The server had closed on time, and the kernel was still trying to deliver what it had been given.

So we measured it on purpose. All three servers closed at their 0.6 s limit, and after 150 s the kernel still held 36 to 212 KB for a client that would never take it. Our tests had always sent more than the server read, and unread input makes the kernel reset by itself. The good result had come from the test's own traffic.

A server that gives up now resets the connection. [The rule](../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply) keeps the ordinary close for a reply that was handed over in full. Blood still has the gap, because a Blood library cannot ask the kernel for a reset ([#436](https://github.com/davidfowl/wirelab/issues/436)).

## 902 · Does a second candidate clear the first one's misses?

**One of two.** [RC2](../evidence/server_build/75667cb5/) passes every check for a full Blood server, where RC1 failed seven of 15.

C# passed its shutdown schedules 15 times with every CPU busy. That looked like an answer until we gave RC1 the same load. RC1 passed 15 times as well. A test that the faulty build passes cannot clear the fixed one, so the miss stays open.

## 903 · Can a burst make the server recover faster?

[Our overload experiment](../spec/OVERLOAD.md) asks for three consecutive
cool readings before reopening. Three requests can all see the same
reading. If every request increments the counter, the busiest server
declares recovery first.

Only the sampler advances the count. Lean proves exactly how many cool
samples a valid state needs. [The three decision programs](../tests/server/overload/)
agreed on all 10,830 rows, including invalid inputs. That still leaves
the host to show it can distinguish three intervals from three reads
of one interval. The release candidates still use fixed limits.

## 904 · When can an upgraded client stop sending?

[All 54 counted echoes](../evidence/server_build/75667cb5/interop/) completed
on RC2 through Go and nginx. Close the write side as soon as the input ends
and only two of 18 replies through nginx arrived in full. An independent
origin that waited for EOF before sending two bytes got both through Go
and neither through nginx.

The useful distinction is who knows when the exchange is over. After
Upgrade the application protocol decides. The proxy can see a half-close
without knowing that the client still expects a reply.

## 905 · Can a server reopen too early and still pass the test?

Yes. Our [C# recording](../spec/vigil/traces/overload_csharp.trace)
shows a server refusing three GETs after one cool sample, then admitting
a GET after three samples. Vigil accepted the recording. Reviewer
`pressure_independent` asked what happened after the second sample.

We told a disposable host to reopen after two. It produced the *same
recording*. A [GET after every sample](../tests/server/overload/live/)
caught the early 200. The experiment also checks that a warm reading
breaks a partial streak. Lean proves recovery for the configured count.
That leaves us responsible for checking which count the host used.

The C# listener now takes one decision before it grants an upload.
An admitted upload finished during refusal. Losing the readings left
the fixed byte and handler limits in place. These tests control the
readings. We still need to measure real pressure and the price of
reconnecting before choosing any defaults.

## 906 · Can a worker change its mind about a parked upload?

A Blood worker can set an upload aside and serve someone else. The next
worker parses the head again. If it also reads the latest pressure, an
upload that already received 100 Continue could get a 503 halfway through
its body. We now [store the drain decision](../spec/OVERLOAD.md#what-if-a-different-worker-finishes-the-upload)
with the grant. One worker served other clients while we changed pressure
between fragments. Both buffered and streaming uploads finished with the
promised close.

We also stopped publishing during a quiet interval. Who notices the gap
if no requests arrive? The next publication must check the age too, or
old cool samples can count toward recovery. The [live checks](../tests/server/overload/live/)
exercise both paths. They also record a separate, unexplained queue
observation with the feature off. We still need real CPU and memory
measurements before choosing thresholds.

## 907 · Can a 503 keep a server overloaded?

[Lean](../lean/Overload.lean) says three consecutive cool readings reopen
our trial policy. When we used [real process counters](../bench/overload/),
those readings were hard to get. With a 0.2-core CPU trigger the C# and
Blood listeners refused every attempted GET throughout four 15-second
intervals. The clients had to reconnect. On the same schedule fixed
admission delivered 273,284 verified replies and spent less CPU.

We tried asking for a close on successful GETs with pressure control off.
At the higher offered rate that more than doubled CPU per success in
both implementations. Reconnecting can be expensive even when the server
sends two bytes. A policy that preserves hard limits and reopens after
cool samples still needs a test of what makes those samples possible.

A second lesson came from the observer. A late sampler could issue several
readings almost at once. A delayed reply could count toward recovery before
it arrived. The [controls](../bench/overload/test_measurement.py) now reject
both shortcuts. Keep fixed admission as the default.

## 908 · When should we stop adjusting the delay?

The [paced GET experiment](../bench/overload/service/) let all eight
clients make progress under CPU pressure. The closing policy gave them
only 503s under sustained load. Pacing also helped recovery, but the
price was high. On the expensive handler, CPU demand fell from 1.78–1.95
cores to 0.41–0.47 while useful throughput fell from 4,431–4,632 GETs/s
to 676–703. Even then CPU demand exceeded the 0.2-core trial trigger.

We chose fixed admission. Useful throughput and latency win here because
no deployment requirement justifies that loss. The second cheap fixed
trial still had a timeout. Keep the [bounds and assumptions](../spec/USEFUL-SERVICE.md)
and the miss. Reopen the choice when an operating budget specifies what
service must survive or when the mechanism changes materially.

## 909 · What does a passing replay mean?

[RC2](../evidence/server_build/75667cb5/interop/origins/) gave the same
answers as RC1 on the seven-origin comparison. The three clients each
passed 209 replays. Node sent a chunked 205, so each client saw six
extra ways of writing its final chunk. Kestrel sent no response trailers
on the offer tests. The WireLab stores sent them only when offered.
Different responses can all leave the next message readable.

Replaying captured bytes lets us give each reader the same input.
It cannot tell us how a live origin would react to that client's request
or how an intermediary would split the bytes. Keep the direct, proxy and
replay results separate.

## 910 · How many checks did a release candidate actually pass?

[The RC2 review](../evidence/server_build/75667cb5/review/) found 75
untested rows alongside 59,613 successful schedules. All 75 belonged to
three narrow client fixtures. Every full adapter ran every listed profile,
read mode and probe. Count by adapter before interpreting a total.

A separate clean run stopped at a test socket that lacked an option used
by the C# server. The 42 admission and pressure schedules reproduced
on the archived servers could all pass without compiling that simulation.
For the next candidate, keep the full verification result alongside the
artifact checks. A later correction belongs to the build that contains it.

## 911 · Can a connection cost memory without a worker?

[Yes, even when every socket is quiet](../bench/connection_ceiling/rattle/).
Eight native Rattle workers served 512 peers. All 512 got a reply before
sampling and another on the same socket afterwards. The increase over
a warmed empty listener was 628–640 KiB. Count that growth when sizing
from an empty baseline.

For busy handlers we held the worker pool constant at 162. Adding 128
requests with a full head, full trailers and a paused reply cost about
648–668 KiB per extra request. That includes memory used as workers get
busy. Adding the whole measurement to the existing worker estimate would
count some pages twice. The longer mixed-traffic run still matters.

## 912 · Can the next listener spend the old one's slots?

[Only after the old pool finishes](../tests/server/admission/connection_budget/).
With a capacity of five, two C# listeners reserved two slots each and a
hosted read took the fifth. Draining the first listener freed none.
Cancelling the read freed one. The host saw an immediate refusal when
it tried to start a third two-slot listener. Its queued client was still there.

We chose predictable capacity per listener. Idle slots can sit unused,
but there is no shared counter on each accept. Hosts that need overlap
must budget for both generations. Revisit this choice if a required
workload loses service while another listener holds spare capacity.

[Lean](../lean/ConnectionBudget.lean) shows why refunding on the stop
signal fails. With one peer still active in a two-slot pool, reissuing
both slots would let three peers run. [Vigil](../spec/vigil/connection_budget.vigil)
matched all ten observations. A .NET build that charged just one slot per
listener failed on the first count. The option is off by default.

## 913 · Could another reviewer see both builds?

[RC2's reviewer](../evidence/server_build/75667cb5/review/) could see
the comparison summary and one set of applications. The original Rattle
verdicts, standalone .NET library output, second build and both detailed
reports were absent from the download.

We chose to [keep both copies](../evidence/server_build/#what-should-a-reviewer-download)
for 30 days. The extra storage lets a reviewer compare every copy and
inspect each report. Staging six existing RC1 build trees locally checked
44 .NET, eight Blood and 14 Rattle files including the reports. We reused
the saved reports without running the servers again. The next hosted
candidate still needs a download check and independent review.

## 914 · Does a parked peer count as a connection?

[Yes](../tests/server/admission/connection_budget/). Each Blood listener
had one worker and two connection slots. Two such listeners and one
hosted peer filled a shared budget of five. Draining the first listener
returned nothing until its last handler finished. The host could still
accept its queued peer after a third listener was refused.

Putting a borrowed counter in ServerOptions failed Blood's lifetime
checks. The existing host-owned request budget now offers an optional
connection limit. Its users share the same upload credit. A moved
descriptor closes on refusal, while the C# caller keeps its stream.
[Vigil](../spec/vigil/traces/connection_budget_blood.trace) matched the
same ten balances in both libraries. An altered Blood listener that
reserved one worker instead of two slots failed the first observation.

## 915 · Can a server recover and immediately lose service again?

[Native Rattle](../bench/overload/rattle/) served 160 consecutive GETs
after load dropped, then refused 119 of the next 120. The next pressure
reading can include the work of accepting reconnects. [Lean](../lean/Overload.lean)
proves when cool readings reopen admission. Live measurements tell us
whether the server stays cool. Count recovery after the last miss.

Fixed admission won both sustained comparisons on useful work and CPU.
Keep it as the default across all three servers. A different workload
would have to show resource savings without sacrificing useful service
or stable recovery to change that choice.

## 916 · Which owner should return the slots?

[Native Rattle](../tests/server/admission/connection_budget/) now holds
a listener's reservation on the server. Returning it when shutdown starts
would be too early for a busy handler. Waiting for the last shutdown handle
would keep a finished listener's slots unavailable. The probe keeps both
handles and sees all five slots back after the workers join.

The [hosted transport](../src/rattle/examples/connection_budget.rs) checks
the balance in its destructor. No slot is free during teardown. One is free
after the host returns. All ten marks agree with C# and Blood. Charging
one slot per worker instead of two per listener failed at the first mark.
The [Lean bound](../lean/ConnectionBudget.lean) assumes each owner returns
its charge once. This run checks one order of those events.

## 917 · Can a GET use up an upload budget?

A GET with no body uses zero upload bytes, but its handler can still keep
working when the host returns the connection. We gave a plain C# handler
and a separate endpoint plan one [shared request permit](../tests/server/admission/request_budget/).
After cancellation the connection was free and the permit was still held.
The replacement POST got 503. Once the old task faulted, the same plan
sent 100, read one byte and replied 204.

Returning the permit with the socket failed the second observation.
The existing [Lean lifetime theorem](../lean/BodyBudget.lean) worked for
both bytes and permits because it counts refunds of a grant. The host
still has to limit the amount of memory each handler can hold.

## 918 · What did the second build prove?

For [server RC3](../evidence/server_build/36afed90/), reviewers can check
both sets of program files and both server reports after download. An
altered second executable can agree with a rewritten checksum list and
still disagree with the first build. The new [archive check](../evidence/server_build/download.py)
compares each to the same record and judges each report against the
candidate's kit. Two directories still share a compiler and runner.

The Blood admission test kept two distinct clocks. Both split GETs took
more than a second. All eight slots were still needed for the original
clients until at most 1.57 ms before each reply. Passing the service
check leaves the two end-to-end misses in the record.

## 919 · Which 200 came from the origin?

The [RC3 rollback rehearsal](../evidence/server_build/36afed90/rollback/)
verified 2,000 good replies before its first unexpected stop. All of them
could have been local replies. The edge and application serve the same
12 bytes and a fallback hides an upstream failure. The old check asked
only whether the application or the monitor had stopped. Either answer
ended the run and cleanup discarded the log.

Keep the failure. Record both observations before cleanup, even when
both have finished. These samples establish what was visible at the
check, without assigning an order to two concurrent events. The
[nine-pair check](../evidence/server_build/36afed90/interop/) answers
a different question. Waiting for the last echoed byte worked on all
54 counted upgrades. Closing the sending side first lost part of the
echo on 13 of 18 nginx trials.

## 920 · What can a second upload tell us about the first?

Four free bytes at the end can hide a bad decision in the middle. Hold
three on a second host and stop the listener that owns the fourth.
A two-byte request must get 503 and a one-byte request must get 100
Continue. Together those answers pin down exactly one byte of usable
capacity if no other owner changes the balance between probes.

[All three RC3 adapters](../evidence/server_build/36afed90/refund/)
passed that check and the two-plus-two split. Lean gives the argument
for arbitrary remaining charges. Vigil ties the order to those six
runs. We can stop testing these splits until a change affects ownership
or the observations. A process can still retain its buffers after
returning a reservation.

## 921 · Closing the connection can hide a wrong result

A reader has delivered `abc` and the socket returns `d`. The listener
stops. During grace the handler should still get `d`. Once cancellation
has been signalled at the publication check, it should keep only `abc`.

[Both versions of the Rattle probe](../tests/library/rattle/#results-on-the-successor)
closed the cancelled connection without a final reply. Neither started a
second request. Even the buffered handler test passed with the sample
removed, thanks to a separate dispatch check. Only the streaming handler
showed the difference. It received the last byte or a completed trailer
section on the altered build.

Keep both observations in future adapters. Record what the application
saw and what reached the wire. A single flag shared with the listener
lets the new reader check cancellation without locking around each read.
The deadline proof still checks a different decision.

## 922 · The old checks knew a place the new one missed

A reply we give up on is reset. In Rattle that can happen at the write
deadline, at the memory limit or at the end of a stop, and the reply can be
with a worker or waiting without one. The test for the
rule stopped the server while a worker held the reply. A waiting reply took
another path. Its exchange returned at the check for cancellation, three
lines before the note that a reply had begun, and closed politely. Its 3.7 MB
stayed in the kernel.

The full verification of a release candidate led here by accident. Three
older drivers still demanded the ordinary close. Correcting them to demand a
reset made one of them fail on Rattle, and this time the test was right.
When a rule changes, look for every check that states the old one. They
may know places that the new test has not been to.

## 923 · Half a line is not a bad line

[RC3's rollback rehearsal](../evidence/server_build/36afed90/rollback/)
stopped early with Rattle behind the proxy, and we could not say why. So we
repeated it on the current server with the new reporting. Five of 230 runs
stopped. The server was up each time. The monitor had read the first letters
of a log line whose rest was on the next page of the file, and called it
invalid. [It now waits for the rest](../bench/rollout/canary/automatic/#why-did-it-stop-early-with-nothing-wrong),
and 700 runs passed.

The switch failed to the safe side, which is why nobody was hurt and why it
looked like the server. One write does not mean one read, also for a file.
RC3's own stop fits, but its log is gone, so that record stays unexplained.

## 924 · Every machine needs its own copy

[Part 2 of RC4](https://github.com/davidfowl/wirelab/actions/runs/52710394561/job/163130925541)
stopped before it could compare Blood's policy with Lean. All three
machines needed the program. Only part 3 included the command to build
it. Our check counted how many times each command ran across
the whole job. It missed which machine got the result.

The [regression](../scripts/ci/test_verify_part.py) failed on parts 1
and 2. We now keep installation steps on every machine. We took the
install and policy commands from each corrected script and ran them in
three fresh directories. The six builds agreed byte for byte and all
three installed programs gave the same 48 answers as Lean. The full
verification still needs to pass on a single revision.

## 925 · A reply from the version we just switched off

[All 24 GETs in flight at rollback](../bench/rollout/canary/versions/)
came back from RC4. The clients had sent each GET before the switch and
read its answer after it. Did rollback work? We asked again on those
same sockets. RC3 answered all 1,536 subsequent GETs.

Both origins return the same twelve bytes. Even a perfect count of
successful replies would miss a connection stuck to the wrong version.
The reusable check matches each GET to its upstream address. The
[Vigil rule](../spec/vigil/route_switch.vigil) lets either origin answer
a request spanning the switch, once. The new route must take the next one.

## 926 · The port was free while the writers were still busy

[RC3 answered on RC4's port](../bench/rollout/overlap/drain/) while
each RC4 writer still had over 3.7 MB queued and an upload was waiting
for its body. On all three servers, the uploader could wait for the new
GET before finishing the POST. Both writers then finished in reverse
order. A supervisor that waited for drain before starting RC3 would
have made the GET depend on the POST that was waiting for it.

The price of this order is overlap. For C# we sampled 73,428 KiB RSS
in one process and 38,624 KiB in the other. The samples can share pages
and miss a peak. We also observed one refused connection before each
rebind. A deployment that promises uninterrupted acceptance needs to
keep the listener available across that gap.

## 927 · Which Rattle did we measure?

The shared upload job built its own adapters. Its Rattle program came
from the compatibility compiler. That left a simple question unanswered.
Would the program we planned to ship return the same eight bytes?

We ran the same [nine checks on the RC4 binaries](../evidence/server_build/b0365fd0/limits/).
All three returned the credit and admitted a fresh upload. We now keep
the readings beside the paired builds and check the hashes on replay.
That lets a reviewer distinguish a change in the observer from a change
in the program being measured.

## 928 · One client can do another's share

Three [offline controls](../bench/soak/test_nightly.py) each served
208 requests and refused eight. In one, a client completed twice its
share and a second completed none. In another, the second client's
report was missing. The nightly job failed both, but the CSV used to
look the same in all three cases.

We now keep the number of reporting clients and the range of replies
per client. A reviewer can replay the decision after the job log
expires. The [dashboard](../bench/soak/dashboard/) also keeps separate
CPU clocks for the server and driver. A client can reconnect, so
progress on the original connection still needs its own evidence.

## 929 · Wait for the last client to change versions

A fresh GET from the replacement proves one route works. It says
nothing about an earlier POST on another connection. In the [nginx
rehearsal](../bench/rollout/receipts/edge/), we knew all 24 clients
and each waited for its reply before sending again. We could therefore
wait for a new POST reply on each connection before retiring the old
server. All 16,417 receipts matched across 60 changes of process.

The cost was running both versions together. We sampled 136 threads
across the two Blood processes. A public service also has clients
that go quiet. Waiting for them to send again could take forever.
The proxy needs to track the work it already sent to the old process.

## 930 · The five seconds before shutdown started

In the [nginx reload test](../bench/rollout/receipts/reload/) a quiet
client sent nothing more. nginx closed that connection and the new
worker answered a GET while the old worker still had an incomplete
POST. We could retire the old origin without polling every client.

All six switches took just over five seconds from the final upload
write to observing the worker exit. The origin also had five seconds
of grace, but its shutdown had yet to start. With only nginx's linger
interval changed to two seconds, the C# pair took 2.016 and 2.011
seconds. We kept the defaults. A rollout budget needs to allow time
both for the proxy to finish and for the server to drain.

## 931 · Two date rules belong to the application

Both fixture-only server rows in the [RFC inventory](../evidence/RFC9112.md)
concern HTTP dates. We checked where the library hands off responsibility.
The [RC4 public adapters](../evidence/server_build/b0365fd0/#do-the-original-dates-reach-the-application)
preserved both conditional fields through to an origin. The application
still has to select a century. With the [clock fixed in March 2026](../spec/VALIDATORS.md#a-second-changes-the-century),
advancing the seconds from 56 to 57 changes the selected year from
2076 to 1976. A check that only asks whether a date arrived misses this.

## 932 · What does a successful upload leave behind?

A correct echo can still leave a connection unusable. We now bring
the three retained builds together after the individual suites.
[Each RC4 client](../evidence/server_build/b0365fd0/#did-all-nine-pairs-reuse-their-connections)
got the next reply from each server, both after four large echoes
and after each upload with a trailer count of zero, one or three.

The count tells us whether a field disappeared. It would also pass
if a handler received three copies of the wrong field. To check field
identity, the application must expose the actual names and values.

## 933 · Who got the other 127 replies?

All 144 clients finished their 41 requests in the [RC4 pressure check](../evidence/server_build/b0365fd0/#did-clients-keep-their-original-connections-under-pressure).
Four of them changed connections. Counting a closing reply on the
original socket left 5,777 replies there and 127 on replacements.

A client can be busy across a connection change. To see whether an
original socket also made progress when a waiter arrived, we needed
a verified reply on that socket on each side of the waiter's start.
Even that observation leaves the server's queue depth unknown.

## 934 · All the clients made progress. We still missed 111 requests.

In the [fixed schedule](../bench/soak/arrivals/) every steady client
got at least 24 of its 30 planned replies. With a clock independent
of the replies, we could also see that 111 requests across three runs
never started. Counting only attempts would have hidden that demand.

Keep the historical nightly workload for comparison. For a capacity
decision, record the scheduled demand, the work the generator actually
started and the replies it checked. A separate host is still needed
to measure how much the generator competes with the server.

## 935 · Which copy of the library did we prove something about?

The [paired build](../evidence/server_build/#which-library-did-lean-check)
contains eight copies of `Http11.dll`. A separate build of the same
sources can embed a different commit ID. The reader now gets the
library that served the conformance requests, after both sets of
files and reports have been checked. A control changed only the
second Checks copy and recomputed the checksums. The reader never ran.

On [RC4](../evidence/server_build/b0365fd0/#did-the-c-checks-cover-the-downloaded-assembly)
the [new step](https://github.com/davidfowl/wirelab/commit/3d1dc7a0e18c3d432ff18eba85aa0084ff134109)
passed locally with the same library hash as the manual check. The
proof still covers only selected compiled paths. Its result depends
on both the library bytes and the revision of the proof and reader.

## 936 · Who has to move first?

The server reads one byte and the client waits for its acknowledgement.
Buffering the whole upload before replying would leave both waiting.
The [model](../spec/vigil/duplex_ack.vigil) catches that cycle.

In [12 direct exchanges](../comparison/duplex/) Go and Node each saw
the first reply byte while the last upload byte was still in application
code. The next GET used the original connection every time. The clients
also checked the response trailer itself. In the other direction the
handler reports only the number of request trailers. Both observations
can change when a proxy owns the connection to the server.

## 937 · Every POST returned 200. Half the exchanges failed.

In the [nginx comparison](../comparison/duplex/#what-changed-behind-nginx)
both clients saw the first acknowledgement before finishing the upload.
All six fixed uploads also returned the expected response trailer.
But the Go client saw the application count zero request trailers on
all three servers. The direct exchanges had counted one. Node also
rejected the response body and did not print the count.

A setting that forwards response trailers says nothing about request
trailers. A status counter would have missed this distinction entirely.
For a deployment behind nginx, put any required upload metadata where
the selected proxy path has demonstrated it reaches the handler.

## 938 · Does a four-core quota identify a four-vCPU origin?

Our development shell had four cores of CPU time available per period.
It could run on five CPUs, shared its memory budget with other processes
and had a 16 GiB group limit. Measuring less than 512 MiB of process
RSS there could never establish behavior under a 512 MiB group cap.

The [origin profile](../bench/soak/origin/) checks the actual limits
before traffic. It also scores service against the number of requests
that were due. At 6,000 offers a 99% total could conceal 60 refusals
on one client's 300 turns. A separate per-client floor catches that.
Neither check supplies the missing measurement on separate machines.

## 939 · Who said the client could send the upload?

Each of the three origins had zero upload credit when nginx sent
the client a 100. The origin returned 503. After credit came back,
a new request with the same body got the same 100 and then a 200
with the right checksum.

The [two-leg check](../bench/soak/origin/#can-nginx-send-100-when-the-origin-is-full)
changes how we count a refusal. Check the upstream attempt and the
final client response together. Count a success only after checking
the body. Keep the existing direct check for a refusal before 100
when the client talks to the origin itself.

## 940 · Can we reconstruct a missed start from p99?

One client can be busy through the next start window and then miss
another window after becoming free. Even the exact latency of that
one reply would leave us guessing when the driver checked for work.

The [paced driver](../bench/soak/arrivals/#which-start-windows-expired)
now keeps each decision and finish. Replay reconstructed both p99
values and separated two busy skips from one late skip in a simulated
6,000-offer window. We cannot assign those labels to the earlier
111 misses. Their timing samples were never saved.

## 941 · Which binary ran the benchmark?

The server suite starts three programs per language. None serves
the workload's echo, download and checksum routes. A conformance
record alone could never identify the app in a latency chart.

The [release workflow](../evidence/server_build/#which-program-receives-the-mixed-traffic)
now keeps the load apps with their own route results. C# can compare
the loaded library with the one used in conformance. For the two
native apps we can compare build inputs and each program's two
outputs. We still need to identify the running process when we
measure it.

## 942 · The grace period that was over before it began

One of three machines saw [Rattle close a connection silently](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)
in the full verification. We knew the fault. Blood had it, and Rattle still
had Blood's old rule. We ported the fix and measured. Nothing changed.

A trace of when each close happened gave the answer. All were in the first
moments of a crowd, before any reply could make room. Rattle gave finished
replies 50 ms to go first, but counted from the arrival of the client that
waits. By the time anybody could be closed they were long over. With both
rules 480 runs had none, and before 134 had one. The known fault was real
too, but only six of those runs showed it.

The same verification failed with a bad file descriptor in Rattle's async
client. That was our test. Two threads shared one TLS object, and OpenSSL
allows only one. Under a stress of its own 19 of 126,000 requests broke. With
a [lock](../tests/library/client_tls.py) none of 1.2 million did.

## 943 · One high reading is not a leak

The strict verification stopped because C# seemed to leak. Its memory at rest
had grown by 20%, and a second look agreed. In [15 longer runs](../bench/soak/levels.json)
of the same build it went up and down by several MiB with no trend.

The check compared the highest reading of each half, so one jump decided it.
A longer warmup alone cannot help where there is no trend. Drawing from those
readings at random, the highest of three periods blames a healthy server once
in 46 checks. [Averages over nine](../bench/soak/README.md#what-does-the-short-leak-check-catch)
do once in 1,300. A leak of 4 KiB per connection lifts every reading, and
moved the average by 31%.

## 944 · How much does a faster field scan save on the wire?

In [#490](https://github.com/davidfowl/wirelab/issues/490), a guarded C#
array loop took 245 ns on a 62-field array with the tag last, against
475–484 ns for interface indexing. Both allocated zero. The fallback
on a read-only wrapper still allocated 32 bytes per scan. Blood and
Rattle already traverse concrete vectors here.

None of the five [whole-request mixes](../bench/representations/board/traversal/)
saved CPU over both controls beyond their variation. Adding 60 unused
fields to mixed traffic cost another 4,830 allocated bytes per request
on stock and 4,806 with the array loop. Keep the API unchanged. Measure
which fields need to reach the application before tuning traversal again.

## 945 · We soaked a C# server that we tell people not to ship

C# held 25 MiB more at rest than in the last long run. Starting both versions
14 times showed no regression, only processes that differ from each other.
Their memory maps differed in one place: glibc's pools, 7 to 54 MiB.

[Published with Native AOT](../bench/soak/README.md#what-makes-one-c-process-hold-more-than-another)
the same server rests at 15 to 26 MiB instead of 56 to 89 and peaks at 81
instead of 150. We already recommended that build. The long soak did not use it.
A soak has to run the program that people will run.

## 946 · A safe option that nobody turned on

Blood can reset a reply it gave up on since [#436](https://github.com/davidfowl/wirelab/issues/436),
if the host lends it one call. Our test hosts did. The live example, which
streams to clients that may stall, did not. One stalled client left 3.3 MB in
the kernel after the server had closed. The store we ship left 2.8 MB. A
listener with an address limit or an inherited socket could not ask for it.

Now every listener demands the choice, and a host that forgets does not
compile. The compiler found all 31 places in one run. [New](../tests/library/live_cut.py)
[tests](../tests/library/store_cut.py) cover the live examples and the stores
in three languages. A safe path that has to be asked for is a path that most
callers miss.

## 947 · The proxies had the gap too

After [946](#946--a-safe-option-that-nobody-turned-on) we wrote on #436 that
Blood's proxy was covered, because its listener was. Nobody had tested it. A
client that stopped reading a forwarded reply left 4.1 MB in the kernel in
Blood and 3.9 MB in C#. Only Rattle reset the connection. C# took the end of the
origin's time for a failed producer. Blood lost the note that a reply had begun.

Fixing C# showed the opposite mistake in it. If the deadline passed just as the
last byte went out, the server reset a reply that was complete. Our test had
always left seconds between the two. [The new one](../tests/library/csharp/ReplyEndChecks.cs)
moves the clock when that byte arrives, so it hits the moment every time. Native
Rattle made the same mistake in all 11 kinds of reply that we tried. The C
server did not have the rule at all. We had left that as a note on an issue that
was already closed. It follows both sides now.
A rule with two sides needs a test on each side of the line.

## 948 · The lock that only a loop could see

RC11's C# origin allocated 5% too much at 100 requests a second. We had
[blamed the clients that reset](../evidence/server_build/d994cb7c/resources/#where-do-the-bytes-come-from)
from a list of sizes. Taking those clients away confirmed it: the overhead
fell from 1,350 to 513 MB in three minutes.

The obvious fix, a stock of blocks for the next upload, first made it worse.
32 blocks of a size are fewer than one burst takes. With 128 it fell to 760,
and the gate, the proofs and the release traffic all passed. Then we timed the
buffer alone. Four threads took 4 µs where the old pool took 0.2, because they
all waited for one lock. At 100 requests a second nobody waits. Now [each CPU
has its own shelf](../bench/csharp/uploads/#does-the-next-burst-find-its-blocks).

The last run before landing failed once. A new block held bytes of an earlier
upload, because we had asked .NET for memory it need not clear. No reader could
reach them, but the rule says every block is clean. Now new ones are too.

The load runs exposed our own check as well. It [counted a socket](https://github.com/davidfowl/wirelab/issues/531)
that the server was about to close, and failed a server that had recovered.
A release load says whether the limits hold. It does not say what a change costs
at any other load.

## 949 · Where to run a release test

A [four-hour soak](../bench/soak/#does-quiet-memory-level-off) can show memory
growth that an hour missed. The machines matter too. When a load generator
shares four CPUs with the server, its own delays can look like a service
failure.

[Use Azure for measurements and release checks](../scripts/azure/#choose-a-workload).
One dispatch leases a fresh VM for a comparison or a soak. The sustained
service trial gets a second machine for the driver. A short soak still
checks recovery on one machine. The historical GitHub series ends with
its last hosted attempt.

GitHub keeps fast CI and coordinates the Azure jobs. The guest checks
the candidate and returns a receipt even when a check fails. Offline
checks of that handoff give no release credit. The former nightly schedule
cannot start a paid VM.

## 950 · We kept the answer and threw away the reason

Each benchmark run kept how fast a server was and how much CPU it used. Every
time somebody asked why, we ran the servers again, on another machine, to split
the CPU or count system calls. After each run we also compared it with the
earlier ones by hand, one script at a time.

A run now [keeps what it cost](../bench/scale/README.md#what-does-each-run-record):
user and kernel time, sleeps, page faults, packets, every latency and the whole
description of the machine. The summary compares it with archived runs on the
same processor. Counting system calls slows a server down, so that is a separate
run whose speeds we never use.

The first version read the load client after it had exited, and found nothing.
The client now waits until it has been read.
