# CONNECT through nginx

All nine public client and origin pairs completed a three-request exchange through nginx 1.31.12 when the client explicitly allowed a closing 2xx CONNECT. All nine declined the same response by default. [Why the policy differs](../../spec/CONNECT.md) · [Recorded results](results.csv)

## Reproduce

Build the [library adapters](../../tests/library) and [examples](../../examples) with the native Rattle targets. From the repository root, use a local nginx checkout containing [the pinned revision](https://github.com/nginx/nginx/commit/52f869bc2629281372a8cf5756881d467afec23b).

```sh
work=$(mktemp -d)
git submodule update --init --depth 1 -- comparison/sources/nginx
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$work/nginx"
python -m comparison.connect.run --nginx "$work/nginx/objs/nginx" > "$work/results.csv"
diff -u comparison/connect/results.csv "$work/results.csv"
```

The [configuration](nginx.conf) listens on loopback port 18245. The only upstream is a fixed loopback address on port 18246, replaced for the last check by a reserved port with no listener. A request for a different port gets 403. Expect three nginx connection errors for the offline trials. The script checks both Rattle executables against their verdicts.

| Trials | Observation |
|---:|---|
| 3 | A separate wire reader sees two 204 replies with keep-alive followed by 200 with close. |
| 9 | The default policy returns no stream after that 200. |
| 9 | With the option enabled the origin answers HEAD, echoes a chunked binary POST and answers a closing GET. The reader checks lengths, exact bodies and EOF. |
| 9 | A denied destination gets 403 with no upstream. All clients refuse. |
| 3 | An unavailable upstream gets 502. All clients refuse. |

For every trial the access log must show one connection ID for HEAD, GET and CONNECT with their expected Host, status and upstream. The two earlier requests are served locally by nginx. Read the Connection headers on the socket. In this build `$sent_http_connection` at logging time reported close even for the two keep-alive responses.

This single local run tests one proxy configuration and small payloads. It gives no throughput, sustained backpressure, deployment or half-close guarantee. See the [separate Upgrade experiment](../upgrade) for half-close behavior.
