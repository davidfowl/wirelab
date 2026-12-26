# When can a late GET use a fresh connection?

After a complete reply, a full server may retire the socket before the
application is scheduled again. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits this race. The [busy-client traces](../../../tests/server/admission/qualification)
recorded five losses with retirement before the next send attempt. They
do not show when EOF became visible to that caller.

## Rule before implementation

The application owns a single, serial, loopback TCP session. There is no
outstanding request at the reuse decision. Submit each bodyless GET to
[ClientConnection](../../../src/csharp/ClientConnection.cs) at most once.

* With a reusable socket and no readable input, offer the GET on it.
* With an orderly EOF already visible, discard the old connection and
  open one fresh connection to the same endpoint before submitting.
  An explicitly closing final also ends reuse.
* Unexpected idle data, an ambiguous terminal state, transport failure
  or cancellation ends the session. Never reinterpret an exception from
  SendAsync as permission to repeat a request. A failed submission may
  already have reached the handler, even if no response arrived.

Keep the server's admission rules, the original busy-client verdicts and
the public clients' ownership rules unchanged. A new socket can restore
application progress while the original same-socket check still fails.

## Run the example

Start a [standalone server](../../README.md) on port 8080. From the
repository root, run the following in another shell.

```sh
source env.sh
dotnet build examples/client/reuse -c Release
printf '/\n/\n' | dotnet examples/client/reuse/bin/Release/net11.0/Reuse.dll 8080
```

Each input line is one path. Each output line gives the cumulative TCP
connection count, cumulative observed idle EOF count, response status and
Base64 body. The normal two lines on a quiet server are identical.

```text
1 0 200 SGVsbG8gV29ybGQh
1 0 200 SGVsbG8gV29ybGQh
```

A second line beginning with `2 1` means the caller found EOF before
submission. If any previous
`Connection` field had exactly the value `close` (case-insensitive), the
next success instead shows `2 0`. A comma list such as `more, close`
does not qualify for that shortcut. It fails on further use after other terminal
replies, including an ambiguous buffered suffix. A verified response
is still returned if retiring its connection failed.

[GetSession](GetSession.cs) is for one serial caller with one fixed
loopback endpoint. It adds a readiness check on reuse. A readable socket
can signal EOF, data or an error. Only a successful one-byte peek that
returns zero qualifies as idle EOF. A close can still race the next
library check or write. This example stops on that failure. There is no
pool, timer adjustment, speculative connection or automatic retry. The
ten-second cancellation budget is per input line and includes connect.

[Controlled server runs and limits](../../../tests/server/admission/renew/README.md)
