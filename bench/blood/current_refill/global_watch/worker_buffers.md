# Can a worker reuse all three allocations during handover?

RFC 9112 §§9.3, 9.3.2 and 9.6 require complete requests, ordered
responses and correct closure. Local #303 policy protects every
started head. Keep each pending upload, unsent reply and its
deadline with the connection, even if another worker resumes it.
Only empty buffers may remain on a worker between visits. Use
the [armed release build](armed_move.md) as the baseline. Change
only buffer ownership. Keep all eight seats, eight workers and
one, two or four watches with CPUs 0 and 1 shared by both sides.

Use the existing [receive](receive_spare.md), [request backup](head_spare.md)
and [reply](reply_spare.md) rules together. Bound capacity retained
between visits to 16 KiB for input and 512 bytes each for the
request backup and encoded reply. Expect at most one growth of
each buffer over 40 identical short split visits on one worker.
Exercise a change of worker and a change of connection, including
a parked replay with remaining input. Check exact bytes, close
announcements and reuse. Do not count active or parked bytes as
empty retained capacity. Compare both builds in both orders on the
same split workload. Keep every strict one-second miss, and report
whole-process CPU, peak RSS, client sleep and exchanges separately.

## Decision

Keep this as an experiment. All three buffers could be reused, but
the combined listener met the split deadline only **11/24** times.
The [first run](buffers-split.jsonl.gz) passed 6/6 ordinary and 1/6
traced cases. The [independent reverse](buffers-split-reverse.jsonl.gz)
passed 1/6 ordinary and 3/6 traced cases. The old and new split
captures are separate runs on the same workload. This sample cannot
rank builds or estimate the effect of tracing.

| Build | Split cases | Under 1 s | Median wait | Max wait | Server CPU | Client CPU | Peak KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Armed](armed_move.md) | Ordinary | 6/12 | 1000.078 | 1125.587 | 43.293 | 71.902 | 3152 |
| Buffers | Ordinary | 7/12 | 999.189 | 1292.266 | 49.964 | 83.983 | 3140 |
| Armed | Traced | 6/12 | 999.552 | 1081.816 | 33.776 | 72.247 | 3120 |
| Buffers | Traced | 4/12 | 1005.476 | 1070.764 | 43.238 | 80.121 | 3124 |

Times in ms. CPU is median process time and peak is maximum server
RSS. The worst ordinary result used four watches with 164.523 ms
server CPU and 345.386 ms client CPU. It has no per-send trace.

The eight protected clients send the start of the next request
with the preceding one. A client must finish 39 pauses of 30 ms
before its last suffix. A head start of roughly 200 ms leaves
about **30 ms** for everything else. Seven of eight traced misses
had already exhausted that budget on every path when the first
client attempted its last suffix. In the eighth the first attempt
left 0.650 ms and verification took another 0.984 ms. The
[cutoff replay](cutoff.py) and Lean agree on the first round when
no remaining path could fit. The cutoff rounds in file order were
20, 40, 32, none, 32 and in reverse 25, 29, 34.

For the earliest final sender, median total extra sleep was 12.383 ms
and median total send-completion to checked reply was 18.407 ms over
its 39 earlier exchanges. Sending itself took a median total of
4.441 ms. The median last attempt to verified waiter was 1.771 ms.
These are separate medians over all 12 traced cases. The exchanges
include client scheduling. Even the eight misses have at least one
path whose measured sleeps alone fit. Neither the last handoff
alone nor client sleep alone accounts for the result.

## What still worked

The [first](buffers.jsonl) and [reverse](buffers-reverse.jsonl)
handover trials alternated both binaries on the same ten-connection
fixture. All 24 pairs of queued requests met their deadlines, all
12 returns scheduled at 350 ms got an announced close and all 168
survivor replies passed. Each row below covers six cases. Lag is
the maximum delay from the scheduled return to the send attempt.
Exchange runs from that attempt to verification. Wait is the maximum
for the tenth connection.

| Build | Owner | Server CPU | Client CPU | Wait | Lag | Exchange | Peak KiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Armed | Silent | 29.769 | 5.006 | 943.122 | — | — | 3060 |
| Buffers | Silent | 27.446 | 5.127 | 960.475 | — | — | 3044 |
| Armed | Returns | 10.746 | 6.291 | 314.835 | 0.177 | 0.738 | 3060 |
| Buffers | Returns | 10.221 | 6.788 | 367.823 | 11.422 | 31.078 | 3056 |

The medians hide reverse runs with one and two watches where server
CPU on a return reached 244.072 and 133.808 ms. Keep both observations.
The [first idle](buffers-idle.jsonl) check took 120–121 ms and all
six [public and handover](buffers-gates.txt) checks passed.

At 512 slots the store passed all [12 full](buffers-full.jsonl)
and [eight uneven](buffers-skew.jsonl) cases with 512 subsequent
GETs each. With 65 queued the slowest took 324.169 ms. It also
checked 84 ordered pairs, three EOF cases and 384 interleaved
replies. At each width the [upload checks](buffers-uploads.jsonl)
covered 160 unfinished bodies, 14 large uploads and 48 splits,
including heads around 512 bytes. Time from opening the **first**
of the 160 connections to verifying the fresh GET was 39, 1014
and 1010 ms. That includes all setup. The fixture does not isolate
the new client's wait. The [stalled reply checks](buffers-replies.jsonl)
verified 16 replies through three replacements at each width.
Peak server RSS reached 120344 KiB during that test.

## What the buffer bound covers

The [generator](worker_buffers.py) changes a disposable Blood
package at e19c5f8a. Each leaf owns three empty buffers. A small
prefix is copied into the input buffer. Pending or large input
moves instead. Before parking, `keep_request` saves the parsed
head and **current** unread tail on the guest. The worker releases
oversize storage and clears the remaining lengths before the next
visit. The reply cursor and pending bytes travel with the guest.

[Native tests](test_worker_buffers_native.py) use the emitted entry
and cleanup blocks, request backup and response encoder. Each
buffer grew on one of 40 simulated visits. The test counts visits
with increased capacity. Allocator calls are unmeasured.
Discarding any one spare changed its growth count to 40.
Three further native controls caught ignoring a pending move,
dropping the tail and resetting the sent offset. The test scripts
resumption of an upload and a stalled reply on another worker.
The [Lean proof](WorkerBuffers.lean)
bounds empty retained capacity by 17408 bytes per worker, 136 KiB
across eight. Active and parked storage, metadata and allocator
overhead are outside the bound.

[TLC](WorkerBuffers.tla) exhausted 26 states for two guests, two
workers and one park with logical byte tokens. Three reachability
checks exercise overlap, failure and completion. Ten controlled
mistakes violate ownership, continuation or exactly-once delivery.
This assumes the modeled move or independent copy. The
[Vigil scenario](../../../../spec/vigil/refill_news.vigil)
rejects starting the next guest before backup cleanup.
[Replay](test_worker_buffers.py) connects the separate
[handover model](../../../../spec/vigil/refill_edge.vigil) to
observed client events. Those timestamps cannot establish internal
buffer ownership. No production change or active traffic ranking.

## Repeat

Use the [native setup](armed_move.md#repeat), an exclusive timing
lock and a fresh output directory. Reviewer rattle_watches rebuilt
the public example from ae3a6c81 plus the generator and matched
the pinned binary. Repeat the handover and split commands with
`--reverse` and fresh paths. Both recorded split replays exit 1.
Omit the binaries and capture options to replay stored results.

```bash
m=bench.blood.current_refill.global_watch
pin=22d7cac0e0149b0e553eceb0f86b26e0a6b363198ad2fd50a6d9409c5e77af20
python -B -m "$m.armed_move" "$out/armed"
python -B -m "$m.worker_buffers" "$out/example"
python -B -m "$m.worker_buffers" "$out/store" --store
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --worker-buffers --capture "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --worker-buffers --binary "$out/example"
taskset -c 0,1 python -B -m "$m.move_aligned" "$out/move.jsonl" --worker-buffers --capture "$out/armed" "$out/example" --trace "$out/move.trace"
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.head_upload" "$out/example" --worker-buffers
taskset -c 0,1 python -B -m "$m.reply_replaced" "$out/store" --worker-buffers
"$VIGIL" check spec/vigil/refill_news.vigil
"$VIGIL" mutants spec/vigil/refill_news.vigil
python -B -m unittest "$m.test_worker_buffers" "$m.test_worker_buffers_native" "$m.test_worker_buffers_model"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --worker-buffers --binary "$out/example" --split "$out/split.jsonl.gz"
```
