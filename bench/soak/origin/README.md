[Mixed workload](../) / [Sustained load #9](https://github.com/davidfowl/wirelab/issues/9)

# What should a small origin behind nginx sustain?

**Selected target** — HTTP/1.1 behind nginx, four vCPUs and 512 MiB per
origin. The [release limits](#release-limits) apply from [RC8](../../../evidence/server_build/97696b55/) onward.
They give the three implementations the same demand and headroom.
No candidate has qualified. This page authorizes no deployment.

[Why did the reported process peak fall?](observer/) Compare two Azure
rollouts, reproduce the drop without a server and review the limits of
the Linux measurements before using the results.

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
downloads and uploads. Use 64 connection slots on all three
origins, 64 workers on Blood and native Rattle, 32 MiB of upload credit
and a 4 MiB body limit. C# schedules work through .NET. The [slot
check](slots/) shows how to distinguish the worker count from the
connection limit. The earlier [nginx trials](mixed/) allowed the two
native apps 512 slots. The continuous scorer now requires both settings.

Before starting, [verify the load apps](../../../evidence/server_build/#which-program-receives-the-mixed-traffic)
from the selected build. Pin candidate and rollback application hashes, runtime
versions, nginx binary and configuration, upstream reuse and timeouts.
Start with HTTP/1.1 on both legs, no caching, retries or buffering.
Count latency through connection setup. Keep the origin's management
queries separate from application traffic. A quiet client at the edge
may still leave an upstream connection idle in nginx.

## Private origin contract

The [operational nginx profile](nginx/) compares bounded upstream
reuse with the frozen route. Its results stay separate from the release
score. Keep the configuration digest with every run.

Use [nginx 1.31.12](../../../evidence/server_build/1b9c934e/interop/SHA256SUMS)
and the [paced template](paced.conf.in) for this qualification. Send
HTTP/1.1 on both legs. Two nginx workers share 56 places for `/sum`,
`/echo` and `/bytes/<count>`. nginx clears `Expect`, sends
`Connection: close` upstream and disables retries and proxy buffering.
Check client reuse separately from upstream closure. Required data
belongs in the body. No application on this route may depend on
request trailers, a forwarded 100 response, CONNECT or Upgrade.

For uploads to the private origin, use one length or one
`Transfer-Encoding: chunked` field with bare chunk sizes. Keep the
origin's 400 and close for chunk extensions and empty coding list
members. These [two restrictions](../../../evidence/server_build/1b9c934e/#which-requests-can-this-origin-accept)
depart from [RFC 9112 §7.1.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1.1)
and [RFC 9110 §5.6.1.2](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.1.2).
They apply only to this deployment decision. Confirm the body and
next request on the actual candidate before accepting this path.

## What framing does the origin receive?

The [ten observations](../../../evidence/server_build/1b9c934e/framing.json)
cover 1, 1,000, 65,536, 300,000 and 4,194,304 bytes in each mode.
The [paced client](proxied.py) sent five fixed lengths and five chunked
uploads through [nginx](paced.conf.in). A [test receiver](framing.py)
in place of the application saw the same framing mode on the origin
leg each time. It checked the full payload and allowed nginx to choose
new chunk boundaries. All chunk sizes were bare hexadecimal, including
the last zero. Every chunked request carried a single
`Transfer-Encoding: chunked` and ended without trailers.

Each request arrived over HTTP/1.1 with `Connection: close`, without
`Expect` or the offer tag. The driver checked the replies and matched
one upstream attempt per upload. The test sends requests individually
and tags even the 4 MiB uploads to check the access log. The sustained
workload sends those in untagged bursts. This check measures neither
capacity nor connection reuse.

To repeat on private Linux loopback, set `nginx` to the verified
[nginx 1.31.12 binary](../../../evidence/server_build/1b9c934e/interop/SHA256SUMS)
and run from the repository root.

```sh
python3 -B -m unittest bench.soak.origin.test_framing
python3 -B tools/netns.py taskset -c 0,1 python3 -B -m bench.soak.origin.framing "$nginx"
```

Compare the binary and template hashes with the observations. The report
keeps framing modes and sizes. Repeat the live check to verify bytes.

## Did the origin count the refusal?

A 503 alone cannot tell us who refused the upload. Run the
[admission check](admission.py) against each newly built load host.
Set `nginx` to the verified executable and use a private loopback
namespace. The [RC6 applications](../../../evidence/server_build/1b9c934e/outcomes/)
predate the optional counter report.

```sh
for server in 'C#' Blood Rattle; do
  python3 -B tools/netns.py python3 -B -m bench.soak.origin.admission \
    "$server" "$nginx" --outcomes || exit 1
done
```

The driver matches two nginx requests to two upstream attempts. A direct
upload holds all the credit. The busy POST reaches the origin and fails
there. Once the direct upload finishes, the fresh POST succeeds.

| Origin work | Expected terminal counts |
|---|---|
| Five direct `/free` queries and two successful uploads | 7 completed |
| One proxied upload refused for lack of credit | 1 overloaded |
| Everything else, including interim 100 responses | 0 |

After a successful drain, each host prints one `total NAME COUNT` line
per outcome, including zeros, then `stopped`. There are ten common names.
C# also reports `HandlerTimeout`. Without `--outcomes` the only line is
`stopped`. The [Vigil model](../../../spec/vigil/soak_outcomes.vigil)
shows why a client seeing the last reply can be too early to read the
totals. It models the ordering independently of the live check.

On 31 December 2026 all three development hosts reported exactly seven
completions and one overload on private Linux loopback with nginx 1.31.12.
All three also passed the legacy route mix and the
[14-exchange check](../../../evidence/server_build/#which-program-receives-the-mixed-traffic)
with counters enabled at 64 slots. C# used .NET 11.0.1 and Blood used
0.0.19. Native Rattle used cached prerequisites and the pinned compiler
to rebuild the library and load host. The executable matched its verdict.
These were local checks of one build per language. Sustained accounting
and the two-root release check remain open.

For a paced run, set `"collect_outcomes": true` in the plan before
capture. For a local control without a plan, pass `--outcomes` to
`bench.soak.origin.proxied`. The [scorer](outcomes.py) checks that the
process totals cover at least the checked replies and upstream refusals
in the steady and burst lanes. Management requests, slow peers and
recovery share the same counters. Do not turn the totals into per-window
rates or count nginx-local refusals against the origin. A plan that
requests totals cannot be replayed without them.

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

## Can two nginx workers share one request limit?

**Yes, for this sequence.** The [driver](../run.py) has 20 steady,
6 slow, 6 stalled and 8 disconnecting lanes plus 16 burst uploads.
Try one place per lane for one wave. The [configuration](capacity.conf.in)
shares 56 places by the configured server name across both workers.
It permits a 4 MiB body, disables upstream reuse and retries, and
refuses overflow without queuing for a place. The paced template
uses the same limit for one origin. The libraries keep their own fixed limits.

| #471 application | Uploads by nginx worker | GET at 56 | GET at 55 | Uploads checked | Final credit |
|---|---:|---:|---:|---:|---:|
| C# | 27 + 29 | Local 503 | 200 | 56 | 32 MiB |
| Blood | 25 + 31 | Local 503 | 200 | 56 | 32 MiB |
| Native Rattle | 24 + 32 | Local 503 | 200 | 56 | 32 MiB |

The [check](capacity.py) sends one byte of each two-byte upload.
A direct credit query must show 112 bytes in use before and after
the refused GET. The nginx log must show zero upstream attempts for
that GET. Complete one upload, check its length and checksum, close
the client and observe 110 bytes in use. A fresh GET must now reach
the origin once and return the exact body before any other upload
finishes. Verify the other 55 replies, all 58 log entries and shutdown.

**Why close the client explicitly?** On 30 December 2026 all three
[first runs](capacity-before-close.jsonl) at [2cff241a](https://github.com/davidfowl/wirelab/commit/2cff241a9b02be01f53e2567535c7aa8f9340081)
exited 1 waiting one second for the second log entry. They read EOF
but left the client write side open. nginx can [finish sending and
keep reading](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request.c#L3773-L3831).
The final row count includes cleanup. None reached the replacement GET.
The [corrected harness](https://github.com/davidfowl/wirelab/commit/c8f2ade89b2bb5fce2b5ca2776efd7d532a91374)
closed each completed client before waiting for the log. Each
[run](capacity.jsonl) exited 0 once on private loopback with the same
timeouts, nginx 1.31.12 and [application hashes](../arrivals/SHA256SUMS).
We reviewed nginx's [refusal and recovery test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/limit_conn.t#L93-L101)
without running its Perl suite. A log entry alone cannot establish
[release of a place](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/modules/ngx_http_limit_conn_module.c#L395-L413).

**Scope.** [nginx starts counting after headers](https://nginx.org/en/docs/http/ngx_http_limit_conn_module.html).
The [listener](../../../spec/CONNECTIONS.md#can-one-address-take-all-the-slots)
also owns sockets before headers and during teardown. This cap leaves
no guaranteed number of free sockets. It does not bound the kernel
backlog, direct management traffic, bytes or wait time. A local 503
would count as a missed steady offer. This was a functional rehearsal
on earlier binaries. RC4 and sustained load remain unqualified.

[Vigil](../../../spec/vigil/edge_capacity.vigil) model checked all 55
splits with both workers active, grouping their initial uploads.
It caught forwarding an extra request and losing the returned place.
The model checks ordering and ownership without network timing or a
connection to build traces. With the same prerequisites as above, run

```sh
python3 -B -m unittest bench.soak.origin.test_capacity
vigil/bin/vigil check spec/vigil/edge_capacity.vigil
for server in 'C#' Blood Rattle; do
  python3 -B tools/netns.py python3 -B -m bench.soak.origin.capacity "$server" "$nginx"
done
```

## Does the limit survive a reload?

[Three RC6 reloads](../../../evidence/server_build/1b9c934e/reload/) kept
55 uploads on the old origin and one on its replacement. Keep the
same shared zone and key across nginx generations. Check credit on
each origin separately. Require the busy GET to have zero upstream
attempts and the first GET after one release to reach the new origin.
The [driver](reload.py) verifies both worker generations against the
master's notices. The [Vigil check](../../../spec/vigil/edge_capacity.vigil)
connects the recorded order to this 55 + 1 split. It leaves network
timing and the proxy's internal counter unobserved.

For [shutdown during the reload](../../../evidence/server_build/1b9c934e/reload/#can-the-outgoing-origin-stop-with-55-uploads-pending),
use `--reload --drain`. Stop accepting on the outgoing origin while all
55 uploads still need their last byte. Confirm that a fresh GET can finish
on the replacement after one old upload finishes. Require a clean exit
and fill all 56 places again. Missing credit readings after stop stay
unknown. A successful process exit alone cannot establish reply delivery.

## How quickly did the origin recover?

[Three short checks](recovery/) observed a fresh GET through live nginx,
full credit, an empty accept queue and sockets back at baseline within
1.07 seconds of the scheduled cutoff. Every workload still missed offers.
The [continuous scorer](continuous.py) requires recovery as well as
steady progress. Check the live service before stopping the proxy.

<a name="proposed-limits"></a>

## Release limits

The [earlier limits recorded on #9](https://github.com/davidfowl/wirelab/issues/9#issuecomment-8125839207)
use 1,000 open connections and half of each server's maximum rate.
Their 5 ms p99 concerns small replies. This profile fixes the
offered rate and measures **all checked steady replies** through nginx,
including uploads and downloads. These workloads answer different
questions. Keep their results and decisions separate.

| Per origin | Decision |
|---|---|
| Steady offers | 100/s at half load and 200/s at target. Check at least 99% overall and 95% on **each** lane in every 30 seconds. |
| Misses | Zero skipped, unattempted, failed or wrong steady exchanges. Only explicit upload refusals may consume the remaining 1%. |
| Latency | Mixed checked p99 at most 100 ms from scheduled time through body verification. Keep the existing two-second limit on every small GET. Report generator lateness separately. |
| CPU | At most 90 origin CPU-seconds in 30 seconds, leaving one core on average. At target, 90 seconds divided by 5,940 checked gives at most 15.16 ms per checked steady reply including background work. |
| Memory | Peak group charge at most 384 MiB, leaving 128 MiB. No swap or memory pressure events. Also retain the [existing RSS limits](../run.py) of 176 MiB for C# and startup plus 64 MiB for Blood and native Rattle. Quiet growth at most 10%. |
| Recovery | Within five seconds of the scheduled cutoff, observe an empty queue, all credit returned, sockets back at baseline and a verified fresh GET. Retain the existing thread recovery checks separately. |

[Repeated overload and retention](retention/) checks whether identical
waves leave increasing memory behind in C#, Blood and native Rattle.
Use it to investigate a growth miss. It keeps cold-start measurements
and separates later growth from a single high reading. It gives no
release credit and leaves the limits above in place.

At target, 6,000 offers split into 4,200 small GETs, 900 downloads and
900 uploads. At least 5,940 must succeed and each lane needs 285 of 300.
One lane's next offer is due after 100 ms. A fast p99 can hide an entire
missed start or repeated refusals, so the counts must pass separately.

Use 20 windows per tier and three fresh starts per server. Rotate the
order. Include a [400/s stress tier](split/#how-do-we-observe-overload) and retain all misses. This is twice
the target. Actual saturation still needs measurement. Keep arrivals
continuous for a sustained trial and measure recovery separately after
cutoff. Repeat during drain and rollback. The historical soak pauses
between periods and can force a collection. Keep it as a regression test.

### C# application budgets

These are release choices for the [RC8 buffered origin](../csharp/Program.cs)
at 100 and 200 offers/s. Fix them before the first qualifying run. Keep
the same settings at 400/s and report where service degrades. A short
control or a score from the [split driver](split/) alone cannot pass them.

| Resource | Limit | Why |
|---|---|---|
| Completed connections waiting for accept | Keep the configured backlog of 1,024. Require at most 56 queued at each observation, no listen drops or overflows, and zero queued at baseline and within five seconds after cutoff. | One full nginx cohort may arrive together. A backlog large enough to absorb a burst is no reason to tolerate a long wait. |
| Origin file descriptors | Set the soft and hard limits to 512 before launch. At most 448 open at each sample, with at most 64 socket descriptors above the idle count. Return sockets to baseline within five seconds. | Keep the [64-descriptor reserve](../../../src/csharp/ServerOptions.cs) available for the runtime and handlers even when every slot is occupied. |
| Managed allocation above checked upload bytes | At most **96 KiB** per checked steady response at 100/s and **48 KiB** at 200/s over each uninterrupted ten-minute trial. | The same background traffic runs at both rates. Both budgets allow about 9.3 MiB/s beyond payloads at the 99% success floor. |

Record the effective listen limits and take [socket and queue readings](sockets.py)
at baseline, at least once a second during traffic and through recovery.
Read Linux `ListenDrops` and `ListenOverflows` in the isolated network
namespace. Record half-open connections separately. Sampling can miss
transient peaks. Retain every [waiter measurement](slots/) and the
one-second limit from releasing a slot to checking the waiting GET.
The original 1,431 ms miss stays in the record. The [short RC8 check](../../../evidence/server_build/97696b55/resources/)
saw 51 to 59 descriptors and back. It set the limit after startup.

**Count allocations across the whole origin.** Take the cumulative
managed bytes allocated before traffic and after recovery on the same
process. Include refusals, aborted work, GC overhead visible to the
counter and all background activity. Report both the gross delta per
checked steady response and the following comparison, in bytes.

```text
allocated delta ≤ checked upload payload bytes + allowance × checked steady responses
```

The [buffered handler](../../../src/csharp/Application.cs) may retain
a private array for each upload. Credit that payload once. Sum the
actual [scheduled POST sizes](../paced.py) for checked steady uploads
and add 4 MiB for each checked burst POST. Give no payload credit for
a refusal, a reset or a streamed download. Missing counters, a changed
process, zero checked replies or inconsistent counts leave the result
unknown. Keep the heap, RSS, throughput and recovery limits unchanged.

For example, each 80 steady offers contain twelve POSTs totalling
1,099,611 bytes. If all 120,000 target offers succeed, steady uploads
account for 1,649,416,500 bytes. The allowance adds 5,898,240,000
bytes over ten minutes. A second full copy of every successful burst
body could consume that allowance quickly. An [earlier upload experiment](../../csharp/uploads/)
recorded 16.4 MiB of large pool allocations for 32 uploads of 8 MiB.
At the maximum burst payload rate of 64 MiB/s that ratio would cost
about 4.1 MiB/s. The remaining allowance covers other work and churn.
This estimate informed the budget. RC8 has no qualifying measurement yet.

## Check the origin before offering work

On the host, use a fresh Linux cgroup v2 leaf containing just the origin.
Run the observer from outside that group. The selected setup pins four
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

For [fresh RC12 single-host resource trials](observer/#what-survives-an-observer-failure-during-steady-traffic)
the 176 MiB process ceiling applies to every reported high water mark and
every page-table RSS snapshot, including recovery. A drop in the Linux
estimate is recorded separately. A brief spike between samples can escape
both readings. The 384 MiB lifetime group ceiling still applies.

Group peak includes charged memory beyond process RSS. Use a fresh
group so peaks and pressure counters belong to one run.

On 30 December 2026 the observer rejected the shared development shell
with exit 1. The CPU quota was 400,000 µs per 100,000 µs, but the group
had five effective CPUs, 22 processes, a 16 GiB ceiling, unlimited swap
allowance and prior memory pressure. This was a negative control.
No origin was launched.

### Can a ten-minute average hide a CPU miss?

Yes. One simulated first window consumed 90,000,001 µs and the next
89,999,999 µs. Together they met the selected average exactly. The
[resource check](resources.py) failed the first window. It also
reported the third and fourth as uncertain. A definite miss takes
priority over uncertainty elsewhere.

For the selected origin, record one idle baseline after startup and
two snapshots around each of the 21 boundaries. For one 30-second
window the readings look like this.

```text
    A       B                     C       D
    | start |                     |  end  |
    |-------|---------------------|-------|
            <--- inside window --->
    <------------ covers window ---------->
```

Use cumulative cgroup CPU time in microseconds. The lower bound is
C minus B. The upper bound is D minus A. Read A completely before
the earliest possible start and begin B after the latest possible
start. Apply the same rule at the end. Include the measured clock
uncertainty between the driver and the origin over the entire trial.

| CPU seconds supported by the readings | 90 s limit |
|---|---|
| 89 to 90 | Within budget |
| 89 to 91 | Inconclusive |
| 91 to 92 | Exceeded |

Supply the scheduled start on the **origin host's monotonic clock**.
The observer cannot synchronize machines. A clock value copied from
a different host is unusable. Keep evidence of the mapping and its
error alongside the two records. Start the observer before traffic,
outside the dedicated cgroup. Use a new path for each capture.

```sh
python3 -B -m bench.soak.origin.resources "$server" "$samples" \
  --start-ns "$start_ns" --uncertainty-ns "$error_ns" --capture-pid "$origin_pid"
python3 -B -m bench.soak.origin.resources "$server" "$samples" \
  --start-ns "$start_ns" --uncertainty-ns "$error_ns"
python3 -B -m unittest bench.soak.origin.test_resources bench.soak.origin.test_limits
```

The first command observes an existing process. The second replays
the file. Both check placement, process start time, group identity,
monotonic counters, group peak and process RSS high water. Throttling
is reported for the outer interval. Adjacent outer intervals overlap,
so do not sum them. Memory peaks include startup. No sampling scheme
here can rule out a temporary change between observations.

Exit 0 covers these resource checks alone. Exit 1 means a rejected
host or definite budget miss. Exit 2 means incomplete or uncertain
evidence. Keep the partial file on failure. On 30 December 2026 the
shared development shell failed the initial host check. Only the
header and first reading were written. No traffic ran. The remaining
[controls](test_resources.py) use simulated clocks. Actual traffic,
allocation, descriptor, quiet growth and recovery checks remain open.

## How do the traffic and CPU windows line up?

Choose the first boundary **before** starting either observer. Give
the [driver](proxied.py) the instant on its host's monotonic clock with
`--start-ns`. Give the [CPU observer](resources.py) the corresponding
instant on the origin clock with the error bound for that conversion.
Keep the original plan. Replaying a timestamp copied from the measured
file cannot detect that the wrong plan ran.

The driver records the scheduled start and the time it was ready to
dispatch. A late start consumes part of the budget. All steady offers,
the background cutoff and the recovery deadline keep the original clock.
[Replay](replay.py) rejects offers decided before readiness or a schedule
that differs from the supplied start. Omitting the option starts the
driver as soon as setup finishes. Earlier records without absolute times
support relative replay only.

In a [three-second loopback control](scheduled.jsonl) against Blood the driver
was ready 3.932 ms late. The first decision came 5.348 ms after the
scheduled start. All 419 attempts matched nginx. **The workload failed**
with 90 busy skips and 91 late skips. Recovery took 1.093 s after the
scheduled cutoff. The [earlier app](slots/SHA256SUMS), nginx 1.31.12
and the driver shared CPUs 0 and 1. No separate host or CPU qualification.

```sh
# The recorded run used this start. Replay returns 1 for the missed work.
python3 -B -m bench.soak.origin.continuous bench/soak/origin/scheduled.jsonl \
  --rate 200 --start-ns 231209211827881
```

Moving that input by one nanosecond gives exit 2. Plan identity says
nothing about physical clock accuracy. A [simulated wake](../test_paced.py) 995 ms
late in a one-second run kept 180 expired turns and allowed the last 20.
[Vigil](../../../spec/vigil/steady_windows.vigil) catches a driver that
moves its cutoff to compensate for late startup. It checks the planned
cutoff and selected decisions, without a measured trace.

### Which CPU readings belong to a traffic window?

Traffic counts from the opening boundary. The CPU observer labels the
interval by its closing boundary. In the [combined replay](trial.py)
the first two intervals look like this.

| Elapsed time | Traffic window | CPU window |
|---|---:|---:|
| 0 to 30 s | 0 | 1 |
| 30 to 60 s | 1 | 2 |

In a simulation with 120,000 scheduled offers we delayed 61 replies in
the second interval. Its p99 rose to 101 ms. We also charged that
interval one microsecond over the CPU limit. The scorer
paired both misses even though the aggregate p99 stayed at 10 ms.
An earlier fixture changed the turns but left the old timing summary.
Replay rejected that inconsistency before scoring. The [Vigil model](../../../spec/vigil/steady_windows.vigil)
checks the 20 index pairs and detects joining by equal numbers. It
does not observe CPU usage. Work on one request can span intervals.

Retain a distinct JSON plan per trial. For ordinary controls give identical
bytes to the [driver](proxied.py) and [observer](resources.py) with
`--plan "$plan"` alongside their existing arguments.

| Plan field | Value |
|---|---|
| `server`, `rate` | `C#`, `Blood` or `Rattle` and 100 or 200 offers per second |
| `driver_start_ns`, `origin_start_ns` | Positive integer readings of the respective monotonic clocks for the same scheduled instant |
| `uncertainty_ns` | Nonnegative integer upper bound on clock mapping error throughout the run |
| `clock_exchange` | Required for separate clocks. Omit for one local clock. [Derivation and example](#how-much-can-the-two-clocks-disagree) |
| `nginx`, `template` | Lowercase SHA-256 of the proxy executable and [unexpanded template](paced.conf.in) |
| `app` | Object mapping each file name to its lowercase SHA-256 from the [verified load record](../../../evidence/server_build/#check-a-load-zip-offline). Use `Probe.dll` and `Http11.dll` for C#, or `soak` for either native app. |

For candidate evidence use the [release archive reader](../../../evidence/server_build/#which-build-did-the-trial-use)
to supply the program and proxy hashes and a `candidate` field. It pins
the archive, root, workflow, source revision, kit, launch arguments and
complete load file inventory. The driver records that field only after
verifying the staged files again following drain. Use the same reader
for replay. The ordinary commands below handle local controls without
a candidate identity. The CPU observer accepts either plan format.

The local driver requires equal start times. For ordinary controls it prints
the PID and port for an external observer. For a candidate it launches
only the origin through `cgexec` in an empty, preconfigured cgroup v2 leaf.
It starts its own observer outside the group. The operator must supply
a fresh group and reserve the CPUs. An empty process list alone proves
neither. The driver changes no limits.

After the TCP readiness probe drains, the observer checks the idle baseline
and begins the second reading 50 ms before the earliest possible start.
Both readings must pass. The driver must receive approval for the same
PID, process start ticks and group inode strictly before the scheduled
start. Otherwise no workload starts. Replay recomputes the digest of
the plan header and both readings and checks when approval arrived.
The origin stays up for the last boundary. Keep the plan and both raw
files, including partial records. Older files still support separate replays.

The [tests](test_resources.py) simulate placement and a complete clock.
A real observer rejected a shared host before any offers. Successful
placement with `cgexec` still needs a delegated host.

```sh
python3 -B -m bench.soak.origin.trial "$plan" "$traffic" "$samples"
python3 -B -m unittest bench.soak.origin.test_trial
```

Exit 0 means both recorded sets of checks passed. A definite miss
or rejected host gives 1. Uncertainty alone or inconsistent evidence
gives 2. The observer brackets the scheduled traffic period. It cannot
attribute CPU to individual replies or cover the entire shutdown.
The [separate driver](split/) binds the schedule and observer to
one retained archive. A release still needs two measured hosts,
independent clock bounds and evidence linking the driver route to
the observed upstream. The simulation cannot qualify a release.

## Whose CPU did we measure?

Suppose nginx logs `127.0.0.1:8001` and every reply checks out. The CPU
samples could still belong to a process listening on port 8000. The
[joined scorer](trial.py) requires both records to identify the same
listener. A standalone replay of an older file can still describe its
timing, but a missing listener prevents the join.

1. The driver and observer independently match the single IPv4 loopback
   listener to the origin's open descriptors using the [Linux TCP
   table](sockets.py). Keep the port, socket inode and lowest matching
   descriptor number. The candidate waits for agreement before dispatch.
2. The [observer](resources.py) rechecks the descriptor link before and
   after each of 43 readings, including the idle baseline. Only its
   baseline needs a table scan. When using `--plan` with manual capture,
   supply `--origin-port "$origin_port"` alongside `--capture-pid` using
   the values printed by the driver.
3. [Replay](continuous.py) matches that port to the upstream on every
   logged steady attempt and checks the first and last retained
   recovery snapshots against the baseline.
   Preserve an expired recovery deadline even when no final sample exists.

These observations establish ownership at the sampled instants. A
change between readings or at an intermediate recovery poll can go unseen.
A shared socket can have another
owner. A listener match alone cannot identify the process that executed
each handler. The [Vigil example](../../../spec/vigil/steady_windows.vigil)
shows why comparing only the first and last observations misses a change
at reading 21.

### Repeat one listener check per language

Use the original [RC6 load archives](../../../evidence/server_build/1b9c934e/archives.csv)
and the matching nginx executable. The [control](../../../evidence/server_build/test_trial.py)
checks the first copy of each application before launch and after drain.
It sends one tagged echo via nginx and checks the exact response and log
entry. The output includes any placement issues on the local machine.

```sh
records=evidence/server_build/1b9c934e
revision=1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7
for language in dotnet blood rattle; do
  python3 -B tools/netns.py taskset -c 0,1 python3 -B -m evidence.server_build.test_trial \
    "$records" "$revision" "$language" "$archives/load-$language.zip" "$nginx" || exit 1
done
```

On 31 December 2026 each private loopback control printed one upstream
200 and matching listener observations through nginx 1.31.12. All six
resource readings rejected the shared host. The group contained other
processes, had different CPU, memory and swap limits, and showed prior
memory pressure. The shell wrapper returned 1 after all three reports.
An empty command with `set -e` and an explicit zero exit reproduced
that status. Retain the observations without claiming a clean batch exit
or a sustained result.

## How much can the two clocks disagree?

An offset measured before traffic can change before the last CPU sample.
For example, a relative drift of 10 parts per million adds up to 6 ms
over ten minutes. Taking another 100 seconds to start adds 1 ms more.
The [Vigil example](../../../spec/vigil/steady_windows.vigil) starts with
2 ms of error. A limit of 8 ms fails. A limit of 9 ms covers the example.

For a separate driver, retain one timed exchange before the idle baseline.
Use monotonic nanoseconds throughout. The driver records send and receipt.
The origin reads its clock between receiving the request and replying.
Put all three readings and both independent error bounds into the plan
before either capture. These illustrative values go with a driver start
of 10,000,000,000 ns and an origin start of 2,000,000,000 ns.

```json
{
  "clock_exchange": {
    "send_ns": 8999500000,
    "stamp_ns": 1000000000,
    "receive_ns": 9000500000,
    "drift_ppb": 500,
    "error_ns": 100
  }
}
```

The [clock check](clock.py) allows the origin to have stamped at **any**
driver time between send and receipt. For each endpoint, subtract the
driver time from the stamp. Widen by the combined reading error and
the maximum relative drift from that endpoint through the scheduled
finish, rounding up to whole nanoseconds. The planned offset (origin
start minus driver start) plus or minus `uncertainty_ns` must contain
the entire interval. Here the earlier endpoint needs 500,000 ns for
transit, 100 ns for reading error and 300,501 ns for drift. The minimum
allowance is **800,601 ns**.

Document how the two machines bound reading error and relative rate
in parts per billion over the whole interval. A single exchange cannot
measure either bound. Keep the raw readings and reject clock steps or
unexplained pauses. The [plan reader](trial.py) checks the arithmetic.
Older plans with unequal starts and no exchange cannot establish it.
The local driver requires one shared clock. A [separate driver](split/)
requires an exchange and two start receipts even if both clocks happen
to give the same start number.

## How do we score ten uninterrupted minutes?

Use **one** [proxied record](proxied.py) with `--seconds 600` at the
chosen rate. Starting the driver twenty times adds nineteen extra
cutoffs and loses the wait across each boundary. The [earlier
rehearsals](mixed/) missed 31 starts in their last 100 ms alone.

```sh
python3 -B -m bench.soak.origin.continuous "$record" --rate 200
python3 -B -m unittest bench.soak.origin.test_continuous
vigil/bin/vigil check spec/vigil/steady_windows.vigil
```

The [scorer](continuous.py) validates every turn on the full clock,
then groups by **scheduled time**. Each 30-second report has its own
success rates, slowest small GET, percentiles and count for the least
successful lane. Any miss fails the run. Keep the earliest and latest
windows. At 100/s each must account for 3,000 offers. At 200/s each
must account for 6,000.

| Due | What happens on one lane | Count in |
|---|---|---|
| 29.950 s | Previous request finishes at 30.025 s. This turn starts then and finishes at 30.150 s. | First window, 200 ms scheduled to checked |
| 30.050 s | Lane becomes free exactly when this turn expires. | Second window, one busy skip |
| 30.150 s | Free to start on time. | Second window |

[Vigil](../../../spec/vigil/steady_windows.vigil) checks four turns,
including the preceding one. It catches reporting by finish time and
expiring the first window's final turn at 30 seconds. This model has no
measured delays or build traces.

**Offline controls.** Simulated 60,000 and 120,000 offer records passed.
Changing 61 replies in the second 6,000-offer window from 10 to 101 ms
left the overall p99 at 10 ms. The second window failed at 101 ms.
All three short nginx records still fail.

**Ten-minute diagnostic.** [Eight native Rattle workers with 64 slots](retained/rattle-eight/)
checked 102,166 of 120,000 offers through nginx. RSS and recovery held.
Every window missed the scheduled latency and completion targets. The
[retained comparison](retained/rattle-eight/#how-to-replay-the-observations)
includes a separate driver CPU and instructions for replaying both logs.
Use `--control-workers` only for unplanned diagnostics. The release
scorer still requires the declared worker and connection limits.

The [retained nginx log](retained/) lets replay match individual attempts
even when two uploads trade statuses and every total stays the same.
All 1,472 attempts matched in three short trials. The drivers missed 328
starts. [Older short records](mixed/) retain their misses and lack this log.

Exit 0 covers steady offers, the per-request proxy comparison, driver
errors, observed recovery, shutdown and final credit. Exit 1 means a
missed target. Exit 2 means inconsistent or incomplete evidence, including
a full run without its log. Replay cannot establish release identity,
background load, resource limits or observations omitted by the driver.
A passing simulation only tests the scorer.

## Score the steady offers offline

```sh
python3 -B -m unittest bench.soak.origin.test_limits bench.soak.origin.test_demand bench.soak.origin.test_replay bench.soak.test_paced
python3 -B -m bench.soak.origin.demand "$record" --rate 200
```

For separate direct periods, the [scorer](demand.py) reads one server's
[paced JSONL](../paced.py).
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
The [nginx runs](mixed/) matched 1,617 steady replies to one upstream
attempt each and missed 183 starts. Those drivers used loopback.
Run the [separate driver](split/) on the candidate and check the
[C# application budgets](#c-application-budgets) alongside the continuous
windows. Measure recovery from the scheduled cutoff.
