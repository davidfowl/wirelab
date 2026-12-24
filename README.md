# HTTP/1.1

Can a proof pass while an HTTP client gives a response to the wrong request?

We built HTTP/1.1 clients and servers from scratch in [Blood](direct/blood), [Rattle](rattle) and [C#](direct/csharp) to study what formal verification can catch.

In [one experiment](evidence/OUTSTANDING.md), a client sends `HEAD` followed by `GET`. We changed the model so that `103 Early Hints` finishes the first request. The proof that every request was accounted for still passed. But the client now assigned the final response to `GET` and could read the next status line as body bytes.

The missing rule was simple. **An interim response must leave the same request at the front of the queue.** Adding that rule caught the mistake.

[More experiments](docs/experiments.md) · [Verification coverage](docs/COVERAGE.md) · [Interactive walkthrough](walkthrough.html) (open locally)

## Run the C# server

With the [.NET 11 SDK](global.json) installed, run this from the repository root.

```sh
dotnet run --project direct/csharp -c Release -- serve
```

In another terminal, send a request to the loopback listener.

```sh
curl --http1.1 --data-binary 'hello world' http://127.0.0.1:18094/echo
```

The server echoes `hello world`. Press Ctrl+C to stop it. The [build and verification guide](docs/guide.md) covers all three implementations and the research toolchains.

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
