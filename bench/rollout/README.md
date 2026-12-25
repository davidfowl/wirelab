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

**New connections are refused between the two processes.** The listener opens its own port, so the new process can't start listening until the old one has gone. nginx, Go and Kestrel can start from a port that is already open, and [#48](https://github.com/davidfowl/http11/issues/48) tracks that for us. Until then, use a load balancer or two addresses if clients must never see a refusal.

```sh
source env.sh
python -m bench.rollout.run --csv scratch.csv
python evidence/check-rollout.py
```

The second command also builds servers without a grace period. Each cuts replies short, and the test must notice.
