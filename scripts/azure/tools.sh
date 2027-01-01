#!/usr/bin/env bash
# Source from the guest. Build the tools as an ordinary user, separate from
# root's checkout, the result directory and the upload URL.
set -euo pipefail
apt-get -o DPkg::Lock::Timeout=300 install -y -qq --no-install-recommends \
  build-essential cmake pkg-config git curl wget xz-utils openssl rustup golang-go \
  default-jre-headless python-is-python3 python3-yaml libssl-dev zlib1g-dev \
  clang-19 libclang-rt-19-dev lld-19 llvm-19 lld sudo zip

work=/srv/wirelab-check
umask 022
useradd --create-home --user-group --shell /bin/bash verifier
install -d -o verifier -g verifier "$work"
git clone --local --no-hardlinks --no-checkout . "$work/repo"
cd "$work/repo"
git remote set-url origin https://github.com/davidfowl/wirelab.git
git checkout --detach "$HARNESS"
[[ $(git rev-parse HEAD) == "$HARNESS" ]]
chown -R verifier:verifier "$PWD"
export HOME=/home/verifier GOTOOLCHAIN=go1.27.5
unset XDG_RUNTIME_DIR
runuser -u verifier -- bash -euc '
  mkdir -p "$HOME/.cargo" ../.tools
  rustup toolchain install 1.100.1 --profile minimal
  rustup default 1.100.1
  ln -s "$HOME/.rustup" ../.tools/rustup
  ln -s "$HOME/.cargo" ../.tools/cargo
  scripts/setup-dotnet.sh
  scripts/ci/tools.sh blood
  if [[ $1 == rattle ]]; then scripts/ci/tools.sh rattle; fi
  if [[ $2 == candidate ]]; then scripts/ci/tools.sh lean whole; fi
' _ "${1:-blood}" "$MODE"
git config --system --add safe.directory "$PWD"
if [[ ${1:-blood} == rattle ]]; then
  git config --system --add safe.directory "$(realpath ../.tools/rattle)"
  chmod o+x "$HOME"
  unshare -U cat "$(realpath ../.tools/rattle)/rattle/bazel/hash_library.sh" > /dev/null
fi
source env.sh
{
  git rev-parse HEAD
  dotnet --version
  blood --version
  rustc --version
  if [[ ${1:-blood} == rattle ]]; then sha256sum ../.tools/rattle/rattle/build/rattle; fi
} >> "$RESULTS/machine.txt"
