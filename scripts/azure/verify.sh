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
  cbmc frama-c-base strace clang-19 libclang-rt-19-dev lld-19 llvm-19 lld

# Use the same compiler for the early socket check and the full native suite.
compiler=/usr/bin/clang-19
CC="$compiler" bash scripts/azure/c17.sh 2>&1 | tee "$RESULTS/c17.log"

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
'

# Run as root for the network namespaces, strace and thread limits. A Bazel
# sandbox must still be able to traverse the normal user's tool directories.
git config --system --add safe.directory "$PWD"
git config --system --add safe.directory "$(realpath ../.tools/rattle)"
chmod o+x "$HOME"
unshare -U cat "$(realpath ../.tools/rattle)/rattle/bazel/hash_library.sh" > /dev/null
source env.sh
# scripts/blood-tests.sh opens the bare mirror as root near the end of
# verification. Fetch as that same user and check the locked commit now.
(
  cd comparison/blood-http
  blood pkg fetch
  commit=$(awk -F'"' '/commit:/ {print $2; exit}' package.lock)
  for repo in "$XDG_CACHE_HOME"/blood/pkgs/git/*.git; do
    [[ -d $repo ]] || continue
    if git -C "$repo" cat-file -e "$commit^{commit}"; then exit 0; fi
  done
  echo "Cannot read locked Blood commit $commit from the package cache" >&2
  exit 1
)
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
CC="$compiler" ./verify.sh native > "$RESULTS/verify.log" 2>&1 || status=$?
echo "$status" > "$RESULTS/exit.txt"
# Keep the exact strict adapter's library for offline comparison, including
# when a later test fails. An early failure might precede the first build.
library=tests/library/csharp/bin/Release/net11.0/Http11.dll
if [[ -f $library ]]; then
  cp "$library" "$RESULTS/Http11.dll"
  (cd "$RESULTS" && sha256sum Http11.dll > strict.sha256)
elif (( status == 0 )); then
  echo "Missing strict C# library" >&2
  exit 1
fi
# Compare the actual strict build in the guest using the harness's reader.
if (( status == 0 )) && [[ ${REVISION:-} == b9923a213f3c5b19a75e137ca252a088fd195573 ]]; then
  cd /srv/wirelab/repo
  python3 -B -m evidence.server_build.b9923a21.review.guest "${RC10_ZIP:?}" "$RESULTS/Http11.dll"
fi
tail -20 "$RESULTS/verify.log"
exit "$status"
