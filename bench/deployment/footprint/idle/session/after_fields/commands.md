# Repeat the comparison

From the root with the repository toolchain, Linux x64, .NET SDK
11.0.101 and .NET 11.0.1. The candidate is called `step` in the JIT
probes. It occupies the `scratch` slot of the shared Native AOT driver.

## Stored data

```bash
source env.sh
m=bench.deployment.footprint.idle.session.after_fields
d=bench/deployment/footprint/idle/session/after_fields
python -B -m "$m.fragment" report "$d"
python -B -m "$m.io.run" report "$d/io"
python -B -m "$m.heap.report"
```

The heap replay deliberately exits 1 for the two nonempty idle reads.
Keep that result visible. Run the remaining checks independently.

```bash
python -B -m unittest "$m.heap.test_report"
python -B -m "$m.report"
bash scripts/ci/vigil.sh
```

## Fresh capture

Use private empty directories. Reserve CPUs 0–3 for the server and
CPU 4 for the paced client. Keep timing separate from builds and other
measurements. All builds start from the same [pinned tree](../edit.py)
and only change disposable exports. The native compiler inputs and
runtime async symbols are checked as in the [previous trial](../commands.md).

```bash
set -e
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
p=bench.deployment.footprint.idle.session
n=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native
work=$(mktemp -d)
parts=$(mktemp -d)
bash "$d/build.sh" "$work"
python -B -m "$p.check" "$work"
python -B -m "$n.check" "$work"
python -B -m "$m.fragment" build "$parts"
taskset -c 0-3 python -B -m "$m.fragment" capture "$parts" > "$parts/trials.csv"
python -B -m "$m.fragment" report "$parts"
taskset -c 0-3 python -B -m "$n.run" "$work"
python -B -m "$m.report" "$work"
python -B -m "$m.verify" "$work"
python -B -m "$m.vigil.run" "$work" "$work/fresh.trace"
```

See the [suspended POST driver](io/), [frame census](heap/) and
[Vigil peer](vigil/) for their independent commands and limitations.
The stored counters support replay of the comparisons, including the
Linux process memory and clock checks. They do not reproduce individual
wire replies or verify the original binaries without the local builds.
