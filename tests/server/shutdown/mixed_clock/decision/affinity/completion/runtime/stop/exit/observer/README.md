# Does measuring the deadline delay cancellation?

[Issue #235](https://github.com/davidfowl/wirelab/issues/235) · [Paused writer](../)

## Expected behavior before capture

Use the [mixed shutdown schedule](../#expected-behavior-before-running)
with three 16 MiB writes. Keep the 1,000 ms grace, complete bodies and
written reports for 2 and 3 in order, interrupted writer 1 with a proper
partial prefix (RFC 9112 §8), stop line by 2,000 ms and restart. Keep
any failure and the original portable verdict. Never count a timeout as
a successful restart.

Move the two diagnostic task status reads out of the deadline callback
in a disposable .NET 11 build. Keep its entry timestamp. Read the two
statuses after the listener and reports have joined, before writing
the trace. These later readings cannot reconstruct the earlier status.
Use only the ordinary schedule. A control awaiting Decision.Sampled
before task completion would introduce a circular wait.

Compare against the original placement with the same control hook.
Add a 1,200 ms pause inside the first sample to each as a positive
control. Both should fail the portable stop check. Only the inline
pause should postpone forwarding cancellation beyond 2,000 ms.
The joined pause should leave the listener result on time. With no
pause, check whether moving the reads reduces the interval between
callback entry and forwarding, and whether the reader sees an earlier
stop. Separate reader runnable wait and CPU from server timestamps.

## Two ways to observe a late stop

The [driver](capture.py) builds the same [paused connection
probe](../capture.py) twice. In the inline copy the timer observer
reads both tasks and signals completion before cancellation reaches
the paused connection. In the joined copy the callback only records
entry. The host calls the same method after awaiting the listener and
the reports. Only writer 2's sample includes the optional delay.

The table shows milliseconds from the original portable origin. Forward
is entry into the callback for the actual paused stream. Listener is
the host's timestamp after awaiting the result.

| Forced pause | Writer 2 sample | Forward | Listener | Portable stop |
| --- | ---: | ---: | ---: | ---: |
| [Inline](inline.jsonl) | 1,014.46–2,214.68 | 2,215.77 | 2,223.52 | 2,230.1 |
| [Joined](joined.jsonl) | 1,146.65–2,347.78 | 1,089.13 | 1,143.28 | 2,409.7 |
| [Joined repeat](review-joined.jsonl) | 1,257.54–2,457.77 | 1,044.12 | 1,244.89 | 2,467.1 |
| [Inline repeat](review-inline.jsonl) | 1,036.75–2,237.26 | 2,240.00 | 2,337.21 | 2,357.0 |

All four timed out. The joined listener had already returned before
the pause. Only inline sampling held up cancellation. The four controls
without pauses passed and restarted. The original joined controls
overlapped compiler preparation. Reviewer native_build used the same
assembly hashes in a separate archive of
[4371b467](https://github.com/davidfowl/wirelab/commit/4371b467)
and reversed placement order. Without pauses, moving the reads reduced
callback-to-forward time from 0.47 to 0.23 ms initially, then increased
it from 0.75 to 2.26 ms in the repeat.

[Lean](Observer.lean) checks the observed sample order and partitions
the time from callback entry to stop writing. The pair spans the start
of the first observation through the end of the second, including any
intervening gap. It excludes entry to Decision.Sample and signalling
the completion source. No interval measures CPU cost. A deadline inside
the pair implies a late listener result inline and a completed join in
the other placement. Replay also checks that the cut is specifically
inside the first observation for both controls. The [TLC model](model/)
checks the callback ordering assumption and exposes the circular wait
if a writer must wait for its own deferred observation.

At 4371b467 the reviewer could move both portable timestamps for read 2
outside its client samples in a timeout trace. The earlier checks still
passed. [Replay](replay.py) now checks both reader brackets on timeouts
too. The [tests](test_observer.py) also reject substituting a deadline
between samples, swapping placements and awarding restart on timeout.
A one-nanosecond move inside a plausible interval can still pass.

## During compiler work

Both [joined](native-joined.jsonl) and [inline](native-inline.jsonl)
series passed eight stops and restarts. The two native compiler
counters advanced during both resumed reads in every loaded stop.
The checks and theorem digests matched across series. The four stops
during compilation all had shorter callback-to-forward intervals
and earlier stop observations with the joined probe. The two before
compilation both had longer forwarding intervals. The series ran
sequentially, joined first, with different runtime and scheduling noise.

In the slowest inline stop, 45.12 ms elapsed from callback to
forwarding. Only 0.029 ms lay inside the pair. Another 42.64 ms
elapsed after the last sample before forwarding. The listener
returned at 1,631.34 ms and the reader observed stop at 1,763.21 ms.
The reader accumulated 2.33 ms CPU and no measured runnable wait
around the stop line. The slowest joined stop took 1,602.93 ms,
with 0.78 ms reader CPU and no measured runnable wait in that window.

The earlier 230 ms gap *before* the first inline sample did not recur.
Moving the samples loses the original deadline-time task information.
Keep both probes. Neither the historical 2,787.8 ms timeout nor the
original writer 2 mismatch is explained. Keep #235 open.

## Reproduce

Use Linux x86-64, .NET SDK 11.0.101, Lean 4.19.0 and the pinned TLC jar.
Both disposable builds used the .NET sources at f576a37d. Use the
[previous build preparation](../#reproduce) for **two fresh compiler
trees** with the same compiler inputs at 180276ac. These are competing
builds only. The host denied namespaces. We used exclusive ephemeral
loopback ports and ran the placements in series.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2 UseSharedCompilation=false
p=tests.server.shutdown.mixed_clock.decision.affinity.completion.runtime.stop.exit.observer
python -B -m "$p.compare"
python -B -m unittest "$p.test_observer"
python -B -m "$p.model.check"
# Prepare tree and graph.json under $work/build-inline and $work/build-joined first.
for mode in inline joined; do
    python tools/netns.py python -B -m "$p.capture" "$work" "$mode" > "$work/$mode.jsonl"
done
for mode in joined inline; do
    app="$work/$mode/tests/library/csharp/bin/Release/net11.0/Checks.dll"
    python tools/netns.py python -B -m "$p.capture" "$work/build-$mode" "$mode" --native --app "$app" > "$work/native-$mode.jsonl"
done
for mode in joined inline; do
    app="$work/$mode/tests/library/csharp/bin/Release/net11.0/Checks.dll"
    python tools/netns.py python -B -m "$p.capture" "$work" "$mode" --app "$app" > "$work/review-$mode.jsonl"
done
python -B -m "$p.compare" "$work"
```

Keep every exit status and trace. Control capture records the portable
failure inside the row. Replay requires it. Both native capture commands
exited zero. The reviewer repeated the controls only.
