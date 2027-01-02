#!/usr/bin/env bash
# One disposable Azure rollout guest, after archive and nginx validation.
set -euo pipefail
mode=${1:?}
case "$mode" in
  units|managed|queue|managed-rc12|queue-rc12) ;;
  *) exit 2 ;;
esac
[[ $EUID == 0 && ${MODE:-} == rollout && ${WORKLOAD:-} == "$mode" ]]
[[ -z ${GITHUB_ACTIONS:-} && $(cat /proc/1/comm) == systemd ]]
[[ ${HARNESS:?} == "$(git rev-parse HEAD)" && $HARNESS == "${REVISION:?}" ]]
[[ ${RESULTS:?} == /* && $(head -1 "$RESULTS/machine.txt") == azure-rollout ]]
umask 077
out=$RESULTS/service
mkdir "$out"
options=()
if [[ $mode == *-rc12 ]]; then
  options=(--rc12)
  archive=${RC12_ZIP:?}
  fallback=${RC11_ZIP:?}
else
  archive=${RC10_ZIP:?}
  if [[ $mode != units ]]; then fallback=${RC9_ZIP:?}; fi
fi
base=/opt/wirelab
logs=/run/wirelab-test
unit=wirelab-origin@.service
ports=(8100 8101)
if [[ $mode != units ]]; then ports+=(8102); fi
units=()
for port in "${ports[@]}"; do units+=("wirelab-origin@$port.service"); done
test ! -e /run/systemd/system/$unit
test ! -e /etc/systemd/system/$unit
# The deployment tree must be traversable by the two dynamic service
# users. Leave the checkout, downloaded inputs, logs and results private.
mkdir -m 755 "$base"
mkdir "$logs"
install -m 644 scripts/origin/service.py "$base"
mkdir -m 755 "$base/dotnet" "$base/origins"
cp -r "$DOTNET_ROOT"/{dotnet,host,shared} "$base/dotnet/"
chmod -R a+rX "$base/dotnet"
{
  echo "$HARNESS $mode"
  if [[ $mode == *-rc12 ]]; then echo "vm_size=${ORIGIN_SIZE:?}"; fi
  systemctl --version | head -1
  uname -r
  "$base/dotnet/dotnet" --list-runtimes
  sha256sum "$archive" "$base/service.py" "scripts/origin/$unit" | cut -d' ' -f1
} > "$out/machine.txt"
stage=$(mktemp -d)
python3 -B - "$archive" "$stage" "${fallback:-}" "$mode" <<'PY'
import sys
from pathlib import Path
from evidence.server_build import edge, reader
from scripts.origin.rollout import services
if reader._runtime() != "11.0.1":
    raise ValueError("different runtime")
fallback, writer = services(sys.argv[4].endswith("-rc12")).targets()
root = Path(sys.argv[2])
_, verify = edge.stage(root / "writer", Path(sys.argv[1]), writer)
verify()
if sys.argv[3]:
    _, verify = edge.stage(root / "fallback", Path(sys.argv[3]), fallback)
    verify()
PY
install -m 644 "scripts/origin/$unit" /run/systemd/system/
mkdir "/run/systemd/system/$unit.d"
for port in "${ports[@]}"; do
  profile=writer
  if [[ -n ${fallback:-} && $port != 8101 ]]; then profile=fallback; fi
  files="$stage/$profile/bench/soak/csharp/bin/Release/net11.0"
  (cd "$files" && sha256sum ./*) > "$out/$port.sha256"
  mkdir -m 755 "$base/origins/$port"
  install -m 644 "$files"/* "$base/origins/$port/"
  touch "$logs/$port.out" "$logs/$port.err"
done
ip netns add wirelab-test
cleanup() {
  local result=$? failed=0 pids status
  trap - EXIT
  for name in "${units[@]}"; do
    if (( result != 0 )); then
      systemctl show "$name" -p ActiveState -p Result -p ExecMainStatus >> "$out/failure.txt" || failed=1
    fi
    systemctl stop "$name" || failed=1
    status=$(systemctl show "$name" -p ActiveState --value) || failed=1
    [[ $status == inactive ]] || failed=1
  done
  pids=$(ip netns pids wirelab-test) || failed=1
  [[ -z $pids ]] || failed=1
  if (( result != 0 )); then
    awk -F: '/^(PermissionError|ValueError|OSError|FileNotFoundError|FileExistsError):/ {print $1}' "$logs"/*.err >> "$out/failure.txt" || failed=1
  fi
  ip netns delete wirelab-test || failed=1
  echo "$result $failed" > "$out/exit.txt"
  (( failed == 0 )) || exit 2
  exit "$result"
}
trap cleanup EXIT
ip -n wirelab-test link set lo up
tee "/run/systemd/system/$unit.d/runner.conf" >/dev/null <<'UNIT'
[Service]
NetworkNamespacePath=/run/netns/wirelab-test
StandardOutput=append:/run/wirelab-test/%i.out
StandardError=append:/run/wirelab-test/%i.err
UNIT
systemctl daemon-reload
systemd-analyze verify "/run/systemd/system/$unit"
# Keep the host cgroup mount. ip netns exec can remount sysfs (#532).
controllers=/sys/fs/cgroup/cgroup.controllers
enter=(nsenter --net=/run/netns/wirelab-test --)
"${enter[@]}" test -f "$controllers"
[[ $(stat -Lc '%d:%i' "$controllers") == $("${enter[@]}" stat -Lc '%d:%i' "$controllers") ]]
echo 'nsenter cgroup-v2 matched' >> "$out/machine.txt"
if [[ -n ${fallback:-} ]]; then
  sha256sum "$fallback" "$NGINX" | cut -d' ' -f1 >> "$out/machine.txt"
  status=0
  runner=("${enter[@]}" python3 -B -m)
  if [[ $mode == queue || $mode == queue-rc12 ]]; then
    "${runner[@]}" scripts.origin.queued_switch "$NGINX" "$out" "${options[@]}" || status=$?
  else
    "${runner[@]}" scripts.origin.rollout "$NGINX" "$fallback" "$archive" "$out" "${options[@]}" || status=$?
  fi
  echo "$status" > "$out/capture.txt"
  (( status == 0 )) || exit "$status"
  if [[ $mode == queue || $mode == queue-rc12 ]]; then
    python3 -B -m scripts.origin.queued_switch --replay "$out/queue.json" "${options[@]}" > "$out/queue.trace"
  else
    python3 -B -m scripts.origin.rollout --replay "$out" "${options[@]}" > "$out/service.trace"
  fi
else
  "${enter[@]}" python3 -B -m scripts.origin.managed "$out"
fi
for port in "${ports[@]}"; do
  (cd "$base/origins/$port" && sha256sum --quiet -c "$out/$port.sha256")
done
