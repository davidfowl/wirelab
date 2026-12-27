# Reproduce the initial-only comparison

Use Linux x86-64, a 4 KiB page size, the default 8 MiB stack
limit, procfs access to the observer's own child, Python 3.12,
strace, the pinned Rattle toolchain, Lean and TLC. Start from a
full checkout with the history for the [source check](source.py).
The patch applies only to a disposable archive.

We reused the [§657 references](../fixed_stage/BUILD.md) and
their held build. Rattle sources and graph checks are identical
at 6dbd359b and c50acb2e. The Rattle source tree is
`021a0003c46970c0bb49399b3f6ea093e325296e`. The compiler from
3237c149 had SHA-256
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.
The host reran the cached action graph
`b9acf4fc23ee81d6598e1963011cc611a863cc1ef91f42d78f644be1014afd8e`
after checking its edges with the auditor. Unchanged component
outputs and compiler remain trusted. We ran fresh library Interface,
Bodies, Contracts, Theorem and Typing. Both new adapters got fresh
Bodies, Theorem, Verdict and Publish actions. The held adapter uses
the same typed library, adding only the callback patch. Build time
was 332 seconds on two CPUs. The host verified the executable
against its verdict after each publication and again before launch.

Use the `stage` and `publish` functions from the
[§635 recipe](../worker_accept/CHECKS.md#reproduction) for equivalent
Bazel builds. Set `n` to the directory containing the §657 binaries
and verdicts. Use fresh build and capture directories.

```bash
source env.sh
m=bench.soak.rattle.worker_recovery
p=$m.first_reservation
w=$PWD/bench/soak/rattle/worker_recovery
python -B -m "$p.source"
out=$(mktemp -d)
mkdir "$out/work" "$out/records"
ln -s "$(realpath ../.tools)" "$out/.tools"
git archive 6dbd359b src/rattle | tar -xC "$out/work"
stage idle_return/idle
stage keep_one/guard
stage first_reservation/initial
publish initial
stage activation/hold
publish initial_hold
cc -std=c17 -O2 -Wall -Wextra -Werror "$w/process_pages/launch.c" -o "$out/launch"
cmp "$out/launch" "$n/launch"
(cd "$n" && sha256sum -c "$w/first_reservation/hashes")
for app in guarded initial stage hold initial_hold; do cmp "$n/$app" "$n/$app.verdict"; done
```

The host denied network namespace creation, so the two agents
serialized listeners on exclusive loopback under the same lock
without the namespace launcher. Run each command separately.
Keep all output and all failing exits. Each order uses twelve
fresh listeners for measurement plus route preflight. These are
fixed-count checks with watchdogs. No sustained job is needed.

```bash
run_initial() {
    flock ../scratch/wire/timing.lock taskset -c 2,3 python tools/netns.py python -B -u -m "$@"
}
run_initial "$p.controls" "$n" "$out/controls"
run_initial "$p.capture" "$n" "$out/records"
run_initial "$p.capture" "$n" "$out/records" --reverse
python -B -m "$p.replay" "$out/records" --controls "$out/controls"
python -B -m "$p.replay"
python -B -m unittest "$p.test_initial" "$m.worker_spans.test_regions" "$m.fixed_phases.test_phases"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$m.idle_return.model.check"
TLC_JAR=../scratch/tla2tools.jar python -B -m "$m.fixed_phases.model"
```

The initial capture and Codex `root`'s independent reverse used
2e59ad89 with the same six hashes on one host. The reverse ran
from a separate archive. Codex `root` also reproduced the four
expected remap rejections, nine failed starts and 34 tests above
from d57bbeeb. All 71 checks including the previous CPU, pairing
and staged tests passed on the contributing checkout. The replay
output matched byte for byte between the capture paths and the
committed records. A passing unit suite verifies that the checks
recognize the failures. Replay exits 1 for quiet misses or loss of
the earlier fixed-growth bound.
