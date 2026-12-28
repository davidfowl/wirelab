# Reproduce the line buffer experiment

Run from the repository root. Replay the stored observations without
the measured executables, including the Lean gate and waveform checks.

```bash
source env.sh
sc=bench/deployment/footprint/first_fill/writer/reconnect/frames/scratch
sm=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch
python -B -m "$sm.native.report"
python -B -m "$sm.native.prefixes"
python -B -m unittest "$sm.native.test_report"
```

For live results use an otherwise quiet Linux x64 machine with CPUs 0–4,
the repository toolchain and the pinned commit in Git. The host runs on
0–3 and the paced client on 4. The separate paused test uses 0–3 for
both sides. Inspect only the binaries built for this experiment.

```bash
set -e
export DOTNET_PROCESSOR_COUNT=4
work=$(mktemp -d)
bash "$sc/native/build.sh" "$work"
python -B -m "$sm.native.check" "$work"
taskset -c 0-3 python -B -m "$sm.native.run" "$work"
taskset -c 0-3 python -B -m "$sm.native.paused" "$work"
taskset -c 0-3 python -B -m "$sm.native.paused" "$work" --followup
python -B -m "$sm.native.report" "$work"
python -B -m "$sm.native.prefixes" "$work"
dotnet build verification/inspect -c Release --disable-build-servers
python -B -m "$sm.bridge" "$work"
WIRELAB_LINE_PAIR="$work" WIRELAB_LINE_DLL="$work/scratch/jit/Http11.dll" \
  python -B -m unittest "$sm.test_bridge" "$sm.test_helper"
```

Fresh builds can have different hashes because of build paths. With an
explicit directory both reports rehash the live binaries against its
own capture. The proof replay uses the same manifest. Use a fresh
directory for another run. No prebuilt host or dump is stored here.
