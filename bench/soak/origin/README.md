[Mixed workload](../) / [Sustained load #9](https://github.com/davidfowl/wirelab/issues/9)

# What should a small origin behind nginx sustain?

**Selected target** — HTTP/1.1 behind nginx, four vCPUs and 512 MiB per
origin. **Open decision** — the service budgets below are a proposal.
They give the three implementations the same demand and headroom.
No candidate has qualified. This page authorizes no deployment.

## Where do we measure?

```text
separate driver host       nginx                 one origin at a time
scheduled → checked   →    upstream attempt  →   admission → handler → reply
                           own CPU and RSS       4 vCPUs, 512 MiB, fixed admission
```

Measure nginx separately. Count a successful request only when the driver
checks the whole response. A proxy can generate a 100 before the origin
admits an upload. Record origin admission independently. [All twelve
POSTs returned 200](../../../comparison/duplex/#what-changed-behind-nginx)
even though six failed their application checks. This profile puts
required upload data in the body. It makes no promise about forwarding
request trailers.

Use the [mixed workload](../#workload) with 20 steady lanes, slow peers,
stalled downloads, disconnects and bursts counted separately. Keep the
[fixed schedule](../arrivals/) and its 70/15/15 mix of small GETs,
downloads and uploads. Use 64 workers or connection slots as appropriate,
32 MiB of upload credit and a 4 MiB body limit. Record both workers and
connections. The [Rattle adapter](../../../src/rattle/checks/soak.rs)
can keep 512 connections with 64 workers. The [C# adapter](../csharp/Program.cs)
sets a 64-connection cap. Equal worker counts alone cannot make those
limits equivalent.

Before starting, [verify the load apps](../../../evidence/server_build/#which-program-receives-the-mixed-traffic)
from the selected build. Pin candidate and rollback application hashes, runtime
versions, nginx binary and configuration, upstream reuse and timeouts.
Start with HTTP/1.1 on both legs, no caching, retries or buffering.
Count latency through connection setup. Keep the origin's management
queries separate from application traffic. A quiet client at the edge
may still leave an upstream connection idle in nginx.

## Can nginx send 100 when the origin is full?

**Yes.** On C#, Blood and native Rattle a downstream client saw
`100 Continue` twice. The first upload ended in 503, the second in
200. Each had exactly one upstream attempt. All three origins drained.
[Records](admission.jsonl) include both final statuses from the nginx
log, in upstream then downstream order.

| Step | Client sees | Free origin upload credit |
|---|---|---:|
| Start | | 4 MiB |
| Direct chunked upload sends one of eight bytes | 100 | 0 |
| Fixed eight-byte POST through nginx | 100 then 503, empty body | 0 |
| Direct upload finishes | 200, length and checksum match | 4 MiB |
| Identical new POST through nginx | 100 then 200, length and checksum match | 4 MiB |

The [configuration](nginx.conf.in) removes `Expect` on the upstream
leg. The client can start sending without the origin granting any
credit. [RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
describes the roles of proxies and origins. For this profile, count
the first proxied offer as a refusal and the second as checked. A local
nginx 503 with no upstream attempt cannot establish an origin refusal.
The [direct driver](../run.py) expects a refusal before 100. Keep that
check on direct connections.

On 30 December 2026 [80e4975e](https://github.com/davidfowl/wirelab/commit/80e4975eb8fc0aabf3c21b0e7d8998b2687c49a7)
ran the [check](admission.py) once per [earlier adapter](../arrivals/SHA256SUMS)
with nginx 1.31.12, eight workers and the minimum 4 MiB budget.
Each exited 0. Each direct credit query checked the response body.
The proxy used fresh connections. Only the direct holder was chunked.
These are functional observations on the #471 programs. They cannot
qualify RC4, establish the instant of origin admission or measure load.

With the [soak applications](../progress/#repeat) built, set `nginx`
to the executable and run from the repository root.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
for server in 'C#' Blood Rattle; do
  python3 -B tools/netns.py python3 -B -m bench.soak.origin.admission "$server" "$nginx"
done
python3 -B -m unittest bench.soak.origin.test_admission
vigil/bin/vigil check spec/vigil/proxy_continue.vigil
```

[Offline controls](test_admission.py) reject incomplete replies,
incorrect bodies and missing or mismatched upstream attempts.
[Vigil](../../../spec/vigil/proxy_continue.vigil) models one holder
and two serial offers. It catches counting a 100 as admission or
success. Its ticks order events. The model has no measured delays
or connection to build traces.

## Proposed limits

| Per origin | Decision |
|---|---|
| Steady offers | 100/s at half load and 200/s at target. Check at least 99% overall and 95% on **each** lane in every 30 seconds. |
| Misses | Zero skipped, unattempted, failed or wrong steady exchanges. Only explicit upload refusals may consume the remaining 1%. |
| Latency | Mixed checked p99 at most 100 ms from scheduled time through body verification. Keep the existing two-second limit on every small GET. Report generator lateness separately. |
| CPU | At most 90 origin CPU-seconds in 30 seconds, leaving one core on average. At target, 90 seconds divided by 5,940 checked gives at most 15.16 ms per checked steady reply including background work. |
| Memory | Peak group charge at most 384 MiB, leaving 128 MiB. No swap or memory pressure events. Also retain the [existing RSS limits](../run.py) of 176 MiB for C# and startup plus 64 MiB for Blood and native Rattle. Quiet growth at most 10%. |
| Recovery | Within five seconds of the scheduled cutoff, observe an empty queue, all credit returned, sockets back at baseline and a verified fresh GET. Retain the existing thread recovery checks separately. |

At target, 6,000 offers split into 4,200 small GETs, 900 downloads and
900 uploads. At least 5,940 must succeed and each lane needs 285 of 300.
One lane's next offer is due after 100 ms. A fast p99 can hide an entire
missed start or repeated refusals, so the counts must pass separately.

Use 20 windows per tier and three fresh starts per server. Rotate the
order. Include a 400/s stress tier and retain all misses. This is twice
the target. Actual saturation still needs measurement. Keep arrivals
continuous for a sustained trial and measure recovery separately after
cutoff. Repeat during drain and rollback. The historical soak pauses
between periods and can force a collection. Keep it as a regression test.

## Check the origin before offering work

On the host, use a fresh Linux cgroup v2 leaf containing just the origin.
Run the observer from outside that group. The proposed setup pins four
effective CPUs and four cores of quota with swap disabled. The
[reader](limits.py) only reads process and cgroup files. It opens no
sockets and changes no settings.

```sh
python3 -B -m bench.soak.origin.limits "$origin_pid"
```

Stop before load on exit 1 (mismatch) or 2 (incomplete observation).
Save the JSON before, during and after traffic while the process lives.
A matching snapshot checks the visible hierarchy and main thread's
CPU affinity at that instant. Check hidden ancestors, other threads,
competing workloads and machine separation on the host. A namespace
can hide a tighter limit. Record changes in CPU time and throttling.
Group peak includes charged memory beyond process RSS. Use a fresh
group so peaks and pressure counters belong to one run.

On 30 December 2026 the observer rejected the shared development shell
with exit 1. The CPU quota was 400,000 µs per 100,000 µs, but the group
had five effective CPUs, 22 processes, a 16 GiB ceiling, unlimited swap
allowance and prior memory pressure. This was a negative control.
No origin was launched.

## Score the steady offers offline

```sh
python3 -B -m unittest bench.soak.origin.test_limits bench.soak.origin.test_demand bench.soak.origin.test_replay bench.soak.test_paced
python3 -B -m bench.soak.origin.demand "$record" --rate 200
```

The [scorer](demand.py) reads one server's [paced JSONL](../paced.py).
Use 100 for half load. The [replay](replay.py) rebuilds the counts
and two nearest-rank percentiles from [individual turns](../arrivals/#which-start-windows-expired).
Start lag includes every attempt. Scheduled-to-checked latency includes
only successes. Replay checks the two-second limit for every steady
small GET from the start decision through verification, including the
driver's dispatch overhead. A single late completion can escape p99.
The scorer checks window order and requires integer counts in the
final driver record. It does not verify recovery rows. Exit 0 covers these checks alone. Exit 1 reports
misses or historical summaries without timings. Exit 2 means unreadable
or inconsistent evidence. All three [earlier short trials](../arrivals/)
still fail, including the 111 unsent offers.

**Still needed for [release](../../../docs/READINESS.md#how-to-qualify-one-deployment).**
The current driver connects directly over loopback. It cannot establish
the nginx path, independent hosts, sustained windows or recovery from
the scheduled cutoff. Set queue, descriptor and allocation
budgets for the actual application before a qualifying run. The two
checks above cannot approve a release.
