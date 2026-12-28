# Can the existing return lock consume a head-read report?

In the quick event group experiment one table lock covers up to 16
notifications, but the worker still takes one lock before each head
read. Test a disposable Blood store with no pre-read clearing during
`await_head`. Leave the report for the existing locked return instead.
A report while a worker owns the connection must cause another turn or
be consumed by a later read. A stale bit may cost another queue turn.
Any report after seating still dispatches from the table. Preserve the
last read through WouldBlock, head and body deadlines, the upload path,
write-space checks and RFC 9112 §9.3.2 reply order.

Start from the four-watch 16-event build, including its one- and
two-watch controls. Keep the same limits, all [active gates](SCALE.md),
ordered, interleaved, full and uneven admission checks. Include a direct
comparison to the same 16-event build with pre-read clearing under both
concentrated and spread demand. No live listener change.

## Outcome

Keep the existing worker path. Both [forward](return-scale.jsonl)
and [independent reverse](return-scale-reverse.jsonl) orders failed
the comparison. With 100 clients, four watches won two of three
forward pairs against Hyper but lost the standalone median. In reverse
the median won but only one pair did. At 1,000, four watches won no
forward pairs and two in reverse. Higher throughput at one size or in
one order does not satisfy the gate. All 792,000 timed replies passed.

| Four shared CPUs | GET/s forward / reverse | Server µs/GET | Dispatch p99 ms | Exchange p99 ms | End PSS KiB |
|---|---:|---:|---:|---:|---:|
| Return 100 | 110,049 / 147,916 | 10.11 / 9.12 | 1.06 / 0.64 | 0.95 / 0.70 | 2,897 / 2,832 |
| Hyper 100 | 115,664 / 122,998 | 10.16 / 10.15 | 1.00 / 0.57 | 1.16 / 1.76 | 2,664 / 2,531 |
| Return 1,000 | 114,712 / 126,955 | 10.99 / 10.30 | 9.79 / 9.53 | 9.48 / 8.45 | 4,519 / 4,240 |
| Hyper 1,000 | 136,114 / 115,792 | 10.49 / 11.96 | 7.70 / 9.14 | 9.79 / 13.02 | 15,612 / 15,139 |

[Concentrated and spread](return-hot.jsonl) and the [opposite order](return-hot-reverse.jsonl)
used the same [five-arm comparison](return_news_trial.py) in both
directions. Four watches with two workers each, 1,024 slots total
and a 128 MiB request budget. The driver kept 1,000 sockets open
and used the same 100 for twenty waves. 100,000 timed replies and
50,000 subsequent reuses passed. Each order rotates each build and
demand pattern through all five positions. End PSS was about 3.1 MiB
on Blood and 11.7 MiB on Hyper.

| Demand | GET/s forward / reverse | Server µs/GET | Dispatch p99 ms | Exchange p99 ms | Wins over batch | Wins over Hyper |
|---|---:|---:|---:|---:|---:|---:|
| Concentrated | 73,949 / 71,685 | 9.34 / 11.03 | 1.37 / 1.61 | 1.78 / 1.60 | 5/10 | 1/10 |
| Spread | 120,393 / 112,573 | 10.46 / 10.08 | 1.06 / 0.92 | 1.33 / 1.48 | 4/10 | 4/10 |
| Hyper | 145,044 / 122,888 | 8.50 / 9.05 | 0.77 / 0.86 | 1.28 / 1.38 | — | — |

With concentrated demand the return build used only 0.824 / 0.791
server cores. Saving a table acquisition does not distribute the work.
The [full](return-full.jsonl) and [skew](return-skew.jsonl) checks
passed all 20 cases, including exact retirements and reuses.
All 84 ordered pairs, three half-closes and 384 interleaved replies
passed. This is the store only. It does not qualify the public
admission deadline.

### What the checks cover

[The transform](return_news.py) removes the pre-read clear only in
`await_head`. The existing `call` and `put_back` still serialize on
the same table. [TLC](ReturnNews.tla) explored 154 states with three
arrivals on one socket, coalesced reports and assumed job delivery.
It rejects ignoring a seated socket, losing a pending report and
retaining a consumed report. A witness admits a stale turn even after
all bytes were consumed. [Lean](ReturnNews.lean) bounds such extra
turns by reports plus the initial bit. [The tests](test_return_news.py)
check actual placement and preservation of body reads.
[Vigil](../../../../vigil/models/refill_news.vigil) checks the single-report
race and two errors. These results do not prove fairness, channel
delivery, compiled equivalence or elapsed time.

Following the [two failed reverse snapshots](pair.md), the
[snapshot wrapper](snapshot.py) preserves the original verdict and
counts matching TCP states, unique established inodes and ports
from the same failed read. Record the phase and elapsed time since
launch, an upper bound on socket age. No retry or second read.
[Controls](test_snapshot.py) include 999 rows and an inode collision.
Neither complete comparison needed these diagnostics. They cannot
recover the reason for an older failure.

### Repeat

Use the pinned [driver modules](README.md#can-one-room-use-workers-from-the-whole-listener)
and [scale commands](SCALE.md) with the following candidate and digest.
Set `batch` to the original 16-event store. Add `--reverse` with
a new path for the opposite order. Both comparisons exit 1 for the
recorded builds. `scale_driver` independently rebuilt from c354b441
plus the generator and confirmed the digest.

```bash
m=bench.blood.current_refill.global_watch
pin=64447190734b5908d5eb72a4f62b846cc940ec9e55b45d7286288ba7a5885bca
candidate="$out/return"
python -B -m "$m.return_news" "$candidate"
for mode in full skew; do
  taskset -c 0,1 python -B -m "$m.$mode" "$out/$mode.jsonl" --sha256 "$pin" --capture "$candidate"
done
for mode in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$mode" "$candidate" --sha256 "$pin"
done
taskset -c 0-3 python -B -m "$m.return_news_trial" "$out/hot.jsonl" --capture "$batch" "$candidate" "$driver" "$hyper"
python -B -m unittest "$m.test_return_news" "$m.test_snapshot"
```
