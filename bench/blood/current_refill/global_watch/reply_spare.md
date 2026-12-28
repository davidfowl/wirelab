# Can a worker reuse the bytes that held the last reply?

For #303 on the [counted listener](occupancy.md), preserve the exact
ordered replies on every connection (RFC 9112 §§6.3 and 9.3.2).
A parked write still owns the bytes it has not sent. No worker may
clear them, retain a reference or reuse them for another response.

The existing writer reuses its output buffer across requests within
a visit. Give that buffer to the worker across visits, with a hard
limit of 512 bytes of retained capacity at each return. Drop anything
larger. Clear even on errors and keep the cleanup and hosted paths
independent. No cache of content, headers, dates or handler results.
Expect fewer capacity increases on repeated small responses. Extra
capacity can change whether the encoder coalesces head and body.
Test both ownership outcomes. Keep every admission gate unchanged.

## What the worker keeps

The [generator](reply_spare.py) gives each leaf of `room_workers`
an empty output buffer. It passes the same mutable buffer through
`visit_guest`, `serve_application` and `serve_exchanges`. On return,
including an I/O error, the worker either clears the length or drops
the allocation if capacity exceeds 512. Standalone and fixture calls
use a fresh buffer per session. Cleanup gets its own temporary buffer.

The original writer still moves the output into an `Unsent` on park
and leaves an empty buffer behind. Resuming that reply uses the saved
bytes and send offset. Header size, field limits, write timeouts and
the shared body budget are unchanged. Reusing more capacity can make
a body fit in the head buffer. That can change what is moved and how
many bytes the writer must charge if it parks. Equivalence of budget
pressure across all response shapes remains open.

This retains at most 4 KiB of spare payload capacity across eight
workers between visits. That limit excludes active writes, parked
replies, allocator overhead and client buffers. In the corresponding
[.NET 11 writer](https://github.com/davidfowl/wirelab/blob/7335df37/src/csharp/ResponseBuffer.cs#L10-L35),
the connection owns a pooled buffer. Its [reset](https://github.com/davidfowl/wirelab/blob/7335df37/src/csharp/ResponseBuffer.cs#L114-L126)
releases storage above the line limit. [Rattle](https://github.com/davidfowl/wirelab/blob/7335df37/src/rattle/src/lib.rs#L817-L901)
builds a fresh envelope. [A pending write](https://github.com/davidfowl/wirelab/blob/7335df37/src/rattle/src/lib.rs#L1673-L1692)
keeps the reply. See #390 for the separate Rattle experiment. These
are source comparisons.

## Did the buffer actually grow less often?

The [native package fixture](reply_spare.blood.in) alternates small
responses and HEAD through the original encoder. All 40 visits grew
a fresh buffer. With reuse, only the first visit grew it. The fixture
compares capacity before and after each encode. Neither internal
reallocations nor allocator calls on sockets are measured.

A 256-byte body took the separate path starting cold and the buffered
path at 512 bytes. Both carried the same Content-Length and payload.
A second case moved a partial response through the actual
`wait_to_send` and `take_waiting` paths and wrote different data
before resumption. The old response kept its bytes, deadline and
offset. No socket scheduling is modeled by those calls.

[Lean](ReplySpare.lean) bounds the sum of retained capacities and
generates 16 native transitions. The parked case assumes transfer
of the staging buffer. [Controls](test_reply_spare.py) catch retaining
513, dropping 512 and returning a nonempty buffer. [TLC](ReplySpare.tla)
explored five states with one parked writer and a second client.
Aliasing the old buffer, carrying a nonzero length and restarting
at offset zero each failed. [Vigil](../../../../spec/vigil/refill_news.vigil)
checked 41 states and rejected overwrite and excessive retention.
No marks from a running server were judged.

## Slow readers and admission

The [replacement check](reply_replaced.py) used the existing
[slow-reader test](../../../../tests/library/slow_replies.py) with the
new store. At each width, 16 slow readers received the original
6 MiB value and a second pipelined response despite three replacements
by another client. All [48 sequences](reply-replaced.jsonl) passed.
These results do not count park or reuse events. CPU covers the
replacement fixture after initial PUTs. Peak server RSS includes startup.

| Watches | Server CPU ms | Client CPU ms | Peak KiB |
| ---: | ---: | ---: | ---: |
| 1 | 764.366 | 790.655 | 120136 |
| 2 | 600.031 | 412.844 | 120124 |
| 4 | 798.740 | 739.899 | 120296 |

Native example and store check, lint with advice and builds passed.
All [12 full](reply-full.jsonl) and [eight uneven](reply-skew.jsonl)
checks passed, each with 512 reuses. So did 84 ordered pairs, three
EOF checks, 384 interleaved replies, [three first idle returns](reply-first-idle.jsonl)
and [all six public and handover checks](reply-gates.txt).

The [forward order](reply-split.jsonl.gz) missed two of 12 deadlines.
The first final suffix attempt came at 1017.600 and 1001.331 ms.
The waiter finished another 1.029 and 1.071 ms later respectively.
Measured sleep alone did not force either miss. Each row shows four
launches with median process CPU and median server peak RSS.

| Order | Watches | Passes | Worst wait ms | Server CPU ms | Client CPU ms | Peak KiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 1 | 3 | 1002.402 | 48.383 | 62.031 | 2702 |
| Forward | 2 | 3 | 1018.629 | 56.748 | 61.327 | 2832 |
| Forward | 4 | 4 | 997.810 | 76.016 | 57.269 | 3134 |
| Reverse | 1 | 3 | 1100.129 | 55.242 | 97.667 | 2702 |
| Reverse | 2 | 2 | 1095.678 | 89.695 | 95.480 | 2836 |
| Reverse | 4 | 2 | 1121.652 | 124.358 | 110.259 | 3134 |

An independent example rebuild of d8bb24be matched the pin and
passed all four tests. The initial extraction ran out of temporary
space before compilation. After clearing build caches the [reverse
order](reply-split-reverse.jsonl.gz) ran once. It missed five waits.
One was untraced. All four traced misses were late before the first
final attempt, at 1116.331, 1090.955, 1051.126 and 1102.488 ms.
The remaining intervals were 5.321, 4.723, 3.824 and 4.105 ms.
For the first, even the smallest observed sleep sum less that client's
head start was 1029.109 ms. No change to response encoding alone can
recover that wait with those sleep durations held fixed.

Both orders exit 1. The 17/24 total equals the prior experiment's
count on different schedules. No throughput or CPU improvement can
be inferred. Keep the change on the experiment branch.
[First missed round](cutoff.md) locates when all eight paths ran out
of time on each traced miss.

## Repeat

Use the [native setup](natural_vacancy.md#repeat) and fresh
destinations. Use the exclusive timing lock on loopback and preserve
both orders. For the independent capture add `--reverse` to the
split command. Run replays separately to keep their exit codes.

```bash
m=bench.blood.current_refill.global_watch
d=bench/blood/current_refill/global_watch
pin=0476e735e24da5d088a2f425a4ff857da34409a45031808f0db81597469b2fc6
python -B -m "$m.reply_spare" "$out/store"
python -B -m "$m.reply_spare" "$out/example" --example
python -B -m unittest "$m.test_reply_spare"
vigil/bin/vigil check spec/vigil/refill_news.vigil
vigil/bin/vigil mutants spec/vigil/refill_news.vigil
for task in full skew; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/$task.jsonl" --sha256 "$pin" --capture "$out/store"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$task" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.reply_replaced" "$out/store"
taskset -c 0,1 python -B -m "$m.first_idle" "$out/idle.jsonl" --capture "$out/example" --reply-spare
taskset -c 0,1 python -B -m "$m.vacancy_gate" --reply-spare --binary "$out/example"
taskset -c 0,1 python -B -m "$m.vacancy_gate" --reply-spare --binary "$out/example" --split "$out/split.jsonl.gz"
python -B -m "$m.vacancy_gate" --reply-spare --split "$d/reply-split.jsonl.gz"
python -B -m "$m.vacancy_gate" --reply-spare --split "$d/reply-split-reverse.jsonl.gz" --reverse
```
