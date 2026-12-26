# When can another worker take the next connection?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) asks whether
returning memory after a large buffered request delays the next wave.
The [earlier ordinary EOF](../targeted/#what-happened-before-the-complete-comparison)
is still unexplained. This is a short diagnostic of the Rattle worker loop.

## Expected behavior

Under the local [connection policy](../../../../../spec/CONNECTIONS.md),
a worker must give up its slot and address lease before optional cleanup.
It cannot accept again until it has finished cleanup. Another worker may
accept in the meantime. A free slot alone cannot tell us which happened.
Following RFC 9112 §9.3, check the reply on the same connection after
each upload and preserve each steady client's socket across all three waves.
A completed client write alone does not establish server progress.

Compare retirement alone and the [targeted rule](../targeted/Retire.lean)
at the same replacement rate. Keep the two-second GET limit, full body
credit, quiet resources, startup plus 64 MiB peak and 10% quiet growth
checks. Report misses even if every reply arrived. Neither mode qualifies
a release or replaces the uninstrumented runs.

## What happened during turnover?

A replacement reached a worker while at least one targeted interval
was still open in **21 of 24** replacement waves. In the same number
of control waves, none coincided with the empty timing window. In the
first series, 11 of 12 targeted waves overlapped at the first connect
attempt, 11 at the first acceptance and five at the first reservation
attempt. The [independent repeat](review/) gave 10, 10 and three.
These are three separate counts. The first connection attempted need
not be the first accepted.

Each process runs three periods, each with three fixed waves of eight
4 MiB uploads. The next eight clients replace all eight upload sockets
after checking a successor and EOF. Twenty other clients keep their
sockets within each period. All 2,592 counted responses across both
series passed. Each of the 24 periods recovered 32 MiB of credit.
**All eight starts missed 10% growth.** None exceeded its peak plan
in these short diagnostics. Keep the [long-run peak misses](../targeted/).

| Series and start | Mode | Final quiet KiB | Growth | Peak KiB | Active server µs per success | Longest connect to accept ms | Longest GET dispatch ms | Slowest GET after dispatch ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [First](records/) 0 | Retirement | 55,836 | 38.7% | 55,836 | 3,819 | 1.42 | 91 | 8.35 |
| First 1 | Cleanup | 9,968 | 76.5% | 40,208 | 5,928 | 2.83 | 97 | 17.56 |
| First 2 | Cleanup | 8,604 | 48.3% | 36,572 | 7,112 | 3.92 | 302 | 27.23 |
| First 3 | Retirement | 55,572 | 40.0% | 55,572 | 4,892 | 1.67 | 186 | 12.34 |
| [Repeat](review/) 0 | Retirement | 52,776 | 30.4% | 52,776 | 5,496 | 5.29 | 86 | 32.19 |
| Repeat 1 | Cleanup | 7,364 | 18.0% | 38,896 | 3,601 | 0.92 | 61 | 6.97 |
| Repeat 2 | Cleanup | 9,312 | 55.7% | 43,576 | 4,816 | 8.28 | 72 | 14.42 |
| Repeat 3 | Retirement | 53,284 | 55.1% | 53,284 | 6,017 | 3.58 | 150 | 19.35 |

Cleanup lowered final RSS in both orders. CPU and GET latency went up
in both first-series pairs and down in both repeat pairs. Process CPU
includes work for uncounted probes during traffic. RSS includes live
and retained pages. The sampler left gaps up to 103 ms. These results
cannot establish a speedup, explain the previous EOF or identify the
owner of retained pages. Keep cleanup experimental.

## Which clocks can we compare?

The [patch](trace.patch) records Linux CLOCK_MONOTONIC nanoseconds on
the server, the same clock as the local Python client. Each worker line
contains index, peer port, handler calls, full-body flag, release flag,
acceptance after socket duplication, retirement after returning the slot,
and finish immediately after the optional call. It writes the line before
returning to the loop. A replacement's connect-to-accept interval includes
client scheduling, TCP setup and the clone. It cannot isolate time waiting
for a worker. Ports must be unique within one process for replay.

The [Lean bound](Window.lean) assumes one correctly bracketed call per
qualifying retirement in cleanup mode and comparable clock readings.
[Replay](replay.py) counts half-open intervals at each sample. Preemption
can inflate the count. [TLC](model/) shows how another worker can accept
during cleanup and why a free slot cannot guarantee prompt service.
Neither check proves the patched binary refines the model.

For steady GETs, dispatch starts when the driver creates the awaitable
and ends when the coroutine starts. Other work in the event loop counts
toward that delay. The original two-second clock starts at coroutine
entry. The driver also saves write submission, drain, header receipt and
final body validation. Drain does not establish remote delivery.
The largest scheduling-to-completion interval was 322 ms. Do not add
the separate maxima in the table. The raw queue counter in samples.csv
measures runnable wait for the driver thread over each period.

Reviewer `independent_wave` repeated the capture at 5f26d5c1 on the
same host and same binary in another checkout. Changing wave 0 to 2
and vice versa in start 1 period 0 changed an overlap count from seven
to zero without failing the first replay. The new regression requires
all grants before that wave's steady GETs and all their replies before
the next connect. This check does not authenticate a self-consistent
rewrite of the clocks.

## Reproduce

Use the pinned tools from the repository root. Replay checks the
records, including failures. Capture exits 1 on a missed budget.
Set TLC_JAR to the pinned 2.19 jar.

```sh
d=bench/soak/rattle/worker_recovery/handoff
p=bench.soak.rattle.worker_recovery.handoff
lean -DwarningAsError=true "$d/Window.lean"
lean -DwarningAsError=true "$d/../targeted/Retire.lean"
python -B "$d/model/check.py"
python -B -m unittest "$p.test_replay"
python -B -m "$p.replay" "$d/records"
python -B -m "$p.replay" "$d/review"
git worktree add --detach ../handoff-native cdbdca5e
git -C ../handoff-native apply "$PWD/$d/trace.patch"
(cd ../handoff-native/src/rattle && bazel build --lockfile_mode=error :soak)
python tools/netns.py python -B -m "$p.capture" ../handoff-native/src/rattle/bazel-bin/soak ../handoff-out
```

The two native builds replayed the Bazel 9.3.1 action graph on Linux
x86-64 with Rattle 3237c1496bb7566637d2bacf51c67d8c984d4e56, cached
standard library and eight unchanged components. Both matched the
[recorded executable hash](records/attempts.csv) and compiler verdict.
The diagnostic differs from cdbdca5e only by the patch. Both modes
pay the cost of logging. Network namespaces were unavailable. We used
temporary loopback ports on a shared four-CPU quota. Clean independent
builds and deployment qualification remain open. This allocator call
belongs to native Rattle. Neither Blood nor C# uses this worker loop.
