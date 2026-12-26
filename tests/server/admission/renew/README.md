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
