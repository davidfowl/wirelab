# Where did the slow GETs spend their time?

[Reader comparison](../) · [C# CPU and memory target](https://github.com/davidfowl/wirelab/issues/296)

In 14 of 18 launches **more than half the total time of the slowest 1%
elapsed before C# observed the first read**. The interval starts just
before the client writes. It includes both processes, the socket and
scheduling. It cannot tell us how much time the server spent waiting
for a worker. Optimizing the parser alone would miss this entire interval.

## Follow the same requests

Four senders rotate through 1,000 open loopback sockets. Each GET
returns three checked bytes. For each process, take the 200 longest
of 20,000 timed GETs. Sum each interval over those **same** requests
and divide by their total elapsed time. These are the medians of six
launches per build in the [second capture](split.jsonl.gz).

| Initial read | Client write to first observed read | Read to reply submission | Submission to client verification | First interval certainly over half |
|---|---:|---:|---:|---:|
| 8 KiB | 53.93–54.37% | 7.49% | 34.27–34.55% | 5/6 |
| Same binary again | 58.96–59.30% | 10.02% | 29.90–30.14% | 5/6 |
| 512 B | 52.87–53.06% | 10.32% | 36.67–36.87% | 4/6 |

The ranges bound uncertainty in the clock offset. Run-to-run
variability is separate. Columns have independent medians and exclude
client preparation from the numerators, so they need not sum to 100%.
The [first capture](stages.jsonl.gz) measured only the middle share,
at 6.72%, 6.42% and 8.28% respectively.

## Did the smaller reader help?

| Series | Stock p99 | Repeat p99 | Smaller reader p99 | Paired change | Below both |
|---|---:|---:|---:|---:|---:|
| First capture | 3.21 ms | 2.75 ms | 2.64 ms | −15.2% | 3/6 |
| Second capture | 2.71 ms | 2.25 ms | 2.75 ms | +21.4% | 1/6 |

The [uninstrumented comparison](../#does-it-improve-latency) saw a
15.5% increase. Keep the stock reader. The probes add timestamps,
storage and an atomic increment. The second capture retains one more
timestamp per side. Neither series establishes a speedup. A useful
next experiment would hold the reader fixed, vary socket completion
scheduling alone and repeat without probes to measure the actual effect.

## What can we infer from two clocks?

```text
Go     take socket ── sent ─────────────────────────────────── verified
          setup        │                                         │
                       ├── inbound ──┬── prewrite ──┬── outbound ┤
C#                                 read ─ handler ─ submit ──── await resumes?
```

The [Go client](client.go.in) starts timing after taking a socket.
Setup includes setting the deadline. Exchange runs from just before
Write to checking the status, length, bytes and persistence. FIFO
wait and scheduling before the sender takes a socket are unmeasured.

The [instrumented build](build.py) marks the first positive read in
Wire.Arrive, the call to the application and the start of the combined
write. The last server stamp follows the write await. That continuation
can run after the client has verified the reply. In the first capture,
including the await would make the server interval exceed the exchange
on 3,059 of 360,000 timed requests. We report write duration separately.

For a matched request, subtract the read-to-submission duration from
exchange to get **outside**. This includes inbound and outbound.
Assume both monotonic clocks count nanoseconds at the same rate with
a fixed offset for one launch. Then read minus sent equals inbound
plus the unknown offset. Subtract the smallest such difference in the
launch to get **gap**. This cancels the offset and also removes the
fastest inbound duration, which is unknown.

That missing duration is nonnegative. Since outbound is nonnegative
too, it cannot exceed the smallest value of **outside − gap** across
the launch. Call this upper bound **L**. Each inbound duration lies
between gap and gap + L. Each outbound duration lies between
outside − gap − L and outside − gap. The interval widths ranged from
11.692 to 15.527 µs. We use all 33,000 exchanges to bound the offset,
including warmup and the final sweep.

[Lean](Span.lean) checks the arithmetic under those assumptions.
It does not establish clock stability, event placement or socket
identity. A [separate control](calibrate.py) sleeps 25 ms before
sending one request and 25 ms after checking a different reply, inside
the measured exchange. The corresponding lower bounds were 25.502 ms
inbound and 25.681 ms outbound. This illustrates how client scheduling
alone can move either interval. Neither pause is in the archives.

## Replay and reproduce

The [collector](capture.py) matches by client port and per-socket
ordinal with one request in flight per socket. Missing, duplicate or
skipped turns fail. The client checks there were no reconnects. The
server checks completion counts and clean drain. Both emit after
traffic ends. Each JSON line stores round, build and socket groups
ordered by port, with ports removed. Turns within a group are in
ordinal order. The columns are phase, setup, exchange, read to handler,
handler to submission, write to continuation and, in the second capture,
gap. All durations are integer nanoseconds. Phases 0, 1 and 2 cover
12,000 warmup, 20,000 timed and 1,000 final requests, one final check
per original socket. Replay checks the normalized groups. It cannot
redo the original port match.

Each series uses all six orders of the three builds. Absolute p99
is the median of six per-launch values at zero-based sorted index
floor(0.99 × (n − 1)). Paired change is the median of the six changes
against that round's mean of stock and repeat. The report prints each
round. Reviewer `allocation_review` independently recomputed the
middle shares from the first archive and the inbound bounds from
the second. Both analyses used the same captured traffic.

Use the [parent setup](../#reproduce) on Linux, with the server
sources at [1fa7ae83](https://github.com/davidfowl/wirelab/commit/1fa7ae83).
The client ran on CPUs 0–1 and the server on 2–3 of a shared host.
From the repository root run

```sh
source env.sh
m=bench.csharp.idle_buffers.input.adaptive.latency
lean -DwarningAsError=true bench/csharp/idle_buffers/input/adaptive/latency/Span.lean
python -m unittest "$m.test_report"
python -m "$m.report" --original
python -m "$m.report"
```

For a new run use a fresh directory. The control replaces the generated
load client after capture. Capture always builds the regular client.

```sh
work=$(mktemp -d)
python -m "$m.build" "$work"
unshare --user --map-root-user --net python tools/netns.py python -m "$m.capture" "$work" "$work/split.jsonl.gz"
python -m "$m.report" "$work/split.jsonl.gz"
unshare --user --map-root-user --net python tools/netns.py python -m "$m.calibrate" "$work"
```

To regenerate the earlier six-column format, build and capture from
[09159bf6](https://github.com/davidfowl/wirelab/commit/09159bf6)
in a separate checkout and replay here with `--original`.

During integration [the root target changed](https://github.com/davidfowl/wirelab/commit/a3315d26).
Both probes rebuilt against 3df935bb and passed one additional 33,000
request trial each. The stock control located both pauses again
(35.469 ms and 26.158 ms lower bounds). These compatibility checks
are excluded from the two series above.
