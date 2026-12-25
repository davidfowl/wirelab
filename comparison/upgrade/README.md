# HTTP Upgrade through two reverse proxies

[Why the client can exit successfully with a short echo](../../spec/UPGRADE-RELAY.md) explains the protocol boundary, the model and the fix. [Raw results](results.csv) cover 90 fresh loopback trials. The proxies and all three application servers run on the same Linux machine.

## What to measure

The [driver](run.py) uses an independent origin first. The client offers `fixture/1`, receives a 101, sends `00 ff` and shuts down its write side. The origin waits for both bytes and EOF before attempting to send `OK`. No sleep orders the writes. The client received `OK` through Go 1.27.5 and immediate EOF through nginx 1.31.12. The latter origin's shutdown reported ENOTCONN. The driver records these results on stderr so a new proxy release can behave differently.

Next the driver starts each project server in turn. For each exchange a fresh proxy logs the downstream connection, method, path and upstream status. Require HEAD /1 with 404, GET /2 with 404 and GET /handoff with 101 in order on one downstream connection. The two 404s come from the echo application's ordinary fallback. The adapters issue both requests before reading the first reply. Proxy logs establish ordering and downstream identity. They cannot tell us that the proxy pipelined upstream.

Every trial sends the same [262,171 bytes](../../tests/streaming/handoff_checks.py) after switching. An HTTP-looking prefix is followed by 256 KiB of repeated binary data. The client writes its received bytes to stdout.

| CSV finish | When the client shuts down its write side | Acceptance |
|---|---|---|
| count | After input has been sent and the expected echo has arrived | Require successful exit and every byte in order |
| stdin | As soon as the input has been sent | Record the length of the returned prefix, reject wrong bytes or unsuccessful exit |

The second mode is a comparison. A short prefix counts as an incomplete echo in the [report](../../spec/UPGRADE-RELAY.md). The number varies with buffering and scheduling. Native Rattle already counts stdin bytes before sending and has no early shutdown mode. The driver alternates the order of the two modes over three trials. It runs each client once per mode against each server through each proxy.

## Reproduce

Build the [public handoff probes](../../tests/library#public-client-handoff). Use Go 1.27.5 and a local nginx Git checkout with the pinned revision available to `git archive`. The [build script](../boundary/build-nginx.sh) writes to a new directory. From the repository root, with ports 18243 and 18244 free, run

```sh
work=$(mktemp -d)
git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$work/nginx"
go build -trimpath -o "$work/proxy" comparison/upgrade/proxy.go
python -m comparison.upgrade.run --go-proxy "$work/proxy" \
    --nginx "$work/nginx/objs/nginx" --trials 3 > "$work/results.csv" 2> "$work/versions.log"
```

The [Go fixture](proxy.go) uses the standard reverse proxy with a local HTTP transport. [nginx](nginx.conf) explicitly forwards Upgrade and sets Connection for that hop. Both programs bind loopback only. The fixtures are comparison dependencies. Neither is used to implement the project libraries. These runs cover plain HTTP/1.1 Upgrade to one echo protocol. They leave CONNECT, TLS termination, other proxy configurations, load and release artifacts open.
