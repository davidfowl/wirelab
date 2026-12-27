# Cap the last growth of a fixed upload

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Native candidate](limit.patch) · [Lean proof](LastGrowth.lean) ·
[Capacity records](sizes.csv) · [Timing records](runs/)

**Keep the ordinary server.** For a 4 MiB fixed upload the new policy
cut final vector capacity from 7.5 to 4 MiB. Across 20 fixed cases
it saved space in ten and tied in ten. Under concurrent traffic the
candidate had a higher peak RSS in three of four fixed pairs and the
only peak budget failure. All 5,184 timed replies succeeded.

## Does lower capacity help under load?

Values read ordinary → capped. Peak RSS is in KiB. CPU is server
process µs per checked reply, including startup and shutdown. GET p99
is the highest period p99 in ms. With 60 steady GETs per period that
statistic equals the maximum. Driver CPU and time queued to run are
separate client-thread totals in ms. Figures are rounded.

| Pair | GET p99 | Server CPU | Peak RSS | Quiet growth | Driver CPU | Queued |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed 1 | 8.39 → 10.37 | 5,814 → 5,526 | 36,652 → 37,216 | 53.2 → 27.9% | 1,181 → 575 | 53 → 27 |
| Fixed 2 | 7.27 → 6.88 | 3,256 → 2,404 | 29,092 → 31,436 | 13.3 → 13.2% | 428 → 262 | 14 → 22 |
| Fixed 3 | 7.58 → 10.75 | 2,973 → 4,490 | 28,104 → 38,656 | 1.8 → 16.5% | 370 → 526 | 22 → 19 |
| Fixed 4 | 5.11 → 9.47 | 2,422 → 2,219 | 31,504 → 28,628 | 29.4 → 19.4% | 241 → 192 | 19 → 29 |
| Chunked 1 | 4.73 → 5.37 | 4,239 → 4,274 | 29,592 → 31,844 | 42.0 → 39.2% | 558 → 566 | 43 → 49 |
| Chunked 2 | 8.74 → 10.16 | 2,920 → 3,024 | 29,796 → 26,740 | 17.2 → 14.4% | 383 → 426 | 21 → 3 |
| Chunked 3 | 4.94 → 10.44 | 2,996 → 5,154 | 23,152 → 29,856 | 14.0 → 27.7% | 392 → 627 | 9 → 61 |
| Chunked 4 | 12.08 → 7.45 | 4,999 → 2,665 | 23,204 → 23,148 | 15.4 → 8.5% | 794 → 346 | 34 → 20 |

[Four pairs](compare.py) cross server order with framing order. Each
process serves the [same overlap schedule](../room/eight/refund/interval/):
eight workers, three periods of three waves, 20 steady clients and
324 checked replies. Both builds missed 10% quiet growth on seven of
eight starts. Fixed pair 3 exceeded startup plus 36 MiB by 608 KiB on
the candidate. No start exceeded startup plus 64 MiB or two seconds
for a steady GET. All eight two-start series returned 1.

The candidate used less server CPU in three fixed pairs. Driver CPU
also fell in those same pairs. GET p99 improved once per framing.
Even the chunked control varied widely. Four pairs on a shared host
cannot separate the allocation effect from client scheduling and
other variation. A smaller capacity bounds the number of slots in one
live vector. It places no bound on allocator retention between bursts.
The next measurement should separate live pages, reusable allocator
pages and activity on workers that never collect a large body.

## The decision point

The [previous experiment](../spare/) changed how much data the server
asked for. Once capacity hit 120 KiB, growth still doubled the vector
right past 4 MiB. This time we keep exactly the same read windows.
Just before an append or resize that needs more slots, check whether
doubling capacity would exceed the known final length. If so, ask for
exactly the remaining space once.

```text
Fixed body, 4 MiB           capacity before growth     after growth
ordinary                          3,840 KiB    ───────►  7,680 KiB
last growth capped                3,840 KiB    ───────►  4,096 KiB
```

A fixed length gives the decoded size (RFC 9112 §6.3). The size line
of a chunk only describes that chunk (§7.1). Both paths still consume
the same payload, update the deadline on bytes received and keep a
single upload charge across worker changes. The [patch](limit.patch)
changes storage for buffered requests with a known size. It leaves the
streaming API, chunked allocation policy and transport unchanged.

Both append sites matter. A client sent 4,097 bytes of an 8,193-byte
body, waited for a second connection to see the charge, then sent
4,096 bytes. Neither half needs a direct read. The ordinary build
finished with 8,194 slots. The candidate used 8,193. TCP is free to
split each write, so the test checks final capacity and content without
assuming two reads.

## What was proved and what ran

* [Lean](LastGrowth.lean) models the pinned [growth rule](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/buffer.rt#L189-L231)
  and [exact reservation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/growing.rt#L14-L37).
  From an empty vector, every finite history of valid offers, partial
  accepts and zero-byte parks stays within the declared length or eight
  slots, whichever is larger. At most one exact reservation occurs.
  Completion at eight bytes or more implies exactly one slot per byte.
  A comparison with ordinary growth holds for one identical starting
  state and offer. Lean assumes successful allocations, the stated
  capacity rules and natural numbers. It does not establish progress,
  resident memory, machine arithmetic or that native callers always use
  the policy. Raising the guard by one broke the invariant proof and the
  executable 8,193-byte example.
* [Capacity checks](sizes.py) use two diagnostic binaries with one
  [observation](capacity.patch) at the handler. Each served 40 uploads
  on one connection, including empty and one-byte bodies, splits around
  powers of two, and 4 MiB. Every checksum and pipelined credit query
  matched. At 30 splits per build a second connection observed held
  credit before the tail was sent. The 20 fixed cases reached the
  expected final size including the eight-slot minimum for nonempty
  small vectors. All 20 chunked capacities matched across builds in this
  capture. Other segmentation can change those capacities.
* The uninstrumented executables also passed [60 split uploads](../spare/boundaries.py)
  and [eight parked-credit schedules](../room/eight/refund/parked/capture.py)
  including refusal at zero credit, both completion orders, connection
  reuse and shutdown. The ordinary capacity records fail the stricter
  fixed check for both the 8,193-byte and 4 MiB inputs. The project defines this
  storage policy locally.

## Reproduce

Run from the repository root after [toolchain setup](../../../../../scripts/setup-toolchains.sh)
with `--rattle`. Verify the pinned records first.

```sh
source env.sh
m=bench.soak.rattle.worker_recovery.last_growth
d=${m//.//}
lean -DwarningAsError=true "$d/LastGrowth.lean"
python -B -m "$m.sizes" --replay "$d/sizes.csv"
python -B -m "$m.compare"
python -B -m unittest "$m.test_growth"
```

Build four native executables. Use a fresh output directory so the
pinned records stay intact. Run the timed command last. It returns
1 for a missed limit. Replay the output separately to check whether
the observations are internally consistent.

```sh
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
apps=()
for name in ordinary capped ordinary-observe capped-observe; do
    tree="$out/$name"
    mkdir "$tree"
    git archive 9e38704c src/rattle | tar -xC "$tree"
    if [[ $name == capped* ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/limit.patch")
    fi
    if [[ $name == *-observe ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/capacity.patch")
    fi
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$tree/src/rattle/bazel-bin/soak"{,.verdict}
    apps+=("$tree/src/rattle/bazel-bin/soak")
done
python tools/netns.py python -B -m "$m.sizes" "${apps[@]:2:2}" > "$out/sizes.csv"
python -B -m "$m.sizes" --replay "$out/sizes.csv"
base=${m%.*}
python tools/netns.py python -B -m "$base.spare.boundaries" "${apps[@]:0:2}"
for app in "${apps[@]:0:2}"; do
    python tools/netns.py python -B -m "$base.room.eight.refund.parked.capture" Rattle "$app"
done
python tools/netns.py python -B -m "$m.compare" "$out/runs" --capture "${apps[@]:0:2}"
python -B -m "$m.compare" "$out/runs"
```

Recorded on shared Linux x86-64 with four CPUs of quota and private
loopback. Native Rattle 3237c149 with the [previous cached build](../spare/#reproduce)
supplied the ordinary executable and audited graph. The Rattle tree
and graph checker at 47697598 matched 9e38704c. We reran the native
outbound, http11 and soak actions for the candidate through verdict
and publication. Each diagnostic rebuilt the adapter against the
corresponding typed library. All four source copies matched freshly
applied patches. The executables matched their verdicts. Replay checks
the pinned identities and record contents. Independent rebuilding
remains under #11. Longer, separate-host trials remain under #9.
