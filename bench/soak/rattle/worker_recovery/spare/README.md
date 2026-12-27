# Can a direct read use the remaining space before growing the body?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Why moving the resize later was insufficient](../room/eight/refund/parked/window/) ·
[Candidate](spare.patch) · [Independent arithmetic](Spare.lean)

**Keep the ordinary collector.** The candidate looked faster on both
workloads until the run order changed. It cost more CPU on fixed
uploads and exceeded the smaller peak plan on both fixed runs. Quiet
RSS grew by more than 10% in **all eight uninstrumented starts**. A
relative increase over three periods does not establish a leak.

Each row compares two fresh processes. Values read **ordinary → spare**.
GET p99 is the highest period p99, with 60 steady GETs in each period.
At this sample size it equals the maximum. Process CPU covers the
server lifetime divided by 324 checked replies. Driver and queued
times sum the client thread's running and runnable wait times
separately. Durations are in ms except CPU in µs per reply.

| [Run](runs/) | GET p99 | Server CPU | Peak KiB | Quiet growth | Driver | Queued |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed | 9.82 → 7.33 | 3,964 → 7,311 | 37,160 → 39,024 | 41.7 → 37.3% | 471 → 821 | 51 → 30 |
| Fixed repeat | 11.44 → 14.39 | 2,928 → 3,666 | 33,316 → 38,176 | 33.5 → 44.1% | 269 → 367 | 34 → 45 |
| Chunked | 13.61 → 6.62 | 5,069 → 3,550 | 40,048 → 33,940 | 59.0 → 33.5% | 618 → 462 | 16 → 34 |
| Chunked repeat | 11.35 → 13.52 | 4,330 → 3,104 | 29,920 → 28,796 | 21.1 → 38.1% | 564 → 416 | 38 → 24 |

Chunked CPU fell in both pairs. The driver also used less CPU in those
pairs. The ordinary chunked start exceeded the smaller plan once. No
uninstrumented start missed the 64 MiB allowance or the two-second GET
bound. Treat these short runs on a shared host as screening evidence
only. Sustained qualification remains open under #9.

## What changes

Consider a 96 KiB prefix in a vector with 128 KiB capacity. The
[collector](../../../../../src/rattle/src/request_body.rs#L129-L156)
may offer 64 KiB for its next read when at least that much remains.
It resizes **before** the read. If the read supplies only 8 KiB, the
body ends at 104 KiB but the larger capacity survives truncation.

The candidate offers 32 KiB here. It keeps the ordinary window whenever
less than 8 KiB is spare, preserving the direct path's minimum. Both
versions stop at the current fixed-length or chunk boundary (RFC 9112
§§6.3 and 7.1). Only received bytes advance the cursor. The 8–64 KiB
window is local policy. Streaming handlers and the buffered path for
small bodies are unchanged.

In the pinned Rattle library, [growth](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/buffer.rt#L189-L231)
can double vector capacity. The [heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/growing.rt#L26-L77)
can reuse or remap storage. A vector's capacity measures slots.
RSS measures resident pages for the whole process. A complete upload
that outgrows its vector still needs more space eventually. Cutting the
offer may add reads and change the next adaptive window.

## Why did the extra capacity survive?

[Ordinary](runs/trace-ordinary/slots.txt) and [candidate](runs/trace-spare/slots.txt)
each collected 63 large bodies per framing in separate diagnostic runs.
Every body carried 4,194,304 decoded bytes. Fewer growths went unused on
the call that triggered them. **Final capacity stayed the same for
every upload of a given framing.**

| Framing | Final slots, both | Direct attempts | Direct growths | Growth unused on that call |
| --- | ---: | ---: | ---: | ---: |
| Fixed | 7,864,320 | 4,353 → 4,506 | 567 → 567 | 16 → 2 |
| Chunked | 8,387,072 | 13,499 → 13,403 | 440 → 379 | 3 → 0 |

For fixed bodies, direct reads offered 270,612,163 → 271,521,395
bytes. The portion left unfilled **rose** from 6,911,748 to 7,832,015.
For chunked bodies the offers totaled 211,821,837 → 210,482,227 bytes
and the unfilled portion fell from 2,085,095 to 956,828. These counts
include repeated offers of the same space. The four diagnostic starts also missed quiet growth. The candidate
fixed start exceeded the smaller peak plan. All 3,888 checked replies
across the twelve starts succeeded. All six listener commands exited 1.

Here is one way a 4 MiB body ends with 7.5 MiB of capacity. Begin
with 8 KiB buffered and fill three uninterrupted reads of 16, 32 and
64 KiB. Both policies reach 120 KiB of capacity. From here each growth
doubles the capacity, since no offer exceeds 64 KiB.

```text
capacity in KiB    120 → 240 → 480 → 960 → 1,920 → 3,840 → 7,680
required KiB                                         4,096 ↑
```

`Spare.fixedCapacity` proves that **every completion** from that state
under the modeled resize rule has the same final capacity. The model
allows arbitrary short or empty reads, with each offer bounded by the
remaining body. The counters establish the final sizes only. They do
not establish those initial reads or explain the chunked sizes.

The next candidate should change the growth rule itself. Compare
limiting the **last** expansion to known Content-Length with the same
direct path. Keep unknown-length messages separate. A chunk size tells
us nothing about the final decoded size. The [earlier growth experiment](../allocation/bounded/)
used a different collector.

## Evidence and limits

* [Lean](Spare.lean) proves when the offer differs, that it fits if at
  least 8 KiB is spare, and that accepting a prefix preserves order and
  byte counts. It assumes natural-number sizes and a valid returned
  prefix. It does not verify the native call, allocation, scheduling or
  the allocator. A zero-length prefix in the proof does not decide EOF.
  As a negative control we changed the guard in `choice` from 8,192
  to one. Lean rejected the 8,191-byte spare example and the lower
  bound. This changes the model only.
* [Boundary checks](boundaries.py) ran with one worker per server. Both
  uninstrumented builds passed 30 uploads apiece, fixed and chunked,
  split one byte before, at and after 8, 16, 64, 96 and 128 KiB. Before
  the tail was sent a second connection observed the outstanding charge.
  A pipelined successor observed the full refund after the checksum.
  Write boundaries need not coincide with server reads. The
  [held-credit schedule](../room/eight/refund/parked/capture.py) also
  passed on both binaries with one and four workers, both completion
  orders, a refused upload, full credit recovery and clean shutdown.
* [Timing](capture.py) uses the [unchanged finite driver](../room/eight/refund/interval/listener.py).
  Each process has eight workers, three periods of three waves and 324
  checked replies. Each wave keeps a one-byte upload charged while six
  concurrent 4 MiB uploads and then a seventh finish. Twenty persistent
  clients make progress. The driver checks routing and drain separately.
  Trade places on repeat and reverse framing order within each pair.
  Run diagnostic builds last. Retain driver exits, quiet growth above
  10%, peaks over startup plus 36 or 64 MiB and GETs over two seconds.
* [Counters](trace.patch) follow each 4 MiB upload through its cursor.
  An attempt means one call to `Source::direct`, which may park or retry
  internally. Short includes empty. Unused growth means the vector grew
  but the resulting length still fit the old capacity. A later call can
  use that space. This includes calls with less than 8 KiB spare.
  The counters cannot identify which individual offers the candidate
  would change, count system calls, or measure allocator bytes. Each record gives fixed framing (1 or 0), final
  capacity, attempts, bytes offered, bytes used, short attempts, empty
  attempts, growths, unused growths and buffered bytes. Period assignment
  uses completion order and the fixed 21 large bodies per period.
  [Replay](replay.py) checks aggregate bounds and byte conservation.
  Pinned replay also checks all four recorded binary digests against
  the records. New captures check digest consistency within the run.
  Neither can recover individual read sizes, detect reordered periods
  of the same framing from stderr alone or prove the counters truthful.

## Reproduce

From the repository root, after [toolchain setup](../../../../../scripts/setup-toolchains.sh)
with `--rattle`, check the recorded evidence without running a server.

```sh
source env.sh
m=bench.soak.rattle.worker_recovery.spare
d=${m//.//}
lean -DwarningAsError=true "$d/Spare.lean"
python -B -m unittest "$m.test_spare"
python -B -m "$m.replay"
```

For fresh native runs use four separate checkouts of 47697598. The
following expects Linux, Bash and the pinned tools beside the checkout.
Keep new records separate. A complete run exits 1 if a limit fails.
Review the individual statuses and replay even on failure.

```sh
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
apps=()
for name in ordinary spare trace_ordinary trace_spare; do
    tree="$out/$name"
    mkdir "$tree"
    git archive 47697598 src/rattle | tar -xC "$tree"
    if [[ $name == *spare ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/spare.patch")
    fi
    if [[ $name == trace_* ]]; then
        (cd "$tree" && git apply "$OLDPWD/$d/trace.patch")
    fi
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$tree/src/rattle/bazel-bin/soak"{,.verdict}
    apps+=("$tree/src/rattle/bazel-bin/soak")
done
python tools/netns.py python -B -m "$m.boundaries" "${apps[@]:0:2}"
for app in "${apps[@]:0:2}"; do
    python tools/netns.py python -B -m "${m%.*}.room.eight.refund.parked.capture" Rattle "$app"
done
python tools/netns.py python -B -m "$m.capture" "$out/runs" "${apps[@]}"
python -B -m "$m.replay" "$out/runs"
```

These Linux x86-64 captures used four CPUs of quota and a private
loopback namespace. Rattle 3237c149 matched the pinned compiler digest.
We checked the Bazel graph including `:soak`, reused the standard
library and eight source-matched dependencies, and ran fresh native
actions for outbound, http11 and soak through verdict and publication.
All four source trees matched freshly applied patches. Executables
matched their verdicts. This is a cached build. Clean bootstrap and
independent artifact qualification remain under #11.
