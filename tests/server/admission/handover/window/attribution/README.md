# Did a different wait change the worker's decision?

The [earlier experiment](../) measured a 22.4% CPU increase with
another runnable task. We changed the build and the policy together.
Here we select either policy at startup in **one native executable**.
We also rerun both earlier binaries and start the same baseline twice.

## Start with a decision we can observe

Suppose the worker has waited 350 ms. A handover happened 150 ms ago.
The current rule allows this worker to check its rank in the queue.
The candidate still waits. If the handover were only 50 ms old,
both rules would still wait. At 750 ms idle, with the handover 150 ms
ago, their thresholds differ but both allow the worker to continue.

[Decision.exact](Decision.lean) proves when the eligibility answers
differ. A handover must fall within this idle period, its timestamp
must be at least 100 ms old at the check, and the worker must have been
idle for less than 700 ms. This applies to valid monotonic clock
samples without overflow. A worker reads the clock before loading the
last handover. A concurrent update can therefore look newer than now.

[Decision.blocksPair](Decision.lean) proves that one disagreement
prevents the candidate from qualifying at both of those checks. The
worker still needs a full listener, a waiter, sufficient rank and a
final empty read. Later polls may see different times or clients.

## What the trace showed

Each crowded launch checked 640 replies from 16 clients. A competing
job, when present, ran on the same CPU as the server and clients.

| Extra jobs | Policy | Recorded checks | Different eligibility | First selections | Idle retirements |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0 | Current | 1,664 | 9 | 1 | 0 |
| 0 | Candidate | 1,630 | 3 | 0 | 0 |
| 1 | Current | 1,609 | 4 | 0 | 0 |
| 1 | Candidate | 1,579 | 3 | 0 | 0 |

Nineteen of 6,482 checks differed. Only one of those reached the
first selection. No worker reached the final read for an idle
retirement. This rules out an observed extra idle retirement in
these eight traces. A different timing gate can still change scanning
work or the next poll. Clients can also reconnect after announced
closes. The untraced runs have no matching observations.

* Four six-client controls had spare capacity. They recorded no checks.
* When seven peers stayed idle, all four launches retired one connection
  to serve the tenth client.
* With a peer returning after 350 ms, both baseline launches recorded
  a retirement and the oldest peer lost reuse. Both candidate launches
  preserved reuse. These two baseline failures are expected and retained.
  The earlier [slot check](../reuse.py) records peer identity. Here we
  retain only the slot, so we cannot identify the retired socket directly.

[trace.jsonl.gz](trace.jsonl.gz) holds the launch records. Each event is
`[slot, idle start, check time, observed move, threshold, early, stage]`
with nanosecond timestamps. The worker records one move load and
the actual timing test. Stage 0 means the worker did not qualify,
1 is a first choice, 2 a final read with data or EOF and 3 a final
empty read. We log only when the full flag sampled before polling
led to a selection check. No event is printed between the second
successful choice and the final read. Logging elsewhere can affect
the schedule. The trace cannot certify that every event reached disk.

## Measure CPU separately

Each group has five fresh processes, each verifying 40 replies per
client. A and B use the runtime binary with a 100 ms threshold, W
uses that same binary with 700 ms. S and T are the earlier independently
built 100 and 700 ms versions. Only the runtime binary accepts mode
arguments. It prints its selected threshold and logging mode once,
before timing. The harness checks this acknowledgement. The trace
and timed runs use the same binary with different logging settings.

The [first series](timed.jsonl) rotates the five arms through all
positions for each load. The [repeat](reverse.jsonl) reverses the
entire chronology. For each group, divide server process CPU by its
640 checked replies. Compare W with the mean of A and B, and T with S.
The gap between A and B is their absolute difference divided by their
mean. Each table entry is the median of five within-group ratios.
A gap measures variation between launches, without a confidence bound.

| Order | Extra jobs | A/B gap | Same binary W vs mean of A and B | Separate builds T vs S |
| --- | ---: | ---: | ---: | ---: |
| First | 0 | 38.9% | −7.9% | +2.4% |
| First | 1 | 28.6% | −12.0% | +13.9% |
| Reversed | 0 | 35.3% | −7.1% | +45.8% |
| Reversed | 1 | 9.8% | −3.8% | −6.3% |

All 100 launches passed. Each client received 40 checked replies,
64,000 total. Peak RSS reached 2,284 KiB. Every same-binary median
change was smaller than the gap between identical baselines. With
a competing job the separate builds reversed their ranking. Without
it the candidate was costlier in both series, especially the repeat.
The earlier 22.4% increase remains an observation from that series.
We cannot assign it to the longer wait.

CPU alone would miss a cost to waiting clients. With a competing
job, median first-reply p99 on W was 264 ms then 275 ms, versus
247 and 255 ms on A and B in the first series and 247 and 238 ms
in the repeat. These include connection time. The controlled,
all-idle queue wait of [753–858 ms](../) remains a separate concern.

Reviewer `async_inspect_review` independently replayed the first
50 timed launches and the trace archive from `3fcd6a38`. The reviewer
found that a crowded trace could lose all events and still pass.
[Checks](test_report.py) now reject missing observations and
unexpected crowded failures while retaining the two deliberate
reuse failures. The reversed run was added after that review.

The runtime executable changes the listener layout and adds a
conditional logging path. Holding that executable fixed controls
these differences within A, B and W. It cannot isolate the cause
of a difference between S and T. Short runs on a shared machine
cannot establish sustained capacity or the absence of a regression.

## Reproduce

Use Linux, Blood 0.0.19, Python 3.12 and Lean 4.19. The source input
is `60c39a57`. Run from the repository root. The recorded host allowed
four CPU equivalents. CPU 0 ran the measured work. Other work on
the host was uncontrolled. This environment denied network namespaces,
so we used ephemeral loopback ports with no other users of those ports.

```sh
source env.sh
p=tests.server.admission.handover.window
a=$p.attribution
python -B -m unittest "$a.test_trace" "$a.test_report"
python -B -m "$a.report"
```

[Replay](trace.py) builds a temporary Lean module from the declarations
in [Window.lean](../Window.lean), excluding its CLI. It checks the actual
threshold and branch against Lean at every recorded sample. The Blood
compiler, logging code and connection between recorded and executed
branches remain trusted. The [native equality control](../boundary.py)
covers the separate candidate's extracted expression.

For new data, build both ordinary controls and the new executable
in a fresh work directory. The trace command should exit 1 for the
two controlled losses. Run the timed commands serially. Replaying a new
series against the saved controls requires the same ordinary executable
hashes, CPU selection and observed control outcomes.

```sh
work=$(mktemp -d)
python -B -m "$p.build" "$work" --policy current window --kind plain
python -B -m "$a.build" "$work/runtime"
python -B tools/netns.py python -B -m "$a.run" "$work" trace > "$work/trace.jsonl"
gzip -n -c "$work/trace.jsonl" > "$work/trace.jsonl.gz"
python -B tools/netns.py python -B -m "$a.run" "$work" timed > "$work/timed.jsonl"
python -B tools/netns.py python -B -m "$a.run" "$work" reverse > "$work/reverse.jsonl"
python -B -m "$a.report" "$work"
```
