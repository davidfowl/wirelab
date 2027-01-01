[Specification guide](../README.md) / **WireLab's Vigil scenarios**

# What do our servers promise, in a form that runs?

[Vigil](../../vigil) is a language for specifications that run. This folder is WireLab's use of it: the scenarios written for our servers, the runs recorded from our builds, and the checks that hold one to the other. The tool, its library and its general examples are in [vigil](../../vigil), which is kept as a repository of its own would be and needs nothing from here.

| Here | What it is |
| --- | --- |
| `*.vigil` | Scenarios and proofs about our servers. The general ones, such as [shutdown](../../vigil/models/shutdown.vigil), [framing](../../vigil/models/framing.vigil) and [reuse](../../vigil/models/reuse.vigil), are Vigil's own examples and stay there. |
| [traces](traces) | Marks recorded from our builds, for `vigil judge` |
| [vectors](vectors) | What a function of a spec returns, for our servers' own tests |
| [check.py](check.py) | What each recording must show, and wrong recordings that must not pass |
| [check.sh](check.sh) | All of it. `scripts/ci/vigil.sh` builds the tool and then runs this. |

```sh
vigil/check.sh        # builds the tool and checks it
spec/vigil/check.sh   # our scenarios and recorded runs
```

A new scenario about our servers goes here. A fact about machines in general goes in `vigil/std`. [How to check a rule about waiting](../../CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) has the steps.

## How do we use it in WireLab?

Alongside the others. [Lean](../../lean) and [Rattle's contracts](../../evidence/NATIVE.md) prove a decision for every input. [TLC](../../tla) explores orders of events. Vigil is for rules about what happens while something waits, where the server's choices need a name, a value and a consequence. [CONTRIBUTING.md](../../CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) says how to add one and what it counts as, and it runs in [the fast checks](../../docs/guide.md#fast-checks-on-main).

| WireLab asks | In | Vigil scenario | Checked against a build? |
| --- | --- | --- | --- |
| When must a reader stop, on whose clock? | [SHUTDOWN.md](../SHUTDOWN.md), [reader_clock](../../tests/server/shutdown/reader_clock/README.md) | [clocks.vigil](../../vigil/models/clocks.vigil) | Yes: 27 recorded .NET trials |
| What is each client owed when a server stops? | [SHUTDOWN.md](../SHUTDOWN.md) | [shutdown.vigil](../../vigil/models/shutdown.vigil) | Yes: [five recorded stops each of C17, Blood, C# and Rattle](../../tests/server/shutdown/vigil/README.md), and five controls each. |
| Can B answer before A has a complete request head? | [C# buffered, projected and streaming handlers](../../tests/server/shutdown/handover/process.py) | [partial_handover.vigil](partial_handover.vigil) | On a one-slot overlap B answers the queued GET first. The client then completes its original head and A replies on the original socket. Ticks record order only. |
| Which generation answers a queued GET while an upload is in progress? | [C#, Blood and Rattle endpoint plans](../../tests/server/shutdown/handover/plans.py) | [plan_handover.vigil](plan_handover.vigil) | The replacement answers the queued socket, refuses an oversized upload before sending 100 and echoes a valid stream. The old plan finishes its buffered upload after stop and before drain. |
| Can RC3 rebind the port and answer while RC4 drains three clients? | [Same-port rollback](../../bench/rollout/overlap/drain/) | [rebind_drain.vigil](rebind_drain.vigil) | [Observation order](traces/rebind_drain.trace) only. RC3 answers before the uploader sends its body. RC4 owes the echo and both blocked replies before drain. |
| Can an idle client delay retirement after nginx reloads? | [#467](https://github.com/davidfowl/wirelab/issues/467) | [origin_retirement.vigil](origin_retirement.vigil) | [Six observations](traces/origin_retirement.trace) place the old worker’s exit after upload release and before origin stop. The driver checks exit status separately. |
| How many idle upstream sockets fit during reload? | [Private nginx profile](../../bench/soak/origin/nginx/) | [nginx_idle_slots.vigil](nginx_idle_slots.vigil) | Model checked at 56 active requests and two idle sockets per worker. Two generations can account for all 64 slots. Closing sockets and direct probes are outside this model. |
| Do old uploads still count against the nginx limit after reload? | [Shared capacity](../../bench/soak/origin/#does-the-limit-survive-a-reload) | [edge_capacity.vigil](edge_capacity.vigil) | [Three RC6 traces](../../evidence/server_build/1b9c934e/reload/) show a local refusal followed by admission after one old upload finishes. Counts derive from held bodies. |
| Can the old listener stop before those uploads finish? | [Origin retirement under load](https://github.com/davidfowl/wirelab/issues/10) | [edge_capacity.vigil](edge_capacity.vigil), scenario 6 | With 55 old uploads and one new upload, nginx refuses GET 57. Returning one place admits GET 58 before drain. After clean exit the replacement takes 56 uploads, nginx refuses GET 115 and all places return. Marks check order only. The driver must verify replies, routing and exit status. |
| Can the standby finish a reload when the primary dies? | [#10](https://github.com/davidfowl/wirelab/issues/10) | [supervisor_takeover.vigil](supervisor_takeover.vigil) | [Nine marks from RC10](../../evidence/server_build/b9923a21/rollout/takeover.trace) during a same-build switch behind nginx on loopback. |
| Who keeps the origin alive when a helper exits? | [Service wrapper](../../scripts/origin/service.py) | [origin_service.vigil](origin_service.vigil) | The [loopback check](../../scripts/origin/live.py) orders seven observations from readiness through wrapper exit. The model checks that SIGTERM starts the four-second wait for the child, which has two seconds of application grace. Early exit and forced stop count as failures. The trace checks order only. |
| Can systemd keep both origins alive through a reload if the helper dies? | [#533](https://github.com/davidfowl/wirelab/issues/533) | [service_reload.vigil](service_reload.vigil) | Scenarios 1 and 2 cover a helper that acknowledges SIGHUP and one killed before replying. Both require a single reload, a fresh reply, completion of the held upload and two distinct old worker exits before stopping the retiring service. The [synthetic controls](check.py) swap adjacent observations. The [driver](../../scripts/origin/switch.py) checks the sender, exit status and reply bytes. The eight marks alone cannot distinguish the helper outcomes or establish elapsed time. |
| Does a full rollback listener survive the helper’s death? | [#534](https://github.com/davidfowl/wirelab/issues/534) | [service_queue.vigil](service_queue.vigil) | The replacement holds 64 direct uploads and 1,024 queued GETs. The first write to finish an upload starts recovery. A GET can reuse its slot while other uploads remain active. The model counts replies in batches and requires all 64 slots back by the final answers. [Synthetic controls](check.py) test the order. The [driver](../../scripts/origin/queue.py) separately checks individual replies and listener identity. Trace ticks indicate order only. |
| What if the primary dies after SIGHUP without replying? | [#528](https://github.com/davidfowl/wirelab/issues/528) | [early_takeover.vigil](early_takeover.vigil) | [Both traces](../../evidence/server_build/b9923a21/rollout/early.trace) show that the standby discovered worker retirement after primary loss. [Both traffic windows failed](../../evidence/server_build/b9923a21/rollout/#what-if-the-primary-dies-before-it-replies). |
| Can the retiring origin finish a slow download after controller loss? | [#526](https://github.com/davidfowl/wirelab/issues/526) | [download_takeover.vigil](download_takeover.vigil) | [Promotion and rollback](../../evidence/server_build/b9923a21/rollout/download.trace) each order 12 observations. The [driver](../../evidence/server_build/b9923a21/rollout/download.py) samples the same unfinished TCP send on either side of takeover and checks all 33,554,469 bytes and EOF before confirming both worker exits. The samples cannot establish continuous blockage or the state of an async callback. |
| Do already queued clients survive controller loss while nginx is full? | [#516](https://github.com/davidfowl/wirelab/issues/516) | [backlog_takeover.vigil](backlog_takeover.vigil) | [Two observed orders](../../evidence/server_build/b9923a21/rollout/backlog.trace) at 1,024 waiting clients. [Replay](../../evidence/server_build/b9923a21/rollout/backlog.py) checks each reply. The [hosted observations](../../evidence/server_build/b9923a21/rollout/hosted-backlog/backlog.json) confirmed the 1,024 limit missing from the local recording. |
| What happens to clients waiting on nginx’s two listeners? | [#522](https://github.com/davidfowl/wirelab/issues/522) | [proxy_queue.vigil](proxy_queue.vigil) | [Promotion and rollback](../../evidence/server_build/b9923a21/rollout/proxy_queue.trace) each connect 14 marks in order. The model groups 20 pending clients across the two reuseport queues. The [driver](../../evidence/server_build/b9923a21/rollout/proxy_queue.py) checks each listener inode, its queue depth and individual replies. Saturation remains open. |
| Does the first clean worker exit allow retirement? | [#486](https://github.com/davidfowl/wirelab/issues/486) | [worker_retirement.vigil](worker_retirement.vigil) | [Six traces](traces/worker_retirement.trace) place a fresh GET and upload release between the exits. The [driver](../../bench/rollout/receipts/reload/workers/) checks both worker identities. |
| Can a failed bind or a crash cause a POST to be repeated? | [RC8 C# restart](../../evidence/server_build/97696b55/restart/check.py) | [origin_restart.vigil](origin_restart.vigil) | [One trace](traces/origin_restart.trace) checks order. The incumbent finishes POST 1 after a competing bind fails. POST 2 fails before the replacement takes POST 3. The driver checks nginx attempts. A failure leaves application effects unknown. |
| When may the previous origin stop? | [#466](https://github.com/davidfowl/wirelab/issues/466) | [receipt_switch.vigil](receipt_switch.vigil) | [Five observations](traces/receipt_switch.trace) check that both clients see the new origin before retirement. The prior POST receipts and replies are model state only. |
| Which origin gets the next GET on an existing socket after rollback? | [Two live versions](../../bench/rollout/canary/versions/) | [route_switch.vigil](route_switch.vigil) | [Five route decisions per connection](traces/route_switch.trace) for 24 connections through nginx. Either origin may answer an overlapping GET. No timing claim. |
| When can a Blood generation publish readiness and take the first GET? | [Blood listener startup](../../src/blood/shutdown.blood) | [blood_start.vigil](blood_start.vigil) | Model only. Two workers and the guard must arrive before the startup cutoff. A pre-start stop or expiry leaves the queued GET with the host. |
| Which request survives when the listener fills up? | [CONNECTIONS.md](../CONNECTIONS.md), [first_accept](../../tests/server/admission/handover/window/first_accept/README.md) | [ninth.vigil](../../vigil/models/ninth.vigil), [slow.vigil](../../vigil/models/slow.vigil), [workload.vigil](../../vigil/models/workload.vigil) | Compared with two traced Blood runs |
| Can pressure withdraw a grant or reopen the server too early? | [Overload policy](../OVERLOAD.md) | [overload.vigil](overload.vigil) | Two permits, seven GETs and a sample racing admission. [Sixteen transitions](../../tests/server/overload/) checked against decision programs. Listener scheduling is model only. |
| Does pressure affect the right exchange? | [Listeners](../../tests/server/overload/live/) | [overload_listener.vigil](overload_listener.vigil) | Loopback recordings from [C#](traces/overload_csharp.trace), [Blood](traces/overload_blood.trace) and [Rattle](traces/overload_rattle.trace). A granted upload finishes, three GETs cannot reuse a cool sample and a closing response ends the pipeline. Ticks describe order. |
| What does a queued GET wait for when every slot holds a partial head? | [CONNECTIONS.md](../CONNECTIONS.md), [vacancy probe](../../tests/server/admission/handover/window/first_accept/vacancy.py) | [queue_capacity.vigil](queue_capacity.vigil) | [Two Blood runs](#when-does-the-waiters-clock-start) check the order and time after release. Overflow and fairness are model only. |
| Can Blood act twice on a queue observation after a refill? | [#303 checks](../../tests/server/admission/handover/window/) | [refill_notice.vigil](refill_notice.vigil) | Model checked with one replacement or eight steady arrivals. No worker or network delay in the burst. |
| Can one arrival close two idle connections? Can an owner return after a handover? | [CONNECTIONS.md](../CONNECTIONS.md) | [refill.vigil](refill.vigil), [return_window.vigil](return_window.vigil) | Yes, [12 counts and 16 client timelines from native Blood builds](../../bench/blood/current_refill). |
| Did the listener fail or did a request fail? | [Shutdown reporting](../SHUTDOWN.md#did-the-listener-fail-or-did-a-request-fail) | [listener_outcomes.vigil](listener_outcomes.vigil) | [Seven C# listener calls](traces/listener_outcomes.trace) include a failed handler and a timer disposal failure after drain. |
| Can a listener drain after a handler failure? | [Native listener reporting](../SHUTDOWN.md#which-results-agree-across-the-native-listeners) | [native_listeners.vigil](native_listeners.vigil) | [C#, Blood and native Rattle](traces/native_listeners.trace) each report three results across bind failure, drain and grace expiry. |
| When are the origin counters final? | [Upload admission](../../bench/soak/origin/admission.py) | [soak_outcomes.vigil](soak_outcomes.vigil) | Model only. After graceful drain, five `/free` GETs and two uploads count as seven completions. The origin's 503 counts once as overload. All other counters stay zero. |
| When can a host reuse connection slots? | [Shared slots](../CONNECTIONS.md#what-if-two-generations-need-the-same-connection-slots) | [connection_budget.vigil](connection_budget.vigil) | [C#](traces/connection_budget.trace), [Blood](traces/connection_budget_blood.trace) and [Rattle](traces/connection_budget_rattle.trace) cover drain, refusal and failed startup. [Repeat the run](../../tests/server/admission/connection_budget/). |
| Can a cancelled GET still hold a request permit? | [Request lifetime](../CONNECTIONS.md#what-if-a-cancelled-get-keeps-running) | [request_budget.vigil](request_budget.vigil) | [C#](traces/request_budget.trace) records a free connection, a refused POST and a retry after the handler faults. [Repeat the run](../../tests/server/admission/request_budget/). |
| Can stopping one listener free a different host's upload bytes? | [Shared admission](../../tests/server/admission/shared_refund/) | [shared_refund.vigil](shared_refund.vigil) | [Six RC3 TCP runs](../../evidence/server_build/36afed90/refund/) check the balance and both sides of the admission threshold on C#, Blood and native Rattle. |
| Does a successful read outlive cancellation? | [TEARDOWN.md](../TEARDOWN.md#how-does-a-rattle-listener-sample-cancellation) | [read_cancel.vigil](read_cancel.vigil) | [Native Rattle](../../tests/library/rattle/#what-if-the-listener-stops-after-a-successful-read) checks the last byte, trailer EOF and buffered dispatch during grace and after cancellation. |
| Can a replacement spend a stopped handler’s upload credit? | [SHUTDOWN.md](../SHUTDOWN.md#may-the-replacement-spend-a-stopped-handlers-upload-budget) | [generation_credit.vigil](generation_credit.vigil) | [16 C# restarts](traces/generation_credit.trace) check cancellation, EOF, refusal, health and refunds. [Repeat the run](../../tests/library/README.md#upload-credit-across-restarts). |
| How much body may a listener admit, and does the memory come back? | [CONNECTIONS.md](../CONNECTIONS.md#how-much-body-data-may-a-listener-admit) | [credit.vigil](../../vigil/models/credit.vigil), [body_credit.vigil](body_credit.vigil) | [128 C# upload waves](../../bench/deployment/footprint/credit/) check debits, 503 while held, health and full credit return. [Eight restarts](../../bench/deployment/footprint/credit/idle/) check the pause and resumed budget with [upload_idle.vigil](upload_idle.vigil). Process memory and weak references are separate measurements. |
| May another upload use the credit while a final write is pending? | [C# shared budget](../../tests/library/csharp/BodyBudgetChecks.cs) | [response_credit.vigil](response_credit.vigil) | [C# completion and cancellation](../../bench/deployment/footprint/idle/session/after_fields/vigil) on stock, a split loop and an early-release control. |
| Do all first reads wait before the first GET? | [C# task board](../../bench/deployment/footprint/board/park) | [park.vigil](park.vigil) | [48 cohorts](traces/park.trace) of 1,000 sockets each. The supervisor waits for the pending read count before releasing the driver. Ticks encode observation order. |
| When can the benchmark start its first GET? | [Listener backlog](../../bench/deployment/footprint/board/park/backlog/release/) | [dial_release.vigil](dial_release.vigil) | [54 groups](../../bench/deployment/footprint/board/park/backlog/release/trials.jsonl) from the Go driver. Permission and three seconds from dial start must both precede or coincide with release. This checks the driver clock only. |
| Does rearming an accept release the previous socket reference? | [C# after drain](../../bench/deployment/footprint/after_drain) | [previous_peer.vigil](previous_peer.vigil) | [Sixteen traces](traces/previous_peer.trace) from three heap snapshots per process. Stock restores admission but misses the reference target. |
| Can a server skip the drain after sending FIN? | [C# close probes](../../bench/deployment/footprint/after_drain/eof) | [drain_eof.vigil](drain_eof.vigil) | [Six sequences](../../bench/deployment/footprint/after_drain/eof/trials.jsonl) distinguish confirmed receive EOF from readiness. A mistaken skip fails the required drain. Ticks encode order. |
| Can a drain return an array while the read still owns it? | [C# listener and experiment](../../bench/deployment/footprint/board/drain) | [drain_window.vigil](drain_window.vigil) | [32 sequences](traces/drain_window.trace) cover both socket paths, EOF and cancellation. Ticks encode lease order. |
| Does a half-closed socket hold a discard buffer while waiting? | [C# discard loop](../../tests/server/drain_window/) | [discard_window.vigil](discard_window.vigil) | A full 8 KiB read and queued bytes permit another read on the same lease. The order check requires return before a fresh wait and after EOF or read cancellation. |
| Can a producer retry after a failed write? | [Response writers](../../tests/library/writer_retry) | [writer_retry.vigil](writer_retry.vigil) | Four traces each from [native Rattle](traces/writer_retry.trace), [Blood](traces/writer_retry_blood.trace) and [C#](traces/writer_retry_csharp.trace) check both retry orders, transport calls, completion, reuse and the original outcome. |
| Can another GET finish while a response waits for its reader? | [Writer pressure](../../tests/server/writer_pressure/README.md) | [writer_pressure.vigil](writer_pressure.vigil) | The [loopback driver](../../conformance/writer_pressure.py) checks ordered replies on resume or a strict prefix on expiry, then EOF and recovery. Queue samples bracket the independent GET. Ticks encode order only. |
| Can a reused probe finish 1,000 exchanges before a stalled writer expires? | [Native Rattle writer reuse](../../bench/rattle/writer_reuse/) | [writer_reuse.vigil](writer_reuse.vigil) | Connected to [native outcomes](../../bench/rattle/writer_reuse/). A sole worker misses `progress` in push mode or when a piece exceeds the holding budget. Recovery and drain still pass. Python checks bytes and times, Vigil judges order. |
| What happens when both blocked producers exit? | [Writer pressure](../../tests/server/writer_pressure/README.md) · [RC6 observations](../../evidence/server_build/1b9c934e/producers/) | [producer_exit.vigil](producer_exit.vigil) | Each writer must refuse retries. C# samples counts independently. Both refusals and both outcomes precede replacement requests or the final stop report. Marks record order only. |
| Does recovery leave any of the paused sockets open? | [Occupancy experiment](../../bench/occupancy/) | [occupancy_memory.vigil](occupancy_memory.vigil) | Connected to [two recordings](../../bench/occupancy/#what-memory-remains-after-refill). Zero or six paused readers, then eight replacements answering twice. Checks observation order, counts and surviving sockets. Memory and elapsed time are checked separately. |
| Can the first send finish without creating a writer? | [C# candidate](../../bench/csharp/lazy_send/) | [lazy_send.vigil](lazy_send.vigil) | Model only. One buffer, cancellation at entry, exact suffix delivery and one registration across two blocked retries. A report can arrive before the wait. |
| Which failures trigger an accept retry? | [C# slot handoff](../../bench/deployment/footprint/after_drain/handoff) | [accept_retry.vigil](accept_retry.vigil) | [Counters at drain](../../bench/deployment/footprint/after_drain/handoff/retry.trace) for a session setup failure, stock, scoped local and missing filter. The pre-accept case is model-only. |
| Does a readiness report require an idle buffer? | [C# idle waits](../../bench/deployment/footprint/idle/retry) | [idle_retry.vigil](idle_retry.vigil) | [Linux watch traces](traces/idle_retry.trace), [reload](traces/idle_retry_reload.trace) and [shared wait](traces/idle_retry_common.trace) for reuse, EOF and graceful stop. Stock misses the empty destination target in all three. |
| Did the reader need help to answer the next GET? | [TLC schedule on loopback](../../bench/deployment/footprint/idle/retry/race.py) | [idle_race.vigil](idle_race.vigil) | [Sixteen runs](traces/idle_race.trace) returned 200. Only the eight altered readers needed a second notification. [Two inductive checks](../../bench/deployment/footprint/idle/retry/model.md#what-about-repeated-notifications) cover any number of notifications in the model. |
| Did every client finish before the next unpaced wave? | [Three JIT connection groups](../../bench/deployment/footprint/idle/prompt/jit/) | [unpaced.vigil](unpaced.vigil) | [Release and completion times](../../bench/deployment/footprint/idle/prompt/jit/orders.py) from 54 cohorts of 96 waves. |
| Does a slow request move the next offer? | [Fixed mixed workload #471](https://github.com/davidfowl/wirelab/issues/471) | [steady_arrivals.vigil](steady_arrivals.vigil) | Model only. One lane, three offers 100 ms apart. A first reply at 200 ms skips the second offer and lets the third start on time. |
| Does waking late move the cutoff or hide a missed offer? | [Scheduled workload](../../bench/soak/origin/) | [steady_windows.vigil](steady_windows.vigil) | Model only. Lane 10 can start at 149 ms and must skip at 150 or 151 ms. Its planned cutoff stays at 600 s. Four later turns straddle the 30 s reporting boundary. |
| When may the candidate workload start? | [Origin observer](../../bench/soak/origin/resources.py) | [steady_windows.vigil](steady_windows.vigil) | Model only. On a separate 50 ms clock, approval at 49 ms permits dispatch. Rejection, silence and approval at 50 ms withhold it. The model assumes the placement verdict. |
| Does the clock allowance cover the last CPU sample? | [Clock bounds](../../bench/soak/origin/#how-much-can-the-two-clocks-disagree) | [steady_windows.vigil](steady_windows.vigil) | Model only. At 10 ppm, setup and ten minutes of work add 7 ms to 2 ms of opening error. Both shortened checks miss the last boundary. |
| Did the observer follow the same listener? | [CPU attribution](../../bench/soak/origin/#whose-cpu-did-we-measure) | [steady_windows.vigil](steady_windows.vigil) | Model only. Comparing endpoints misses a different listener at reading 21 of 43. The live echo control takes two readings. |
| Can a short wave miss its target because the previous one ran late? | [Driver clock and GC observations](../../bench/deployment/footprint/residency/pauses) | [pacing.vigil](pacing.vigil) | [Three driver traces](traces/pacing.trace) from the Native AOT trial. The [replay](../../bench/deployment/footprint/residency/pauses/pacing.py) checks all 1,140 adjacent pairs. |
| Where did the last wave get by its deadline? | [Dispatch, handler entry and reply checks](../../bench/deployment/footprint/residency/progress) | [wave_progress.vigil](wave_progress.vigil) | [Four measured waves](traces/wave_progress.trace) at both clock bounds. [Replay](../../bench/deployment/footprint/residency/progress/replay.py) checks all 1,152 waves at both bounds. |
| Does a client need to wait for the server to record its send return? | [Reply timing](../../bench/deployment/footprint/residency/reply) | [reply_progress.vigil](reply_progress.vigil) | [Paired GETs](traces/reply_progress.trace) include a client checking a reply first. [Replay](../../bench/deployment/footprint/residency/reply/replay.py) checks 2,554 endpoint judgments. |
| Where was the server when a task board GET ran late? | [Client and server marks](../../bench/deployment/footprint/board/marks) | [board_progress.vigil](../../vigil/models/board_progress.vigil) | [Replay](../../bench/deployment/footprint/board/marks/replay.py) judges 2,137 waiting GETs at both clock bounds. Two have different outcomes at those bounds. |
| Who sends the next byte? | [ContinuePipeline.md](../../tla/ContinuePipeline.md) | [continue.vigil](../../vigil/models/continue.vigil), [continue_order.vigil](continue_order.vigil) | [288 exchanges](continue/) on C#, Blood and native Rattle check the complete grant before content and the no-Expect controls. The worker and deadline rules remain model-only. |
| Where does a request end, and whose reply is this? | [FRAMING.md](../FRAMING.md), [PIPELINING.md](../PIPELINING.md), [REQUEST-END.md](../REQUEST-END.md) | [framing.vigil](../../vigil/models/framing.vigil), [reuse.vigil](../../vigil/models/reuse.vigil) | Framing: [every cut, in C#, Blood, Rattle and C17](../../tests/framing/marks/README.md). Reuse: [four schedules in C#, Blood and C17](../../tests/framing/reuse/README.md) and [native Rattle](../../src/rattle/README.md#checking-connection-reuse). |
| Who holds a worker while a client is slow to take a large reply? | [CONNECTIONS.md](../CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) | [pieces.vigil](../../vigil/models/pieces.vigil) | No |
| Can a larger reply allowance free one worker without enlarging upload credit? | [Native Rattle reply handling](../../src/rattle/src/lib.rs) | [reply_budget.vigil](reply_budget.vigil) | Model only. A subsequent 64 KiB chunk needs 65,545 bytes including framing. A push callback keeps the worker. A five-byte request still exceeds four bytes of credit. |
| Who wins when a request and a stop collide? | [Races](../../tests/server/shutdown/vigil/#what-if-a-request-and-the-stop-collide) | [stop_race.vigil](stop_race.vigil) | Five stops for each of C17, Blood, C# and Rattle, with sixty clients around each. The judge checks that a started request is answered, every other client is told and nothing starts after the listener returned. |
| Who is cut off when the grace period runs out? | [Races](../../tests/server/shutdown/vigil/#what-if-the-grace-period-runs-out-just-then) | [stop_cut.vigil](stop_cut.vigil) | Five stops for each of C17, Blood, C# and Rattle, with thirty handlers and thirty uploads that end around the end of the period. The judge checks that nobody is cut off before it is over, that everybody is told and that the listener then returns. |
| Who holds the rest of a reply that we gave up on? | [TEARDOWN.md](../TEARDOWN.md#what-if-we-give-up-on-a-reply) | [reply_cut.vigil](reply_cut.vigil) | No. [A test](../../tests/library/cut_replies.py) checks Linux socket queues and client resets in all four. A Blood host that names the ordinary close still leaves queued output. |
| Who serves the rest of a batch when its first request blocks? | [CONNECTIONS.md](../CONNECTIONS.md#who-waits-for-a-quiet-connection) | [batch.vigil](batch.vigil) | No. [A test](../../tests/library/quiet_connections.py) makes this happen in Blood, and [the build without the rule](../../evidence/check-quiet-connections.py) fails it. |
| Does a pause of the process end an upload? | [CONNECTIONS.md](../CONNECTIONS.md#who-waits-for-a-quiet-connection) | [pause.vigil](pause.vigil) | No. [A test](../../tests/library/quiet_connections.py) stops Blood and Rattle and lets them go on, and [the build without the rule](../../evidence/check-quiet-connections.py) fails it. |
| How much time does a late request head get back? | [CONNECTIONS.md](../CONNECTIONS.md#who-waits-for-a-quiet-connection) | [late_head.vigil](late_head.vigil) | No. A unit test in [room.rs](../../src/rattle/src/room.rs) does it in Rattle, and [the build with the old rule](../../evidence/check-quiet-connections.py) fails it. |
| Who ends the grace period when handlers block every thread? | [SHUTDOWN.md](../SHUTDOWN.md#what-if-handlers-block-every-thread) | [stop_blocked.vigil](stop_blocked.vigil) | No. [A test](../../tests/library/blocked_stop.py) blocks the whole pool of a C# server, and its control must be late. |
| Does a forced stop return credit before replacement? | [Repeated shutdown](../../tests/server/writer_pressure/mixed/#does-the-next-listener-get-the-upload-credit-back) | [mixed_stop.vigil](mixed_stop.vigil) | Sixteen expirations per library and a final drain. The judge checks balances, cancellation counts and socket retirement. The driver checks the one-to-two-second window. |
| Can two parked downloads leave four bytes of upload credit usable? | [Mixed workload](../../tests/server/writer_pressure/mixed/) | [mixed_replies.vigil](mixed_replies.vigil) | Blood, Rattle and C# traces check a 100 grant, a competing 503, completion and credit reuse before either download resumes. Byte balances are modeled. |
| Who makes room first in a full Rattle listener, a finished reply or a quiet connection? | [CONNECTIONS.md](../CONNECTIONS.md#can-a-full-listener-warn-a-client-first) | [quiet_owner.vigil](quiet_owner.vigil) | No. [A crowd whose first client pauses](../../tests/server/admission/handover/check.py), with the old rule as a control. |
| How many waiting replies are ended to make room for new ones? | [CONNECTIONS.md](../CONNECTIONS.md#what-if-the-client-reads-slowly) | [make_room.vigil](make_room.vigil) | No. [A test](../../tests/library/slow_replies.py) brings eight replies at once to a full room in Blood and Rattle. |
| Can a client wait for an acknowledgement before sending the next byte? | [Duplex upload #472](https://github.com/davidfowl/wirelab/issues/472) | [duplex_ack.vigil](duplex_ack.vigil) | Model only. The service flushes the first acknowledgement before byte two. The client waits for the response end before reusing the connection. |
| Who holds a worker while a handler takes a slow upload? | [CONNECTIONS.md](../CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) | [uploads.vigil](uploads.vigil) | No |
| Is a remembered socket timeout the real one? | [CONNECTIONS.md](../CONNECTIONS.md#who-waits-for-a-quiet-connection) | [timeouts.vigil](timeouts.vigil) | No |
| When does the memory of large messages go back? | [CONNECTIONS.md](../CONNECTIONS.md#does-returning-the-charge-return-the-memory) | [large_blocks.vigil](large_blocks.vigil) | No |
| How long does C# keep the blocks of uploads that have ended? | [CONNECTIONS.md](../CONNECTIONS.md#does-returning-the-charge-return-the-memory) | [body_blocks.vigil](body_blocks.vigil) | No. [A test](../../tests/library/csharp/BodyBlocksChecks.cs) checks the stock itself |
| Is the last worker available again? | [WORKER-RECOVERY.md](../WORKER-RECOVERY.md) | [crash.vigil](../../vigil/models/crash.vigil), [restart.vigil](../../vigil/models/restart.vigil) | No |
| When may a client say that a failed request was not sent? | [CLIENT-POOL.md](../CLIENT-POOL.md#is-it-safe-to-send-again) | [client_failure.vigil](client_failure.vigil) | No. [A test](../../tests/library/client_interrupt.py) compares the answer with what the peer received, in all five clients. |
| When may a client pool send a request a second time? | [CLIENT-POOL.md](../CLIENT-POOL.md#can-the-pool-send-it-again) | [client_again.vigil](client_again.vigil) | [Eight exchanges](traces/client_again.trace) of each of the five pools, with what the peer received. [The recorder](../../tests/library/client_again.py) also judges a fresh run. |
| When does an interrupted request give its pool place back? | [CLIENT-POOL.md](../CLIENT-POOL.md#what-if-a-request-is-interrupted) | [client_places.vigil](client_places.vigil) | No. [A test](../../tests/library/client_interrupt.py) interrupts all five clients at every byte of a reply. |
| Who holds the pool place while a caller takes a stream? | [CLIENT-POOL.md](../CLIENT-POOL.md#how-does-it-stream) | [client_streams.vigil](client_streams.vigil) | No. [A test](../../tests/library/client_pool.py) streams through all five pools. |
| What if a caller takes the head of a reply and never its content? | [CLIENT-POOL.md](../CLIENT-POOL.md#how-does-it-stream) | [client_reply.vigil](client_reply.vigil) | No. It is about C#. [A test](../../tests/library/client_pool.py) forgets a reply and gives one up. |
| Who gets the next connection when many hosts share a limit? | [CLIENT-HOSTS.md](../CLIENT-HOSTS.md#who-goes-first) | [client_hosts.vigil](client_hosts.vigil) | No. [A test](../../tests/library/client_hosts.py) plays every host for all three clients. |
| Does a downstream 100 mean the origin admitted the upload? | [nginx upload credit #475](https://github.com/davidfowl/wirelab/issues/475) | [proxy_continue.vigil](proxy_continue.vigil) | Model only. An eight-byte chunked upload reserves 4 MiB. Two fixed eight-byte requests through nginx see 100, then 503 while credit is held or 200 after release. |
| Who writes to the client while a proxy streams both ways? | [PROXY.md](../PROXY.md#what-if-both-sides-write-at-once) | [proxy_writes.vigil](proxy_writes.vigil) | No. [A test](../../tests/library/proxy.py) sends interim replies during an upload through all three, and stops reading in the middle of one. |
| What if the origin answers a proxy before the request has ended? | [PROXY.md](../PROXY.md#what-if-the-origin-answers-before-the-request-has-ended) | [proxy_early.vigil](proxy_early.vigil) | No. [A test](../../tests/library/proxy.py) streams both ways through all three, cuts each side, and asks for the connection in between. |
| When does a proxy give the origin's place back if its client leaves? | [PROXY.md](../PROXY.md#what-if-one-side-leaves-or-is-slow) | [proxy_leaves.vigil](proxy_leaves.vigil) | No. [A test](../../tests/library/proxy.py) closes, resets and half-closes the client of all three, before and during the reply and in the queue. |
| May a parser take its next line without a look at the clock? | [TEARDOWN.md](../TEARDOWN.md#can-the-correct-remaining-time-give-the-wrong-answer) | [at_hand.vigil](at_hand.vigil) | No. [A test](../../evidence/check-rattle-startup.py) of the Rattle reader catches three altered ones. |
| Who closes the file that a reply is made from? | [CONNECTIONS.md](../CONNECTIONS.md#can-a-handler-reply-with-a-file) | [file_reply.vigil](file_reply.vigil) | No. [A test](../../tests/server/file_replies/checks.py) counts the open files of all three servers. |
| Can a caller that resumes a stream be missed? | [CLIENT-POOL.md](../CLIENT-POOL.md#how-does-it-stream) | [client_resume.vigil](client_resume.vigil) | No. The same test pauses and resumes both async pools. |
| Does one limit hold while a client tries several addresses, and is the one it dials the one it checked? | [CLIENT-CONNECT.md](../CLIENT-CONNECT.md) | [client_connect.vigil](client_connect.vigil) | No. [A test](../../tests/library/client_connect.py) runs the same cases on all three libraries and their pools. |
| When can a client send again? | [CLIENT-EOF.md](../CLIENT-EOF.md), [CLIENT-POOL.md](../CLIENT-POOL.md) | [retry.vigil](../../vigil/models/retry.vigil) | No |

The scenarios were written from [the 27 December report](../../docs/reports/2026-12-27/README.md), not derived from those pages line by line. The connection scenarios (`ninth`, `slow`, `credit`, `workload`) now carry the limits of [CONNECTIONS.md](../CONNECTIONS.md), or say why a number differs. The others still have round numbers in places. Bringing those into line, and recording marks from a build so that the last column says yes, is the work that makes this evidence about WireLab's servers and not only about the design.

## When does the waiter's clock start?

[The model](queue_capacity.vigil) follows the first of eight occupied
slots to become available. Seven other owners keep their slots.
The ninth client's elapsed time starts at its connection attempt.
The service check starts when the first slot becomes free and ends
when the client verifies the reply. Accept and worker dispatch both
consume that budget. A full second fails even if the response was
already on the wire.

[Two instrumented Blood runs](traces/queue_capacity.jsonl) from 29 December
2026 kept all 328 incumbent replies. Times below are milliseconds.
The last column includes all work after the first vacancy.

| Source | Attempt to verified reply | Attempt to first vacancy | Vacancy to verified reply |
|---|---:|---:|---:|
| [RC1](https://github.com/davidfowl/wirelab/tree/819e2e5d) | 1,010.277 | 1,010.010 | 0.267 |
| [Listener trial](https://github.com/davidfowl/wirelab/tree/62bf5448) | 1,001.863 | 1,001.464 | 0.399 |

Both exceeded the end-to-end target. [The check](check.py) retains
the probe's nanosecond intervals, verifies their sum and order, then
asks `vigil judge` to replay the observed marks. The split probe records
the earliest attempt to send the final suffix. Another owner may
actually release the first slot. The model checks only the order of
these observations. For the service deadline we count whole milliseconds
elapsed **from the vacancy**, so 999,999,999 ns passes and 1,000,000,000 ns
fails. Controls also delay accept by a full second and omit the worker visit.

In the separate overload scenario three arrivals, one millisecond apart,
compete for two pending places before the owner finishes. The third
attempt stays outside the queue. Given finite work and repeated releases,
the model drains the two queued requests in order. This is one fair
policy. The model cannot establish kernel backlog size, FIFO delivery
on a real host, how a caller sees overflow, or progress under endless
arrivals.

## Are our recordings runs of their scenarios?

`vigil judge` can [replay a recording](../../vigil/docs/builds.md#is-a-recording-a-run-of-the-model-at-all): is there a run of the scenario that gives exactly these marks in this order? That asks more than the properties do. [check.py](check.py) holds the answers below.

| Scenario | Real runs that are runs of the scenario | Controls refused |
| --- | --- | --- |
| [reuse](../../vigil/models/reuse.vigil) | 25 of 25: C#, Blood, C17, Rattle and the control server's passing schedules | 3 of 3, each at the mark that betrays it |
| [framing](../../vigil/models/framing.vigil) | 448 of 448: every cut of C#, Blood, Rattle and C17 | 4 of 4 swapped replies |
| [shutdown](../../vigil/models/shutdown.vigil) | 5 of 5 each for C17, Blood, native Rattle and C# under their declared policies. | 20 of 20 missed the deadline and lacked the required cancellation mark |

For framing this settles what the marks could not: `every_byte_accounted_for` and `each_request_seen_whole` hold on each matching run. Reuse has no property that the marks leave unanswered.

**A client can see EOF before the handler notices cancellation.**
[Shutdown policies](../SHUTDOWN.md#may-a-handler-outlive-its-connection)
separate who closes the socket from whether listener return waits for
the handler. The trace files declare the observed marks and the scenario.
The old Blood watcher mark now has its own name, `watch_cut`. No handler
notice was inferred from it. All timings and event orders are unchanged.
No timestamp tolerance is used.

The original order remains a control. It admits only three Rattle stops
and no C# stops. Letting stamps be up to 1 ms late in a separate experiment
admits the other two Rattle stops, but still no C# stops. That 1 ms is
hypothetical. Even after allowing independent socket closure, a requirement
to join handlers still rules out all five C# stops. See [#419](https://github.com/davidfowl/wirelab/issues/419).

## What do the recorded runs look like?

A second trace holds a server we wrote to a whole scenario. [A host for the C17 listener](../../tests/server/shutdown/vigil/README.md) records the marks of [shutdown.vigil](../../vigil/models/shutdown.vigil) through the listener's public API, and a trace names the scenario whose policies it ran with.

```
trace "stop 1, wl_serve returned 1"
  from scenario 2 seed 0
  observes asked, started, answered, told, cut, stop_began, stopped
  asked(1) 2620786932441
  started(1) 2620787399040
  ...
```

```
$ ../../vigil/bin/vigil judge ../../vigil/models/shutdown.vigil traces/shutdown_c17.trace --unit ns
ok   stop 1, wl_serve returned 1: every property holds
     gone_in_time, at most 2s
       model: 1 waits; median 1s, p90 1s, p99 1s, longest 1s
       trace: 1 waits; median 1050.6ms, p90 1050.6ms, p99 1050.6ms, longest 1050.6ms
     a run of the scenario: 1 of its runs gives exactly these 11 marks
       holds on it: workers_return, joined
ok   control, handler ignores cancellation 1, wl_serve returned 1: violates conformance, gone_in_time (as recorded) (5 of 7 properties judged)
```

The recording directly checks five properties. `workers_return` and
`joined` hold on matching model runs. The recorder cannot see the pool
or the exact moment a callback returns. The `ok` prefix on the control
means it failed for both expected reasons. It missed the two-second
budget and lacked the required cancellation mark. See the
[host measurements](../../tests/server/shutdown/vigil/README.md).

A third holds servers to a scenario that is about bytes. [This driver](../../tests/framing/marks/README.md) sends the two requests of [framing.vigil](../../vigil/models/framing.vigil) to our C#, Blood, Rattle and C17 servers, cut at each of the 112 places. `judge` asks for the order of the replies, both of them, and an empty buffer. The two properties that read the model's variables are not judged. The driver covers what they and the client's `assert` say by comparing the method, target and body that each handler saw.
