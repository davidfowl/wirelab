[Server RC10](../) · [Operations #10](https://github.com/davidfowl/wirelab/issues/10) · [Earlier misses](../../97696b55/rollout/)

# Did promotion and rollback interrupt client traffic?

**All 144,000 scheduled requests completed.** The [12-minute rehearsal](https://github.com/davidfowl/wirelab/actions/runs/53009744499)
on 31 December 2026 used the [same C# library and writer](../resources/writer/measured.json)
as the resource decision. nginx started on RC6, switched to RC10 and
then switched back to a fresh RC6 process. No scheduled turn was
skipped, refused, retried or lost. The clients checked response bytes
and upload checksums. Overall p99 from scheduled time through body
verification was 4.98 ms. The worst of 24 windows had p99 of 5.16 ms.
The slowest small GET took 33.18 ms from its actual start.

| Direction | Reload to first probe reply on replacement | Reload to old process exit | Steady replies during switch |
|---|---:|---:|---:|
| RC6 → RC10 | 105.92 ms | 136.59 ms | 29 |
| RC10 → fresh RC6 | 106.31 ms | 137.25 ms | 29 |

The [driver](run.py) started replacements at 30 and 660 seconds.
At each switch a client held the second byte of an extra POST until
one old worker retired and the new origin answered a fresh GET. The
old process had to finish the POST and return all 32 MiB of upload
credit. The supervisor waited for two distinct graceful worker exits
before ending the old process. [Vigil](../../../../spec/vigil/worker_retirement.vigil)
matched both [event orders](switches.trace). Its ticks represent order.
The table uses the [observed times](report.json).

## Which origin did the work?

The [turns and nginx attempts](traffic.json.gz) include one scheduled
clock at 200/s and four extra probes. Twenty lanes each checked 300
requests per 30 seconds. Each client dialed a fresh connection. The
mix was 70% small GETs, 15% downloads and 15% fixed or chunked uploads.
RC10 counted 126,007 completions including two direct credit checks.
All its other outcome counters were zero. RC6 lacks these counters.

| Process | nginx attempts | Highest recorded RSS | Peak group charge | CPU through last reading |
|---|---:|---:|---:|---:|
| First RC6 | 6,020 | 68.65 MiB | 38.69 MiB | 4.14 s |
| RC10 | 126,005 | 68.84 MiB | 39.05 MiB | 60.48 s |
| Fresh RC6 | 11,979 | 69.26 MiB | 39.30 MiB | 6.95 s |

All three processes ran in separate 512 MiB groups with swap disabled,
a 96 MiB GC heap limit and 512 descriptors. They shared the same
four CPUs with nginx, the driver and the observer. Across 41 readings
the observer checked process and group identity. During each switch it
sampled both processes at readiness, while holding the POST, after
the fresh GET and after both old workers exited. The largest sum of
two RSS readings was 108.52 MiB. Readings in each pair were sequential.
They cannot bound the instantaneous combined peak.

## Does the revised app still distinguish failures?

Two separate local checks used the same writer archive on private
loopback with .NET 11, four logical processors exposed to the runtime,
the 96 MiB GC heap limit and the descriptor limits above. These checks
ran outside the hosted resource groups.

- [Restart](restart.json). A failed bind left the existing listener and
  first upload intact. Killing the origin interrupted the next upload.
  nginx returned one 502 with no retry. A fresh POST completed 248.46 ms
  after confirmed exit. Vigil matched all [nine events](restart.trace).
- [Refusals](refusals.json). With 56 uploads held, nginx rejected the
  next GET locally. The origin counted zero overloads. With eight 4 MiB
  reservations held directly at the origin, the next proxied POST got
  an upstream 503. The origin counted one overload. Each test completed
  a fresh request and returned all credit.

## What is still open?

**Keep #10 open.** RC6 is a rehearsal partner. The release still needs
an approved fallback and the intended supervisor under deployment
pressure, including supervisor loss, cancellation races and handlers
that ignore cancellation. This run checked a stateless fixture. It
cannot establish durable application effects, downstream reuse or
[separate-host service](../../../../bench/soak/origin/split/). The
background stalls, resets and bursts in the service trial were absent.
A 12-second local control with simulated resource readings completed
both switches but failed the offer and latency limits. Its exit was 1.

## Replay

Codex reviewers `review24` and `rollout24` independently replayed the
[hosted archive](https://github.com/davidfowl/wirelab/actions/runs/53009744499/artifacts/18349061320).
Its 2,682,087 bytes have SHA-256
`1118832e7fb01a08a309e31e72c3c1e7c9d288d8e8acc859b30bcf04d631dad5`.
The [machine record](machine.txt) pins the observer, nginx and both ZIPs.
Keep the [RC6 archive](../../1b9c934e/archives.csv) and
[writer-half-load.zip](../resources/archives.csv) for new live checks.

```sh
source env.sh
python3 -B -m evidence.server_build.b9923a21.rollout.replay
d=evidence/server_build/b9923a21/rollout
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$d/switches.trace" --unit ms
vigil/bin/vigil judge spec/vigil/origin_restart.vigil "$d/restart.trace" --unit ms
```

The [workflow](../../../../.github/workflows/origin-rollout.yml) verifies
both archives before starting. The [offline replay](replay.py) checks
the saved identities, turns, timing, worker routing, retirement order,
resource samples and counts. It relies on the live checks for actual
payloads, byte equality of the programs and worker exit notices.
