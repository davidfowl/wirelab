#!/usr/bin/env bash
# One VM, private loopback. Same per-generation budgets as origin-rollout.yml.
set -euo pipefail
python3 -B -m unittest evidence.server_build.test_edge \
  evidence.server_build.97696b55.rollout.test_run \
  evidence.server_build.b9923a21.rollout.test_run \
  evidence.server_build.b9923a21.rollout.test_samples

prefix=/sys/fs/cgroup/wirelab
echo '+cpu +memory +cpuset' > /sys/fs/cgroup/cgroup.subtree_control
groups=("$prefix-before" "$prefix-candidate" "$prefix-after")
for group in "${groups[@]}"; do
  mkdir "$group"
  echo '400000 100000' > "$group/cpu.max"
  echo 536870912 > "$group/memory.max"
  echo 0 > "$group/memory.swap.max"
done
cat "$prefix-candidate/cpuset.cpus.effective" >> "$RESULTS/machine.txt"
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
status=0
prlimit --nofile=512:512 python3 -B tools/netns.py \
  python3 -B -m evidence.server_build.b9923a21.rollout.run \
  "$NGINX" "$RC9_ZIP" "$RC10_ZIP" "$RESULTS" --groups "${groups[@]}" || status=$?
echo "$status" > "$RESULTS/exit.txt"
if (( status != 0 )); then exit "$status"; fi

# Replay the new receipts, independently of the original GitHub run metadata.
python3 -B - "$RESULTS" <<'PY'
import gzip
from importlib import import_module
import json
from pathlib import Path
import sys

replay = import_module("evidence.server_build.b9923a21.rollout.replay")
folder = Path(sys.argv[1])
replay.check(json.loads((folder / "report.json").read_bytes()),
             gzip.decompress((folder / "traffic.json.gz").read_bytes()),
             (folder / "switches.trace").read_text(),
             int((folder / "exit.txt").read_text()), fallback=replay.run.RC9)
PY
