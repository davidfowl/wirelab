# When did the mixed writer report become visible?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Previous pipe samples](../)

## Expected behavior before capture

Use the local [mixed shutdown policy](../../../../../../conformance/shutdown.py).
All three responses have 16 MiB bodies. Keep writer 1 paused. Resume
2 then 3. Require each full body, EOF and matching written line in
order, with both reads inside the original 1,000 ms grace and the
existing stop and restart checks. Preserve every portable failure.

Compare an ordinary .NET 11 host with a temporary copy recording the
actual final deadline check, task observations and control writes.
Take nonconsuming pipe samples during each resumed body and before
reading its report. A report whose print returned before a sample
must still be present if the reader has consumed no part of it.
An empty sample after a successful check can precede publication.
The next line alone cannot decide whether writer 2 passed its check.

Alternate the hosts at both CPU placements before, during and after
a native Rattle theorem action and Blood build. Require progress
around each loaded read from both compilers. Retain separate client
execution and runnable wait counters. Force writer 2 to wait before
the check or before reporting in separate controls. Expect the same
unexpected line after opposite check results. Change no timeouts.

## What happened under the compilers?

[Sixteen stops](pair.jsonl) at ea093a2d, with server GC in both builds.
All eight ordinary stops passed. Six of eight traced stops passed.
Both compilers advanced around every loaded read and returned zero.
The episode exited 1. **Neither miss was the original writer 2 mismatch.**
Keep #235 and [#10](https://github.com/davidfowl/wirelab/issues/10) open.

| Stop | Host | Sharing CPU 0 with compilers | Reader 2 runnable wait ms | Reader 3 runnable wait ms | Portable result |
| ---: | --- | --- | ---: | ---: | --- |
| 5 | ordinary | client | 109.534 | 56.217 | 1,036.1 ms |
| 6 | traced | client | 45.781 | 67.921 | 1,103.6 ms |
| 7 | traced | server | 0.006 | 0.006 | 1,552.1 ms |
| 8 | ordinary | server | 0.035 | 0.000 | 1,198.4 ms |
| 9 | ordinary | server | 0.018 | 0.000 | 1,704.8 ms |
| 10 | traced | server | 0.008 | 0.018 | **2,097.0 ms** |
| 11 | traced | client | 274.644 | 745.639 | **15,007,744 of 16,777,216 bytes on 3** |
| 12 | ordinary | client | 274.341 | 346.875 | 1,160.0 ms |

Times below start at the client's stop signal. Each body read has
separate Linux scheduler execution and runnable wait counters. They
do not cover the later wait for the stop line.

* **Stop 10.** At 408.91 ms writer 2 had passed the final check. At
  414.37 ms the client had its entire body and the pipe was empty.
  Printing began at 460.69 ms. The reader got both written lines by
  688.24 ms. Writer 1 returned from printing at 1,064.79 ms. The
  remaining 1,032.17 ms until the client observed stop span the
  listener, diagnostic join and dump, stop publication and client
  observation. There is no stop publication timestamp here. Use the
  [stop brackets](../../decision/affinity/completion/runtime/stop/)
  on the same placement next. CPU during reads 2 and 3 was 27.70 and
  13.99 ms respectively.
* **Stop 11.** Writer 2 passed at 234.42 ms and finished printing
  at 239.66 ms. Its client already saw ten pending bytes at the
  15 MiB milestone. For writer 3 the transport failed to complete
  successfully and the final check never ran. The callback began
  at 1,016.26 ms. At EOF the short body coincided with 47 pending
  bytes, consistent with two interruptions and the stop line. The
  client spent 56.54 ms running during read 3 and 745.64 ms runnable
  but waiting. This cannot tell when it could have read more data.

The [isolated repeats](alone.jsonl) passed at 1,575.0 and 1,026.8 ms.
Reviewer native_build used a fresh archive of a1e17397 with the same
binaries. [Reverse repeats](review-alone.jsonl) passed at 1,056.5
and 1,059.2 ms for placements 11 then 10. The reviewer repeated the
controls without the compiler episode. Two misses on a diagnostic
host cannot establish their frequency or whether tracing caused them.

## What a pipe sample tells us

For writer 2 on the eight traced stops, the full-body sample was
empty seven times. Four of those brackets began after a successful
final check. Three ended before the check completed. In all eight
the EOF sample had ten bytes. A full body with an empty pipe therefore
does not imply a stalled transport or a failed check.

The [forced controls](controls.jsonl) and [reverse run](review.jsonl)
all delivered the full second body and then `interrupted 3` first.
Delaying the final check until after cancellation gave a cancelled
task. Delaying its report instead left a successful task. Pending
counts before reading the line were 42 and 24 respectively in the
first run, 42 and 38 by mode in the repeat. Control capture exits zero
for an intact capture. Replay requires the portable failures.

The [instrumentation](../../decision/capture.py) surrounds the final
[ResponseDeadline.Check](../../../../../../src/csharp/HttpResponseBody.cs#L49-L52)
and records the task seen by [ReportAsync](../../../../../../tests/library/csharp/ShutdownProbe.cs#L69-L75).
[MixedClock](../../Clock.cs) brackets the console write. A timestamp
after an await dates its continuation, which can run later than task
completion. The [client](../capture.py) samples unread pipe bytes
at 8 MiB, 15 MiB, 256 KiB before the end, full body, EOF and report
entry when reached. Each bracket assumes one monotonic clock domain
and one reader without read-ahead. A line can become visible before
the printing call returns.

[Replay](replay.py) checks the unread prefix in observed line order.
It allows partial lines within print brackets. The [Lean executable](Order.lean)
checks the writer 2 lower bound on 96 observations, assuming intact
publication by return. The [TLC model](model/) admits both outcomes
even with the same 14 queued bytes and first line. These are necessary
conditions on a trace. They cannot date the kernel write or prove the
timer runs promptly. In [mutation tests](test_report.py), removing a
byte from a returned line fails. A partial prefix inside a print
bracket can still pass.

The reviewer found two accepted timing mutations. A callback only
897 ms after arming passed the late-stop replay. Moving the draining
time to zero also passed on the short body. We now enforce the existing
four-millisecond timer tolerance relative to arming and bracket the
rounded draining time between the line read and resumption of reader 2.

## Reproduce

Use Linux x86-64, .NET SDK 11.0.101 and runtime 11.0.1. This host had
four CPUs of quota. Both native actions shared CPU 0. The two endpoints
alternated between CPUs 0 and 1. Prepare the [fresh compiler inputs](../#reproduce)
at ea093a2d with Blood 0.0.19 and Rattle 3237c149. Leave the theorem
and Blood executable absent. Set tree and graph to the prepared tree
and audited action graph. These builds provide competing work only.
The .NET adapter owns this particular task and console protocol.

From the repository root with the pinned Lean 4 and TLC jar, run

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.runtime_async.report
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
python -B -m unittest "$p.test_report"
python -B -m "$p.model.check"
python -B -m "$p.replay"  # expect the two archived misses and status 1
```

For a new capture, use an empty output directory and the same inputs
for each adapter. Configure no external GC overrides.

```sh
out=$(mktemp -d)
mkdir "$out/plain"
git archive ea093a2d src/csharp tests/library/csharp global.json Directory.Build.props | tar -xC "$out/plain"
(cd "$out/plain" && dotnet build tests/library/csharp -c Release --disable-build-servers)
python -B -c "from $p.capture import prepare, Path; import sys; prepare(Path(sys.argv[1]))" "$out/traced"
suffix=tests/library/csharp/bin/Release/net11.0/Checks.dll
run=(python tools/netns.py python -B -m "$p.capture" "$out/plain/$suffix" "$out/traced/$suffix")
"${run[@]}" --controls > "$out/controls.jsonl"
status=0
"${run[@]}" "$tree" "$graph" > "$out/pair.jsonl" || status=$?
echo "$status" > "$out/pair.status"
"${run[@]}" --isolated 10 11 > "$out/alone.jsonl"
"${run[@]}" --controls --reverse > "$out/review.jsonl"
"${run[@]}" --isolated 11 10 > "$out/review-alone.jsonl"
python -B -m "$p.replay" "$out"
```

Repeat any other failed placement separately. Keep unfamiliar failures
for review even when replay rejects their shape. Network namespaces
were denied here. All listeners used exclusive ephemeral loopback ports
serially. No shipping code, CI schedules or qualification limits changed.
