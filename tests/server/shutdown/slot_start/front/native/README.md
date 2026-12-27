# Can .NET 11 precompilation reduce first reply time?

[Repeated starts](repeat/) retain the RSS saving. Only two of 24 triples
on each build improved both listener clocks beyond JIT variation.

## Expectation before measurement

For [#234](https://github.com/davidfowl/wirelab/issues/234), keep
[borrowed listener ownership](../../../../../../spec/SHUTDOWN.md),
the shipping 128-slot launch and the [cold driver](../cold/). Clients
queue one or 128 GETs before service starts. Require one response per
client with status 200, Date, two bytes and EOF (RFC 9112 §6.3), one
handler entry per request in aggregate and a drained server. Identify
the front handler by Host. No warmup and no work moved to another
listener. Empty queues have no first reply.

Compare Release apphosts from the same sources with server GC and two
processors. Native AOT trades publish time and binary size for less
compilation at launch. Keep the two ordinary JIT batches in each
five-launch rotation, both reader placements and the reverse order.
Use the [existing joint decision](../watch/). Require repeatable
improvements beyond the control spread for send to reply, spawn to
reply and listen to last handler together on both full-queue placements.
Measure server CPU and memory separately from reader scheduling.
This cannot establish a steady-state CPU improvement or a release budget.

## Result

**Use Native AOT as a deployment option for cold starts.** In
[360 fresh processes](cold.jsonl) the three clocks improved together
in six of twelve full-queue groups. For comparison, the earlier
[watch variants](../watch/) achieved zero full-queue joint improvements.
The hosts and background jobs differed. Keep the default comparisons for
[#295](https://github.com/davidfowl/wirelab/issues/295). That issue
measures CPU per request with default runtime settings. This experiment
measures the cost of launching an entire process, including compilation.

Each cell shows JIT then Native AOT medians in milliseconds. The last
column counts groups where **all three** five-launch medians beat
both matched controls by more than their spread.

| Queued | Reader CPUs | Front send to reply | Spawn to reply | Listen to last handler | Joint wins |
|---:|---|---:|---:|---:|---:|
| 1 | Shared | 130.52 → 10.14 | 260.54 → 30.60 | 114.16 → 8.79 | 4/6 |
| 1 | Separate | 162.37 → 9.90 | 363.89 → 50.27 | 145.14 → 6.35 | 5/6 |
| 128 | Shared | 110.43 → 13.28 | 208.31 → 34.35 | 172.51 → 43.78 | 3/6 |
| 128 | Separate | 233.98 → 26.97 | 432.33 → 92.74 | 246.50 → 52.73 | 3/6 |

No group cleared the spread in the wrong direction on these clocks.
For full queues the pooled front wait p95 fell from 324 to 42 ms
(shared) and 863 to 91 ms (separate). Variance was high on a shared
four-CPU quota during other native builds. These are descriptive
percentiles of 60 JIT and 30 native processes per row. They give no
upper bound on delay, including when the reader is descheduled.

| Queued | Reader | Server CPU ms | Managed KiB | RSS KiB | Client CPU ms | Reader runnable ms |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Shared | 262.75 → 21.35 | 364 → 330 | 39,046 → 8,604 | 2.28 → 1.77 | 0.028 → 0.084 |
| 1 | Separate | 313.36 → 21.71 | 363 → 330 | 39,076 → 8,576 | 3.63 → 1.69 | 0 → 0.007 |
| 128 | Shared | 248.04 → 35.23 | 776 → 688 | 39,778 → 8,970 | 11.44 → 8.93 | 0.269 → 1.097 |
| 128 | Separate | 432.27 → 59.50 | 774 → 679 | 39,866 → 8,984 | 20.94 → 13.58 | 1.045 → 0 |

Server totals are sampled after drain and before JSON reporting.
Managed allocations are cumulative. RSS includes shared pages. For
longer-lived PSS see the separate [deployment study](../../../../../../bench/deployment/).
The native executable occupied 3,852,160 bytes here. The five JIT
files occupied 244,382 bytes **plus** the shared runtime. Neither
number includes symbols. Native publishing needs a toolchain and
an application compatible with trimming and ahead-of-time compilation.

The client uses [exchange](../cold/run.py) with the original exact-wire
check, including Date. The reply timestamp precedes validation. Client
CPU ends at the closed handshake. The first receive bracket includes
two Linux scheduler reads and validation. CPU plus runnable time
exceeded that bracket in eight samples. Keep them and report the
excess. Never subtract scheduler counters from handler timings.

### Independent check

Codex reviewer blood_progress built an independent archive of 5f8d77fe.
Restricting the driver to CPU 1 failed the affinity check. With CPUs
0–3 available all [eight smoke launches](smoke.jsonl) passed. The
[first matched triple per reader](review.jsonl) also passed all
3,840 responses. For separate CPUs the native median wait was 31.31 ms
versus 135.80 and 128.99 ms. All three clocks cleared the spread. For
shared CPUs the wait was 35.70 ms versus 299.80 and 144.68 ms.
The JIT controls differed by 155.12 ms, larger than the smaller
improvement. The joint check therefore failed to establish a win
there. This reviewer repeated two full-queue triples, not the full
matrix. The smoke driver checked fingerprints. Calling sample directly
for the triples skipped that check.

### Does ownership survive the change?

[Ownership](ownership.py) builds the existing [Join observer](../../run.py)
against disposable copies. Both JIT and AOT produced identical traces
for 44 live launch failures and stops and 18 held-slot rollbacks. Each
replacement generation served the original backlog once. Deliberately
omitting the join exposed an early return on all 18 held schedules in
each build. The observer is absent from the timed binaries. The
[gate proof](../../Gate.lean) assumes fair resumption and successful
slot exit on cancellation. TLC reproduced the startup counterexamples,
the reader order reversals and all four watcher controls across the
existing bounds, including 44,109 distinct states in the ordinary
watch model. These checks exercise launch ownership. They do not
cover all shutdown paths.

Keep #234 open for repeated listener startup within an already running
process. The original regression compared two launch loops. This
experiment changes deployment and keeps the safer loop. The measured
gain cannot be attributed to a cheaper gate. Blood and Rattle are
already native and do not use this .NET compilation choice.

### Scope and reproduction

The [build](build.py) replaces anonymous JSON reports with typed
source-generated reports in both copies of the same cold host. It
leaves Http11 unchanged. Both apphosts report their runtime, dynamic
code mode and server GC. The [driver](capture.py) checks six file
hashes after each launch. Continuity misses consistent substitutions
and excludes the shared runtime. The [tests](test_native.py) exercise
those limits and replay [Launch.lean](../watch/Launch.lean) on 96
actual median triples. The [startup model](../../Startup.tla) covers
one to three slots. The [ordinary reader model](../first_accept/followers/reader/wait/model/)
allows progress before recv. The [socket model](../../../../../../tla/SocketWatch.tla)
checks bounded report and takeover transitions. These assume the
program follows the modeled transitions. None verifies the compiler,
a latency bound or a schedule of 128 real sockets.

Linux x86-64, kernel 6.18.64, .NET SDK 11.0.101, runtime 11.0.1,
g++ and Python 3.11 or newer. Start at the repository root. Use
5f8d77fe for the original build and capture, then the revision with
this report for replay and controls. When network namespaces were
denied, we used ephemeral loopback ports directly.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
m=tests.server.shutdown.slot_start
out=$(mktemp -d)
python -B -m "$m.front.native.build" "$out/tree"
python tools/netns.py python -B -m "$m.front.native.capture" "$out/tree" --smoke >"$out/smoke.jsonl"
python tools/netns.py python -B -m "$m.front.native.capture" "$out/tree" >"$out/cold.jsonl"
python -B -m "$m.front.native.replay" "$out/cold.jsonl"
python -B -m unittest "$m.front.native.test_native" "$m.front.watch.test_watch" "$m.front.cold.test_replay"
python -B -m "$m.front.native.ownership"
lean -DwarningAsError=true tests/server/shutdown/slot_start/Gate.lean
python -B -m "$m.model"
python -B -m "$m.front.first_accept.followers.reader.wait.model.check"
python -B -u tla/check-socket-watch.py
```
