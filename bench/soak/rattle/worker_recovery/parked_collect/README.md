# Can the ordinary Rattle listener recover between bursts?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257)
after [the parked reply change](https://github.com/davidfowl/wirelab/issues/291)

## Expectations before measurement

Build the shipping adapter at 4aec035c. Preserve RFC 9112 §§6.3,
7.1 and 9.3 framing, full successor replies, the existing body
charge before Continue and its return after completion. Keep the
64 workers, original body limits, one-byte, partial and mixed
traffic, cold 10% growth allowance and startup plus 64 MiB peak
threshold. Report checked replies, client progress, server CPU
and latency separately. No warmup, barrier, extra settlement or
changes to the release tests. A miss leaves a candidate experimental.

**Keep the shipping code.** In both paired comparisons the
candidate reduced mixed peaks and eliminated every observed
large remap in the one-worker trace. It still failed both
64-worker mixed starts and both partial starts. The
[earlier failures](../visit/) and the [release requirement](https://github.com/davidfowl/wirelab/issues/9)
remain open.

## Which reservation changes?

The [listener](https://github.com/davidfowl/wirelab/blob/4aec035c/src/rattle/src/lib.rs#L1261-L1340)
charges a buffered fixed body its declared size and a chunked
body the route's decoded limit before sending 100 Continue. Resume
reuses the charge and can restore an unfinished body or reply.
The [disposable patch](charged.patch) passes the same byte count to
the collector. No cache, global trim, timer, barrier, new credit
counter or change to parking. The benchmark still uses the
unmodified [soak adapter](https://github.com/davidfowl/wirelab/blob/4aec035c/src/rattle/checks/soak.rs).

The [pinned heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L20)
serves requests through 258,048 bytes from thread heaps. The
candidate keeps geometric growth up to that point, capped at the
larger of eight and the charge. It reserves the charge once on
*accepted* byte 258,049, for either framing. Direct reads keep
the ordinary 8 KiB minimum and 64 KiB maximum. They need enough
unused capacity to hold the full offer. Otherwise the ordinary
reader supplies a slice, possibly incurring an extra read and
copy. Before handing off an incomplete body the
[direct path](https://github.com/davidfowl/wirelab/blob/4aec035c/src/rattle/src/request_body.rs#L146-L161)
truncates its speculative resize to the returned count, zero on
a park.

[Charged.lean](Charged.lean) starts with an empty vector, assumes
validated lengths, unchanged charge on resume, no other writer
and successful [exact reservation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/growing.rt#L14-L37)
with a minimum of eight. Under those assumptions it proves the
capacity bound after any accepted sequence and that a direct read
cannot grow the vector, even temporarily. It does not prove anything
about physical pages, allocation failure or which worker resumes.

* At 8,193 bytes, an 8,192-byte vector can grow to 16,384.
  The [previous fixed experiment](../compact/) could retain
  4 MiB there and [staging](../prefix/) could hold 258,048 bytes.
* Through 258,048 accepted bytes capacity stays within twice
  the received content, apart from the eight-byte minimum.
* At 258,049 bytes a 4 MiB reservation costs about 16.25 times
  that prefix in vector capacity. With the
  [library maximum](https://github.com/davidfowl/wirelab/blob/4aec035c/src/rattle/src/message.rs#L12)
  of 16 MiB the ratio reaches 65.02. A later park can keep it.
  Holding that much credit does not make an early allocation cheap.
  No 16 MiB native result is inferred from the arithmetic.

The [existing TLC model](../room/eight/refund/parked/model/)
covers the ledger for two requests, one worker and both completion
orders. The original successful schedule leaves one byte of a
fixed upload and one byte of a chunk terminator pending. A third
upload sees a 503 while both grants are held. The
[driver](../room/eight/refund/parked/capture.py) also checks a
four-worker listener, payload checksums, successors and shutdown.
[Replay](check.py) compares observed credits with the independent
[Lean calculation](../room/eight/refund/parked/Credit.lean).
These projections assume finite visits, eventual completion, room
for the waiting connections and no unrelated updates. They omit
slow reply eviction, cancellation, allocator retention and timing.
The [reply-owner checks](https://github.com/davidfowl/wirelab/issues/291)
are a separate obligation.

## What is visible in a native worker?

[The probe](maps.py) starts a fresh one-worker process per framing
and traces TCP reads and map operations under strace. A single
connection sends eight POSTs, each paired with a pipelined credit
query. It checks each length and checksum and the full 4 MiB
balance before sending the next pair. The payloads are 1, 8,192,
8,193, 129,024, 129,025, 258,048, 258,049 and 4,194,304 bytes,
first with fixed lengths, then one chunk, then chunks of at most
4 KiB. Each listener drains after EOF. The archive includes
positive TCP read offers and lengths plus mapping operations at
cumulative read offsets. No socket names or addresses are saved.

[Visit.lean](../visit/Visit.lean) and [replay](../visit/replay.py)
constrain non-8 KiB offers to valid direct payload ranges. An
8 KiB offer can come from either path. The summaries retain large
mapping requests divisible by the pinned
[512 KiB unit](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L23).
A map size can exceed the vector request because of alignment,
metadata and rounding. The syscall stream observes the worker as
a whole. It cannot identify which object owned a mapping, expose
reuse without syscalls or prove how much became resident. An
offset counts all received framing and credit bytes, even those
the application has yet to consume.

The charged projection checks two necessary conditions against these
reads. When the buffer has drained, a non-8 KiB offer that starts
with at most 258,048 payload bytes already received must fit below
that ceiling (theorem `belowGate`). And the first whole-unit
mapping cannot precede reception of the last data byte of the
258,049-byte pair. That position excludes the terminating chunk
and the credit query. Neither test can recover the application's
exact consumption point. A duplicate qualifying map could belong
to a different object and can pass the summary.

### Which work disappeared?

Each native arm checked 24 payloads and 24 credit successors
(14,966,532 received wire bytes). Both ordinary fixed and
single-chunk listeners made their first whole-unit map request
after 131,072 wire bytes of the 258,048-byte pair. With blocks
of at most 4 KiB, that offset within the pair was 139,264.
The candidate first requested a whole unit on the next pair,
after receiving the 258,049-byte payload.

| Framing | Ordinary reads | Candidate reads | Ordinary map and remap sizes in KiB | Candidate maps in KiB |
|---|---:|---:|---|---|
| Fixed | 101 | 138 | 512 → 1024 → 2048 → 4096 → 8192 | 512 and 4608 |
| One chunk | 101 | 138 | 512 → 1024 → 2048 → 4096 → 8192 | 4608 |
| 4 KiB chunks | 615 | 616 | 512 → 1024 → 1536 → 2560 → 4608 | 4608 |

All twelve observed remaps disappeared. The tradeoff includes
37 more socket reads in each of the first two cases and another
2,097,136-byte map in each listener, outside the whole-unit
summary. Each candidate worker recorded one unmap of that size.
These point observations do not explain retained RSS after
requests visit different workers.

The [negative controls](test_collect.py) feed the new projection
the ordinary traces. They detect early mapping for all three
framings and a direct offer across the boundary in both large
contiguous bodies. The four-worker and one-worker grant probes
each passed in both completion orders on both builds. TLC
visited 27 distinct states per order and caught all five
intentional faults (early refund, second debit, second Continue,
missing refund and duplicate refund). Codex root independently
repeated the ordinary capture on 81d5d991 with the same executable,
first whole-unit offsets, remap counts, read counts and four
grant rows. Later remap offsets varied for 4 KiB chunks.
The [independent candidate capture](review/) on the same binary
also passed both offer and mapping projections and all four
grant checks. Reads varied to 145, 149 and 633. Non-8 KiB
offers rose from 178 to 194. The second fixed map moved from
wire offset 1,053,269 to 1,056,341. Sizes and absence of remaps
held. This was a repeat on the same executables, without a
second build or an independent timing comparison.

## Does a smaller mapping recover between bursts?

The [unchanged finite workloads](../allocation/measure.py) use 64
workers, 32 MiB of credit and the 4 MiB route limit. For each
workload start the two executables in both orders. Tiny and
partial each run three periods with 48 checked replies per period.
Partial holds eight grants with one decoded byte on each before
finishing the full uploads. Mixed runs two five-second periods
per start. Compare the first quiet RSS with the maximum later
quiet RSS. Include the original and sampled peaks, with no extra
settling. The live command exited 1. See
[attempts](work/attempts.csv) and [periods](work/samples.csv).

| Load | Build | Replies | Quiet KiB | Growth | Peak / plan KiB | Server µs/reply | GET p99 ms | Driver CPU / runnable wait ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| tiny | ordinary | 144 | 3704 → 4192 | 13.2% | 4192 / 66948 | 2061.5 | 423.37 | 473 / 171 |
| tiny | charged | 144 | 3652 → 3916 | 7.2% | 3916 / 67220 | 1122.9 | 30.95 | 85 / 49 |
| tiny | charged | 144 | 3652 → 3976 | 8.9% | 3976 / 67216 | 1401.4 | 356.45 | 376 / 219 |
| tiny | ordinary | 144 | 3700 → 3876 | 4.8% | 3876 / 67216 | 1939.2 | 220.68 | 259 / 87 |
| partial | ordinary | 144 | 29852 → 47080 | 57.7% | 47080 / 67216 | 5886.0 | 27.77 | 409 / 101 |
| partial | charged | 144 | 40564 → 46976 | 15.8% | 46976 / 67200 | 5820.9 | 61.85 | 455 / 169 |
| partial | charged | 144 | 40688 → 46492 | 14.3% | 46492 / 67224 | 4544.9 | 50.09 | 288 / 287 |
| partial | ordinary | 144 | 31300 → 48748 | 55.7% | 48748 / 67216 | 5267.9 | 21.3 | 174 / 241 |
| mixed | ordinary | 11154 | 61144 → 80468 | 31.6% | 80468 / 67216 | 1091.6 | 174.74 | 5577 / 4199 |
| mixed | charged | 13396 | 64632 → 68376 | 5.8% | 68376 / 67220 | 917.0 | 138.88 | 5545 / 4442 |
| mixed | charged | 17364 | 54740 → 60912 | 11.3% | 60912 / 67220 | 724.7 | 79.87 | 5190 / 4681 |
| mixed | ordinary | 10250 | 66352 → 82592 | 24.5% | 82592 / 67216 | 1314.4 | 176.94 | 5444 / 4474 |

Every partial start exceeded 10% growth. Much of the apparent
improvement came from a higher first quiet reading, about 40 MiB
versus 29–31 MiB. The candidate also had higher partial GET p99 in
both orders. Tiny had one ordinary growth miss and a latency
reversal. Under mixed traffic the first candidate start missed
peak by 1,156 KiB. Its second start stayed below plan but missed
growth at 11.3%. Each ordinary mixed start missed both. A smaller
maximum in one run cannot offset another run's failure.

All 32 periods returned full credit. Across the twelve starts
there were 53,316 checked replies, 449 refusals, 238 cuts, 4,580
resets and zero observed reply errors. Each steady mixed client
completed at least 199 GETs per period. The slowest mixed GET
took 618.31 ms on the candidate. Server CPU covers process
lifetime divided by checked replies. Each p99 is the highest
period value. The driver figures come from the active client
thread's scheduler counters. The timed mixed work varied by
start and client runnable wait exceeded four seconds per start.
This shared host used CPUs 2–4 under the timing lock. Two starts
per arm with both candidate launches in the middle of the series
cannot establish a general speedup or sustained qualification.

## Alternatives and scope

The [existing pinned comparison](../../../../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need)
describes nginx [spilling to disk](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/http/ngx_http_request_body.c#L562-L590)
and Kestrel [pausing a sender](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/test/FunctionalTests/MaxRequestBufferSizeTests.cs#L115)
when streaming input is full. Neither policy delivers the full
buffered byte vector required by this route. Accepting a streaming
body instead would change the handler and available workers.
This comparison reuses the source notes only. No other server
was run or given the Rattle heap rule. Blood and C# retain their
own memory checks. Streaming, reader-only visits and GETs do
not use the patched collector.

## Reproduction

Use Linux x86-64, strace with socket decoding and the native
Rattle compiler at 3237c149. The comparison starts at
[4aec035c](https://github.com/davidfowl/wirelab/commit/4aec035c2a01f494cace4f152b10883e185b60a0)
with fresh listener builds for both arms. For full Bazel builds
from a checkout with tools beside it, run the following.

```bash
source env.sh
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in ordinary charged; do
    mkdir "$out/$arm"
    git archive 4aec035c src/rattle | tar -xC "$out/$arm"
    if [ "$arm" = charged ]; then
        git -C "$out/$arm" apply "$PWD/$d/parked_collect/charged.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$out/$arm/src/rattle/bazel-bin/soak"{,.verdict}
done
```

The recorded build replayed the [previously audited Bazel graph](../size_class/)
from 561e1983, with the graph checked against each new tree.
The graph SHA-256 was
`03141bd745c1fff1608d265e9e718aaf745fac77ee482d09dae40c92235ec4ce`.
The unchanged component libraries were reused after source comparison.
The native http11 library ran from Interface through Typing in each
tree. The soak target ran Bodies, Theorem, Verdict and Publish.
Both binaries had to match their own verdict byte for byte before
and after use. This trusts the cached dependencies, graph extraction
and pinned compiler.

Use a private network namespace if available. This host used distinct
loopback ports instead. These are finite diagnostics. Live checks
return a nonzero status on a missed limit. Replay checks the archive
and preserves its misses.

```bash
mkdir "$out/run"
for arm in ordinary charged; do
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    python tools/netns.py python -B -m "$m.parked_collect.maps" --capture "$exe" >"$out/run/$arm.jsonl"
    python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$exe" >"$out/run/$arm-credit.jsonl"
done
python tools/netns.py python -B -m "$m.parked_collect.check" "$out/run" --capture \
    "$out/ordinary/src/rattle/bazel-bin/soak" "$out/charged/src/rattle/bazel-bin/soak"
python -B -m "$m.parked_collect.check" "$out/run"
```

Run the archived checks separately.

```sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
lean -DwarningAsError=true "$d/parked_collect/Charged.lean"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m "$m.parked_collect.check"
python -B -m unittest "$m.parked_collect.test_collect" "$m.visit.test_visit" "$m.allocation.test_replay"
```
