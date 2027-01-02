#!/usr/bin/env bash
# One VM, private loopback, a separate cgroup for each process generation.
set -euo pipefail
workload=${WORKLOAD:-default}
if [[ ${RSS_ROLLUP:-0} == 1 && $workload != default ]]; then
  echo "RSS diagnostics require the default rollout" >&2
  exit 2
fi

prefix=/sys/fs/cgroup/wirelab
groups=("$prefix-before" "$prefix-candidate" "$prefix-after")
nofile=512:512
case "$workload" in
  units|managed|queue|managed-rc12|queue-rc12)
    # systemd owns these units and delegates their leaves to the wrappers.
    echo "workload=$workload" >> "$RESULTS/machine.txt"
    exec bash scripts/origin/guest.sh "$workload"
    ;;
  default|supervised|rc11|rc12) ;;
  download|backlog)
    groups=("$prefix"-{promotion,rollback}-{0,1})
    # Only the backlog client keeps this limit. The origins and nginx use 512.
    if [[ $workload == backlog ]]; then nofile=2048:2048; fi
    ;;
  nginx) groups=("$prefix"-{a1,b1,b2,a2}) ;;
  *) echo "Unknown rollout workload" >&2; exit 2 ;;
esac
echo "workload=$workload" >> "$RESULTS/machine.txt"
python3 -B -m unittest evidence.server_build.test_edge \
  evidence.server_build.97696b55.rollout.test_run \
  evidence.server_build.b9923a21.rollout.test_run \
  evidence.server_build.d51511ae.rollout.test_run \
  evidence.server_build.d994cb7c.rollout.test_run \
  evidence.server_build.d994cb7c.rollout.test_loss \
  evidence.server_build.b9923a21.rollout.test_supervised \
  evidence.server_build.b9923a21.rollout.test_samples \
  evidence.server_build.b9923a21.rollout.test_takeover \
  evidence.server_build.b9923a21.rollout.test_pressure \
  evidence.server_build.b9923a21.rollout.test_proxy_queue \
  evidence.server_build.b9923a21.rollout.test_download \
  evidence.server_build.b9923a21.rollout.test_backlog

echo '+cpu +memory +cpuset' > /sys/fs/cgroup/cgroup.subtree_control
for group in "${groups[@]}"; do
  mkdir "$group"
  echo '400000 100000' > "$group/cpu.max"
  echo 536870912 > "$group/memory.max"
  echo 0 > "$group/memory.swap.max"
done
cat "${groups[1]}/cpuset.cpus.effective" >> "$RESULTS/machine.txt"
export DOTNET_PROCESSOR_COUNT=4 DOTNET_GCHeapHardLimit=0x6000000
isolated=(prlimit --nofile="$nofile" python3 -B tools/netns.py python3 -B -m)
status=0
case "$workload" in
  download|backlog)
    module="evidence.server_build.b9923a21.rollout.$workload"
    report="$RESULTS/$workload.json"
    "${isolated[@]}" "$module" --hosted "$prefix" "$RC9_ZIP" "$RC10_ZIP" "$NGINX" "$report" \
      > "$RESULTS/$workload.trace" || status=$?
    echo "$status" > "$RESULTS/exit.txt"
    replay=0
    python3 -B -m "$module" --hosted --replay "$report" > "$RESULTS/replay.trace" || replay=$?
    [[ $status == "$replay" ]]
    cmp "$RESULTS/$workload.trace" "$RESULTS/replay.trace"
    exit "$status"
    ;;
  nginx)
    trap 'echo "$?" > "$RESULTS/exit.txt"' EXIT
    "${isolated[@]}" bench.soak.origin.nginx.run check "$RC10_ZIP" "$NGINX" "$RESULTS/check"
    "${isolated[@]}" bench.soak.origin.nginx.run compare "$RC10_ZIP" "$NGINX" "$RESULTS/compare" \
      --group-prefix "$prefix"
    python3 -B -m bench.soak.origin.nginx.report --hosted "$RESULTS/compare" > "$RESULTS/score.jsonl"
    exit 0
    ;;
  rc12)
    module=evidence.server_build.d51511ae.rollout.run
    archives=("$RC11_ZIP" "$RC12_ZIP")
    ;;
  rc11)
    module=evidence.server_build.d994cb7c.rollout.run
    archives=("$RC10_ZIP" "$RC11_ZIP")
    ;;
  default|supervised)
    module=evidence.server_build.b9923a21.rollout.run
    if [[ $workload == supervised ]]; then module=evidence.server_build.b9923a21.rollout.supervised; fi
    archives=("$RC9_ZIP" "$RC10_ZIP")
    ;;
esac

options=()
if [[ ${RSS_ROLLUP:-0} == 1 ]]; then
  options+=(--rss-rollup)
  echo "rollout RSS diagnostics on Standard_D4s_v7" >> "$RESULTS/machine.txt"
fi
"${isolated[@]}" "$module" "$NGINX" "${archives[@]}" "$RESULTS" \
  --groups "${groups[@]}" "${options[@]}" || status=$?
echo "$status" > "$RESULTS/exit.txt"
if (( status != 0 )); then exit "$status"; fi

# Replay the new receipts independently of the original GitHub run metadata.
python3 -B - "$RESULTS" "$workload" <<'PY'
import gzip
from importlib import import_module
import json
import os
from pathlib import Path
import sys

from bench.rollout.receipts.replay import require
from bench.soak.origin.observer import rollup

folder, workload = Path(sys.argv[1]), sys.argv[2]
report = json.loads((folder / "report.json").read_bytes())
traffic = gzip.decompress((folder / "traffic.json.gz").read_bytes())
trace = (folder / "switches.trace").read_text()
status = int((folder / "exit.txt").read_text())
if workload == "rc12":
    from evidence.server_build.d51511ae.rollout import replay
    replay.check(report, traffic, trace, status, folder, os.environ["HARNESS"])
elif workload == "rc11":
    replay = import_module("evidence.server_build.d994cb7c.rollout.replay")
    replay.check(report, traffic, trace, status)
else:
    replay = import_module("evidence.server_build.b9923a21.rollout.replay")
    replay.check(report, traffic, trace, status, fallback=replay.run.RC9)
if workload == "supervised":
    # supervised.review expects a GitHub runner header. Bind these checks
    # to the Azure guest and the same application, writer and nginx digests.
    from evidence.server_build.b9923a21.rollout import supervised
    machine = (folder / "machine.txt").read_text().splitlines()
    run = replay.run
    expected = {run.RC9, run.RC10, run.PROBE, run.targets(run.RC9)[1].record["harness"],
                "workload=supervised", report["nginx"], *(build["archive"] for build in report["builds"])}
    require(machine[:2] == ["azure-rollout", os.environ["HARNESS"]] and
            expected <= {line.split()[0] for line in machine if line.strip()}, "different Azure inputs")
    data = json.loads(traffic)
    handoffs = supervised.handoffs(report, data["workers"])
    supervised.progress(data, report["switches"])
    (folder / "supervised.trace").write_text(handoffs)
if os.environ.get("RSS_ROLLUP") == "1":
    with (folder / "rollup.json").open("x") as file:
        print(json.dumps(rollup.summarize(report), indent=2), file=file)
PY
