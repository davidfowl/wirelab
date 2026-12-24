# HTTP/1.1

Three HTTP/1.1 libraries built from scratch over TCP. Each can serve [independent connections concurrently](spec/CONNECTIONS.md) and keeps requests on one connection in order. All three buffer incoming requests. All three can stream responses through [C# async writes](src/csharp/Http11#streaming-a-response), [Blood callbacks](src/blood#streaming-a-response) and [Rattle producers](src/rattle#streaming-a-response). All three expose [client connections](examples/client) for sequential buffered exchanges and [read replies during pending body writes](evidence/DUPLEX.md#public-client-connections). After CONNECT or Upgrade, [C#](examples/client#taking-ownership-of-a-stream), [Blood](examples/client#taking-ownership-in-blood) and [Rattle](examples/client#taking-ownership-in-rattle) transfer the stream and unread bytes to the application. The [.NET](src/csharp/Http11#accepting-a-protocol-switch) and [Rattle](src/rattle#accepting-a-protocol-switch) servers expose protocol callbacks. The fixtures also exercise pipelining and Blood server handoff.

[How we specify HTTP/1.1](spec) · [What the proofs establish](spec/PROOFS.md) · [CVE ledger](evidence/CASES.md) · [Production comparisons](comparison/boundary) · [CPU and memory](bench/LIBRARY.md) · [Open requirements](docs/COVERAGE.md)

**Research status** · [What counts as done and what blocks production](docs/READINESS.md)

## Test a new HTTP implementation

Use the [portable conformance kit](conformance) to check [48 framing decisions](conformance#check-a-framing-decision-before-opening-a-socket) or supply a small server or client adapter. Run the same wire cases, check the independent Lean contracts and replay the TLA+ models. The kit explains how to add a rule and how to show that a test or proof actually detects a broken decision.

```sh
python conformance/check.py --export http11-kit.zip
```

The [shutdown example](spec/SHUTDOWN.md) shows why a new server should expose application events alongside the bytes it sends. A queued request ran after stop even though the response and EOF looked correct. Follow the example from the host counter to a Lean theorem, a native Rattle contract and a bounded multi-actor model.

The [CONNECT experiment](spec/HANDOFF.md#what-did-841-handoff-tests-miss) shows how 841 passing tests missed one status code, how Lean caught it and how to rerun the expanded checks on your client.

For CI, [declare your adapter commands once](conformance#replay-a-project-in-ci). The JSON report gives separate totals for network tests, [controlled reads](conformance#control-the-last-read), [client handoffs](conformance#transfer-a-client-connection) and [server handoffs](conformance#transfer-a-server-connection). Missing profiles stay visible. The [19-byte example](spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error) shows why the distinction matters. Once the [project applications](conformance/project.json) are built, replay them from the repository root.

```sh
python conformance/suite.py conformance/project.json --require client \
    --require-all-for ".NET 11" --require-all-for Blood --require-all-for "Native Rattle" \
    --require-reads-for ".NET 11" --require-reads-for Blood --require-reads-for "Native Rattle" \
    --require-handoff-for ".NET 11" --require-handoff-for Blood --require-handoff-for "Native Rattle" \
    --require-server-handoff-for ".NET 11" --require-server-handoff-for "Native Rattle" > coverage.json
```

## Build an application

| Library | Handler | Run from the repository root |
| --- | --- | --- |
| [C# · .NET 11](src/csharp/Http11) | [Program.cs](examples/csharp/Program.cs) | `dotnet run --project examples/csharp -c Release` |
| [Blood](src/blood) | [main.blood](examples/blood/main.blood) | `(cd examples/blood && blood build -o hello && ./hello)` |
| [Rattle](src/rattle/src/lib.rs) | [hello.rs](src/rattle/examples/hello.rs) | `(cd src/rattle && bazel build :hello && bazel-bin/hello)` |

Run one example, then try `curl --http1.1 http://127.0.0.1:8080/`. Each handler receives a buffered request and returns or fills a response. The library owns framing and connection reuse.

[Example guide](examples) · [Stateful PUT and GET handlers](comparison/boundary#what-we-observed) · [Rust compatibility build](src/rattle/examples) · [Consumer tests](tests/library)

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

Use Bazel 9.3.1 and the [bootstrapped Rattle toolchain](docs/guide.md#toolchains). The [Bazel module](src/rattle/MODULE.bazel) expects the Rattle checkout at `../.tools/rattle` relative to this repository. The native build checks [eight component libraries](src/rattle).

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
