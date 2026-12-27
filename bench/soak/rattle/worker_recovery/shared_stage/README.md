# Can a shared mapping replace worker-local staging?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous collector](../parked_collect/)

**Both mixed starts passed on the new collector.** In the same
series both ordinary starts missed growth and peak. The live
comparison still exited 1. One partial and one tiny candidate
start missed the 10% quiet rule and tiny CPU costs increased.
Keep the patch experimental.

## Expected behavior before measurement

Keep the ordinary owning handler, RFC 9112 §§6.3 and 7.1 fixed
and chunked decoding, §9.3 sequential reuse, the 8 KiB reader
and the existing shared body charge through the last reply.
No new cache, release, barrier or wait. After 32 KiB of accepted
input and only for larger grants, reserve at most the space in
one 512 KiB shared heap mapping. Use the complete charge once
that stage fills. A read that parks before accepting any more
data must never grow this vector.

Keep the original cold 10% growth, startup plus 64 MiB peak,
64 workers, 32 MiB budget, 4 MiB route limit, tiny, partial and
mixed work, deadlines, per-client progress, CPU and latency.
Preserve earlier misses and withhold promotion on any miss.

## Why this split?

The [last experiment](../parked_collect/) waited for 258,049
accepted bytes before committing the charged amount. It avoided
remaps, but the 64-worker listener retained too much between
bursts. In particular a full upload could visit many small
allocation classes on a worker before crossing into shared storage.
Try bypassing those classes without adding a pool or holding a lock.

The [pinned Rattle heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L20)
uses thread heaps through 258,048 bytes. Its [large allocations](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L266-L314)
use a [512 KiB mapping unit](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/size.rt#L23).
Subtracting 64 bytes of alignment and 32 bytes of header leaves
524,192 bytes. A vector of that size can stay within one new
unit. Actual room depends on alignment. Freed blocks can be
[kept and shared](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt#L4-L19)
or [remapped on growth](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/growing.rt#L17-L45).
There is no second cache in the listener. Each live vector still
has one owner, including on resume and in the application.

Apply [shared.patch](shared.patch) over [charged.patch](../parked_collect/charged.patch).
Only the accepted-slice growth rule differs between those two.
The known fixed length, or the chunked route's decoded limit,
was charged before 100 Continue. For a charge through 258,048
bytes keep the geometric policy capped at the charge with
eight slots minimum. For larger grants the 32 KiB breakpoint
is the smallest power of two allowing 524,192 slots at less
than 16 times the next accepted length.

| Accepted bytes | Known fixed 300,000 | Chunked with 4 MiB limit |
|---|---:|---:|
| 32,768 | 32,768 | 32,768 |
| 32,769 | 300,000 | 524,192 |
| 300,000 | 300,000 | 524,192 |
| 524,192 | outside body | 524,192 |
| 524,193 | outside body | 4,194,304 |

The table assumes those exact lengths are reached. A short read
may skip a row. A small chunked prefix can still cost nearly
sixteen times its length in capacity. A fixed body with a
258,048-byte charge can still grow through the thread classes.
This design targets large grants only. GETs and streaming
handlers bypass it. The [existing comparison](../../../../../spec/CONNECTIONS.md#how-much-memory-does-a-server-need)
describes why nginx spilling to disk and Kestrel's streaming
backpressure do not provide this handler's owned byte vector.
These are pinned source notes only. No upstream runtime,
Blood or C# code changed or supplied a baseline.

## Which claims can we check?

[Stage.lean](Stage.lean) models the patch's exact
`reserve_exact(target - len)` and geometric minimum. It assumes
validated lengths, no overflow, the same charge on each resume
and successful allocation at the requested capacity with eight
as minimum. Under these assumptions the vector stays within
max(8, charge). Through 4 MiB it also stays within max(8, 16
times accepted length). Through 16 MiB it stays within max(8,
33 times length). A 524,193-byte prefix with a 16 MiB grant
refutes the corresponding 32-times claim. This is capacity
arithmetic, without a 16 MiB listener result.

The direct path needs the full offer to fit. Its speculative
resize and truncate therefore cannot grow this vector even
when the read parks. The [source of the charge](https://github.com/davidfowl/wirelab/blob/a1b4e4ad/src/rattle/src/lib.rs#L1261-L1340),
transfer of unfinished requests and replies, and refunds are
unchanged. The [ledger model](../room/eight/refund/parked/model/)
checks two requests parked on one worker, an intervening refusal
and both completion orders, assuming stable charges, enough
room and eventual tails with weak fairness. It omits allocator
behavior, cancellation, slow replies and scheduling delay.
[Credit replay](../parked_collect/check.py) compares the two
native completion orders on one and four workers with Lean.

[The probe](probe.py) tests 11 lengths per framing on a fresh
one-worker process. Each fixed, single chunk or 4 KiB chunk
series includes a checksum and a pipelined credit successor
per upload. We use the [previous read-span projection](../visit/)
on every positive TCP read. Non-8 KiB offers must be inside
the contiguous payload. On the new collector the `offers`
theorem additionally excludes a direct offer crossing either
threshold when the charge exceeds 258,048. An 8 KiB direct
offer can still be mistaken for a refill.

For the new build the observed worker signature is exactly
one 512 KiB map followed by one remap to 4.5 MiB, counting
whole-unit maps and **all** remaps. Require the first and
second offsets to fit the relevant pair, including at least
the threshold-crossing byte. A fixed crossing through an
8 KiB refill permits up to 8,191 additional wire bytes.
For chunked bodies use pairs whose final data byte is exactly
the crossing byte. Exclude the trailing CRLF, terminator and
credit request from the lower bound. Fixed 524,193 can fit
an existing 512 KiB mapping with a 64-byte offset. Its full
remap is therefore checked during the last fixed pair, which
supplies 4 MiB.

The initial classifier at ae154947 checked the first map and
maximum size. It could miss a spurious intermediate remap
or a premature final remap. [Controls](test_stage.py) now
reject both and distinguish a short fixed charge from the
larger charge for an equal chunked payload. A smaller unrelated
map can still pass. Wire offsets include buffered input and
cannot identify exact application consumption. A qualifying
map might belong to a different object. This checks a syscall
signature on these fresh workers, not a universal allocator
guarantee or a proof of residency.

## What changed in the worker?

All three builds passed 33 upload pairs, spanning 18,609,408 TCP bytes
each. The four grant schedules per build passed. TLC visited 27 distinct
states for each completion order and rejected all five injected
faults (early refund, double debit, double Continue, omitted
refund and double refund). Ordinary means
shipping. Charged is the [prior collector](../parked_collect/).
Shared means the same collector with this single change.

| Framing | Ordinary positive reads | Charged | Shared | Ordinary remaps | Charged | Shared |
|---|---:|---:|---:|---:|---:|---:|
| Fixed | 133 | 231 | 170 | 4 | 0 | 1 |
| Single chunk | 133 | 197 | 164 | 4 | 0 | 1 |
| Chunks up to 4 KiB | 769 | 767 | 767 | 4 | 0 | 1 |

In the new build, first unit maps occurred at cumulative read
offsets 438,781, 74,140 and 74,270 bytes respectively. The full
remaps followed at 2,528,887, 2,004,773 and 2,008,636. The two
chunked traces also had one fewer 2,097,136-byte mapping each
than the previous collector. Fixed had the same three. A medium
fixed grant still uses thread storage. The captures
cannot assign a particular object to a map.

Codex root independently checked Stage.lean and the ordinary
replay on ae154947, then replayed 6a3371df and ran its five
tests from a separate archive. The [fresh shared capture](review.jsonl)
on the same executable also passes the stronger checks. It has
167, 165 and 781 positive reads. The fixed remap moved to
2,529,752. The other qualifying offsets and map sizes matched.
The suite now includes this capture and a control erasing the
partial growth miss. No independent rebuild or second timed run.

## Twelve fresh 64-worker starts

Use the original [tiny, partial and mixed workloads](../allocation/measure.py).
Tiny and partial each have three periods of 48 checked replies.
Partial keeps eight grants live with one decoded byte each before
finishing the uploads. Mixed runs two five-second periods. The
comparison starts in both orders, without warmup or extra
settlement. See the [attempts](work/attempts.csv) and
[periods](work/samples.csv). First quiet RSS is compared with
the maximum in later periods. Peak includes live sampling.
Server lifetime CPU is divided by checked replies. GET p99 is
the largest period p99. The last column uses scheduler counters
for the active client thread.

| Load | Build | Replies | Quiet KiB | Growth | Peak / plan KiB | Server µs/reply | GET p99 ms | Driver CPU / runnable wait ms |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| tiny | ordinary | 144 | 2948 → 4212 | 42.9% | 4212 / 67244 | 507.2 | 147.45 | 92 / 180 |
| tiny | shared | 144 | 3752 → 4708 | 25.5% | 4708 / 67220 | 1426.2 | 53.13 | 180 / 54 |
| tiny | shared | 144 | 3656 → 3956 | 8.2% | 3956 / 67220 | 1737.6 | 35.22 | 174 / 41 |
| tiny | ordinary | 144 | 3648 → 4072 | 11.6% | 4072 / 67216 | 824.2 | 17.75 | 66 / 16 |
| partial | ordinary | 144 | 29424 → 36588 | 24.3% | 36588 / 66920 | 3945.5 | 33.69 | 295 / 190 |
| partial | shared | 144 | 36952 → 38084 | 3.1% | 38084 / 67220 | 2915.4 | 28.13 | 181 / 253 |
| partial | shared | 144 | 29096 → 38504 | 32.3% | 38504 / 67068 | 2646.2 | 28.59 | 212 / 124 |
| partial | ordinary | 144 | 38912 → 59076 | 51.8% | 59076 / 67136 | 3667.8 | 28.24 | 259 / 48 |
| mixed | ordinary | 19628 | 76676 → 99076 | 29.2% | 99076 / 67140 | 709.3 | 88.46 | 6426 / 3350 |
| mixed | shared | 21696 | 47924 → 50220 | 4.8% | 50220 / 67220 | 707.5 | 105.48 | 7394 / 2295 |
| mixed | shared | 22042 | 43268 → 45264 | 4.6% | 45264 / 67220 | 720.3 | 63.75 | 7089 / 2786 |
| mixed | ordinary | 19294 | 86036 → 97596 | 13.4% | 97596 / 67216 | 826.0 | 68.36 | 7282 / 2789 |

In both orders mixed peaks fell by about half, while the new
build completed more replies. Mixed quiet growth stayed below
5%. At least 357 GETs completed per steady mixed client per
period. Across the twelve starts there were 83,812 checked
replies, 529 refusals, 240 cuts, 5,714 resets and zero observed
response errors. The slowest mixed GET took 500.9 ms. All
32 periods recovered the entire 32 MiB credit.

The first mixed p99 increased and the second decreased. The
partial starts both settled near 38 MiB on the new collector,
but the lower first reading turned one into a growth failure.
Tiny uploads never need this stage and yet cost more CPU on
both new launches. The client also spent 2.3–3.4 seconds
runnable but off CPU per mixed start. Work differed across
timed periods. The two middle starts used the candidate on a
shared host, pinned to CPUs 2–4 under the timing lock. These
figures do not establish a speedup or deployment qualification.
The earlier [turnover failures](../size_class/) remain relevant.

## Reproduce on Linux x86-64

Use native Rattle at 3237c149. [a1b4e4ad](https://github.com/davidfowl/wirelab/commit/a1b4e4adfe96db886d646ab71fc611b3a6f87640)
and 4aec035c have the same src/rattle tree
`da4732ba31fa066cde30adc8c03626357a8a0e5d`.
The first two executables reuse the [previous native builds](../parked_collect/#reproduction)
unchanged. The new executable used a fresh copy at a1b4e4ad
with the two patches applied in order. The same audited graph
ran native http11 Interface through Typing, then soak Bodies
through Verdict and Publish. This trusts the cached toolchain,
graph extraction and unchanged component libraries. The binary
must match its verdict before and after use.

| Arm | SHA-256 |
|---|---|
| Ordinary | `381c55a07616e2c84168de3507d9e534f77a713acfbe5017b228dad88a15baf2` |
| Charged | `9b441a7c18b55313d7d7123d91b231bc368a85c332705feaed2d5a0c97ef4e8f` |
| Shared | `ea01b62b7f5081bd4635da33aa1ee057f6e018f5739a0637f51ba6ff638f4563` |

For full Bazel builds, with tools beside the checkout, use the
following. The captures require strace with descriptor decoding.
Use the launcher when available. This host used dedicated loopback
ports because namespaces were unavailable.

```bash
source env.sh
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
mkdir "$out/run"
for arm in ordinary charged shared; do
    mkdir "$out/$arm"
    git archive a1b4e4ad src/rattle | tar -xC "$out/$arm"
    if [ "$arm" != ordinary ]; then
        git -C "$out/$arm" apply "$PWD/$d/parked_collect/charged.patch"
    fi
    if [ "$arm" = shared ]; then
        git -C "$out/$arm" apply "$PWD/$d/shared_stage/shared.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
    python tools/netns.py python -B -m "$m.shared_stage.probe" --capture "$exe" >"$out/run/$arm.jsonl"
    python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$exe" >"$out/run/$arm-credit.jsonl"
done
python tools/netns.py python -B -m "$m.shared_stage.check" "$out/run" --capture \
    "$out/ordinary/src/rattle/bazel-bin/soak" "$out/shared/src/rattle/bazel-bin/soak"
python -B -m "$m.shared_stage.check" "$out/run"
```

The live comparison exits 1 on a missed limit. Offline replay
checks the archive and retains failed outcomes.

```sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
lean -DwarningAsError=true "$d/shared_stage/Stage.lean"
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m "$m.shared_stage.check"
python -B -m unittest "$m.shared_stage.test_stage" "$m.parked_collect.test_collect"
```
