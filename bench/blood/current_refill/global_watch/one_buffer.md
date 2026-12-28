# Does one contiguous reply need two slices?

Local #303 experiment on the [registered listener](armed_pressure.md).
RFC 9112 §§6.3 and 9.3.2 require complete, ordered responses. For a
reply already in one owned byte buffer, submit its unsent suffix to
Net.send_from. Each successful call must advance by exactly the count
it returns. A blocked call must not advance it. The empty suffix needs
no call. Keep the existing deadline, first retry, waiting, ownership,
output accounting and close behavior. Preserve the two-slice operation
on every other path. Never coalesce a body to force this path.

Check the actual Linux sends on a separate fixed sequence of checked
replies. Expect fewer vectored writes if the encoder already fits the
body into the head buffer. Check short and blocked writes, ordered
responses, announced close, crowded and fixed-count reuse, all public
deadlines and full and uneven admission. The eight clients still owe
39 pauses before their final suffix. Keep the original strict
one-second deadline and compare earlier exchange and scheduling time
separately at one, two and four watches, eight slots and eight workers.
Keep every miss. This is a bounded correctness experiment.

## Drop the specialization

The existing Blood transport already made a single send in the
measured case. Switching APIs did not eliminate a syscall. There is
no evidence here to justify maintaining a second delivery loop.

[Linux counts](one-buffer-calls.jsonl) on x86-64 with Blood 0.0.19.
The [control](one-buffer-control.jsonl) passes the same bytes in
two nonempty slices, separating the last byte. It changes only the
specialized call, so it also checks that the workload reaches that
branch. Each process handles one loopback connection on one watch.

| Path | Verified replies | sendto | sendmsg | writev |
| --- | ---: | ---: | ---: | ---: |
| Existing two slices, second empty | 41 | 41 | 0 | 0 |
| Single buffer | 41 | 41 | 0 | 0 |
| Two nonempty slices | 41 | 0 | 41 | 0 |

The [counter](buffer_calls.py) runs the server under strace separately
from timed checks. The client sends an initial GET and the G of the
next, then 39 suffixes each followed by G, then the final suffix with
Connection close. It verifies status, framing, body, persistence and
closing EOF. The snapshot expects one successful send per response.
A legitimate short write can change that count. These observations
cannot resolve CPU cost inside the library or tell us how writes on
a different transport behave.

Reviewer rattle_watches found the same distinction in the installed
Blood standard library. The x86-64 send_vectored2_flags path can use a
single send for an empty slice. The stripped binary alone cannot
identify the library archive. The counts and control above come from
the actual pinned executables.

## Reliability and timing

All [public and handover checks](one-buffer-gates.txt) passed. The
quiet second waiter took at most 964.1 ms. The six [reuse checks](one-buffer-reuse.jsonl)
verified 8,020 replies and 1,550 announced closes with no lost GET,
unexpected EOF or cut batch. At 512 total slots [12 full](one-buffer-full.jsonl)
and [eight uneven](one-buffer-skew.jsonl) checks passed, with 512
subsequent replies per case. The slowest of 65 arrivals took 358.863 ms.
The store also checked 84 ordered pairs, three closing EOFs and 384
interleaved replies across the three watch counts.

The split deadline passed only [6/12](one-buffer-split.jsonl.gz)
and [2/12 in reverse](one-buffer-split-reverse.jsonl.gz). Reviewer
rattle_watches reproduced the example digest using a fresh export
and build database on the same host. Both programs share CPUs 0 and
1. Each row covers two traced and two ordinary launches. Process CPU
and server peak RSS are medians. Wait is the maximum through client
verification. The last column is a deadline result, including all
sleeps. Even the client CPU changed substantially between orders.

| Order | Watches | Passes | Server CPU ms | Client CPU ms | Peak KiB | Max wait ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 1 | 2/4 | 38.41 | 65.44 | 2702 | 1074.759 |
| First | 2 | 2/4 | 40.21 | 66.44 | 2870 | 1008.620 |
| First | 4 | 2/4 | 47.27 | 71.72 | 3180 | 1009.814 |
| Reverse | 4 | 1/4 | 149.89 | 309.21 | 3184 | 1400.143 |
| Reverse | 2 | 0/4 | 150.09 | 277.43 | 2876 | 1203.285 |
| Reverse | 1 | 1/4 | 111.65 | 211.86 | 2740 | 1117.894 |

Eight misses including the longest lack intermediate clocks. In the
eight traced misses the earliest final attempt was already late by
1.255–265.616 ms. Across the first 39 exchanges on those earliest
paths, excess sleep totaled 11.331–108.612 ms per path and send
completion to verification totaled 18.317–144.674 ms. These intervals
include scheduling. In three reverse misses the actual pauses alone
less each owner's lead exceeded one second on **all eight** paths.
Earlier server work can affect scheduling. These fixed observations
cannot predict a different run. The [cutoff check](cutoff.py) keeps
all 328 replies per trace, with Lean checking each missed round.

## Scope of the equivalence

The [generator](one_buffer.py) specializes two calls using the
encoded reply and one resuming a final refusal. A normal parked
reply can still have a separate body and tail when resumed and
keeps the generic call. [Source checks](test_one_buffer_model.py)
invert the three replacements on compiler inputs and compare the
entire result-handling loop. Five deliberate edits are rejected.

[Lean](OneBuffer.lean) proves equality of offered suffixes and the
ordered prefix and remainder after any finite valid sequence of
accepted lengths. It assumes a fixed buffer, exact arithmetic, an
initial offset in bounds and no write longer than the offered
suffix. Zero in the model is a blocked operation. The actual writer
treats a successful zero-byte result as an error.

The [native script](test_one_buffer_native.py) from blood_hot
compares both loops on short writes, two parks and resumptions,
credit refusal, the 65,536-byte rate boundary, exact expiry and
zero progress. Ten deliberate changes fail at the intended checks.
The first fixture had an incorrect mock borrow, corrected before
testing. The script supplies the clock, readiness and send results.
It excludes cancellation, eviction and concurrent writers.

No new waiting or ownership policy. The existing [TLC model](ReplySpare.tla)
covers a parked writer with three bytes sent and another guest using
the worker. It rejects aliasing, dirty reuse and resetting the offset.
[Vigil](../../../../spec/vigil/refill_news.vigil) checks that the
previous writer retains its response and catches lending unsent
bytes. These are bounded models. Neither certifies timing or the
kernel's choice of write size. No live listener change or qualification.

## Repeat

Use the [registered setup](armed_pressure.md#repeat), a fresh output
directory and the timing lock. Reverse the split check on a second
build with a new output path and `--reverse`. Both saved split
replays return 1. Omit capture options and binary paths for replays.

```bash
m=bench.blood.current_refill.global_watch
pin=37b9ed648606a8aa55e464da327de54b6d1b07cf80d772f0f52fcbfc49110fcd
python -B -m "$m.armed_pressure" "$out/base"
python -B -m "$m.one_buffer" "$out/example"
python -B -m "$m.one_buffer" "$out/store" --store
python -B -m "$m.one_buffer" "$out/control" --control
taskset -c 0,1 python -B -m "$m.buffer_calls" "$out/calls.jsonl" --capture "$out/base" "$out/example"
taskset -c 0,1 python -B -m "$m.buffer_calls" "$out/control.jsonl" --control --capture "$out/control"
taskset -c 0,1 python -B -m "$m.armed_reuse" "$out/reuse.jsonl" --policy single --capture "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --one-buffer --binary "$out/example"
for mode in full skew; do
  taskset -c 0,1 python -B -m "$m.$mode" "$out/$mode.jsonl" --sha256 "$pin" --capture "$out/store"
done
for mode in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$mode" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.vacancy_gate" --one-buffer --binary "$out/example" --split "$out/split.jsonl.gz"
"$VIGIL" check spec/vigil/refill_news.vigil
python -B -m unittest "$m.test_one_buffer" "$m.test_one_buffer_model" "$m.test_one_buffer_native" "$m.test_armed_reuse" "$m.test_pressure_pair" "$m.test_reply_spare.ReplySpare.test_orders"
```
