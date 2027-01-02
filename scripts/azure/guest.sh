#!/usr/bin/env bash
# Entry point on the disposable x86-64 Ubuntu origin VM, from the harness checkout.
set -euo pipefail
[[ $EUID == 0 && $(uname -m) == x86_64 && ${REVISION:?} =~ ^[0-9a-f]{40}$ ]] ||
  { echo "Expected root on Linux x86-64 and a full revision" >&2; exit 2; }
[[ ${RESULTS:?} == /* && -d $RESULTS && ! -e $RESULTS/machine.txt ]] ||
  { echo "Expected a fresh results directory" >&2; exit 2; }
export DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8
case ${MODE:?} in
  verify) ;;
  rollout|load|recovery|candidate|qualification|benchmark) [[ $(nproc) == 4 ]] || { echo "The origin needs four CPUs" >&2; exit 1; } ;;
  *) echo "Unsupported Azure mode" >&2; exit 2 ;;
esac
if [[ $MODE == load ]]; then
  [[ ( $HARNESS == "$REVISION" || -n ${LOAD_ZIP:-} ) && $ORIGIN_SIZE =~ ^Standard_D4s_v[57]$ && $DRIVER_SIZE == "$ORIGIN_SIZE" ]] ||
    { echo "Unexpected load hosts or revision" >&2; exit 2; }
  printf '{"harness":"%s","origin":"%s","driver":"%s"}\n' \
    "$HARNESS" "$ORIGIN_SIZE" "$DRIVER_SIZE" > "$RESULTS/load-hosts.json"
fi
{
  echo "azure-$MODE"
  git rev-parse HEAD
  uname -r
  lscpu | grep -E '^(CPU\(s\)|Model name)'
  date -u +%FT%TZ
} > "$RESULTS/machine.txt"
apt-get -o DPkg::Lock::Timeout=300 update -qq
apt-get -o DPkg::Lock::Timeout=300 install -y -qq --no-install-recommends \
  ca-certificates python3 jq unzip zstd libicu74 libssl3t64 iproute2 openssh-client time util-linux
case $MODE in
  verify|candidate|qualification|benchmark) exec bash "scripts/azure/$MODE.sh" ;;
esac

# Use the frozen application binaries and nginx from the release records. Refuse a
# different artifact even if the download outside this VM succeeded.
rc9=evidence/server_build/5fcf11ef
rc10=evidence/server_build/b9923a21
rc11=evidence/server_build/d994cb7c
rc12=evidence/server_build/d51511ae
rc12_rollout=false
case "$MODE:${WORKLOAD:-}" in
  rollout:rc12|rollout:managed-rc12|rollout:queue-rc12) rc12_rollout=true ;;
esac
check_archive() {
  local digest
  digest=$(awk -F, -v name="$2" '$1==name {print $5}' "$1")
  [[ $digest =~ ^[0-9a-f]{64}$ ]]
  echo "$digest  $3" | sha256sum --check --quiet
}
if [[ $rc12_rollout == true ]]; then
  check_archive "$rc11/archives.csv" load-dotnet.zip "${RC11_ZIP:?}"
  check_archive "$rc12/archives.csv" load-dotnet.zip "${RC12_ZIP:?}"
elif [[ $MODE == rollout && ${WORKLOAD:-} == rc11 ]]; then
  check_archive "$rc10/archives.csv" load-dotnet.zip "${RC10_ZIP:?}"
  check_archive "$rc11/archives.csv" load-dotnet.zip "${RC11_ZIP:?}"
elif [[ $MODE != recovery && -z ${LOAD_ZIP:-} ]]; then
  check_archive "$rc10/resources/archives.csv" writer-half-load.zip "${RC10_ZIP:?}"
  if [[ $MODE == rollout ]]; then
    check_archive "$rc9/archives.csv" load-dotnet.zip "${RC9_ZIP:?}"
  fi
fi

apt-get -o DPkg::Lock::Timeout=300 install -y -qq --no-install-recommends \
  docker.io cgroup-tools libcrypt1 libpcre2-8-0
scripts/setup-dotnet.sh
source env.sh
git submodule update --init --depth 1 -- comparison/sources/nginx
systemctl start docker
build=$(mktemp -d)
docker run --rm -v "$PWD:/src:ro" -v "$build:/out" debian:trixie-slim bash -euc '
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends gcc make git libc6-dev libcrypt-dev libpcre2-dev
  git config --global --add safe.directory /src/comparison/sources/nginx
  bash /src/comparison/boundary/build-nginx.sh /src/comparison/sources/nginx /out/nginx
'
export NGINX="$build/nginx/objs/nginx"
{
  dpkg-query -W libc6 libcrypt1 libpcre2-8-0 cgroup-tools
  docker image inspect --format '{{index .RepoDigests 0}}' debian:trixie-slim
  python3 --version
  dotnet --version
  dotnet --list-runtimes | cut -d' ' -f1,2
} >> "$RESULTS/machine.txt"
if [[ $MODE == recovery ]]; then
  exec bash scripts/azure/recovery.sh
fi
if [[ $MODE == load && -n ${LOAD_ZIP:-} ]]; then
  git merge-base --is-ancestor "$REVISION" "$HARNESS"
  python3 -B -m scripts.azure.recovery
  echo "$REVISION" >> "$RESULTS/machine.txt"
  sha256sum "$NGINX" "$LOAD_ZIP" >> "$RESULTS/machine.txt"
  exec bash scripts/azure/load.sh
fi
records=("$rc9" "$rc10")
if [[ ${WORKLOAD:-} == rc11 ]]; then records=("$rc10" "$rc11"); fi
if [[ $rc12_rollout == true ]]; then records=("$rc11" "$rc12"); fi
for record in "${records[@]}"; do
  digest=$(awk '$2=="peers/nginx/objs/nginx" {print $1}' "$record/interop/SHA256SUMS")
  echo "$digest  $NGINX" | sha256sum --check --quiet
done
{
  if [[ $rc12_rollout == true ]]; then
    jq -r .revision "$rc11/load/dotnet.json" "$rc12/load/dotnet.json"
    sha256sum "$NGINX" "$RC11_ZIP" "$RC12_ZIP"
  elif [[ ${WORKLOAD:-} == rc11 ]]; then
    jq -r .revision "$rc10/load/dotnet.json" "$rc11/load/dotnet.json"
    sha256sum "$RC11_ZIP" "$NGINX" "$RC10_ZIP"
  else
    if [[ $MODE == rollout ]]; then
      jq -r .revision "$rc9/load/dotnet.json"
      sha256sum "$RC9_ZIP"
    fi
    jq -r '.revision, .probe_revision, .harness' "$rc10/resources/writer/measured.json"
    sha256sum "$NGINX" "$RC10_ZIP"
  fi
} >> "$RESULTS/machine.txt"
exec bash "scripts/azure/$MODE.sh"
