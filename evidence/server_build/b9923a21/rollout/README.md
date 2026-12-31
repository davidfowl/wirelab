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

## Did every process account for its own traffic?

**Yes.** In the [second 12-minute run](https://github.com/davidfowl/wirelab/actions/runs/53021348450)
the archived [RC9 app](../../5fcf11ef/load/dotnet.json) reported outcomes
on both sides of the switch to the same revised RC10 writer. nginx
sent 144,000 scheduled requests and four extra probes. The supervisor
sent six more GETs directly to check upload credit. All 144,010
exchanges completed. Each of the other ten counters stayed at zero on
each process.

| Process | nginx attempts | Direct credit checks | Completed | Peak RSS | Peak group charge |
|---|---:|---:|---:|---:|---:|
| First RC9 | 6,020 | 3 | 6,023 | 69.49 MiB | 39.39 MiB |
| RC10 | 126,000 | 2 | 126,002 | 71.29 MiB | 41.32 MiB |
| Fresh RC9 | 11,984 | 1 | 11,985 | 70.95 MiB | 40.78 MiB |

A global total would still balance if one process lost a completion
and another counted one twice. The [replay](replay.py) associates the
[nginx log](counted/traffic.json.gz) with the worker and port of each
process, then checks its own [drain report](counted/report.json).
The [controls](test_run.py) move one completion between the two RC9
processes and swap their reports. Both changes fail.

All 20 lanes completed 300 requests in each of 24 windows. Overall p99
from scheduled start to verified reply was 4.03 ms. The worst window
had p99 of 4.13 ms. The slowest small GET took 25.45 ms from dial.
A fresh GET completed 104.10 ms after the promotion reload and 103.83 ms
after the rollback reload. Both held uploads finished on their original
connections. The retiring processes returned all 32 MiB of credit and
exited 127.05 ms and 126.78 ms after their respective reloads.

Codex `cost_driver` independently matched all five archive entries,
replayed both runs and joined each client turn to its nginx worker,
port and status. All 41 process readings passed. The direct checks rely
on the observer and process totals. They have no separate HTTP trace.

This checks process accounting and continuity during the two switches.
The [machine](counted/machine.txt) hosted the driver, nginx and origins
on four shared CPUs. The [retirement trace](counted/switches.trace)
records order. The live driver checked payloads. The archive contains
timings and outcomes only. Neither fallback has release approval.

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

## What survives loss of the reload controller?

**The pending POST and a fresh GET both completed.** In one Linux
[private loopback run](takeover.json), the primary controller wrote the
replacement nginx configuration and requested a reload. Both controllers
held writers for the two probes' stdin pipes. Closing the last writer
requests shutdown. After one old worker exited cleanly we killed the
primary with SIGKILL. The standby owned the process handles throughout.

| Time from confirmed controller loss | What the standby observed |
|---:|---|
| 4.85 ms | Both origins remained alive. The master had reaped one old worker. The other still held the two-byte upload reservation. |
| 53.25 ms | A new worker served the GET through the replacement. |
| 53.62 ms | The uploader released the last byte on the original connection. |
| 62.90 ms | Both old workers had exited cleanly. The original POST returned the correct checksum. |
| 88.79 ms | The old origin had all 32 MiB of credit back and exited cleanly. |

The [driver](takeover.py) checked both pipe identities, the notices
from the same nginx master, one upstream attempt per probe, final
credit and outcome counts. It used the same revised RC10 build for
both processes. The [Vigil scenario](../../../../spec/vigil/supervisor_takeover.vigil)
matched all [nine marks](takeover.trace) in order. It caught early
retirement and loss of either standby writer. The ticks only order
observations. The table uses monotonic observation times.

The standby was already running, had both writers and could read the
master's log. This does not cover losing both controllers, a dead
master, a full accept queue, a production service manager or a
different fallback build. The local processes used four logical
processors, 96 MiB managed heap limits and 512 descriptors. These
observations do not qualify resource use or sustained traffic.

## Who owns an upload after cancellation?

On both [archived C# test adapters](cancellation.json), eight handlers
held eight 64 KiB uploads past a 150 ms grace period. All eight peers
closed and all eight tokens were cancelled. Each replacement refused
a new upload while still serving a health GET. Only after the old
handlers checked their original bytes and returned could all 512 KiB
be reused. Each adapter repeated this for 16 generations and then
drained a final successful wave.

Vigil judged 81 [generation marks](../../../../spec/vigil/generation_credit.vigil)
and seven [listener outcomes](../../../../spec/vigil/listener_outcomes.vigil)
per adapter. Six changed traces failed. Both copies also passed 18
[shared budget checks](../../../../tests/library/csharp/BodyBudgetChecks.cs)
including races between cancellation and a handler, producer or
pending terminal write. The [Early Hints checks](../../../../tests/library/csharp/EarlyHintsChecks.cs)
cover a suspended continuation. These tests use the same library
as the probe with controlled handlers and limits. The handlers
eventually return. The checks cannot guarantee termination of arbitrary
application code.

Codex `field_link` independently reviewed both local receipts from
`dd701d7f`. The reviewer matched the three recordings and checked
14 Vigil scenarios and eight altered traces. The review used the
retained files. It did not repeat the live runs.

## What is still open?

**Keep #10 open.** RC6 and RC9 are rehearsal partners. The release still needs
an approved fallback and the intended supervisor under deployment
pressure, including takeover with a full queue. Carry the archived
cancellation evidence only for the tested handler lifetimes.
The rehearsal checked a stateless fixture. It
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
The [second archive](https://github.com/davidfowl/wirelab/actions/runs/53021348450/artifacts/18353397050)
has 2,678,240 bytes and SHA-256
`110baa3d4c89b890922b08ae631f57e643d84647e4ae41004a815b9b9850f3ae`.
The [current workflow](../../../../.github/workflows/origin-rollout.yml)
uses [RC9](../../5fcf11ef/archives.csv) and
[writer-half-load.zip](../resources/archives.csv). The offline command
checks both runs against their respective inputs.

```sh
source env.sh
python3 -B -m evidence.server_build.b9923a21.rollout.replay
d=evidence/server_build/b9923a21/rollout
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$d/switches.trace" --unit ms
vigil/bin/vigil judge spec/vigil/worker_retirement.vigil "$d/counted/switches.trace" --unit ms
vigil/bin/vigil judge spec/vigil/origin_restart.vigil "$d/restart.trace" --unit ms
```

The [workflow](../../../../.github/workflows/origin-rollout.yml) verifies
both archives before starting. The [offline replay](replay.py) checks
the saved identities, turns, timing, worker routing, retirement order,
resource samples and counts. It relies on the live checks for actual
payloads, byte equality of the programs and worker exit notices.

## Repeat the local controls

Use observer [dd701d7f](https://github.com/davidfowl/wirelab/tree/dd701d7f),
the [C# kit](../reader/#repeat-on-the-kit), the revised writer ZIP
and the same nginx executable as above. Use a new directory for the
results. The [cancellation check](cancellation.py) compares the
recorded marks to the existing traces after removing the earlier
build identifiers, then judges the new recordings.

```sh
source env.sh
python3 -B tools/netns.py python3 -B -m evidence.server_build.b9923a21.rollout.cancellation \
  "$archives/dotnet.zip" > "$out/cancellation.json"
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
prlimit --nofile=512:512 python3 -B tools/netns.py python3 -B -m evidence.server_build.b9923a21.rollout.takeover \
  "$archives/writer-half-load.zip" "$nginx" "$out/takeover.json" > "$out/takeover.trace"
vigil/bin/vigil judge spec/vigil/supervisor_takeover.vigil "$out/takeover.trace" --unit ms
```
