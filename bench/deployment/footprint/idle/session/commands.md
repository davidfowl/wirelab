# Reproduce the session split

Run from the repository root on Linux x64 with the pinned Git history,
.NET SDK 11.0.101, runtime 11.0.1 and the repository Lean toolchain.
The three measurements build separate hosts from the same [source
pin and edit](edit.py). The heap and split-field drivers use the name
`step`. The Native AOT driver calls that same edit `scratch` to reuse the
[paired comparison](../../first_fill/writer/reconnect/frames/scratch/native/).

## Recount the published results

```bash
source env.sh
m=bench.deployment.footprint.idle.session
dir=bench/deployment/footprint/idle/session
python -B -m "$m.heap.report"
python -B -m unittest "$m.heap.test_report"
python -B -m "$m.fragment.run" report "$dir/fragment"
python -B -m "$m.report"
```

The last command replays the clock and paired CPU and memory decisions
in Lean and Python. A successful replay means both procedures agreed,
including any failed targets. The stored hashes identify builds. They
cannot establish which requests got replies without the original peers.

## Build, test and measure

Use the [heap commands](heap/) and [split Host commands](fragment/)
for fresh JIT runs. Keep the timed parts separate from builds and
other load. The native server uses CPUs 0–3 and the paced client uses
CPU 4. Use a new private output directory for every series.

```bash
set -e
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
n=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native
work=$(mktemp -d)
bash "$dir/build.sh" "$work"
python -B -m "$m.check" "$work"
python -B -m "$n.check" "$work"
taskset -c 0-3 python -B -m "$n.run" "$work"
python -B -m "$m.report" "$work"
python -B -m "$m.proof" "$work"
python -B -m "$m.negative" "$work"
WIRELAB_SESSION_PAIR="$work" python -B -m unittest "$m.test_proof"
```

The [build](build.sh) compares the Release DLL with the input named by
the native compiler and matches runtime async symbols to the ordinary
executable's build ID. Diagnostic counters run on separate binaries.
Both the report and proof check the seven hashes of the fresh series.
A fresh directory can change a hash. Only the two managed inputs are
used for instruction checks.
