[Server RC6](../) / [Comparison #493](https://github.com/davidfowl/wirelab/issues/493)

# Can the application depend on a request trailer?

**Only on the direct path we tested.** Go and Node each uploaded two
bytes to C#, Blood and native Rattle. They waited for an acknowledgement
of the first byte before sending the second. In the chunked case the
client also sent a trailer. The handler reported how many it received.

| RC6 path | Continue and first byte | Exact body | Response trailer checked | Same connection returned 204 |
|---|---:|---:|---:|---:|
| [Direct](direct.json), fixed | 6/6 | 6/6 | 6/6 | 6/6 |
| Direct, chunked with trailer | 6/6 | 6/6 | 6/6 | 6/6 |
| [nginx](nginx.json), fixed | 6/6 | 6/6 | 6/6 | 6/6 |
| nginx, chunked with trailer | 6/6 | 0/6 | Not reached | Not attempted |

All 12 proxied POSTs returned 200. After the first byte, Go read
`bend:0` instead of `bend:1` from each server. Node reported a wrong
body without printing the count. Both clients stopped there. The
`ValueError` in the proxy record comes from checking for a GET the
client never sent. The driver exited 1. Every result row matches the
[RC4 comparison](../../../../comparison/duplex/#what-changed-behind-nginx).

The [nginx configuration](../../../../comparison/duplex/nginx.conf.in)
enables **response** trailers. [RFC 9110 §6.5](https://www.rfc-editor.org/rfc/rfc9110#section-6.5)
allows intermediaries to discard trailers. Keep required data in the
body on this route. The six failures remain part of the application
result. This comparison does not qualify the load profile in [#9](https://github.com/davidfowl/wirelab/issues/9).

## Did the next GET work after the wrong count?

**Yes, six times out of six.** On 31 December 2026 we changed the
[Go and Node observers](https://github.com/davidfowl/wirelab/tree/850366cdbee216f3de830d297deefd773cb3e1a3/comparison/duplex)
to finish checking the response and send the next GET after the exact
count mismatch. The server archives, nginx binary and configuration
were unchanged. Each row below covers two clients and three servers.

| RC6 follow-up | Exact application body | `X-Complete: yes` | Empty 204 on the same client connection |
|---|---:|---:|---:|
| [Direct](direct-followup.json), fixed | 6/6 | 6/6 | 6/6 |
| Direct, chunked with trailer | 6/6 | 6/6 | 6/6 |
| [nginx](nginx-followup.json), fixed | 6/6 | 6/6 | 6/6 |
| nginx, chunked with trailer | 0/6 | 6/6 | 6/6 |

Both clients read `abend:0` from every server through nginx in the chunked cases.
The handler reported zero request trailers. Each nginx log shows one
upstream attempt per request and a downstream connection reused for
the GET. It cannot tell us whether nginx reused its origin connection.
All six client runs exited 1 and the proxy comparison failed. A route
that needs the request trailer still fails its application contract.

To reproduce [#497](https://github.com/davidfowl/wirelab/issues/497),
use harness `850366cd` and the two duplex commands below with fresh
output names `direct-followup.json` and `nginx-followup.json`. Keep both
files even when the driver exits 1. The original results above remain
the record of the first run.

## Can every pair reuse the connection through nginx?

**Yes, for the example echo route.** On 31 December 2026 the
[RC6 clients and servers](../archives.csv) passed all nine pairings
through nginx 1.31.12 on private loopback. The same nine had already
passed [directly](../pairs.json). Each client checked four echoes of
262,171 bytes and then fetched `Hello World!` on the same connection.
The examples buffer the request. A successful echo says nothing about
whether a handler can respond before the upload finishes.

| [Recorded sequences](echo.json) | Direct | Through nginx | Requests logged by nginx |
|---|---:|---:|---:|
| Streaming clients against the three examples | 9/9 earlier | 9/9 | 45 |
| Independent reader checking GET, HEAD, binary echo, GET and 404 | 3/3 | 3/3 | 15 |
| Independent reader waiting for 100 before a POST body, then GET | 3/3 | 3/3 | 6 |

The [driver](https://github.com/davidfowl/wirelab/tree/2c54f03157bf68e77a27453c2858ca5fc54f12e4/comparison/duplex)
ran these 21 new sequences once against the first root of each verified
archive with .NET 11.0.1. All 66 proxied requests logged one attempt
to the expected origin. Each sequence kept one downstream connection.
The log does not identify the upstream socket or the sender of the
interim response. The [six missing request trailers](#did-the-next-get-work-after-the-wrong-count)
still fail on the separate duplex route. The [timed load configuration](../../../../bench/soak/origin/paced.conf.in)
also differs from this comparison.

[Reproduce the checks or replay the record](../../../../comparison/duplex/#check-the-public-echo-examples).

## How did the stores compare?

All seven servers met their [store expectations](../../../../comparison/boundary/#current-store-policy)
in 85 cases each, including 16 eight-request histories from Lean and
four TLC offer pairs. Those 595 passes include deliberate differences.

| Origins | PUT with the tested chunk extension | Response trailers in the offer pairs |
|---|---|---|
| Kestrel | Accepted | Never |
| Go, Node, nginx | Accepted | Always |
| C#, Blood, native Rattle | 400, close, fresh GET returned 404 | When offered |

For nginx the store tests cannot observe delivery of request trailers.
The 142 lines of server results match the [earlier report](../../819e2e5d/interop/boundary.txt)
after omitting the 63 client replay lines and normalizing the first three
local paths. The SHA-256 of that summary, with LF line endings, is
`0eac4dd0d8b69a6613496790d38cc41f88034f9fa059bc5605ada7f2893aa0f7`.
We did not run the client replays or compare wire bytes across releases.

## Repeat the comparison

On 30 December 2026 we used [harness f9320609](https://github.com/davidfowl/wirelab/tree/f932060947d4923000f9cbf36af86cb3c9cb69d1)
on private Linux x86-64 loopback with two CPUs. The comparison sources
matched RC6. We used Python 3.12.14, .NET and ASP.NET Core 11.0.1,
Go 1.27.5, Node 24.22.3, nginx 1.31.12 and the [recorded TLC jar](../../819e2e5d/interop/toolchains.txt).

1. Set `archives` and `revision` for the [RC6 candidate ZIPs](../archives.csv)
   using the [pairing instructions](../../#can-each-client-reuse-a-connection-to-each-server).
   Use [download.verify](../../download.py) with a fresh common staging
   directory for all three languages. It checks both builds and stages
   the first. Copy the [reference programs](../../819e2e5d/interop/BUILD.md)
   and the harness files `comparison/boundary/{run.py,origin.mjs}` into
   their relative locations there. Set `stage` to its absolute path.
2. Check [all 17 inputs](SHA256SUMS) from that directory before and after
   the store run. Use `sha256sum -c` with the absolute path of the manifest.
   Set `TLC_JAR` and run from the harness root. The store driver exited zero.
3. Run each [duplex profile](../../../../comparison/duplex/#repeat-on-another-build)
   once with a fresh output path. Both records confirm the files still
   matched after execution. The direct driver exited zero.

```sh
source env.sh
unset BLOOD_CHECKS RATTLE_EXAMPLE BLOOD_EXAMPLE
export DOTNET_PROCESSOR_COUNT=2
nginx="$stage/peers/nginx/objs/nginx"
PYTHONPATH="$PWD" python3 -B tools/netns.py taskset -c 0,1 python3 -Bu \
  "$stage/comparison/boundary/run.py" --go-origin "$stage/peers/go-origin" \
  --nginx "$nginx" --include-libraries --histories --offers
python3 -B tools/netns.py taskset -c 0,1 python3 -Bu -m comparison.duplex.run \
  --archives "$archives" --revision "$revision" --output direct.json
python3 -B tools/netns.py taskset -c 0,1 python3 -Bu -m comparison.duplex.run \
  --archives "$archives" --revision "$revision" --output nginx.json --nginx "$nginx"
```

## What happens to request 57?

**nginx returns 503 before the request reaches the origin.** Two
[workers share a limit of 56](../../../../bench/soak/origin/capacity.conf.in).
Each incomplete two-byte upload reserves two bytes at the origin.
The first 56 held 112 bytes. The refused GET changed neither the
reservation nor the upstream attempt count. Finishing one upload
released two bytes and a fresh GET reached the origin exactly once.

| RC6 load app | Uploads per nginx worker | Overflow GET | Fresh GET | Upload checksums | Credit before drain |
|---|---|---|---|---:|---:|
| [C#](edge/dotnet.json) | 25 + 31 | Local 503 | 200 | 56/56 | 32 MiB |
| [Blood](edge/blood.json) | 27 + 29 | Local 503 | 200 | 56/56 | 32 MiB |
| [Native Rattle](edge/rattle.json) | 24 + 32 | Local 503 | 200 | 56/56 | 32 MiB |

The limit counts active requests at the proxy. The [64 origin slots](../#when-did-the-next-request-finish)
count connections. Each app drained. This one release per origin cannot
establish fairness under sustained load or explain the earlier C# wait.

For [#494](https://github.com/davidfowl/wirelab/issues/494) we used
the [archive runner](../../#can-two-nginx-workers-share-one-origin-limit)
once per language on private Linux loopback, two CPUs, .NET 11.0.1
and nginx 1.31.12. The inputs matched before and after. Each command
exited zero. The enclosing login shell reported 1, also observed with
an explicit exit zero alone. We checked the saved results offline
without repeating any live exchange.

```sh
set -eu
records=evidence/server_build/1b9c934e
revision=1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
nginx_digest=$(awk '$2 == "peers/nginx/objs/nginx" {print $1}' "$records/interop/SHA256SUMS")
for language in dotnet blood rattle; do
  python3 -B -m evidence.server_build.edge --records "$records" \
    --revision "$revision" --language "$language" --nginx-digest "$nginx_digest" \
    --replay "$records/interop/edge/$language.json"
done
python3 -B evidence/server_build/75667cb5/interop/check.py --results "$records/interop"
```

## When can an upgraded client stop sending?

**Wait for the full application reply.** We checked 262,171 bytes
in each counted [Upgrade exchange](upgrade.csv). Every shorter reply
in the early-close comparison matched a prefix. Only C# and Blood
offer this early finish. Native Rattle always counts.

| Proxy | Full counted echoes | Full echoes after early FIN | Two bytes sent by origin after EOF |
|---|---:|---:|---|
| Go 1.27.5 | 27/27 | 18/18 | Both received |
| nginx 1.31.12 | 27/27 | 2/18 | Neither received |

The [completion rule](../../../../spec/UPGRADE-RELAY.md) is unchanged.
The number of short replies can vary with scheduling. The separate
[CONNECT check](connect.csv) matched all 33 expectations. Three wire
observations saw a closing 200 after two persistent responses. Strict
mode refused all nine tunnels. Compatibility mode checked HEAD, echo
and GET over all nine tunnels. All nine denials and three unavailable
origins were refused.

These comparisons used the first archived **examples and library
checks**, separate from the load apps and nginx admission route.
Follow the [previous handoff commands](../../36afed90/interop/#reproduce-on-the-same-files)
for CONNECT and Upgrade only, with the [RC6 candidate archives](../archives.csv)
and [harness 0c1bb1e2](https://github.com/davidfowl/wirelab/tree/0c1bb1e2efbe9847bbe8d1b1ba352dc9b0173e0d).
Use [download.verify](../../download.py) to stage all three languages,
then check [outputs](../../check.py) against the RC6 records before
and after each command. Only the two `peers/` hashes come from the
[earlier manifest](../../36afed90/interop/SHA256SUMS). We ran each driver
once with the same CPU and loopback settings as above. The two-byte
control matched the [earlier observations](../../36afed90/interop/after-fin.txt).
