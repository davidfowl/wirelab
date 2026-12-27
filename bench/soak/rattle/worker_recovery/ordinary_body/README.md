# Can Rattle keep its ordinary body path and still return worker memory?

## Expected behavior

Local #257 policy. Test whether the narrower worker gate and guarded
500 ms idle cleanup suffice without the upload allocation and handoff
changes in [§635](../worker_accept/). Compare the unchanged shipping
binary, that earlier narrow build and a new ordinary-body build.
Keep all 64 workers available to blocking handlers. No barrier or
forced cleanup in the measured server.

Apply RFC 9112 §§6.3, 7.1 and 9.3 to [equal work](../equal_mix/).
Require all 2,048 replies per period, the eight refusals on exhausted
credit, checked payloads, ordered reuse and the announced close and
EOF on reply 100 before reconnecting. Also run the earlier fixed,
tiny, partial and mixed workloads on the new build. Keep cold starts,
10% quiet growth including the middle sample, peak at most startup
plus 64 MiB, the two-second small GET limit, per-client progress,
settlement and stop. Compare both orders and measure driver scheduling
separately from server CPU and delivery. No promotion on a memory
win alone. No shipping changes.

## What did we learn?

**Keeping the shipping upload path saved CPU on equal work but
did not keep memory bounded.** Against narrow, ordinary spent
12% and 19% less active server CPU per reply. It delivered 19%
fewer replies/s in the first order and 37% more in reverse.
The first order also put the driver in the runnable queue for
3.19 s on ordinary versus 1.29 s on narrow. Waiting for CPU can
change delivery even when the client has exactly the same work.

Both experiments missed two starts out of ten. They missed
different workloads. Ordinary missed once during equal work and
once during timed mixed traffic. Narrow missed the fixed and
partial starts in the first order. Keep all six misses including
the two shipping starts. The earlier [§640](../equal_mix/) result
with narrow inside both limits did not cover these other workloads.

### Equal work

[First](first/equal/inherit/work/samples.csv) and [independent
reverse](review/equal/inherit/work/samples.csv) at daab1e47.
Each fresh listener completed 6,144 checked replies in three
periods. Each restored the full 32 MiB credit after eight planned
refusals per period. No resets, cuts or errors.

| Order | Build | Quiet KiB | Growth excess KiB | High KiB | Replies/s | Server µs/reply | Driver CPU / queued ms | Worst GET p99 / max ms |
|---|---|---|---:|---:|---:|---:|---:|---:|
| First | Shipping | 53,020 → 68,960 → 75,976 | 17,654 | 75,976 | 1,072 | 966 | 3,877 / 1,145 | 228 / 650 |
| First | Narrow | 2,724 → 2,756 → 2,820 | 0 | 35,564 | 1,199 | 817 | 3,228 / 1,292 | 118 / 532 |
| First | Ordinary | 3,032 → 3,600 → 3,660 | 325 | 43,452 | 976 | 721 | 2,657 / 3,189 | 74 / 529 |
| Reverse | Ordinary | 3,120 → 3,336 → 2,972 | 0 | 45,588 | 2,088 | 552 | 1,813 / 798 | 43 / 477 |
| Reverse | Narrow | 2,752 → 2,984 → 2,732 | 0 | 38,864 | 1,525 | 685 | 2,603 / 894 | 67 / 516 |
| Reverse | Shipping | 47,756 → 61,824 → 64,744 | 12,213 | 64,744 | 1,477 | 661 | 2,900 / 812 | 108 / 382 |

Shipping also passed its 67,224 KiB peak limit in reverse and
exceeded 67,228 KiB by 8,748 KiB in the first order. All active
rates and CPU costs divide sums over the same periods. Driver
times are for its main thread. The p99 is the worst period p99.
Maximum gaps between samples reached 542 ms. This shared host
cannot give stable absolute performance numbers.

### Earlier cold workloads

[First](first/cold/inherit/work/samples.csv) and
[reverse](review/cold/inherit/work/samples.csv). For each of
fixed, tiny and partial, each start completed 144 checked replies.
First fixed narrow grew from 2,304 to 2,756 KiB, exceeding the
limit by 222 KiB. First partial narrow grew from 2,060 to 2,512
KiB, exceeding it by 246 KiB. All tiny starts passed.

| Timed mixed | Build | Quiet KiB | Served | Cuts / resets | Replies/s | Server µs/reply | Driver CPU / queued ms | GET p99 / max ms |
|---|---|---|---:|---:|---:|---:|---:|---:|
| First | Narrow | 4,004 → 4,252 | 6,437 | 58 / 750 | 484 | 1,864 | 4,880 / 5,390 | 240 / 484 |
| First | Ordinary | 4,872 → 4,752 | 4,040 | 60 / 546 | 319 | 2,136 | 3,025 / 6,997 | 301 / 502 |
| Reverse | Ordinary | 4,968 → 5,568 | 12,350 | 60 / 1,158 | 968 | 1,246 | 6,569 / 3,409 | 150 / 536 |
| Reverse | Narrow | 4,328 → 4,236 | 7,326 | 60 / 925 | 567 | 2,274 | 5,567 / 4,081 | 254 / 295 |

The [reverse ordinary sample](review/cold/inherit/quiet.jsonl)
exceeded quiet growth by 104 KiB with 63 cumulative readers at
both cuts and zero resident anonymous huge pages. Thus even on
the shipping body path a new reader and a huge page are each
unnecessary for a miss. This does not identify which allocations
survived. Timed windows deliberately include cuts and resets and
can complete different amounts of work. Keep those results
separate from equal work.

## What changed?

| Build | Worker policy | Upload path |
|---|---|---|
| Shipping | Shipping | Shipping |
| Narrow | Narrow eligibility and guarded idle cleanup | Staged |
| Ordinary | Same as narrow | Shipping |

[Source check](source.py) starts from 9cecc429. Its Rattle tree and
build auditor match 2164d601. Applying the [idle timer](../idle_return/idle.patch),
[last waiter guard](../keep_one/guard.patch), [gate](../worker_accept/port.patch),
[prefix](../worker_accept/prefix.patch) and [selection](../worker_accept/narrow.patch)
leaves the entire upload implementation at shipping. The only library
edits are the worker loop and its options. The worker module and soak
adapter are byte-identical to narrow. The [held adapter](../activation/hold.patch)
adds a separate blocking route for the availability checks. Replacing
the measured adapter with the held one or editing the body source
fails the [scope test](test_body.py).

Comparing ordinary to narrow isolates the **combination** of decoded
reservation, staged allocation, promotion on handoff and resumed
reads. Comparing ordinary to shipping combines worker eligibility
and guarded cleanup. Neither pair isolates just one allocation or
one wake. No change to runtime page policy. Every binary is checked
against its native verdict and [hash](hashes). The controls use
separate processes from the measured listeners.

## What can the controls establish?

* The [worker model and Lean proof](../worker_accept/CHECKS.md)
  still apply to the same worker loop. On this run TLC visited 3,128
  distinct states with three workers, 1,605 with a held wave. The
  separate [guard model](../idle_return/model/) still admits a
  skipped cleanup. Keeping one waiter counted does not guarantee
  the next arrival will meet a deadline. The separate handover
  model still admits a new accept during an old return.
* [Checks](controls.py) compare the four observed poll counts to
  Lean and check timeout, reentry, quiet stop and the credit ledger.
  The wait checker calls the guarded policy `handoff`. The pause
  checker calls the ordinary body policy `shipping`. Both require
  the ordinary candidate digest. A timeout can lose the atomic
  claim to return pages. A call to the allocator need not reduce RSS.
* [Replay](replay.py) validates each order against its original
  driver and sampler. Recompute both growth comparisons against
  the first quiet sample. Apply the Lean [poll bound](../equal_mix/Polls.lean)
  to every fixed-count period. This assumes a monotone clock, the
  minimum sleep, one readiness query and no unrelated input.
  A matching byte total cannot prove request order. The timed
  mixed workload has no fixed byte total. Short peaks can fall
  between samples. Client scheduling, host contention and worker
  assignment can vary between runs.

### Why did the staged check fail?

The first control run aborted after [this wait trace](controls/waits.jsonl)
with `expected one full unmap`. We had reused the [shared stage
check](../shared_idle/waits.py), which requires exactly one 4,608 KiB
unmap. The ordinary allocation instead returned the [8 MiB seen before
staging](../keep_one/README.md). Keep the same captured waits. One
worker made no unmap on two expiries. With two workers the first
expiry was followed by the 8 MiB unmap and the next by none. Quiet
stop took 114 ms. Require a single 8 MiB release across the pair and
retain the one-second stop check. Changing only the recorded size
to 4,608 KiB swaps which check fails. Changing the call to advice
alone fails both. No threshold changed.

The remaining seven paused-body traces were captured separately
with the shipping body checker. All retained the expected charges,
resumed and completed. The [wake probe](controls/wake.jsonl) observed
2, 2, 3 and 4 pollers as predicted. Both orders filled all 64
handlers in two waves on reused connections. These are observed
schedules. The [existing lost-wake controls](../worker_accept/)
and the skip counterexample remain relevant.

## Does the shipping result survive #297?

The comparison above predates bd5c8d55. It cannot establish the
behavior of the new listener. Hold [equal work](../equal_mix/)
and its limits fixed for a separate comparison of the shipping
9cecc429 and bd5c8d55 sources. The latter also remembers socket
timeouts. The soak adapter does not call the store's shared
response API. Expect a return inside the same 10% and peak limits
without changing handler progress or the close boundary. Run
both orders. Keep these starts separate from the candidate results.
