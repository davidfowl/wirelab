#!/usr/bin/env bash
# Linux x64 hosted runners. Cache compressed inputs only and check every restore.
set -euo pipefail
mkdir -p ../scratch ../.tools/bin
fetch() {
  if [[ ! -f "$3" ]]; then
    curl -fsSL --retry 2 "$2" -o "$3"
  fi
  echo "$1  $3" | sha256sum --check
}

case "$1" in
  blood)
    if ! type -P clang-19 clang++-19 ld.lld-19 lld-19 llvm-objcopy-19 >/dev/null; then
      sudo apt-get update -qq
      sudo apt-get install -y --no-install-recommends clang-19 lld-19 llvm-19
    fi
    for name in clang clang++ ld.lld lld; do
      path=$(command -v "$name-19")
      ln -sf "$path" "../.tools/bin/$name"
    done
    fetch efcfc001edd1fe2ca77705a0efbed7b780ce7efc7516ed6d64ec13699e1c6fc3 \
      https://raw.githubusercontent.com/anomalyco/blood/8eb8b12dfec345785a57ccead25703619f39a0df/tools/install/install.sh ../scratch/blood-install.sh
    archive=blood-0.0.19-linux-x86_64.tar.gz
    digest=1ed9c1a22f26a5de04901a0cd2ac4e5dc86fc74dc1151231d30cc01f88a1b9c8
    fetch "$digest" "https://github.com/anomalyco/blood/releases/download/v0.0.19/$archive" "../scratch/$archive"
    echo "$digest  $archive" > ../scratch/blood-sums.txt
    sh ../scratch/blood-install.sh --version 0.0.19 --no-default \
      --archive "$PWD/../scratch/$archive" --checksums "$PWD/../scratch/blood-sums.txt"
    compiler="$HOME/.blood/toolchains/v0.0.19/blood"
    echo "64eca06fd298496edcc7b99600f6f7dbee20939b64cfa46b2c255155e76c573d  $compiler" | sha256sum --check
    ln -sf "$compiler" ../.tools/bin/blood
    ;;
  lean)
    fetch 6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe \
      https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst ../scratch/lean-4.19.0.tar.zst
    mkdir -p ../.tools/lean
    # Only a job that links a program with leanc needs the archives. It says: lean whole
    skip=(--exclude='*.ilean' --exclude='*/src/*')
    [[ ${2:-} == whole ]] || skip+=(--exclude='*.a')
    tar --zstd -xf ../scratch/lean-4.19.0.tar.zst -C ../.tools/lean --strip-components=1 "${skip[@]}"
    ;;
  tlc)
    fetch 936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88 \
      https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar ../scratch/tla2tools.jar
    ;;
  dafny)
    fetch a46a9ff7cdd720f7955854c78e95df13f4cfe6b80691b05f8654fe19e8267179 \
      https://github.com/dafny-lang/dafny/releases/download/v4.11.0/dafny-4.11.0-x64-ubuntu-22.04.zip ../scratch/dafny-4.11.0.zip
    unzip -q -o ../scratch/dafny-4.11.0.zip -d ../.tools
    ;;
  rattle)
    # The published compiler (docs/guide.md), Bazel, and the AnTT checker built from source.
    fetch 7f775b54bbec487efaf0f49ccda1d2ed02cd34f582edfdd6aeeec76e39ef585c \
      https://github.com/bazelbuild/bazel/releases/download/9.3.1/bazel-9.3.1-linux-x86_64 ../scratch/bazel-9.3.1
    install -m 755 ../scratch/bazel-9.3.1 ../.tools/bin/bazel
    scripts/setup-rattle.sh --require-prebuilt
    ;;
  *) exit 2 ;;
esac
