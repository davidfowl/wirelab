# Does the narrower Rattle gate help with equal completed work?

## Expected behavior

In [§637](../paired_pages/) fewer workers first read bytes, yet
delivery and server CPU changed direction. The fastest mixed start
delivered over three times as many replies as the slowest. Hold
the completed work fixed on the three [§635 builds](../worker_accept/).
Keep the previous timed workload, its resets and its failures separate.

Follow RFC 9112 [§6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3),
[§7.1](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) and
[§9.3](https://www.rfc-editor.org/rfc/rfc9112#section-9.3). Check the
exact payload or upload result, consume each response before the
next request and require 102 replies for each of the 20 steady clients
with the replacement rule below. Keep the full 32 MiB credit challenge with eight large
uploads and eight refusals. Expect 2,048 completed replies per
period. Time cannot select which requests to drop.

Keep the same three cold periods, 10% quiet-growth ceiling from
period zero including the middle sample, peak at most startup plus
64 MiB, two-second small GET limit, body credit recovery, settlement
and stop check. Run both orders with the original inherited page
policy. Expect narrow to expose fewer readers. Require repeatable
progress and CPU as well as bounded memory before promotion. Use
the same native verdicts. No changes to shipping or the historical
harness.

## Correction before the second capture

The original 78bfb757 requirement for 102 replies on one connection
was wrong. Both attempts failed before the first period completed.
The server [caps each connection at 100](../../../../../src/rattle/src/phase.rs#L12)
and [announces the final response](../../../../../src/rattle/src/lib.rs#L1260).
Keep the first failures. Require each lane to retain one socket for
requests 1–100, observe the close header and EOF on reply 100, then
use exactly one fresh connection for 101 and 102. No other replacement
is acceptable. Include setup in any echo that opens a connection.
Preserve both counts, payloads and all resource and timing limits.

The [first](rejected-first.txt) and [reverse](rejected-review.txt)
preflight summaries retain the original error and exit status.
Neither recorded the exact failing reply or cause. The cap alone
makes the old requirement impossible. The corrected driver at
17a87928 checked the boundary on 360 connections in the runs below.

## What changed with equal work?

Both gates held the memory limits. Only the narrower gate beat the
shipping reply rate in both orders. Its CPU cost per reply went up
11% against shipping in the first order and down 18% in reverse.
The memory margin in reverse was only **6 KiB**. Keep #257 open.

Each row starts a fresh native listener and covers three periods
without warmup. Each period served 2,048 requests, refused eight
more as planned and restored all credit. There were no resets, cuts
or other errors. The [first](first/inherit/work/samples.csv) and
[independent reverse](review/inherit/work/samples.csv) runs used the
[§635 binaries](../worker_accept/hashes) built against 2164d601.
The shipping Rattle sources were unchanged through 3ce5ab5f.

| Order | Build | Quiet KiB in order | Highest KiB | Readers by period | Limits missed |
|---|---|---|---:|---|---|
| First | Shipping | 50,516 → 62,500 → 67,352 | 67,352 | 30 → 33 → 39 | Growth and peak |
| First | Port | 2,768 → 2,916 → 2,936 | 39,368 | 24 → 32 → 32 | None |
| First | Narrow | 2,676 → 2,764 → 2,676 | 40,180 | 25 → 27 → 27 | None |
| Reverse | Narrow | 2,580 → 2,688 → 2,832 | 34,824 | 22 → 23 → 24 | None |
| Reverse | Port | 2,728 → 2,616 → 2,676 | 39,564 | 26 → 28 → 29 | None |
| Reverse | Shipping | 47,864 → 63,516 → 72,744 | 72,744 | 27 → 42 → 42 | Growth and peak |

Readers count distinct non-leader tasks with positive cumulative
read bytes. Shipping exceeded its peak limit by 124 and 5,516 KiB.
The reverse narrow ceiling was 2,838 KiB for quiet growth. Changing
the last quiet reading in memory to 2,836 still passed. At 2,840 the
replay rejected the unchanged zero miss count. Keep the earlier
[narrow miss](../worker_accept/) and the [timed results](../paired_pages/).

| Order | Build | Replies/s | Server µs/reply | Driver CPU / runnable wait ms | Worst GET p99 / max ms |
|---|---|---:|---:|---:|---:|
| First | Shipping | 2,287 | 502.8 | 1,882 / 391 | 65.41 / 203.44 |
| First | Port | 1,987 | 714.9 | 2,137 / 718 | 99.59 / 264.18 |
| First | Narrow | 2,681 | 556.2 | 1,562 / 455 | 59.56 / 76.85 |
| Reverse | Narrow | 2,307 | 538.7 | 1,966 / 441 | 53.59 / 126.28 |
| Reverse | Port | 2,137 | 656.1 | 1,887 / 652 | 53.14 / 91.63 |
| Reverse | Shipping | 2,185 | 655.8 | 1,832 / 701 | 56.78 / 152.04 |

Divide 6,144 by summed active seconds for rate. Divide summed
active server CPU by 6,144 for cost. Replay also prints whole
process CPU per reply, which includes startup and settlement.
Driver times are thread totals over active windows. Take the worst
period p99 for small echoes and the slowest echo separately.

Only port versus narrow isolates the worker eligibility change.
Narrow used 22% and 18% less active server CPU than port. Its
slowest echo in reverse took 35 ms longer. Both experimental
builds also change staging and worker return relative to shipping.
Separate those costs before adopting either. Two orders on a
shared host cannot establish a general performance advantage.

## What does a period contain?

Start with the [full ledger](../../retention/fixed.py). All eight
4 MiB uploads receive 100 Continue and hold 32 MiB of credit.
Check zero credit and eight empty 503s followed by EOF. Finish
the eight bodies while 20 clients each issue a short echo and a
1,000,000-byte download. The first echo includes connect time.
Each client waits for **all eight** upload results before continuing
on its original connection.

Each client now runs five cycles of twenty requests, rotating the
order by connection index. A cycle contains 14 echoes, three downloads
(0, 16,385 and 1,000,000 bytes) and three uploads (1, 65,536 and
300,000 bytes). Each lane alternates fixed and chunked framing
between cycles. A semaphore admits at most four of these later
uploads at once on the client. This does not limit outstanding server
reservations. An unexpected refusal fails. Expect exactly 50 of each size per framing.
The [driver](capture.py) verifies every echo, byte response and
upload length and checksum. Refusals and the credit probes are
outside the 2,048 successes. The 15 s watchdog cannot end a
successful period early.

The [test](test_mix.py) runs the actual request writer against a
counting sink with simulated responses. Changing framing by client
alone kept the same totals yet stopped each connection switching
between framings. A cycle check detects that substitution. Replacing
a socket or shifting one reply between clients also fails. A fake
2.1 s connect shows up in the first of each client's 71 echo timings.
These controls cover the driver. Only the native runs test a listener.

## How much do the counters prove?

The [independent calculation](replay.py) starts with 33,557,133
request bytes for the original fixed period. Add 51,016 for the
extra echoes, 11,200 for the extra downloads and 36,582,100 for
the later POSTs, including framing. That gives 70,201,449. The
listener's non-leader task counters also include a 52-byte settle
request and 50 bytes per quiet credit query. Subtract one 50-byte
readiness query from the first period only.

[Polls.lean](Polls.lean) bounds the remaining poll count. The
[first query is unconditional](../../../run.py). Before another
query can be authorized, the loop must have slept at least 300 ms
again and the five-second cutoff must still allow it. Thus at most
17 queries fit. Assume monotonic time, the minimum sleep, one
successful startup query and no other bytes charged to these tasks.
The final reply can come later. Two plans differing by more than
800 bytes cannot explain the same count by varying the number of
polls alone. A 50-byte difference can. Neither order nor body
contents follow from the aggregate. Replay runs the earlier Lean
credit and growth checks as well as the new bound on actual counts.

The [worker models](../worker_accept/CHECKS.md) address registration,
waking and stop under their stated fairness assumptions. They do not
model the driver's semaphore, the arrival schedule, memory residency
or wall-clock service. The [existing timing and sampler checks](../paired_pages/)
still apply. Per-client ordering and work are fixed, but interleaving,
worker assignment and time waiting for CPU can vary. A short memory
spike can fall between scans. No runtime policy was changed.

## Reproduction

Use Linux x64, Python 3.12, Lean 4.19 and the pinned TLC jar.
Follow [§635](../worker_accept/CHECKS.md#reproduction) for the
native directory and the TLC_JAR setting. From the repository root
with the environment loaded, replay the checked-in samples first.

```sh
p=bench.soak.rattle.worker_recovery
m=$p.equal_mix
python -B -m unittest "$m.test_mix" "$p.paired_pages.test_pairs" \
    "$p.worker_accept.test_gate" "$p.worker_accept.test_replay" bench.blood.next_turn.test_replay
python -B -m "$p.worker_accept.model"
python -B -m "$p.active_return.model"
python -B -m "$m.replay"  # exit 1, two shipping starts missed
```

For new measurements set n to the directory with all three binaries,
verdicts and launcher. Use a fresh output directory. Run serially.
This host denied network namespaces, so both runs used the shared
timing lock and exclusive loopback access as in §635.

```sh
out=$(mktemp -d)
python tools/netns.py taskset -c 2-4 python -B -m "$m.capture" "$n" "$out/first"
python tools/netns.py taskset -c 2-4 python -B -m "$m.capture" "$n" "$out/review" --reverse
python -B -m "$m.replay" "$out"
```
