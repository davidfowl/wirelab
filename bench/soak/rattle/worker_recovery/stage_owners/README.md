# Does another simultaneously held body explain the first RSS step?

Before measuring, test the [fixed reservation trial](../buffer_trial/)
on the same fixed-length route. RFC 9112 §6.3 supplies a declared
length and §9.3 requires the server to consume the body before reuse
or close. Keep the original eight 4 MiB grants, independent GETs,
checked sums and successor requests. Expect exact restoration of
32 MiB after each wave, no outstanding owners and no failures.

If the largest number of simultaneous final reservations grows between
the first two periods, a new high-water mark could explain a step.
If the first period already reached eight or all later upper bounds
are at most its lower bound, the step cannot require a higher count.
The counts concern only the final reservation, excluding staging,
copying, allocation caches and which worker owned a vector. A change
of anonymous memory alone cannot identify live data.

Use just the original three cold periods with three waves apiece,
no warmup or forced settlement. Preserve the 10% growth threshold,
absolute peak plan and every individual progress check. This is a
bounded diagnostic. The earlier twelve-period failures still count.

## What changed after the first burst?

In the independent run, the peak rose from seven simultaneous final
reservations to eight. Ordinary resident memory rose by 3,812 KiB
in that same period. Then concurrency fell back to seven and those
pages stayed resident. In the other marked run, eight already overlapped
in the first period. Ordinary RSS stayed flat. That makes the peak
a useful predictor to investigate. Neither run identifies the pages
or proves why the process kept them. Both plain runs missed growth.
The [guard trial](guard/) tests actual reclamation separately.

| Start in order | Quiet RSS in KiB | Ordinary RSS in KiB | Peak overlap | Growth |
| --- | --- | --- | --- | --- |
| [Plain](forward/) | 32,480 → 36,668 → 36,896 | 29,068 → 32,880 → 32,880 | unobserved | **13.6%** |
| Marked | 36,636 → 37,096 → 37,368 | 33,168 → 33,168 → 33,168 | 8 → 8 → 7 | 2.0% |
| [Marked first](reverse/) | 32,704 → 36,972 → 37,176 | 29,068 → 32,880 → 32,880 | 7 → 8 → 7 | **13.7%** |
| Plain second | 32,256 → 36,880 → 37,100 | 28,780 → 32,880 → 32,880 | unobserved | **15.0%** |

Ordinary here means [unnamed mappings](../live_buffer/body_size/workers/maps/observe.py)
without either huge-page advice flag. The separate smaps reads follow
the wave or quiet reading. They need not describe the same instant.
All four starts stayed under the absolute plan. Each completed 324
counted operations, including 180 independent GETs, without errors
or refusals. All 36 waves returned 32 MiB. Every marked wave counted
eight promotions and eight drops, with zero left.

| Same order | Process CPU µs per counted operation | Slowest scheduled GET, dispatch + exchange ms | Worst exchange ms |
| --- | ---: | ---: | ---: |
| Plain | 2,342.5 | 56.978 + 11.371 | 11.97 |
| Marked | 2,662.4 | 127.041 + 10.579 | 12.28 |
| Marked first | 2,380.1 | 50.346 + 6.039 | 12.62 |
| Plain second | 2,114.0 | 32.248 + 6.093 | 10.89 |

Dispatch is time until the client makes the call. Exchange includes
both ends. Process CPU includes shutdown. Do not apply a correction
to the plain trials from the marked trials. The added atomics, reply
and explicit drop can change allocation and scheduling.

## What the counters establish

[owners.patch](owners.patch) brackets the last reserve in
`collect_into` and the drop in the checksum handler. Count the outer
interval from before reserve until after drop and the inner interval
from after reserve until before drop. Fold each entry value into a
maximum. A delayed maximum update completes before the response.
Read and reset after all successors and the credit check, with a single
driver and no new uploads. These assumptions matter. This adapter is
only for successful fixed 4 MiB checksum requests in this workload.
It does not handle other 4 MiB routes, interruptions or racing observers.

[Lean](Bounds.lean) checks the growth decision from each sequence and
proves the comparison given valid bounds, including the ambiguous case.
[TLC](Owners.tla) covered 91 distinct states with two successful
workers, six steps each, one wave and no reset. It folds the saved
entry values at entry. Counting both credits as live fails when peak
ownership is one. Saving only the last count fails at zero.
[Vigil](../../../../../vigil/models/stage_owners.vigil) checked 52
states and caught the credit mutation too. Neither model proves native
atomic ordering, allocator behavior or timing. [Replay controls](test_report.py)
reject swapped digests, missing drops, invalid bounds, clock and
credit changes and a hidden miss. Consistently invented counts of eight
can still pass CSV checks.

## Reproduce

From the repository root with the pinned tools and TLC_JAR set, run

```bash
source env.sh
p=bench/soak/rattle/worker_recovery/stage_owners
m=bench.soak.rattle.worker_recovery.stage_owners
python -B -m unittest "$m.test_report"
python -B -m "$m.model"
vigil/bin/vigil check vigil/models/stage_owners.vigil
vigil/bin/vigil mutants vigil/models/stage_owners.vigil
python -B -m "$m.report" "$p/forward"
python -B -m "$m.report" "$p/reverse" --reverse
```

Both replays print results and exit 1 for the retained misses.
For fresh native binaries use the pinned Rattle 3237c149 toolchain
and separate archives. Run each measurement serially on an isolated
loopback. The shared Linux host denied network namespaces, so these
runs used an exclusive host timing lock on CPUs 1–3 with ephemeral
ports. Reviewer `refill_check` repeated the capture in reverse order
from a separate c372bb46 archive with the same verified binaries and
independently checked the two-worker model.

```bash
out=$(mktemp -d)
ln -s "$(realpath ../.tools)" "$out/.tools"
for arm in stage owners guard; do
    tree="$out/$arm-tree"
    mkdir "$tree"
    git archive c372bb46 src/rattle | tar -xC "$tree"
    patch -F0 -d "$tree" -p1 < "$p/../buffer_trial/fixed.patch"
    case "$arm" in
        owners) patch -F0 -d "$tree" -p1 < "$p/owners.patch" ;;
        guard) patch -F0 -d "$tree" -p1 < "$p/guard/room.patch" ;;
    esac
    (cd "$tree/src/rattle" && bazel build --lockfile_mode=error :soak)
    binary="$tree/src/rattle/bazel-bin/soak"
    cmp "$binary" "$binary.verdict"
    cp "$binary" "$out/$arm"
    cp "$binary.verdict" "$out/$arm.verdict"
done
taskset -c 1-3 python tools/netns.py python -B -m "$m.measure" "$out/stage" "$out/owners" "$out/forward"
taskset -c 1-3 python tools/netns.py python -B -m "$m.measure" "$out/stage" "$out/owners" "$out/reverse" --reverse
```

For these three publications `memory_direction` reused the audited
Bazel graph with unchanged cached components. Fresh native actions
ran for library interface, bodies, contracts, theorem and typing, then
adapter bodies, theorem, verdict and publication. Each matched its
verdict. The plain binary matched [the previous trial](../buffer_trial/).
The replay pins both recorded hashes. For a different build supply
`--hashes STAGE_SHA OWNERS_SHA` after checking its verdict.
