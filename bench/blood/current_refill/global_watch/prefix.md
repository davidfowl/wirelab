# Can a worker reuse the read buffer after a partial head?

RFC 9112 §§9.3 and 9.3.2 require message boundaries and ordered
responses on a persistent connection. Our #303 policy protects a
started head from idle retirement. The original one-second waiter
limit still applies, including the time drivers spend asleep.

Keep the exact parked bytes and the existing deadline on the connection.
When the worker parks a partial head, first copy those bytes as usual.
Keep at most one cleared receive allocation of at most two I/O blocks
per worker. Let the next partial head on that worker use it only if
there is space for the entire prefix and a full read. Leave empty
heads, pending uploads and the read size alone. No shared free list.

Expect less allocation when split requests repeat. Check byte identity
across guests, the capacity boundary, reuse, handover, admission and
ordered replies. Require both split orders including untraced rows,
and retain misses even when a client attempts the last suffix late.

## The deadline still fails

On one, two and four watches the store passed [12 full](prefix-full.jsonl)
and [eight uneven](prefix-skew.jsonl) cases. Each kept 512 slots and
eight workers. The last of 65 arrivals took 326, 262 and 271 ms.
The same binary checked 84 ordered pairs and 384 replies across
interleaved partial requests of different lengths. The public build
passed [all six ordinary and handover checks](prefix-gates.txt).
The quiet owner's second waiter took 969, 965 and 966 ms respectively.

The [forward](prefix-split.jsonl.gz) and independently rebuilt
[reverse](prefix-split-reverse.jsonl.gz) split trials missed **13/24**.
Do not ship this change. Both runs used the same two CPUs for the
client and server. Each row pools two untraced and two traced
launches. CPU per wave and server high water RSS are medians.

| Order | Watches | Passes / 4 | Server CPU ms | Client CPU ms | Peak KiB |
|---|---:|---:|---:|---:|---:|
| Forward | 1 | 3 | 48.56 | 65.50 | 2748 |
| Forward | 2 | 4 | 53.00 | 49.33 | 2884 |
| Forward | 4 | 1 | 142.45 | 113.62 | 3190 |
| Reverse | 1 | 2 | 108.02 | 163.55 | 2766 |
| Reverse | 2 | 0 | 235.52 | 273.38 | 2918 |
| Reverse | 4 | 1 | 258.77 | 211.95 | 3182 |

All six traced misses reached one second before the first final suffix
attempt. Verified waiter responses followed those attempts by
0.649–5.944 ms. These intervals include both endpoints. In two misses
all incumbents' actual sleep totals less their own head starts
already exceeded the deadline. Seven more misses were untraced.
Keep the original deadline in every case. [CPU placement](placement.md)
also changed the cost on both sides. These waves do not isolate
allocator cost or establish a throughput improvement over the earlier
empty-only buffer or Hyper.

## What the tests establish

[The transform](prefix_buffer.py) applies to the pinned Blood
listener in [build.py](build.py). `await_head` calls `park_prefix`
only after a would-block with nonempty input. The worker gets a
cleared allocation only after service returns. A later worker
visiting that connection needs only the bytes on the guest.
The allocation follows the original worker to whichever guest
it serves next. Empty heads skip the extra copy. A spare too
small to use can coexist with a new allocation during a visit.

[Lean](Prefix.lean) bounds retained receive capacity **between**
visits by 16 KiB per worker, 128 KiB for eight. It assumes one spare
each, ordinary byte-list semantics and truthful lengths and capacities.
It does not bound total process memory, transient copies or allocator
overhead. [Native tests](test_prefix.py) compare 36 decisions with
Lean, resume a different guest and exercise the real `arrived` path
through a one-byte loopback read and WouldBlock. Omitting clear,
ignoring read headroom and retaining an oversized buffer each fail
an assertion. The real-socket test demonstrates capacity to reuse
a buffer. It does not count reuse in the timed build.

[TLC](Prefix.tla) checked 41 distinct states with two independently
scheduled workers, two guests and two visits per guest. A tag models
one nonempty prefix. Take and return are exclusive for a guest.
An early clear loses the saved tag. A dirty spare changes a future
tag. A separate witness reaches four completed visits. The model
assumes the existing table lock, successful copies and a spare large
enough to lend. [Vigil](../../../../vigil/models/refill_news.vigil)
checks the GET then P example, including those two controls and an
oversized allocation. Neither model gives a time bound or a trace
judgment on the full server.

## Reproduction

Run under the shared timing lock with Blood 0.0.19, Lean and pinned
TLC. Use fresh destinations. The example must match `public.PARTIAL`.
Add `--reverse` on both split commands for the other order. Both
archived split replays exit 1.

```bash
m=bench.blood.current_refill.global_watch
pin=e33f623f0c0f1fa2b2c228ef5eae12bc09c4db673bc2e37bc0256ec6828ab8ea
python -B -m "$m.build" "$out/store" --partial
python -B -m "$m.build" "$out/example" --partial-example
python -B -m unittest "$m.test_prefix" "$m.test_storage"
for step in full skew; do
  taskset -c 0,1 python -B -m "$m.$step" "$out/$step.jsonl" --sha256 "$pin" --capture "$out/store"
done
for step in heads interleave; do
  taskset -c 0,1 python -B -m "$m.$step" "$out/store" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$m.public" --partial --binary "$out/example"
taskset -c 0,1 python -B -m "$m.public" --partial --binary "$out/example" --split "$out/split.jsonl.gz"
python -B -m "$m.public" --partial --split "$out/split.jsonl.gz"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
```
