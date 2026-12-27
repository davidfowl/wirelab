# How much does the first wait cost on a new socket?

## Expectation before running

The [all-server request run](../../scale/hyper/#where-should-we-spend-the-next-cpu-budget)
reported 300.56 µs for C# on closing GETs against 28.81 on reused
sockets. This includes accept and close. It does not isolate any one
cause. Test a first receive before creating the linked source for
idle retirement. This could remove an empty receive and allocation
when the GET is already queued. Empty sockets pay a speculative rent
and return instead. Do not use the shortcut on reused sockets.

RFC 9112 §§9.3 and 9.3.2 require ordered responses and preserving
pipelined suffix bytes. The local rules require a single head deadline,
a cancellation check before receiving, no idle retirement of a positive
read and returning a cleared input lease before an empty peer parks.
No change to acceptance, socket registration, handler or disconnection.

Use the #294 single-client Go requests driver, one warmup then 80
measured GETs, short and churn, six rounds with two launches per mode.
For a CPU win in every round both candidates must beat the cheaper
stock copy by at least 10% and more than the stock spread. Require the
unchanged reused path as a control and check bytes allocated in separate
runs. Include CPU and scheduling for the driver separately.

## Decision

Keep stock. Per 80 closing GETs, the [separate syscall probe](calls.jsonl.gz)
counted **241 → 163 recvfrom calls** including 4 → 2 errors. Both processes
still made 160 epoll_ctl calls, accepted 80 sockets successfully and sent
80 responses. The futex counts rose from 523 to 618. The reused
control had 94 → 85 recvfrom calls despite using the ordinary wait
for every measured GET. Tracing perturbs scheduling. Counts cannot
identify a particular empty read or explain the CPU cost. Next measure
the work from accept to first handler entry separately from connection
cleanup, including thread changes.

[Six rounds](timing.jsonl.gz) checked 3,840 measured replies. Rows are
medians of 12 processes. CPU, runnable wait and latency are µs/GET and
PSS is sampled peak MiB. Dial and GET are separate medians. Closing
latency includes dial and EOF. With 80 samples p99 is the slowest one.

| Workload | Reader | Server CPU | Client CPU | Client wait | Dial | GET | p99 total | GET/s | PSS |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| New TCP | Stock | 674.51 | 452.32 | 536.26 | 107.23 | 297.05 | 6,297 | 1,066 | 34.22 |
| New TCP | First | 709.72 | 416.32 | 663.98 | 104.41 | 316.69 | 7,168 | 1,036 | 34.40 |
| Reuse | Stock | 182.36 | 93.82 | 122.87 | 0 | 33.72 | 3,796 | 4,419 | 34.03 |
| Reuse | First | 88.07 | 66.52 | 72.37 | 0 | 24.86 | 2,194 | 7,741 | 34.02 |

Pair by round and copy. Closing CPU rose 21.53% at the median (range
−55.93% to +153.79%). Neither shape passed the rule in any round.
Both candidates used less CPU than both controls in zero closing
rounds and two reused rounds. Even reuse varied from −86.98% to
+1,265.58% with median −46.05%. A single warmup, concurrent builds and
a shared client/server CPU pair leave startup and scheduling noise.
These launches cannot reproduce the four-CPU #294 environment.

[Separate allocation samples](allocated.jsonl.gz) in B/GET for the
two copies were 2,744 and 3,651 on stock closing sockets and 2,921
and 2,986 with the candidate. Reuse gave 601 and 409 against 520
and 522. No repeatable saving. This measures total managed allocation
between two console queries of GC.GetTotalAllocatedBytes(true).
It includes instrumentation and unrelated runtime activity. Kernel
socket storage and the size of live objects are outside this count.

[The first 48 launches](one_watch.jsonl.gz) also checked 3,840
measured replies. Only one HTTP watch thread name was visible at the
start of two stock windows. [Replay](report.py) rejects this archive.
We repeated all timings with an extra check for both names before
the original sample. All repeats saw both names without polling.
This does not explain the earlier observations. Allocation and call
probes already saw both. Separate pilot smoke checks exercised one
stock driver invocation per measurement method before these series.

## What changes in the disposable build?

[The transform](build.py) runs on 5da678dc. The [first head](https://github.com/davidfowl/wirelab/blob/5da678dc/src/csharp/Server.cs#L741-L765)
has its deadline armed. Only a newly opened Linux watched stream
with an idle slot and no late buffer can try the shortcut. This relies
on the first iteration having an empty input and a [busy slot](https://github.com/davidfowl/wirelab/blob/5da678dc/src/csharp/IdleSlots.cs#L57-L84).
Cancellation is checked before renting and again before trying the
[existing nonblocking receive](https://github.com/davidfowl/wirelab/blob/5da678dc/src/csharp/SocketWatch.cs#L385-L424).
A positive result marks arrival and keeps the input, with no idle
token yet. EOF and transport errors propagate. On WouldBlock the
reader clears its destination and the connection returns the rental
through the existing clearing path before entering [Fill](https://github.com/davidfowl/wirelab/blob/5da678dc/src/csharp/Wire.cs#L60-L100).
A peer can thus pay for an unused 8 KiB lease. This differs from
[using late buffers on warm reads](../../deployment/heap/sustained/late/).

Pinned Kestrel [can wait before renting](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketConnection.cs#L144-L158).
Its [receiver](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketReceiver.cs#L15-L38)
uses an empty buffer for readiness. The [two-call test](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/InMemory.FunctionalTests/RequestTests.cs#L79-L107)
checks a body reader over a mock, a different layer. Hence the late
socket control below checks actual response bytes after an empty
wait. Source review only, no upstream execution.

[Controls](controls.txt) cover 200 with abc, then 404 and EOF on
the same connection. Codex root independently rebuilt e9603fa8 and
matched all 13 a48dfa2e controls. Assembly hashes differed. Only
the separate observer pauses before the first receive to force the
queued, split, pipelined and empty cases. Bypassing the shortcut
still passes both replies but adds a wait. The observer checks the
cleared input reference on WouldBlock. It cannot inspect pool contents
or force every interleaving, deadline or cancellation.

[Lean](First.lean) proves prefix and suffix accounting on the list
given a successful count fitting the bucket. [TLC](First.tla)
explored 17 states for one fragment arriving around a speculative
receive and [the ordinary arm](https://github.com/davidfowl/wirelab/blob/5da678dc/src/csharp/SocketWatch.cs#L286-L321).
After clearing the initial hint, a report can occur before or after
parking. [Two counterexamples](tlc.txt) retain a lease or ignore a
report between checking and arming. Safety only, no fairness, stale
reports, cancellation, EOF or second reader. Neither result verifies
the compiled binary. The reused [Lean CPU rule](../../scale/kestrel/fields/replies/Separation.lean)
checks all 12 decisions on equal-length samples.

## Reproduce

Use .NET SDK 11.0.101, server GC, Release JIT and Go 1.27.5. In this
environment namespaces were denied. Use exclusive ephemeral loopback
and a shared timing lock instead when necessary. Captures at 2dacd490
use the original pre-go sample. The 1651cd84 timing harness also
checks thread names before that sample. All builds use the same
comparison host with an optional allocation query thread, disabled
in timing runs. The unchanged [driver](../../scale/requests/main.go)
checks [wire bytes](../../scale/requests/wire.go). Server and client
process CPU cover go through done, before JSON output. Client wait
sums runnable delay across matched tasks only. It can overlap.
The server may still be doing cleanup when the interval ends.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.csharp.first_window
p=bench/csharp/first_window
d=$(mktemp -d)
python -B -m "$m.build" "$d/app"
go build -trimpath -o "$d/client" bench/scale/requests/{main,wire}.go
python tools/netns.py python -B -m "$m.control" "$d/app" > "$d/controls.txt"
diff "$p/controls.txt" "$d/controls.txt"
for i in 1 2 3 4 5 6 allocated calls; do
  python tools/netns.py taskset -c 0,1 python -B -m "$m.run" "$d/app" "$d/client" "$i" > "$d/$i.jsonl"
done
cat "$d"/{1,2,3,4,5,6}.jsonl | gzip -n > "$d/timing.jsonl.gz"
gzip -n "$d"/{allocated,calls}.jsonl
python -B -m "$m.report" "$d"
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
lean -DwarningAsError=true "$p/First.lean"
python -B -m "$m.model"  # set TLC_JAR to tla2tools.jar
```
