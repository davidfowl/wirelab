# Try one GET on 1% of requests

The [nginx template](nginx.conf.in) normally serves `Hello World!` itself.
An operator can enable a 1% random sample for one WireLab server, then
stop sending it traffic without reloading nginx. The edge listens on
loopback only. No real user traffic was sent.

[Automatic rollback](automatic/) watches upstream results and stops
sampling on the first observed failure.

[Origin reuse](reuse/) asks whether a second GET used the same connection
to WireLab. This template closes that connection after each reply.

[Switch between two live processes](versions/) on the same downstream
connections and check the actual upstream address for every GET.

## Try the switch

Start any [example server](../../../examples/) on 127.0.0.1 port 8080.
In another terminal at the repository root, run this with a local nginx
that includes the split clients and HTTP proxy modules.

```sh
export WIRELAB_NGINX=$(command -v nginx)
dir=$(mktemp -d)
mkdir "$dir/logs"
sed -e 's/EDGE_PORT/18080/g' -e 's/ORIGIN_PORT/8080/g' -e "s|FLAG_PATH|$dir/enabled|g" \
    bench/rollout/canary/nginx.conf.in >"$dir/nginx.conf"
"$WIRELAB_NGINX" -p "$dir/" -e stderr -c "$dir/nginx.conf" -t
"$WIRELAB_NGINX" -p "$dir/" -e stderr -c "$dir/nginx.conf" &
edge=$!
```

Run it as an ordinary user. As root, nginx gives its worker the account
`nobody`, which cannot see the flag in a private directory. Every reply
then stays local. Add `-g 'user root;'` for a test on your own machine.

Once nginx is listening, try the route in that same shell. Watch the first
three log columns for the **route, random selection and upstream status**.
The fourth is the client status. A selected request still stays local
while the flag is absent.

```sh
curl -fsS --http1.1 http://127.0.0.1:18080/wirelab/hello
touch "$dir/enabled"
awk 'BEGIN { for (i=0; i<1000; i++) print "url = http://127.0.0.1:18080/wirelab/hello" }' |
    curl -fsS --http1.1 --config - >/dev/null
awk '{n[$1]++} END {for (route in n) print route,n[route]}' "$dir/attempts.log"
```

The number of candidate requests varies. Use the automated run below
to check each reply in all four phases. To roll back, rename the flag.
The next route decision will use the local reply, including on an existing downstream connection.
Requests already forwarded can still finish. Stop the test edge only
after checking the log.

```sh
mv "$dir/enabled" "$dir/disabled"
curl -fsS --http1.1 http://127.0.0.1:18080/wirelab/hello
tail "$dir/attempts.log"
kill -QUIT "$edge"
wait "$edge"
```

## What happened when we stopped the example?

[Recorded trial](results.jsonl) on Linux with nginx 1.31.12 and example
sources at 426c7185. Each cell covers **2,000 fresh HTTP/1.1 connections**.
The random choice is per request. The table counts actual attempts.

| Candidate | Initially off | Enabled, upstream 200 | Host stopped, upstream 502 → local 200 | Rolled back |
| --- | ---: | ---: | ---: | ---: |
| C# .NET 11 | 0 | 20 | 24 | 0 |
| Blood | 0 | 25 | 23 | 0 |
| Native Rattle | 0 | 22 | 12 | 0 |

The client checked HTTP version, status 200 and the exact 12 bytes
on all 24,000 replies. nginx recorded **59 upstream failures**. A graph
of final HTTP status alone would have missed every failure. All 48
randomly selected requests after rollback stayed local. The records
include per-route client latency in microseconds. With 12–25 actual
attempts per active phase, p99 is the maximum. These sequential probes
cannot rank engines or qualify sustained load.

[The separate control](test_route.py) forces selection on one reused
connection. It sees a local reply, a marked origin reply, fallback on
503, then a local reply after disabling. The recording origin requires
two GETs for `/` with only the configured Host and Connection fields.
A synthetic log with a hidden upstream attempt after rollback must fail.
Another control holds the first origin reply while disabling sampling.
The next client finishes locally before the first reply is released.
The first still receives the marked origin response. These two controls
use a recording origin, separate from the three measured hosts.

Codex reviewer allocation_review repeated the trial at 9e84d25f in a
separate checkout with the same six artifact hashes. All 24,000 replies
matched. There were 63 candidate successes, 64 fallbacks and no upstream
attempts after rollback. This repeated the run on the same machine.
The in-flight control was added afterwards.

## Repeat all three

Use the [project tools](../../../docs/guide.md#toolchains), Python 3.12,
.NET SDK 11.0.101, Blood 0.0.19 and native Rattle. The archived run
reused pinned compiler dependencies, checked the existing Bazel action
graph and ran the native library and hello actions on fresh sources.
It compared the executable to the native verdict. No Rust fallback.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
export WIRELAB_NGINX=$(command -v nginx)
dotnet build examples/csharp -c Release
(cd examples/blood && blood build -o hello)
(cd src/rattle && bazel build :hello)
python -B -m unittest bench.rollout.canary.test_route
python -B -m bench.rollout.canary.trial "$WIRELAB_NGINX" \
    examples/csharp/bin/Release/net11.0/Example.dll examples/blood/hello \
    src/rattle/bazel-bin/hello src/rattle/bazel-bin/hello.verdict
```

The runner starts private processes, waits for readiness, checks a direct
GET, then drives nginx. One client request per connection, no retries.
It fails on a bad reply, missing observations, a wrong route, unexpected
status or changed binaries. It emits aggregate counts and artifact
hashes. Keep failed runs alongside the successful ones.

## Before routing real traffic

Choose a dedicated, disposable GET endpoint with a known stable reply,
an operator and a rollback window. Keep the public edge and TLS in place.
Verify the local reply with sampling disabled, then check the candidate
directly. Route only this endpoint, with no query, upload or forwarded
client fields. Track upstream attempts, fallbacks and response bytes
alongside browser latency. Disable sampling on the first unexpected
failure or content mismatch and confirm upstream traffic stops.

This template handles connection failure and selected 5xx responses.
It cannot retract bytes already sent or replace an incorrect 200.
Nginx timeouts bound individual I/O waits. They give no absolute
end-to-end deadline. Replacing the greeting with a stateful application,
stream or upload needs a different rollback strategy. This rehearsal
does not qualify a release or resolve the open [release gates](../../../docs/READINESS.md).
