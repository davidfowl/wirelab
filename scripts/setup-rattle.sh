#!/usr/bin/env bash
# Install the compiler recorded in evidence/rattle-bootstrap.log and the separate AnTT checker.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
rattle_commit=3237c1496bb7566637d2bacf51c67d8c984d4e56
rattle_sha=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0
repo=$root/.tools/rattle
build=$repo/rattle/build
cache=$root/scratch/downloads/rattle-$rattle_sha
tag=rattle-$rattle_commit
asset=rattle-linux-x86_64
url=https://github.com/davidfowl/wirelab/releases/download/$tag/$asset
mode=${1:-auto}

fail() { echo "$*" >&2; exit 1; }
case "$mode:$#" in
  auto:0|--source:1|--require-prebuilt:1|--prepare-release:2) ;;
  *) fail "Usage: $0 [--source | --require-prebuilt | --prepare-release NEW_DIRECTORY]" ;;
esac

# Sibling worktrees share one toolchain. The upstream bootstrap removes earlier stages.
mkdir -p "$root/.tools" "$root/scratch/downloads"
exec 9>"$root/.tools/rattle-setup.lock"
flock 9
work=$(mktemp -d "$root/.tools/rattle-setup.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
if [[ ! -e $repo ]]; then
  git init -q "$work/source"
  git -C "$work/source" fetch -q --depth 1 https://github.com/anthropics/rattle "$rattle_commit"
  git -C "$work/source" checkout -q FETCH_HEAD
  mv -T "$work/source" "$repo"
fi
[[ $(git -C "$repo" rev-parse HEAD) == "$rattle_commit" ]] || fail "Unexpected Rattle revision"
git -C "$repo" diff --quiet HEAD -- || fail "Modified Rattle sources"

verify_compiler() {
  [[ -f $1 && ! -L $1 ]] || fail "Missing regular compiler file: $1"
  echo "$rattle_sha  $1" | sha256sum --check --quiet || fail "Unexpected Rattle compiler digest"
}

if [[ $mode == --prepare-release ]]; then
  # A maintainer prepares the assets from a completed source bootstrap.
  for file in "$build"/{stage4/,stage5/,}rattle; do verify_compiler "$file"; done
  # Upstream resolves each crate again for its license. Keep yanked versions
  # (including serde_core 1.0.229) resolvable using the original Cargo.lock.
  notices=$repo/rattle/bootstrap/notices.sh
  sed '/^  manifest=$(cargo metadata/i\  install -m 644 Cargo.lock "$work/fetch"' "$notices" > "$work/notices.sh"
  bash -c 'source "$1"' "$notices" "$work/notices.sh"
  mkdir -- "$2"
  install -m 644 "$build/rattle" "$2/$asset"
  verify_compiler "$2/$asset"
  tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$build" -czf "$2/notices.tar.gz" notices
  (cd "$2" && sha256sum "$asset" notices.tar.gz > SHA256SUMS)
  echo "Review the three files in $2 before publishing release $tag"
  exit
fi

if [[ ! -x $build/rattle && $mode != --source ]]; then
  if [[ ! -e $cache ]]; then
    echo "Checking $url"
    status=$(curl -sSL --proto '=https' --retry 3 --connect-timeout 15 --max-time 300 \
      -o "$work/download" --write-out '%{http_code}' "$url")
    case $status in
      200)
        verify_compiler "$work/download"
        mv -T "$work/download" "$cache"
        ;;
      404) echo "No release asset for $tag" ;;
      *) fail "Rattle download returned HTTP $status" ;;
    esac
  fi
  if [[ -e $cache ]]; then
    mkdir -p "$build"
    # Verify the actual copy we will install before making it executable.
    install -m 600 "$cache" "$work/compiler"
    verify_compiler "$work/compiler"
    chmod 755 "$work/compiler"
    mv -T "$work/compiler" "$build/rattle"
  fi
fi

install_target() {
  (cd "$repo/antt" && rustup target add x86_64-unknown-linux-musl)
}

if [[ ! -x $build/rattle ]]; then
  [[ $mode != --require-prebuilt ]] || fail "No pinned Rattle binary available"
  echo "Bootstrapping Rattle from source. This can take hours."
  install_target
  "$repo/rattle/bootstrap.sh" 2>&1 | tee "$root/scratch/bootstrap.log"
fi
verify_compiler "$build/rattle"
if [[ ! -e $cache ]]; then
  # Save a verified source build too, so replacing the checkout is cheap.
  install -m 600 "$build/rattle" "$work/local"
  mv -T "$work/local" "$cache"
fi

# Both verify.sh modes run AnTT directly, even when Bazel already has its compiler.
if [[ ! -x $build/cargo/release/antt ]]; then
  install_target
  (cd "$repo/rattle" && source bootstrap/steps.sh && build_antt)
fi
[[ -x $build/cargo/release/antt ]] || fail "Missing AnTT checker"
echo "Pinned Rattle compiler and AnTT are ready."
