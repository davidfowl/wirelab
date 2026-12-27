# Does the cost estimate include time spent handing work to the pool?

[Issue #295](https://github.com/davidfowl/wirelab/issues/295) · [Earlier counters](../watch_ledger/)

## Policy before the experiment

Keep [Linux socket ownership](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection),
the 200 µs batch budget, pause, takeover and strict 50 µs threshold.
The watcher divides elapsed time by sides executed inline, even if it
also submitted the remaining sides to the thread pool. In a temporary
copy, stop that sample at the first pool submission. Keep the same
end for all-inline work. A batch with no inline work has no update.

Expect some individual updates to switch the next decision. Check that
on a separate observer with the same incoming cost for both calculations.
A switch says nothing about the next batch's size or composition.
Compare two launches of each uninstrumented library in opposite order
on the original store, .NET 11 Release with server GC, four senders,
64 KiB replies, 4,096 checked GETs after 1,024 then 8,192 warmup GETs.
Keep [the existing rule](../early_tier/) for first, later and lifetime
CPU, including both warmups in lifetime. The costlier candidate must
beat the cheaper stock copy by at least 10% and more than the stock
spread. Keep both identical controls and separate client CPU, runnable
wait, p99 and process memory. Reject a stall regardless of CPU.

## What changes in the build?

[SocketWatch.Watch](https://github.com/davidfowl/wirelab/blob/bd5c8d552aa2fb3dab9aadfda16d5c63dfbe01f5/src/csharp/SocketWatch.cs#L216-L232)
sets pool on the first handoff and never clears it in the loop. Therefore
[the candidate](build.py) records only that transition. A pause or the
cap can start a batch already on the pool, in which case the inline
count is zero. No marker runs for that transition. Both builds change
cost at the original site. They keep the strict budget comparison, side
acquisition, standby and pause decisions. Native Blood and Rattle do
not use this .NET watch or its moving average.

The observer uses the original sample and records both calculations
for up to the first 1,024 mixed batches from server startup, including
the seed PUT, warmup, and cleanup before the snapshot. It records
incoming cost at update, inline count, elapsed to handoff and to batch
end, then both new costs. These nanosecond intervals include preemption.
The difference includes the pool submissions and loop exit, and cannot
isolate their CPU. Another watcher may take over while a batch runs.
We do not reconstruct the shared cost history or assume that the
sampled incoming cost determined the current batch. Instrumentation
itself can affect timing. The timed servers have no observer or counters.

[Prefix.lean](Prefix.lean) proves that excluding this suffix cannot
increase cost for the same input and count. It models signed division
toward zero after the integer average. It assumes monotone clocks,
positive count and no overflow. The [existing model](../batch_vote/model.py)
permits any unclaimed ready side to go to the pool. The change selects
among those transitions. [TLC](model.txt) checked 45,625 distinct states
and retained all five failing controls. Its finite three-connection
model allows two sends per connection, strong fairness of collection
and weak fairness of taking, leaving, takeover and stepping. A stuck
handler satisfies the modeled service property. Neither timing nor
runtime progress is verified.

## What did the observer see?

[The trace](control.jsonl) contains 911 mixed batches. Median elapsed
time after the first handoff decision was 2,584 ns. With the whole
sample, 891 updates ended above 50 µs. Excluding the tail brought six
of them to or below that threshold. In five of the six the prefix had
already exceeded 200 µs. In the remaining batch one inline side took
38,798 ns to the decision and 221,168 ns through batch end. From the
same 50,236 ns prior cost the two estimates were 49,522 and 60,919 ns.
The next batch needs another ready side for the changed prediction to
affect dispatch. It may also exceed budget, pause or lose the watch.

The instrumented update reads the shared prior cost once. The original
compound assignment can read it twice, so a concurrent update between
reads need not have the same arithmetic. The proof covers one shared
input. [Replay](report.py) agrees with Lean on both results for every
observed batch. [Tests](test_prefix.py) reject a one-nanosecond change
to an update and moving a multi-inline handoff down to exactly 200 µs.
A consistently changed handoff and recalculated result still pass.
Codex root independently checked 1,261 arithmetic cases at b74b3a61
including signed differences around 16 and rejected zero count and
reversed elapsed times.

## Did the candidate reduce CPU?

**Keep the original rule.** Neither measured window nor lifetime
cleared the CPU test. [Both pairs](trials.jsonl) disagree in direction
for each. These are short fixed-count windows on a shared host.
Server and client times and aggregate client runnable wait below are
µs per checked GET. The last two columns are client latency in ms and
sampled server peak memory in KiB. Startup through seed PUT and both
warmups count toward lifetime CPU over 17,408 GETs per launch.

| Launch | Window | Server | Lifetime | Client | Client wait | p99 | PSS |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 stock | First | 116.81 | 98.29 | 51.19 | 164.96 | 5.49 | 38,602 |
| | Later | 139.16 | | 61.34 | 328.95 | 7.17 | 43,847 |
| 2 prefix | First | 115.68 | 196.62 | 56.48 | 267.74 | 7.67 | 39,532 |
| | Later | 77.64 | | 39.22 | 197.81 | 3.67 | 43,961 |
| 3 prefix | First | 80.64 | 133.76 | 51.24 | 133.81 | 2.90 | 38,344 |
| | Later | 75.70 | | 42.51 | 81.05 | 2.49 | 43,730 |
| 4 stock | First | 72.30 | 139.10 | 44.36 | 65.78 | 2.09 | 39,220 |
| | Later | 60.20 | | 37.08 | 61.68 | 1.59 | 43,286 |

First-window changes were −0.97% and +11.53%, later −44.21% and
+25.74%, lifetime +100.03% and −3.84%. CPU includes compilation and
runtime work. Matched task counters miss short-lived threads and can
extend outside the process brackets. Two server CPU residuals were
negative (−60,099 and −70,805 ns). Keep both. Client wait sums overlap
and exclude time asleep. The [driver](../../scale/main.go) checks body
bytes, status and framing. Its repeating 256-byte pattern can hide a
whole-period shift. P99 excludes dialing. All 32,768 measured GETs passed.
The consecutive candidate launches can share host conditions. This
cannot establish a long-run ranking or satisfy [the four nginx
comparisons](../../scale/targets/). No external server was run here.

## Does a held callback block other connections?

Both libraries passed all 16 warmed probes each in the narrower
[timing control](control.jsonl) on two CPUs. At four runtime processors
the same candidate library passed [64/64 at two seconds](dispatch.txt)
and [288/288 at 500 ms](dispatch.csv). These exercise held handlers
and producers under the [existing matrix](../watch_count/), limited to
warmed connections. We did not rerun Native AOT or the full server suite.


[WatchChecks](watch.txt) saw 6, 4 and 3 visible Linux watchers at
4, 2 and 1 runtime processors, then zero on portable sockets. We reused
Checks.dll (SHA-256 fe5835e43aedaf6bd7a84fc70de8530b14de71b15d3cfb8286004ffd91eac26e)
from the 852e6076 review with our prefix Http11.dll. No C# library
or test sources changed through bd5c8d55. The accompanying PDB contains
the SHA-256 of the current WatchChecks.cs. This identifies the source
in the symbols without proving what ran. We did not rebuild the
controlled watcher faults for this comparison.

## Reproduce

Linux x64, SDK 11.0.101, runtime async and server GC, Go 1.27.5,
Lean 4.19.0 and the pinned TLC jar. The driver hash must match
[the existing pin](../stack_pair/run.py). Namespaces returned EPERM
here. We used an exclusive shared timing lock for each serial run,
ephemeral dispatch sockets and the existing port 18125 lock. The
controls and timed stores ran on CPUs 0–1. The candidate dispatch
matrix and watcher counts used 0–3. No timing lock excludes unrelated
builds on this machine.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
m=bench.csharp.watch_prefix
d=bench/csharp/watch_prefix
python -B -m unittest "$m.test_prefix"
python -B -m "$m.report"
python -B -m bench.csharp.dispatch --report "$d/dispatch.csv"
python -B -m bench.csharp.batch_vote.model
out=$(mktemp -d)
python -B -m "$m.build" "$out/app"
python -B -m bench.scale.copy_path.build "$out/driver"
for pair in control:control time:trials; do
    python tools/netns.py taskset -c 0,1 python -B -m "$m.capture" \
        "$out/app" "$out/driver/client" "${pair%:*}" > "$out/${pair#*:}.jsonl"
done
python -B -m "$m.report" "$out"
export DOTNET_PROCESSOR_COUNT=4
binary="$out/app/prefix/check/Store.dll"
python tools/netns.py taskset -c 0-3 python -B -m bench.csharp.dispatch --binary "$binary" --check --window-ms 2000
python tools/netns.py taskset -c 0-3 python -B -m bench.csharp.dispatch --binary "$binary" --trials 2 --window-ms 500 > "$out/dispatch.csv"
python -B -m bench.csharp.dispatch --report "$out/dispatch.csv"
dotnet build tests/library/csharp -c Release --disable-build-servers -o "$out/check"
cp "$out/app/prefix/Http11.dll" "$out/check/"
for n in 4 2 1; do
    DOTNET_PROCESSOR_COUNT=$n python tools/netns.py taskset -c 0-3 dotnet "$out/check/Checks.dll" watch
done
python tools/netns.py taskset -c 0-3 dotnet "$out/check/Checks.dll" watch portable
```
