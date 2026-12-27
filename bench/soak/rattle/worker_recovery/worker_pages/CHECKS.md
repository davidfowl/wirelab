# Checking the resumed read and worker memory

[Native comparison and results](README.md)

## What changed on resume?

With a large grant the [first park](../resident_entry/park.patch)
between 16 and 32 KiB requested at most 262,144 bytes. The lookup
used the old 32 KiB boundary again after resuming. This made the
crossing a buffered read, as intended. But the buffered append
grew only when it no longer fit. It could carry the smaller capacity
almost to byte 262,144. The increasingly wide direct offers would
then stop fitting and reads fell back to 8 KiB refills.

[The change](cross.patch) asks for the normal shared stage at the
first append crossing 32 KiB, even if the append fits. The request
is min(524,192, grant) unless the body has already outgrown that
stage. A byte vector mapped into one 512 KiB unit can grow into
the rest of the unit in place, allowing 96 bytes for header and
alignment. See the pinned allocator's
[reallocation](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc.rt#L179-L199)
and [room check](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/heap/src/alloc/growing.rt#L25-L41).
A capacity request gives no guarantee of allocator placement, RSS,
copy cost or exact vector space supplied.

[Cross.lean](Cross.lean) imports the [park definitions](../resident_entry/Park.lean)
and checks the new append step for arbitrary nondecreasing decoded
lengths up to the 4 MiB grant. The `safe` induction retains the grant
and 16× request bounds with an eight-byte floor and at most one
promotion. `direct` keeps resumed direct reads within capacity and
away from the local crossing. `restored` proves that at that crossing
the request matches the original local vector's next stage.
Assume exact successful capacity growth, no machine overflow, a
stable charge, and preservation of decoded bytes on reallocation.

[Width replay](width.py) first checks the [original pause probes](../resident_entry/#what-actually-changed-at-a-pause).
The positive reads after the last held-credit probe supply decoded
counts to Lean. The first tail offer is a buffered refill at 32 KiB.
Subsequent offers follow twice the previous count, clamped to 8–64 KiB,
with a shorter direct read allowed at the end. Check the exact offers
against the trace. Assume a single remaining content region, no
unobserved pause resetting the window, no leftover buffered bytes
and the planned socket order. The positive reads alone cannot show
an unsuccessful call, the allocator owner, or a copy within a mapping.

## What can change the size of a worker's heap?

At native Rattle 3237c149, [size_to_map](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/mimalloc/heap/src/local.rt#L280-L305)
counts acquisitions of small-page segments. The first two heaps can
ask for a full 2 MiB segment after two such acquisitions. Other
heaps can ask after four. Freeing a segment need not reset the
count. Thus, an already active worker can return memory, acquire
another segment and increase resident memory on the next burst.
This source path suggests a mechanism. Quiet totals cannot identify
which allocation, if any, took it.

The [activation gate](../active_return/active.patch) spends a mutex
entry on registration and another on return to poll. It can limit
late first use and change the initial denominator. Pending cleanup
bypasses that gate. At 500 ms expiry the [guard](../keep_one/guard.patch)
lets a worker withdraw only if more than one is counted. A sole
waiter can skip a return and sleep indefinitely. A counted worker
may already have work. Dispatch, allocator cost and release timing
remain outside the guard lemma.

The [launcher](../process_pages/launch.c) calls Linux
[PR_SET_THP_DISABLE](https://man7.org/linux/man-pages/man2/PR_SET_THP_DISABLE.2const.html)
only for the disabled listener before exec. Inherited eligibility
is the control. [Capture](capture.py) uses the [same readback](../process_pages/capture.py)
on the actual executable at startup and each quiet sample. Removing
the syscall fails inside the launcher. Also tampering with readback
lets the command succeed but leaves post-exec eligibility at one.
This is a Linux process policy affecting all allocations in the
listener. Changing the caller, a library user's process or a
system default is outside the experiment.

For the measurements, `huge` is the total AnonHugePages. Other RSS
is total smaps RSS minus that count. `hg` and `nh` are RSS in unnamed
mappings carrying the corresponding advice. They can overlap the
two preceding categories. A region marked `hg` need never use a
huge page. Skew is the ordinary VmRSS reading minus the later sum
of mapping RSS. A change in quiet RSS equals the signed changes
in huge pages, other RSS and skew. No correction affects a verdict.
A split can change this breakdown without releasing any memory.

## Checks and limits

* The [unchanged workloads](../shared_idle/#what-the-checks-cover)
  retain fresh starts, replies, reuse, full 32 MiB credit at quiet,
  66 threads, two sockets, refusal and steady progress checks.
  The active sampler reads RSS and cumulative VmHWM and a separate
  rollup. A peak between samples may be missed. The driver includes
  settlement when checking peak. [Replay](replay.py) checks both,
  the 10% limit at every later sample, and the [Lean gap](../shared_idle/Gap.lean)
  left if *each* later increment in huge pages could be removed
  with the first reading fixed. The [poll calculation](../process_pages/quiet.py)
  assumes each planned request was consumed once with no unrelated
  reads of matching size. It does not apply to mixed traffic.
* The [credit model](../room/eight/refund/parked/model/) treats the
  capacity change before publication as internal. TLC checked 27
  states per order with two uploads, one refusal, one worker,
  finite pauses and eventual completion, retaining all five bad
  transitions. [Shipping](shipping-credit.jsonl) and
  [handoff](handoff-credit.jsonl) use one and four workers and
  both completion orders. Replay compares both with the Lean credit
  projection. No proof of allocation success follows.
* The [gate model](../active_return/Active.tla) explored 3,080
  states and 1,593 with three workers held until full. It caught
  a stranded return, late notification, lost wakeup and leaked
  registration. The stop with a pending bit still refutes complete
  cleanup. The [guard model](../idle_return/model/) explored
  89 states with skips, two workers and one arrival. Losing all
  waiters without the guard and deferring cleanup with it are
  still possible. Assume weak fairness, eventual completion,
  sufficient events and reliable notifications. The models are
  separate. None proves allocation behavior or the instrumented
  listener as a whole.
* The [blocking adapter](../activation/hold.patch) differs only in
  the extra blocking route and barrier. In each order require all
  one or 64 workers to enter before release, two waves of exact
  responses and one leader each. The [timer check](timers.jsonl)
  records four workers reaching the finite expiry and polling again
  before serving the next wave. This cannot identify which worker
  trimmed a page in any of the untraced timed starts.

## Reproduction

Start with WireLab 9eb7bbdd, Rattle tree
`92ab7a2ad6a21129001afbaaf5def09e2a8cec75`, including #323
and #339, on Linux x86-64 6.18.64 with the host's existing
`madvise` policy and a 2 MiB huge page. Rattle is pinned at
3237c1496bb7566637d2bacf51c67d8c984d4e56. A cached action graph
failed the post-#323 declaration contract check before compilation.
We obtained a fresh Bazel `aquery` from the source archive with
downloads disabled. Use the query in
[check-rattle-plan.py](../../../../../evidence/check-rattle-plan.py)
plus `:soak`. The audited JSON SHA-256 was
`018d824970479c03be9d560fa8c5d4059f54b14ad6a6f57ca56ae57ba72796d2`.

We re-executed the library Interface, Bodies, Contracts, Theorem,
Typing and adapter Bodies, Theorem, Verdict, Publish actions.
The blocking control reuses the handoff library. The native compiler
and unchanged component outputs were cached. We checked that room,
request body and shutdown enter the library, its contracts reach
the adapter theorem and its typing reaches the verdict. Compare
each executable to that verdict again at launch. This trusts the
cached tools, dependencies and graph, and is no clean release build.

From a checkout containing this experiment with tools in `../.tools`,
the corresponding full native builds and launcher are as follows.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
out=$(mktemp -d)
mkdir -p ../scratch/wire "$out/run"
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in shipping handoff hold; do
    mkdir "$out/$arm"
    git archive 9eb7bbdd src/rattle | tar -xC "$out/$arm"
    if [ "$arm" != shipping ]; then
        for change in parked_collect/charged shared_stage/shared idle_return/idle keep_one/guard \
                      resident_entry/park active_return/active worker_pages/cross; do
            git -C "$out/$arm" apply "$PWD/$w/$change.patch"
        done
    fi
    if [ "$arm" = hold ]; then
        git -C "$out/$arm" apply "$PWD/$w/activation/hold.patch"
    fi
    (cd "$out/$arm/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    cmp "$exe" "$exe.verdict"
done
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$out/launch"
```

Run serially with unused output paths. Where Linux refuses namespace
creation as here, coordinate exclusive use of loopback and omit only
`python tools/netns.py`. Keep any rejected output. Run review in
a separate checkout with the same executables and launcher bytes.

```bash
trial() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -u -m "$@"
}
hold="$out/hold/src/rattle/bazel-bin/soak"
trial "$m.active_return.timers" "$hold" >"$out/run/timers.jsonl"
for arm in shipping handoff; do
    exe="$out/$arm/src/rattle/bazel-bin/soak"
    trial "$m.resident_entry.control" "$arm" "$exe" --trace >"$out/run/$arm-trace.jsonl"
    trial "$m.room.eight.refund.parked.capture" Rattle "$exe" >"$out/run/$arm-credit.jsonl"
    trial "$m.resident_entry.control" "$arm" "$exe" >"$out/run/$arm-waits.jsonl"
done
capture() {
    trial "$m.worker_pages.capture" "$out/shipping/src/rattle/bazel-bin/soak" \
        "$out/handoff/src/rattle/bazel-bin/soak" "$hold" "$out/launch" "$@"
}
capture "$out/run/first"
capture "$out/run/review" --reverse
python -B -m "$m.worker_pages.replay" "$out/run"
```

Offline checks with Lean 4.19 and the pinned TLC jar. The archived
replay pins all three native hashes and the launcher. An explicit
output folder must retain consistent identities across all starts.
The historical controls stay pinned in either mode.

```bash
source env.sh
w=bench/soak/rattle/worker_recovery
m=bench.soak.rattle.worker_recovery
export TLC_JAR="$PWD/../scratch/tla2tools.jar"
for check in active_return/Poll keep_one/Guard shared_stage/Stage; do
    lean -DwarningAsError=true "$w/$check.lean"
done
for check in active_return.model idle_return.model.check room.eight.refund.parked.model.check process_pages.control; do
    python -B -m "$m.$check"
done
python -B -m unittest "$m.worker_pages.test_pages" "$m.resident_entry.test_entry" \
    "$m.active_return.test_active" "$m.process_pages.test_pages" "$m.shared_idle.test_replay"
python -B -m "$m.worker_pages.replay"
```
