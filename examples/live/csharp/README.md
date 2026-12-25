# Live HTTP/1.1 in C#

From the repository root, run the example on loopback with 32 connection slots, events one second apart, a ten-second poll and two seconds of shutdown grace.

```sh
dotnet build examples/live/csharp -c Release
dotnet examples/live/csharp/bin/Release/net11.0/Live.dll 8080 32 1000 10000 2000
```

The first five arguments are required. Append a write budget in milliseconds and optionally an event count, as in the [finite subscription](../README.md#a-finite-subscription). Wait for `ready`. In another terminal, start a poll and publish its first message.

```sh
curl -s 'http://127.0.0.1:8080/poll?after=0' &
curl --data-binary hello http://127.0.0.1:8080/message
wait
curl -N http://127.0.0.1:8080/events
```

[Messages.cs](Messages.cs) keeps one immutable snapshot. Each POST of up to 8192 bytes increments the version, starting at one. A poll returns the latest bytes when its cursor is older, or 204 on timeout. Reserve at least one slot for publishing. [Program.cs](Program.cs) also echoes each decoded piece of `POST /duplex` before reading the next and echoes raw bytes after a successful `GET /upgrade` with `Connection: Upgrade` and `Upgrade: echo`.

The [library defaults](../../../src/csharp/ServerOptions.cs) give the event producer 30 seconds for the **whole response**, including delays. Successful flushes do not renew that budget. A longer session needs an explicit write budget or a reconnect policy. Polls must fit the 30-second body and handler budgets. Upgrade has five seconds for the switch and callback together.

Type `stop` on standard input. The app wakes event delays and polls so they can finish during grace. A normal event producer return lets the library send the final zero chunk. An unfinished duplex upload or blocked write can still reach the listener’s deadline. The host prints `stopped Drained` or `stopped TimedOut` according to the listener result. Check the bytes separately to establish whether an individual response completed.
