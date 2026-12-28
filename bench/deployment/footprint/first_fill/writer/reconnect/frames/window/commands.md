# Reproduce the receive-window trial

Run from the repository root. For the stored counters, paired decisions
and independent wave-clock replay use the first block.

```bash
source env.sh
wi=bench/deployment/footprint/first_fill/writer/reconnect/frames/window
wm=bench.deployment.footprint.first_fill.writer.reconnect.frames.window
nm=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native
python -B -m "$wm.report"
lean -DwarningAsError=true "$wi/Window.lean"
```

Fresh builds require the repository toolchain and the pinned revision
in Git. The [build](build.sh) uses the earlier Native AOT recipe with
the receive-window edit replacing the growth edit. The existing driver's
**scratch** label denotes the window build throughout this directory.
Use a fresh directory per run. Keep the timing interval free of other
builds and benchmarks. Linux x64, SDK 11.0.101, runtime 11.0.1, server
GC, CPUs 0–3 for the server and 4 for the paced client. The separate
paused runs use 0–3 for both.

```bash
set -e
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
work=$(mktemp -d)
bash "$wi/build.sh" "$work"
python -B -m "$wm.check" "$work"
python -B -m "$wm.leases"
python -B -m "$nm.check" "$work"
taskset -c 0-3 python -B -m "$nm.run" "$work"
taskset -c 0-3 python -B -m "$nm.paused" "$work"
taskset -c 0-3 python -B -m "$nm.paused" "$work" --followup
python -B -m "$wm.report" "$work"
dotnet build verification/inspect -c Release --disable-build-servers
WIRELAB_LINE_PAIR="$work" python -B -m unittest "$wm.test_reader"
python -B -m "$wm.bridge" "$work"
```

Use the same `work` for the [borrowed body check](borrowed/).
An explicit directory makes the report compare seven live binaries
with the run's manifest. Paths can affect fresh build hashes. The
build checks the managed inputs in the native compiler response file
and matches runtime async symbols to the measured executable via
the build ID. The proof replay requires the same manifest before
and after inspection. Stored JSON contains aggregate samples and
hashes. It cannot recheck the actual reply bytes.
