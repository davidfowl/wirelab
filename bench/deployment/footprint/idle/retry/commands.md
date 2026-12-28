# Repeat the idle retry experiment

Use the repository toolchain from the root on Linux x64. The recorded
run used .NET SDK 11.0.101 and runtime 11.0.1. [Both source exports](edit.py)
start at [90329ad4](https://github.com/davidfowl/wirelab/tree/90329ad4/src/csharp).
The native driver names the retry arm `scratch` and runs the stock
executable again under the name `repeat`. The [idle census](quiet/) has
a separate application and a deliberate positive control.

## Check the published evidence

```bash
set -e
source env.sh
d=bench/deployment/footprint/idle/retry
m=bench.deployment.footprint.idle.retry
bash scripts/ci/vigil.sh
vigil/bin/vigil check spec/vigil/idle_retry.vigil --no-reduce
vigil/bin/vigil mutants spec/vigil/idle_retry.vigil
python -B -m "$m.quiet.report"
python -B -m "$m.heap.report"
python -B -m unittest "$m.quiet.test_report"
python -B -m "$m.report"
python -B -m "$m.check_tla"
lean -DwarningAsError=true "$d/IdleRetry.lean"
```

Set `TLC_JAR` to the jar used by [the existing socket model](../../../../../tla/check-socket-watch.py)
if it is outside the sibling scratch directory. The checker verifies
its digest. The report checks that the DLL identities in the trace match
the recorded compiler inputs. It replays the original Python and Lean
decisions, including failures. A matching decision does not imply a
passing performance target.

## Build and run

Use a new work directory. Reserve CPUs 0–3 for the server and 4 for
the paced driver. Avoid concurrent builds during timing. Run listeners
through `python tools/netns.py` when available. Here namespace creation
was denied. We ran the controlled listener on ephemeral loopback ports
and coordinated exclusive use of the benchmark ports.

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=4
work=$(mktemp -d)
n=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch.native
bash "$d/build.sh" "$work"
python -B -m bench.deployment.footprint.idle.session.check "$work"
python -B -m "$n.check" "$work"
python -B -m "$m.trace" "$work" "$work/observed.trace"
python -B -m "$m.race"
taskset -c 0-3 python -B -m "$n.run" "$work"
python -B -m "$m.report" "$work" "$work/observed.trace"
```

Run the [instruction checks](verification.md) on the same directory.
For the independent time samples see [quiet](quiet/). The
[build](build.sh) checks each managed DLL against the Native AOT
compiler input. The [trace recorder](trace.py) hosts those DLLs
under the JIT. The [race replay](race.py) builds separate, instrumented
libraries. Neither instrumented library participates in timing.

## Reload the transport after the await

Use the same setup, driver, port and CPU reservations as above.
In the second trace the candidate is still called `retry`. Each pair
has its own manifest and its own two copies of a stock executable.

```bash
python -B -m "$m.reload.quiet.report"
python -B -m "$m.reload.heap" report
python -B -m "$m.reload.report"

# Fresh build and replay
reload_work=$(mktemp -d)
bash "$d/build.sh" "$reload_work" reload
python -B -m bench.deployment.footprint.idle.session.check "$reload_work"
python -B -m "$n.check" "$reload_work"
python -B -m "$m.trace" "$reload_work" "$reload_work/observed.trace"
python -B -m "$m.race" reload
taskset -c 0-3 python -B -m "$n.run" "$reload_work"
python -B -m "$m.reload.report" "$reload_work" "$reload_work/observed.trace"
python -B -m "$m.verify" --reload "$reload_work"

# Independent heap census
heap=$(mktemp -d)
python -B -m "$m.reload.heap" build "$heap"
taskset -c 0-3 python -B -m "$m.reload.heap" capture "$heap"
python -B -m "$m.reload.heap" report "$heap"
```

Use the [second quiet trial](reload/quiet/) for fresh duration samples.

## Share one empty read between transports

Use the same setup and reservations as above. [Common](common/) has
its own measurements and controlled traces. The [race](model.md#can-a-successful-response-hide-a-missed-wakeup)
adds a barrier to both private builds. Always use a fresh directory
for new evidence.

```bash
python -B -m "$m.common.quiet.report"
python -B -m "$m.common.heap" report
python -B -m "$m.report" --common
vigil/bin/vigil judge spec/vigil/idle_retry.vigil spec/vigil/traces/idle_retry_common.trace --unit ns
vigil/bin/vigil judge spec/vigil/idle_race.vigil spec/vigil/traces/idle_race.trace --unit ns

common=$(mktemp -d)
bash "$d/build.sh" "$common" common
python -B -m bench.deployment.footprint.idle.session.check "$common"
python -B -m "$n.check" "$common"
python -B -m "$m.trace" "$common" "$common/observed.trace"
python -B -m "$m.race" common --trace "$common/race.trace"
taskset -c 0-3 python -B -m "$n.run" "$common"
python -B -m "$m.report" --common "$common" "$common/observed.trace"
python -B -m "$m.verify" --common "$common"
```

Repeat the [heap census](common/heap.md) and [quiet observations](common/quiet/)
separately from the timed workload.
