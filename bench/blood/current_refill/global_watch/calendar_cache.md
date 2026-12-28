# Can a Blood worker reuse one formatted HTTP date?

[RFC 9110 §6.6.1](https://www.rfc-editor.org/rfc/rfc9110#section-6.6.1)
calls for a close approximation of the message generation time.
[§5.6.7](https://www.rfc-editor.org/rfc/rfc9110#section-5.6.7) sets
the sender format. Our experiment requires the same wall clock sample
at the same point in each response and the same bytes as the current
writer for that sample. Include rollback, the epoch, negative time,
leap day and the change of year. Keep status, connection options,
framing and body selection independent of the cached date.

Start with the [16-event build](README.md#can-ready-events-share-one-lock).
Keep one date per worker across its visits. A different UTC second must
refresh it even when time moves backwards. Copy the date into each
response before sending. No cache crosses workers, no response buffer
belongs to the cache and no new timer or synchronization is needed.
Use only temporary builds. Preserve the original admission deadline,
clock checks, read paths and response order.

The [C# trial](https://github.com/davidfowl/wirelab/blob/95e1c6754be2b15325c6fba3fe8d9e0e2cc515ad/bench/dotnet/date/README.md)
found no consistent benefit.
Blood's writer performs its own UTC conversion and byte assembly.
Compare server CPU per checked response and throughput under both
all-active and uneven demand. Check dispatch and exchange separately.
Do not infer higher throughput from fewer conversions. A cache also
cannot give a busy watch more workers.

## Which bytes can survive a visit?

[The generator](calendar_cache.py) uses the guarded Blood source
at `e19c5f8a` with the existing quick batch. Each leaf of
`room_workers` owns one cache. `visit_guest` moves it into the
temporary `Visit` and takes it back after `serve_application`,
including when service parks or returns an error. A cleanup worker
starts cold. A parked `Guest` carries no cache. A deferred send
already owns its encoded bytes.

Both shared and ordinary bodies pass through `encode_dated`.
`cached_start` samples `Clock.wall()` after the status, just as
`reply_start` does. Only the 39 bytes from the CRLF preceding
`Date` through its trailing CRLF can be reused. The status and
optional `Connection: close` are written on each call. Other callers
of `reply_start` keep formatting directly. An empty line buffer
always misses, including at second zero. Blood truncates signed
division toward zero. For negative nanoseconds, divide the value
plus one and then subtract one from the quotient to round down.

## What can the checks detect?

- [Lean](CalendarCache.lean) proves the signed second calculation,
  bounds its result and the negative branch's increment, and proves
  a coherent cache emits the formatter's line for any next sample.
  The assumptions are a nonempty deterministic line per UTC second
  and exclusive access to the entry. The proof covers neither the
  UTC library nor the compiled ownership transfer.
- [Native tests](test_calendar_cache.py) use the emitted helpers and
  substitute a timestamp at each wall read. Fourteen keys from Lean
  include both signed 64-bit endpoints. Fifteen samples alternate
  200 and 404 and change the close flag. Each complete prefix must
  equal the unmodified writer's prefix and each date line must
  match Python's independent UTC formatting.
- Native controls caught stale reuse on a backward step, a false
  initial hit at the epoch and truncation before the epoch. Byte
  equality alone cannot detect formatting every time. A separate
  counter in the extracted helper required twelve formats for the
  fifteen samples and rejected unconditional formatting. The
  benchmark binaries contain no such counter.
- Source checks cover placement of the worker state and the two
  body paths. They do not establish socket progress, clock accuracy,
  admission latency or production readiness.

## Repeat the isolated checks

Use the [native environment and exclusive timing lock](SCALE.md).
Set `out` to a fresh directory. Each invocation extracts a new copy
of the pinned source for Blood 0.0.19 to check, lint and build.

```sh
w=bench.blood.current_refill.global_watch
python -B -m unittest -v "$w.test_calendar_cache"
python -B -m "$w.calendar_cache" "$out/date-fixed"
python -B -m "$w.calendar_cache" "$out/date-example" --public
python -B -m "$w.calendar_cache" "$out/date-sweep" --sweep
```

| Build | SHA-256 |
|---|---|
| Fixed store | `5e8d96d0905bde8f4bb67c15b94a7c7627dc59252b9e215b5c6f4c0d15cbf416` |
| Public example | `91f6936bc6f1ae0cd82671efead92c4d78ea1b9880a0ac35e56e20de234843f6` |
| Worker sweep | `88c320f9490f2b9c28f5574cf94923d8e846bb7bca9ced2dd2808fda8660391c` |

## Does the result survive a reversal?

No. Leave the direct writer in place. Two watches led pinned Hyper
on rate in both sizes forward, then lost both sizes in reverse. Four
watches also missed the CPU and exchange checks against other Blood
builds. Even a rate win alone would leave CPU, latency and reliability
open. These results describe the pinned store, the 16-event grouping
and this machine. They do not establish a general cost of formatting.

[First order](date-scale.jsonl) / [independent reverse](date-scale-reverse.jsonl)
medians for eight request workers, 512 slots at 100 and 1,024 at
1,000. All connections active, 20 waves, four shared CPUs, three
rounds per order. All 792,000 timed replies passed. Scheduling p99
measures release to write start. Exchange p99 continues from write
start through validation and includes time on the client. PSS is
the final sample with sockets still open. See [the scale criteria](SCALE.md).

| Clients | Build | GET/s | Server µs/GET | Scheduling ms | Exchange ms | End PSS KiB |
|---:|---|---:|---:|---:|---:|---:|
| 100 | Two | 137408 / 96598 | 8.55 / 9.35 | 0.63 / 0.67 | 0.78 / 1.52 | 2562 / 2629 |
| 100 | Four | 129858 / 128476 | 10.92 / 10.35 | 1.94 / 0.60 | 0.92 / 1.27 | 2834 / 2813 |
| 100 | Hyper | 90806 / 138942 | 8.58 / 7.71 | 0.96 / 0.82 | 1.00 / 1.42 | 2622 / 2516 |
| 1000 | Two | 107648 / 116668 | 10.71 / 10.25 | 9.27 / 11.14 | 9.47 / 10.80 | 3875 / 4045 |
| 1000 | Four | 112260 / 51945 | 10.83 / 21.25 | 26.34 / 43.25 | 13.77 / 51.06 | 4226 / 4271 |
| 1000 | Hyper | 100976 / 118409 | 12.78 / 11.92 | 18.06 / 12.65 | 17.66 / 10.36 | 15103 / 15316 |
| 1000 | nginx x4 | 109131 / 95829 | 13.46 / 14.71 | 8.50 / 9.97 | 8.60 / 10.07 | 8933 / 8879 |

Keep the four-watch reverse rounds at 1,000. In launch order the
rates were 42,583, 51,945 and 130,212 GET/s. The first had 100 ms
dispatch and 144 ms exchange p99 despite 248–253 peers per watch.
Neither scheduling nor the Date change alone explains that outlier.

[Four and eight workers](date-demand.jsonl) and their
[reverse](date-demand-reverse.jsonl) kept 1,024 slots, 1,000 warm
sockets and 100 active. Every configuration missed the two-shape
gate. The four-watch eight-worker case used 0.816 / 0.764 cores under
concentration, for 66,002 / 68,276 GET/s against Hyper's 121,350 /
126,812. Spread reached 106,802 / 111,995. The active Blood peers
are selected by actual ownership. Hyper serves an unpartitioned
subset. All 200,000 timed GETs and subsequent socket reuses passed.
The independent reviewer admission_model rebuilt both stores from
the same [generator](calendar_cache.py) (SHA-256 starting c181a8f2).
Both digests matched.

## Admission and clock checks

The [full](date-full.jsonl) and [skew](date-skew.jsonl) cases passed
12/12 and 8/8. The last of 65 arrivals waited 328, 283 and 206 ms
at one, two and four watches. The [public gates](date-gates.txt)
passed six checks. The [ordinary split workload](date-split.jsonl.gz)
missed 2/12 and [scale_driver's independent reverse](date-split-reverse.jsonl.gz)
missed 7/12 on a matching public build. Every traced miss had a
late first final send attempt (1,000.832–1,343.177 ms). Four more
misses lack timestamps for the individual clients. The unchanged
one-second gate fails.

| Watches | Passed of four | Worst wait ms | Server CPU ms | Client CPU ms | Peak RSS KiB |
|---:|---:|---:|---:|---:|---:|
| 1 | 4 / 2 | 998 / 1355 | 38 / 104 | 52 / 175 | 2674 / 2724 |
| 2 | 3 / 2 | 1003 / 1101 | 57 / 99 | 56 / 122 | 2824 / 2832 |
| 4 | 3 / 1 | 1188 / 1164 | 77 / 223 | 63 / 191 | 3110 / 3130 |

Resource values are medians. All 84 ordered pairs, three EOF cases
and 384 interleaved replies passed. [The wire test](date_wire.py)
checked [24 replies](date-wire.txt) across resumed and pipelined
requests. Each reply needed a single Date within its observed wall
interval. It assumes a stable host clock during each exchange and
cannot tell whether the same worker served both visits. A [native
fixture](test_date_wire.py) uses both emitted cache transfers across
three visits with a synthetic clock. A worker discarding its cache
after every visit fails the format count. This fixture omits scheduling.
[Vigil](../../../../vigil/models/refill_news.vigil) checked a parked
reply, a later visit and a clock reversal, detecting a borrowed line
and a stale later date. These are model checks without build marks.

## Does caching beat the identical grouped store?

The [direct comparison](date-hot.jsonl) and [reverse](date-hot-reverse.jsonl)
kept eight workers on 1,024 slots. Each launch checked 2,000 timed
GETs on 100 of 1,000 sockets, then reuse of all 1,000. All 100
launches completed. Both orders failed the existing rate comparison.
The control in these rows is the unchanged 16-event store, labelled
`guard` in the archive. Ratio changes between separate runs with the
same binaries cannot be assigned to the cache.

| Watches and shape | GET/s cached | GET/s direct | CPU µs cached | CPU µs direct | Rate wins over Hyper |
|---|---:|---:|---:|---:|---:|
| 2 concentrated | 83002 / 76682 | 88557 / 74578 | 10.53 / 10.14 | 9.31 / 10.72 | 2/10 |
| 2 spread | 119876 / 105392 | 118614 / 93271 | 9.15 / 11.06 | 8.40 / 11.91 | 3/10 |
| 4 concentrated | 82109 / 72081 | 80061 / 77914 | 10.94 / 11.13 | 10.35 / 9.27 | 3/10 |
| 4 spread | 121526 / 105373 | 112407 / 113924 | 11.02 / 10.22 | 10.52 / 11.39 | 5/10 |

At four watches concentrated, end PSS was 3114 / 3151 KiB cached
against 3123 / 3091 direct. Scheduling p99 fell to 0.98 / 1.21 ms
from 1.72 / 1.49. Exchange p99 moved in opposite directions by order
at 1.05 / 1.51 ms against 1.46 / 1.25. Focus next on getting work
off a single busy watch. Caching leaves the assignment unchanged.

## Repeat the socket checks

Use the [#373 module setup](README.md#repeat-the-worker-and-demand-comparisons),
[SCALE.md](SCALE.md) and the same isolated loopback or host timing
lock as above. Use the three binaries from the isolated builds and
fresh capture paths. The unchanged batch is the guard in the offer
comparison. Every timing command uses the existing gates. Preserve
each unsuccessful capture and continue with the other checks.

```bash
d=bench/blood/current_refill/global_watch
pin=5e8d96d0905bde8f4bb67c15b94a7c7627dc59252b9e215b5c6f4c0d15cbf416
python -B -m "$w.batch" "$out/date-control"
python -B -m unittest "$w.test_date_wire" "$w.test_calendar_cache" "$w.test_demand" "$w.test_scale" "$w.test_public" "$w.test_snapshot"
taskset -c 0,1 python -B -m "$w.date_wire" "$out/date-control" "$out/date-fixed"
for task in full skew; do
  taskset -c 0,1 python -B -m "$w.$task" "$out/date-$task.jsonl" --sha256 "$pin" --capture "$out/date-fixed"
done
for task in heads interleave; do
  taskset -c 0,1 python -B -m "$w.$task" "$out/date-fixed" --sha256 "$pin"
done
taskset -c 0,1 python -B -m "$w.public" --calendar --binary "$out/date-example"
taskset -c 0,1 python -B -m "$w.public" --calendar --binary "$out/date-example" --split "$out/split.jsonl.gz"
taskset -c 0-3 python -B -m "$w.scale" "$out/scale.jsonl" --sha256 "$pin" --capture "$out" "$nginx" "$hyper" "$out/date-fixed"
taskset -c 0-3 python -B -m "$w.demand" "$out/demand.jsonl" --calendar --capture "$out/date-sweep" "$driver" "$hyper"
taskset -c 0-3 python -B -m "$w.offer" "$out/hot.jsonl" --calendar --capture "$out/date-control" "$out/date-fixed" "$driver" "$hyper"
```

Use `--reverse` and new paths on the final four commands to record
the second order. Replay each gate separately.

```bash
python -B -m "$w.public" --calendar --split "$d/date-split.jsonl.gz"
python -B -m "$w.public" --calendar --reverse --split "$d/date-split-reverse.jsonl.gz"
python -B -m "$w.scale" "$d/date-scale.jsonl" --sha256 "$pin" --pair "$d/date-scale-reverse.jsonl"
python -B -m "$w.demand" "$d/date-demand.jsonl" --calendar --pair "$d/date-demand-reverse.jsonl"
python -B -m "$w.offer" "$d/date-hot.jsonl" --calendar --pair "$d/date-hot-reverse.jsonl"
vigil/bin/vigil check vigil/models/refill_news.vigil
vigil/bin/vigil mutants vigil/models/refill_news.vigil
```
