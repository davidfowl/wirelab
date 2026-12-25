#!/usr/bin/env bash
# Make a sibling so the pinned toolchain and port locks
# resolve to the same locations as in the development tree.
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
mode=${1:-native}
case "$mode" in
    native|compat|stage) ;;
    *) echo 'Use native, compat or stage' >&2; exit 2 ;;
esac
target=$(mktemp -d "$root/http11-snapshot.XXXXXXXX")
echo "$target"
tar --exclude='.git' --exclude='./comparison/sources' --exclude='bin' --exclude='obj' --exclude='.blood' --exclude='__pycache__' \
    --exclude='*.olean' --exclude='./dafny/Http.cs' --exclude='./dafny/Http-cs.dtr' \
    --exclude='./lean/frame' --exclude='./lean/Frame.c' --exclude='./comparison/blood-frame/frame' \
    --exclude='./comparison/blood-http/wire' --exclude='./src/blood/wire' \
    --exclude='./src/rattle/bazel-*' --exclude='./src/rattle/compat' --exclude='./src/rattle/tests' \
    -cf - . | tar -xf - -C "$target"
cd "$target"
# Keep historical evidence logs. The ledger checks their existence.
find . -type f ! -name inputs.sha256 -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > inputs.sha256
python evidence/case_index.py --check
python evidence/check-switch-screen.py
sha256sum --quiet --check inputs.sha256
if [[ $mode == stage ]]; then exit 0; fi
# Two full suites cannot own the scripted origin at the same time.
exec 9>"$root/scratch/http11-suite.lock"
flock -x 9
./verify.sh "$mode" 2>&1 | tee run.log
sha256sum --quiet --check inputs.sha256
echo "All original inputs retained their digests in $target"
