#!/usr/bin/env bash
# Reproduce the whole native verification in one process on a fresh VM.
set -euo pipefail
git merge-base --is-ancestor "$REVISION" HEAD
python3 - <<'PY'
import socket
with socket.socket(socket.AF_INET6) as listener:
    listener.bind(("::1", 0))
    listener.listen()
    print("IPv6 loopback ready")
PY

apt-get -o DPkg::Lock::Timeout=300 install -y -qq --no-install-recommends \
  build-essential cmake pkg-config git curl wget xz-utils openssl rustup golang-go \
  default-jre-headless python-is-python3 python3-yaml libssl-dev zlib1g-dev \
  cbmc frama-c-base strace clang-19 lld-19 llvm-19 lld

# Freeze the test revision separately. Keep this script and the orchestration
# checkout on the dispatched commit even if testing an older candidate.
work=/srv/wirelab-check
umask 022
useradd --create-home --user-group --shell /bin/bash verifier
install -d -o verifier -g verifier "$work"
git clone --local --no-hardlinks --no-checkout . "$work/repo"
cd "$work/repo"
git remote set-url origin https://github.com/davidfowl/wirelab.git
git checkout --detach "$REVISION"
[[ $(git rev-parse HEAD) == "$REVISION" ]]
chown -R verifier:verifier "$PWD"
export HOME=/home/verifier GOTOOLCHAIN=go1.27.5
unset XDG_RUNTIME_DIR
runuser -u verifier -- bash -euc '
  mkdir -p "$HOME/.cargo"
  rustup toolchain install 1.100.1 --profile minimal
  rustup default 1.100.1
  scripts/setup-toolchains.sh --rattle
  source env.sh
  cd comparison/blood-http
  blood pkg fetch
'

# Run as root for the network namespaces, strace and thread limits. A Bazel
# sandbox must still be able to traverse the normal user's tool directories.
git config --system --add safe.directory "$PWD"
git config --system --add safe.directory "$(realpath ../.tools/rattle)"
chmod o+x "$HOME"
unshare -U cat "$(realpath ../.tools/rattle)/rattle/bazel/hash_library.sh" > /dev/null
source env.sh
{
  git rev-parse HEAD
  sha256sum verify.sh ../.tools/rattle/rattle/build/rattle
  python3 --version
  dotnet --version
  dotnet --list-runtimes
  blood --version
  lean --version
  rustc --version
  go version
  node --version
  cbmc --version
  df -h .
} >> "$RESULTS/machine.txt"
status=0
./verify.sh native > "$RESULTS/verify.log" 2>&1 || status=$?
echo "$status" > "$RESULTS/exit.txt"
tail -20 "$RESULTS/verify.log"
exit "$status"
