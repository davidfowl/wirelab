#!/usr/bin/env bash
# One archived C# process on private loopback. The load driver shares the VM.
set -euo pipefail
[[ $MODE == recovery && $(git rev-parse HEAD) == "$HARNESS" && $(nproc) == 4 ]] || exit 2
git merge-base --is-ancestor "$REVISION" "$HARNESS"
source env.sh
python3 -B -m scripts.azure.recovery
{
  echo "workload=$WORKLOAD"
  echo "$REVISION"
  sha256sum "$NGINX" "$LOAD_ZIP"
} >> "$RESULTS/machine.txt"
python3 -B -m unittest evidence.server_build.97696b55.resources.level.test_repeat \
  evidence.server_build.b9923a21.resources.test_waiter \
  bench.soak.origin.split.test_local bench.soak.origin.test_trial \
  evidence.server_build.b9923a21.resources.test_recovery

case "$WORKLOAD" in
  recovery)
    observer=evidence.server_build.97696b55.resources.level.repeat
    args=(--cadence-seconds 30 --output "$RESULTS/waves.json")
    ;;
  waiter)
    observer=evidence.server_build.b9923a21.resources.waiter
    args=(--output "$RESULTS/waiter.json")
    ;;
  mixed|half)
    rate=200
    if [[ $WORKLOAD == half ]]; then rate=100; fi
    observer=bench.soak.origin.split.host
    build=$(mktemp -d)
    dotnet build bench/soak/origin/split/Counter/Counter.csproj -c Release \
      --artifacts-path "$build" --disable-build-servers
    counter="$build/bin/Counter/release/Counter.dll"
    sha256sum "$counter" >> "$RESULTS/machine.txt"
    args=(--local-resources --language dotnet --root left --rate "$rate"
          --counter "$counter" --output "$RESULTS/mixed")
    ;;
  *) exit 2 ;;
esac

echo '+cpu +memory +cpuset' > /sys/fs/cgroup/cgroup.subtree_control
leaf=$(mktemp -d /sys/fs/cgroup/wirelab-XXXXXXXX)
echo '400000 100000' > "$leaf/cpu.max"
echo 536870912 > "$leaf/memory.max"
echo 0 > "$leaf/memory.swap.max"
cat "$leaf/cpuset.cpus.effective" >> "$RESULTS/machine.txt"
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
status=0
prlimit --nofile=512:512 python3 -B tools/netns.py python3 -B -m "$observer" \
  --records "$RESULTS/records" --revision "$REVISION" --origin-group "$leaf" \
  --nginx "$NGINX" --archive "$LOAD_ZIP" "${args[@]}" || status=$?
echo "$status" > "$RESULTS/exit.txt"
rmdir "$leaf"
if [[ $WORKLOAD == mixed || $WORKLOAD == half ]]; then
  echo "Shared-host diagnostic only. Cannot qualify a service tier."
  [[ $status == 3 ]]
else
  exit "$status"
fi
