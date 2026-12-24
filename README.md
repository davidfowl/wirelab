# HTTP/1.1

Three HTTP/1.1 servers and clients built from scratch over TCP. Each implementation parses the wire format, streams bodies and decides when a connection can carry another request.

| Implementation | Server | Client | Message parsing |
| --- | --- | --- | --- |
| [C# · .NET 11](src/csharp) | [Server.cs](src/csharp/Server.cs) | [RequestOnce.cs](src/csharp/RequestOnce.cs) | [Wire.cs](src/csharp/Wire.cs) · [Response.cs](src/csharp/Response.cs) |
| [Blood](src/blood) | [server.blood](src/blood/server.blood) | [request_once.blood](src/blood/request_once.blood) | [request.blood](src/blood/request.blood) · [head.blood](src/blood/head.blood) |
| [Rattle](src/rattle) | [main.rs](src/rattle/src/main.rs#L163) | [client.rs](src/rattle/src/client.rs) | [message.rs](src/rattle/src/message.rs) |

[Follow a request through the code](src) · [Run all three servers](docs/guide.md) · [Browse comparison projects](comparison)

## Run the C# server

With the [.NET 11 SDK](global.json) installed, run this from the repository root.

```sh
dotnet run --project src/csharp -c Release -- serve
```

In another terminal, send a request to the loopback listener.

```sh
curl --http1.1 --data-binary 'hello world' http://127.0.0.1:18094/echo
```

The server echoes `hello world`. Press Ctrl+C to stop it. The [build and verification guide](docs/guide.md) covers all three implementations and the research toolchains.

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
| What have we learned from existing servers? | [Historical cases](evidence/CASES.md) · [Research journal](docs/JOURNAL.md) |

## Status

The clients and servers run on loopback. The proofs cover selected decisions and models. End-to-end correctness, production readiness and comparative performance remain open.

[Release criteria](docs/READINESS.md) · [Trust assumptions](evidence/TRUST.md) · [Reproduce the evidence](evidence)
