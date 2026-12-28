# How much space does a chunked body earn?

For [#257](https://github.com/davidfowl/wirelab/issues/257), use the
decoded content of RFC 9112 §7.1 alone. A chunk header does not predict
the final size. On the disposable guarded 4 MiB path, request 256, 384,
640, 1152, 2176 or 4096 KiB only after receiving strictly more than half
of that capacity. Each step covers the next threshold plus one 64 KiB
direct offer. A 300,000-byte body should finish in 384 KiB, a maximum
body in 4 MiB. Keep the policy below 128 KiB and for fixed lengths unchanged.

Reject a capacity above max(8, 2n − 1) for a nonempty completed body or
a nonzero empty capacity. Preserve the [previous edge cases](../chunk_stage/),
transient peak checks, 10% quiet growth limit, absolute plan, public
credit, checksum, successor, reuse and progress checks. A passing capacity
check alone cannot predict RSS or prove that a worker recovers.

## A smaller body can still leave a larger process

Reject this policy as a recovery fix. The explicit requests fit the
capacity rule and both chunked rotations show lower peaks. The
independent reverse still left 4,612 KiB resident after starting at
2,564 KiB. The candidate also used more process CPU per completed
request in both chunked rotations.

[All 160 pairs](edges.csv) passed the capacity check. They include all
126 previous pairs, plus completions and split writes around every new
trigger. The rejected [previous policy](../chunk_stage/) still misses
17 of its original 126. A 300,000-byte upload went from 524,096 to
393,216 bytes of capacity, and a maximum upload cut at 2 MiB went
from 8,388,096 to 4,194,304. At 327,681 bytes the result went the
other way, from 524,260 to 655,360. A legal reservation can cost more.
The probes record final vector capacity, excluding transient copies
and allocator overhead. A split write need not cause a split read.

| Chunked order | Peak KiB, guard → steps | CPU µs/success, guard → steps | Quiet KiB, guard | Quiet KiB, steps | Slowest scheduled GET on steps, delay + exchange ms |
|---|---:|---:|---|---|---|
| [Forward](forward/) | 37,272 → 34,024 | 2,210.0 → 2,463.5 | 2,432 / 2,456 / **2,688** | 2,544 / 2,488 / 2,496 | 57.991 + 4.161 |
| [Independent reverse](reverse/) | 43,432 → 33,232 | 3,598.6 → 3,858.8 | 2,436 / 2,524 / 2,560 | 2,564 / 2,560 / **4,612** | 61.583 + 25.262 |

The fixed guard also missed in the first order (2,268 / 2,232 /
4,256 KiB). Both fixed candidate starts passed. Across both orders,
every one of the 72 waves restored all 32 MiB of credit after eight
checked uploads, their successors and 20 independent GETs. All 2,592
replies passed. Dispatch delay measures time before issuing the call.
The exchange includes both endpoints. Neither clock isolates server CPU.

The [short mixed starts](short/) reverse the peak benefit. Guard to
steps was 67,012 → 71,336 KiB and 78,988 → 83,180 KiB. Both steps
starts broke the 67,276 KiB plan and grew 93.2% and 81.3% at quiet.
CPU per success was 319.1 → 277.9 and 277.0 → 303.9 µs. Worst p99
was 17.71 → 14.65 and 15.26 → 15.34 ms. Completed work differed.
All four short fixed starts missed growth. All eight small reuse and
reconnect controls passed.

As scale_driver noted, the separate archive verifies the pinned
executables without rebuilding them. The quiet samples cannot separate
live data from allocator retention. Next compare those two quantities
at the same quiet boundary before changing another threshold.

## What the checks cover

[Steps.lean](Steps.lean) bounds the explicit reservation on decoded
lengths through 4 MiB. Once the first step is earned, any next direct
offer up to 64 KiB that fits the decoded limit also fits that stage.
Replay compares every observed final capacity with the selected target
and the original ceiling. These proofs do not constrain the allocator
or establish how long a page remains resident.

[Controls](test_steps.py) move each reservation one byte early, omit it
one byte past the trigger, and inject an above-plan peak between quiet
samples. The ceiling catches the early reserve and misses the omission.
The separate target check catches the omission. A premature reserve
followed by the correct final capacity could evade both checks.
The existing parked-upload and idle-return TLC models and Vigil credit
scenario address unchanged ownership and scheduling assumptions. The
[credit and wait checks](controls/) cover native reuse and quiet stop. No
new deadline, refund or concurrency policy is proposed here.

## Reproduce

Use the [guard recipe](../stage_owners/#reproduce) with four fresh
5d56c669 archives and Rattle 3237c149. Apply
`buffer_trial/fixed.patch` and `stage_owners/guard/room.patch` to each,
then [steps.patch](steps.patch) only to steps and steps_sizes. Apply
`last_growth/capacity.patch` last to guard_sizes and steps_sizes.
Build `:soak` with lockfile mode error. Check each native publication
against its verdict before copying the pair to the arm name in one
folder. This run reused the pinned guard pair from 270a480f and the
audited Bazel graph for the two new publications. See [trial.py](trial.py)
for hashes. The builds are pinned historical experiments and change
no shipping server.

From the root with TLC_JAR and the native tools configured, replay
offline. Both rotations and short return 1 for retained misses.

```bash
source env.sh
t=bench/soak/rattle/worker_recovery/decoded_steps
m=bench.soak.rattle.worker_recovery
python -B -m unittest "$m.decoded_steps.test_steps" "$m.chunk_stage.test_edges" "$m.chunk_stage.test_trial"
python -B -m "$m.decoded_steps.trial" "$t/edges.csv" --capacities
python -B -m "$m.decoded_steps.trial" "$t/forward"
python -B -m "$m.decoded_steps.trial" "$t/reverse" --reverse
python -B -m "$m.decoded_steps.trial" "$t/short" --short
python -B -m "$m.stage_owners.guard.control" "$t/controls" --digest 32ea477405b90938aee6cd5a1cf0407e244d38047a73ee3d063fa7be41dee19a
python -B -m "$m.room.eight.refund.parked.model.check"
python -B -m "$m.idle_return.model.check"
vigil/bin/vigil check vigil/models/credit.vigil
```

For fresh captures use new paths and add `--builds "$out"` to each
`decoded_steps.trial` command, `--build "$out/steps"` to the credit
control. Prefix listening commands with `taskset -c 1-3 python tools/netns.py`
and run serially. This host denied namespace creation, so a shared
host lock serialized loopback instead. At 14ebf2ad, scale_driver repeated
the rotation in reverse from a separate archive with the same binaries.
The Vigil binary came from cf5c3db3 with the same credit model. These
short comparisons leave sustained loads to CI.
