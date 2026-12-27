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

### Eight workers, six held uploads

All [16 launches](held/) finished 5,184 counted responses without
errors. In every wave, six paused uploads remained unfinished through
all 20 checked GETs. The ordinary collector missed cold growth in
eight of eight launches, the candidate in zero. The eight-worker
peak allowance (empty plus 36 MiB) caught five ordinary launches
and no candidate. The original empty plus 64 MiB limit caught none.
**The capture exited 1.** Both arms remain in the archive.

Medians of four launches each. Growth compares the larger of the
second and third quiet readings to the first. CPU uses the server
process lifetime per counted response. GET p99 is the largest period
p99, which is the maximum for a period of 60 requests.

|Body|Collector|Last quiet KiB|Growth %|Peak KiB|CPU µs|GET p99 ms|
|---|---|---:|---:|---:|---:|---:|
|Fixed|Ordinary|38,982|27.75|38,982|3,681|5.84|
|Fixed|Fit|29,998|2.15|29,998|4,443|6.52|
|Chunked|Ordinary|41,574|33.95|41,574|4,015|12.09|
|Chunked|Fit|28,296|1.00|28,296|3,973|9.05|

Every pair favored the candidate on quiet RSS, growth and peak.
Six pairs cost more server CPU per response and five had a worse
GET tail. For each interval below take the median within a launch
then across launches. Scheduling is the delay before the client
starts to write. Dispatch includes the write, transport and
server wait. Send is the interval from server dispatch to the
start of the reply. Trigger timing includes waiting to release the
GETs. The medians need not sum.

|Body|Collector|Scheduling µs|Dispatch µs|Send µs|Send to header µs|Trigger to verified ms|
|---|---|---:|---:|---:|---:|---:|
|Fixed|Ordinary|330|302|1.44|351|37.14|
|Fixed|Fit|468|445|1.33|329|33.94|
|Chunked|Ordinary|294|551|1.34|377|44.00|
|Chunked|Fit|590|278|1.38|425|43.59|

Reviewer Codex `root` reran [Fit.lean](Fit.lean) and independently
reproduced the entire capacity CSV at 30890767 on the same two
binaries, including checksums and refunds. The held measurements ran
on loopback on CPUs 2–4. A concurrent #235 compiler experiment on CPU 0
ended partway through the capture. These processes shared the host.
Timing may include interference. There is no sustained release run here.

### What changed when the upload connections rotated?

The [eight-worker control](../room/eight/) alternates builds,
inverts the order on a second visit and includes one-byte chunked
uploads. It probes before the eighth grant, sends all bodies after
Continue and issues 20 GETs per wave without the six pauses. Every
launch covers three periods of three waves. No cleanup or settling
step was added. [All 20 launches](turnover/) counted 6,480 successful
responses, no traffic errors, four tiny passes and no +64 MiB miss.
Capture exited 1. The earlier measurements on the held schedule alone
would have missed five failing candidate launches.

|Full-size starts|10% growth misses|+36 MiB misses|Median last quiet KiB|Median server µs/reply|Worst GET ms|Median driver CPU / wait ms|
|---|---:|---:|---:|---:|---:|---:|
|Ordinary (baseline)|7/8|6/8|46,530|4,908|74.59|514 / 268|
|Fit (bounded)|4/8|3/8|37,270|4,284|54.76|598 / 316|

All three candidate peak misses were fixed uploads. The excesses
were **8, 4 and 152 KiB** in launch order. Both rotating chunked
starts missed growth, from 24,196 to 32,408 KiB and from 23,928
to 32,396 KiB. The samples do not identify how many mappings were
alive together. One allocation class does not ensure the same
resident high-water mark in each period. Driver runnable wait is a
separate schedstat measurement across the active windows. This test
does not join individual GETs to the server clock.

```sh
python tools/netns.py python -B -m "$m.room.measure" "$ordinary" "$out/turnover" --bounded "$fit" --eight
t=bench/soak/rattle/worker_recovery/size_class
python -B -m "$m.room.replay" "$t/turnover" --sha256 "$(head -1 "$t/sha256")" --bounded "$(tail -1 "$t/sha256")" --eight --lean
```

### Follow-up criterion before collecting a third arm

The fit collector by itself still missed on socket turnover.
Add the [last refund policy](../room/eight/refund/) to the fit build
using [one more disposable patch](refund.patch). Expect less quiet RSS
growth after synchronized rounds when the atomic refund that restores
the full budget belongs to a 4 MiB body. Leave smaller bodies, faults
before completion and tiny chunked bodies unarmed. Expect no benefit
while credit remains in use. Recheck the same limits and keep every
miss. The release is global to the allocator and may cost unrelated
threads more page faults. Treat that as a deployment risk.

The patch only arms a completed upload whose length and charge
are both 4 MiB. For that charge the new Lean lemma equates
`prior == total - charge` with the [atomic refund guard](../room/eight/refund/Refund.lean).
Assume a validated total at least as large as the charge and the
existing single refund per grant. The [two-worker model](../room/eight/refund/model/)
gave 85 states each for full, tiny and disabled. TLC kept the five
counterexamples for a wrong owner, using a later balance, charging a
tiny body as full, refund before all grants and overlapping arrivals.
The [grant ordering model](../room/eight/model/) had 86 distinct
states at 8 workers and 7 grants, 137 at 9 and 8, and reproduced the
8 and 8 deadlock. These models do not prove that the patch executes
a release, nor what it returns.

```sh
lean -DwarningAsError=true "$d/room/eight/refund/Refund.lean"
python -B -m "$m.room.eight.model.check"
python -B -m "$m.room.eight.refund.model.check"
```
