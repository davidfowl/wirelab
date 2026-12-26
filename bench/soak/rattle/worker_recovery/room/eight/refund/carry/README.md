# Can the last refund remember earlier large uploads?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257) · [Earlier comparison](../overlap/)

## Expected behavior before measurement

One byte of chunked data and a full 4 MiB upload each reserve 4 MiB.
When a refund restores the 32 MiB budget, request cleanup once if
**any** refund since the previous restoration followed a successful
4 MiB collection. Tiny-only traffic must never trigger cleanup.

Keep the [overlapping uploads](../overlap/measure.py) on eight workers.
Leave the tiny request pending across six full refunds and another
grant. Finish the final pair in both orders, with fixed and chunked
full bodies. Expect 4, 28, 24, 28 and 32 MiB free. Require 100 Continue
(RFC 9110 §10.1.1), matching lengths and checksums, a successful GET
on each reused socket (RFC 9112 §§6.3 and 9.3) and 20 independent GETs.

| Arm | Executable and mode | Calls per wave, full last | Tiny last |
| --- | --- | ---: | ---: |
| last | [Previous diagnostic](../sha256), trim | 1 | 0 |
| keep | [Packed credit](sha256), keep | 0 | 0 |
| trim | Same packed executable, trim | 1 | 1 |

Expect lower final quiet RSS with trim when the tiny upload finishes
last. Compare server CPU per reply, driver execution and runnable wait,
and GET latency separately. Preserve the 10% quiet growth limit, both
peak limits (startup plus 36 and 64 MiB) and two seconds per small GET.

## What the checks establish

[Reservation::take_body](carry.patch) subtracts twice the charge from
twice the free bytes plus a pending bit. A positive refund returns
credit and records a qualifying body in one atomic update. Restoring
capacity clears the bit. Only the worker whose update restored credit
can call `release_kept()`, using the old value from that successful
update. Retrying the update has no side effects. Zero charges do nothing.
The [route controls](policy.py) hold a tiny grant across two full refunds,
check that cleanup waits for the tiny return and repeat tiny-only traffic.

[Lean](Carry.lean) proves the credit and bit invariant and cleanup
eligibility for interleaved grants and refunds. Assume one refund per
live grant, accurate collection flags and capacity at most half the
native word maximum. [Replay](../overlap/replay.py) checks worker totals
and projects 16 updates per packed wave from the schedule and five
credit readings. It checks those projections against Lean. The traces
do not expose the bit, retry count or individual atomic update order.

[TLC](model/) checks two workers with three units of credit. A new
grant can precede a selected call. Even with fair refunds, overlapping
grants can prevent full restoration forever. Neither the call count
nor the proofs establish reclaimed memory or a latency bound.

## Reproduce

Use Linux and the provisioned tools. The previous executable came from
[fb96d8db](../#reproduce). It shares the same native tree with
[1889d298](https://github.com/davidfowl/wirelab/commit/1889d2986ba2ac79b0632e5432c169130cd5328a).
The recorded packed build used [Rattle 3237c149](https://github.com/anthropics/rattle/commit/3237c1496bb7566637d2bacf51c67d8c984d4e56),
an audited cached Bazel graph, the cached standard library and eight
unchanged dependencies. The builder reversed the patches to verify the
sources and reran the native library and adapter actions through verdict
and publication. Clean bootstrap remains open under #11.

From the driver checkout, replay the records with Lean 4.19 and the
pinned TLC jar.

```sh
source env.sh
export TLC_JAR="$root/scratch/tla2tools.jar"
p=bench.soak.rattle.worker_recovery.room.eight.refund
r=bench/soak/rattle/worker_recovery/room/eight/refund
python -B -m unittest "$p.carry.test_policy" "$p.overlap.test_overlap"
python -B -m "$p.carry.model.check"
python -B -m "$p.overlap.replay" "$r/carry/first" --carry --lean
python -B -m "$p.overlap.replay" "$r/carry/review" --carry --reverse --lean
```

For a new comparison, build disposable copies with the [growth
cap](../../../../allocation/bounded/growth.patch), [worker counters](../refund.patch)
and, only for the second copy, [packed balance](carry.patch).

```sh
out=$(mktemp -d)
ln -s "$root/.tools" "$out/.tools"
(
  set -eo pipefail
  for arm in last carry; do
    tree="$out/$arm"
    mkdir "$tree"
    git archive 1889d298 src/rattle | tar -xC "$tree"
    git -C "$tree" apply "$PWD/$r/../../../allocation/bounded/growth.patch"
    git -C "$tree" apply "$PWD/$r/refund.patch"
    if [ "$arm" = carry ]; then git -C "$tree" apply "$PWD/$r/carry/carry.patch"; fi
    (cd "$tree/src/rattle" && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build //:soak)
    cmp "$tree/src/rattle/bazel-bin/soak"{,.verdict}
  done
)
last="$out/last/src/rattle/bazel-bin/soak"
carry="$out/carry/src/rattle/bazel-bin/soak"
python tools/netns.py python -B -m "$p.overlap.measure" "$last" "$carry" "$out/first" --carry
python -B -m "$p.overlap.replay" "$out/first" --carry --lean \
  --ordinary "$(sha256sum "$last" | cut -d' ' -f1)" \
  --diagnostic "$(sha256sum "$carry" | cut -d' ' -f1)"
```

For reverse order, use a fresh output directory and add `--reverse` to
both commands. Capture exits 1 on missed limits. Replay checks the
record, preserving failures. The fixed-count comparison changes no
shipping server or CI job.

## Results
