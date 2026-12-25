[Performance experiments](../README.md) / [Shutdown rules](../../spec/SHUTDOWN.md)

# Can we replace the server while clients keep sending?

`run.py` builds each server twice, once from a pinned older revision and once from the working tree. It runs them in turn on one port while 24 clients send GETs, 8 MiB downloads and small uploads as fast as they can. Each swap stops the running process gracefully, waits for it to exit and starts the other build. Every second swap is a rollback.

Each reply carries the name of the build that sent it. Each process prints how often its handler ran. If those two counts differ, a request took effect and its client never heard.

| Twenty swaps, ten each way | C# | Blood |
| --- | ---: | ---: |
| Replies from the old and the new build | 25,943 and 26,443 | 25,657 and 24,354 |
| Wrong, mixed or cut replies | 0 | 0 |
| Handler ran and the client got no reply | 0 | 0 |
| Graceful stops that timed out | 0 | 0 |
| Median time to stop | 136 ms | 147 ms |
| Median time that new connections were refused | 194 ms | 154 ms |
| Median requests to retry per swap, 24 clients | 24 | 24 |

[Raw samples](results.csv), from loopback on a shared machine. The old build is 4d43be2.

**A client still has to retry.** On stop, a server closes the connections that are waiting for a request, as [nginx](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/core/ngx_connection.c#L1461-L1478) and [Go](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L3535-L3557) do. These clients never pause, so on almost every connection a request was already on its way. It reached no handler, but the client can't know that. It can safely repeat a GET. For a POST it needs its own way to detect a repeat, such as a key that the application checks.

**When the library binds its own port**, new connections can be refused between processes. We measured the interval from the first failed attempt to the first observed reply from the replacement. This includes startup and service time. A zero duration by itself cannot establish that every connection succeeded.

## What changes when the supervisor owns the port?

The [listener contract](../../spec/ACTIVATION.md) separates queued connections from accepted ones. The supervisor keeps the same kernel socket open. After the old process exits, it queues one additional GET before starting the replacement. It checks the version, length, body and EOF on that original connection. A TCP handshake alone would pass with no worker present.

| Twenty swaps per library on Linux | C# | Blood |
|---|---:|---:|
| Ordinary client connections | 511 | 508 |
| Connection errors | 0 | 0 |
| First requests without a reply | 0 | 0 |
| Queued marker GETs answered by the expected replacement | 20/20 | 20/20 |
| Complete replies from older / current build | 11,343 / 10,942 | 9,321 / 10,042 |
| Wrong or partial replies, handler-count mismatches, expired drains | 0 | 0 |
| Median from process exit to first ordinary reply | 246.75 ms | 85.4 ms |
| Unanswered GET / POST attempts on reused sockets during swaps | 392 / 88 | 385 / 90 |
| Median unanswered attempts per swap | 24 | 24 |

[Raw samples](inherited.csv) from the [dfe14d0 runner](https://github.com/davidfowl/http11/tree/dfe14d0/bench/rollout) on shared hardware. Each row records one swap. Reply and connection counts are cumulative. Replies include the initial marker and one per swap. Ordinary connection counts exclude the markers. The `gap_connections` counter records ordinary attempts begun after process exit and before the marker reply. The two unanswered columns count attempts during each swap. `fresh_unanswered` separately tracks all missing first replies. The runner also fails on connection errors outside the swap window.

**Version boundary.** The [old revision](https://github.com/davidfowl/http11/tree/4d43be2/src) predates the new API. The bind-only run uses it unchanged with the original adapter. In inherited mode [the builder](run.py) copies the listener layer from [04abc43](https://github.com/davidfowl/http11/tree/04abc43/src) into a temporary checkout of the old library. That includes C# HttpServer, ServerOptions and the listener methods before `Token` in Server.cs, plus Blood listener.blood and shutdown.blood. Both versions thus share listener fixes including worker and slot handling. The request and response implementations still differ. This tests rolling between two builds that support activation. An unmodified old release cannot inherit a socket.

**Zero observed refusals still allowed a wait of 1,449.6 ms** for the first ordinary C# reply after one exit. A client with a shorter deadline could time out. A finite backlog, a failed supervisor or a slower replacement can still lose new work. In these runs we found no discrepancy between handler and reply totals. Those totals cannot rule out compensating errors or prove exactly-once execution. The two runs are separate experiments on a shared machine. Do not compare their throughput.

## Reproduce

Use Linux and a checkout containing the pinned Git revisions.

```sh
source env.sh
python -m bench.rollout.run --csv ../scratch/rebind.csv
python -m bench.rollout.run --inherited --csv ../scratch/inherited.csv
python evidence/check-rollout.py
```

The [short check](../../evidence/check-rollout.py) exercises both modes in both directions. It discards a new connection before its first reply and separately builds bind-only servers without a grace period. Both controls must be detected. The [activation check](../../tests/library/README.md#preserving-the-accept-queue) also starts a new process before the old upload finishes.
