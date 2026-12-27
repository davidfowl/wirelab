# Protocol experiments

[What does a waiting request promise?](../vigil/README.md)
A language in which every wait says who owns it, what it holds, what lets it go on, by when, and what follows. Two results nobody put in: a `100 Continue` client that waited only for 100 hung on a 408, and a limit on requests per connection did not stop a busy client overtaking a waiting one until the pool served waiters in order.

[Should C collect several ready sockets per wait?](../bench/scale/README.md#should-a-single-worker-collect-more-ready-sockets)
With four active senders, batching helped in three of four rounds at 100 open sockets and lost every round at four. The [C listener](../src/c/core/listener.c) still takes one event per wait.

[What if a writer fails after receiving 100?](../evidence/SOURCE-END.md)
The client must stop an incomplete upload even when a complete 200 arrives first.

[Why can a client read a refusal and still hang?](../tla/README.md#what-happens-if-the-body-writer-cannot-finish) The seventh TLA+ model produces two deadlocks with the same peer messages. [Lean checks the observed decisions](../lean/UploadHistory.lean) and the three clients replay both peer schedules.

[Walkthrough](../walkthrough.html) pages 48 and 49 show [an unchanged gate calling the wrong helper](../evidence/BLOOD-GRANT.md) and [how a receiver can lose the G of GET](../evidence/STREAMING-REFUSAL.md#can-the-next-request-lose-its-first-byte).

[What if a server refuses an upload after granting it?](../evidence/STREAMING-REFUSAL.md) All three clients now monitor for refusal while streaming. Lean proves a separate property about incomplete chunked messages with trailers.

[Walkthrough](../walkthrough.html) pages 43–45 replay the [two-byte counterexample](../tla/README.md#does-a-relay-preserve-the-body), a proxy grant racing a refusal, and [the trust boundary for compiled code](../evidence/TRUST.md). Run `python evidence/check-study.py` to check the recorded traces and controls, or `python tla/check.py` to repeat the first five models.

[Can a verified method still send 101 fields?](../evidence/REQUEST-FIELDS.md) The [single-request clients](../src/README.md#send-one-request) share a field budget. Page 47 compares a missing Rattle requirement with a C# caller passing the wrong argument. Both changed clients send 101 fields.

[Why could an upload stall with a complete 413 waiting?](../evidence/DUPLEX.md) The sixth TLA+ model makes the scheduling failure explicit. Lean checks every exported edge of the corrected bounded graph and proves progress for arbitrary positive window sizes under the stated assumptions.

Page 46 lets you choose a byte cut and a connection schedule in the [five-listener EOF study](../evidence/HEAD-EOF.md).

Page 40 pairs six upstream examples with their Lean theorems. Pages 41 and 42 explore field regrouping and [the reset that changed shutdown](../spec/TEARDOWN.md). [How Lean compares Rattle contracts, Blood LLVM output and C# bytecode](../evidence/BLOOD-IR.md) covers request framing across repeated field lines. Tokenization and socket behavior remain separate obligations.

[Research journal](JOURNAL.md) · [Trailer demo](../spec/TRAILERS.md) · [Interactive walkthrough](../walkthrough.html) · [Benchmark protocol](../bench/README.md) · [Upgrade proof and controls](../spec/HANDOFF.md#offers-and-selections)

**Implementation boundary.** [Direct TCP targets](../src/README.md) own HTTP behavior. Kestrel, HttpClient and the Blood HTTP package serve as comparison paths. See the [six-repository source study](../evidence/EXPECT.md) and [test matrix](../evidence/TESTS.md).

**Work in progress.** The target is a client and server in C#, Blood and
Rattle. No HTTP/2, HTTP/3 or automatic version negotiation. The test services
bind only to IPv4 loopback. Do not deploy these development builds.

**Can a proof survive a missing requirement?** Page 39 lets you [remove the rule for 103 Early Hints](../evidence/EXPECT.md#does-the-contract-say-enough). See [native Rattle decisions and their Lean comparisons](../evidence/NATIVE.md).

**Which comparison prevents a late upload?** Pages 37 and 38 explore [quoted extensions](../spec/EXTENSIONS.md) and [a native Rattle contract](../evidence/EXPECT.md#native-upload-decision).

**All 26 bytes arrived. Is the request complete?** Page 36 lets you [cut the wire at each byte](../spec/STREAMING.md#every-cut) and compare buffered and streaming responses.

**Which reply gets the last slot?** Page 35 shows [why the same failure code can hide a completed upload](../evidence/EXPECT.md#the-last-slot).

**Can a 100 Continue require stopping?** [Page 34](../walkthrough.html) replays [a defect in all three earlier clients](../evidence/EXPECT.md#when-continue-means-stop). Page 33 shows why checking the exit code can miss [bytes already delivered](../evidence/OUTSTANDING.md#before-the-client-reports-failure).

**What does a list of protocols authorize?** Page 31 shows why a
valid offer can be an invalid selection. The [Upgrade experiment](../spec/HANDOFF.md#offers-and-selections)
changes a single call and checks whether Lean notices.

**How can a proof miss a deadlock?** [Lean checks for missing byte moves](../evidence/AFTER-FINAL.md) after an early final. See the interactive demonstration on page 52.

**Can a final response arrive before the request is complete?** [Go tests, two proxy boundaries and 126 endpoint checks](../evidence/INTERIM.md) explain why a persistent client may still send a body after a 500.

**Which replies can change the protocol?** The [status and intent study](../evidence/SWITCHES.md) connects two public CVE records to two different compiled branches.

**Can two servers refuse exactly the same requests and still disagree?**
[The CONNECT experiment](../spec/TARGETS.md#when-a-refusal-proof-is-too-weak)
shows how a correct permission theorem missed a wrong status code.
Pages 29 and 30 of the walkthrough replay the two authority experiments.

**What if the payload is correct and its offsets are wrong?** The
[partial response experiment](../spec/DELIVERY.md) checks the compiled C#
call that authorizes output. Page 28 shows why receiving the last data
byte and completing the HTTP message are separate events.

**Can a bound hide an invalid range?** [Page 27](../walkthrough.html) lets
you switch between comparing positions before and after clipping. The
[range study](../spec/RANGES.md) follows one reversed pair from the grammar
to the resulting bytes and the client that receives them.

**When does 76 mean 1976?** Page 26 lets you cross the 50-year boundary
by one second. The [date experiment](../spec/VALIDATORS.md) links the observed
responses to the branch in the compiled C# year calculation.

**Why did 412 become 304?** In the [conditional request experiment](../spec/CONDITIONS.md)
one changed argument leaves two compiled lookups identical. Both builds
preserve the next response. Page 25 shows how checking the caller catches
the incorrect comparison.

**Can a 405 contradict itself?** [Two compiled lookups](../spec/METHODS.md)
connect the set of allowed methods to the actual header value. A rebuilt
server can make every correct routing decision and still advertise POST
while refusing it. The second proof catches that change. Page 24 of the
[walkthrough](../walkthrough.html) illustrates the experiment.

**From lookup tables to a caller.** [Four builds](../evidence/CALLER.md)
share the same verified lookup methods. Only one refuses the unsupported
upload before sending 100 Continue. Lean now checks the caller's arguments,
status branch and paths into that write.

**A proof boundary in practice.** The original .NET 8 adapter accepted
a signed length even though the compiled decimal arithmetic passed verification.
A [field-specific decoder](../comparison/kestrel/LengthEncoding.cs) now checks the digits before
numeric conversion. Kestrel 11 also rejects the sign by default. The [length study](../evidence/LENGTHS.md) shows the failing
case, the additional proof, live regressions and remaining assumptions.

[Production readiness by implementation](READINESS.md) tracks native client
and server work separately from [protocol specification coverage](COVERAGE.md).
