# Can the application keep its next GET after idle retirement?

[Issue #253](https://github.com/davidfowl/wirelab/issues/253) follows
[the paired busy-client runs](../qualification/README.md). The server
may have waited long enough under [local policy](../../../../spec/CONNECTIONS.md)
before a caller finishes consuming the previous reply. The
[.NET 11 application](../../../../examples/client/reuse/README.md)
handles a close already visible between GETs. It never replays a submission.

## Reproduce the decision

Build from the root. The socket tests use Linux loopback. Use separate
output paths for each run. When namespaces are unavailable, reserve the
ports exclusively as described in [CONTRIBUTING](../../../../CONTRIBUTING.md).
The driver uses the existing per-port locks.

```sh
source env.sh
dotnet build examples/client/reuse -c Release
dotnet build examples/csharp -c Release
(cd examples/blood && blood build -o hello)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
pkg=tests.server.admission.renew
python tools/netns.py python -B -m unittest "$pkg.test_session"
python tools/netns.py python -B -m "$pkg.run" ../scratch/renew.jsonl csharp blood rattle
python -B -m "$pkg.model"
```

[The driver](run.py) starts a fresh process per case. On .NET and Blood
it uses GET / on their public examples. On native Rattle it uses GET /200
on the public handler adapter, whose executable must match its verdict.
This adapter caps each connection at two requests. Both GETs fit.

1. Fill all but one slot with clients that each verified a GET and sent
   the first byte of a second. Offer the last slot to the application.
2. Wait for the application's first result to become readable. Leave
   that result in the pipe. Under pressure connect a waiter, require its
   verified reply in under a second and observe its close. Without a
   waiter, hold the result for 250 ms.
3. Consume and verify the application's first result. Request the same
   30 ms pause as the busy workload and offer its second GET. Verify
   every held reply after sending the remaining bytes.

With replacement disabled in a temporary copy, the existing library
must report an I/O failure under pressure. With replacement enabled,
require exactly one observed idle EOF and two opened connections.
Without pressure require zero idle EOFs and one connection. The server
and client library binaries stay unchanged across these runs.

The result records the waiter interval, the driver's pause after consuming
the first result and the time from offering the next path through client
exit. These include scheduling. The client has already parsed the reply
before the driver sees it. The check from first offer through waiter
completion is an upper bound on server idle time. It can catch some
early closes but cannot prove worker eligibility. SHA-256 values are
the server, caller, altered caller, client library and, for C#, server
library in that order.

## What a successful reply can hide

The [scripted peer](test_session.py) counts requests directly. It also
checks an explicit closing response, idle data, reset, no successor,
empty EOF after submission, truncated status and truncated body. A
temporary caller that resubmits after I/O failure produces one verified
response after **two** copies of the second GET arrived at the peer.
[Lean and TLC](MODEL.md) cover that counterexample and the remaining
race between sampling and sending.

The [earlier pre-send measurements](../before_send/README.md) include a
loss after a would-block observation. No result here can recover that
case reliably. The original whole-GET workload still fails on any lost
connection. A passing replacement experiment does not establish that
the same socket survived or explain unlogged failures.

## Which historical losses does this address?

[The three joined C# records](../busy_gap/results) order decisions before
send attempts. But the sends returned **before** the worker logged read
cancellation, by 8.980407, 36.407300 and 0.964880 ms respectively.
Server send shutdown came later still. There is no evidence of an EOF
the caller could have observed before those writes. The historical
[c5cd175](https://github.com/davidfowl/wirelab/commit/c5cd175) build
predates [the reader change](https://github.com/davidfowl/wirelab/commit/093d854).

[The race driver](race.py) checks those orders and exercises the current
reader at a controlled boundary. Run
`python tools/netns.py python -B -m tests.server.admission.renew.race`.
It uses the [#157 gate](../recheck/run.py) to wait for positive queue
evidence after cancellation. One eligible socket, one waiter, the
same application and two builds of the instrumented .NET server.

| Server | Bytes queued | Recovery read | Original replies | Waiter |
|---|---:|---:|---:|---|
| Current | 41 | 41 | 2 | verified |
| Skip the recovery read | 41 | 0 | 1 | verified |

No replacement was needed in the first row. The application reported a
failure in the second. The gate establishes a possible ordering. A
completed client write alone cannot establish the historical receive
queue contents. A GET arriving after the [last empty sample](../cancel_window/)
can still lose.

In [Blood launches 2 and 11](../blood_busy/README.md) workers recorded
retirement 68.901 and 114.715 ms before the next attempt. These are
candidates for application recovery **if** EOF had reached the client.
The logs cannot establish that condition. Three ordinary C# and one
ordinary Blood launch lack worker events. Retain all nine failures.

## Native server results

[The captures](results.jsonl) use the source tree at 8270520. Build
identities are in each row. The same .NET 11 caller used all three
servers. Local Linux denied network namespaces, so the runs used the
per-port locks. Times below are single observations from the replacement
case, in milliseconds. They are not a performance comparison.

| Server | Plain reuse under pressure | Application pause | Waiter | With replacement | Without pressure |
|---|---|---:|---:|---|---|
| .NET 11 | Failed | 30.162 | 159.248 | Verified on socket 2 | Verified on socket 1 |
| Blood | Failed | 33.448 | 84.420 | Verified on socket 2 | Verified on socket 1 |
| Native Rattle | Failed | 30.146 | 114.452 | Verified on socket 2 | Verified on socket 1 |

At ada75c4 reviewer `native` reproduced the .NET and Blood cases in a
second checkout. At ec87cfd reviewer `review139` reproduced the gated
41-byte recovery and its failure when disabled. The gate requires a
positive read, so a shorter first read can also pass. Rattle's first
example build at 8fbdc5b failed on a partial move of a projected request.
After [#251](https://github.com/davidfowl/wirelab/issues/251), the
standalone example and the handler both matched their native verdicts.
The standalone example also passed the three return cases with GET /.
