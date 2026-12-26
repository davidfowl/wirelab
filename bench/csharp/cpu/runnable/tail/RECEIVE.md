# How much of the read remains after the client write?

[Original streaming experiment](README.md) · [CPU target #295](https://github.com/davidfowl/wirelab/issues/295)

**With four senders, about half of tail time elapsed after Go recorded
the write return and before C# resumed the read.** With a single sender
the share was about a quarter. The same three-byte streaming app served
both workloads. Neither result tells us how long the kernel took to
deliver a byte.

## A response can start before the client records write return

Take the slowest request of the first one-sender window. Set the Go
timestamp just before calling Write to zero.

| Event | Time from the send stamp |
|---|---:|
| C# resumes after awaiting the read | 3.933–3.943 ms |
| C# reaches body submission, after the header write | 3.987–3.996 ms |
| Go records Write returning | 15.935 ms |
| Go finishes checking the body | 15.978 ms |

Subtracting the full write from the time to the read would give roughly
**−12 ms**. The correct remaining interval is zero. A client can be
descheduled before recording its return. In 57 to 59 of the 7,200
tail requests, C# reached body submission before the Go return stamp.
This ordering concerns the observations, without implying that a system
call itself was still running.

## 1,000 sockets per launch, different concurrency

Six pairs of instrumented launches alternated one and four senders.
Each launch contained 12,000 warmup GETs, three windows of 20,000
timed GETs and a 1,000-socket sweep. For each window, take the same
200 slowest client exchanges and divide the sum for each interval by
their total elapsed time. The table gives median endpoints across 18
windows per sender count. Ranges reflect clock uncertainty only.

| Observation | One sender | Four senders |
|---|---:|---:|
| Before read resumption and within the Go write stamps | 42.14–42.15% | 3.41–3.42% |
| Inside the C# read after the Go return stamp | 26.63–26.92% | 51.51–51.88% |
| Windows where that second share exceeded half | 0/18 | 12–14/18 |
| Individual GETs definitely spending over half there | 902/3,600 | 1,896/3,600 |
| Read resumed before the Go return stamp | 42–85 | 31–49 |

The C# pre-call stamp preceded the Go send stamp on every tail request.
This makes the interval after write return and before read resumption
fall entirely inside the read in these observations. It leaves open
when the OS registered the read, when the socket became ready and how
long the runtime took to resume. Keep the server settings unchanged.
The next useful comparison would isolate readiness from continuation
scheduling under the same offered load.

## What the probe and Lean check

The [new client](send.py) records elapsed time immediately after
Write and verifies the complete request was written. The [temporary
server](build.py) brackets the first read in
[Wire.Fill](../../../../../src/csharp/Wire.cs#L45-L79). The second
stamp precedes idle slot bookkeeping. The original arrival stamp
follows it. Read duration can include time before the client sent
anything. No application or library source changes are required.

For each matched request let `t = gap + x` be the time from the Go
send stamp to read resumption. The [common offset](README.md#what-the-clock-bounds-establish)
satisfies `0 ≤ x ≤ width`. The widest interval was 10.682 µs.

| Quantity | Nanoseconds |
|---|---|
| Before resumption and within the write | `min(write, t)` |
| After write return until resumption | `max(0, t − write)` |
| Portion of the preceding interval inside the read | `min(read, max(0, t − write))` |

[Lean](Receive.lean) proves the first two sum to t and all three are
monotone in x. The third is part of the second. A read resumes strictly
before the write return stamp for every allowed offset if
`gap + width < write`, and for some offset if `gap < write`. To test
body submission instead, add the measured duration from resumption
through arrival and handler entry to submission to the gap. These
proofs assume correct pairing, stable clock rates and a constant offset.
They do not verify the probe binaries.

A [separate control](receive.py) paused 25 ms just before Write on
one final request and 25 ms just before recording its return on another.
The corresponding lower bounds were 26.581 ms inside the first write
interval before resumption and 25.873 ms after the second resumption
before the return stamp. Both cleared the 20 ms threshold.

## Replay

Use the [parent setup](../#reproduce), Lean 4.19 and the
[a033a14d source](https://github.com/davidfowl/wirelab/tree/a033a14d/src/csharp).
From the repository root run

```sh
source env.sh
m=bench.csharp.cpu.runnable.tail
python -m "$m.intervals"
python -m unittest "$m.test_receive"
lean -DwarningAsError=true bench/csharp/cpu/runnable/tail/Receive.lean
```

The [compact capture](receive.jsonl.gz) retains each launch's two
clock witnesses and each window's 200 slowest observations plus the
next request at the p99 boundary. Rows contain phase, setup, exchange,
Go write, C# read, resumption to arrival, arrival to handler, handler to
body submission and normalized gap. Durations are in nanoseconds.

Reviewer `allocation_review` independently compared all 876,000 rows
of the full capture against the 09cfbc87 selection. All witnesses and
36 ranked groups matched. The reviewer reproduced the read-share bounds
and rechecked Lean in a separate export. The compact file alone cannot
independently establish which rows were slowest or set the global minima.

To repeat collection and selection, use a fresh work directory. Keep the
full file locally for an independent audit.

```sh
work=$(mktemp -d)
mkdir -p ../scratch/wire
python -m "$m.build" --receive "$work"
flock ../scratch/wire/timing.lock unshare --user --map-root-user --net \
    python tools/netns.py python -m "$m.receive" "$work" "$work/all.jsonl.gz"
python -m "$m.intervals" --from-full "$work/all.jsonl.gz" "$work/receive.jsonl.gz"
```
