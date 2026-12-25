# HTTP/1.1

Three HTTP/1.1 libraries built from scratch over TCP share one [specification](spec), [proof obligations](spec/PROOFS.md) and [conformance kit](conformance). The servers handle [independent connections concurrently](spec/CONNECTIONS.md), preserve request order on each connection and buffer incoming requests by default. All three can [stream a request into the handler](spec/REQUEST-END.md). The [public clients](examples/client) support [bounded request pipelines](spec/CLIENT-PIPELINE.md), [stream or buffer uploads](spec/UPLOAD-SOURCE.md), [stream or buffer replies](examples/client#download-into-a-destination) and [read replies during pending body writes](evidence/DUPLEX.md#public-client-connections). The direct fixtures also exercise serial retry.

| Library | Read a request | Stream a response | Accept CONNECT or Upgrade | Take over the stream as a client |
|---|---|---|---|---|
| [C# · .NET 11](src/csharp/Http11) | [Async reads](src/csharp/Http11#reading-a-request-as-it-arrives) | [Async writes](src/csharp/Http11#streaming-a-response) | [Server callback](src/csharp/Http11#accepting-a-protocol-switch) | [Stream and unread bytes](examples/client#taking-ownership-of-a-stream) |
| [Blood](src/blood) | [Read callback](src/blood#reading-a-request-as-it-arrives) | [Callbacks](src/blood#streaming-a-response) | [Server callback](src/blood#accepting-a-protocol-switch) | [Descriptor and unread bytes](examples/client#taking-ownership-in-blood) |
| [Native Rattle](src/rattle) | [Borrowed reader](src/rattle#reading-a-request-as-it-arrives) | [Producers](src/rattle#streaming-a-response) | [Server callback](src/rattle#accepting-a-protocol-switch) | [Stream and unread bytes](examples/client#taking-ownership-in-rattle) |

[How we specify HTTP/1.1](spec) · [What the proofs establish](spec/PROOFS.md) · [CVE ledger](evidence/CASES.md) · [Production comparisons](comparison/boundary) · [Http11Probe and HTTP Arena](comparison/VALIDATION.md) · [CPU and memory](bench/LIBRARY.md) · [Open requirements](docs/COVERAGE.md)

**Research status** · [Which features do other HTTP/1.1 stacks expose?](comparison/PARITY.md) · [Production exit criteria](docs/READINESS.md#production-exit-criteria) · [Live release tracker #1](https://github.com/davidfowl/http11/issues/1)

## Test a new HTTP implementation

Use the [portable conformance kit](conformance) to check [48 framing decisions](conformance#check-a-framing-decision-before-opening-a-socket) or supply a small server or client adapter. Run the same wire cases, check the independent Lean contracts and replay the TLA+ models. The kit explains how to add a rule and how to show that a test or proof actually detects a broken decision.

```sh
python conformance/check.py --export http11-kit.zip
```

Start with one decision. Write down the expected outcome before running the library. Change one input or remove one check and record which proof or test catches the difference.

| Question | Observation to expose | Worked example |
|---|---|---|
| Can a broken caller pass every test? | Change the close flag at one layer, then at two. | [Which check actually stopped the switch?](spec/CONNECT.md#where-can-a-wrong-decision-hide) |
| Which address goes in Host on CONNECT? | Give the proxy and destination different addresses. | [The bug 3,805 schedules missed](spec/CONNECT.md) |
| Can the server reuse a connection after a handler reads just one byte? | Withhold the rest until the response arrives. | [Drain or close](spec/REQUEST-END.md) |
| Can identical uploads leave different source bytes? | Record the source cursor on overflow. | [Who consumed the fourth byte?](spec/UPLOAD-SOURCE.md) |
| Can two failed downloads leave different files? | Check the prefix written before rejection. | [Five bytes the final status missed](spec/DOWNLOAD.md) |
| Can moving Connection change the outcome? | Record whether the new protocol takes ownership in each field order. | [The state a different field can erase](spec/HANDOFF.md#does-the-order-of-connection-and-upgrade-matter) |
| Can joining two field lines change the outcome? | Count empty list members across the whole head. | [How a seven-byte change passed 3,363 handoff tests](spec/HANDOFF.md#can-a-line-break-change-the-decision) |
| Can the server switch protocols? | Count the callbacks and record how many bytes were flushed before the first callback. | [Two GET requests that differ by one field](spec/HANDOFF.md#can-a-server-select-an-unoffered-protocol) |
| Can a valid 101 and a clean exit hide lost bytes? | Let a proxy see FIN while the origin is still replying. | [Go and nginx after Upgrade](spec/UPGRADE-RELAY.md) |
| What if the last byte arrives exactly at the deadline? | Change one comparison. All 874 ordinary cases still pass. | [The clock test that caught it](spec/SWITCH-FAILURE.md) |
| Can a failed close erase a response? | Make the transport throw while retiring a completed 204. | [Which error should the caller see?](spec/RETIREMENT.md) |
| Can a timed-out request still arrive? | Sample the old socket after a fresh GET arrives, then drain it. | [One complete request became two](spec/DELAYED-DELIVERY.md) |
| Did a failed switch write anything? | Check the outbound bytes after a completed pipeline. | [What 160 passing tests missed](spec/CLIENT-PIPELINE.md#what-did-160-passing-tests-miss) |
| Does the client recognize every successful CONNECT? | Record the status and which reader receives the next byte. | [How 841 passing tests missed status 299](spec/HANDOFF.md#what-did-841-handoff-tests-miss) |
| Did queued work run after shutdown? | Count handler calls even when the response and EOF look correct. | [From a host counter to Lean, Rattle and TLA+](spec/SHUTDOWN.md) |

For CI, [declare your adapter commands once](conformance#replay-a-project-in-ci). The JSON report gives separate totals for network tests, [client pipelines](conformance#pipeline-requests-on-one-connection), [partial writes](conformance#stop-a-pipeline-write), [blocked TCP writes](conformance#exercise-a-blocked-tcp-write), [failed switches](conformance#fail-a-client-switch), [switches after a pipeline](conformance#switch-after-a-pipeline), [server request reads](conformance#stream-a-request-into-a-handler), [upload sources](conformance#how-far-can-a-client-read-from-an-upload), [downloads](conformance#stream-a-reply), [controlled reads](conformance#control-the-last-read), [client handoffs](conformance#transfer-a-client-connection) and [server handoffs](conformance#transfer-a-server-connection). Missing profiles stay visible. The [19-byte example](spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error) shows why the distinction matters. Once the [project applications](conformance/project.json) are built, replay them from the repository root.

```sh
python conformance/suite.py conformance/project.json --require client \
    --require-all-for ".NET 11" --require-all-for Blood --require-all-for "Native Rattle" \
    --require-pipeline-for ".NET 11" --require-pipeline-for Blood --require-pipeline-for "Native Rattle" \
    --require-pipeline-write-for ".NET 11" --require-pipeline-write-for Blood --require-pipeline-write-for "Native Rattle" \
    --require-switch-failure-for ".NET 11" --require-switch-failure-for Blood --require-switch-failure-for "Native Rattle" \
    --require-pipeline-pressure-for ".NET 11" --require-pipeline-pressure-for Blood --require-pipeline-pressure-for "Native Rattle" \
    --require-pipeline-handoff-for ".NET 11" --require-pipeline-handoff-for Blood --require-pipeline-handoff-for "Native Rattle" \
    --require-request-body-for ".NET 11" --require-request-body-for Blood --require-request-body-for "Native Rattle" \
    --require-source-for ".NET 11" --require-source-for Blood --require-source-for "Native Rattle" \
    --require-download-for ".NET 11" --require-download-for Blood --require-download-for "Native Rattle" \
    --require-reads-for ".NET 11" --require-reads-for Blood --require-reads-for "Native Rattle" \
    --require-handoff-for ".NET 11" --require-handoff-for Blood --require-handoff-for "Native Rattle" \
    --require-server-handoff-for ".NET 11" --require-server-handoff-for Blood --require-server-handoff-for "Native Rattle" > coverage.json
```

## Build an application

| Library | Handler | Run from the repository root |
| --- | --- | --- |
| [C# · .NET 11](src/csharp/Http11) | [Program.cs](examples/csharp/Program.cs) | `dotnet run --project examples/csharp -c Release` |
| [Blood](src/blood) | [main.blood](examples/blood/main.blood) | `(cd examples/blood && blood build -o hello && ./hello)` |
| [Rattle](src/rattle/src/lib.rs) | [hello.rs](src/rattle/examples/hello.rs) | `(cd src/rattle && bazel build :hello && bazel-bin/hello)` |

Run one example, then try `curl --http1.1 http://127.0.0.1:8080/`. Each handler receives a buffered request and returns or fills a response. The library owns framing and connection reuse.

[How each server is built](docs/ARCHITECTURE.md) · [Example guide](examples) · [Stateful PUT and GET handlers](comparison/boundary#what-we-observed) · [Rust compatibility build](src/rattle/examples) · [Consumer tests](tests/library)

## Send a request

Connect to any example above. The [client guide](examples/client) covers typed requests and responses, ownership, limits and [waiting for 100 Continue](examples/client#waiting-for-100-continue).

| Public connection | Run a GET followed by a HEAD |
| --- | --- |
| [C#](src/csharp/ClientConnection.cs) | `dotnet run --project examples/client/csharp -c Release -- 8080 paths GET / HEAD /` |
| [Blood](src/blood/connection.blood) | `(cd examples/client/blood && blood build -o client && ./client 8080 paths GET / HEAD /)` |
| [Rattle](src/rattle/src/connection.rs) | `(cd src/rattle && bazel build :client_example && bazel-bin/client_example 8080 paths GET / HEAD /)` |

[All nine pairings](tests/library#client-and-server-pairs) · [When can the client send again?](spec/CONNECTIONS.md#when-can-a-client-send-again) · [Check another client](conformance#client-library-adapter)

## Explore the protocol fixtures

| Implementation | Server | Client | Message parsing |
| --- | --- | --- | --- |
| [C# · .NET 11](src/csharp) | [FixtureApplication.cs](src/csharp/FixtureApplication.cs) | [RequestOnce.cs](src/csharp/RequestOnce.cs) | [Wire.cs](src/csharp/Wire.cs) · [Response.cs](src/csharp/Response.cs) |
| [Blood](src/blood) | [fixture.blood](src/blood/fixture.blood) | [request_once.blood](src/blood/request_once.blood) | [request.blood](src/blood/request.blood) · [head.blood](src/blood/head.blood) |
| [Rattle](src/rattle) | [main.rs](src/rattle/src/main.rs) | [client.rs](src/rattle/src/client.rs) | [message.rs](src/rattle/src/message.rs) |

[Follow a request through the code](src) · [Run all three servers](docs/guide.md) · [Browse comparison projects](comparison)

[Upstream source submodules](comparison/sources) pin Kestrel, nginx, Go, Node, [Caddy](evidence/CADDY.md) and five related repositories. They are optional for builds. See [how to fetch one server or audit every pin](comparison/README.md#production-server-sources).

## Run a protocol fixture

Choose a build below and run it from the repository root. In a second terminal, use the matching port to send a request. Stop the server with Ctrl+C.

### C# · port 18094

Install the [pinned .NET 11 SDK](global.json).

```sh
dotnet run --project src/csharp -c Release -- serve
```

### Blood · port 18095

Use [Blood](https://github.com/anomalyco/blood) 0.0.19 with Clang and LLD 19 on Linux.

```sh
(cd src/blood && blood build -o wire) && src/blood/wire serve
```

### Native Rattle · port 18092

Use Bazel 9.3.1 and the [bootstrapped Rattle toolchain](docs/guide.md#toolchains). The [Bazel module](src/rattle/MODULE.bazel) expects the Rattle checkout at `../.tools/rattle` relative to this repository. The native build checks [nine component libraries](src/rattle).

```sh
(cd src/rattle && bazel build :wire) && src/rattle/bazel-bin/wire
```

### Rust compatibility build · port 18092

Use a Rust compiler with edition 2024 support. This builds the same [Rattle server sources](src/rattle/src) with fallback modules and skips native proof checks. Both builds listen on the same port, so run one at a time.

```sh
rustc --edition=2024 -O -A dead_code src/rattle/src/main.rs -o src/rattle/compat && src/rattle/compat
```

### Send a request

Set `PORT` to the port above. Each server echoes `hello world`.

```sh
PORT=18092
curl --http1.1 --data-binary 'hello world' "http://127.0.0.1:$PORT/echo"
```

To exercise all three native implementations together, see the [demo and verification guide](docs/guide.md).

## Can a proof pass while a client assigns a response to the wrong request?

In [one experiment](evidence/OUTSTANDING.md), a client sends `HEAD` followed by `GET`. We changed the model so that `103 Early Hints` finishes the first request. The proof that every request was accounted for still passed. But the client now assigned the final response to `GET` and could read the next status line as body bytes.

The missing rule was simple. **An interim response must leave the same request at the front of the queue.** Adding that rule caught the mistake.

[More experiments](docs/experiments.md) · [Verification coverage](docs/COVERAGE.md) · [Interactive walkthrough](walkthrough.html) (open locally)

## How the pieces fit together

| Question | Where to look |
| --- | --- |
| What does HTTP/1.1 require, and where do we choose a stricter policy? | [Protocol notes](spec) · [Coverage matrix](docs/COVERAGE.md) |
| What can we prove about the code we run? | [Rattle contracts](evidence/NATIVE.md) · [Lean proofs](lean) · [Compiled code](evidence/BLOOD-IR.md) |
| What happens when a client, proxy and server disagree? | [TLA+ models](tla) · [Wire tests](tests) |
| What have we learned from existing servers? | [Historical cases](evidence/CASES.md) · [Findings by topic](docs) · [Research journal](docs/JOURNAL.md) |

## Which CVEs do we track?

<!-- cve-summary -->
The [index](evidence/case-index.json) tracks **24 CVEs**. 22 link to a Lean property, a regression and a negative control. 11 link to a native Rattle component proof and 7 to a TLA+ model. These groups overlap. **0 have an end-to-end prevention proof.**
<!-- /cve-summary -->

[Find a test or proof by CVE](evidence/CVE-TESTS.md) · [Track missing evidence on GitHub](https://github.com/davidfowl/http11/issues/7)

The [case ledger](evidence/CASES.md) links advisories to RFC requirements, our decisions and unresolved questions. The [screening protocol](evidence#screening-protocol) explains how we select candidates. A match in the archive alone says nothing about whether our servers are affected.

## Status

The clients and servers run on loopback. The proofs cover selected decisions and models. End-to-end correctness, production readiness and comparative performance remain open.

[Release criteria](docs/READINESS.md) · [Trust assumptions](evidence/TRUST.md) · [Reproduce the evidence](evidence)
