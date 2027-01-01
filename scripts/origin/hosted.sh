#!/usr/bin/env bash
# One fresh GitHub Ubuntu runner. Never install over an existing service.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && $(cat /proc/1/comm) == systemd ]]
source env.sh
out=$RUNNER_TEMP/results
mkdir "$out"
archive=$RUNNER_TEMP/writer.zip
base=/opt/wirelab
logs=/run/wirelab-test
unit=wirelab-origin@.service
ports=(8100 8101)
mode=${1:---units}
[[ $mode == --units || $mode == --rollout || $mode == --queue ]]
if [[ $mode != --units ]]; then
  ports+=(8102)
  fallback=$RUNNER_TEMP/fallback.zip
fi
units=()
for port in "${ports[@]}"; do units+=("wirelab-origin@$port.service"); done
test ! -e /run/systemd/system/$unit
test ! -e /etc/systemd/system/$unit
sudo mkdir "$base" "$logs"
sudo install -m 644 scripts/origin/service.py "$base"
sudo mkdir "$base/dotnet"
sudo cp -r "$DOTNET_ROOT"/{dotnet,host,shared} "$base/dotnet/"
{
  echo "$GITHUB_SHA $GITHUB_RUN_ID $GITHUB_RUN_ATTEMPT"
  systemctl --version | head -1
  uname -r
  "$base/dotnet/dotnet" --list-runtimes
  sha256sum "$archive" "$base/service.py" "scripts/origin/$unit" | cut -d' ' -f1
} > "$out/machine.txt"
stage=$RUNNER_TEMP/verified
python3 -B - "$archive" "$stage" "${fallback:-}" <<'PY'
import sys
from pathlib import Path
from evidence.server_build import edge, reader
from evidence.server_build.b9923a21.rollout import run
if reader._runtime() != "11.0.1":
    raise ValueError("different runtime")
fallback, writer = run.targets(run.RC9)
root = Path(sys.argv[2])
_, verify = edge.stage(root / "writer", Path(sys.argv[1]), writer)
verify()
if sys.argv[3]:
    _, verify = edge.stage(root / "fallback", Path(sys.argv[3]), fallback)
    verify()
PY
sudo install -m 644 "scripts/origin/$unit" /run/systemd/system/
sudo mkdir "/run/systemd/system/$unit.d"
for port in "${ports[@]}"; do
  profile=writer
  if [[ -n ${fallback:-} && $port != 8101 ]]; then profile=fallback; fi
  files="$stage/$profile/bench/soak/csharp/bin/Release/net11.0"
  (cd "$files" && sha256sum ./*) > "$out/$port.sha256"
  sudo mkdir -p "$base/origins/$port"
  sudo install -m 644 "$files"/* "$base/origins/$port/"
  sudo touch "$logs/$port.out" "$logs/$port.err"
done
sudo ip netns add wirelab-test
cleanup() {
  local result=$? failed=0 pids status
  trap - EXIT
  for name in "${units[@]}"; do
    if (( result != 0 )); then
      sudo systemctl show "$name" -p ActiveState -p Result -p ExecMainStatus >> "$out/failure.txt" || failed=1
    fi
    sudo systemctl stop "$name" || failed=1
    status=$(sudo systemctl show "$name" -p ActiveState --value) || failed=1
    [[ $status == inactive ]] || failed=1
  done
  pids=$(sudo ip netns pids wirelab-test) || failed=1
  [[ -z $pids ]] || failed=1
  if (( result != 0 )); then
    sudo awk -F: '/^(PermissionError|ValueError|OSError|FileNotFoundError|FileExistsError):/ {print $1}' "$logs"/*.err >> "$out/failure.txt" || failed=1
  fi
  sudo ip netns delete wirelab-test || failed=1
  echo "$result $failed" > "$out/exit.txt"
  (( failed == 0 )) || exit 2
  exit "$result"
}
trap cleanup EXIT
sudo ip -n wirelab-test link set lo up
sudo tee "/run/systemd/system/$unit.d/runner.conf" >/dev/null <<'UNIT'
[Service]
NetworkNamespacePath=/run/netns/wirelab-test
StandardOutput=append:/run/wirelab-test/%i.out
StandardError=append:/run/wirelab-test/%i.err
UNIT
sudo systemctl daemon-reload
sudo systemd-analyze verify "/run/systemd/system/$unit"
# ip netns exec remounts sysfs. Check what each entry method sees on
# this kernel, before starting a unit. Only change the network namespace
# of the observer so the original cgroup v2 mount remains visible.
controllers=/sys/fs/cgroup/cgroup.controllers
if sudo ip netns exec wirelab-test test -f "$controllers"; then
  echo 'ip-netns cgroup-v2 visible' >> "$out/machine.txt"
else
  echo 'ip-netns cgroup-v2 unavailable' >> "$out/machine.txt"
fi
enter=(sudo nsenter --net=/run/netns/wirelab-test --)
"${enter[@]}" test -f "$controllers"
[[ $(stat -Lc '%d:%i' "$controllers") == $("${enter[@]}" stat -Lc '%d:%i' "$controllers") ]]
echo 'nsenter cgroup-v2 matched' >> "$out/machine.txt"
if [[ -n ${fallback:-} ]]; then
  sha256sum "$fallback" "$NGINX" | cut -d' ' -f1 >> "$out/machine.txt"
  status=0
  runner=("${enter[@]}" env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory "GIT_CONFIG_VALUE_0=$PWD" python3 -B -m)
  if [[ $mode == --queue ]]; then
    "${runner[@]}" scripts.origin.queued_switch "$NGINX" "$out" || status=$?
  else
    "${runner[@]}" scripts.origin.rollout "$NGINX" "$fallback" "$archive" "$out" || status=$?
  fi
  echo "$status" > "$out/capture.txt"
  (( status == 0 )) || exit "$status"
  if [[ $mode == --queue ]]; then
    python3 -B -m scripts.origin.queued_switch --replay "$out/queue.json" > "$out/queue.trace"
  else
    python3 -B -m scripts.origin.rollout --replay "$out" > "$out/service.trace"
  fi
else
  "${enter[@]}" python3 -B -m scripts.origin.managed "$out"
fi
for port in "${ports[@]}"; do
  (cd "$base/origins/$port" && sha256sum --quiet -c "$out/$port.sha256")
done
