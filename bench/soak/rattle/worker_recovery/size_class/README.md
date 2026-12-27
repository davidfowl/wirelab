# Can the collector stay in one large allocation class?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) ·
[Previous collector](../last_growth/) · [Held traffic](../progress/)

**Keep the shipping collector unchanged.** The ordinary build missed
all eight held-upload growth checks. The fit collector cleared them
but missed five of eight full-size starts under turnover. Adding
cleanup or waiting for actual fixed bytes also left misses. The
records below retain each comparison and its own control. This is
native diagnostic evidence for #257. The ordinary shipping build,
mixed-traffic checks and [long-term qualification](https://github.com/davidfowl/wirelab/issues/9)
remain necessary.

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
[trace.patch](../progress/trace.patch) to every build. The ordinary
worker never runs the idle or guard patches. All include the
[capacity route](probe.patch), used only in a separate socket test.
All but the first library change the [collector](fit.patch). Compare
each executable to its own verdict before and after use.

```sh
source env.sh
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
d=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in ordinary fit refund accepted; do
    mkdir "$out/$arm"
    git archive 561e1983 src/rattle | tar -xC "$out/$arm"
    git -C "$out/$arm" apply --include=src/rattle/src/lib.rs "$PWD/$d/progress/trace.patch"
    git -C "$out/$arm" apply "$PWD/$d/size_class/probe.patch"
    if [ "$arm" != ordinary ]; then
        git -C "$out/$arm" apply "$PWD/$d/size_class/fit.patch"
    fi
    if [ "$arm" = refund ] || [ "$arm" = accepted ]; then
        git -C "$out/$arm" apply "$PWD/$d/size_class/refund.patch"
    fi
    if [ "$arm" = accepted ]; then
        git -C "$out/$arm" apply "$PWD/$d/size_class/fixed.patch"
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
CSV replay verifies the reported capacities and digests. Only a live
run checks the returned body checksum and both credit probes.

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
passed. All four builds reused cached dependencies from 724a2c77 with
matching source trees for chain, clock, declaration, framing, lines,
outbound, reset and upgrade. All four reran native library and adapter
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

Use the third build with the exact same collector and an armed
reservation only on full 4 MiB uploads. Compare it to the fit
build to isolate the release policy. For the capacity probe use
the ordinary comparator as before.

```sh
refund="$out/refund/src/rattle/bazel-bin/soak"
python tools/netns.py python -B -m "$m.size_class.capacity" --capture "$ordinary" "$refund" >"$out/refund.csv"
python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$refund" >"$out/refund-credit.jsonl"
python tools/netns.py python -B -m "$m.room.measure" "$fit" "$out/turnover-refund" --bounded "$refund" --eight
python tools/netns.py python -B -m "$m.size_class.compare" "$out/held-refund" --refund --capture "$fit" "$refund"
```

### What did the last refund buy?

The [third executable](refund/sha256) gave identical capacity
numbers at all [20 probes](refund/capacity.csv) and passed both
[parked upload orders](refund-credit.jsonl). Each pairing below
uses fit as its own control. These are separate launches from the
first comparison.

With [socket turnover](refund/turnover/) the driver exited 1. The
guard cut median last quiet RSS by 87% but did not consistently
control peaks or growth. Twenty starts counted 6,480 successful
responses including the four tiny controls. No +64 MiB miss.

|Full-size starts|10% growth misses|+36 MiB misses|Last quiet KiB|Peak KiB|Server µs/reply|Worst GET ms|Driver CPU / wait ms|
|---|---:|---:|---:|---:|---:|---:|---:|
|Fit (baseline)|4/8|1/8|33,650|33,650|5,491|104.19|806 / 259|
|Fit with refund (bounded)|2/8|1/8|4,352|37,348|5,958|86.73|609 / 261|

Values other than counts and worst GET are medians. Both rotating
fixed visits with the guard missed growth. Start 2 went from
4,784 to 5,264 KiB, **10.033%**. The rounded replay prints 10.0%.
The unrounded check correctly fails. Its sampled peak exceeded
38,060 KiB by 4 KiB. Start 17 grew from 4,756 to 5,252 KiB.

On the [held schedule](refund/held/) all 16 starts passed. The
[client order](../room/eight/refund/interval/measure.py) holds at
least one unfinished one-byte request with a 4 MiB charge during
every full upload. Each full refund therefore still leaves credit
in use. Only the final tiny request can restore the budget. It
cannot arm the guard. [Lean](Fit.lean) checks the implication under
that ordering. The six credit samples per wave are consistent with
it. This build does not count release calls.

The [5,184 checked responses](refund/held/) included 2,880 GETs
inside six simultaneous pauses. No traffic errors. The worst
period GET p99 rose in six of eight pairs, including the chunked
median from 4.17 to 7.03 ms. Chunked median scheduling delay fell
455 to 365 µs while client entry to server dispatch rose 477 to
535 µs. Fixed median scheduling delay rose 291 to 397 µs and entry
to dispatch rose 344 to 478 µs. The guard is expected to be
inactive here. This variation makes a claim of causality unsafe.

Reviewer Codex `root` independently replayed the earlier 20-start
turnover series from f8e218be including the Lean assignment check
and reviewed the refund guard against the lemma.

```sh
python -B -m "$m.room.replay" "$t/refund/turnover" --sha256 "$(head -1 "$t/refund/sha256")" --bounded "$(tail -1 "$t/refund/sha256")" --eight --lean
python -B -m "$m.size_class.compare" --refund
```

### Fixed bodies after a park

Before the fourth build, the rotating fixed-length schedule still
missed 10% growth on both visits with the refund guard. Test a
[fixed-only change](fixed.patch) on top of that guard. The aim is to
avoid the small intermediate vectors without reserving a large block
on an empty read. The [previous last-growth rule](../last_growth/)
already waited for the final doubling. This time when known length
exceeds 258,048 bytes but is at most 4 MiB, and existing capacity is
at least 64 KiB, use the buffered read for an offer that would
outgrow the vector. Reserve the declared charge only if the bytes
actually received no longer fit. Keep direct reads while there is
room. Leave chunked and smaller fixed behavior unchanged.

The new cases in [Fit.lean](Fit.lean) show that on the eligible
fixed path an offer of up to 64 KiB that reads no bytes cannot
trigger the exact reservation. The proof assumes that `fill_buf`
calls the acceptance closure only with received bytes. A direct
resize may still keep smaller speculative slots. Substantial partial
bodies retain the full reservation once armed. The example shows a
65,537-byte prefix can hold all 1 MiB of a declared fixed body.
Check the cost of these pauses as well as the final footprint.

Reviewer Codex `root` checked the new lemma against direct offers
of up to 8 × 8 KiB. A park may keep all the slots allocated before
it. [Pause the client](paused.py) at 65,536 and 65,537 bytes to probe
the modeled boundary on a 1 MiB declared request. Also pause during
a 4 MiB fixed message, one 4 MiB chunk and multiple chunks of at most
4 KiB. Use a fresh one-worker process for each case. Observe the
charged balance twice about 10 ms apart on another connection at
every stop. Check the checksum after sending the final byte and the
restored balance on the same connection. Sample process RSS from
smaps_rollup and virtual size separately. Probe times are client
round trips including scheduling.

In the first driver check a single copy of the 2,108,400-byte
pattern left a declared 4 MiB message incomplete. The driver timed
out waiting for a reply before supplying the rest. It now repeats
the pattern and checks payload size before opening a socket.
[Tests](test_fit.py) reject that driver error and a premature credit
return. They cannot establish the exact number of bytes the server
had decoded at a stop or which pages belonged to a vector.

```sh
accepted="$out/accepted/src/rattle/bazel-bin/soak"
python tools/netns.py python -B -m "$m.size_class.capacity" --capture "$ordinary" "$accepted" >"$out/accepted.csv"
python tools/netns.py python -B -m "$m.room.eight.refund.parked.capture" Rattle "$accepted" >"$out/accepted-credit.jsonl"
python tools/netns.py python -B -m "$m.size_class.paused" --capture "$ordinary" "$fit" "$refund" "$accepted" >"$out/paused.csv"
python tools/netns.py python -B -m "$m.room.measure" "$refund" "$out/turnover-accepted" --bounded "$accepted" --eight
python tools/netns.py python -B -m "$m.size_class.compare" "$out/held-accepted" --accepted --capture "$refund" "$accepted"
```

At the 1 MiB case's 65,536 and 65,537 byte stops, [the first
capture](paused.csv) saw **no change in virtual size** in any build.
This does not settle which branch executed. The client may still
have bytes in its send queue. Repeat this case with TCP_NODELAY and
an empty Linux client output queue before sampling. This controls
for outstanding TCP bytes but cannot establish application receipt.

```sh
python tools/netns.py python -B -m "$m.size_class.paused" --acked --capture "$ordinary" "$fit" "$refund" "$accepted" >"$out/acked.csv"
python -B -m "$m.size_class.paused"
python -B -m "$m.size_class.paused" --acked
```

In the 4 MiB fixed test, the fourth build already showed a larger
virtual mapping by the 129,024-byte stop. Comparing the first two
columns cannot identify a single allocation. Each is the virtual
size of an entire process, in KiB, as is the RSS in the last
columns.

|Build|VM at 129,024 bytes|VM at 258,047 bytes|RSS at 129,024 bytes|RSS one byte short of 4 MiB|
|---|---:|---:|---:|---:|
|Ordinary|298,032|298,544|1,556|5,656|
|Fit|298,032|302,640|1,552|5,652|
|Refund|295,988|300,596|1,460|5,560|
|Accepted|300,600|300,600|1,508|5,468|

The [drained repeat](acked.csv) again observed unchanged RSS and
virtual size at the 65,537th byte. The fourth executable showed
1,316 KiB resident and 295,992 KiB virtual at both stops. The Lean
example establishes a possible history. These samples do not
identify that history on this executable.

[Capacity checks](accepted/capacity.csv) gave the same final slots
as fit at all 20 probes, including the 4 MiB capacity for a
258,047-byte chunked message. Both [paused credit orders](accepted-credit.jsonl)
passed on one and four workers.

### Did the fixed change meet the plan?

[Turnover](accepted/turnover/) exited 1. All 6,480 responses passed
and no launch exceeded either peak ceiling. The earlier refund
binary passed all ten starts in this comparison, including both
rotating fixed visits that failed previously. The new binary missed
on two rotating visits. Fixed grew from 3,120 to 3,460 KiB and
chunked from 3,168 to 3,696 KiB. The chunked logic did not change.
The two failures and the earlier 4 KiB excess remain failures.

|Full-size starts|Median last quiet KiB|Median peak KiB|Median server µs/reply|Worst GET ms|Median driver CPU / wait ms|
|---|---:|---:|---:|---:|---:|
|Refund (baseline)|4,528|35,224|5,906|55.96|548 / 297|
|Accepted (bounded)|3,470|36,140|4,979|96.67|503 / 262|

These comparisons ran on one shared host, including concurrent
compiler and low-duty-cycle listener checks. The capture and server
were restricted to CPUs 2–4. No sustained traffic ran. Host policy
denied network namespaces, so the tests used loopback with separate
ephemeral ports. Reproduction commands show the isolated launcher
for hosts that allow it.

All [16 held starts](accepted/held/) passed. GET p99 rose in four
pairs and fell in four. Server CPU per response rose in five pairs.
In the four fixed pairs, median last quiet RSS fell from 29,828 to
27,964 KiB but CPU per response rose from 3,468 to 3,831 µs and
median worst GET p99 from 6.975 to 8.545 ms. Median delay before
client write rose from 273 to 283 µs. Client entry to server dispatch
fell from 554 to 483 µs. Across all three comparisons, 108 fresh
worker launches counted 34,992 responses without a traffic error.
A clean held-traffic run does not predict recovery on turnover.

Reviewer Codex `root` also replayed the earlier d8de1637 refund
archive and all 20 turnover starts independently and reran the
updated Lean checks. The remaining release decision depends on the
ordinary mixed and fixed workloads with no diagnostic routes or
timestamps, no regression in client progress, and sustained CI.
Keep every miss in scope.

```sh
python -B -m "$m.room.replay" "$t/accepted/turnover" --sha256 "$(head -1 "$t/accepted/sha256")" --bounded "$(tail -1 "$t/accepted/sha256")" --eight --lean
python -B -m "$m.size_class.compare" --accepted
```

Reviewer Codex `root` independently replayed the fourth comparison
from bf2f784a including the Lean assignment check on turnover and
the drained TCP records. This checks the archived observations. A
replication on new binaries and another host remains open.
