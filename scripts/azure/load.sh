#!/usr/bin/env bash
# One disposable origin, one independent driver, one 600-second C# writer trial.
set -euo pipefail
[[ $EUID == 0 && $RESULTS == /* && -d $RESULTS ]] || exit 2
exec >"$RESULTS/load.log" 2>&1
status=2
leaf=
finish() {
  if [[ -n $leaf ]]; then
    rmdir "$leaf" || status=2
  fi
  echo "$status" > "$RESULTS/status"
  exit "$status"
}
trap finish EXIT

source env.sh
[[ $(nproc) == 4 && -x $NGINX && -f ${LOAD_ZIP:-$RC10_ZIP} ]] || { echo "Wrong host or missing inputs"; exit 2; }
[[ $DRIFT_PPB =~ ^[1-9][0-9]*$ && $ERROR_NS =~ ^[1-9][0-9]*$ ]] || { echo "Invalid clock bounds"; exit 2; }
case "$RATE" in
  100|200) tier=(--rate "$RATE") ;;
  400) tier=(--stress) ;;
  *) echo "Invalid load tier"; exit 2 ;;
esac

if [[ -n ${LOAD_ZIP:-} ]]; then
  candidate=(--records "$RESULTS/records" --revision "$REVISION" --archive "$LOAD_ZIP")
else
  candidate=(
    --records evidence/server_build/b9923a21
    --revision b9923a213f3c5b19a75e137ca252a088fd195573
    --probe-revision 65a2276205b3ba8774af704f70c7cc923979a944
    --archive "$RC10_ZIP"
  )
fi
candidate+=(--language dotnet --root left)
harness=$(git rev-parse HEAD)
{
  echo "rate=$RATE drift_ppb=$DRIFT_PPB error_ns=$ERROR_NS"
  dpkg-query -W openssh-client time
} >> "$RESULTS/machine.txt"
python3 -B -m evidence.server_build.trial "${candidate[@]}" --nginx "$NGINX" > "$RESULTS/inspection.json"
build=$(mktemp -d)
dotnet build bench/soak/origin/split/Counter/Counter.csproj -c Release \
  --artifacts-path "$build" --disable-build-servers
counter="$build/bin/Counter/release/Counter.dll"
sha256sum "$counter" | cut -d' ' -f1 >> "$RESULTS/machine.txt"

export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
echo '+cpu +memory +cpuset' > /sys/fs/cgroup/cgroup.subtree_control
leaf=$(mktemp -d /sys/fs/cgroup/wirelab-XXXXXXXX)
echo '400000 100000' > "$leaf/cpu.max"
echo 536870912 > "$leaf/memory.max"
echo 0 > "$leaf/memory.swap.max"
cat "$leaf/cpuset.cpus.effective" >> "$RESULTS/machine.txt"

out="$RESULTS/trial"
live=0 replay=0 app=0 timing=0
pair=(scripts/azure/pair.py)
if [[ ${LOAD_WITNESS:-0} == 1 ]]; then
  pair=(-m scripts.azure.pair --witness)
fi
echo "load_witness=${LOAD_WITNESS:-0}" >> "$RESULTS/machine.txt"
timeout --kill-after=30s 15m python3 -B "${pair[@]}" "$RESULTS" "$harness" \
  "${candidate[@]}" --nginx "$NGINX" --counter "$counter" --output "$out" \
  --origin-group "$leaf" --drift-ppb "$DRIFT_PPB" --error-ns "$ERROR_NS" "${tier[@]}" || live=$?
python3 -B -m evidence.server_build.trial "${candidate[@]}" --plan "$out/plan.json" \
  --replay "$out/traffic.jsonl" "$out/samples.jsonl" > "$RESULTS/replay.json" || replay=$?
python3 -B -m bench.soak.origin.split.application "$out" > "$RESULTS/application.json" || app=$?
if [[ ${LOAD_WITNESS:-0} == 1 ]]; then
  python3 -B -m bench.soak.origin.split.witness --require-clocks --audit "$RESULTS" "$harness" \
    > "$RESULTS/timing.json" || timing=$?
fi
echo "live=$live replay=$replay application=$app timing=$timing"

# Replay and live must agree. A clean stress observation is never a service pass.
[[ $live == "$replay" ]] || exit 2
cmp "$out/score.json" "$RESULTS/replay.json"
jq -e --arg rate "$RATE" '
  (.misses | type) == "array" and .stress == ($rate == "400") and .control == false
' "$RESULTS/application.json" >/dev/null
case "$RATE/$live/$app" in
  100/0/0|200/0/0) status=0 ;;
  400/3/3) status=3 ;;
  100/[01]/[01]|200/[01]/[01]|400/[13]/[13]) status=1 ;;
esac

# Never promote a miss to inconclusive. An uncovered diagnostic cannot
# support either a clean service result or a clean stress observation.
if [[ $timing != 0 && $status != 1 ]]; then
  status=2
fi
