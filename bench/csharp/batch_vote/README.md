# How long should one expensive batch change where requests run?

**Keep the shipping listener.** The alternative reached the intended
handoff and preserved progress during a blocked callback. It never
cleared the CPU rule in the 18 comparisons below.

## Plan before measurement

The Linux .NET 11 watcher handles fast work itself. At more than
50 µs per operation on average, it queues the rest of the next batch
after the first operation. A single long interval can therefore keep
many later requests moving between threads. Test a bounded history:
share early only when at least three of the last four batches with
inline work exceeded that same threshold. Start each watch with four
empty votes. Time spent queued or descheduled can affect either rule.

Preserve the 200 µs batch budget, blocked-handler takeover and pool
pauses in [the local policy](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection).
Keep exactly one owner per ready operation and ordered responses
within a connection (RFC 9112 §9.3.2). No change to the public build.

Keep the [original dispatch test](../DISPATCH.md) at eight independent
probes and a two-second deadline on both builds. Also disable the
standby in the candidate to challenge the blocked-handler check.
Compare six shuffled rounds with two launches of each build, four
active connections, tiny and 64 KiB responses, plus a separate short
response that spends 80 µs in the handler. For a repeatable win on
a workload both candidates must cost at least 10% less CPU per GET
than the cheaper stock copy and beat it by more than the stock spread
in every round. Check throughput, p99, memory and client scheduling
separately, and reject a stall regardless of measured speed.

## Results on the shared host

[All 72 launches](trials.jsonl.gz) completed, checking 1,538,304 measured
replies after 624,576 warmup replies. Each arrow compares the medians
of 12 fresh processes, stock then vote. The last column instead takes
the median of 12 relative changes paired by round and copy.

| Reply | Server CPU µs/GET | GET/s | p99 ms | Peak PSS MiB | Paired CPU change |
|---|---:|---:|---:|---:|---:|
| 3 B | 106.93 → 75.21 | 9,064 → 12,861 | 5.71 → 3.96 | 45.73 → 45.25 | −9.69% |
| 64 KiB | 114.49 → 107.23 | 6,894 → 6,511 | 5.73 → 5.70 | 43.25 → 43.56 | −1.46% |
| 3 B with 80 µs handler | 202.38 → 214.31 | 5,102 → 4,524 | 6.48 → 9.43 | 38.52 → 38.64 | +7.18% |

| Reply | Client CPU µs/GET | Client runnable wait µs/GET | Server PSS after warmup MiB | Server PSS after measurement MiB |
|---|---:|---:|---:|---:|
| 3 B | 36.82 → 29.92 | 98.36 → 68.42 | 42.36 → 42.37 | 45.73 → 45.25 |
| 64 KiB | 49.36 → 52.88 | 182.15 → 166.45 | 37.59 → 37.50 | 43.23 → 43.56 |
| 3 B with 80 µs handler | 42.37 → 47.61 | 154.40 → 189.58 | 35.03 → 35.26 | 38.52 → 38.64 |

On tiny replies both vote copies beat both stock copies twice in six
rounds. Even then the original copies differed by more than the saving.
In the third round, 62.9 and 59.5 µs beat 110.2 and 212.6, but a
47.3 µs advantage cannot clear a 102.4 µs spread. In the last round
both vote copies cost more. For larger or more expensive replies the
vote copies never both beat both stock copies. A single 64 KiB pair suggested
a 71% saving and another a 102% penalty. [The replay](report.py)
checks the same integer decisions in [Lean](../../scale/kestrel/fields/replies/Separation.lean).
Codex root reproduced the medians, all 18 decisions, the count of
matched watch threads and the seven replay tests in a separate archive
of f3113276.

Every server had two watch threads after warmup. Only one launch had
a matching watcher at both scans. An absent watcher contributes to
the unassigned CPU, so we cannot count transfers from this data. On
64 KiB, matched pool CPU fell from 26.48 to 18.31 µs per GET while
unassigned CPU rose from 53.28 to 60.82. Compilation was still active.
A more discriminating test would count handoffs and takeovers over
each process lifetime, then test the same filter with history retained
across takeover. Keep the original checks and run long comparisons
separately in scheduled infrastructure.

## Why scheduling is still open

In the separate [project comparison at 1fa39ac0](https://github.com/davidfowl/wirelab/blob/199e2d5654b3e96c6adfc9ec69a71736e3998198/bench/scale/README.md#all-servers-at-1fa39ac0),
C#'s warm CPU medians were lower than four-worker nginx for three
of [#295's four cases](https://github.com/davidfowl/wirelab/issues/295).
The exception was 64 KiB. C# used 25.11 µs per GET against 23.92
for four workers and 19.35 for one. The first gap is within the
comparison's 10% noise band. C# took more CPU in all five rounds
against both, and less than Go in all five. At 1,000 open the median
hides two reversals against four-worker nginx. These are arithmetic
checks of the [published rows](https://github.com/davidfowl/wirelab/blob/199e2d5654b3e96c6adfc9ec69a71736e3998198/bench/scale/main-1fa39ac0.csv).
The original store and library sources match 9624ea8b. That CSV does
not establish executable identity. Its machine and warmup differ.
Keep it separate from the experiment below.

## Which handoffs change?

Look at [the original loop](https://github.com/davidfowl/wirelab/blob/9624ea8b57ac381f2b9e5a13913d99430c9c2048/src/csharp/SocketWatch.cs#L180-L229).
One item is a ready read or write side. The cost sample is elapsed
ticks, including time spent queueing other sides, divided by the
number served inline. Both policies skip empty samples. Stock moves
its estimate one sixteenth of the way toward the sample. A 16 ms
first sample alone puts the estimate at 1 ms. It then takes 47
zero-cost samples to get below 50 µs on this clock.

[The alternative](build.py) uses a four-bit mask local to each watch
loop, with no new storage on connections. Three heavy samples trigger
sharing from the second side. Two light ones always turn it off.
A takeover starts fresh, whereas stock carries its estimate in a field
on the shared object. This changes both the filter and its lifetime.
In both builds the first side can still run inline while the remaining
sides move to the pool. An active pause or too many blocked threads
can force even the first side to the pool. A batch with only one side
cannot exercise the early handoff.

Pinned Kestrel [chooses the application scheduler](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketConnectionContextFactory.cs#L38-L53)
from an option that [defaults to pool dispatch and warns about expensive work](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/SocketTransportOptions.cs#L85-L96).
Its [HTTP/1 test fixture](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Core/test/Http1/Http1ConnectionTestsBase.cs#L30-L51)
uses inline schedulers on both ends of a pipe. That leaves the
multi-socket case open, so test the competing handoff rules with real
sockets and include expensive callbacks. Source and test review only.
Blood has a different poll owner and Rattle shares an epoll set.
Neither uses this .NET selector.

## What the checks reach

- [Votes.lean](Votes.lean) proves the decision table, recovery,
  heavy streak and integer boundary with nonnegative mathematical
  counts. [The executable probe](Control.cs.in) calls both private
  methods on all 16 masks, including no work and five tick values at
  1, 2 and 128 items. The same clock formula as [HandTicks](https://github.com/davidfowl/wirelab/blob/9624ea8b57ac381f2b9e5a13913d99430c9c2048/src/csharp/SocketWatch.cs#L21-L28)
  gives 50,000 ticks here. At two items the first heavy elapsed
  value is 100,002 ticks. This checks [samples](selector.txt) against
  Lean and assumes a monotone clock and no counter overflow.
- [An observer](observe.py) in a separate DLL [recorded](handoff.jsonl)
  a three-side batch with one served inline, mask 15 and 115,521 ticks
  elapsed when the next side went to the pool. Even with logging code,
  this was before the 200,000-tick cutoff. All 4,096 measured replies
  checked. This confirms reachability on the computation fixture. It
  gives no frequency or causal attribution for any timed launch.
- [Dispatch](dispatch.jsonl) used the same two libraries as timing,
  with a separate executable. All 64 independent probes per library
  finished during the wait. Disabling standby in the alternative
  stalled all 16 probes across two synchronous holds. All recovered
  after release. [The check](control.py) requires at least one stall
  in that control, because a callback might already be on the pool.
  These cases check standby progress. They do not force vote sharing.
  Codex root independently rebuilt 6b1cfe01 in another archive. The
  rebuilt selector matched all 16 lines from 1e5dd94c Lean and the
  archive. Both libraries completed 8/8 in the synchronous handler
  case and disabling standby stalled 8/8.
  The separate builds had different DLL hashes. No claim of binary
  identity across directories or independently repeated timing.
- [The TLC run](model.py) extends the [watch model](../../../tla/SocketWatch.tla)
  in a temporary directory. A free watcher may remove a found side
  directly to the pool, even first in a batch. This allows more choices
  than either compiled policy. It abstracts the atomic claim and queue
  into one transition, assumes fair pool steps and takeover, and
  represents one direction per connection. It retains strong fairness
  of collection and weak fairness of each take, leave, takeover and
  step. With three connections and at most two sends per connection
  TLC found 45,625 states. Both invariants held, and unread bytes
  eventually cleared unless that connection's handler stuck. A
  dropped queue entry violates progress with a single send. The four
  earlier faults also failed. [Counts and dropped entry trace](model.txt).
  These bounds do not prove fairness on Linux, callback deadlines,
  memory ordering, or actual ownership in the compiled code.

## Measurement boundaries

The [driver](../../scale/main.go) reuses each socket until it sees
a close announcement. Four senders take turns on four sockets
with one outstanding GET apiece. A 3-byte
reply uses 20,000 warm then 40,000 measured requests. With 64 KiB the
counts are 5,000 then 20,000. The separate computation host uses
1,024 then 4,096 small replies and waits in a loop for at least 80 µs
of wall time per GET. This is neither a fixed instruction count nor
an actual application. All cases check status, length, absence of
transfer coding and body bytes. Identical data every 256 bytes can
mask a displacement by that amount. This is a reuse test. It does
not cover cold starts, pipeline order or sustained pressure.

The [capture](run.py) verifies hashes of the Go driver, the two
libraries and both host configurations before and after each launch.
Ordinary sizes use the original store, with identical host files on
both arms. The computation host loads those same libraries. Only
the dispatch control sets the switch disabling standby. The vote
library pays an extra startup switch lookup even in its timed uses.

[Both process clocks](../../scale/copy_path/run.py) cover the signal
to begin through receipt of the result, including sorting at the end.
GET/s uses the driver's inner clock, which excludes sorting and includes
reconnects. Per-request latency starts after a socket is available and
ends before any replacement dial. Scheduling delays can inflate it.
Thread counters cover only identities with matching names at both
scans. A missing watch or JIT contribution can mean churn. The signed
residual includes lost names, new threads and sampling skew. Summed
runnable wait across threads can exceed wall time. Server PSS samples
about 25 ms apart include runtime and shared-page charges. They miss
short peaks and do not measure allocations or retained managed bytes.
Neither algorithm needs a per-batch allocation for its scalar estimate.

## Reproduce

Linux x64, .NET 11.0.101 Release JIT with server GC and default tiering,
Go 1.27.5, Lean 4.19.0. Use the repository's pinned TLC jar. The
measured server sources come from 9624ea8b. The build and controls
are at 6b1cfe01 and the capture and observer at 1e5dd94c.
Segments 1 through 3 ran eight launches at a time. To shorten holds
on the shared machine, the remaining segments used four at a time
in the same planned order. The commands below use four throughout.
This host denied namespaces. The runs used direct loopback under the
shared timing lock on CPUs 0 and 1, with port 18125 locked for store
runs. Use a fresh namespace where available. Builds for other work
continued on the shared machine.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.csharp.batch_vote
p=bench/csharp/batch_vote
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
python -B -m "$m.model"  # set TLC_JAR first

d=$(mktemp -d)
python -B -m "$m.build" "$d/app"
dotnet "$d/app/vote/control/Store.dll" --selector > "$d/selector.txt"
lean -DwarningAsError=true --run "$p/Votes.lean" | diff "$d/selector.txt" -
python tools/netns.py taskset -c 0,1 python -B -m "$m.control" "$d/app" > "$d/dispatch.jsonl"
python -B -m bench.scale.copy_path.build "$d/driver"
python -B -m "$m.observe" "$d/app"
python tools/netns.py taskset -c 0,1 python -B -m "$m.observe" "$d/app" --probe "$d/driver/client" > "$d/handoff.jsonl"
for segment in {1..9}; do
  for half in 1 2; do
    python tools/netns.py taskset -c 0,1 python -B -m "$m.run" "$d/app" "$d/driver/client" "$segment" --half "$half" >> "$d/trials.jsonl"
  done
done
gzip -n "$d/trials.jsonl"
python -B -m "$m.report" "$d"
```
