# Reproducing the fixed reservation comparison

Use Linux x86-64 with permission to observe a child in procfs, Python
3.12, strace, Lean 4.19, pinned TLC and native Rattle 3237c149.
Start with the build functions, launcher and cache prerequisites
from [§635](../worker_accept/CHECKS.md#reproduction). The archived
guard is [§650](../guarded_residency/). Rattle inputs and the
audit script are identical at c50acb2e and 86f5cf77.
[Source check](source.py) compares every file with a Git archive
after each patch group, including the held adapter.

We reran the audited [§650 graph](../guarded_residency/#reproduce)
for the candidate, SHA-256
`b9acf4fc23ee81d6598e1963011cc611a863cc1ef91f42d78f644be1014afd8e`.
The source tree for Rattle was `021a0003c46970c0bb49399b3f6ea093e325296e`.
The native compiler SHA-256 was
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.
Reused compiler and unchanged component outputs remain trusted.
The first disposable build ran out of RAM-backed disk during Typing
after Theorem. Restarted clean with more space, dropping private
Theorem scratch before Typing after checking the declared inputs.
The adapter consumes the library's contract and typing artifacts.
Each adapter got its own Bodies, Theorem, Verdict and Publish actions.
Always compare both executables with their own verdicts.

Equivalent Bazel commands after defining `stage` and `publish` as
above, with the launcher in `$n` and the pinned tools in `../.tools`:

```bash
p=bench.soak.rattle.worker_recovery
m=$p.fixed_stage
w=$PWD/bench/soak/rattle/worker_recovery
python -B -m "$m.source"
out=$(mktemp -d)
mkdir "$out/work" "$out/native"
ln -s "$(realpath ../.tools)" "$out/.tools"
cp "$n/launch" "$out/native/"
n=$out/native
git archive c50acb2e src/rattle | tar -xC "$out/work"
stage idle_return/idle
stage keep_one/guard
publish guarded
stage fixed_stage/stage
publish stage
stage activation/hold
publish hold
(cd "$n" && sha256sum -c "$w/fixed_stage/hashes")
```

Use an isolated host, run the commands separately and inspect each
exit. A nonzero capture can be an original threshold miss. A partial
run or wrong binary must fail strict replay. We serialize the listener
commands on one host and use direct loopback only after namespace
creation is denied.

```bash
run_fixed() {
    flock ../scratch/wire/timing.lock taskset -c 2-4 python tools/netns.py python -B -m "$@"
}
data=$(mktemp -d)
run_fixed "$m.controls" "$n" "$data/controls"
run_fixed "$m.capture" "$n" "$data/first"
run_fixed "$m.capture" "$n" "$data/review" --reverse
python -B -m "$m.replay" "$data"
python -B -m "$m.replay"
python -B -m unittest "$m.test_stage" "$p.guarded_residency.test_bands"
lean -DwarningAsError=true "$w/keep_one/Guard.lean"
python -B -m "$p.idle_return.model.check"
python -B -m tests.server.shutdown.handover.rattle.model.check
```
