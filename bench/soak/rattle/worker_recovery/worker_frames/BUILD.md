# Repeat the worker frame comparison

Use Linux x86-64, 4 KiB pages, an 8 MiB stack limit, procfs
access to the listener child, GNU objdump, strace, Python 3.12,
the pinned Rattle compiler, Lean and TLC. Begin with a full checkout.
The [source check](source.py) compares all Rattle inputs at 426c7185
and the original [§657 staged build](../fixed_stage/BUILD.md).
Its guarded, staged, held and launcher hashes remain pinned.

Use the [§635](../worker_accept/CHECKS.md#reproduction) functions
`stage` and `publish` for a clean native build. Start with a directory
`n` containing copies of the four §657 binaries and matching verdicts.
Apply the shared adapter patch only to the disposable source.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
p=$m.worker_frames
w=$PWD/bench/soak/rattle/worker_recovery
python -B -m "$p.source"
out=$(mktemp -d)
mkdir "$out/work" "$out/results"
ln -s "$(realpath ../.tools)" "$out/.tools"
git archive 426c7185 src/rattle | tar -xC "$out/work"
stage idle_return/idle
stage keep_one/guard
stage fixed_stage/stage
stage worker_frames/shared
publish shared
stage activation/hold
publish shared_hold
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$out/launch"
cmp "$out/launch" "$n/launch"
(cd "$n" && sha256sum -c "$w/worker_frames/hashes")
for app in guarded stage hold shared shared_hold; do cmp "$n/$app" "$n/$app.verdict"; done
python -B -m "$p.frames" "$n"
```

The host reused [the audited graph, dependencies and compiler](../first_reservation/BUILD.md).
Rattle Interface, Bodies and Contracts completed in a fresh archive.
Writing the library theorem ran out of temporary space after
81,879,040 bytes. That failed output had SHA-256
`2370ff31ce3050ff2654917debe2ec8fdc8852400f24a21c5480163bef4ae928`.
Discard it. We repeated the same Theorem action in place with
its private cache. The new output matched §657 byte for byte by
SHA-256 `4cdfa1472834c22ed2261c36fdaa455844e74fcba7554566b224cbf7272e9edf`.
Typing consumed only this successful output. The two adapters
use the same typed library and individual Bodies, Theorem,
Verdict and Publish actions. The compiler and cached dependencies
remain trusted inputs.

The host denied network namespace creation. Both agents used
exclusive loopback under one timing lock without the namespace
launcher. Run each command below separately. Keep failing exits.
For the staged upload schedules only, the new control uses the
names `stage` and `hold` in a private directory. Their hashes
must match `shared` and `shared_hold` respectively. The cold
measurements use the original names and paths directly.

```bash
run_frames() {
    flock ../scratch/wire/timing.lock taskset -c 2,3 python tools/netns.py python -B -u -m "$@"
}
run_frames "$p.controls" "$n" "$out/controls"
run_frames "$p.capture" "$n" "$out/results"
run_frames "$p.capture" "$n" "$out/results" --reverse
python -B -m "$p.replay" "$out/results" --controls "$out/controls"
python -B -m "$p.replay"
python -B -m unittest "$p.test_frames" "$m.worker_spans.test_regions" "$m.fixed_phases.test_phases"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$m.idle_return.model.check"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$m.fixed_phases.model"
```

## Sequence and interrupted observation

All timed source came from 856feba1. The first forward run failed
the [last poll frame check](../worker_spans/capture.py) on the
first shared sample. [The archived attempt](interrupted/) retains
the first three staged readings, both start flags, the additional
quiet flag, the empty order file, status 1 and the terminal
exception. No shared memory reading was validated for this start.
The stage side did fail growth (2,716 → 2,760 → 4,840 KiB).
[Replay](interrupted.py) requires the old two-arm check to reject
this attempt and retains that miss with the original thresholds.

Codex `root` ran the reverse from a separate archive after that
attempt. We repeated just the complete forward command under the
same lock into a new directory, preserving the failure. No retry
loop or observer change. The complete records therefore run in
reverse then forward chronological order. `first` always names
the forward ordering. The ordinary replay command reads both
complete orders and requires the archived partial rejection
independently. For a clean reproduction the shell commands above
write each complete order to one results folder. This does not
require or predict another observer failure.

Checks on 83fcb55e kept the incomplete pair and the seven misses
among 16 complete starts. Replay exited 1 with identical output
from raw paths and archived records. The 37 tests above plus the
12 §678 tests passed. In 32a71a14 changing the staged miss count
was rejected inside the strict two-arm check, hiding the original
reason. Checking the single completed start first exposes the
missing miss while preserving strict rejection of the incomplete
pair. The unchanged §678 replay still reports nine misses in 24
starts and all four losses of the final growth bound.
