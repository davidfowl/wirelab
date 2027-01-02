# When can we ship HTTP/1.1?

**Current decision — no production deployment for C#, Blood, Rattle or C17.** All four have public listeners. [C17](../src/c) is server-only. The other three also have a [client with buffered and streaming uploads and downloads](../examples/client#download-into-a-destination). We can demonstrate specific behaviors and reproduce counterexamples to weaker specifications. None has a complete release record against a named deployment.

## What still has to work under load?

The [RFC audit](../evidence/RFC9112.md) counts 118 server requirements
and 96 client requirements in scope. Public tests cover 108 server rules
and 86 client rules. Two more server rules rely on a fixture or proof alone.
The [RC6 review](../evidence/server_build/1b9c934e/#which-requests-can-this-origin-accept)
traces all 118 rows to test modules invoked in every strict job. Two
choices among the eight exceptions are accepted for the
[private nginx origin only](../bench/soak/origin/#private-origin-contract).
It rejects chunk extensions and empty members in `Transfer-Encoding`.
Both remain departures from the RFCs.
The ten client exceptions need a separate review. Even a correct decision
on each request leaves three questions about a running server.

| Question | Evidence we have | Evidence still missing |
| --- | --- | --- |
| Does every client make progress? | [131,072 scheduled GETs](../bench/occupancy/) matched in short trials across three libraries and Kestrel. With [eight native Rattle slots and delayed packets](../tests/server/admission/handover/comparison/trace/network/), all 100 client runs got a first reply. Two of 4,013 reuses got no bytes and five fresh GETs were still waiting at cutoff. | Repeat at capacity on each candidate. Trace the scheduled send, actual write, handler entry, response write and final read on the original socket. Count reconnects and unanswered attempts even when a client succeeded earlier. |
| Does the process recover? | [Repeated native bursts](../bench/soak/rattle/worker_recovery/long_run/) returned all 32 MiB of upload credit in 96 periods. Three processes still exceeded the memory ceiling. Since Rattle gives large blocks back, [none of eight did, and resting memory levels off](../bench/soak/rattle/worker_recovery/ceiling#does-it-level-off-after-many-uploads) near 20 MB with 64 workers. One of two longer runs went 2% over. In [ten minutes of mixed traffic](../bench/soak/rattle/worker_recovery/ceiling#what-did-ten-minutes-of-mixed-traffic-show) only the peak missed its limit. A second change lowers it by 30%, and it still misses. | Measure resident memory, queues, sockets, threads and time to recover after each burst. Retain the first three periods, the full trend and the peak. A budget counter only describes the bytes the listener charged. |
| Can we change versions under traffic? | [120 queued checks](../bench/rollout/receipts/) reached the right replacement. Seven of 3,051 ordinary new connections got no first GET reply. In a [separate C# experiment](../tests/server/shutdown/handover/), giving existing peers 25 ms before shutdown still lost one of 64 first replies under load. | Exercise the intended version pair through drain, restart and rollback. Require a complete first reply on each original connection. Match each application effect to its request and measure both processes' resource use during overlap. |

## Why each server is still experimental

These are the first decisions a release reviewer needs to make. The
measurements come from different development builds. A **miss** means
a test fell short of its declared target. It does not assign the cause
to the server. An **open check** still needs evidence for a specific build.

| Library | Observed miss | Evidence needed to clear it |
| --- | --- | --- |
| C# on .NET 11 | [151 of 460 shutdowns](../tests/server/shutdown/mixed_clock/CONTENTION.md) missed under varying CPU contention. 77 finished late, 71 readers got partial bodies and 3 saw reports in a different order. No trace showed an early end within the one-second grace period. [Two native build intervals](../tests/server/shutdown/mixed_clock/decision/affinity/) and their controls passed 16 stops. All 32 resumed reports were queued when sampled. [Two further runs with server GC](../tests/server/shutdown/mixed_clock/decision/affinity/completion/) passed 16 stops. All 32 writes had completed by producer cleanup. A forced delay let cleanup start with the task still pending. [Worker clocks](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/) recorded 23 of 24 further stops passing. Before the load builds, writer 2 spent 366 ms in reset. Writer 3 delivered its whole body but saw cancellation at its final check. In a different stop the Rattle compiler counter did not advance during one read. [With and without scheduler reads](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/cost/), 15 of 16 stops passed. One took 2,787.8 ms despite both written reports arriving within 151 ms. That failure lacks a worker dump. The revised capture retained a separate observer-induced timeout. [Delaying either the host or the reader](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/) reproduced a late observation after the listener returned on time. Eight unforced stops passed. The slowest took 1,610.9 ms after both compilers finished. [Tracing writer 1](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/exit/) separated late cancellation from late slot release. Eight more unforced stops passed. The slowest included 230 ms inside a diagnostic callback. One control series failed the worker CPU bound. [Moving task reads after join](../tests/server/shutdown/mixed_clock/decision/affinity/completion/runtime/stop/exit/observer/) kept 16/16 unforced stops passing across both placements. Pausing the reads delayed the stop in four controls. Only the two inline pauses delayed cancellation. [Unmodified server GC host](../tests/server/shutdown/mixed_clock/runtime_async/) passed 14/16 stops. Writer 3 had one short body and one late full body with an empty report pipe past the client deadline. Both isolated repeats passed. [Paired writer and pipe traces](../tests/server/shutdown/mixed_clock/runtime_async/report/) passed 8/8 ordinary and 6/8 diagnostic stops. The diagnostic host had one short third body and one stop at 2,097.0 ms despite both written reports arriving within 689 ms. Both placements passed twice in isolation. The original writer 2 mismatch occurred only in forced controls in this series. | [#235](https://github.com/davidfowl/wirelab/issues/235) needs a trace for the original second writer. Later partial replies involved writer three. Correlate client reads, worker writes, cancellation and report delivery on the same connection. Repeat the original schedule under the declared CPU limit. |
| Blood | [Three of eight launches](../tests/server/admission/qualification/) missed the busy-client target. A later [hosted run](https://github.com/davidfowl/wirelab/actions/runs/51930535891) passed all eight. A [crowded repeat](../tests/server/admission/handover/clock/) lost three reused GETs and saw five EOFs before sending. | [#4](https://github.com/davidfowl/wirelab/issues/4) requires 41 replies per incumbent plus the waiter. The [shorter wait](../tests/server/admission/handover/window/gap/) served 20/20 returns at 350 or 400 ms and lost both at 550 ms. With immediate handover and no return the queued client waited 452–470 ms, versus 151–160 ms on the earlier build. [Tracing the original sockets](../tests/server/admission/handover/window/gap/identity/) showed that delaying handover by 200 ms changed success at 550 ms from 0/8 to 8/8. [A uniform minimum](../tests/server/admission/handover/window/floor/) preserved 24/24 at 550 ms but raised fresh admission from 151–152 to 655–669 ms. All 61,440 mixed replies passed. [The revised listener](../tests/server/admission/handover/window/#what-changed-after-rc1) passed 15/15 compared with 8/15 on RC1. Two split waits still exceeded one second end to end. Their measured service upper bounds were below 3 ms. The change costs about 401 ms for a quiet second waiter in this test. CPU results vary. |
| Native Rattle | **Memory of large messages now goes back 500 ms after they stop.** Eight uploads of 4 MiB at once left [58 MB before and 3.7 MB now](../bench/soak/rattle/worker_recovery/ceiling/). The peak under load is unchanged. Earlier trials: [Deferring buffer growth](../bench/soak/rattle/worker_recovery/room/eight/refund/parked/window/) saved capacity on one worker. With four workers after a 150 ms pause the savings disappeared. In a separate eight-worker test all 2,592 replies passed. Quiet growth exceeded 10% on 3/4 deferred and 4/4 early starts. The early fixed repeat also exceeded the smaller peak plan by 608 KiB. Both builds were diagnostic. [After #315](../bench/soak/rattle/worker_recovery/room/eight/refund/parked/), 16 credit checks across all three adapters passed, including one-worker Rattle. On the same native binary, four of four starts exceeded 10% quiet growth (26.5–63.8%). One fixed peak exceeded the smaller plan by 76 KiB. [At fc62fa15 after #291](../bench/soak/rattle/worker_recovery/room/eight/refund/interval/), three of four ordinary starts exceeded 10% quiet growth with overlapping grants. One peaked at 39,280 KiB against 38,032 KiB. All 1,296 replies passed. The earlier counter diagnostic lowered pre-restoration RSS in 11/12 paired periods but cost more CPU in four of four pairs. Its worker assumptions predate suspension. In a [capped diagnostic](../bench/soak/rattle/worker_recovery/room/eight/refund/), cleanup on the last refund passed both memory limits in 16/16 synchronized full starts. Without cleanup 10/16 missed growth. Server CPU per reply rose 4% and 31% in the two comparisons. With [overlapping uploads](../bench/soak/rattle/worker_recovery/room/eight/refund/overlap/), a one-byte final upload skipped cleanup in 36/36 waves. Growth missed in 3/4 such starts, 0/4 with a full upload last and 7/8 on the ordinary build across both orders. All 7,776 replies passed. [Remembering earlier full uploads](../bench/soak/rattle/worker_recovery/room/eight/refund/carry/) triggered cleanup in 72/72 enabled waves. With one byte last, retained memory fell and server CPU rose against the earlier guard in all four pairs. One start still grew 10.6%. [Eight workers](../bench/soak/rattle/worker_recovery/room/eight/) returned credit in 360 waves. Quiet growth exceeded 10% in 13 of 16 full starts on the ordinary build and 9 of 16 with the cap. Seven ordinary starts and one capped start exceeded startup plus 36 MiB. [After #270](../bench/soak/rattle/worker_recovery/room/), two ordinary series missed 10% quiet growth on 29 of 32 full-upload starts. At nine workers, eight starts also exceeded the smaller peak plan, including two that passed growth. A separate capped collector missed growth in 8 of 16 full starts. All 25,920 checked replies across the three series passed. **Earlier listener** · [All 14 ordinary starts](../bench/soak/rattle/worker_recovery/allocation/) exceeded 10% quiet memory growth. Both mixed starts exceeded their peak allowance. Reserving the full charge on first data still missed growth in 7 of 14 starts. [Eight short diagnostic starts](../bench/soak/rattle/worker_recovery/handoff/) all missed growth, including four with worker cleanup. [Cleanup after uploads](../bench/soak/rattle/worker_recovery/live_buffer/) coincided with a 32,800 KiB RSS drop in 36/36 calls. All 12 starts still missed growth. [Fixed-length reservation](../bench/soak/rattle/worker_recovery/live_buffer/first_slice/) lowered peak RSS in 12/12 pairs but missed growth in all four starts with cleanup after uploads. [All 12 starts with 4 KiB uploads](../bench/soak/rattle/worker_recovery/live_buffer/body_size/) also missed growth at the same connection turnover. [Worker counters](../bench/soak/rattle/worker_recovery/live_buffer/body_size/workers/) showed 16 misses in 24 further starts. All 24 grew another 24–100 KiB after the set of workers stopped expanding. [Memory maps](../bench/soak/rattle/worker_recovery/live_buffer/body_size/workers/maps/) showed why the baseline matters. The eight starts that passed held 32,800 KiB more resident memory in one group than the 16 that missed. | [#257](https://github.com/davidfowl/wirelab/issues/257) needs repeatable recovery with ordinary handlers. Keep cold starts and compare identical request counts. [#9](https://github.com/davidfowl/wirelab/issues/9) requires the selected build to meet the same limits under sustained load. |
| [C17 on Linux](../src/c) | [Two measured closes](../src/c/README.md#when-did-the-idle-clock-start) followed the 250 ms idle minimum and preceded the next send. Other closes and shutdown timing misses remain open. | Pair server and client times on further misses and independently repeat the gate on the release build. |

**What does C check for memory safety?** The [C17 release build](../src/c/README.md#memory-safety-and-release-builds)
enables compiler and linker protections. The reader proofs and sanitizer
runs leave the listener and callback lifetimes without a general safety
guarantee. Review those ownership rules independently before deployment.

**What repeated in C?** At `8c788b3a` the ASan shutdown observer resumed
5.7 ms after its deadline in `shutdown.stream.expire`. That measurement
was inconclusive. In a separate run `shutdown.olderFixed.expire` finished
445.1 ms past the estimated upper bound. Three subsequent runs on two
CPUs passed all 24 schedules each. The repeats leave timing attribution
open. The [portable checks](../conformance/README.md#run-the-c17-server)
exercise the server without a C client.

**Did the C# reader meet its deadline?** The [original observer](https://github.com/davidfowl/wirelab/issues/277)
finished checking the oldest reader 422.1 ms past its latest estimated
deadline. The tolerance is 300 ms. [Lean and two live controls](../tests/server/shutdown/reader_clock/)
show why the old measurement cannot locate the delay. Pausing the
observer after EOF and delaying the server timer produced the same
error. New timestamps distinguished all 18 controls.

The ordinary adapter passed all 24 shutdown schedules and nine focused
reruns. In one of nine instrumented runs without a deliberate delay,
the third reader missed its separate grace window. The host recorded
cancellation 372.4 ms after the grace callback. The original miss
on the oldest reader remains unexplained.

**Did instrumentation cause the delay?** In a [four-way comparison](../tests/server/shutdown/reader_clock/grace/),
27 schedules passed, four could not separate the deadlines and one
finished its socket check at +485.8 ms against a +300 ms allowance.
The handler was already late before the host exported any data.
Exporting JSON increased the time from EOF to the stop report in all
seven usable pairs. Timing only the final report would mix these delays.

An [independent run](../tests/server/shutdown/reader_clock/grace/review.jsonl#L1)
also recorded a handler finishing its input after grace expired.
The exchange was cancelled. The observer stopped before checking
the reply. We cannot recover what that client saw.

**What counts as a completed request during rollout?** In [two controlled
runs](../tests/server/shutdown/reader_clock/reports/), all 36 handlers
finished reading trailers before the grace deadline. All 12 undelayed
clients received the expected `200`, four-byte body and EOF. A deliberate
pause after reading or before writing took the other 24 exchanges past
the grace callback. Those clients received zero bytes. The test can
now distinguish those outcomes, even if reports arrive out of order.
A release run needs the same client evidence under ordinary traffic
on the original connections, with no induced delays or retries.

**What do 1,000 open connections tell us?** The [four-CPU
comparison](../bench/scale/) kept four requests in flight at a time.
It measured the cost of holding many mostly quiet connections. With
1,000 clients actively waiting for replies, much more work can pile up.

| Server | What the measurement establishes | What a deployment still needs |
| --- | --- | --- |
| Native Rattle | Moving quiet peers to [one epoll set](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) cut memory from 56.1 to 1.6 MB in the matched follow-up. | Slow readers no longer hold a worker, and a handler can [take an upload](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) or [make a large reply](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) in pieces. Eight handlers that read or write in their own loop, or wait for events, can still occupy all eight. Repeat the earlier burst recovery checks on this design [#257](https://github.com/davidfowl/wirelab/issues/257). |
| Blood | The [four-CPU limit](../src/blood/README.md#how-many-workers-can-i-ask-for) is 189 workers. A quiet connection [no longer needs one](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), so one listener can hold them. | Repeat this workload with the new listener. Slow requests, slow readers, [replies made in pieces](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) and [uploads taken the same way](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) hold no worker, but a handler that reads in its own loop or waits for events does. Check returning clients at capacity. |
| C# | The earlier scale run measured 85 MiB, beside 112 MiB for Kestrel and 9 MiB for four nginx workers. In a [separate retention test](../bench/csharp/idle_buffers/), the occupied heap fell from 19.39 to 2.22 MiB after close and collection. The process still accounted for 71.65 MiB of proportional memory. | Follow the process until it returns to budget, repeat the burst and check CPU on the same build [#296](https://github.com/davidfowl/wirelab/issues/296). The smaller experimental response buffer saved 7.57 MiB of occupied heap at 1,000 peers. Its CPU cost remains uncertain. |

A release run must set the connection and worker limits in advance,
measure the last client's wait as well as the average, and count every
missing reply. A reconnect cannot recover a reply on the original socket.

**What improved under contention?** In the [C# handover experiment](../tests/server/admission/handover/),
160 clients competed for 128 slots. Announcing closure on the last
reply reduced unanswered GETs from 109 to zero across four runs per
build. The worst wait fell from about 2.2 seconds to one second, while
the median rose from about 120 to 675 ms. Keep both wait times. This
test lets clients reconnect after a warning. The busy-client check
requires the original connection to survive.

**What memory growth matters for release?** The origin must survive
overload without runaway growth. It may keep memory for reuse if it
stays inside the [absolute limits](../bench/soak/origin/#release-limits),
sheds excess work, finishes admitted requests and restores capacity.
Check those limits from startup. Track the resting level across repeated
equal loads. A sustained rise deserves investigation even below the
ceiling. A stable higher level alone does not establish a leak.
[Compare the three RC12 stacks](../bench/soak/origin/retention/) for
the distinction between returned upload credit, retained pages and
Linux accounting. The local checks do not rescore prior releases.

**Further C# memory reductions are performance work.** Track idle
cost per connection, GC behavior and a lower resting footprint in
[#296](https://github.com/davidfowl/wirelab/issues/296) under
[#292](https://github.com/davidfowl/wirelab/issues/292). A release
does not have to beat nginx's RSS. Keep leaks, budget breaches,
overload crashes and failures to recover in
[#4](https://github.com/davidfowl/wirelab/issues/4).

**Can a server keep serving requests and still fail recovery?** In
[12 native Rattle periods](../bench/soak/rattle/worker_recovery/allocation/extra/),
eight paused uploads held all 32 MiB of credit. Twenty other clients
each got two replies. Eight further uploads were refused as expected.
The admitted uploads finished, each connection handled another GET
and all credit returned. This tests progress and reuse under pressure.

The [mixed traffic](../bench/soak/rattle/worker_recovery/allocation/#results-by-start)
showed why release also depends on process memory. The ordinary build
exceeded startup plus 64 MiB by 4,468 and 6,208 KiB. An experimental
change stayed under both peaks but finished fewer requests in both
comparisons and missed quiet growth once. The request counts depend
on scheduling. Keep the [earlier misses](../bench/soak/rattle/retention/)
and [live handler measurements](../bench/soak/rattle/retention/LIVE.md)
with the new runs. None establishes a leak or a sustained memory bound.

**Can a passing server clock still leave the client waiting?** In one
[.NET shutdown](../tests/server/shutdown/mixed_clock/OUTCOMES.md),
the application saw writer three succeed at 907.2 ms after stop. The
client saw its report at 1,008.7 ms, missing the one-second target.
Across two complete series on a shared CPU, 20 of 20 controls passed.
With added compiler load, 16 of 25 missed. An interrupted series also
had two failures without added load. Keep the original client deadline
and the server's grace clock separately in the release record.

**Does reconnecting count as progress?** Six of 16 saved C# launches
also missed the busy-client target. The hosted rerun completed 41,984 C# replies and served all eight waiters.
Across both languages, five earlier failures had retirement before the
next attempt. Four lacked a worker trace. A later pass cannot explain
those four. The hosted Rattle compatibility build cannot qualify native
Rattle. [Replacing an idle connection](../tests/server/admission/renew/)
can let the next GET complete, but the original test requires the same
connection. A verified response alone cannot tell us how many times a
client sent the request.

**Can a longer run hide a memory miss?** In the [native Rattle comparison](../bench/soak/rattle/worker_recovery/fixed_length/),
all 112 periods returned the full upload budget. All 20 ordinary starts
and 16 of 20 experimental starts missed at least one memory target.
In a separate 12-round run with one-byte uploads and short replies,
quiet RSS grew 29.6% over the first three rounds. The same 10% limit
passed when comparing the maxima of the two six-round halves at +2.5%.
RSS rose every round. Keep the early increase and absolute peak alongside
the longer trend. A short run cannot establish a leak or stable memory.

**Did the ordinary server settle after more work?** In [eight native
Rattle starts](../bench/soak/rattle/worker_recovery/long_run/) each
process completed 36 upload waves. Six still gained resident memory
in the last period. All eight missed early growth, five missed growth
over the full window and three exceeded the absolute peak allowance.
One stayed at 64,804 KiB for two readings, then crossed its limit in
period 12. All 96 quiet readings showed full credit and the same socket
and thread counts. The rise was in anonymous memory. Those measurements
leave the amount of reusable allocator storage unknown.

**Can an optimization pass every final comparison and still lose?**
In [eight native Rattle pairs](../bench/soak/rattle/worker_recovery/targeted/),
cleanup after a full buffered body lowered the last quiet reading in
every pair. With rotating upload connections, all four experimental
peaks exceeded the allowance. One reached 106.6 MiB against 65.5 MiB.
All 20,736 counted responses in the complete long runs succeeded.
An earlier ordinary run stopped at EOF before a GET response head.
The cause is open. We kept the library unchanged.

**Can the server with the higher memory reading pass?** In two
[matched starts](../bench/soak/rattle/worker_recovery/allocation/bounded/#why-can-a-higher-final-reading-pass),
the same experimental Rattle build processed the same nine waves of
uploads. One grew from 36,292 to 37,644 KiB and passed. The other grew
from 23,940 to 33,544 KiB and missed. The second process ended 4,100 KiB
lower. Keep the relative limit to catch growth, the absolute peak to
size the deployment and the raw readings to tell those outcomes apart.

**Can a warmup make the same server look ready?** In [four native Rattle
pairs](../bench/soak/rattle/worker_recovery/workers/), sending 130 setup
queries on fresh connections instead of two persistent connections
changed all four growth misses to passes. Final RSS differed by at most
12 KiB per pair. More memory was resident at the first quiet reading.
In a separate mixed workload, four of four starts missed the 10% growth
limit and three exceeded the startup plus 64 MiB peak allowance. In both
instrumented runs all 64 regular workers had handled traffic by the
first reading. Quiet RSS still rose 19.0% and 22.1%. Keep cold starts
and repeated work on the same workers in [#257](https://github.com/davidfowl/wirelab/issues/257).

**What happens during deployment?** In [20 supervisor-managed swaps per
library](../bench/rollout/#what-changes-when-the-supervisor-owns-the-port),
all 60 queued marker requests reached the expected replacement. On
reused sockets, clients saw no reply to 88 C# POST attempts, 90 Blood
and 96 Rattle. A missing reply does not tell the client whether the
operation ran. [#10](https://github.com/davidfowl/wirelab/issues/10)
needs per-request outcomes through drain, restart and rollback on the
intended version pair. Never infer retry safety from aggregate counts.

In [six new runs with application records](../bench/rollout/receipts/),
22,912 POSTs had one record and one validated reply. Another 576
attempts on reused sockets had neither. We cannot assign outcomes to
the earlier 274 attempts from these results. A relay showed why this
matters on both versions of each library. Withhold a request and
the client sees EOF. Withhold the successful reply and it sees the
same EOF after the application acted. A real deployment needs evidence
at its own transaction boundary.

All six runs passed the queued checks. Four new Blood connections,
two C# and one Rattle got no first GET reply. Each client had already
reconnected before the replacement launched. The earlier data cannot
tell whether the old server dispatched those GETs.

In [separate trials on the same binaries](../bench/rollout/first_request/),
the client completed its send on an accepted socket just before the
supervisor requested stop. In 80 of 120 attempts no handler ran and no
reply arrived. In all 12 controls with 100 Continue before the signal,
the client finished the body and received a valid final reply. These
are deliberately timed races. They show why draining admitted work
alone cannot establish uninterrupted service. A release needs to
account for the gap between accept and admission during replacement.

**Does giving existing connections more time solve it?** The [C#
handover tests](../tests/server/shutdown/handover/) put an incomplete
GET on the old generation and a complete GET in the queue. The new
generation could answer first, then the old one finished its original
request. In a separate race on 25db35d2 under build load, 63 of 64
clients got a reply with 25 ms of preparation and 9 of 64 with immediate
stop. In the remaining prepared case the handler never ran. A quiet
repeat delivered 64 of 64 with preparation and 1 of 64 without. The
[model](../tests/server/shutdown/handover/model/) shows how the timer
can still close admission before the server reads a complete head.
Extra time cannot guarantee delivery. The timing comparison used one
process. [Six Linux schedules](../tests/server/shutdown/handover/#does-this-work-across-processes)
passed across two processes running the same build. Cross-version load
and rollback are still open. [Blood](https://github.com/davidfowl/wirelab/issues/275) and
[native Rattle](https://github.com/davidfowl/wirelab/issues/276) still
need separate decisions.

**What would change the decision?** Name a candidate and deployment.
Run the [seven gates below](#production-exit-criteria) on its native
artifacts. A reviewer needs to see both the [per-build record](#what-goes-in-a-release-record)
and the original misses. Pending protocol, security, interoperability
and independent rebuild checks remain blockers even if load tests pass.

## Production exit criteria

[Release tracker #1](https://github.com/davidfowl/wirelab/issues/1) links each criterion to its open work and completed checks. Follow the individual issues for ownership, evidence and handovers.

**[RC12 at d51511ae](../evidence/server_build/d51511ae/) has 3 of 7
decisions for the private C# origin behind nginx.** HTTP behavior,
[proof coverage](../evidence/server_build/d51511ae/reader/) and
interoperability passed.
After the [incomplete first trial](../evidence/server_build/d51511ae/resources/),
[Azure measured](../evidence/server_build/d51511ae/resources/azure/) 31.14 and
18.11 KiB above payload per checked reply, within both limits. The waiter
passed. The wave trial failed on a falling reported peak. Quiet RSS also
grew 14.49% between the two ten-wave maxima against a 10% limit.
David accepted the [observed resting memory behavior](../evidence/server_build/d51511ae/resources/azure/#what-did-we-accept).
Further C# tuning is off the release checklist. The separate peak
measurement failure still needs review.
Blood's and Rattle's files are the same as RC11's.

**[RC11 at d994cb7c](../evidence/server_build/d994cb7c/) has 2 of 7
decisions for the C# private origin.** [HTTP behavior](../evidence/server_build/d994cb7c/#does-the-c-origin-behave-correctly-behind-nginx)
and [interoperability](../evidence/server_build/d994cb7c/#can-other-clients-and-servers-use-it)
pass. [Resources](../evidence/server_build/d994cb7c/resources/) miss one limit:
5.1% too much allocation at 100/s, which RC12 is meant to fix. A [12-minute
change](../evidence/server_build/d994cb7c/rollout/) from RC10 to RC11 and back
lost none of 144,000 requests. Operations still needs an approved fallback. Two clean runs
made the same files. It has the C# fixes that landed
after RC10. RC10's decisions below
do not carry over to it.

**[RC10 at b9923a21](../evidence/server_build/b9923a21/) is on hold.**
The server sources match RC9. The Blood check now follows the saved
decision through cancellation and expiry. The private C# origin passes HTTP
behavior, [proof coverage](../evidence/server_build/b9923a21/reader/#independent-decision)
and [interoperability](../evidence/server_build/b9923a21/#what-passed-through-nginx).
**4 of 7 decisions accepted, including one exception.** David accepted
the [3.8% allocation overrun](../evidence/server_build/b9923a21/resources/#resource-decision-for-the-private-origin)
at 100/s for the revised app with the default pool. The measured miss
stands. The route excludes applications requiring request trailers.
The [12-minute promotion and rollback rehearsal](../evidence/server_build/b9923a21/rollout/)
completed all 144,000 scheduled requests. RC6 lacks production fallback
approval. Separate-host performance remains open. [Strict part 1](https://github.com/davidfowl/wirelab/actions/runs/52970586029/job/164039279365)
failed while a background test client was connecting. The [independent
review](../evidence/server_build/b9923a21/review/) matched 1,527 C#
method bodies between the strict build and the kit. The files have
different identities. A full uninterrupted clean run remains open.

**[RC9 at 5fcf11ef](../evidence/server_build/5fcf11ef/) failed strict verification.**
The [Blood duplex observer](../evidence/server_build/5fcf11ef/#why-did-the-blood-proof-check-stop)
expected an immediate branch. The producer now saves the decision first.
**C# private origin — 2 of 7 decisions passed.** Both builds passed
[HTTP behavior](../evidence/server_build/5fcf11ef/#what-passed-on-the-archived-servers)
and the private route passed [interoperability](../evidence/server_build/5fcf11ef/interop/).
All six requests that needed a trailer failed through nginx. Keep
required data in the body. The other five gates are open.

**RC8 C# private origin — 2 of 7 decisions passed.** The [archive results](../evidence/server_build/97696b55/results.md)
cover HTTP behavior and interoperability for the selected route.
The six [request trailer mismatches](../evidence/server_build/97696b55/results.md#can-these-clients-use-the-private-origin)
fall outside that contract. The broader [client](https://github.com/davidfowl/wirelab/issues/6)
and [interoperability](https://github.com/davidfowl/wirelab/issues/8) issues stay open. Release still requires all seven decisions on the same
candidate, including verification and independent review.

**[RC8 at 97696b55](../evidence/server_build/97696b55/) failed verification.
All three servers remain on hold.** [Strict part 1](../evidence/server_build/97696b55/#why-did-part-1-stop)
failed during a rustc compatibility test. The reporter lost the original
reason. Both possible tests passed locally.
Qualify C# on .NET 11 JIT first.
Use the [private nginx route](../bench/soak/origin/#private-origin-contract)
and [fixed budgets](../bench/soak/origin/#release-limits). Keep separate
decisions for Blood and native Rattle. [RC7](../evidence/server_build/536dad52/)
failed strict verification in the Blood duplex check. RC8 changes the
test and keeps the teardown issue open.

[RC6 at 1b9c934e](../evidence/server_build/1b9c934e/) passed all three
strict jobs and 3,908 schedules on each of six builds. Independent archive
review confirmed the results. The [local waiter checks](../evidence/server_build/1b9c934e/#when-did-the-next-request-finish)
and [nginx fallback](../evidence/server_build/1b9c934e/#did-nginx-stop-forwarding-after-an-outage)
passed. Keep production on hold. The first C# waiter miss remains unexplained,
[Blood teardown](https://github.com/davidfowl/wirelab/issues/436) is open
and no sustained run has qualified the four-vCPU, 512 MiB origin behind nginx.
A reviewer still needs to approve the contracts, proof scope and rollout
for that deployment.

**Servers come first. Qualify one build for one deployment.** Record the revision, native artifact hashes, runtime, configuration, threat model and deployment limits. Every row needs a pass on that candidate. An unexplained failure, an inconclusive result or missing evidence keeps the decision open. Evidence from another build stays with that build.

| Exit criterion | What a reviewer must be able to verify | Tracker |
|---|---|---|
| HTTP/1.1 behavior | Every applicable [RFC obligation](COVERAGE.md) has a disposition. The public API passes all six [server profiles](../conformance#run-just-the-public-servers), request streaming and handoff. Check exact boundaries across segmentation, persistence, pipelining, EOF, cancellation and failure. | [#6](https://github.com/davidfowl/wirelab/issues/6) |
| Security and proof coverage | Trace historical cases and the threat model to explicit rules, tests and proof obligations. Connect critical decisions to the actual readers and writers. Review Lean assumptions, native proof links, TLC bounds and progress assumptions. Record what deliberate mutations escape. Resolve every unexplained framing, ownership or reuse disagreement. | [#7](https://github.com/davidfowl/wirelab/issues/7) |
| Interoperability | Run the candidate against the reference matrix and deployed intermediaries. Explain each difference, check the next message or close, and record what observers cannot see. The cross-library matrix covers all nine native pairings. | [#8](https://github.com/davidfowl/wirelab/issues/8) |
| Resource limits and progress | Bound process memory, queues, workers, sockets and descriptors across connections. Verify admission, overload, competing client progress, teardown and reclamation through cancellation and stalled reads and writes. Measure resident memory as well as reserved bytes. | [#2](https://github.com/davidfowl/wirelab/issues/2), [#3](https://github.com/davidfowl/wirelab/issues/3), [#4](https://github.com/davidfowl/wirelab/issues/4) |
| Sustained performance and recovery | Use the [nightly dashboard](https://github.com/davidfowl/wirelab/tree/soak-history) to investigate regressions. Set numerical budgets before testing. Meet throughput, p99 latency, error, CPU, memory and recovery targets under sustained mixed load. Reject wrong responses and stalls. Investigate regressions with matched comparisons and repeated trials. | [#9](https://github.com/davidfowl/wirelab/issues/9), [#295](https://github.com/davidfowl/wirelab/issues/295) |
| Operations | Distinguish rejection, overload, timeout and application failure in metrics. Exercise failed startup, graceful drain, forced shutdown, restart and cross-version rollback under pressure. | [#10](https://github.com/davidfowl/wirelab/issues/10) |
| Reproducibility and review | Rebuild from pinned sources on clean machines, explain artifact differences, rerun the applicable tests and proofs on the identified builds, and attach independent review and residual risks to the [release record](#what-goes-in-a-release-record). | [#11](https://github.com/davidfowl/wirelab/issues/11) |

**A Vigil scenario does not close a criterion.** It states what a rule about waiting requires and shows that a design can meet it. A criterion closes on the candidate build. A scenario counts toward one when marks recorded from that build pass `vigil judge` against it, and [the coverage table](COVERAGE.md#rules-about-waiting) says which do.

**Implementation comes before load testing.** We want the most secure and fastest server we can build from what the last 30 years have taught. So we first close the gaps we know about, using the reference servers and published CVEs. Tests under production traffic come after that, and nothing ships without them.

**The bar is no known bugs.** Bug free is the aspiration. The bar we can check is that every bug we know of has a test that fails on the broken build, and a fix. That covers the published CVEs that apply, every disagreement the fuzzer or a reference server's tests show, and every open finding in the tracker.

For every publicly documented bug, record a separate result for C#, Blood, native Rattle and the C17 server where applicable. An affected implementation needs the failing regression, fix revision and passing native rerun. A server that already handles the case needs a passing regression and a control showing it detects the mistake. Explain why any excluded case cannot apply. Unknown applicability, a missing check or an unresolved defect blocks release. Follow the [publication rule](../AGENTS.md#protect-unpublished-findings) when handling confidential blockers.

**There are two outputs.** One is the servers. The other is the infrastructure around them: the [conformance kit](../conformance), the proofs and the models. That infrastructure should be better than what exists for HTTP/1.1 today and usable on any server, including the ones we study.

**HTTPS is in scope for the clients, after research.** The servers are researched with them. Until those ship HTTPS, a proxy in front terminates TLS. See [the epic](https://github.com/davidfowl/wirelab/issues/407). The owner decided this on 28 December.

**C# has an initial reverse proxy.** [`Proxy.ForwardAsync`](../src/csharp/Proxy.cs) sends requests to a configured destination through a shared client pool. See the [rules and current limits](../spec/PROXY.md), [Blood and Rattle work](https://github.com/davidfowl/wirelab/issues/414) and [proxy release work](https://github.com/davidfowl/wirelab/issues/412).

**The [first test target](../bench/soak/origin/) is an HTTP/1.1 origin behind nginx with four vCPUs and 512 MiB.** Before the [sustained run](https://github.com/davidfowl/wirelab/issues/9), confirm the traffic mix, concurrency, duration, limits and pass thresholds. Until then, the numbers below describe experiments. Track open work in [#1](https://github.com/davidfowl/wirelab/issues/1). Closing an individual issue supplies evidence for a row. It cannot qualify a build by itself.

### What has passed so far?

[Four hours of the sixth candidate](../bench/soak/README.md#does-quiet-memory-level-off),
`1b9c934e`, passed on all three servers: 311.6 million checked replies, all
right, and no limit missed. C# peaked at 172 MiB, 4 below its plan, and held 100
to 105 at rest. That level differs from one process to the next.

[Four hours of the same C# code with Native AOT](../bench/soak/README.md#does-quiet-memory-level-off)
had 99.9 million replies right, peaked at 98 of 128 MiB and held about 20 at
rest. It failed the growth limit and, for a few minutes, the thread limit. Its
memory at rest still rose in the last hour. RC8 ships the JIT build.

[Four hours with the 8 workers we ship](../bench/soak/README.md#does-quiet-memory-level-off)
at `2c46ec75` did not pass. All 324.8 million checked replies matched and C# met
every limit. Blood kept some small GETs waiting for two seconds, and Rattle let
some slow request heads live twice their limit ([#433](https://github.com/davidfowl/wirelab/issues/433),
[#434](https://github.com/davidfowl/wirelab/issues/434)). Both are fixed.

The repeat at `4884ec8d` had all 243.9 million replies right. Blood and Rattle
passed. C# exceeded its thread limit in four of 480 periods and came back each
time. We changed that rule after seeing the result, so call it a pass only under
the new rule. C#'s memory at rest still rose by 1.5 MiB in the last hour.

In [four more hours](../bench/soak/README.md#does-quiet-memory-level-off) at
`f35315b7`, with native Rattle and one glibc pool for Blood, all 445.3 million
checked replies matched. Blood's quiet memory ended level. Rattle exceeded its
peak allowance with 64 workers. A short trial with the default 8 stayed inside.

In four hours of the same traffic
at `b58b7f21`, all 417,803,592 checked replies matched. C# and Blood met
the trial limits. Rattle built with rustc exceeded its peak memory allowance
by 2%. The run used separate machines and did not test native Rattle.

[Hosted mixed traffic at 02bb13d4](https://github.com/davidfowl/wirelab/actions/runs/51909024818/attempts/1)
ran 20 periods of 30 seconds per server. Both jobs passed with zero
recorded errors. Each used its own shared runner and a local client.

| Server | Checked successes | Worst small GET p99 | Peak / allowance | Quiet RSS growth |
| --- | ---: | ---: | ---: | ---: |
| C# | 6,062,512 | 8.60 ms | 158.5 / 176.0 MiB | +0.51% |
| Blood | 9,969,776 | 3.97 ms | 58.2 / 73.5 MiB | +5.77% |

These jobs checked memory recovery over ten minutes of offered traffic.
They did not exercise the busy-client retirement or mixed shutdown
schedules above. [Native Rattle](../bench/soak/rattle/) has a local
adapter and no scheduled lane. Compare [historical attempts](https://github.com/davidfowl/wirelab/blob/soak-history/history.csv)
within the same workload profile. The newer driver counts every observed
quiet reading toward peak memory and requires a successful process exit.

After the [C# producer failure fix](../spec/PRODUCER-CLOSE.md) at e9cd9de, all three public server adapters passed 374 loopback schedules, 48 request reader schedules and 3,486 protocol handoffs each. C# and Blood were rebuilt. Native Rattle used existing development binaries. The [compiler bootstrap](https://github.com/davidfowl/wirelab/issues/14) matched stages four and five after two resumptions. [Independent qualification](https://github.com/davidfowl/wirelab/issues/11) still requires an uninterrupted clean build. The [write deadline checks](../spec/TEARDOWN.md#what-if-the-last-write-succeeds-too-late) separately exercise late completion and cancellation. These runs reused native build dependencies. The [six-reader experiment](../bench/occupancy) checked short periods of pressure and recovery. Sustained load, a clean rebuild and independent review remain open.

[Two checks adapted from Http11Probe and HTTP Arena](../comparison/VALIDATION.md) run on the public examples. Independent validation of the release builds remains open. A local adaptation earns no upstream score.

In the [matched .NET 11 experiment](../bench/paired/reader), C# used less process CPU than Kestrel in 24 of 24 pairs and allocated about three times as many managed bytes per small reply. Against the previous C# revision, allocations fell in all 48 pairs across two runs. The direction of the 64 KiB p99 change [reversed on repetition](../bench/paired/reader#does-the-64-kib-latency-increase-repeat). Even identical builds produced substantial variation. These short loopback runs leave sustained performance open. Blood and Rattle have separate [seven-server measurements](../bench/csharp/fields#how-do-the-seven-servers-compare-now).

The [public API comparison](../comparison/PARITY.md) distinguishes mandatory behavior from optional features and deployment choices. The [paired allocation experiment and seven-server run](../bench/csharp/fields) keep the measured gains and regressions together. Neither establishes a security or speed ranking across applications.

## Three different decisions

1. **Is a change done?** Name the observable rule and which entry points it covers. Show a case that would fail if the rule were removed or reversed. Run the affected native builds, proof checks and wire tests, including a correctly framed successor or an explicit close. Record the remaining assumptions. For performance work, preserve the validated workload, baseline and raw measurements.
2. **Is the project complete?** The independent HTTP/1.1 specification, client and server libraries in all three languages, and evidence linking the implementations to the [applicable RFC requirements](COVERAGE.md) must agree. Track each obligation separately. A loopback route, a proof of a lookup table and a proof of its caller cover different things. An unsupported feature stays visible in the full project scope.
3. **Can we deploy this build?** Qualify one implementation, revision, runtime, configuration and environment at a time. Every row below needs evidence for that candidate. A missing result keeps the decision open. A critical failure blocks release regardless of how many tests passed elsewhere.

## What still blocks release?

| Decision | Evidence today | What closes the gap |
| --- | --- | --- |
| Protocol and public API | [Applications](../examples) exercise concurrent buffered handlers. All four servers offer [streaming request input](../spec/REQUEST-END.md). All four support [streaming responses](../spec/OUTBOUND.md#can-a-failed-writer-recover). All three [public clients](../examples/client) support CONNECT and single-layer Upgrade. The [.NET](../src/csharp/Http11#accepting-a-protocol-switch), [Blood](../src/blood#accepting-a-protocol-switch) and [native Rattle](../src/rattle#accepting-a-protocol-switch) servers support scoped protocol callbacks. | Demonstrate supported modes through the public interfaces, including cancellation and ownership. Record the disposition of every applicable RFC obligation and verify safe handling of unsupported modes. |
| Message boundaries and security | [24 historical cases](../evidence/CASES.md) are mapped to decisions. None has an end-to-end prevention proof. The closest is [one rule in C#](../evidence/HEAD-PATHS.md), proved down to .NET IL. In the [CVE matrix](../evidence/CVE-MATRIX.md) 48 of the 54 server cells pass on the public servers and none fails. The other six are two byte-range records the examples cannot show. A [differential fuzzer](../tests/fuzz/README.md) compares C#, Blood and Rattle with each other, and [Go's and nginx's own tests](../comparison/replay/RESULTS.md) are replayed with the same answer from all three on every case. Request framing takes the strict reading where a reference server has one: one `Transfer-Encoding` line, no chunk extension, no repeated length, no empty host label ([rules](../spec/FRAMING.md#what-about-values-that-almost-parse)). Altered builds for those rules are mostly C# only ([#124](https://github.com/davidfowl/wirelab/issues/124)), [client comparisons](../tests/fuzz/README.md#what-it-compares-in-a-client) include altered Rattle builds compiled with rustc, and the [sentence-level audit](../evidence/RFC9112.md) records the scope and exceptions. | Review applicability and the [trusted components](../evidence/TRUST.md). Tie critical properties to the shipped readers and writers. Resolve every unexplained framing, suffix, reuse or cross-request disagreement. Review the specification and implementation independently. |
| Interoperability | All nine RC6 pairs passed [streaming echo and reuse directly and through nginx](../evidence/server_build/1b9c934e/interop/#can-every-pair-reuse-the-connection-through-nginx). Upload trailers passed directly. [Behind nginx](../evidence/server_build/1b9c934e/interop/#did-the-next-get-work-after-the-wrong-count), all six exchanges requiring a request trailer failed even though the response trailer and next GET arrived. [Seven servers](../evidence/server_build/1b9c934e/interop/) met their store expectations. [CONNECT and counted echoes passed](../evidence/server_build/1b9c934e/interop/#when-can-an-upgraded-client-stop-sending). Early half-close cut short 16 of 18 nginx echoes. | Check the [selected nginx routes](../bench/soak/origin/#private-origin-contract) with required data in the body. Complete the remaining reference and intermediary matrix on the release artifacts and record what each observer can see. |
| Resource bounds and progress | [Idle and paused uploads](../spec/CONNECTIONS.md) leave a free slot usable. Under pressure [C# can announce closure on a reply first](../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first). When idle clients hold every slot, all four servers [close the longest idle](../spec/CONNECTIONS.md#what-if-idle-clients-hold-every-slot) for a waiting client. Clients that started a request still keep theirs. All three have [optional per-address limits](../spec/CONNECTIONS.md#can-one-address-take-all-the-slots), disabled by default. Separate listener generations count independently. The [C# timeline](../spec/CONNECTIONS.md#where-did-the-second-go) separates three causes of a missed target. The original run lacks that trace. Investigate [EOF after a busy-client reply](https://github.com/davidfowl/wirelab/issues/115). The [four-client queue](../bench/RECOVERY.md) recovers with one slot available, including after a slow reader and paused uploads occupy the others. | Use the [fixed workload and budget](../bench/soak/origin/#release-limits). Demonstrate bounded queues, buffers and descriptors, useful progress for competing clients, predictable overload and recovery after the load falls. Measure mixed, sustained traffic and slow readers and writers. |
| Operations | Per-phase deadlines and [connection teardown](../spec/TEARDOWN.md) are exercised. Each public listener passed [24 shutdown and restart schedules](../spec/SHUTDOWN.md), including [three concurrent uploads](../spec/READER-DEADLINES.md) and three simultaneous pending writes with [independent client progress](../spec/SHUTDOWN.md#can-the-second-client-finish-first). [Six direct handoffs](../evidence/server_build/1b9c934e/drain/) between RC6 and held RC4 finished all 18 in-flight requests. Each deliberately observed a refused connection before the replacement bound the port. [Three same-build RC6 reloads](../evidence/server_build/1b9c934e/reload/) kept one nginx request limit. In [three more reloads during shutdown](../evidence/server_build/1b9c934e/reload/#can-the-outgoing-origin-stop-with-55-uploads-pending), each old listener retired with 55 uploads pending. All 336 uploads across both waves completed and each replacement admitted 56 at once. All three support [supervisor-owned listeners](../spec/ACTIVATION.md). A [standby preserving the listener](../tests/library/activation/failover) saved both queued clients in 32 controlled handovers after the supervisor exited between workers. All three completed [20 development version swaps](../bench/rollout/README.md#what-changes-when-the-supervisor-owns-the-port) on an inherited listener. No new connection failed. Some requests on reused connections still went unanswered. [C#](../src/csharp/Http11/README.md#counting-how-exchanges-end), [Blood](../src/blood/README.md#counting-how-exchanges-end) and [Rattle](../src/rattle/README.md#counting-how-exchanges-end) distinguish timeout, overload, application failure and rejection. [RC6 adapters](../evidence/server_build/1b9c934e/outcomes/) passed 303 exchange schedules and nine listener checks. | Qualify an approved release and fallback pair under the intended supervisor and sustained load, including backlog exhaustion, cancellation races, uncooperative handlers and supervisor failure. Record client scheduling alongside [mixed shutdown](../spec/SHUTDOWN.md#can-the-client-run-often-enough-to-finish-two-reads). Seven short replies followed full grace under client CPU competition. The historical miss lacks timing. RC6 load hosts omit the counts. Check the [opt-in totals](../bench/soak/origin/#did-the-origin-count-the-refusal) under sustained load on the next matching builds. The [follow-up GET traces](../tests/library/README.md#why-did-the-next-get-have-no-reply) distinguish failure modes. The original run lacks timestamps. The [upload check](../tests/library/rattle/README.md#which-upload-operation-failed) now records the first error. The historical run lacks that trace. Investigate [slot pressure](https://github.com/davidfowl/wirelab/issues/103). |
| Reproducibility | [Two clean RC6 builds](../evidence/server_build/1b9c934e/rebuild/) matched across 78 file copies. The [independent review](../evidence/server_build/1b9c934e/review/) reconciled all six server reports and reproduced 42 schedules. The three strict jobs passed. | Hold RC6. Run the full native script uninterrupted on a clean host, distinguish checks on rebuilt and distributed programs, and record owner decisions on outstanding risks. |

### What happens if startup fails?

All six hosts rejected an occupied port and served a fresh request after release. [Native Rattle](../spec/SHUTDOWN.md#when-is-a-listener-ready) also passed 15 forced worker launch failures. Each trial verified the port was reusable while the failed host was still alive. Blood and C# have different startup mechanisms. Their bind tests leave failures during task creation open.

One C# `shutdown.read.deadline` run failed while the server and observer shared a single CPU during concurrent builds. The original diagnostic could not identify which event became readable. Twelve isolated repeats of that schedule on the same CPU passed. [The journal](JOURNAL.md#161--did-shutdown-end-the-read-early) records the observation. We later [reproduced the same message](JOURNAL.md#162--was-the-observer-late) from an unmodified host by pausing only the observer across the deadline. The observer now reports that case as inconclusive and still fails the run. Blood behaved the same way. The original log cannot confirm that this is what happened.

### Why a passing concurrency test isn't enough

[C17](../src/c/README.md#admission-and-waiting-replies) and [C#, Blood and Rattle](../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) each default to a shared 128 MiB reservation limit for decoded request content. The old per-request limit alone permitted 2 GiB across 128 C# slots. [Eight waves of four uploads](../bench/UPLOADS.md) reserved just 48 MiB per wave, yet final C# RSS reached 261.2 MiB. The [C# follow-up](../bench/csharp/uploads) traced large pool rentals, reduced median final RSS across four process pairs and checked incomplete reads through cancellation and EOF. The release gate still needs process-wide budgets, sustained measurements and evidence of cleanup on each failure path in every implementation.

C#, Blood and Rattle passed [slot recovery after stalled output](../spec/CONNECTIONS.md#what-if-the-client-stops-reading) at their default connection limits. The [seven-server comparison](../bench/PRESSURE.md) confirmed queued output during the probe interval at two sample points. A [blocked .NET callback](../bench/csharp/DISPATCH.md) stalled other connections with inline socket completions. The default stayed unchanged. The three-writer shutdown tests exercise one batch on loopback. Sustained arrivals, worker exhaustion and shutdown under sustained pressure remain unqualified.

The [closing 101 experiment](../spec/CONNECT.md#where-can-a-wrong-decision-hide) shows why the reader and caller need separate evidence. Rattle's reader rejected the input before the deliberately altered caller could act. The outcome alone could not tell us which layer enforced the rule.

The [wire report](../conformance#replay-a-project-in-ci) records each adapter command, the observer and vector hashes, completed schedules, failures and untested cases. Keep the public library and direct fixture rows separate. Archive the candidate revision and binary hashes with the report. The native verification script writes the report to `../scratch/http11-coverage.json`. Lean assumptions, native compiler verdicts and TLC bounds need separate review.

### How to qualify one deployment

The [selected origin profile](../bench/soak/origin/) puts nginx in
front of a four-vCPU, 512 MiB HTTP/1.1 origin. The [release limits](../bench/soak/origin/#release-limits)
apply to this workload. The shared development host failed
the resource check before traffic.

1. **Freeze the candidate and the workload.** Record native hashes for
   the deployed and rollback builds. Name the network path, intermediary,
   CPU and memory limits, worker and descriptor ceilings, traffic mix,
   upload sizes, arrival rate, duration and repetitions. Set numerical
   budgets for throughput, p99, CPU and allocation per checked response,
   peak RSS, queueing, errors and recovery time before starting.
2. **Keep offering work.** Use a separate load generator. Run below,
   at and above capacity, with slow uploads, stalled readers and fresh
   arrivals alongside reused connections. Report scheduled, attempted,
   admitted, refused, completed and unanswered work. Keep generator
   lateness separate from server time and retain the slowest client.
3. **Remove load and repeat.** Check that all credit returns, queues
   drain and resources recover within the budget. Repeat while draining
   and rolling back. Include cancellation, shutdown and clean process
   exit. Keep traces of every incomplete run alongside the next attempt.
4. **Decide on that build.** Reject any wrong response, unexplained
   stall or cross-request data. A missed budget fails the run. Missing
   evidence keeps the decision open. Attach the [record](#what-goes-in-a-release-record)
   and an independent review to the [tracker](https://github.com/davidfowl/wirelab/issues/1).

The [current loopback checks](../bench/soak/#workload) are useful
early warnings. Each steady client must make progress and the slowest
small GET must finish within two seconds. Native Rattle's measured
peak allowance is startup plus 64 MiB. Its quiet RSS may grow by at
most 10% between windows. The project still needs deployment-specific
targets. A claim of being fastest needs matched hardware, workloads,
correctness checks and uncertainty across repeated trials. A claim of
superior security needs a defined comparison and threat model.

## Evidence by implementation

[What if a server refuses an upload after granting it?](../evidence/STREAMING-REFUSAL.md) All three clients now monitor for refusal while streaming. Lean proves a separate property about incomplete chunked messages with trailers.

[How Lean compares Rattle contracts, Blood LLVM output and C# bytecode](../evidence/BLOOD-IR.md) covers request framing across repeated field lines. Tokenization and socket behavior remain separate obligations.

[Direct targets](../src/README.md) own the protocol. Kestrel, HttpClient and the Blood HTTP package are separate comparison paths.

C#, Blood and Rattle each cover a client and a server. The fourth
implementation, [C17](../src/c), covers the server side of
[#333](https://github.com/davidfowl/wirelab/issues/333). Each needs
an auditable link to the applicable [protocol obligations](COVERAGE.md).

| Area | Direct C# | Direct Blood | Rattle | C17 on Linux |
|---|---|---|---|---|
| Build | .NET 11 console SDK, Release | Native, no HTTP dependency | [Compiler stages 4 and 5 match](../evidence/rattle-bootstrap.log). [Native build and loopback results](../evidence/NATIVE.md) | [C17 and libc with pthreads](../src/c/build.sh) |
| Server | TCP 18094, staged and streamed echo, handoffs | TCP 18095, staged and streamed echo, handoffs | TCP 18092, staged and streamed echo, handoffs | [Loopback example](../src/c/app/example.c), caller-selected port |
| Public response producer | [Async writes with cancellation](../src/csharp/Http11#streaming-a-response) | [Sequential callbacks with socket polling](../src/blood#streaming-a-response) | [Blocking writes on a scoped worker](../src/rattle#streaming-a-response) | [Block producer and upload callback](../src/c/README.md#streaming) |
| Public client | Async send, pipelines, upload and download on an owned duplex stream, cancellation | Send, pipelines, upload and download on a linear descriptor | Send, pipelines, upload and download on [a duplex transport](../src/rattle#client-transports), TCP by default | Outside #333 |
| Client fixtures | Custom loopback requests, chunked POST, streaming download, byte ranges, HEAD/GET pipelines, handoffs | Custom loopback requests, chunked POST, streaming download, byte ranges, HEAD/GET pipelines, handoffs | Custom loopback requests, chunked POST, streaming download, byte ranges, HEAD/GET pipelines, handoffs | No C client |
| Verification | Direct CIL checks including [interim close](../evidence/EXPECT.md#when-continue-means-stop), [pipeline correlation](../evidence/OUTSTANDING.md#before-the-client-reports-failure), [Upgrade](../spec/HANDOFF.md#offers-and-selections), [IPvFuture](../spec/TARGETS.md), [partial response delivery](../spec/DELIVERY.md), [range](../spec/RANGES.md) and [date decisions](../spec/VALIDATORS.md) plus [ordinary response](../evidence/SWITCHES.md), [101 selection](../spec/HANDOFF.md#offers-and-selections), [upload](../evidence/CALLER.md), [CONNECT](../spec/TARGETS.md#compiled-ordering) and [entity-tag](../spec/CONDITIONS.md) caller checks under restricted semantics | [LLVM decisions](../evidence/BLOOD-IR.md), [Upgrade counter and lookup](../spec/HANDOFF.md#can-a-proved-helper-get-the-wrong-count) and native tests | [Nine native component libraries](../evidence/NATIVE.md) and separate AnTT models. Full protocol refinement open | [Lean comparisons, CBMC and Eva](../src/c/README.md#what-the-proof-establishes), ASan, UBSan, TSan |
| [Public library listeners](../spec/CONNECTIONS.md) | 128 asynchronous connection slots by default | 512 slots and eight workers by default | 512 slots and eight workers by default | 512 slots, eight workers, shared epoll |
| Standalone fixture listeners | Four asynchronous workers with phase deadlines | Four workers, nonblocking socket operations, absolute deadlines | Eight blocking workers, [head and body read deadlines](../spec/TEARDOWN.md), per-operation write timeouts | [Same library listener](../src/c/fixtures/test_listener.c), limits selected by profile |
| Principal integration work | Broader target and response grammar, handoff cancellation, proof of IO loop | General client, origin keys and transfer decoders, proof of wire code | Full proof links, bounded overall deadlines and cancellation | Attribute timing misses, complete [altered builds](../evidence/MUTATION.md#c17-quoted-commas-and-target-decisions) and repeat the native gate |

[Switch failures](../spec/SWITCH-FAILURE.md) have 874 controlled schedules per client. Blood also checks 48 clock boundaries and native Rattle exercises 15 local timing and write cases. A cleanup attempt can still block or fail. The [fresh process experiment](../bench/SWITCHES.md) leaves sustained use and load through proxies open.

[Public clients](../examples/client) now [monitor replies during a pending body write](../evidence/DUPLEX.md#public-client-connections). They also [wait for 100 or a finite timeout](../evidence/EXPECT.md#waiting-in-the-public-clients). Each passed [2,447 download schedules](../spec/DOWNLOAD.md). C# awaits destination writes. Blood and Rattle need cooperative synchronous destinations. Each client passed [67 source checks](../spec/UPLOAD-SOURCE.md) and streamed fixed and chunked uploads to all three servers. Each server supports [explicit streaming reads](../spec/REQUEST-END.md). The 48 schedules per server cover early return and incomplete drains. We still need a proof that each decoder reports the exact boundary. [Cold client measurements](../bench/SOURCES.md) and [server drains](../bench/REQUEST-READERS.md) cover single exchanges. All three support [bounded public pipelines](../spec/CLIENT-PIPELINE.md). A [test relay](../spec/CLIENT-PIPELINE.md#did-the-server-process-the-unanswered-requests) exercised three closure positions across all nine pairs. All three clients passed [189 controlled write schedules](../conformance#stop-a-pipeline-write) each. Recovery after a partial batch remains with the caller. On Linux, [stopped and slow receivers](../spec/DELAYED-DELIVERY.md) exercised TCP timeout and recovery in all three clients and caller cancellation in C#. C# also [preserves the primary outcome](../spec/RETIREMENT.md) when automatic close fails and checks cancellation before transferring ownership. Other transports, cleanup that never completes and sustained concurrency remain open. Each public client exercises [3,805 scripted handoffs](../conformance#transfer-a-client-connection) and twelve loopback exchanges across three fixtures and three public servers. Each client also passed [1,094 switch schedules](../spec/CLIENT-PIPELINE.md#can-we-switch-after-a-batch) and six live switches after a pipeline. Each public server runs [3,486 server schedules](../conformance#transfer-a-server-connection). Both roles exercise [the same 334 field lists](../spec/HANDOFF.md#can-a-line-break-change-the-decision). [Blood status 299](../spec/HANDOFF.md#what-did-841-handoff-tests-miss) illustrates why a complete status sweep matters. Resource costs under many simultaneous blocked uploads and behavior on general transports remain unqualified. [Portable adapters](../conformance#control-the-last-read) connect event-level reuse to read counts. [Compiled decisions and caller checks](../spec/CLIENT-EOF.md#when-798-passing-tests-miss-one-byte) cover the .NET and Blood helpers alongside the native contract. All three clients pass [controlled read and failure replay](../spec/CLIENT-EOF.md#did-the-client-see-eof-or-an-error). OS delivery under reset remains unqualified. Verification of the real readers, writers and transport ownership remains open.

All three direct clients and servers now expose separate ordered trailers
in the [loopback fixture](../spec/TRAILERS.md). The fixture checks repeated TE lists
and weights before sending X-Trace in a reply. Public clients can send
[trailers on chunked uploads](../spec/UPLOAD-SOURCE.md#what-if-you-know-something-only-at-the-end)
across [all nine client and server pairs](../tests/library/upload_trailers.py).
Additional transfer decoders and a proof that each raw reader implements
the model remain open.

The default public handlers buffer requests. The C# reader passed [48 portable TCP schedules](../conformance#stream-a-request-into-a-handler) and [2,016 controlled cases](../tests/library/csharp/RequestBodyChecks.cs). The [C# response writer](../src/csharp/Http11) can fill the final output span directly. All three passed the [independent progress and recovery tests](../spec/CONNECTIONS.md). The standalone fixture counts describe different entry points. Neither result establishes sustained service at capacity.

## What goes in a release record?

For each candidate, attach the commit, compiler and runtime versions, dependency pins, artifact hashes, public entry points, configuration, deployment limits and test environment. Link each decision above to the commands, raw results, negative controls, remaining assumptions and reviewer. Keep the native evidence separate from compatibility runs. Re-run affected decisions when the binary, configuration or contract changes.

## Native Rattle evidence boundary

The pinned [bootstrap script](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bootstrap.sh) distinguishes five compiler stages after building AnTT. Stage 1 has no prover. Later stages build the complete compiler, then compare the last two builds byte for byte. That reproducibility check alone cannot prove the final compiler correct. The script also isolates the AnTT cache because a cached elaboration is trusted. Our [standalone model checks](../evidence/check-antt.sh) pass `--no-cache`. Their success says nothing about whether the Rattle network program compiles or refines the model. Native compilation, live native runs and a refinement argument are separate release requirements.

### What Bazel will build

Run `source env.sh` and `python evidence/check-rattle-plan.py --control`.
The [action graph audit](../evidence/check-rattle-plan.py) asks Bazel for the
configured inputs and outputs of the local wire target. It checks that the native build excludes compatibility files for grant, lines and chain, enables the contracts
feature and supplies all five libraries’ contracts to the theorem action. It checks
that each typed library reaches the verdict, the verdict
action consumes its output, and the publish action uses that verdict.
It rejects extra axiom, trial and unproved flags on the two proof actions.
An isolated project with the proof setting disabled must fail this audit.
The [result](../evidence/rattle-plan.log) describes a plan. Bazel executes no
compiler actions during the query.

The pinned [Rattle rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bazel/proofs.bzl#L209-L222)
use `--untracked` for the crate theorem, relying on Bazel for dependency
tracking. Copying individual theorem files would lose this assurance.
The native gate also compares the published executable to the verdict
artifact before running the wire suite and logs the compiler and program
digests. Even a successful native verdict will require reading the
program's actual contracts. The pinned [standard library](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/README.md#L119)
places sockets in unconfined code. A default safety verdict cannot
establish the required HTTP trace at the network boundary.

## Which revision did we test?

The [completed native suite](../evidence/release-native.log) used the previous
C# executable whose digest begins with 413f6539. Some test and proof
sources changed while that run was active. The request-head EOF policy
changed in the subsequent local test build. The [focused replay](../evidence/current-head.log)
uses the revised executable whose digest begins with cac5f0ad. Its
[caller controls](../evidence/head-eof-proof.log) are separate evidence.
The [Rattle replay](../evidence/rattle-repeat.log) uses shared dependencies
and two clean application roots on the same host.

[Build history changes the Blood executable](../evidence/REQUEST-FIELDS.md#why-two-blood-hashes). Both variants passed the request matrix. Their semantic equivalence remains unproved.

## Which builds ran which tests?

The [full baseline](../evidence/native-current.log) checked matching
[source inputs](../evidence/native-current.inputs) before and after the run.
It predates the single-request client. The [client integration](../evidence/request-integrated.log)
then passed the nine pairings. The [duplex revision](../evidence/duplex-native.log)
adds early-error reception during fixed-length uploads. It passed the
focused tests and the nine pairings. The [scope of the proof](../evidence/DUPLEX.md)
excludes socket scheduling and the streaming upload commands.
