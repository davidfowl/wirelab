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

Before starting, pin candidate and rollback application hashes, runtime
versions, nginx binary and configuration, upstream reuse and timeouts.
Start with HTTP/1.1 on both legs, no caching, retries or buffering.
Count latency through connection setup. Keep the origin's management
queries separate from application traffic. A quiet client at the edge
may still leave an upstream connection idle in nginx.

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
python3 -B -m unittest bench.soak.origin.test_limits bench.soak.origin.test_demand bench.soak.test_paced
python3 -B -m bench.soak.origin.demand "$record" --rate 200
```

The [scorer](demand.py) reads one server's [paced JSONL](../paced.py).
Use 100 for half load. It reconciles each lane and the total, checks the
reported p99, verifies window order and requires the final driver record.
An exit of 0 covers these checks alone. Exit 1 reports misses and 2
means unreadable evidence. All three [earlier short trials](../arrivals/)
still fail, including the 111 unsent offers.

**Still needed for [release](../../../docs/READINESS.md#how-to-qualify-one-deployment).**
The current driver connects directly over loopback. It cannot establish
the nginx path, independent hosts, sustained windows or recovery from
the scheduled cutoff. It records aggregate percentiles. Retain individual
timings for independent replay. Set queue, descriptor and allocation
budgets for the actual application before a qualifying run. The two
checks above cannot approve a release.
