#!/usr/bin/env bash
# Installs the pinned tools beside the checkout, where env.sh looks for them.
# Needs Linux x64, git, curl, zstd, unzip, rustup, Clang 19 and LLD 19. The TLA+ tools need Java.
# Pass --rattle to install the pinned compiler and AnTT. A source bootstrap takes hours.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$(cd .. && pwd)
tools=$root/.tools downloads=$root/scratch/downloads
mkdir -p "$tools/bin" "$downloads"

# fetch SHA256 URL FILE
fetch() {
  if ! echo "$1  $downloads/$3" | sha256sum --check --status 2>/dev/null; then
    curl -fsSL --retry 3 -o "$downloads/$3" "$2"
    echo "$1  $downloads/$3" | sha256sum --check --quiet
  fi
}

for name in clang clang++ ld.lld lld; do
  ln -sfn "$(command -v "$name-19")" "$tools/bin/$name"
done

# env.sh points both homes here. Reuse the caller's installation.
[[ -e $tools/rustup ]] || ln -s "${RUSTUP_HOME:-$HOME/.rustup}" "$tools/rustup"
[[ -e $tools/cargo ]] || ln -s "${CARGO_HOME:-$HOME/.cargo}" "$tools/cargo"

[[ -x $tools/dotnet11/dotnet ]] || scripts/setup-dotnet.sh

fetch 6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe \
  https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst lean-4.19.0.tar.zst
if [[ ! -x $tools/lean/bin/lean ]]; then
  mkdir -p "$tools/lean"
  tar --zstd -xf "$downloads/lean-4.19.0.tar.zst" -C "$tools/lean" --strip-components=1
fi

fetch a46a9ff7cdd720f7955854c78e95df13f4cfe6b80691b05f8654fe19e8267179 \
  https://github.com/dafny-lang/dafny/releases/download/v4.11.0/dafny-4.11.0-x64-ubuntu-22.04.zip dafny-4.11.0.zip
[[ -x $tools/dafny/dafny ]] || unzip -q "$downloads/dafny-4.11.0.zip" -d "$tools"

fetch 7f775b54bbec487efaf0f49ccda1d2ed02cd34f582edfdd6aeeec76e39ef585c \
  https://github.com/bazelbuild/bazel/releases/download/9.3.1/bazel-9.3.1-linux-x86_64 bazel-9.3.1
install -m 755 "$downloads/bazel-9.3.1" "$tools/bin/bazel"

# The --replay checks in tla/ run an origin written for Node.
fetch dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937 \
  https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz node-v24.24.0.tar.gz
if [[ ! -x $tools/node/bin/node ]]; then
  mkdir -p "$tools/node"
  tar -xf "$downloads/node-v24.24.0.tar.gz" -C "$tools/node" --strip-components=1
fi
ln -sfn "$tools/node/bin/node" "$tools/bin/node"

# Take a fixed release. The 1.8.0 download is replaced in place.
fetch 936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88 \
  https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar tla2tools-1.7.4.jar
install -m 644 "$downloads/tla2tools-1.7.4.jar" "$root/scratch/tla2tools.jar"

fetch efcfc001edd1fe2ca77705a0efbed7b780ce7efc7516ed6d64ec13699e1c6fc3 \
  https://raw.githubusercontent.com/anomalyco/blood/8eb8b12dfec345785a57ccead25703619f39a0df/tools/install/install.sh blood-install.sh
sh "$downloads/blood-install.sh" --version 0.0.19 --no-default
ln -sfn "${BLOOD_HOME:-$HOME/.blood}/toolchains/v0.0.19/blood" "$tools/bin/blood"

if [[ ${1:-} == --rattle ]]; then
  scripts/setup-rattle.sh
fi
