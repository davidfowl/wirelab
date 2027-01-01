[Private origin](../) · [Configuration](origin.conf.in) · [#517](https://github.com/davidfowl/wirelab/issues/517)

# How many connections should nginx keep open?

**Two idle upstream connections per worker** is the proposed limit for
this private C# origin. The [pinned qualification route](../paced.conf.in)
opens a new upstream connection for every request. The deployment profile
keeps a small pool. These configurations have different hashes and need
separate evidence. Keep RC10 release measurements on the pinned route.

In [one isolated check](results/check.json), 20 GETs from one client
opened 20 origin connections on the pinned route and one on the pooled
route. After 500 ms of silence the same client socket still worked and
nginx opened a new upstream connection in each case. The test checks both
TCP open counters and every reply. It cannot locate the exact expiry instant.

## Budget the idle sockets too

A named upstream in [nginx 1.31.12](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_upstream_keepalive_module.c#L534-L564)
can default to 32 cached connections per worker. Two workers could
therefore hold all 64 origin slots idle. The limit on active requests
alone does not bound that cache. [Vigil](../../../../spec/vigil/nginx_idle_slots.vigil)
checks the following accounting for every total of active and idle
sockets within these bounds.

| Workers sharing the same origin | Active across all workers | Idle ceiling | Total |
|---|---:|---:|---:|
| Two serving | 56 | 4 | 60 |
| Two serving and two retiring | 56 | 8 | 64 |
| Three generations, rejected | 56 | 12 | 68 |

Wait for **both** old workers to exit before another reload. Three idle
sockets per worker can also exceed the budget during one reload. The
model excludes direct probes, closing sockets and queued connections.
No spare capacity is guaranteed at reload. Check the outgoing origin's
credit and graceful exit before retiring it. The [archived handoff](../../../../evidence/server_build/b9923a21/rollout/)
used the earlier upstream-close policy.

The two workers each allow 256 connections, counting both legs. They share
one 56-request zone across reloads. Partial headers and idle clients can
still consume worker connections. The edge waits 2 s for headers and 10 s
for the next request. The upstream pool expires idle sockets after 250 ms,
well inside the [app's two-second header deadline](../../csharp/Program.cs).
It retires each upstream after 100 requests. Connecting to loopback gets
one second. Five-second body, send and proxy I/O timers limit inactivity
between operations. They do not bound total request duration.

## Run the private profile

Use an unprivileged service account with a 512-descriptor soft and hard
limit. Use a private writable prefix, a supervisor for the foreground
master and log rotation for `attempts.log` and `logs/error.log`. Set
`nginx` to the absolute path of the [pinned executable](results/capture.json).
With the RC10 app already listening on loopback port 9081, for example,

```sh
prefix="$(mktemp -d)"
mkdir "$prefix/logs"
sed -e 's/EDGE_PORT/9080/g' -e 's/ORIGIN_PORT/9081/g' \
  bench/soak/origin/nginx/origin.conf.in > "$prefix/nginx.conf"
"$nginx" -p "$prefix/" -e stderr -c nginx.conf -t
"$nginx" -p "$prefix/" -e stderr -c nginx.conf
```

This route serves the workload application's three paths over HTTP/1.1
on loopback. Keep TLS termination upstream. The access log records worker,
route without query, admission, upstream address and status, client
status and elapsed times. It omits the qualification response marker.
The edge streams both directions without retries. A 100 Continue does
not guarantee the origin accepted the body. Request trailers, CONNECT
and upgrades are outside this route.

The [controls](check.py) held 56 uploads split 26 and 30 across the
workers. The next GET received a local 503. Completing one upload let a
fresh GET through. All 56 checksums passed, all 32 MiB returned, and
`/free` gave a local 404. With one body's worth of origin credit in
a separate [control](run.py), the proxy forwarded an upstream 503 and
a later POST completed. No POST was retried.

## Mixed traffic

The driver runs four fresh processes in A–B–B–A order at 100 scheduled
offers/s for 30 seconds each. A uses the pinned route. B uses the
deployment policy with [the same selective logging and upstream response marker](measure.py)
as A. Thus the timed comparison excludes the cost of the full operational
log. It compares the complete policy change, including timeouts. Slow
peers, resets, stalls and bursts add unscheduled work. CPU time covers
those requests and recovery. RSS sums can count shared pages twice.

[Local capture](results/capture.json) at `762e4077` used four logical
CPUs shared with the driver and no dedicated cgroup. All four runs exited
1. Each missed starts and exceeded the 100 ms scheduled p99 budget.
The pool reduced upstream opens in the controlled GET check. These
local mixed results cannot establish a speed win.

| Arm | Checked / 3,000 | Skipped | Origin refusals | Scheduled p99 | nginx CPU | Origin CPU |
|---|---:|---:|---:|---:|---:|---:|
| A1 | 2,911 | 78 | 11 | 299.26 ms | 20.60 s | 60.54 s |
| B1 | 2,895 | 100 | 5 | 288.53 ms | 20.06 s | 56.35 s |
| B2 | 2,970 | 22 | 8 | 280.30 ms | 19.87 s | 54.73 s |
| A2 | 2,923 | 72 | 5 | 235.06 ms | 20.62 s | 55.93 s |

## What changed under enforced resource limits?

**Keep the upstream-close policy for RC10 qualification.** The new
profile reduced connection churn. Its measured recovery took longer and
the two pairs disagreed on the direction of the p99 change. The data
cannot establish a speed advantage.

[Hosted run 53123591084](https://github.com/davidfowl/wirelab/actions/runs/53123591084)
at `ea60f28f` used the same order and archived writer on a different
[Linux host](hosted/machine.txt). Each measured process had its own
four-CPU, 512 MiB group with no swap. The driver and nginx shared those
CPUs outside the origin group. The [route controls](hosted/check.json)
also passed, with uploads split 27 and 29.

| Arm | Checked / 3,000 | Upload refusals | Start lag p99 | Scheduled p99 | nginx CPU | Origin CPU | Peak group | Recovery |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A1 | 2,994 | 6 | 10.25 ms | 28.55 ms | 27.61 s | 45.68 s | 148.13 MiB | 88 ms |
| B1 | 2,995 | 5 | 9.05 ms | 27.49 ms | 27.47 s | 46.43 s | 143.25 MiB | 304 ms |
| B2 | 2,997 | 3 | 10.28 ms | 26.89 ms | 27.75 s | 46.38 s | 148.63 MiB | 310 ms |
| A2 | 2,993 | 7 | 7.96 ms | 27.36 ms | 27.97 s | 45.81 s | 147.05 MiB | 86 ms |

All 12,000 steady turns started. Every lane checked at least 149 of
150 responses. The remaining 21 offers received an origin 503 on
upload. Both pooled runs had three active origin connections at the
first recovery observation, compared with one in each baseline run.
All returned to idle within five seconds. A fresh GET had already
completed within 52 ms of cutoff in every run. The longer recovery
measures time to idle. Codex reviewer `rc10_strict_review` independently
matched all 12,000 offers to nginx and reproduced the recorded scores.
The total nginx and origin
CPU time was 147.06 s for A and 148.04 s for B. Background work varied
even within one profile. Keep the negative local findings above. These
hosts differ in more than resource isolation.

The [capture](hosted/capture.json) pins the writer, library, nginx and
both configuration hashes. The [score](hosted/score.jsonl) replays
from the compressed records in that directory. The 223,117-byte
[original archive](https://github.com/davidfowl/wirelab/actions/runs/53123591084/artifacts/18394813155)
has SHA-256 `e93f78cdb54d02b1a630528e075163f92bbc86ab71eb3160038dda521a9320df`.

## Reproduce

Set `writer` to the archived [RC10 writer ZIP](../../../../evidence/server_build/b9923a21/resources/archives.csv)
and `out` to a new directory. The [capture](run.py) checks both DLLs,
archive, runtime and nginx before starting. For offline review only run
the final two commands. Replay of the local records returns 1.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
mkdir "$out"
for mode in check compare; do
  prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
    python3 -B -m bench.soak.origin.nginx.run "$mode" "$writer" "$nginx" "$out/$mode"
done
python3 -B -m unittest bench.soak.origin.nginx.test_profile
python3 -B -m bench.soak.origin.nginx.report
```

The separate [GitHub-hosted control](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-rollout.yml)
uses these commands for launch and offline replay.

```sh
gh workflow run origin-rollout.yml -R davidfowl/wirelab --ref main -f nginx_compare=true
python3 -B -m bench.soak.origin.nginx.report --hosted bench/soak/origin/nginx/hosted
```

It gives each measured origin its own
four-CPU, 512 MiB group with swap disabled. The driver remains on the
same runner. Keep failed artifacts. Neither control qualifies service
on [separate hosts](../split/).
