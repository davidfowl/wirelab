# Did the second GET use the same connection to WireLab?

**Yes, for C#, Blood and native Rattle, once nginx is told to keep it.** The [original trial](../automatic/) keeps a
client connected to nginx across rollback. Its [configuration](../nginx.conf.in)
sends `Connection: close` to WireLab. Keeping the browser socket open
therefore tells us nothing about the next GET on a WireLab connection.

Use two downstream sockets to make this distinction visible. Both make
one GET while sampling is forced on. After disarm the first socket sends
another GET and a fresh socket sends the last one. All four replies must
be HTTP/1.1 200 with the exact 12 bytes. Only the first two may reach the
application.

| Required control | Requests per origin socket | First GETs | Later GETs |
| --- | --- | ---: | ---: |
| Original template | 1, 1 | 2 | 0 |
| Pool one idle connection, omit Connection | 2 | 1 | 1 |

The [test origin](test_reuse.py) counts GETs on each accepted connection.
It can also close every connection after sending the correct reply.
That change must fail the pooled check even though all four bodies match.
So must an nginx that keeps a pool but retires each connection after one
GET.

## What the runs showed

[Three complete runs](results.jsonl) on loopback with nginx 1.31.12 and
fresh builds of 33663e9f. Both controls came out as in the table above
for every server, every time. This is the 1% sample with the pool.

| Server | GETs on one origin socket, runs 3 to 5 | Origin sockets | Fallbacks | Selected after disarm | Forwarded after disarm |
| --- | ---: | ---: | ---: | ---: | ---: |
| C# .NET 11 | 14, 26, 28 | 1 each run | 0 | 22, 23, 14 | 0 |
| Blood | 24, 12, 22 | 1 each run | 0 | 18, 27, 19 | 0 |
| Native Rattle | 23, 17, 19 | 1 each run | 0 | 27, 23, 19 | 0 |

All 36,000 edge replies matched. One sequential client and one pooled
connection explain the single socket. It carried every sampled GET with
no lost request. That is a light, quiet load and says nothing about the
busy clients in [#303](https://github.com/davidfowl/wirelab/issues/303).

Runs 1 and 2 failed before any sample. They ran as root, so nginx gave
its worker the account `nobody`, which could not look inside the private
directory. The flag was never seen and every reply stayed local. The
[driver](../trial.py) now keeps the worker on root's account in that case.

## Run on loopback

Build the [three native examples](../../../../examples/) first. Use a
local nginx with the HTTP proxy, upstream keepalive and split clients
modules. Check that the two nginx tests execute without skips.

```sh
export WIRELAB_NGINX=$(command -v nginx)
m=bench.rollout.canary
python tools/netns.py python -B -m unittest -v "$m.reuse.test_reuse" \
    "$m.test_route" "$m.automatic.test_watch" "$m.automatic.test_edge" \
    "$m.automatic.test_account" "$m.automatic.test_lease" \
    "$m.automatic.test_observe" "$m.automatic.test_late" "$m.automatic.test_reconcile"
python tools/netns.py python -B -m "$m.reuse.run" "$WIRELAB_NGINX" \
    examples/csharp/bin/Release/net11.0/Example.dll examples/blood/hello \
    src/rattle/bazel-bin/hello src/rattle/bazel-bin/hello.verdict
```

Save every output row including failed attempts. The [driver](run.py)
checks both controls per example before running a separate 1% sample.
The [existing monitor](../automatic/examples.py) still probes the origin
directly, checks disarm on old and new downstream sockets, and reconciles
the log after drain. A fallback can hide behind a successful local reply.
Any fallback or new upstream attempt after disarm invalidates the run.

## What the counts mean

For the native examples only nginx goes through a [loopback relay](record.py).
Each connection from nginx opens exactly one connection to the example.
The relay forwards bytes in both directions and counts complete copies of
the expected GET across arbitrary read boundaries. It never retries or
pools sockets. An unexpected request shape fails the check. Direct probes
bypass it.

Read `sample.requests_per_socket` as an unordered list. Require the sum
to match successful candidate requests in the drained log. Each nonempty
socket contributes one first request. Subtract the number of sockets from
the total to get subsequent requests. A sample with no observed reuse is
inconclusive even when the forced pair passed. The underlying monitor
already rejects a window with no candidate traffic.

The relay stops at the first EOF. Its counts alone do not establish which
side closed, when a request ran or whether the application processed it.
Use the edge log and checked replies alongside them. This extra hop
changes timing. These runs cannot measure direct production latency or
resolve [busy-client progress](https://github.com/davidfowl/wirelab/issues/303).
