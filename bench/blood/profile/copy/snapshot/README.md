# Does a shorter lock help the mutable Blood store?

**Keep the current store.** The candidate had lower median p99 at
64 KiB and higher median p99 at 1 MiB. Small GETs cost more CPU in
four of six pairs. We kept the [replacement check](replacement.py)
in routine verification and the [candidate](store.patch) here for
replay. No server library changed.

A [follow-up with a direct binary writer](DIRECT.md) saved memory in
every large-reply pair. Latency still depended on the comparison.

## How much changed?

Six rounds, one per ordering of three servers, on the
[same shared host and toolchain](../../#reproduce). Each cell is
the median of six runs with fresh processes. The latency column is
the median of six client p99s. [All 72 trials](trials.jsonl) include
1,836,000 measured responses checked byte for byte.

| Reply | Store | CPU µs/GET | GET/s | p99 µs | End PSS KiB |
|---|---|---:|---:|---:|---:|
| 3 B | Current | 12.54 | 58,059 | 466 | 1,967 |
| | Snapshot | 12.86 | 57,037 | 470 | 1,963 |
| | nginx ×4 | 21.65 | 40,977 | 674 | 8,473 |
| 64 KiB | Current | 49.40 | 21,833 | 1,456 | 2,551 |
| | Snapshot | 41.09 | 23,268 | 1,262 | 2,547 |
| | nginx ×4 | 25.45 | 30,729 | 922 | 8,470 |
| 1 MiB | Current | 526.92 | 2,777 | 6,291 | 11,317 |
| | Snapshot | 546.90 | 2,783 | 7,179 | 11,264 |
| | nginx ×4 | 390.80 | 3,158 | 6,409 | 8,453 |
| 100 open, 3 B | Current | 11.57 | 65,271 | 407 | 1,967 |
| | Snapshot | 11.85 | 64,694 | 393 | 1,963 |
| | nginx ×4 | 26.49 | 32,386 | 813 | 8,498 |

**Compare within each round.** For 64 KiB the snapshot used less CPU
in three pairs, with ratios from 0.315 to 1.414. The median paired
ratio was 0.939. It had lower p99 in four pairs. At 1 MiB it also
won four p99 pairs, but two losses of 66% and 77% make a claim of
improvement hard to defend. At 3 B with four open sockets, five
of six p99s went up.

The candidate used more CPU than four-worker nginx in five of six
64 KiB pairs (median ratio 1.617). That leaves [#297](https://github.com/davidfowl/wirelab/issues/297)
open. The [nginx comparison](../../#follow-up-experiment) uses sendfile
and a different connection lifetime. nginx logged an ignored supplementary
group initialization failure inside the user namespace. We checked
worker counts and responses. No upstream test was run here.

## What does a reader own?

The [earlier experiment](../paired/) measured time to enter a mutex
with one immutable payload. Here PUT can replace the selected bytes.

- The current handler serializes lookup and the copy into the response.
- The candidate copies PUT data before locking. Under the lock it creates
  a shared owner, inserts or replaces one slot per key and detaches the
  previous owner. It releases that owner after unlocking.
- GET retains the selected version under the same lock. It copies the
  bytes after unlocking and releases its reference on return, including
  the early 304 path. Neither design holds the lock across a socket write.

Old versions can stay alive while readers copy. We timed GETs after one
PUT. End PSS tells us little about peak memory with overlapping writers.
Allocation counts remain unknown. Timing includes changes to lookup and
reference counting, so it cannot isolate the cost of lock scope.

## What do the checks establish?

[Pipeline ordering](../../../../../spec/PIPELINING.md) applies within
one connection. Our app also promises that a GET issued after a completed
replacement sees the new bytes across connections. That second rule is
a store contract beyond RFC 9112 §9.3.2.

1. Two clients each read 64 bytes of a 1 MiB GET. A third replaces the
   value and receives 204. Each reader finishes the old reply and requests
   the new value on its original socket. Repeat with different bytes.
   Both stores passed. A build that acknowledged replacement but kept
   the old bytes failed on the first fresh GET. A fully serialized
   server could pass. The kernel may already have buffered the old bytes.
2. The candidate tests retain two old versions across two replacements
   and 64 added keys, check slot and reference counts, and exercise the
   304 return. All 27 Blood tests passed.
3. The Blood boundary run passed 16 eight-request Lean histories and four
   TLC offer pairs. These cover ordering and trailer decisions. Neither
   proves the lifetime of a compiled Blood value across threads.

The progress_review agent independently reproduced the report, patch
check and socket outcomes from a fresh archive of bfb022f4 using the
same binaries. The timings were collected once.

## Reproduce

Replay from the repository root. The report includes paired ratios,
p50, runnable delay and reconnects. [Timing boundaries](../../#what-we-measured)
exclude redial from latency and include it in CPU and throughput.
All [scale cases](../../../../scale/run.py) use four senders.

```sh
m=bench.blood.profile.copy.snapshot
p=bench/blood/profile/copy/snapshot
python -B -m "$m.compare" --report "$p/trials.jsonl"
```

For new measurements use the [profile setup](../../#reproduce), including
the pinned nginx executable in `$nginx` and a private loopback namespace.
Apply the tests after building the timed binary to match the original inputs.

```sh
source env.sh
job=$(mktemp -d)
mkdir "$job/source"
git archive bfb022f4 | tar -xC "$job/source"
cd "$job/source"
v=comparison/boundary/blood
python -m bench.blood.profile.build "$job/load"
(cd "$v" && blood check && blood lint && blood build -o "$job/current")
git apply --include="$v/main.blood" "$p/store.patch"
(cd "$v" && blood check && blood lint && blood build -o "$job/snapshot")
git apply --include="$v/snapshot_tests.blood" "$p/store.patch"
(cd "$v" && blood test)
python tools/netns.py python -B -m "$m.replacement" --store "$job/current"
python tools/netns.py python -B -m "$m.replacement" --store "$job/snapshot"
python tools/netns.py python -B -m "$m.compare" --baseline "$job/current" \
  --snapshot "$job/snapshot" --load "$job/load" --nginx "$nginx" > "$job/trials.jsonl"
python -B -m "$m.compare" --report "$job/trials.jsonl"
```

For the negative control, start from the current store in a fresh copy.
Replace `items.insert(move key, move data)` with
`if res.status == 201 { items.insert(move key, move data) }`.
Build and run the same replacement command. Expect
`AssertionError: stale GET after replacement`.
