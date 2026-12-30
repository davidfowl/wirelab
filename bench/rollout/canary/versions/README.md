[Rollout](../../) / [Canary](../) / [#462](https://github.com/davidfowl/wirelab/issues/462)

# Can one connection follow two switches?

**All 24 did.** We sent 4,656 HTTP/1.1 GETs through nginx, first to
[RC3](../../../../evidence/server_build/36afed90/), then to
[RC4](../../../../evidence/server_build/b0365fd0/), then back to RC3.
Each GET had exactly one successful upstream attempt and the client
received status 200 and exactly `Hello World!`. Both processes stayed
up throughout. The [earlier rehearsal](../../../../evidence/server_build/b0365fd0/rollback/)
stopped one process and switched to a static reply.

## Which server owed the reply?

This is a local routing choice. On the same downstream socket, a new
request after a switch must reach the newly selected origin. A request
already sent when the flag changes can go to either process, once.
Receiving the old reply after the switch tells a client nothing about
where its next GET will go.

Each of eight clients wrote 64 GETs, one at a time. Each then sent
one more GET. Once all eight writes returned, the [driver](run.py)
changed the flag before any client started reading those eight replies.
Another 64 GETs per client went to RC4. We repeated the same barrier
to switch back, then sent 64 more each. nginx could already have
routed or completed a request when the clients reached the barrier.

| [Run](results.jsonl) | Before switch, RC3 | Crossing to RC4, old / new | On RC4 | Crossing back, old / new | After rollback, RC3 |
|---|---:|---:|---:|---:|---:|
| C# .NET 11 | 512 | 7 / 1 | 512 | 0 / 8 | 512 |
| Blood | 512 | 8 / 0 | 512 | 0 / 8 | 512 |
| Native Rattle | 512 | 8 / 0 | 512 | 0 / 8 | 512 |

Old always means RC3. All 24 GETs crossing rollback went to RC4.
All 1,536 started after rollback went to RC3. The Blood binaries
were byte-identical, so that row establishes a switch between two
processes of the same program. Both C# and Rattle had different hashes.

## How could a test miss a stale route?

Both examples send the same bytes. The [edge](nginx.conf.in) logs
a synthetic request ID, downstream connection and request number,
upstream address and status, final status and size. Upstream retries
are disabled. [Accounting](account.py) matches by ID across interleaved
log lines, checks one origin per GET and tracks each connection separately.
[Tests](test_account.py) give it a stale route with a successful reply,
a retry hidden behind a 200 and a replacement connection.

The [Vigil model](../../../../spec/vigil/route_switch.vigil) explores
five GETs on one socket. It catches both a cached route and a duplicate
attempt. [Recorded marks](../../../../spec/vigil/traces/route_switch.trace)
project each connection onto the first GET in each stable phase and
both crossing GETs. All 24 sequences matched a model execution.
Ticks are observation indices. The model assumes atomic route selection.
The full log check covers all 194 requests per peer. We retain the
five decisions per peer and totals, without the temporary nginx logs.

## Reproduce

We ran once per pair on Linux x86-64 on 30 December 2026 with Python
3.12.14, .NET 11.0.1 and nginx 1.31.12. Follow the [archive checks](../../../../evidence/server_build/#what-should-a-reviewer-download)
on both revisions first. Use the first example in each ZIP, keeping
its adjacent files and restoring execute permission for native programs.
Each example must accept a port argument and answer `GET /` on loopback.
Set `nginx`, `previous` and `candidate` to absolute paths. For C# use
`Example.dll`. Set `lang` to `dotnet`, `blood` or `rattle` and `out` to
a fresh directory. From the repository root with Vigil built, run

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B -m unittest bench.rollout.canary.versions.test_account
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.rollout.canary.versions.run \
  "$nginx" "$previous" "$candidate" --trace "$out/$lang.trace"
vigil/bin/vigil judge spec/vigil/route_switch.vigil "$out/$lang.trace" --unit ms
```

The [results](results.jsonl) include the program hashes. All 19 input
files, including the two Rattle verdicts and nginx, matched before
and after. This synthetic route opens a new upstream connection per GET.
It leaves origin drain, interrupted writes, process failure and sustained
resource use for [#10](https://github.com/davidfowl/wirelab/issues/10).
