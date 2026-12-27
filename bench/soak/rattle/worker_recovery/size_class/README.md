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
