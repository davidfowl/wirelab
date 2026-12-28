# Which idle connection can leave a shared listener?

[The first four-watch trial](../#what-broke-under-pressure) chose the
oldest local connection even when an older one was on a different watch.
Keep RFC 9112 §9.3.2 response order. Our stricter local policy for #303
admits a waiting peer within one second, requires a real waiter for
each vacancy, and retires the oldest eligible idle socket across all
watches. An in-progress request, pending response or returning byte
must survive. An application can still voluntarily hand over at a
complete response boundary. No retirement is due with space elsewhere.

Try publishing idle timestamps to separate arrays in watch order.
Only admission takes the group lock and inspects every array. Leave
the ordinary byte path local to one poll set. Check zero, one, eight
and larger arrival bursts with 512 slots and the same eight workers.
Require exact survivor identities and reuse on the original sockets.
Retain every miss. Check sparse and busy GETs against pinned Hyper and
the ordinary store. The target is higher paired throughput across
independent orders with no regression in correctness. A single fast
launch or a reduction in client dispatch time cannot establish it.

A non-owner must not open a batch while the elected owner is still
waiting to confirm. Otherwise a third event can make the oldest busy,
and the next socket could lose its own confirmation interval. Compare
the first implementation with [the deferred budget](fixed.py).

### Can we avoid concentrating small bursts on one watch?

At 100 warmed connections the first four-way trial sometimes left
80 peers with one watch. Give another watch a chance to accept if
this watch is already four connections ahead of the least loaded.
Use a single 1 ms deferral at a time, then allow progress even if
the other watches cannot accept. Keep the existing 64-accept limit
and do not delay a pressure refill. Compare the distribution, admission
and all active metrics. Any improvement has to survive reversed order.

## What changed

[Build](build.py) applies the same-owner experiment to Blood at
`e19c5f8a` in a temporary directory. One Store, a 128 MiB body
budget and eight workers serve duplicated descriptors for one kernel
accept queue. Each watch has an equal share of workers and slots.
Each slot publishes zero for a vacancy, a sentinel while unavailable
and the idle time otherwise. Under pressure the owning table, election
gate and publication locks give a snapshot in fixed lock order. Only
the elected owner may reserve a retirement. A departure or fill changes
the generation so an old queue observation cannot be used again.
After a final readiness check the owner tries one refill. Each further
retirement needs fresh demand. The batch allowance stays at one eighth
of eligible peers, rounded down with a minimum of one and a cap of 64.

In both orders the [first build](full.jsonl) and [correction](fixed-full.jsonl)
passed all 12 combinations of one, two and four watches with 0, 1, 8
and 65 arrivals. The worst elapsed times were 330.074 and 418.039 ms
respectively. With a vacancy elsewhere no client left. With one byte
of the oldest client's new request in flight, only client 1 left and
client 0 finished that request. Both builds passed all eight [extra
cases](fixed-skew.jsonl). Each case checked 512 replies on the surviving
and newly admitted sockets.

Those checks missed a bug. A watch that didn't own the oldest could
open the batch before the owner acted. When the oldest got busy the
replacement could lose its grace. [The native regression](test_turn.py)
replays that interleaving on the actual election functions with a
synthetic clock. The first build acted at 250,000,001 ns. After moving
the budget grant to the owner, the replacement still waits one ns
before its own deadline and can leave at 300,000,001 ns.

See [Lean and TLC](MODEL.md) for the election and its assumptions.
[Vigil](../../../../vigil/models/refill_edge.vigil) checks that a sibling
vacancy is used and a loaded watch defers at most once under exact timer
dispatch. The mutants close unnecessarily or defer twice. These are
bounded models without native marks. Readiness can change after a poll.
The prototypes retain per-watch response accounting and watchdogs.
Process termination in this trial does not establish coordinated shutdown.

## Does it scale?

Median checked GET/s with four shared CPUs, three rounds in each order.
The reversed correction used an independent rebuild with the same digest.

| Build | Clients | Four watches forward / reverse | Hyper forward / reverse | Paired wins |
|---|---:|---:|---:|---:|
| Corrected | 100 | 83,208 / 88,453 | 117,460 / 168,216 | 1 / 1 |
| Corrected | 1,000 | 88,718 / 137,840 | 78,439 / 143,561 | 2 / 1 |
| Balanced | 100 | 154,632 / 130,263 | 141,905 / 177,008 | 2 / 0 |
| Balanced | 1,000 | 162,373 / 164,603 | 170,939 / 140,270 | 1 / 3 |

The [bounded deferral](balance.py) passed 12 full cases (worst 328.487 ms)
and eight skew cases. It narrowed the small-pool imbalance.
It did not secure a win in both orders. At 1,000 clients in reverse,
dispatch p99 was 8.84 ms against Hyper's 18.55 and exchange p99 was
7.02 against 13.99. In forward order Blood lost on both. Server CPU
per GET also reversed, from 8.58 vs 8.33 µs to 8.08 vs 9.22 µs.
The [sweep](cpu.jsonl) is for the **first** build only. With one,
two and four shared CPUs at 1,000 clients its four watches delivered
41,457, 76,978 and 126,095 GET/s. Shipping Blood delivered 49,127,
65,775 and 81,164. That single-core cost matters. CPU scaling for
the corrected designs remains open.

## Reproduce

Use the [comparison pins and setup](SCALE.md). The host used the timing
lock because network namespaces were unavailable. Keep output files
fresh. Each build ran native check, lint and compile. Compiler advisories
remain. Set `pin` to the matching digest below.

| Build option | File prefix | Candidate SHA-256 |
|---|---|---|
| `--first` | empty | `d2299ad836045607303fbe5cba48b714c5be37fe17f6992a44a550683c62804e` |
| default | fixed- | `49aa786373de12926124b8e7823fddd2fb2b9d45991343fae69373d9e6156ddb` |
| `--balanced` | balanced- | `646b95a3329e672c9863caa0d79e9d857ee78cf974eac187c23c4935ea338d3b` |

```bash
source env.sh
m=bench.blood.current_refill.global_watch
python -B -m "$m.build" "$candidate"
python -B -m "$m.model"
python -B -m unittest "$m.test_turn" "$m.test_model" "$m.test_checks" "$m.test_scale"
taskset -c 0,1 python -B -m "$m.full" "$out/full.jsonl" --sha256 "$pin" --capture "$candidate"
taskset -c 0,1 python -B -m "$m.skew" "$out/skew.jsonl" --sha256 "$pin" --capture "$candidate"
```

For the opposite full order add `--reverse` with a new filename.
Omit `--capture "$candidate"` to replay. The [scale runner](SCALE.md)
preserves misses as exit 1. Neither a short run nor these admission
checks qualify a production change.
