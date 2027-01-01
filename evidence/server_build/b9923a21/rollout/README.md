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

## What survived controller loss at capacity?

Two different queues need separate checks. The [trial plan](../../../../bench/soak/origin/observer/trials.md)
pins the archived RC9 and RC10 applications, libraries and nginx. These
tests ran on private Linux loopback on 1 January 2027 with .NET 11.0.1.
These are individual observations, with no cgroup or sustained-load verdict.

### nginx at the 56-request limit

The [driver](pressure.py) at `a44bcd93` held one POST on the old worker
and 55 on the replacement workers. nginx rejected the next GET locally
with 503 both before and after the primary controller died. After one
replacement POST finished, a new GET reached the new origin. Only then
did the client finish the old POST. All 112 uploads across the two runs
returned the expected checksums. Each origin returned all 32 MiB of
credit and exited cleanly.

| Direction | Loss to fresh GET reply | Loss to old origin exit | Local refusals |
|---|---:|---:|---:|
| RC9 → RC10 writer | 17.83 ms | 55.10 ms | 2 |
| RC10 writer → RC9 | 10.01 ms | 36.51 ms | 2 |

The [receipt](pressure.json) includes every upstream attempt, process
outcome counts and monotonic observations. The only change to the earlier
nginx route was the log level for expected limit refusals. Vigil matched
the same nine [takeover marks](pressure.trace) in each direction. The
[replay tests](test_pressure.py) separately check routing, overload,
identity and accounting. Neither test models the production supervisor.

### Linux with a full accept queue

A fresh health check passed after **all eight** handovers. It missed the
loss of every queued request when the supervisor closed and rebound the
listener.

The [library check](activation.py) at `f3c1bffe` uses the existing
[handover test](../../../../tests/library/activation/failover/pressure.py).
It builds one single-slot test adapter against the archived RC9 library
and runs the same adapter with each of the two archived libraries. The
adapter bypasses nginx and the measured writer. Linux reported two queued
connections at backlog one. A further connection remained in SYN_SENT
for at least 100 ms. The primary exited after drain acknowledgement.

| Standby action | Admitted POST completed | Original queued GETs served | Fresh GET served |
|---|---:|---:|---:|
| Keep the listener | 4/4 | 8/8 | 4/4 |
| Close and rebind | 4/4 | 0/8, all reset | 4/4 |

The [receipt](activation.json) records both directions twice with the
control order reversed, including the adapter and library hashes before
and after. The small queue exercises the library contract. It does not
establish what happens to nginx's own listen queues in deployment.

### What happened to the 1,024 queued GETs?

**All 2,048 clients received their own reply.** In each direction one
POST stayed on the retiring origin and 55 filled the remaining nginx
places. Nine direct uploads received 100 Continue, filling the replacement's
64 slots. A helper then sent 1,024 uniquely tagged GETs directly to the
replacement. The same listener descriptor and inode survived the loss of
the primary reload controller. The standby already held both stdin writers.

| From confirmed controller exit | All queued replies checked | Fresh GET via nginx | Retiring origin stopped |
|---|---:|---:|---:|
| RC9 → RC10 writer | 203.602 ms | 228.711 ms | 253.821 ms |
| RC10 writer → RC9 | 229.746 ms | 264.278 ms | 297.345 ms |

Both `/proc` and `ss` reported 0 → 1,024 → 1,024 → 0 pending
connections. The middle readings bracketed controller loss. Listen drops
and overflows stayed at zero. After releasing the nine direct uploads,
the helper checked status, length, tag and EOF on every original socket
without retry. nginx refused an extra GET locally on either side of
the loss. Both processes drained and returned all upload credit.

**Exit 3.** On this kernel `ss` reported zero for the listener's effective
limit. The observed depth matched the configured backlog. Saturation
remains unconfirmed. This check covers the application's queue on private
loopback. The [proxy queue check](#what-waited-on-the-nginx-listeners)
covers a separate set of waiting connections.

[Capture a9d21aab](https://github.com/davidfowl/wirelab/commit/a9d21aab61accfab465408911e7fe7886bdb5daf)
used the [pinned inputs](../../../../bench/soak/origin/observer/trials.md).
The helper alone kept 2,048 descriptors. nginx, controllers and origins
ran with a 512 limit. The largest replacement reading was 115.
The [receipt](backlog.json) has SHA-256
`c06a5bf6f72d7ed905206d067c79aad0ab849d082ed0de8648da81166c6adccd`.
Codex reviewer `rc10_strict_review` independently reproduced exit 3
and both [traces](backlog.trace). [Vigil](../../../../spec/vigil/backlog_takeover.vigil)
checked event order over 48 states and caught five mutants. Its
`vacancy` mark records the start of releasing uploads. Actual admission
is established by the replies.

### Could a second kernel confirm the listen limit?

**Yes.** On [GitHub-hosted Ubuntu](https://github.com/davidfowl/wirelab/actions/runs/53122453152)
the limit and the observed depth both reached 1,024 on both switches.
All 2,048 original GETs passed. Listen drops and overflows stayed at
zero. Capture and replay exited 0 with the same event order as the
local run. This was a separate observation, with no change to the local
exit 3. The test never tried to enqueue an extra connection beyond 1,024.

| From confirmed loss | All queued replies checked | Fresh GET via nginx | Retiring origin stopped |
|---|---:|---:|---:|
| RC9 → RC10 writer | 164.653 ms | 191.118 ms | 208.291 ms |
| RC10 writer → RC9 | 174.872 ms | 205.950 ms | 223.149 ms |

The [12 readings](hosted-backlog/backlog.json) cover readiness, queued
clients and drain in four distinct 512 MiB groups with no swap. The four
CPUs were shared. The largest group peak was 15,908,864 bytes. The largest
reported process high water was 45,628 KiB. Each replacement had 115
descriptors while queued. [Machine and inputs](hosted-backlog/machine.txt)
record observer `7df10e0b` and the three input hashes. The 12,129-byte
[archive](https://github.com/davidfowl/wirelab/actions/runs/53122453152/artifacts/18394611904)
has SHA-256 `30140f033cbf2d6c0c5a3c6a20bb62c18d48ab3f5d0e941955ca05b414650a28`.

### What waited on the nginx listeners?

**All 40 queued GETs completed on their original connections.** In
[#522](https://github.com/davidfowl/wirelab/issues/522) the frozen route
used two nginx workers with `reuseport`. They listened at the same
address with two different kernel queues. A single count of 20 could
hide a change in either queue.

The [driver](proxy_queue.py) held an old POST across reload and paused
the two replacement workers after one retiring worker exited. One GET
per steady lane waited for accept. The standby compared the two
master-owned listener inodes and their individual depths immediately
before and after primary controller loss. Both queues started and ended
empty. After resuming the workers, the driver checked all 20 response
bodies, then checked a fresh GET before releasing the old POST.

| Direction | Queue depths before → after loss | All 20 checked | Old process stopped |
|---|---|---:|---:|
| RC9 → RC10 writer | 10 + 10 → 10 + 10 | 383.12 ms | 486.53 ms |
| RC10 writer → RC9 | 11 + 9 → 11 + 9 | 82.23 ms | 131.50 ms |

Times start at confirmed primary exit. They include the controlled
pause and observer work. These two observations cannot rank latency.
The [record](proxy_queue.json) retains the worker and upstream for each
attempt. Each direction had 22 nginx attempts, four direct credit checks,
26 origin completions and two clean exits. All 32 MiB of credit returned.
The live driver verified the bytes. [Replay](test_proxy_queue.py) checks
the recorded identities, counts, routes and order.

[Vigil](../../../../spec/vigil/proxy_queue.vigil) models one set of
20 waiting clients across the two queues. It matched 14 ordered
[marks](proxy_queue.trace) in each direction and detected a discarded
queue, a repeated client identity and an early resume. Ticks record
order only. This Linux 6.18.64 loopback check used four shared CPUs,
.NET 11.0.1, 96 MiB heaps and 512 descriptors. It did not fill the
proxy queues, use isolated cgroups or exercise a deployment supervisor.

Reproduce with [the archived inputs](../../../../bench/soak/origin/observer/trials.md)
and a fresh output directory. The capture used observer `e1a4e3a7`.

```sh
source env.sh
module=evidence.server_build.b9923a21.rollout
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m "$module.proxy_queue" "$rc9" "$writer" "$nginx" "$out/proxy_queue.json" > "$out/proxy_queue.trace"
```

To replay offline from the repository root, use the committed record.

```sh
module=evidence.server_build.b9923a21.rollout
d=evidence/server_build/b9923a21/rollout
python3 -B -m "$module.proxy_queue" --replay "$d/proxy_queue.json" | cmp - "$d/proxy_queue.trace"
python3 -B -m unittest "$module.test_proxy_queue"
vigil/bin/vigil judge spec/vigil/proxy_queue.vigil "$d/proxy_queue.trace" --unit ms
```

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

## Did steady requests survive controller loss?

**All 12,000 scheduled responses checked out.** In [#519](https://github.com/davidfowl/wirelab/issues/519)
the [driver](paced_loss.py) ran one 30-second window per direction at
200 requests/s. Each window used fresh downstream connections. At 15 s it
held a two-byte POST open, requested a reload and killed the primary
controller after the first old worker retired. The standby checked the
old upload reservation and waited a fixed 200 ms before probing the
replacement and releasing the upload. No client success could shorten
or extend the measurement window.

| Direction | Scheduled p99 | Replies during switch | Exchanges entirely within 200 ms of takeover | Lanes making progress |
|---|---:|---:|---:|---:|
| RC9 → RC10 | 33.10 ms | 71 | 39 | 20/20 |
| RC10 → RC9 | 64.32 ms | 72 | 38 | 20/20 |

The third column counts replies between the reload request and the old
process exit. The fourth requires both the start and the checked reply
on the replacement within the fixed interval. All 40 turns scheduled
in each interval eventually completed. The [replay](test_paced_loss.py)
also requires each lane to complete work on the previous generation
before reload and on the new one after retirement.

**The 18 responses over 100 ms in the rollback trial were all scheduled
before the reload.** The slowest took 127.87 ms from its due time at
10.415 s. The 100 ms budget applies to p99. A single pair cannot establish
a latency difference between the versions.

The [receipt](steady.json.gz) joins 12,004 nginx attempts, including
four probes, to the worker, origin and request. Eight direct credit
checks bring the four origins' total to 12,012 completions. The two pending POSTs
returned the correct checksums and all credit returned. [Vigil](../../../../spec/vigil/supervisor_takeover.vigil)
matched both [event orders](steady.trace). The clock and per-lane
progress checks are empirical. Codex `rc10_strict_review` independently
replayed both traces and checked the timing and routing counts.

Observer [41515030](https://github.com/davidfowl/wirelab/commit/4151503017fba9b1d268b1c21ea25ff3bff4e685)
used the [same nginx configuration as the pressure test](pressure.py)
and shared four logical CPUs with the driver. The 96 MiB heap and 512
descriptor limits applied. This local run lacked a dedicated 512 MiB
cgroup. It exercises the rehearsal controllers with both origins already
running. The full queue was exercised separately.

Use the [archived inputs](../../../../bench/soak/origin/observer/trials.md)
and a new output directory. For offline replay alone, skip the capture
and decompress the committed receipt into the new directory.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
module=evidence.server_build.b9923a21.rollout
prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m "$module.paced_loss" "$rc9" "$writer" "$nginx" "$out/steady.json" > "$out/steady.trace"
```

```sh
module=evidence.server_build.b9923a21.rollout
d=evidence/server_build/b9923a21/rollout
gzip -dc "$d/steady.json.gz" > "$out/recorded.json"
python3 -B -m "$module.paced_loss" --replay "$out/recorded.json" | cmp - "$d/steady.trace"
vigil/bin/vigil judge spec/vigil/supervisor_takeover.vigil "$d/steady.trace" --unit ms
python3 -B -m unittest "$module.test_paced_loss"
```

### What if the primary dies before it replies?

**Both handoffs completed. Both traffic windows failed.** The previous
test waited for the primary to report a clean worker exit. Killing the
primary before that message left the receiver with `EOFError`. In
[#528](https://github.com/davidfowl/wirelab/issues/528) the [primary](early_loss.py)
signals nginx and immediately kills itself. The [standby](../../../../bench/rollout/receipts/reload/standby.py)
waits for the process sentinel, checks that no reply arrived and reads
the master's worker notices. Resending the reload could create another
generation. The replay requires one observed SIGHUP from the primary
and exactly two replacement workers.

| Local 30 s window at 200/s | Checked | Skipped | Skips due during switch | Due-to-check p99 |
|---|---:|---:|---:|---:|
| RC9 → RC10 writer | 5,961 | 39 | 0 | 112.26 ms |
| RC10 writer → RC9 | 5,983 | 17 | 2 | 149.43 ms |

All attempts checked out. The driver skipped 37 starts on busy lanes
and 19 late starts. The switch runs from the request to reload through
the old origin's exit. Timing alone cannot explain the skips. Both
windows missed the zero-skip rule and 100 ms p99 budget. The driver,
nginx and origins shared four CPUs without dedicated 512 MiB cgroups.
Disentangling driver and service delays needs separate hosts.

Both controllers inherited both writers. The standby preserved the
pending POST, saw all 20 lanes progress on the replacement within
200 ms of takeover and waited for both clean worker exits before
closing the old writer. Both uploads returned the expected checksum
and all credit returned. In the [Vigil model](../../../../spec/vigil/early_takeover.vigil)
`first` marks when the standby discovered the first retirement. The
worker could already have exited. The [two traces](early.trace)
establish observation order only. RC9 remains a rehearsal partner.
The deployment supervisor, fallback and sustained operation remain open.

[Observer b890cba3](https://github.com/davidfowl/wirelab/commit/b890cba3defc8412e4536ff6c275c9bad4413bd3)
used the same inputs and limits as the preceding run. The capture command was

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
module=evidence.server_build.b9923a21.rollout
prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m "$module.early_loss" "$rc9" "$writer" "$nginx" "$out/early.json" > "$out/early.trace"
```

The [original receipt](early.json.gz) records a final `ValueError`
because the pair failed validation after both captures. The
[tests](test_early_loss.py) pin the uncompressed hash, require that
failure, reconstruct both scores and check the event order independently.
Strict replay below must exit nonzero with `scheduled traffic miss`.

```sh
module=evidence.server_build.b9923a21.rollout
d=evidence/server_build/b9923a21/rollout
python3 -B -m unittest "$module.test_early_loss"
vigil/bin/vigil judge spec/vigil/early_takeover.vigil "$d/early.trace" --unit ms
gzip -dc "$d/early.json.gz" > "$out/recorded-early.json"
python3 -B -m "$module.early_loss" --replay "$out/recorded-early.json"
```

### Can one standby survive both controller failures under sustained traffic?

The [supervised trial](supervised.py) keeps one nginx master and a
single 720-second schedule. At 30 s it starts the RC10 writer and at
660 s a fresh RC9. A [new primary](../../../../bench/rollout/receipts/reload/controller.py)
inherits the two origin stop pipes at each switch. It installs the route,
signals the master and dies before acknowledging the change. The standby
keeps the writers throughout. The RC10 writer's pipe must be the same at
both switches. The master must record exactly one reload from each primary.

The trial keeps all 24 service windows, the three 512 MiB groups and the
usual [resource checks](samples.py). Each lane must complete a request
on the outgoing generation before the switch, start and complete one
on the replacement in the first 200 ms of takeover and complete another
started after the old origin stops. A missed lane fails capture and replay.
The [earlier failed windows](#what-if-the-primary-dies-before-it-replies)
remain separate. The standby is already running. Its restart, loss of the
nginx master, the approved fallback and an independent driver are outside
this trial.

The local smoke test starts three real origins in turn. It checks the
two POSTs, two fresh GETs, pipe ownership, exit notices and credit.
It supplies no steady offers or cgroup measurements. Use the same three
inputs as the preceding capture.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
module=evidence.server_build.b9923a21.rollout
prlimit --nofile=512:512 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m "$module.test_supervised" "$nginx" "$rc9" "$writer" > "$out/smoke.trace"
vigil/bin/vigil judge spec/vigil/early_takeover.vigil "$out/smoke.trace" --unit ms
```

For the full GitHub-hosted run, select only `supervised` in the
[rollout workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-rollout.yml).
Keep the run SHA, attempt and original artifact even on failure. Match
`machine.txt` to the reviewed commit and run ID before using the
downloaded directory as `results`. Replay requires the first attempt.

```sh
python3 -B -m evidence.server_build.b9923a21.rollout.supervised --replay "$results" > "$out/replayed.trace"
cmp "$out/replayed.trace" "$results/supervised.trace"
vigil/bin/vigil judge spec/vigil/early_takeover.vigil "$out/replayed.trace" --unit ms
```

### Could the original download finish after control passed to the standby?

RC9 allocated a writer for each 16 KiB segment. The [revised RC10
app](../resources/writer/) uses one writer for the response and advances
its offset after each awaited write. The earlier upload handoff never
forced that writer to wait.

The [driver](download.py) requests a 33,554,469-byte response, leaving a
37-byte final segment. After reading the headers, the client waits for
nginx to reload, the primary controller to die, the standby to take over
and a fresh GET to reach the replacement. It then checks byte `i` against
`i % 251` and requires EOF on the original connection. Both workers must
retire cleanly before the standby stops the old origin. The two-second
application deadlines stay in effect.

A nonempty send queue alone could contain the entire rest of the body.
The observer checks the same retiring process, descriptor, inode and TCP
endpoints just before and after controller loss. On both readings it
requires positive `bytes_acked` and `Send-Q` with their sum below the body
size. The counters include headers, making that test conservative. This
samples the transport twice. It cannot identify a suspended C# callback
or establish continuous blockage.

**Local exit 1.** Both bodies and EOF checked out. The kernel omitted
`bytes_acked` four times. The [original record](download.json) retains
those nulls and the failed validation. Never substitute zero. No separate
resource groups were used for that control.

**[Hosted exit 0](https://github.com/davidfowl/wirelab/actions/runs/53184365441).**
Each origin had four shared CPUs and a fresh 512 MiB group with no swap.
The [two switches](hosted-download/download.json) retained the same
counters across each loss. Times start at confirmed primary exit.

| Retiring app | Acknowledged bytes | Send queue | Fresh GET | Full body and EOF | Origin stopped |
|---|---:|---:|---:|---:|---:|
| RC9 | 7,009,521 | 4,153,730 | 44.52 ms | 106.81 ms | 128.91 ms |
| RC10 writer | 7,113,316 | 4,153,783 | 36.82 ms | 89.62 ms | 111.77 ms |

The [machine record](hosted-download/machine.txt) identifies both
archives, nginx and the harness at `b450a8ea`. The [4,694-byte ZIP](https://github.com/davidfowl/wirelab/actions/runs/53184365441/artifacts/18419607955)
has SHA-256 `58f4ed7b03a744fda44521d836da606ed2014d78c0b045885295a39fdb84867a`.
[Vigil](../../../../spec/vigil/download_takeover.vigil) explored 83
states, caught six mutants and matched both [12-mark orders](download.trace).
The model checks order with logical ticks. The driver checks the bytes,
TCP readings, worker identities and drain. This exercises a rehearsal
standby, one download per direction and no sustained background traffic.

```sh
d=evidence/server_build/b9923a21/rollout
module=evidence.server_build.b9923a21.rollout.download
python3 -B -m "$module" --hosted --replay "$d/hosted-download/download.json" | cmp - "$d/download.trace"
python3 -B -m unittest evidence.server_build.b9923a21.rollout.test_download
vigil/bin/vigil judge spec/vigil/download_takeover.vigil "$d/download.trace" --unit ms
# The retained local observation still fails with missing bytes_acked.
python3 -B -m "$module" --replay "$d/download.json"
```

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
The [current workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-rollout.yml)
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

The [workflow](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-rollout.yml) verifies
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

For the two capacity checks set `rc9` to RC9's load-dotnet.zip and
`writer` to RC10's writer-half-load.zip. Use the same nginx and environment
as above, a new output directory and an absolute path for each archive.

```sh
module=evidence.server_build.b9923a21.rollout
prlimit --nofile=512:512 python3 -B tools/netns.py python3 -B -m "$module.pressure" \
  "$rc9" "$writer" "$nginx" "$out/pressure.json" > "$out/pressure.trace"
python3 -B tools/netns.py python3 -B -m "$module.activation" \
  "$rc9" "$writer" "$out/activation.json"
```

To replay the committed observations offline, start at the repository root.

```sh
module=evidence.server_build.b9923a21.rollout
d=evidence/server_build/b9923a21/rollout
python3 -B -m "$module.pressure" --replay "$d/pressure.json" | cmp - "$d/pressure.trace"
vigil/bin/vigil judge spec/vigil/supervisor_takeover.vigil "$d/pressure.trace" --unit ms
python3 -B -m "$module.activation" --replay "$d/activation.json"
python3 -B -m unittest "$module.test_pressure" "$module.test_takeover"
```

Codex reviewer `clock_bounds` independently replayed both receipts,
checked the build identities and reconciled all 118 nginx entries.
The review covered the recordings and the two Vigil traces. It did
not launch another pair of origins.

For the 1,024-client check use the same archive variables, heap and
processor settings as above. Capture once in a fresh directory. The
second block replays the stored observation without starting a server.

```sh
prlimit --nofile=2048:2048 python3 -B tools/netns.py taskset -c 0-3 \
  python3 -B -m evidence.server_build.b9923a21.rollout.backlog \
  "$rc9" "$writer" "$nginx" "$out/backlog.json" > "$out/backlog.trace"
```

```sh
module=evidence.server_build.b9923a21.rollout
d=evidence/server_build/b9923a21/rollout
status=0
python3 -B -m "$module.backlog" --replay "$d/backlog.json" > "$out/replay.trace" || status=$?
test "$status" = 3
cmp "$out/replay.trace" "$d/backlog.trace"
vigil/bin/vigil judge spec/vigil/backlog_takeover.vigil "$d/backlog.trace" --unit ms
python3 -B -m unittest "$module.test_backlog"
```

The [hosted check](https://github.com/davidfowl/wirelab/blob/d51511ae8699eb29d245fb567d4023be4c765568/.github/workflows/origin-rollout.yml)
selects just the handoff on Ubuntu 24.04. Inspect `backlog-handoff-1`,
including `exit.txt`, even on failure. Each process has a fresh cgroup.
The default workflow still runs the paced rehearsal. The last two
commands below replay the hosted result offline.

```sh
gh workflow run origin-rollout.yml -R davidfowl/wirelab --ref main -f backlog_only=true
python3 -B -m "$module.backlog" --hosted --replay "$d/hosted-backlog/backlog.json" > "$out/hosted.trace"
cmp "$out/hosted.trace" "$d/backlog.trace"
```
