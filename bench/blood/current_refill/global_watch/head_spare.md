# Does one worker need a new request backup on every visit?

RFC 9112 §§9.3 and 9.3.2 require a persistent connection to preserve
message boundaries and response order. Local rule for #303. An upload
or write that waits without a worker must resume with its original
request head followed by the *current* unread bytes. Never restore
body bytes already consumed or use another guest's backup. Keep the
existing parser, deadline, retirement and drain decisions.

On [the armed candidate](armed_idle.md) try a separate empty
backup per leaf worker. Retain up to 512 bytes of capacity after a
visit including errors. Drop larger buffers. An incomplete request,
parked upload or paused write must keep its own bytes. Expect fewer
capacity increases when one worker serves many small requests with
separate visits. Check that a paused operation survives use of the
same worker by a different connection. Preserve every existing gate
and counterexample. This is an isolated build.

Reviewer blood_hot identified a memory risk with moving a small
backup into a parked visit. One long header could pass its capacity
to another guest, repeated across many slots. On park, copy only
the consumed head of a small backup into the empty visit and append
the current unread bytes. Keep the original move for larger backups.
Route the inline upload park through the same function.

## When does the upload control start its clock?

[The upload run](head-upload.jsonl) passed the existing response
checks but reported 1012 ms twice with two and four watches.
[The original fixture](../../../../tests/library/slow_bodies.py)
starts timing before the first of 160 uploads. The inherited listener
already has a backlog of 128 before the server starts. Separate the
161 connect intervals and both GETs without changing the requests,
body splits, capacity, CPU placement or timeouts. Compare immediate
start with a 300 ms pause before the first connection in another
fresh process. Predict any second-long delay near the backlog size
in an early connect, before the fresh GET. Report every result even
if it does not recur. Retain the original uninstrumented captures.

In [forward](head-clock.jsonl) and [independent reverse](head-clock-reverse.jsonl)
the [timed fixture](upload_clock.py) verified every response. Four of
12 runs exceeded one second from the first connect to the fresh
client's verified GET. Here are all four in milliseconds.

| Order | Watches | Pause | Long connect number | Connect | Whole interval | Fresh connect through GET |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 2 | 0 | 130 | 1009.671 | 1013.690 | 0.763 |
| Forward | 2 | 300 | 140 | 1016.649 | 1020.532 | 0.699 |
| Reverse | 4 | 0 | 130 | 1029.041 | 1036.061 | 2.652 |
| Reverse | 1 | 0 | 130 | 1000.876 | 1004.091 | 0.420 |

The fresh client was number 161. The long interval was in a partial
POST client's connect call. A startup pause alone did not avoid it.
The position fits a finite accept queue. There is no packet or accept
trace to establish queue depth, TCP retransmission or the cause of
the original two waits. These intervals include scheduling. The fixture
sets a two-second response timeout on the fresh GET. Its printed time
includes all setup. Keep the separate one-second admission test below.

## Should this replace the armed build?

No. [Forward](head-split.jsonl.gz) passed 4/12 split waits and
[reverse](head-split-reverse.jsonl.gz) passed 5/12. Both replays exit 1.
The prior build passed 14/24. The orders were run separately and CPU
variation is large. This is insufficient to attribute the difference
to buffer reuse. Each row covers four launches, using median process
CPU and median peak server RSS. Times are ms.

| Order | Watches | Passes | Worst wait | Server CPU | Client CPU | Peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 1 | 1037.375 | 42.461 | 79.591 | 2704 |
| Forward | 2 | 2 | 1062.345 | 34.126 | 77.985 | 2816 |
| Forward | 4 | 1 | 1005.979 | 36.778 | 64.516 | 3104 |
| Reverse | 4 | 1 | 1129.990 | 68.065 | 125.689 | 3122 |
| Reverse | 2 | 2 | 1141.909 | 85.812 | 189.163 | 2836 |
| Reverse | 1 | 2 | 1137.206 | 56.860 | 118.732 | 2704 |

Eight misses were untraced. In six of seven traced misses, the final
attempt was already late on every connection. The first [unrecoverable
rounds](cutoff.md) were 32, 33, 38, 13, 30 and 18. In the remaining
four-watch miss the earliest sender started at 998.467 ms. A different
client verified a closing response at 999.154 ms. It read EOF, closed,
then reconnected by 1000.049 ms. The waiter verified at 1000.826 ms.
The trace brackets EOF across the deadline. It cannot put the delay
on either endpoint. [The teardown control](eighth.md) shows why that
distinction matters.

## What did reuse change?

The [generator](head_spare.py) passes a second independent buffer to
the request loop. Snapshot the same receive bytes before the same
parser call. All five park paths call `keep_request`. It truncates
the backup to the parsed head, copies or moves it, then appends the
latest bytes. After service, clear or drop even on error. Across
eight workers the added retained capacity between visits is at most
4 KiB. This excludes parked bytes, active requests, allocator overhead,
cleanup and the existing reply spare. Standalone sessions keep their
own buffers.

In [native checks](test_head_spare.py), 40 small snapshots increased
capacity 40 times without reuse and once with reuse. This counts
capacity growth in the fixture. The extra copy on a small park can
cost more. No allocator or speed claim. Initially a deliberate error
retaining 513 bytes escaped the park tests because the large buffer
had already moved. The ordinary return test now catches it. All four
native faults failed. The fixture uses the generated functions with
a minimal visit containing just the saved bytes.

[Lean](HeadSpare.lean) checks head and unread-tail reconstruction
given the parser boundary, proves a per-worker sum bound and supplies
15 cases. [TLC](HeadSpare.tla) explored 264 states with two workers,
one park and an unrelated client. Nine faults failed, including stale
body bytes, duplicate handling and dirty storage on error. Assume an
empty visit at copy time, a correct parser and body cursor and exclusive
transfer. No repeated park or scheduler guarantee. [Vigil](../../../../spec/vigil/refill_news.vigil)
model checked two 30-state cases and rejected three mutants. No build
marks were judged.

The [upload checks](head_upload.py) use the same eight workers and
512 slots with one, two and four watches. Per width they checked 160
partial bodies, 14 large uploads and 48 additional splits of fixed
and chunked requests with successors. Padding targets wire lengths
511, 512 and 513 plus an unpadded control. Actual buffer capacity
can differ. [All 48 slow readers](head-replaced.jsonl) kept their
original value through three replacements. [Full](head-full.jsonl)
and [uneven](head-skew.jsonl) passed 20/20 with 512 reuses each.
[First idle](head-first-idle.jsonl), [six public and handover checks](head-gates.txt),
84 ordered pairs, three EOF checks and 384 interleaved replies passed.
These tests cannot count internal park events.

## Repeat

Use the [native setup](natural_vacancy.md#repeat), an exclusive timing
lock and a fresh directory. Both native builds passed check and lint
with existing advice. Reviewer rattle_watches rebuilt the example
byte-for-byte and ran both reverse captures. The reverse upload
wrapper exited 1 after successful capture and checksum output.
The six recorded rows replayed successfully. Keep separate output
paths and add `--reverse` to both capture and replay for the other
orders of the last two commands. Replay those without binary inputs.

```bash
m=bench.blood.current_refill.global_watch
pin=18790dfd991c725a68a71a044bd87f5d5f06d9bd43271cd43c5a78b9272ff270
python -B -m "$m.head_spare" "$out/example" --example
python -B -m "$m.head_spare" "$out/store"
python -B -m unittest "$m.test_head_spare" "$m.test_head_spare_model" "$m.test_eighth" \
    "$m.test_held_prefix" "$m.test_cutoff" "$m.test_close_paths"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/example" --head-spare
taskset -c 0,1 python -B -m "$m.vacancy_gate" --head-spare --binary "$out/example"
taskset -c 0,1 python -B -m "$m.head_upload" "$out/example"
taskset -c 0,1 python -B -m "$m.reply_replaced" "$out/store" --head-spare
taskset -c 0,1 python -B -m "$m.upload_clock" "$out/clock.jsonl" --capture "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --head-spare --binary "$out/example" --split "$out/split.jsonl.gz"
```
