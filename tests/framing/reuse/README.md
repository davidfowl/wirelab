# Does a server answer each request on a reused connection as itself?

[reuse.vigil](../../../vigil/models/reuse.vigil) puts three requests on one connection. Between them a server must keep the bytes it read past the end of a request and forget what it worked out for that request. [run.py](run.py) walks the steps that [`vigil plans`](../../../vigil/docs/builds.md#can-a-driver-be-told-what-to-do-step-by-step) writes for the four schedules, so nothing is retyped here. It writes to a small server on the public API of each library where a step says so and reads a reply where one is due. Each reply repeats the target and the authority its handler saw.

| Schedule | What changes | The mistake it is for |
| --- | --- | --- |
| Three identical GETs | Nothing | None. Every mistake passes it. |
| `/a`, `/b`, `/a` | The target | The route of the first request is reused |
| Host `x`, `y`, `x` | The authority | Host is read once and remembered |
| The first two requests in one write | Where a write ends | Bytes read past a request are dropped |

| Mark | When the driver writes it |
| --- | --- |
| `wrote(1, t, h, t2, h2)` | It wrote one request, or two at once |
| `reply(1, n)` | Reply n repeated the target and the authority of request n |
| `mismatched(1, n)` | Reply n repeated something else |
| `unanswered(1, n)` | No whole reply came within the scenario's 2 s |

```sh
dotnet build tests/framing/reuse/csharp -c Release
(cd tests/framing/reuse/blood && blood build -o reuse)
tests/framing/reuse/c17/build.sh
python3 -m tests.framing.reuse.run spec/vigil/traces/reuse.trace
vigil/bin/vigil judge vigil/models/reuse.vigil spec/vigil/traces/reuse.trace --unit ns
```

## What the recorded runs show

[The trace](../../../spec/vigil/traces/reuse.trace) was recorded on 707e3206 with the driver that walks plans, on Linux 6.18, x86-64, with .NET SDK 11.0.101, Blood 0.0.19 and cc 13.3.0.

| | C# | Blood | C17 |
| --- | --- | --- | --- |
| Three identical GETs | Holds | Holds | Holds |
| `/a`, `/b`, `/a` | Holds | Holds | Holds |
| Host `x`, `y`, `x` | Holds | Holds | Holds |
| Two requests in one write | Holds | Holds | Holds |

[control.py](control.py) is a server with one of the scenario's three mistakes. Each passes the identical GETs and is refused on one schedule, the one the model names for it.

| Control | Refused on | Properties broken |
| --- | --- | --- |
| Reuses the first route | `/a`, `/b`, `/a` | `no_reply_to_another_request`, `three_replies` |
| Remembers the first Host | Host `x`, `y`, `x` | `no_reply_to_another_request`, `three_replies` |
| Drops what it read ahead | Two requests in one write | `none_unanswered`, `three_replies` |

In the model an assertion ends a failing run, so `vigil mutants` names one property where a recorded run names two.

## What this does not show

- One run of each schedule on one machine. Rattle was not run: its server needs the native build.
- The controls are a Python server, not altered builds of our libraries.
- Two requests sent in one write need not arrive in one read. The driver cannot see how the server read them.
- The requests are GETs with no body. [The framing cuts](../marks/README.md) cover bodies.
