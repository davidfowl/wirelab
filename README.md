# HTTP/1.1 only

This research project builds HTTP/1.1 clients and servers from scratch in
[Blood](direct/blood), [native Rattle](rattle) and [C#](direct/csharp).
It asks which protocol mistakes a specification can rule out and how to
catch a specification that permits the wrong behavior. The implementations
are experimental. The proofs cover specific components and models.

Open [the 54-page walkthrough](walkthrough.html) locally in a browser.
Try removing the only legal read on page 52, or see why zero content can
still require five bytes of framing on page 53. The [journal](JOURNAL.md),
[coverage matrix](COVERAGE.md), [evidence guide](evidence/README.md)
and [release criteria](READINESS.md) document the limits of each claim.

## Run the C# server from a fresh clone

Install the .NET 11 SDK pinned in [global.json](global.json). From the
repository root, start the loopback server.

```sh
dotnet run --project direct/csharp -c Release -- serve
```

Use a second terminal to try an echo and an empty response.

```sh
curl --http1.1 -i --data-binary 'hello world' http://127.0.0.1:18094/echo
curl --http1.1 -i http://127.0.0.1:18094/status/205
```

Stop the listener with Ctrl+C. The [205 study](evidence/RESET.md) shows how
an implementation can get the content length right and still lose the
next response.

## Try all three servers

The complete research harness assumes a provisioned Linux workspace.
The [toolchain notes](#toolchains) list the versions. The SDKs, external
source checkouts, CVE archive, Bazel build outputs and workspace activation
script are excluded from Git. The C# quick start above runs independently.
The full verification suite and the multi-language demo need the toolchains
and paths in [env.sh](env.sh). Historical logs describe their own runs.

In this bootstrapped workspace, run `./demo.sh`. Use `./demo.sh --build`
to rebuild the native targets first. The [demo](demo.sh) starts each server
on loopback, checks GET and POST with curl, and sends HEAD and a binary
chunked upload from all three clients. It checks the response bodies and
stops the listeners. [Recorded exchanges](evidence/demo.log)

To keep one listener running in the foreground, choose one row. Stop with Ctrl+C.

| Implementation | Command | Address |
|---|---|---|
| .NET 11 C# | `./demo.sh serve csharp` | `127.0.0.1:18094` |
| Blood | `./demo.sh serve blood` | `127.0.0.1:18095` |
| Native Rattle | `./demo.sh serve rattle` | `127.0.0.1:18092` |

From a second shell with the C# listener running, try

```sh
curl --http1.1 -i http://127.0.0.1:18094/health
curl --http1.1 -i --data-binary 'hello world' http://127.0.0.1:18094/echo
```

The servers implement a fixed set of routes. They remain development
builds. See [release criteria](READINESS.md) for the outstanding work.

## Recent experiments

[What if a writer fails after receiving 100?](evidence/SOURCE-END.md)
The client must stop an incomplete upload even when a complete 200 arrives first.

[Why can a client read a refusal and still hang?](tla/README.md#what-happens-if-the-body-writer-cannot-finish) The seventh TLA+ model produces two deadlocks with the same peer messages. [Lean checks the observed decisions](lean/UploadHistory.lean) and the three clients replay both peer schedules.

[Walkthrough](walkthrough.html) pages 48 and 49 show [an unchanged gate calling the wrong helper](evidence/BLOOD-GRANT.md) and [how a receiver can lose the G of GET](evidence/STREAMING-REFUSAL.md#can-the-next-request-lose-its-first-byte).

[What if a server refuses an upload after granting it?](evidence/STREAMING-REFUSAL.md) All three clients now monitor for refusal while streaming. Lean proves a separate property about incomplete chunked messages with trailers.

[Walkthrough](walkthrough.html) pages 43–45 replay the [two-byte counterexample](tla/README.md#does-a-relay-preserve-the-body), a proxy grant racing a refusal, and [the trust boundary for compiled code](evidence/TRUST.md). Run `python evidence/check-study.py` to check the recorded traces and controls, or `python tla/check.py` to repeat the first five models.

[Can a verified method still send 101 fields?](evidence/REQUEST-FIELDS.md) The [single-request clients](direct/README.md#send-one-request) share a field budget. Page 47 compares a missing Rattle requirement with a C# caller passing the wrong argument. Both changed clients send 101 fields.

[Why could an upload stall with a complete 413 waiting?](evidence/DUPLEX.md) The sixth TLA+ model makes the scheduling failure explicit. Lean checks every exported edge of the corrected bounded graph and proves progress for arbitrary positive window sizes under the stated assumptions.

Page 46 lets you choose a byte cut and a connection schedule in the [five-listener EOF study](evidence/HEAD-EOF.md).

Page 40 pairs six upstream examples with their Lean theorems. Pages 41 and 42 explore field regrouping and [the reset that changed shutdown](spec/TEARDOWN.md). [How Lean compares Rattle contracts, Blood LLVM output and C# bytecode](evidence/BLOOD-IR.md) covers request framing across repeated field lines. Tokenization and socket behavior remain separate obligations.

[Research journal](JOURNAL.md) · [Trailer demo](spec/TRAILERS.md) · [Interactive walkthrough](walkthrough.html) · [Benchmark protocol](bench/README.md) · [Upgrade proof and controls](spec/HANDOFF.md#offers-and-selections)

**Implementation boundary.** [Direct TCP targets](direct/README.md) own HTTP behavior. Kestrel, HttpClient and the Blood HTTP package serve as comparison paths. See the [six-repository source study](evidence/EXPECT.md) and [test matrix](evidence/TESTS.md).

**Work in progress.** The target is a client and server in C#, Blood and
Rattle. No HTTP/2, HTTP/3 or automatic version negotiation. The test services
bind only to IPv4 loopback. Do not deploy these development builds.

**Can a proof survive a missing requirement?** Page 39 lets you [remove the rule for 103 Early Hints](evidence/EXPECT.md#does-the-contract-say-enough). See [five native Rattle decisions and their Lean comparisons](evidence/NATIVE.md).

**Which comparison prevents a late upload?** Pages 37 and 38 explore [quoted extensions](spec/EXTENSIONS.md) and [a native Rattle contract](evidence/EXPECT.md#native-upload-decision).

**All 26 bytes arrived. Is the request complete?** Page 36 lets you [cut the wire at each byte](spec/STREAMING.md#every-cut) and compare buffered and streaming responses.

**Which reply gets the last slot?** Page 35 shows [why the same failure code can hide a completed upload](evidence/EXPECT.md#the-last-slot).

**Can a 100 Continue require stopping?** [Page 34](walkthrough.html) replays [a defect in all three earlier clients](evidence/EXPECT.md#when-continue-means-stop). Page 33 shows why checking the exit code can miss [bytes already delivered](evidence/OUTSTANDING.md#before-the-client-reports-failure).

**What does a list of protocols authorize?** Page 31 shows why a
valid offer can be an invalid selection. The [Upgrade experiment](spec/HANDOFF.md#offers-and-selections)
changes a single call and checks whether Lean notices.

**How can a proof miss a deadlock?** [Lean checks for missing byte moves](evidence/AFTER-FINAL.md) after an early final. See the interactive demonstration on page 52.

**Can a final response arrive before the request is complete?** [Go tests, two proxy boundaries and 126 endpoint checks](evidence/INTERIM.md) explain why a persistent client may still send a body after a 500.

**Which replies can change the protocol?** The [status and intent study](evidence/SWITCHES.md) connects two public CVE records to two different compiled branches.

**Can two servers refuse exactly the same requests and still disagree?**
[The CONNECT experiment](spec/TARGETS.md#when-a-refusal-proof-is-too-weak)
shows how a correct permission theorem missed a wrong status code.
Pages 29 and 30 of the walkthrough replay the two authority experiments.

**What if the payload is correct and its offsets are wrong?** The
[partial response experiment](spec/DELIVERY.md) checks the compiled C#
call that authorizes output. Page 28 shows why receiving the last data
byte and completing the HTTP message are separate events.

**Can a bound hide an invalid range?** [Page 27](walkthrough.html) lets
you switch between comparing positions before and after clipping. The
[range study](spec/RANGES.md) follows one reversed pair from the grammar
to the resulting bytes and the client that receives them.

**When does 76 mean 1976?** Page 26 lets you cross the 50-year boundary
by one second. The [date experiment](spec/VALIDATORS.md) links the observed
responses to the branch in the compiled C# year calculation.

**Why did 412 become 304?** In the [conditional request experiment](spec/CONDITIONS.md)
one changed argument leaves two compiled lookups identical. Both builds
preserve the next response. Page 25 shows how checking the caller catches
the incorrect comparison.

**Can a 405 contradict itself?** [Two compiled lookups](spec/METHODS.md)
connect the set of allowed methods to the actual header value. A rebuilt
server can make every correct routing decision and still advertise POST
while refusing it. The second proof catches that change. Page 24 of the
[walkthrough](walkthrough.html) illustrates the experiment.

**From lookup tables to a caller.** [Four builds](evidence/CALLER.md)
share the same verified lookup methods. Only one refuses the unsupported
upload before sending 100 Continue. Lean now checks the caller's arguments,
status branch and paths into that write.

**A proof boundary in practice.** The original .NET 8 adapter accepted
a signed length even though the compiled decimal arithmetic passed verification.
A [field-specific decoder](kestrel/LengthEncoding.cs) now checks the digits before
numeric conversion. Kestrel 11 also rejects the sign by default. The [length study](evidence/LENGTHS.md) shows the failing
case, the additional proof, live regressions and remaining assumptions.

[Production readiness by implementation](READINESS.md) tracks native client
and server work separately from [protocol specification coverage](COVERAGE.md).

## Run the checks

In the provisioned workspace, run from /workspace/http11.

```sh
./verify.sh compat
```

This verifies Lean, generates the policy, checks the compiled C# table, builds
Kestrel and Blood, compiles the Rattle Rust dialect with rustc, runs the
loopback suite and checks the [restricted regression profile](PROFILE.md).
A compatibility pass does not count as a Rattle pass. Use `./verify.sh`
for the native gate. It requires the bootstrapped compiler and a successful
Bazel build with proofs enabled. The gate refuses to substitute rustc.

For individual services after a compatibility build, run one command per terminal.

```sh
source env.sh
dotnet kestrel/bin/Release/net11.0/Wire.dll
# or
blood-http/wire
# or, for Rust compatibility testing only
rattle/compat
```

Ports are 18090, 18091 and 18092 respectively. The live endpoints accept
GET/HEAD /health, POST /echo, GET /authority and OPTIONS *.
The authority endpoint reports the authority selected by the parser. The loopback
Kestrel configuration permits absolute-form to override Host per RFC 9112 §3.2.2.
The endpoint performs no forwarding or DNS lookup. It provides no host allowlist. Each executable accepts `probe PORT` as a
client. The test harness starts and stops its own instances. Stop manual
instances before running the harness.

## Code and trust boundary

- [Kestrel](kestrel/Program.cs) uses ASP.NET Core Http1 plus a 1.1 version check.
  The SocketsHttpHandler client requests exactly 1.1. [Blood](blood-http/main.blood)
  uses the locked Blood http package over cleartext loopback. The package includes
  other protocols, but these endpoints do not enable them.
- [Rattle](rattle/src/main.rs) uses the .rs dialect for sockets and .rt libraries for [four decisions](evidence/NATIVE.md).
  [Message parsing](rattle/src/message.rs) and [chunk extensions](rattle/src/extensions.rs)
  operate on bytes. Eight workers accept connections. The streaming route
  forwards bounded blocks. Other routes buffer bodies. Some errors close without an HTTP error response.
- [Lean authority](lean/Authority.lean) proves occurrence counting, routing precedence
  and properties of a separate origin key. [All three target parsers](spec/TARGETS.md)
  validate a subset of URI syntax. [Lean checks the C# selector](lean/AuthorityIL.lean)
  against the routing model for ordinary origin and absolute requests. The
  [IPvFuture proof](lean/LiteralIL.lean) checks the compiled lookup used
  inside brackets. [Port semantics](lean/Port.lean) distinguish an empty
  URI port from a CONNECT destination. The routing model assumes classified
  fields and parsed targets.
  [Test provenance](evidence/TESTS.md) distinguishes stack policy from RFC rules.
- [Lean policy](lean/Policy.lean) defines 48 combinations of role, transfer
  coding and length classification. [Generation](generate.py) writes tables
  for all three languages. The C# executable enumerates the table and the
  suite compares every result with Lean. Kestrel and Blood perform their own
  parsing first. A post-parse consistency check cannot recover discarded
  fields. Raw field classification, compiler output and runtime behavior
  remain outside these proofs.
- [Lean chunks](lean/Chunks.lean) proves a byte-level round trip for arbitrary
  lists of nonempty chunks and an arbitrary suffix with sufficient decoder
  fuel. It covers lowercase hexadecimal serialization, CRLF, the zero chunk
  and an empty trailer section. [TrailerBody](lean/TrailerBody.lean) extends
  the round trip to ordered normalized field pairs and proves backward
  compatibility. [ExtendedBody](lean/ExtendedBody.lean) adds validated extensions to the round trip.
  [Interop](interop.py) sends a Lean-generated binary fixture to each service.
- [Frame](lean/Frame.lean) proves segmentation, terminal stability and fixed
  body boundaries for the original limited grammar. [Regression](regression.py)
  compares Lean, Blood and Dafny/C# on that grammar. Those claims do not
  extend to the live services.

## Compiled C# check

Run `./verify-cil.sh` to build the release assembly, extract the actual
method bytes, table field token and cell values via .NET reflection, and
check [selectorCorrect](lean/Observed.lean) by kernel reduction. The proof
covers every declared input triple. The negative control changes the row
stride from 12 to 11 in a temporary copy and requires proof failure.

[Selector.lean](lean/Selector.lean) models just the emitted instructions
for this method. It requires the expected static field token, three integer
arguments, non-overflowing arithmetic, an in-range signed 32-bit element
load and a final return. Unsupported shapes fail the check. The proof trusts
the reflection export, enum layout checks, table snapshot and its continued
immutability, and the correspondence of the small semantics with .NET.
It does not use LeanCIL, verify arbitrary CIL or prove the JIT correct.

The same command checks three [C# quota methods](kestrel/Quota.cs) called
by Kestrel middleware. [Quota.lean](lean/Quota.lean) models unsigned comparison,
checked addition and the load and return instructions in the release assembly.
It proves the exact cutoff and that an admitted request can safely debit one
unit. It connects the extracted methods to [Cycle.dispatch](lean/Cycle.lean)
for arbitrary lists of requests. A separate build changes admission to allow
101 requests. Its own extracted bytes must fail the atLimit theorem.

The 100-request limit is local policy. A quota may permit reuse even when
other HTTP conditions forbid it. The proof assumes serialized calls and
correct retrieval and storage of the per-connection counter. It does not
cover middleware control flow, stream cancellation, socket close or the JIT.
[The live pipeline check](pipeline.py) observes the response prefix separately.

[Transfer coding evidence](evidence/CODINGS.md) connects a fifth compiled
method to an independent specification over ordered tokens. It includes
negative controls and observed differences between the servers.

Two more methods implement digit classification and checked decimal arithmetic.
Run `python evidence/length-demo.py` after sourcing `env.sh` to reproduce the
[before-and-after experiment](evidence/LENGTHS.md) on port 18090.

## Streaming

[The streaming contract](spec/STREAMING.md) covers delivery, failure and reuse.
POST /stream returns a chunked response while the request is still arriving.
All three main listeners handle both streamed and buffered routes on a single connection.
Run `python stream_checks.py` after building with all manual listeners stopped.

## Other tests

All three direct clients and servers support a private fixture/1 upgrade on
`/handoff` and CONNECT to the listener's own localhost authority.
[Handoff rules and proof boundaries](spec/HANDOFF.md) describe the policy.
Run `python handoff_checks.py` with the listeners stopped. After the switch the fixtures echo opaque bytes
locally. They never forward traffic or resume parsing HTTP.
[blood-tests.sh](blood-tests.sh) extracts the exact locked Blood dependency
from the local package cache and runs upstream HTTP/1.1 tests, including
two upgrade detach tests. These exercise the library separately from
the running Blood service.

## Toolchains

Both C# projects target `net11.0`. [global.json](global.json) pins the SDK.
[setup-dotnet.sh](setup-dotnet.sh) installs the verified Linux x64 archive
in the workspace. Run it once on a fresh workspace, then `source env.sh`.
The [11.0 release metadata](https://builds.dotnet.microsoft.com/dotnet/release-metadata/11.0/releases.json)
listed SDK 11.0.101 and ASP.NET Core 11.0.1 at the time of this build.
This uses the shipped runtime. The latest main-branch Kestrel tests are
source references, separate from runtime binaries.

See [env.sh](env.sh) for workspace-local paths. Versions used here are Lean
4.19.0, Blood 0.0.19 with Clang/LLD 19, .NET SDK 11.0.101, Dafny 4.11.0,
Rust 1.100.1 for compatibility, Bazel 9.3.1 and anthropics/rattle
3237c1496bb7566637d2bacf51c67d8c984d4e56 in /workspace/.tools/rattle.
The Rattle bootstrap uses its pinned nightly and musl target. Check
/workspace/scratch/bootstrap.log before running another bootstrap. Upstream's
bootstrap script deletes intermediate stage directories on restart.

See the [coverage matrix](COVERAGE.md) for remaining work.

## Present and audit the results

Open [When is a request finished?](walkthrough.html) locally. Use the arrow keys,
change the two reads in the budget illustration, or toggle the failed-drain
transition. The page is an offline illustration. Run the [evidence commands](evidence/README.md)
for the actual checks. See [upstream test sources](evidence/TESTS.md),
[the advisory ledger](evidence/CASES.md) and the [compatibility run](evidence/compat.log).

The standalone AnTT checker must be available at the Rattle build's
`build/cargo/release/antt` path even in compatibility mode. Its [event model](antt/src/Lib.antt)
does not depend on the native server. [Cycle](lean/Cycle.lean) models both
sides of a persistent exchange, [Writes](lean/Writes.lean) models application
writes and interruption, and [ChunkSafety](lean/ChunkSafety.lean) states
necessary success conditions. [Ingress](lean/Ingress.lean) models accounting and
drain errors. [Session](lean/Connection.lean) models pending requests.

The [cycle tests](cycle.py) drive 100 requests on a single connection and
check the final close. [Client fixtures](responses.py) reserve loopback port
18093 and run three write schedules. Each uses eight final responses across
three connections and separately checks four truncations per client.

[Three-actor TLA+ model, counterexamples and client replay](tla/README.md)
