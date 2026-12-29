# WireLab

This is a science project. How far can we get toward a bug-free HTTP/1.1 server if we write down the rules, prove what we can and deliberately break the code to see what we missed?

We're building HTTP/1.1 servers from scratch over TCP in **C# (.NET 11), Blood, Rattle and [C17](src/c)**. C#, Blood and Rattle also have clients. They share a [specification](spec) and a [conformance suite](conformance). Each library handles framing, connection reuse and request ordering. Applications supply the handlers.

**Strict on purpose.** Our servers reject chunk extensions in requests, folded fields and bare line feeds. Our clients [read chunk extensions in replies](spec/EXTENSIONS.md). [What we refuse, and why](spec/NOT-SUPPORTED.md).

**Experimental.** The [production readiness checklist](docs/READINESS.md) and [issue tracker](https://github.com/davidfowl/wirelab/issues/1) show what's still open.

This project isn’t accepting contributions.

## Build an application

Choose one row and run it from the repository root. C# needs the [pinned .NET SDK](global.json). See [toolchain setup](docs/guide.md#toolchains) for Blood and native Rattle. C needs Linux, a C17 compiler, libc with pthreads, and `ar`.

| Library | Handler | Run from the repository root |
| --- | --- | --- |
| [C# · .NET 11](src/csharp/Http11) | [Program.cs](examples/csharp/Program.cs) | `dotnet run --project examples/csharp -c Release` |
| [Blood](src/blood) | [main.blood](examples/blood/main.blood) | `(cd examples/blood && blood build -o hello && ./hello)` |
| [Rattle](src/rattle) | [hello.rs](src/rattle/examples/hello.rs) | `(cd src/rattle && bazel build :hello && bazel-bin/hello)` |
| [C17 · Linux](src/c) | [echo.c](src/c/handlers/echo.c) · [example.c](src/c/app/example.c) | `src/c/build.sh app && src/c/bin/example 8080` |

In another terminal, get `Hello World!` and then echo the bytes `hello`.

```sh
curl --http1.1 http://127.0.0.1:8080/
curl --http1.1 --data-binary 'hello' http://127.0.0.1:8080/echo
```

The [C17 server](src/c/README.md#run-the-linux-listener) uses epoll and builds as `libwirelab.a`. Its [reader proofs and socket tests](src/c/README.md#current-evidence) have passed. The [port is complete](https://github.com/davidfowl/wirelab/issues/333). [Production qualification remains open](docs/READINESS.md#production-exit-criteria).

Next, try a [task board or live job monitor](examples/apps), [stream a response](examples/live) or [send requests from any of the three clients](examples/client). The [library tests](tests/library#client-and-server-pairs) exercise all nine pairings among C#, Blood and Rattle.

## How can a proof pass when the client is wrong?

A client sends `HEAD` followed by `GET`. The server sends `103 Early Hints`, then `200 OK` with `Content-Length: 5`. Which request owns the 200?

| Event | Correct queue | Queue if 103 completes a request |
| --- | --- | --- |
| Both requests sent | HEAD, GET | HEAD, GET |
| 103 Early Hints | HEAD, GET | GET |
| 200 OK headers | GET remains. HEAD has no response body. | The client expects five bytes for GET. |

The broken client can read the first five bytes of the next status line as a body. Yet it still accounts for every request. We proved that weaker property even after introducing the mistake.

Our original specification left out a rule from [RFC 9112 §9.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.2). **Early Hints must leave the same request at the front of the queue.** [See the counterexample](evidence/OUTSTANDING.md), the [independent Lean model](lean/Outstanding.lean) and [what the proofs cover](spec/PROOFS.md).

## What does a waiting request promise?

The RFCs say what the bytes mean. They leave to the server what happens while something waits: who gives up a place when the listener is full, how long a slow body may take, what a client is owed at shutdown or after a crash. **[Vigil](vigil) is a small language we wrote for those rules.** Its only way to block is a `wait`, and the compiler refuses one that leaves out any of five answers.

```
wait rest_of_head
  owner  listener                  -- who owns it
  holds  place                     -- what it holds while it waits
  on recv up[id] as rest           -- which events can advance it
  within head_budget               -- when one of them must happen
    mark head_timeout(id)          -- what follows if none does
    break
```

Vigil explores every schedule within a scenario’s bounds unless the scenario uses `sample`, which runs a fixed set of seeds. Each deliberate mistake must fail its check. HTTP, threads and crashes are [modules written in Vigil](vigil/std), not part of the language. The servers are still written in C#, Blood, Rattle and C. The scenario holds the harder logic once, for all of them. [Write your first one in five steps](vigil/docs/tutorial.md#how-do-i-write-my-first-scenario), or see [which of ours are checked against a build](spec/vigil/README.md#how-do-we-use-it-in-wirelab).

## Explore the protocol fixtures

The [demo](docs/guide.md#run-the-three-server-demo) uses fixed routes so the same requests work across languages. To write your own routes, start with the [handlers](examples) above.

| Implementation | Server | Client | Message parsing |
| --- | --- | --- | --- |
| [C# · .NET 11](src/csharp) | [FixtureApplication.cs](src/csharp/FixtureApplication.cs) | [RequestOnce.cs](src/csharp/RequestOnce.cs) | [Wire.cs](src/csharp/Wire.cs) · [Response.cs](src/csharp/Response.cs) |
| [Blood](src/blood) | [fixture.blood](src/blood/fixture.blood) | [request_once.blood](src/blood/request_once.blood) | [request.blood](src/blood/request.blood) · [head.blood](src/blood/head.blood) |
| [Rattle](src/rattle) | [main.rs](src/rattle/src/main.rs) | [client.rs](src/rattle/src/client.rs) | [message.rs](src/rattle/src/message.rs) |
| [C17 · Linux](src/c) | [test_listener.c](src/c/fixtures/test_listener.c) | Server only | [framing.c](src/c/core/framing.c) · [body.c](src/c/core/body.c) |

[Follow a request through the code](src) · [Run the three-server demo](docs/guide.md#run-the-three-server-demo) · [Run the C server](src/c/README.md#run-the-linux-listener) · [Browse comparison projects](comparison)

[Build a single fixture](docs/guide.md#run-a-protocol-fixture) · [Fetch the reference servers](comparison/README.md#production-server-sources)

## Reproduce the research

| Question | Start here |
| --- | --- |
| What does the RFC require? Where did we make a choice? | [Protocol decisions](spec) · [RFC audit](evidence/RFC9112.md) · [Coverage](docs/COVERAGE.md) · [Experiments](docs/experiments.md) |
| What do the tools check? | [Rattle contracts](evidence/NATIVE.md) · [Lean proofs](lean) · [TLA+ models](tla) · [Vigil scenarios](vigil) · [Trust assumptions](evidence/TRUST.md) |
| What did existing servers teach us? | [Pinned sources](comparison/README.md#production-server-sources) · [1,639 replay cases](comparison/replay/RESULTS.md) · [Architecture](docs/ARCHITECTURE.md) |
| How do the implementations perform? | [CPU and memory](bench/LIBRARY.md) · [Throughput](bench/scale/) · [Sustained traffic](bench/soak/) · [Benchmark history](bench/history/RESULTS.md) |
| Can another server run the same tests? | [Portable conformance kit](conformance) · [Adapter setup for CI](conformance#replay-a-project-in-ci) |
| How did the project evolve? | [Research journal](docs/JOURNAL.md) · [Interactive walkthrough](walkthrough.html) (open locally) |

## Which CVEs do we track?

<!-- cve-summary -->
The [index](evidence/case-index.json) tracks **24 CVEs**. 22 link to a Lean property, a regression and a negative control. 11 link to a native Rattle component proof and 7 to a TLA+ model. These groups overlap. **0 have an end-to-end prevention proof.**
<!-- /cve-summary -->

[Case ledger](evidence/CASES.md) · [Tests and proofs by CVE](evidence/CVE-TESTS.md) · [Third-party notices](THIRD-PARTY-NOTICES.md)
