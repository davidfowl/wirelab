# Can the collector stay in one large allocation class?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous collector](../last_growth/) · [Held traffic](../progress/)

## Expected behavior before measurement

Keep the charge through the complete response, including when an
upload changes workers. Under RFC 9112 §§6.3, 7.1 and 9.3, complete a
fixed or chunked body exactly once and reply to its successor on the
same connection. A one-byte chunk still costs 4 MiB of credit here.
It should never cause a request for 4 MiB of vector capacity.

When a request for new space would double the byte vector past the
[pinned Rattle heap's 258,048 byte small block limit](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L17-L20),
reserve exactly the charged capacity once, for limits up to 4 MiB.
Leave larger limits alone. Use the same rule for an append and for a
direct socket read, even one that parks before receiving bytes. Keep
the ordinary read windows, deadlines, ownership and scheduler.

The goal is to reduce intermediate large mappings across workers
and keep full uploads in one [shared allocator class](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/kept.rt#L4-L19).
The allocator can keep mappings. Neither a capacity bound nor a credit
refund implies a bound on process RSS.

Compare four paired orders with the [held final byte](../progress/#do-gets-run-under-the-same-load-in-separate-processes)
schedule. Preserve the original 10% cold growth, both peak limits,
20 small GETs in each wave, two-second limit and all error counts.
Report CPU and measured request timing separately from client scheduling.
Reject a production change if misses remain.

## Reproduce on Linux x86-64

Use the pinned native compiler. Apply just the server timestamps from
[trace.patch](../progress/trace.patch) to both builds. The ordinary
worker never runs the idle or guard patches. Both include the
[capacity route](probe.patch), used only in a separate socket test.
Only the second library changes the [collector](fit.patch). Compare
each executable to its own verdict before and after use.

```sh
source env.sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in ordinary fit; do
    mkdir "$out/$arm"
    git archive 561e1983 src/rattle | tar -xC "$out/$arm"
    git -C "$out/$arm" apply --include=src/rattle/src/lib.rs "$PWD/$d/progress/trace.patch"
    git -C "$out/$arm" apply "$PWD/$d/size_class/probe.patch"
    if [ "$arm" = fit ]; then
        git -C "$out/$arm" apply "$PWD/$d/size_class/fit.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$out/$arm/src/rattle/bazel-bin/soak"{,.verdict}
done
ordinary="$out/ordinary/src/rattle/bazel-bin/soak"
fit="$out/fit/src/rattle/bazel-bin/soak"
lean -DwarningAsError=true "$d/size_class/Fit.lean"
python -B -m "$m.room.eight.refund.parked.model.check"
python tools/netns.py python -B -m "$m.size_class.capacity" --capture "$ordinary" "$fit" > "$out/capacity.csv"
python tools/netns.py python -B -m "$m.size_class.compare" "$out/held" --capture "$ordinary" "$fit"
```

These are finite regression trials. A capture exits 1 on a missed
limit. Replay checks the data and reports misses even when validation
succeeds. The comparison uses four pairs crossing arm and framing order.

## What can a capacity test establish?

The [heap](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L324-L330)
dispatches byte allocations through 258,048 bytes to the thread heap.
A [growing vector](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/buffer.rt#L189-L231)
needs at least eight slots and otherwise asks for the larger of
twice the old capacity and the new size. The [exact operation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/alloc/src/vec/growing.rt#L14-L37)
can request just the final charge. This differs from the
[fixed-length-only cap](../last_growth/), which waits for the last
growth and leaves chunked uploads alone.

[Fit.lean](Fit.lean) covers both a buffered append and a direct read
before the worker knows how many bytes will arrive. Assume an empty
vector, no other growth sites, valid offers within the remaining charge,
successful allocation and the pinned capacity rules. At most one exact
reservation can occur. Above the small limit every complete body in
scope ends with capacity equal to its charge. The model allows any
finite number of zero-byte parks. It cannot show which pages the
allocator reuses or releases, or whether the compiler follows the model.

The [existing parked upload model](../room/eight/refund/parked/model/)
covers a single worker, two incomplete uploads, one extra admission
probe and both completion orders. With weak fairness of the aggregate
step, TLC found 27 distinct states in each order. It reproduced each
counterexample for early refund, repeated debit, repeated grant, omitted
refund and double refund. It abstracts away allocation sizes.

[Capacity records](capacity.csv) come from one worker. Every length
uses two requests with identical input. One reports final capacity,
the other checks a checksum. Both are followed by a GET that must
observe full credit on that same connection. The chunked probe sends
4 KiB chunks for the buffered path. The fixed case allows larger
direct reads. A 4 MiB fixed upload finished with 8,384,704 slots in
the ordinary build and 4,194,304 in the candidate. **With 258,047
chunked bytes the cost reversed.** Capacity rose from 262,144 to
4,194,304. Both one-byte probes ended with eight slots. Requesting
capacity does not mean all these pages became resident.

For each [ordinary](ordinary-credit.jsonl) and [candidate](fit-credit.jsonl)
build, a separate [credit check](../room/eight/refund/parked/) ran
both finish orders on one and four workers. The 64 KiB fixed body
and 96 KiB chunked body remain below the new allocation boundary.
These small controls test reservation, refusal, resume and refund
on the same binaries. The 4 MiB timing cases exercise the new path.

[Controls](test_fit.py) require the ordinary and candidate digests to
differ, the marked GETs to stay within the pause, and the final large
capacity to match the declared size or decoded limit. Reviewer root
found a one-byte capacity of one passed the initial check. It now
requires the pinned eight-slot minimum. The separate checksum closes
one gap but cannot detect corruption on the capacity request alone.
A vector that grows twice and ends at the right size can still pass.

### Replay and limits

```sh
source env.sh
m=bench.soak.rattle.worker_recovery
python -B -m "$m.size_class.capacity"
python -B -m "$m.size_class.compare"
python -B -m unittest "$m.size_class.test_fit" "$m.progress.test_progress" "$m.progress.test_overlap" "$m.last_growth.test_growth"
# The credit records were captured on each built adapter with
# python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$binary"
```

The [digests](sha256) identify diagnostic executables. On this host
Bazel generated the graph at 561e1983. The [audit](../../../../../evidence/check-rattle-plan.py)
passed. Both builds reused cached dependencies from 724a2c77 with
matching source trees for chain, clock, declaration, framing, lines,
outbound, reset and upgrade. Both reran native library and adapter
actions through verdict and publication with Rattle 3237c149.
Each binary matched its own verdict. This is a development rebuild.
The compiler, cached outputs and extraction remain trusted.
