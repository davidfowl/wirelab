# How much of the admission budget goes to reading repeated headers?

In [the last two builds](parent_watch.md), 12 of 13 traced split
misses reached the deadline before any client attempted its final
suffix. On each incumbent path, 39 mandatory 30 ms pauses less
roughly 200 ms of lead leave roughly 30 ms for 39 exchanges, client
wake delays and the final handover. Measure the client's share
before trying another listener change.

Keep the original #303 test in every group. Local requirement for
this diagnostic under RFC 9112 §§6.3, 9.3.2 and 9.6. Verify every
one of the 328 ordered incumbent replies and the waiter, including
status, body, framing, announced closure, EOF and reconnection.
Grade from connect attempt through verified waiter response strictly
below one second. No retry, subtraction from the grade or promotion
based on diagnostic results.

Test three client modes. First run the unmodified split client.
Then time the conversion of complete header lines to fields on
each response. Finally repeat that measurement while reusing one
parse per client thread only on byte-identical consecutive field
blocks. Include every line in order, case, duplicates and terminator.
Leave socket reads and line limits alone. Do not share mutable
messages between threads or write to them. After the measured window
parse all blocks again and check the result and cache decisions.
Expect less client CPU on reuse. Keep all deadline misses whether
or not the expected savings appear.

Use one, two and four watches of the same armed Blood example and
the three [eight-slot builds](eighth.md) from 2f56e30b. Keep two
CPUs shared by client and server. Run one launch per combination,
then repeat independently in reverse. No throughput ranking.

## What changed the outcome?

All 11,844 replies passed the wire checks. In both [forward](header-memo.jsonl.gz)
and [independent reverse](header-memo-reverse.jsonl.gz) order, three
of six plain waits and three of six timed waits passed. Five of six
passed with reuse in each order. The misses moved from C# to Blood.
Blood took 996.183 ms plain and 1002.177 ms with reuse in reverse.
Keep the original verdicts. The experiment does not qualify a server.

Medians across 12 launches per mode, in ms. Client process CPU
covers the full busy call. Conversion CPU sums per-thread time over
329 replies. On the first client to attempt a final suffix, excess
sleep and time from send completion through verified reply sum over
the previous 39 rounds. Final attempt is relative to waiter start.
Tail runs from that attempt to waiter verification. Medians do not add.

| Client | Client CPU | Conversion CPU | Excess sleep | Reply time | Final attempt | Tail |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Plain | 55.328 | unmeasured | 10.413 | 14.028 | 996.799 | 1.542 |
| Timed | 64.345 | 20.300 | 11.344 | 12.445 | 997.103 | 1.327 |
| Reuse | 41.202 | 1.763 | 9.026 | 8.886 | 988.548 | 1.428 |

For each server, entries give plain / timed / reuse in that order.
Two launches per cell. Server process CPU covers the busy call,
peak RSS includes startup. These small samples include scheduling
noise and runtime warmup. They cannot rank the servers.

| Server | Timely out of two | Median server CPU ms | Median peak KiB |
| --- | --- | --- | --- |
| Blood | 1 / 1 / 1 | 28.13 / 24.03 / 30.82 | 2708 / 2672 / 2698 |
| Native Rattle | 0 / 1 / 2 | 30.62 / 20.79 / 19.73 | 1514 / 1482 / 1514 |
| .NET 11 | 0 / 0 / 1 | 228.47 / 261.91 / 285.24 | 39264 / 39466 / 39330 |
| Armed, one watch | 2 / 1 / 2 | 18.16 / 37.34 / 14.98 | 2688 / 2688 / 2674 |
| Armed, two | 2 / 1 / 2 | 22.45 / 28.60 / 16.32 | 2820 / 2822 / 2772 |
| Armed, four | 1 / 2 / 2 | 25.60 / 24.26 / 25.72 | 3094 / 3094 / 3090 |

Why can't we subtract 20 ms from the deadline? The eight clients
run concurrently. For each one, subtract all 39 conversion **wall**
intervals from its final attempt, then take the earliest adjusted
attempt. In seven of eight instrumented misses that is still too late.
Holding every other duration and the lead fixed is a strong assumption.
Different client work can also change wakeups and scheduling.

Conversely, crediting the *entire* rest of every preceding exchange
would move at least one attempt before the deadline in all 24
instrumented launches. That includes network and client work, and
the waiter must still finish. This gives no estimate of achievable
server savings. [Lean](HeaderMemo.lean) proves the fixed-path bound
assuming admission must follow some owner's attempt. Its executable
checks both calculations against all eight paths per launch.

## What the checks cover

[Reader](header_memo.py) wraps CPython 3.12.14's private
`http.client._parse_header_lines` only inside this diagnostic.
The read-only client hit 3,700 times in 3,948 opportunities.
Key construction and logging count toward process CPU outside the
conversion timer. After timing, the client compared all 7,896
instrumented results with fresh parses. Replay checks raw blocks,
decisions, port and timing associations. It relies on the live
body and field checks. Python messages are mutable. Never generalize
this reuse to arbitrary callers.

[Tests](test_header_memo.py) reject changed bodies even on hits,
bad lengths, changed status, an extra framing field, overlong lines,
mutated fields and inconsistent records. [TLC](HeaderMemo.tla)
explored 169 states for two four-response threads and detected six
changes covering replacement, identity, thread ownership, mutation
and skipped verification. [Vigil](../../../../spec/vigil/refill_news.vigil)
model checked three replies, with controls for a missed body check
and a false hit at equal length. These models assume deterministic
parsing. Neither verifies sockets, Python or timing. No Vigil judge
connection is claimed.

## Repeat

Use the [same pinned builds](eighth.md#repeat), including the C#
eight-slot example and the native Rattle verdict. The reverse run
by `rattle_watches` used an independent export and the same binaries.
Both runs used eebe9769 plus the diagnostic. Subsequent validation
adds explicit affinity, deadline and record checks.

```bash
m=bench.blood.current_refill.global_watch
taskset -c 0,1 python -B -m "$m.header_memo" "$out/fields.jsonl.gz" --capture "${apps[@]}"
taskset -c 0,1 python -B -m "$m.header_memo" "$out/fields-reverse.jsonl.gz" --reverse --capture "${apps[@]}"
python -B -m unittest "$m.test_header_memo" "$m.test_header_memo_model"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
```

Omit `--capture` and its arguments for replay. Both recorded orders
return 1 for real deadline misses. The tests require those failures.
