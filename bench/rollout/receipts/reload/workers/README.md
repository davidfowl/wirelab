[Origin retirement](../) / [#486](https://github.com/davidfowl/wirelab/issues/486)

# Is it safe to stop the old origin when the first nginx worker exits?

**No.** We held a POST open across a reload. One old worker exited
cleanly and a new worker served a GET. The other old worker was still
forwarding the POST to the previous origin. The same sequence occurred
on all three servers during both promotion and rollback.

```text
nginx reload ── first old worker exits ── new origin answers a GET
             └─ old worker still holds the POST ── client sends last bytes
                                                   └─ last old worker exits
                                                      └─ stop old origin
                                                         └─ client reads reply
```

| Application | Direction | First exit after reload | Fresh GET checked after reload | Gap between old worker exits |
|---|---|---:|---:|---:|
| [C#](dotnet.json) | Promote | 110.6 ms | 126.2 ms | 5,038.2 ms |
| | Roll back | 104.9 ms | 112.5 ms | 5,023.0 ms |
| [Blood](blood.json) | Promote | 108.3 ms | 113.6 ms | 5,043.0 ms |
| | Roll back | 115.6 ms | 124.8 ms | 5,032.1 ms |
| [Native Rattle](rattle.json) | Promote | 104.2 ms | 111.4 ms | 5,034.0 ms |
| | Roll back | 119.0 ms | 120.6 ms | 5,025.4 ms |

Times include supervisor polling and scheduling. The last worker
exited 5.010–5.031 seconds after the upload resumed. The client left
its sending side open, as in the [lingering close control](../#why-five-seconds).
Budget for this interval **before** the origin's own shutdown grace.

## What let the supervisor stop the origin?

The [driver](../run.py) runs two nginx workers per generation with
`reuseport`. It leaves one downstream connection idle and another with
one of 9,000 POST bytes sent. It waits for the idle peer to close and
one old worker to exit before trying the replacement GET. Only after
the GET succeeds does it send the remaining 8,999 bytes.

The [supervisor](../outcome.py) bases its decision on the private
worker notices. Both replacement workers must have started. Both old
workers must have announced graceful shutdown, exiting and exit in
order, with a separate zero exit report from the master for each.
It refuses extra workers, repeated reports and an unfinished earlier
generation. No timeout authorizes retirement.

The access log placed each POST on the worker that exited last.
The client read its full reply after the old origin stopped. Each
round trip used six downstream connections, eight proxy attempts
and three direct readiness checks. The three successive processes
reported 3, 5 and 3 handler calls. Only the first recorded POST 1,
only the second recorded POST 2. These receipts are in memory.
They cannot establish durable effects after a crash.

## What can another reviewer check?

The recordings keep worker positions within their generation, exit
outcomes, receipts and times in microseconds. The [replay](../test_outcome.py)
checks that the first worker and upload worker differ and that the
origin stop follows the last clean exit. The raw worker notices, access
logs and HTTP bytes were checked live. The [notice tests](../test_notices.py)
also cover a failed exit and a partial master report.

[Vigil](../../../../../spec/vigil/worker_retirement.vigil) checks either
worker holding the POST. It catches stopping on the first exit, counting
a duplicate twice and ignoring a failed exit. The [six traces](../../../../../spec/vigil/traces/worker_retirement.trace)
preserve seven observations in order. One tick separates observations.
Either assignment of workers fits each trace. The timing and worker
identities come from the driver.

```sh
python3 -B -m unittest bench.rollout.receipts.reload.test_notices bench.rollout.receipts.reload.test_outcome
python3 -B -m bench.rollout.receipts.reload.outcome --workers 2 | diff spec/vigil/traces/worker_retirement.trace -
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil spec/vigil/traces/worker_retirement.trace --unit ms
```

For a live rehearsal use the [same binaries and variables](../../edge/#repeat-the-rehearsal)
as the one-worker check, with a new output file. On 30 December 2026
[af3f4d90](https://github.com/davidfowl/wirelab/commit/af3f4d90e619ea8d4c9f97219bdffb1f674f06a9)
ran once per pair on private Linux loopback. The nginx and application
hashes matched the [earlier recordings](../). The two Blood binaries
were identical. These are receipt applications from RC3 and RC4 sources.
The release pair, actual supervisor, sustained traffic and overlapping
reloads remain open under [#10](https://github.com/davidfowl/wirelab/issues/10).

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.rollout.receipts.reload.run --workers 2 \
  "$server" "$nginx" "$previous" "$candidate" "$out"
```
