#!/usr/bin/env bash
# Rust compatibility exercises only. Native publication is checked separately.
set -euo pipefail
source_dir=$(mktemp -d)
trap 'rm -rf "$source_dir"' EXIT
git archive 69f3158d5468f0724ddebc66ff936b41b4002216 src/rattle | tar -xC "$source_dir"
patch -s --fuzz=0 -d "$source_dir" -p1 < bench/rattle/head_scratch/scratch.patch
cd "$source_dir/src/rattle"
rustc --edition=2024 -A dead_code --test compat_tests.rs -o "$source_dir/dates"
"$source_dir/dates" --exact imf_fixed_width
bash checks/representations.sh
